"""Windows process-tree cancellation for Git Bash and every child it starts."""
from __future__ import annotations

import ctypes
import os
import threading
from ctypes import wintypes

if os.name == "nt":
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateJobObjectW.argtypes = (wintypes.LPVOID, wintypes.LPCWSTR)
    kernel.CreateJobObjectW.restype = wintypes.HANDLE
    kernel.AssignProcessToJobObject.argtypes = (wintypes.HANDLE, wintypes.HANDLE)
    kernel.TerminateJobObject.argtypes = (wintypes.HANDLE, wintypes.UINT)
    kernel.CloseHandle.argtypes = (wintypes.HANDLE,)


class Job:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.handle = kernel.CreateJobObjectW(None, None)
        if not self.handle:
            raise ctypes.WinError(ctypes.get_last_error())

    def assign(self, process: int) -> None:
        if not kernel.AssignProcessToJobObject(self.handle, process):
            raise ctypes.WinError(ctypes.get_last_error())

    def terminate(self) -> None:
        with self.lock:
            if self.handle:
                kernel.TerminateJobObject(self.handle, 1)

    def close(self) -> None:
        with self.lock:
            if self.handle:
                kernel.CloseHandle(self.handle)
                self.handle = None
