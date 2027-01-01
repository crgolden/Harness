import ctypes
import errno
import functools
import os
import stat
import subprocess
import sys
from typing import Any

from harness.adapters import file_io, process_io
from harness.hooks import hook_timings, session_start
from harness.hooks.session_start import GitRun, SkillAction, SkillEntry, SkillSource
from harness.shared import (
    claude_temp,
    exit_codes,
    git_args,
    harness_root,
    messages,
    os_names,
    plain_words,
    python_args,
    session_home,
    text_lines,
)
from harness.shared.adapter_set import Adapters
from harness.transcripts import handle

LEGACY_SKILLS = os.path.join(os.path.expanduser("~"), *session_start.SKILL_DESTINATION)
WINDOWS_VERSION_KEY = r"SOFTWARE\Microsoft\Windows NT\CurrentVersion"
USER_ENVIRONMENT_KEY = "Environment"
TOKEN_VARIABLE = "GITHUB_PERSONAL_ACCESS_TOKEN"
GH_TOKEN = "GH_TOKEN"
CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
EXTENDED = "\\\\?\\"

SE_FILE_OBJECT = 1
DACL_SECURITY_INFORMATION = 0x4
PROTECTED_DACL_SECURITY_INFORMATION = 0x80000000
SDDL_REVISION_1 = 1
TOKEN_QUERY = 0x8
TOKEN_USER = 1
HWND_BROADCAST = 0xFFFF
WM_SETTINGCHANGE = 0x001A
SMTO_ABORTIFHUNG = 0x2
REGISTRY_RESERVED = 0
NO_WPARAM = 0
SETTING_BROADCAST_TIMEOUT_MS = 5000
INSTALLATION_TYPE_VALUE = "InstallationType"
CURRENT_BUILD_VALUE = "CurrentBuild"
ADVAPI_LIBRARY = "advapi32"
KERNEL_LIBRARY = "kernel32"
CALL_FAILED = "{call} failed"
CALL_FAILED_FOR_PATH = "{call} failed for {path}"
NO_BUFFER_LENGTH = 0
GIT_PROMPT_VARIABLE = "GIT_TERMINAL_PROMPT"
PROMPT_OFF = "0"
REPLACING_DECODING = "replace"
GH_CREDENTIAL_HELPER = ("-c", "credential.helper=", "-c", "credential.helper=!gh auth git-credential")
HASH_OBJECT = "hash-object"
END_OF_OPTIONS = "--"
SKILLS_FOLDER = "skills"


def user_variable(name: str) -> str | None:
    if not os_names.ON_WINDOWS:
        return None
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, USER_ENVIRONMENT_KEY) as key:
            value, _ = winreg.QueryValueEx(key, name)
    except OSError:
        return None
    return str(value) or None


def set_user_variable(name: str, value: str | None) -> None:
    if not os_names.ON_WINDOWS:
        return
    import winreg
    from ctypes import wintypes

    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, USER_ENVIRONMENT_KEY, REGISTRY_RESERVED, winreg.KEY_SET_VALUE) as key:
        if value is not None:
            winreg.SetValueEx(key, name, REGISTRY_RESERVED, winreg.REG_SZ, value)
        else:
            try:
                winreg.DeleteValue(key, name)
            except FileNotFoundError:
                return
    result = wintypes.DWORD()
    ctypes.windll.user32.SendMessageTimeoutW(
        HWND_BROADCAST,
        WM_SETTINGCHANGE,
        NO_WPARAM,
        USER_ENVIRONMENT_KEY,
        SMTO_ABORTIFHUNG,
        SETTING_BROADCAST_TIMEOUT_MS,
        ctypes.byref(result),
    )


def windows_version() -> tuple[str, str] | None:
    if not os_names.ON_WINDOWS:
        return None
    import winreg

    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, WINDOWS_VERSION_KEY) as key:
        installation, _ = winreg.QueryValueEx(key, INSTALLATION_TYPE_VALUE)
        build, _ = winreg.QueryValueEx(key, CURRENT_BUILD_VALUE)
    return str(installation), str(build)


