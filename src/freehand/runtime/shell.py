"""Platform adapters for the Bash tool. Keep this module usable in the standalone runtime."""
from __future__ import annotations

import base64
import os
import shutil
import signal
import subprocess
from pathlib import Path


def find_git_bash() -> str | None:
    if os.name != "nt":
        return shutil.which("bash") or shutil.which("sh")
    explicit = os.environ.get("FREEHAND_BASH")
    if explicit:
        candidate = Path(explicit)
        return str(candidate) if candidate.is_absolute() and candidate.is_file() else None
    roots = [Path(git).parent.parent for git in [shutil.which("git.exe")] if git]
    for name in ("ProgramW6432", "ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA"):
        value = os.environ.get(name)
        if value:
            roots.append(Path(value) / ("Programs/Git" if name == "LOCALAPPDATA" else "Git"))
    for root in roots:
        candidate = root / "bin" / "bash.exe"
        if candidate.is_absolute() and candidate.is_file():
            return str(candidate)
    return None


def find_powershell(*, prefer_pwsh: bool = True) -> str | None:
    if os.name != "nt":
        return shutil.which("pwsh")
    explicit = os.environ.get("FREEHAND_POWERSHELL")
    if explicit:
        candidate = Path(explicit)
        return str(candidate) if candidate.is_absolute() and candidate.is_file() else None
    candidates: list[Path] = []
    if prefer_pwsh:
        for name in ("pwsh.exe", "pwsh"):
            found = shutil.which(name)
            if found:
                candidates.append(Path(found))
        for env_name in ("ProgramW6432", "ProgramFiles"):
            base = os.environ.get(env_name)
            if base:
                candidates.append(Path(base) / "PowerShell" / "7" / "pwsh.exe")
    for name in ("powershell.exe", "powershell"):
        found = shutil.which(name)
        if found:
            candidates.append(Path(found))
    sysroot = Path(os.environ.get("SystemRoot", r"C:\Windows"))
    candidates.append(sysroot / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe")
    for candidate in candidates:
        if candidate.is_absolute() and candidate.is_file():
            return str(candidate)
    return None


def is_powershell(argv: list[str]) -> bool:
    if not argv:
        return False
    return Path(argv[0]).stem.lower() in ("powershell", "pwsh")


def windows_shells(preferred: str | None = None) -> dict:
    ps = find_powershell()
    bash = find_git_bash()
    mode = (preferred or os.environ.get("FREEHAND_SHELL") or "auto").strip().lower()
    if mode in ("powershell", "pwsh"):
        active = "powershell" if ps else ("bash" if bash else "none")
    elif mode == "bash":
        active = "bash" if bash else "none"
    else:
        active = "bash" if bash else ("powershell" if ps else "none")
    return {"mode": mode, "active": active, "powershell": ps or "", "bash": bash or ""}


def powershell_command(command: str, *, exe: str | None = None, interactive: bool = False) -> list[str]:
    binary = exe or find_powershell()
    if not binary:
        raise FileNotFoundError("PowerShell was not found. Set FREEHAND_POWERSHELL or install PowerShell.")
    if interactive:
        return [binary, "-NoLogo", "-ExecutionPolicy", "Bypass"]
    return [binary, "-NoLogo", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", command]


def _encode_ps(script: str) -> str:
    return base64.b64encode(script.encode("utf-16-le")).decode("ascii")


def bash_command(command: str, *, fallback: bool = False, preferred: str | None = None) -> list[str]:
    if os.name != "nt":
        shell = (shutil.which("bash") or shutil.which("sh") or "bash") if fallback else "bash"
        return [shell, "-lc", command]

    mode = (preferred or os.environ.get("FREEHAND_SHELL") or "auto").strip().lower()
    if mode in ("powershell", "pwsh"):
        return powershell_command(command, exe=find_powershell(prefer_pwsh=True))
    if mode == "bash":
        bash = find_git_bash()
        if bash:
            return [bash, "--noprofile", "--norc", "-c", command]
        raise FileNotFoundError("Git Bash was not found. Install Git for Windows or set FREEHAND_BASH to its bash.exe.")

    # Auto mode: honor explicit FREEHAND_BASH first, otherwise use Git Bash when available and seamlessly
    # fall back to native PowerShell so Git Bash is no longer a hard requirement on Windows.
    if os.environ.get("FREEHAND_BASH"):
        bash = find_git_bash()
        if bash:
            return [bash, "--noprofile", "--norc", "-c", command]
    bash = find_git_bash()
    if bash:
        # Git Bash's non-login shell respects the caller's cwd even when a profile would change it.
        return [bash, "--noprofile", "--norc", "-c", command]
    ps = find_powershell()
    if ps:
        return powershell_command(command, exe=ps)
    raise FileNotFoundError("Neither PowerShell nor Git Bash was found on this Windows machine.")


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
    if is_powershell(argv):
        # Park PowerShell until assigned to the Windows Job Object, force UTF-8 I/O, and propagate exit codes.
        body = (
            "$null = [Console]::In.ReadLine()\n"
            "$__fhUtf8 = New-Object System.Text.UTF8Encoding($false)\n"
            "[Console]::InputEncoding = $__fhUtf8\n"
            "[Console]::OutputEncoding = $__fhUtf8\n"
            "$OutputEncoding = $__fhUtf8\n"
            "$global:LASTEXITCODE = 0\n"
            f"{argv[-1]}\n"
            "if (-not $?) {\n"
            "  if ($null -ne $LASTEXITCODE -and $LASTEXITCODE -ne 0) { exit $LASTEXITCODE }\n"
            "  exit 1\n"
            "}\n"
            "if ($null -ne $LASTEXITCODE -and $LASTEXITCODE -ne 0) { exit $LASTEXITCODE }\n"
        )
        prefix = [arg for arg in argv[:-2]] if len(argv) >= 2 and argv[-2] == "-Command" else list(argv[:-1])
        launch_argv = [*prefix, "-EncodedCommand", _encode_ps(body)]
    else:
        # Keep Bash parked until it has joined the job so even the first user command is tracked.
        command = "IFS= read -r ready || exit 125\nexec </dev/null\n" + argv[-1]
        launch_argv = [*argv[:-1], command]
    try:
        proc = subprocess.Popen(launch_argv, stdin=subprocess.PIPE, **detached_options(), **options)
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
