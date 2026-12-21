"""Git for Windows machines that have none: MinGit, downloaded once on request into $FREEHAND_HOME/tools.

Undo (snapshots.py) and the Git panel run `git`, and people who are not developers rarely install Git for Windows,
so on their machines undo was silently off. The archive is pinned by size and SHA-256, which makes any mirror as
trustworthy as the origin; the domestic mirrors come first because GitHub downloads are slow or blocked for many
users. A copy of the same archive placed at $FREEHAND_HOME/tools/<ARCHIVE> (or named by FREEHAND_MINGIT_ZIP) is
used instead of the network, for machines on an intranet.

A Git the machine already has always wins: the downloaded one is only put on PATH when `git` is not found.
"""
from __future__ import annotations

import contextlib
import hashlib
import http.client
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import threading
from typing import Any, Callable
from urllib.request import Request, urlopen
import zipfile

from freehand.runtime import auth, filelock

VERSION = "2.56.1.2"
TAG = "v2.56.1.windows.2"
ARCHIVE = f"MinGit-{VERSION}-64-bit.zip"
SIZE = 52_686_313
SHA256 = "e9a9cad9be796c049d2bf709aadb728d85615011675b8e0c67548bda66f30d28"
SOURCES = (
    f"https://registry.npmmirror.com/-/binary/git-for-windows/{TAG}/{ARCHIVE}",
    f"https://mirrors.huaweicloud.com/git-for-windows/{TAG}/{ARCHIVE}",
    f"https://github.com/git-for-windows/git/releases/download/{TAG}/{ARCHIVE}",
)
# The pinned archive unpacks to about 128 MB; anything far larger is not that archive.
MAX_EXTRACTED = 512 * 1024 * 1024
BLOCK = 256 * 1024


class Failed(Exception):
    """An install that did not finish; the message is a code the page translates."""


class Cancelled(Exception):
    pass


def supported() -> bool:
    return os.name == "nt"


def offer_install() -> bool:
    return supported() and not shutil.which("git")


def tools_dir() -> Path:
    return auth.home() / "tools"


def root() -> Path:
    return tools_dir() / "mingit"


def bin_dir() -> Path:
    return root() / "cmd"


def installed() -> bool:
    return (root() / "ready").is_file() and (bin_dir() / "git.exe").is_file()


def _same(a: str | Path, b: str | Path) -> bool:
    return os.path.normcase(os.path.abspath(str(a))) == os.path.normcase(os.path.abspath(str(b)))


def _path_entries() -> list[str]:
    return os.environ["PATH"].split(os.pathsep) if "PATH" in os.environ else []


def activate() -> bool:
    """Put the downloaded Git on PATH when the machine has no Git of its own. Returns whether it is in use.

    Changing os.environ reaches every git call this process makes (snapshots, the Git panel) and the shells it
    starts, so nothing that runs `git` needs to know where it came from."""
    if not supported() or not installed():
        return False
    folder = bin_dir()
    git = shutil.which("git")
    if git:
        return _same(Path(git).parent, folder)
    if any(p and _same(p, folder) for p in _path_entries()):
        return True
    os.environ["PATH"] = os.pathsep.join([str(folder), *_path_entries()])
    return True


def deactivate() -> None:
    folder = bin_dir()
    entries = _path_entries()
    if entries and _same(entries[0], folder):
        os.environ["PATH"] = os.pathsep.join(entries[1:])


def _version(git: str) -> str:
    try:
        out = subprocess.run([git, "--version"], capture_output=True, encoding="utf-8", errors="replace", timeout=5)
    except (OSError, subprocess.SubprocessError):
        return ""
    return out.stdout.strip() if out.returncode == 0 else ""


def offline_archive() -> Path | None:
    """An explicit offline source must never silently fall back to a network request."""
    named = os.environ.get("FREEHAND_MINGIT_ZIP")
    if named:
        return Path(named)
    path = tools_dir() / ARCHIVE
    return path if path.is_file() else None