def start_quick_edit_restore(command: list[str], workspace: str) -> None:
    subprocess.Popen(
        command,
        cwd=workspace,
        creationflags=CREATE_NO_WINDOW,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


def junction_target(path: str) -> str:
    target = os.readlink(path)
    return target[len(EXTENDED) :] if target.startswith(EXTENDED) else target


def has_skill(folder: str) -> bool:
    return os.path.isfile(os.path.join(folder, session_start.SKILL_FILE))


def skill_sources(root: str) -> list[SkillSource]:
    with os.scandir(root) as entries:
        return [
            SkillSource(entry.name, entry.path, has_skill(entry.path))
            for entry in entries
            if entry.is_dir(follow_symlinks=False)
        ]


def skill_entries(destination: str) -> list[SkillEntry]:
    os.makedirs(destination, exist_ok=True)
    found: list[SkillEntry] = []
    with os.scandir(destination) as entries:
        for entry in entries:
            if os.path.isjunction(entry.path) or os.path.islink(entry.path):
                target = junction_target(entry.path)
                found.append(SkillEntry(entry.name, entry.path, target, has_skill(target)))
            elif entry.is_dir(follow_symlinks=False):
                found.append(SkillEntry(entry.name, entry.path))
    return found


def remove_link(path: str) -> None:
    if os_names.ON_WINDOWS:
        os.rmdir(path)
    else:
        os.unlink(path)


def make_link(target: str, path: str) -> None:
    if os_names.ON_WINDOWS:
        import _winapi

        _winapi.CreateJunction(target, path)
    else:
        os.symlink(target, path, target_is_directory=True)


def apply_skill_action(action: SkillAction) -> str | None:
    try:
        if action.kind != session_start.LINK:
            remove_link(action.path)
        if action.kind != session_start.REMOVE:
            make_link(action.target, action.path)
    except OSError as error:
        return str(error)
    return None


def legacy_skill_names(root: str) -> list[str] | None:
    try:
        return sorted(os.listdir(root))
    except OSError:
        return None


if os_names.ON_WINDOWS:

    def _advapi() -> Any:
        from ctypes import wintypes

        advapi = ctypes.WinDLL(ADVAPI_LIBRARY, use_last_error=True)
        advapi.GetNamedSecurityInfoW.restype = wintypes.DWORD
        advapi.SetNamedSecurityInfoW.restype = wintypes.DWORD
        advapi.OpenProcessToken.argtypes = (wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE))
        advapi.OpenProcessToken.restype = wintypes.BOOL
        return advapi

    def _raise_last(call: str) -> None:
        raise OSError(ctypes.get_last_error(), CALL_FAILED.format(call=call))

    def user_sid() -> str:
        from ctypes import wintypes

        kernel = ctypes.WinDLL(KERNEL_LIBRARY, use_last_error=True)
        kernel.GetCurrentProcess.restype = wintypes.HANDLE
        advapi = _advapi()
        token = wintypes.HANDLE()
        if not advapi.OpenProcessToken(kernel.GetCurrentProcess(), TOKEN_QUERY, ctypes.byref(token)):
            _raise_last(advapi.OpenProcessToken.__name__)
        try:
            size = wintypes.DWORD()
            advapi.GetTokenInformation(token, TOKEN_USER, None, NO_BUFFER_LENGTH, ctypes.byref(size))
            buffer = ctypes.create_string_buffer(size.value)
            if not advapi.GetTokenInformation(token, TOKEN_USER, buffer, size, ctypes.byref(size)):
                _raise_last(advapi.GetTokenInformation.__name__)
            sid = ctypes.cast(buffer, ctypes.POINTER(ctypes.c_void_p)).contents.value
            text = wintypes.LPWSTR()
            if not advapi.ConvertSidToStringSidW(ctypes.c_void_p(sid), ctypes.byref(text)):
                _raise_last(advapi.ConvertSidToStringSidW.__name__)
            value = str(text.value)
            kernel.LocalFree(text)
            return value
        finally:
            kernel.CloseHandle(token)

    def _descriptor_text(descriptor: ctypes.c_void_p) -> str:
        from ctypes import wintypes

        kernel = ctypes.WinDLL(KERNEL_LIBRARY, use_last_error=True)
        text = wintypes.LPWSTR()
        advapi = _advapi()
        if not advapi.ConvertSecurityDescriptorToStringSecurityDescriptorW(
            descriptor, SDDL_REVISION_1, DACL_SECURITY_INFORMATION, ctypes.byref(text), None
        ):
            _raise_last(advapi.ConvertSecurityDescriptorToStringSecurityDescriptorW.__name__)
        value = str(text.value)
        kernel.LocalFree(text)
        return value

    def _descriptor(sddl: str) -> ctypes.c_void_p:
        descriptor = ctypes.c_void_p()
        advapi = _advapi()
        if not advapi.ConvertStringSecurityDescriptorToSecurityDescriptorW(
            sddl, SDDL_REVISION_1, ctypes.byref(descriptor), None
        ):
            _raise_last(advapi.ConvertStringSecurityDescriptorToSecurityDescriptorW.__name__)
        return descriptor

    def rendered_dacl(sddl: str) -> str:
        kernel = ctypes.WinDLL(KERNEL_LIBRARY, use_last_error=True)
        descriptor = _descriptor(sddl)
        try:
            return _descriptor_text(descriptor)
        finally:
            kernel.LocalFree(descriptor)

    def dacl_of(path: str) -> str:
        kernel = ctypes.WinDLL(KERNEL_LIBRARY, use_last_error=True)
        descriptor = ctypes.c_void_p()
        dacl = ctypes.c_void_p()
        advapi = _advapi()
        status = advapi.GetNamedSecurityInfoW(
            path,
            SE_FILE_OBJECT,
            DACL_SECURITY_INFORMATION,
            None,
            None,
            ctypes.byref(dacl),
            None,
            ctypes.byref(descriptor),
        )
        if status:
            raise OSError(status, CALL_FAILED_FOR_PATH.format(call=advapi.GetNamedSecurityInfoW.__name__, path=path))
        try:
            return _descriptor_text(descriptor)
        finally:
            kernel.LocalFree(descriptor)

    def set_protected_dacl(path: str, sddl: str) -> None:
        from ctypes import wintypes

        kernel = ctypes.WinDLL(KERNEL_LIBRARY, use_last_error=True)
        advapi = _advapi()
        descriptor = _descriptor(sddl)
        try:
            present = wintypes.BOOL()
            defaulted = wintypes.BOOL()
            dacl = ctypes.c_void_p()
            if not advapi.GetSecurityDescriptorDacl(
                descriptor, ctypes.byref(present), ctypes.byref(dacl), ctypes.byref(defaulted)
            ):
                _raise_last(advapi.GetSecurityDescriptorDacl.__name__)
            status = advapi.SetNamedSecurityInfoW(
                path,
                SE_FILE_OBJECT,
                wintypes.DWORD(DACL_SECURITY_INFORMATION | PROTECTED_DACL_SECURITY_INFORMATION),
                None,
                None,
                dacl,
                None,
            )
            if status:
                raise OSError(
                    status, CALL_FAILED_FOR_PATH.format(call=advapi.SetNamedSecurityInfoW.__name__, path=path)
                )
        finally:
            kernel.LocalFree(descriptor)

    def protect_temp_root(path: str) -> str:
        created = not os.path.isdir(path)
        if created:
            os.makedirs(path)
        wanted = rendered_dacl(session_start.wanted_dacl(user_sid()))
        if session_start.dacl_secured(dacl_of(path), wanted):
            return session_start.SECURED
        set_protected_dacl(path, wanted)
        return session_start.CREATED if created else session_start.RESECURED

