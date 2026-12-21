"""Advisory locks shared by the agent, desktop, and standalone CLI."""
from __future__ import annotations

import contextlib
import os
from pathlib import Path
from typing import Iterator

if os.name == "nt":
    import ctypes
    import hashlib
    import threading
    from ctypes import wintypes

    _owned = threading.local()
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateMutexW.argtypes = (wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR)
    kernel.CreateMutexW.restype = wintypes.HANDLE
    kernel.WaitForSingleObject.argtypes = (wintypes.HANDLE, wintypes.DWORD)
    kernel.WaitForSingleObject.restype = wintypes.DWORD
    kernel.ReleaseMutex.argtypes = (wintypes.HANDLE,)
    kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
else:
    import fcntl


@contextlib.contextmanager
def lock(path: Path, *, blocking: bool = True, probe: bool = False) -> Iterator[None]:
    """Lock a path until exit. Probes are read-only on disk and do not need exclusive access on POSIX."""
    if os.name == "nt":
        # A named mutex releases on process exit and keeps no handle inside a session being moved to Trash.
        key = hashlib.sha256(os.path.normcase(path.resolve()).encode("utf-8")).hexdigest()
        # Windows mutexes are recursive. A second writer or probe on this thread must still see a busy session.
        owned = vars(_owned)
        if not blocking and key in owned:
            raise BlockingIOError("This thread already holds this lock.")
        handle = kernel.CreateMutexW(None, False, "Local\\Freehand-" + key)
        if not handle:
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            result = kernel.WaitForSingleObject(handle, 0xffffffff if blocking else 0)
            if result == 0x102:
                raise BlockingIOError("Another Freehand process holds this lock.")
            if result not in (0, 0x80):  # acquired, including recovery after a previous process exited
                raise ctypes.WinError(ctypes.get_last_error())
            owned[key] = owned.get(key, 0) + 1
            try:
                yield
            finally:
                owned[key] -= 1
                if not owned[key]:
                    del owned[key]
                kernel.ReleaseMutex(handle)
        finally:
            kernel.CloseHandle(handle)
    else:
        with path.open("rb" if probe else "a+b") as stream:
            mode = fcntl.LOCK_SH if probe else fcntl.LOCK_EX
            fcntl.flock(stream, mode if blocking else mode | fcntl.LOCK_NB)
            yield
