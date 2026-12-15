"""Platform adapters for the Bash tool. Keep this module usable in the standalone runtime."""
from __future__ import annotations

import os
import shutil
import signal
import subprocess
from pathlib import Path


def bash_command(command: str, *, fallback: bool = False) -> list[str]:
    if os.name != "nt":
        shell = (shutil.which("bash") or shutil.which("sh") or "bash") if fallback else "bash"
        return [shell, "-lc", command]

    explicit = os.environ.get("FREEHAND_BASH")
    roots = [Path(git).parent.parent for git in [shutil.which("git.exe")] if git]
    for name in ("ProgramW6432", "ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA"):
        if value := os.environ.get(name):
            roots.append(Path(value) / ("Programs/Git" if name == "LOCALAPPDATA" else "Git"))
    candidates = [Path(explicit)] if explicit else [root / "bin" / "bash.exe" for root in roots]
    for candidate in candidates:
        if candidate.is_absolute() and candidate.is_file():
            # Git Bash's non-login shell respects the caller's cwd even when a profile would change it.
            return [str(candidate), "--noprofile", "--norc", "-c", command]
    raise FileNotFoundError("Git Bash was not found. Install Git for Windows or set FREEHAND_BASH to its bash.exe.")


def detached_options() -> dict:
    if os.name == "nt":
        return {"creationflags": subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP}
    return {"start_new_session": True}


def launch_bash(argv: list[str], **options) -> subprocess.Popen:
    if os.name != "nt":
        return subprocess.Popen(argv, stdin=subprocess.DEVNULL, **detached_options(), **options)
    try:
        from .windows_job import Job
    except ImportError:   # standalone runtime
        from windows_job import Job
    job = Job()
    # Keep Bash parked until it has joined the job so even the first user command is tracked.
    command = "IFS= read -r ready || exit 125\nexec </dev/null\n" + argv[-1]
    try:
        proc = subprocess.Popen([*argv[:-1], command], stdin=subprocess.PIPE, **detached_options(), **options)
    except BaseException:
        job.close()
        raise
    try:
        job.assign(int(proc._handle))
        proc._freehand_job = job
        proc.stdin.write(b"\n")
        proc.stdin.close()
    except BaseException:
        proc.stdin.close()
        proc.wait()
        job.close()
        raise
    return proc


def release_process(proc: subprocess.Popen) -> None:
    job = getattr(proc, "_freehand_job", None)
    if job is not None:
        job.close()


def stop_process(proc: subprocess.Popen, *, graceful: bool = False) -> None:
    job = getattr(proc, "_freehand_job", None)
    if job is not None:
        job.terminate()
        return
    if os.name == "nt":
        if proc.poll() is not None:
            return
        try:
            taskkill = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "taskkill.exe"
            subprocess.run([str(taskkill), "/F", "/T", "/PID", str(proc.pid)], check=True, timeout=3,
                           stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                           creationflags=subprocess.CREATE_NO_WINDOW)
        except (OSError, subprocess.SubprocessError):
            if proc.poll() is None:
                proc.kill()
        return
    try:
        if graceful:
            os.killpg(proc.pid, signal.SIGTERM)
            proc.wait(2)
        else:
            os.killpg(proc.pid, signal.SIGKILL)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    except (ProcessLookupError, PermissionError):
        pass
