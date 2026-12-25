import ctypes
import errno
import functools
import os
import stat
import subprocess
import sys
from typing import Any

from harness.adapters import file_io
from harness.hooks import hook_timings, session_start
from harness.hooks.session_start import GitRun, SkillAction, SkillEntry, SkillSource
from harness.shared import (
    claude_code_protocol,
    claude_temp,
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

RULES_CARD = os.path.normpath(os.path.join(harness_root.ROOT, session_start.RULES_CARD_LABEL))
ARTIFACT_SKILL = os.path.normpath(os.path.join(harness_root.ROOT, session_start.ARTIFACT_SKILL_LABEL))
LEGACY_SKILLS = os.path.join(os.path.expanduser("~"), *session_start.SKILL_DESTINATION)
WINDOWS_VERSION_KEY = r"SOFTWARE\Microsoft\Windows NT\CurrentVersion"
USER_ENVIRONMENT_KEY = "Environment"
TIMING_HOOK = "session-start"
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
UTF8_WITH_BOM = "utf-8-sig"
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
GIT = "git"
CHECKOUT_OPTION = "-C"
REPLACING_DECODING = "replace"
GH_CREDENTIAL_HELPER = ("-c", "credential.helper=", "-c", "credential.helper=!gh auth git-credential")
HASH_OBJECT = "hash-object"
END_OF_OPTIONS = "--"
SKILLS_FOLDER = "skills"


def read_text(path: str) -> str | None:
    try:
        with open(path, encoding=UTF8_WITH_BOM) as opened:
            return opened.read()
    except OSError:
        return None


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


class CheckoutGit:
    def __init__(self, checkout: str) -> None:
        self.checkout = checkout
        self.environ = {**os.environ, GIT_PROMPT_VARIABLE: PROMPT_OFF}
        token = os.environ.get(TOKEN_VARIABLE)
        if token:
            self.environ[GH_TOKEN] = token

    def _git(self, arguments: tuple[str, ...], merge_errors: bool) -> GitRun:
        done = subprocess.run(
            [GIT, CHECKOUT_OPTION, self.checkout, *arguments],
            capture_output=True,
            text=True,
            encoding=text_lines.UTF8,
            errors=REPLACING_DECODING,
            env=self.environ,
            stdin=subprocess.DEVNULL,
        )
        if merge_errors:
            return GitRun(done.returncode, (done.stdout + done.stderr).strip())
        return GitRun(done.returncode, done.stdout)

    def run(self, *arguments: str) -> GitRun:
        return self._git(arguments, merge_errors=False)

    def remote(self, *arguments: str) -> GitRun:
        done = self._git(GH_CREDENTIAL_HELPER + arguments, merge_errors=True)
        return GitRun(done.code, plain_words.spaced(done.output))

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
    from harness.hooks import answered_questions, artifact_check
    from harness.shared import allowed_paths
    from harness.transcripts import session

    held = session.confined(transcript, allowed_paths.roots_of(adapters), files=adapters.files)
    questions = artifact_check.page_questions(held, adapters) if held else []
    return answered_questions.render(questions) if questions else None


def message_problems(path: str) -> list[str]:
    from harness.adapters import module_io

    with open(path, encoding=text_lines.UTF8) as opened:
        text = opened.read()
    names = messages.module_names(messages.HOOKS_PACKAGE, os.listdir(harness_root.HOOKS))
    return messages.check(text, [module_io.imported(name) for name in names])


def process_start(adapters: Adapters) -> session_start.Start:
    return session_start.Start(
        environ=os.environ,
        checkout=harness_root.ROOT,
        workspace=session_home.workspace_root(adapters.environ),
        rules_card=RULES_CARD,
        artifact_skill=ARTIFACT_SKILL,
        skill_source=harness_root.SKILLS,
        legacy_skills=LEGACY_SKILLS,
        scratch_root=claude_temp.scratch_root_of(adapters),
        account_root=claude_temp.account_root_of(adapters),
        read_text=read_text,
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
        message_problems=message_problems,
        library_file=os.path.isfile,
        catalog=functools.partial(messages.process_catalog, adapters),
    )


def main() -> None:
    clock = hook_timings.Clock()
    from harness.entries import live_adapters

    adapters = live_adapters.live()
    text, source = session_start.respond(sys.stdin.read(), clock, process_start(adapters))
    hook_timings.write(
        TIMING_HOOK,
        clock,
        [(claude_code_protocol.SOURCE, source)],
        root=claude_temp.account_root_of(adapters),
        files=file_io,
        record=adapters.record,
    )
    sys.stdout.write(text)


if __name__ == python_args.SCRIPT_RUN_NAME:
    main()