else:

    def protect_temp_root(path: str) -> str:
        created = not os.path.isdir(path)
        if created:
            os.makedirs(path, stat.S_IRWXU)
        found = os.stat(path)
        if found.st_uid != os.geteuid():
            raise PermissionError(errno.EPERM, os.strerror(errno.EPERM), path)
        if not created and session_start.private_mode_secured(found.st_mode):
            return session_start.SECURED
        os.chmod(path, stat.S_IRWXU)
        return session_start.CREATED if created else session_start.RESECURED


def listing(started: subprocess.Popen[str]) -> GitRun:
    output, errors = started.communicate()
    if started.returncode == exit_codes.SUCCEEDED:
        return GitRun(started.returncode, output)
    return GitRun(started.returncode, plain_words.spaced(output + errors))


class CheckoutGit:
    def __init__(self, checkout: str) -> None:
        self.checkout = checkout
        self.environ = {**os.environ, **git_args.WITHOUT_OPTIONAL_LOCKS, GIT_PROMPT_VARIABLE: PROMPT_OFF}
        token = os.environ.get(TOKEN_VARIABLE)
        if token:
            self.environ[GH_TOKEN] = token
        self.asked: subprocess.Popen[str] | None = None
        self.begun: subprocess.Popen[str] | None = None

    def _started(self, arguments: tuple[str, ...]) -> subprocess.Popen[str]:
        command, environment = process_io.started_directly(
            [git_args.GIT, git_args.CHECKOUT_OPTION, self.checkout, *arguments], self.environ
        )
        return subprocess.Popen(
            command,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding=text_lines.UTF8,
            errors=REPLACING_DECODING,
            env=environment,
            stdin=subprocess.DEVNULL,
        )

    def run(self, *arguments: str) -> GitRun:
        started = self._started(arguments)
        output, _ = started.communicate()
        return GitRun(started.returncode, output)

    def remote(self, *arguments: str) -> GitRun:
        started = self._started(GH_CREDENTIAL_HELPER + arguments)
        output, errors = started.communicate()
        return GitRun(started.returncode, plain_words.spaced(output + errors))

    def listed(self, *arguments: str) -> GitRun:
        begun, self.begun = self.begun, None
        if begun is not None and arguments == session_start.LOCAL_REFS:
            return listing(begun)
        return listing(self._started(arguments))

    def ask_origin(self) -> None:
        self.asked = self._started(GH_CREDENTIAL_HELPER + session_start.LS_REMOTE_HEAD)
        self.begun = self._started(session_start.LOCAL_REFS)

    def origin_answer(self) -> GitRun:
        if self.asked is None:
            return listing(self._started(GH_CREDENTIAL_HELPER + session_start.LS_REMOTE_HEAD))
        return listing(self.asked)

    def file_blob(self, path: str) -> str:
        return self.run(HASH_OBJECT, END_OF_OPTIONS, path).output.strip()

    def file_exists(self, path: str) -> bool:
        return os.path.isfile(os.path.join(self.checkout, path))

    def empty_skill_folders(self) -> list[str]:
        root = os.path.join(self.checkout, SKILLS_FOLDER)
        try:
            folders = [entry.path for entry in os.scandir(root) if entry.is_dir(follow_symlinks=False)]
        except OSError:
            return []
        return [folder for folder in folders if not any(files for _, _, files in os.walk(folder))]

    def remove_folder(self, path: str) -> None:
        claude_temp.remove_tree_with(path, file_io)


