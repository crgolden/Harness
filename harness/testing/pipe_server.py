import _winapi
import threading

ONE_INSTANCE = 1
PIPE_BUFFER = 4096
DEFAULT_TIMEOUT = 0
NO_ATTRIBUTES = 0
NOT_OVERLAPPED = False


class PipeServer:
    def __init__(self, path: str, reply: bytes) -> None:
        self.reply = reply
        self.handle = _winapi.CreateNamedPipe(
            path,
            _winapi.PIPE_ACCESS_DUPLEX,
            _winapi.PIPE_WAIT,
            ONE_INSTANCE,
            PIPE_BUFFER,
            PIPE_BUFFER,
            DEFAULT_TIMEOUT,
            NO_ATTRIBUTES,
        )
        self.received = bytearray()
        self.thread = threading.Thread(target=self.serve)

    def serve(self) -> None:
        _winapi.ConnectNamedPipe(self.handle, NOT_OVERLAPPED)
        data, _ = _winapi.ReadFile(self.handle, PIPE_BUFFER)
        self.received.extend(data)
        _winapi.WriteFile(self.handle, self.reply)

    def close(self) -> None:
        _winapi.CloseHandle(self.handle)
