import ctypes
import functools
import os
import subprocess
import sys
from ctypes import wintypes

from harness.adapters import file_io
from harness.hooks import hook_timings, session_start
from harness.hooks.session_start import GitRun, SkillAction, SkillEntry, SkillSource
from harness.shared import claude_code_protocol, claude_temp, harness_root, messages, session_home, text_lines
from harness.shared.adapter_set import Adapters

RULES_CARD = os.path.normpath(os.path.join(harness_root.ROOT, session_start.RULES_CARD_LABEL))
ARTIFACT_SKILL = os.path.normpath(os.path.join(harness_root.ROOT, session_start.ARTIFACT_SKILL_LABEL))
LEGACY_SKILLS = os.path.join(os.path.expanduser("~"), *session_start.SKILL_DESTINATION)
WINDOWS_VERSION_KEY = r"SOFTWARE\Microsoft\Windows NT\CurrentVersion"
USER_ENVIRONMENT_KEY = "Environment"
TIMING_HOOK = "session-start"
TOKEN_VARIABLE = "GITHUB_PERSONAL_ACCESS_TOKEN"
GH_TOKEN = "GH_TOKEN"
CREATE_NO_WINDOW = 0x08000000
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


def read_text(path: str) -> str | None:
    try:
        with open(path, encoding="utf-8-sig") as handle:
            return handle.read()
    except OSError:
        return None


def user_variable(name: str) -> str | None:
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, USER_ENVIRONMENT_KEY) as key:
            value, _ = winreg.QueryValueEx(key, name)
    except OSError:
        return None
    return str(value) or None


def set_user_variable(name: str, value: str | None) -> None:
    import winreg

    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, USER_ENVIRONMENT_KEY, 0, winreg.KEY_SET_VALUE) as key:
        if value is not None:
            winreg.SetValueEx(key, name, 0, winreg.REG_SZ, value)
        else:
            try:
                winreg.DeleteValue(key, name)
            except FileNotFoundError:
                return
    result = wintypes.DWORD()
    ctypes.windll.user32.SendMessageTimeoutW(
        HWND_BROADCAST, WM_SETTINGCHANGE, 0, USER_ENVIRONMENT_KEY, SMTO_ABORTIFHUNG, 5000, ctypes.byref(result)
    )


def windows_version() -> tuple[str, str]:
    import winreg

    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, WINDOWS_VERSION_KEY) as key:
        installation, _ = winreg.QueryValueEx(key, "InstallationType")
        build, _ = winreg.QueryValueEx(key, "CurrentBuild")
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
            if os.path.isjunction(entry.path):
                target = junction_target(entry.path)
                found.append(SkillEntry(entry.name, entry.path, target, has_skill(target)))
            elif entry.is_dir(follow_symlinks=False):
                found.append(SkillEntry(entry.name, entry.path))
    return found


def apply_skill_action(action: SkillAction) -> str | None:
    import _winapi

    try:
        if action.kind == session_start.LINK:
            _winapi.CreateJunction(action.target, action.path)
        else:
            os.rmdir(action.path)
    except OSError as error:
        return str(error)
    return None


def legacy_skill_names(root: str) -> list[str] | None:
    try:
        return sorted(os.listdir(root))
    except OSError:
        return None


def _advapi() -> ctypes.WinDLL:
    advapi = ctypes.WinDLL("advapi32", use_last_error=True)
    advapi.GetNamedSecurityInfoW.restype = wintypes.DWORD
    advapi.SetNamedSecurityInfoW.restype = wintypes.DWORD
    advapi.OpenProcessToken.argtypes = (wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE))
    advapi.OpenProcessToken.restype = wintypes.BOOL
    return advapi


def _raise_last(call: str) -> None:
    raise OSError(ctypes.get_last_error(), f"{call} failed")


def user_sid() -> str:
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.GetCurrentProcess.restype = wintypes.HANDLE
    advapi = _advapi()
    token = wintypes.HANDLE()
    if not advapi.OpenProcessToken(kernel.GetCurrentProcess(), TOKEN_QUERY, ctypes.byref(token)):
        _raise_last("OpenProcessToken")
    try:
        size = wintypes.DWORD()
        advapi.GetTokenInformation(token, TOKEN_USER, None, 0, ctypes.byref(size))
        buffer = ctypes.create_string_buffer(size.value)
        if not advapi.GetTokenInformation(token, TOKEN_USER, buffer, size, ctypes.byref(size)):
            _raise_last("GetTokenInformation")
        sid = ctypes.cast(buffer, ctypes.POINTER(ctypes.c_void_p))[0]
        text = wintypes.LPWSTR()
        if not advapi.ConvertSidToStringSidW(ctypes.c_void_p(sid), ctypes.byref(text)):
            _raise_last("ConvertSidToStringSidW")
        value = str(text.value)
        kernel.LocalFree(text)
        return value
    finally:
        kernel.CloseHandle(token)