def gate_holder(*, adapters: Adapters) -> str | None:
    from harness.hooks import gate_cadence_check
    from harness.shared import claude_temp

    holder = gate_cadence_check.gate_slot_holder(cadence=gate_cadence_check.process_cadence(adapters))
    owner = holder.get(claude_temp.GATE_SLOT_OWNER) if holder else None
    return str(owner) if owner else None


def answered_digest(transcript: handle.Session, *, adapters: Adapters) -> str | None:
    from harness.hooks import answered_questions, recorded_questions
    from harness.shared import allowed_paths
    from harness.transcripts import session

    held = session.confined(transcript, allowed_paths.roots_of(adapters), files=adapters.files)
    questions = recorded_questions.answered(held, adapters=adapters) if held else []
    return answered_questions.render(questions) if questions else None


def open_work_digest(session_id: str, *, adapters: Adapters) -> str | None:
    from harness.hooks import open_work, session_record

    records = session_record.records_of(session_id, adapters)
    if records is None:
        return None
    session_record.refresh_or_record(records, adapters)
    return open_work.render(records)


def record_sync_warning(*, adapters: Adapters) -> messages.Text | None:
    from datetime import UTC, datetime

    from harness.hooks import record_sync, recorded_questions

    folder = recorded_questions.records_folder(claude_temp.account_root_of(adapters))
    return record_sync.warning(folder, adapters.files, datetime.now(UTC))


def watched_files(session_id: str, *, adapters: Adapters) -> list[str]:
    from harness.hooks import invoke_session_activity

    return invoke_session_activity.watched(session_id, adapters)


def message_problems(path: str) -> list[str]:
    return messages.problems_against_export(file_io.read_text(path), file_io.read_text(harness_root.MESSAGES_DEFAULTS))


def process_start(adapters: Adapters) -> session_start.Start:
    return session_start.Start(
        environ=os.environ,
        checkout=harness_root.ROOT,
        workspace=session_home.workspace_root(adapters.environ),
        skill_source=harness_root.SKILLS,
        legacy_skills=LEGACY_SKILLS,
        scratch_root=claude_temp.scratch_root_of(adapters),
        account_root=claude_temp.account_root_of(adapters),
        git=CheckoutGit,
        sync=session_start.sync,
        gate_holder=functools.partial(gate_holder, adapters=adapters),
        skill_sources=skill_sources,
        skill_entries=skill_entries,
        apply_skill_action=apply_skill_action,
        legacy_skill_names=legacy_skill_names,
        protect_temp_root=protect_temp_root,
        windows_version=windows_version,
        user_variable=user_variable,
        set_user_variable=set_user_variable,
        start_quick_edit=start_quick_edit_restore,
        answered_digest=functools.partial(answered_digest, adapters=adapters),
        open_work_digest=functools.partial(open_work_digest, adapters=adapters),
        record_sync_warning=functools.partial(record_sync_warning, adapters=adapters),
        watched_files=functools.partial(watched_files, adapters=adapters),
        message_problems=message_problems,
        library_file=os.path.isfile,
        catalog=functools.partial(messages.process_catalog, adapters),
    )


def main() -> None:
    clock = hook_timings.Clock()
    from harness.entries import live_adapters

    adapters = live_adapters.live()
    session_start.run(sys.stdin.read(), clock, process_start(adapters), adapters, sys.stdout.write)


if __name__ == python_args.SCRIPT_RUN_NAME:
    main()
