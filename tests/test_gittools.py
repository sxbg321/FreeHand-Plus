"""Offline tests for the MinGit download that turns undo on for Windows machines without Git (freehand.plus)."""
from __future__ import annotations

import hashlib
import io
import os
from pathlib import Path
import subprocess
import zipfile

import pytest

from freehand import snapshots
from freehand.plus import gittools
import test_workbench as wb

client = wb.client


def make_archive(extra: dict[str, bytes] | None = None) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("cmd/git.exe", b"not really git")
        z.writestr("LICENSE.txt", b"GPLv2")
        for name, data in (extra or {}).items():
            z.writestr(name, data)
    return buf.getvalue()


@pytest.fixture()
def pinned(monkeypatch):
    """The pinned archive replaced by a small one, on a machine that counts as Windows."""
    data = make_archive()
    monkeypatch.setattr(gittools, "SIZE", len(data))
    monkeypatch.setattr(gittools, "SHA256", hashlib.sha256(data).hexdigest())
    monkeypatch.setattr(gittools, "supported", lambda: True)
    monkeypatch.delenv("FREEHAND_MINGIT_ZIP", raising=False)
    return data


class Response:
    def __init__(self, body: bytes, status: int = 200, headers: dict | None = None, fail_after: int | None = None):
        self.body, self.status, self.headers = io.BytesIO(body), status, headers or {}
        self.fail_after = fail_after
        self.sent = 0

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def read(self, n):
        if self.fail_after is not None and self.sent >= self.fail_after:
            raise ConnectionResetError("dropped")
        block = self.body.read(min(n, self.fail_after - self.sent) if self.fail_after is not None else n)
        self.sent += len(block)
        return block


def opener(routes):
    """routes: url -> function(request) returning a Response or raising; every request is recorded."""
    seen = []

    def open_(request, timeout=None):
        seen.append((request.full_url, request.get_header("Range")))
        return routes[request.full_url](request)
    open_.seen = seen
    return open_


def test_download_verifies_installs_and_activates(pinned, monkeypatch, tmp_path):
    empty = tmp_path / "empty-path"
    empty.mkdir()
    monkeypatch.setenv("PATH", str(empty))
    monkeypatch.setattr(gittools.shutil, "which", lambda name: None)
    fetch = opener({"https://a": lambda r: Response(pinned)})
    job = gittools.Installer(sources=("https://a",), opener=fetch)
    job.start()
    assert job.wait(10)["state"] == "done"
    assert gittools.installed()
    assert (gittools.bin_dir() / "git.exe").read_bytes() == b"not really git"
    assert os.environ["PATH"].split(os.pathsep)[0] == str(gittools.bin_dir())
    assert not list(gittools.tools_dir().glob("*.part"))          # the downloaded archive is not kept
    gittools.deactivate()
    assert str(gittools.bin_dir()) not in os.environ["PATH"]


def test_a_broken_download_resumes_from_the_next_source(pinned):
    half = len(pinned) // 2

    def resumed(request):
        start = int(request.get_header("Range").split("=")[1].rstrip("-"))
        return Response(pinned[start:], 206, {"Content-Range": f"bytes {start}-{len(pinned) - 1}/{len(pinned)}"})
    fetch = opener({"https://a": lambda r: Response(pinned, fail_after=half), "https://b": resumed})
    job = gittools.Installer(sources=("https://a", "https://b"), opener=fetch)
    job.start()
    assert job.wait(10)["state"] == "done", job.snapshot()
    assert fetch.seen == [("https://a", None), ("https://b", f"bytes={half}-")]


def test_a_wrong_archive_is_refused_and_not_resumed(pinned):
    wrong = bytes(len(pinned))                                    # right size, wrong content
    job = gittools.Installer(sources=("https://a",), opener=opener({"https://a": lambda r: Response(wrong)}))
    job.start()
    state = job.wait(10)
    assert state["state"] == "error" and state["error"] == "download"
    assert not gittools.installed()
    assert not (gittools.tools_dir() / (gittools.ARCHIVE + ".part")).exists()


def test_every_source_failing_is_a_download_error(pinned):
    def down(request):
        raise OSError("unreachable")
    job = gittools.Installer(sources=("https://a", "https://b"), opener=opener({"https://a": down, "https://b": down}))
    job.start()
    assert job.wait(10) == {"state": "error", "current": 0, "total": len(pinned), "error": "download"}


def test_an_offline_copy_is_used_without_the_network(pinned):
    gittools.tools_dir().mkdir(parents=True)
    (gittools.tools_dir() / gittools.ARCHIVE).write_bytes(pinned)

    def never(request):
        raise AssertionError("the network was used")
    job = gittools.Installer(sources=("https://a",), opener=opener({"https://a": never}))
    assert gittools.status()["offline"]
    job.start()
    assert job.wait(10)["state"] == "done"
    assert (gittools.tools_dir() / gittools.ARCHIVE).exists()   # the person's own copy is left in place


@pytest.mark.parametrize("problem", ["missing", "truncated", "corrupt"])
def test_offline_install_never_falls_back_to_a_mirror(pinned, problem, monkeypatch, tmp_path):
    local = tmp_path / "离线.zip"
    if problem != "missing":
        local.write_bytes(pinned[:-1] if problem == "truncated" else bytes(len(pinned)))
        monkeypatch.setenv("FREEHAND_MINGIT_ZIP", str(local))
    fetch = opener({"https://a": lambda r: Response(pinned)})
    job = gittools.Installer(sources=("https://a",), opener=fetch)
    monkeypatch.setattr(gittools, "INSTALLER", job)
    gittools.mutate({"operation": "install", "offline": True})
    assert job.wait(10)["error"] == "offline"
    assert not fetch.seen and not gittools.installed()