def _descriptor_text(descriptor: ctypes.c_void_p) -> str:
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    text = wintypes.LPWSTR()
    if not _advapi().ConvertSecurityDescriptorToStringSecurityDescriptorW(
        descriptor, SDDL_REVISION_1, DACL_SECURITY_INFORMATION, ctypes.byref(text), None
    ):
        _raise_last("ConvertSecurityDescriptorToStringSecurityDescriptorW")
    value = str(text.value)
    kernel.LocalFree(text)
    return value


def _descriptor(sddl: str) -> ctypes.c_void_p:
    descriptor = ctypes.c_void_p()
    if not _advapi().ConvertStringSecurityDescriptorToSecurityDescriptorW(
        sddl, SDDL_REVISION_1, ctypes.byref(descriptor), None
    ):
        _raise_last("ConvertStringSecurityDescriptorToSecurityDescriptorW")
    return descriptor


def rendered_dacl(sddl: str) -> str:
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    descriptor = _descriptor(sddl)
    try:
        return _descriptor_text(descriptor)
    finally:
        kernel.LocalFree(descriptor)


def dacl_of(path: str) -> str:
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    descriptor = ctypes.c_void_p()
    dacl = ctypes.c_void_p()
    status = _advapi().GetNamedSecurityInfoW(
        path, SE_FILE_OBJECT, DACL_SECURITY_INFORMATION, None, None, ctypes.byref(dacl), None, ctypes.byref(descriptor)
    )
    if status:
        raise OSError(status, f"GetNamedSecurityInfoW failed for {path}")
    try:
        return _descriptor_text(descriptor)
    finally:
        kernel.LocalFree(descriptor)


def set_protected_dacl(path: str, sddl: str) -> None:
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    advapi = _advapi()
    descriptor = _descriptor(sddl)
    try:
        present = wintypes.BOOL()
        defaulted = wintypes.BOOL()
        dacl = ctypes.c_void_p()
        if not advapi.GetSecurityDescriptorDacl(
            descriptor, ctypes.byref(present), ctypes.byref(dacl), ctypes.byref(defaulted)
        ):
            _raise_last("GetSecurityDescriptorDacl")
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
            raise OSError(status, f"SetNamedSecurityInfoW failed for {path}")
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


class CheckoutGit:
    def __init__(self, checkout: str) -> None:
        self.checkout = checkout
        self.environ = dict(os.environ, GIT_TERMINAL_PROMPT="0")
        token = os.environ.get(TOKEN_VARIABLE)
        if token:
            self.environ[GH_TOKEN] = token

    def _git(self, arguments: tuple[str, ...], merge_errors: bool) -> GitRun:
        done = subprocess.run(
            ["git", "-C", self.checkout, *arguments],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=self.environ,
            stdin=subprocess.DEVNULL,
        )
        if merge_errors:
            return GitRun(done.returncode, (done.stdout + done.stderr).strip())
        return GitRun(done.returncode, done.stdout)

    def run(self, *arguments: str) -> GitRun:
        return self._git(arguments, merge_errors=False)

    def remote(self, *arguments: str) -> GitRun:
        helper = ("-c", "credential.helper=", "-c", "credential.helper=!gh auth git-credential")
        done = self._git(helper + arguments, merge_errors=True)
        return GitRun(done.code, " ".join(done.output.split()))

    def file_blob(self, path: str) -> str:
        return self.run("hash-object", "--", path).output.strip()

    def file_exists(self, path: str) -> bool:
        return os.path.isfile(os.path.join(self.checkout, path))

    def empty_skill_folders(self) -> list[str]:
        root = os.path.join(self.checkout, "skills")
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


def answered_digest(transcript: str, *, adapters: Adapters) -> str | None:
    from harness.hooks import answered_questions, artifact_check
    from harness.shared import allowed_paths

    path = allowed_paths.payload_path_of(transcript, adapters)
    questions = artifact_check.page_questions(path, adapters) if path else []
    return answered_questions.render(questions) if questions else None


def message_problems(path: str) -> list[str]:
    from harness.adapters import module_io

    with open(path, encoding=text_lines.UTF8) as handle:
        text = handle.read()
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


if __name__ == "__main__":
    main()
