import io
import os
import socket
import threading

from harness.shared import os_names

ONE_INSTANCE = 1
NO_ATTRIBUTES = 0
NOT_OVERLAPPED = False


if os_names.ON_WINDOWS:

    class PipeServer:
        def __init__(self, path: str, reply: bytes) -> None:
            import _winapi

            self.reply = reply
            self.handle = _winapi.CreateNamedPipe(
                path,
                _winapi.PIPE_ACCESS_DUPLEX,
                _winapi.PIPE_WAIT,
                ONE_INSTANCE,
                io.DEFAULT_BUFFER_SIZE,
                io.DEFAULT_BUFFER_SIZE,
                _winapi.NMPWAIT_WAIT_FOREVER,
                NO_ATTRIBUTES,
            )
            self.received = bytearray()
            self.thread = threading.Thread(target=self.serve)

        def serve(self) -> None:
            import _winapi

            _winapi.ConnectNamedPipe(self.handle, NOT_OVERLAPPED)
            data, _ = _winapi.ReadFile(self.handle, io.DEFAULT_BUFFER_SIZE)
            self.received.extend(data)
            _winapi.WriteFile(self.handle, self.reply)

        def close(self) -> None:
            import _winapi

            _winapi.CloseHandle(self.handle)

else:

    class PipeServer:
        def __init__(self, path: str, reply: bytes) -> None:
            self.path = path
            self.reply = reply
            self.listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            self.listener.bind(path)
            self.listener.listen(ONE_INSTANCE)
            self.received = bytearray()
            self.thread = threading.Thread(target=self.serve)

        def serve(self) -> None:
            accepted, _ = self.listener.accept()
            with accepted:
                self.received.extend(accepted.recv(io.DEFAULT_BUFFER_SIZE))
                accepted.sendall(self.reply)

        def close(self) -> None:
            self.listener.close()
            os.unlink(self.path)