def test_another_service_cannot_remove_or_publish_while_installing(pinned, monkeypatch):
    gittools.tools_dir().mkdir(parents=True)
    job = gittools.Installer(sources=())
    monkeypatch.setattr(gittools, "INSTALLER", job)
    with gittools.filelock.lock(gittools.tools_dir() / "mingit.lock"):
        job.start()
        assert job.wait(10)["error"] == "busy"
        with pytest.raises(ValueError):
            gittools.remove()


def test_pausing_keeps_the_partial_download(pinned):
    job = gittools.Installer(sources=("https://a",))
    half = len(pinned) // 2

    class PausingResponse(Response):
        def read(self, n):
            if self.sent:
                job.cancel()
            return super().read(half)

    job.opener = opener({"https://a": lambda r: PausingResponse(pinned)})
    job.start()
    assert job.wait(10)["state"] == "cancelled"
    assert not gittools.installed()
    assert (gittools.tools_dir() / (gittools.ARCHIVE + ".part")).read_bytes() == pinned[:half]
    job.opener = opener({"https://a": lambda r: Response(pinned)})  # server ignores Range
    job.start()
    assert job.wait(10)["state"] == "done"
    assert job.opener.seen == [("https://a", f"bytes={half}-")]


def test_an_archive_escaping_its_folder_is_refused(pinned, monkeypatch, tmp_path):
    evil = make_archive({"../outside.txt": b"x"})
    monkeypatch.setattr(gittools, "SIZE", len(evil))
    monkeypatch.setattr(gittools, "SHA256", hashlib.sha256(evil).hexdigest())
    job = gittools.Installer(sources=("https://a",), opener=opener({"https://a": lambda r: Response(evil)}))
    job.start()
    assert job.wait(10)["error"] == "extract"
    assert not (gittools.tools_dir() / "outside.txt").exists()
    assert not list(gittools.tools_dir().glob("mingit-*"))


def test_the_machines_own_git_wins(pinned, monkeypatch):
    gittools.bin_dir().mkdir(parents=True)
    (gittools.bin_dir() / "git.exe").write_bytes(b"x")
    (gittools.root() / "ready").write_text("1")
    before = os.environ.get("PATH", "")
    monkeypatch.setattr(gittools.shutil, "which", lambda name: r"C:\Program Files\Git\cmd\git.exe")
    assert gittools.activate() is False
    assert os.environ.get("PATH", "") == before


def test_nothing_happens_off_windows(monkeypatch):
    monkeypatch.setattr(gittools, "supported", lambda: False)
    assert gittools.activate() is False
    with pytest.raises(ValueError):
        gittools.Installer().start()
    with pytest.raises(ValueError):
        gittools.remove()


def test_remove_turns_it_off(pinned, monkeypatch, tmp_path):
    fetch = opener({"https://a": lambda r: Response(pinned)})
    monkeypatch.setattr(gittools, "INSTALLER", gittools.Installer(sources=("https://a",), opener=fetch))
    monkeypatch.setattr(gittools.shutil, "which", lambda name: None)
    monkeypatch.setenv("PATH", str(tmp_path))
    gittools.INSTALLER.start()
    gittools.INSTALLER.wait(10)
    assert gittools.installed()
    assert gittools.remove()["job"]["state"] == "idle"
    assert not gittools.installed() and not gittools.root().exists()
    assert str(gittools.bin_dir()) not in os.environ["PATH"]


def test_workbench_git_tools_endpoints(client, monkeypatch):
    monkeypatch.setattr(gittools, "supported", lambda: True)
    status, data = wb.get(client, "git-tools")
    assert status == 200
    assert data["supported"] and data["pinned"] == gittools.VERSION and data["job"]["state"] == "idle"
    status, data = wb.post(client, "git-tools", operation="nonsense")
    assert status == 400


def test_undo_comes_back_once_git_is_installed(tmp_path, monkeypatch):
    work = tmp_path / "work"
    work.mkdir()
    (work / "a.txt").write_text("one\n", encoding="utf-8")
    session_dir = tmp_path / "session"
    session_dir.mkdir()
    snaps = snapshots.Snapshots(session_dir, work)
    real = snapshots.GIT
    monkeypatch.setattr(snapshots, "GIT", ("git-that-is-not-installed", *real[1:]))
    assert snaps.checkpoint("first") is None
    assert snaps.disabled and "not installed" in snaps.disabled
    monkeypatch.setattr(snapshots, "GIT", real)                  # Git downloaded meanwhile
    commit = snaps.checkpoint("second")
    assert commit and snaps.disabled is None
    assert subprocess.run(["git", f"--git-dir={snaps.git_dir}", "cat-file", "-t", commit],
                          capture_output=True, text=True).stdout.strip() == "commit"


def test_page_offers_git_for_undo():
    web = Path(gittools.__file__).resolve().parents[1] / "web"
    assert '<script src="/gittools.js"></script>' in (web / "index.html").read_text(encoding="utf-8")
    script = (web / "gittools.js").read_text(encoding="utf-8")
    assert "/api/workbench/git-tools" in script and "window.freehandGitTools" in script
