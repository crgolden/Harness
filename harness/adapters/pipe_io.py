import os
import socket
import stat
from typing import BinaryIO, Final, cast

from harness.shared import os_names, pipe_paths

KERNEL32 = "kernel32"
ADVAPI32 = "advapi32"
OPEN_MODE: Final = "r+b"
SOCKET_MODE: Final = "rwb"
UNBUFFERED: Final = 0
SE_KERNEL_OBJECT = 6
OWNER_SECURITY_INFORMATION = 1
TOKEN_QUERY = 8
TOKEN_OWNER = 4
SUCCEEDED = 0
TOKEN_OWNER_BUFFER = 256
SID_FIELD = 0
PEER_CREDENTIALS_OPTION = "SO_PEERCRED"


def has_folder() -> bool:
    return pipe_paths.has_folder(os.name, os.environ)


def pipe_path(name: str) -> str:
    return pipe_paths.pipe_path(name, os.name, os.environ)


if os_names.ON_WINDOWS:

    def wait_for(name: str, milliseconds: int) -> bool:
        import ctypes
        from ctypes import wintypes

        kernel32 = ctypes.WinDLL(KERNEL32, use_last_error=True)
        kernel32.WaitNamedPipeW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD]
        kernel32.WaitNamedPipeW.restype = wintypes.BOOL
        return bool(kernel32.WaitNamedPipeW(pipe_path(name), milliseconds))

    def open_pipe(name: str) -> BinaryIO:
        return open(pipe_path(name), OPEN_MODE, buffering=UNBUFFERED)

    def owned_by_this_account(pipe: BinaryIO) -> bool:
        import ctypes
        import msvcrt
        from ctypes import wintypes

        kernel32 = ctypes.WinDLL(KERNEL32, use_last_error=True)
        advapi32 = ctypes.WinDLL(ADVAPI32, use_last_error=True)
        advapi32.GetSecurityInfo.argtypes = [
            wintypes.HANDLE,
            ctypes.c_int,
            wintypes.DWORD,
            ctypes.POINTER(ctypes.c_void_p),
            ctypes.c_void_p,
            ctypes.c_void_p,
            ctypes.c_void_p,
            ctypes.POINTER(ctypes.c_void_p),
        ]
        advapi32.GetSecurityInfo.restype = wintypes.DWORD
        advapi32.OpenProcessToken.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE)]
        advapi32.OpenProcessToken.restype = wintypes.BOOL
        advapi32.GetTokenInformation.argtypes = [
            wintypes.HANDLE,
            ctypes.c_int,
            ctypes.c_void_p,
            wintypes.DWORD,
            ctypes.POINTER(wintypes.DWORD),
        ]
        advapi32.GetTokenInformation.restype = wintypes.BOOL
        advapi32.EqualSid.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        advapi32.EqualSid.restype = wintypes.BOOL
        kernel32.GetCurrentProcess.restype = wintypes.HANDLE
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        kernel32.LocalFree.argtypes = [ctypes.c_void_p]
        owner, descriptor = ctypes.c_void_p(), ctypes.c_void_p()
        handle = wintypes.HANDLE(msvcrt.get_osfhandle(pipe.fileno()))
        read = advapi32.GetSecurityInfo(
            handle,
            SE_KERNEL_OBJECT,
            OWNER_SECURITY_INFORMATION,
            ctypes.byref(owner),
            None,
            None,
            None,
            ctypes.byref(descriptor),
        )
        if read != SUCCEEDED:
            return False
        try:
            token = wintypes.HANDLE()
            if not advapi32.OpenProcessToken(kernel32.GetCurrentProcess(), TOKEN_QUERY, ctypes.byref(token)):
                return False
            try:
                default_owner = ctypes.create_string_buffer(TOKEN_OWNER_BUFFER)
                size = wintypes.DWORD()
                if not advapi32.GetTokenInformation(
                    token, TOKEN_OWNER, default_owner, TOKEN_OWNER_BUFFER, ctypes.byref(size)
                ):
                    return False
                sid = ctypes.cast(default_owner, ctypes.POINTER(ctypes.c_void_p))[SID_FIELD]
                return bool(advapi32.EqualSid(owner, sid))
            finally:
                kernel32.CloseHandle(token)
        finally:
            kernel32.LocalFree(descriptor)

else:

    def wait_for(name: str, _milliseconds: int) -> bool:
        try:
            return stat.S_ISSOCK(os.stat(pipe_path(name)).st_mode)
        except OSError:
            return False

    def open_pipe(name: str) -> BinaryIO:
        connection = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            connection.connect(pipe_path(name))
            return cast(BinaryIO, connection.makefile(SOCKET_MODE, buffering=UNBUFFERED))
        finally:
            connection.close()

    def peer_owner(connection: socket.socket) -> int:
        option = getattr(socket, PEER_CREDENTIALS_OPTION, None)
        if option is None:
            return os.stat(connection.getpeername()).st_uid
        return pipe_paths.peer_uid(connection.getsockopt(socket.SOL_SOCKET, option, pipe_paths.PEER_CREDENTIALS.size))

    def owned_by_this_account(pipe: BinaryIO) -> bool:
        connection = socket.fromfd(pipe.fileno(), socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            return peer_owner(connection) == os.geteuid()
        finally:
            connection.close()