def _digest(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as f:
        while block := f.read(1024 * 1024):
            digest.update(block)
    return digest.hexdigest()


def _valid(path: Path) -> bool:
    try:
        return path.is_file() and path.stat().st_size == SIZE and _digest(path) == SHA256
    except OSError:
        return False


class Installer:
    """One download at a time, in a thread of its own; the page polls snapshot() for progress."""

    def __init__(self, sources: tuple[str, ...] | None = None, opener: Callable[..., Any] = urlopen) -> None:
        self.sources = sources
        self.opener = opener
        self.lock = threading.Lock()
        self.stop = threading.Event()
        self.thread: threading.Thread | None = None
        self.state: dict[str, Any] = {"state": "idle", "current": 0, "total": SIZE, "error": ""}

    def snapshot(self) -> dict[str, Any]:
        with self.lock:
            return dict(self.state)

    def busy(self) -> bool:
        return bool(self.thread and self.thread.is_alive())

    def _set(self, **changes: Any) -> None:
        with self.lock:
            self.state.update(changes)

    def start(self, *, offline: bool = False) -> dict[str, Any]:
        if not supported():
            raise ValueError("MinGit is only needed on Windows.")
        with self.lock:
            if self.thread and self.thread.is_alive():
                return dict(self.state)
            self.stop.clear()
            local = offline_archive()
            if offline and local is None:
                local = tools_dir() / ARCHIVE
            state = "verifying" if local else "downloading"
            self.state = {"state": state, "current": 0, "total": SIZE, "error": ""}
            self.thread = threading.Thread(target=self._run, args=(local,), name="freehand-mingit", daemon=True)
            self.thread.start()
            return dict(self.state)

    def cancel(self) -> dict[str, Any]:
        self.stop.set()
        return self.snapshot()

    def wait(self, timeout: float | None = None) -> dict[str, Any]:
        if self.thread:
            self.thread.join(timeout)
        return self.snapshot()

    def _run(self, local: Path | None) -> None:
        try:
            tools = tools_dir()
            tools.mkdir(parents=True, exist_ok=True)
            with filelock.lock(tools / "mingit.lock", blocking=False):
                if not installed():
                    self._install(local)
                activate()
        except Cancelled:
            self._set(state="cancelled")
        except Failed as exc:
            self._set(state="error", error=str(exc))
        except BlockingIOError:
            self._set(state="error", error="busy")
        except OSError:
            self._set(state="error", error="storage")
        else:
            self._set(state="done", current=SIZE)

    def _check(self) -> None:
        if self.stop.is_set():
            raise Cancelled()

    def _install(self, local: Path | None) -> None:
        tools = tools_dir()
        with tempfile.TemporaryDirectory(dir=tools, prefix="mingit-") as temp:
            if local is not None:
                # The source can be on a shared drive. Extract only the private copy we actually checked.
                archive = Path(temp) / ARCHIVE
                if not local.is_file() or local.stat().st_size != SIZE:
                    raise Failed("offline")
                shutil.copyfile(local, archive)
                if not _valid(archive):
                    raise Failed("offline")
            else:
                archive = self._download(tools / (ARCHIVE + ".part"))
            self._check()
            self._set(state="extracting", current=SIZE)
            staging = Path(temp) / "new"
            try:
                _extract(archive, staging, self._check)
            except Failed:
                if local is None:
                    archive.unlink(missing_ok=True)
                raise
            self._check()
            (staging / "ready").write_text(VERSION + "\n", encoding="utf-8")
            if root().exists():
                root().rename(Path(temp) / "old")
            staging.replace(root())
        if local is None:
            with contextlib.suppress(OSError):
                archive.unlink(missing_ok=True)

    def _download(self, part: Path) -> Path:
        """Resumes a paused or broken download (Range), trying each source in turn; the result is verified."""
        for url in self.sources if self.sources is not None else SOURCES:
            self._check()
            if _valid(part):
                break
            offset = part.stat().st_size if part.exists() else 0
            if offset >= SIZE:
                part.unlink()
                offset = 0
            headers = {"User-Agent": "FreeHand-Plus", **({"Range": f"bytes={offset}-"} if offset else {})}
            self._set(state="downloading", current=offset)
            try:
                stream = self.opener(Request(url, headers=headers), timeout=25)
            except (OSError, http.client.HTTPException):
                self._check()
                continue
            with stream as response:
                self._check()
                status = getattr(response, "status", 200)
                if status == 200:
                    offset = 0
                elif status != 206 or not str(response.headers.get("Content-Range", "")).startswith(
                        f"bytes {offset}-"):
                    continue
                with part.open("ab" if offset else "wb") as out:
                    while True:
                        try:
                            block = response.read(BLOCK)
                        except (OSError, http.client.HTTPException):
                            break
                        self._check()
                        if not block:
                            break
                        offset += len(block)
                        if offset > SIZE:
                            break
                        out.write(block)
                        self._set(current=offset)
            self._check()
            if _valid(part):
                break
            if offset >= SIZE:                       # complete but wrong: never resume onto it
                part.unlink(missing_ok=True)
        else:
            raise Failed("download")
        return part


def _extract(archive: Path, target: Path, check: Callable[[], None]) -> None:
    target.mkdir(parents=True)
    base = target.resolve()
    try:
        with zipfile.ZipFile(archive) as package:
            members = package.infolist()
            if sum(m.file_size for m in members) > MAX_EXTRACTED:
                raise Failed("extract")
            for member in members:
                check()
                dest = (target / member.filename).resolve()
                if dest != base and base not in dest.parents:
                    raise Failed("extract")
                package.extract(member, target)
    except (zipfile.BadZipFile, NotImplementedError, RuntimeError):
        raise Failed("extract") from None
    if not (target / "cmd" / "git.exe").is_file():
        raise Failed("extract")


INSTALLER = Installer()


def status() -> dict[str, Any]:
    job = INSTALLER.snapshot()
    git = shutil.which("git") if supported() else None
    bundled = bool(git) and installed() and _same(Path(git).parent, bin_dir())
    return {"supported": supported(), "git": git or "", "source": ("bundled" if bundled else "system") if git else "",
            "version": _version(git) if git else "", "installed": installed(), "pinned": VERSION,
            "size": SIZE, "offline": offline_archive() is not None, "job": job}


def remove() -> dict[str, Any]:
    if not supported():
        raise ValueError("MinGit is only available on Windows.")
    target = root()
    try:
        with INSTALLER.lock:
            if INSTALLER.busy():
                raise ValueError("Wait for the download to finish or cancel it first.")
            tools_dir().mkdir(parents=True, exist_ok=True)
            with filelock.lock(tools_dir() / "mingit.lock", blocking=False):
                if target.exists():
                    with tempfile.TemporaryDirectory(dir=tools_dir(), prefix="mingit-") as temp:
                        target.rename(Path(temp) / "removed")
                        deactivate()
                INSTALLER.state.update(state="idle", current=0, error="")
    except OSError:
        raise ValueError("Git is still in use. Stop running conversations and try again.") from None
    return status()


def mutate(data: dict) -> dict[str, Any]:
    operation = data.get("operation")
    if operation == "install":
        INSTALLER.start(offline=data.get("offline") is True)
    elif operation == "cancel":
        INSTALLER.cancel()
    elif operation == "remove":
        return remove()
    else:
        raise ValueError("Unknown operation.")
    return status()
