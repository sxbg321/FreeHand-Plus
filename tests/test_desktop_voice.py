"""Offline tests for the optional Windows speech worker. No microphones or external requests."""
import hashlib
import importlib.util
import io
from pathlib import Path
import threading

import pytest


@pytest.fixture()
def voice():
    path = Path(__file__).parents[1] / "desktop/webview2/voice.py"
    spec = importlib.util.spec_from_file_location("voice", path)
    worker = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(worker)
    return worker


@pytest.mark.parametrize("resume", [True, False])
def test_voice_resume_or_restart_when_range_is_ignored(tmp_path, voice, monkeypatch, resume):
    pack = tmp_path / "engine.whl"
    part = pack.with_suffix(".part")
    part.write_bytes(b"abc")
    checksum = hashlib.sha256(b"abcdef").hexdigest()

    def download(request, timeout):
        assert request.headers["Range"] == "bytes=3-"
        reply = io.BytesIO(b"def" if resume else b"abcdef")
        reply.status = 206 if resume else 200
        reply.headers = {"Content-Range": "bytes 3-5/6"}
        return reply

    monkeypatch.setattr(voice, "urlopen", download)
    voice.fetch(pack, 6, checksum, ["https://example.invalid/test"], lambda n: None)
    assert pack.read_bytes() == b"abcdef"
    assert not part.exists()
    voice.fetch(pack, 6, checksum, [], lambda n: pytest.fail("downloaded twice"))


def test_voice_rejects_corrupt_download_and_tampered_install(tmp_path, voice, monkeypatch):
    monkeypatch.chdir(tmp_path)
    pack = Path("engine.whl")
    reply = io.BytesIO(b"wrong")
    reply.status = 200
    monkeypatch.setattr(voice, "urlopen", lambda *a, **kw: reply)
    monkeypatch.setattr(voice, "FILES", {pack.name: (5, "0" * 64, ["https://example.invalid/test"])})
    with pytest.raises(OSError):
        voice.install()
    assert not pack.exists() and not Path("ready").exists()
    Path("ready").touch()
    pack.write_bytes(b"wrong")
    with pytest.raises(ValueError, match="repair"):
        voice.recognizer()
    assert not Path("ready").exists() and not Path("runtime").exists()


def test_voice_input_buffers_and_release(voice, monkeypatch):
    class Device:
        closed = reset = False
        headers = []

        def waveInOpen(self, *args):
            return 0

        def waveInPrepareHeader(self, device, header, size):
            assert size == voice.ct.sizeof(voice.Header)
            self.headers.append(header._obj)
            return 0

        def waveInAddBuffer(self, device, header, size):
            header._obj.flags = 0
            return 0

        def waveInStart(self, device):
            self.headers[0].flags = 1
            self.headers[0].used = 3200
            return 0

        def waveInReset(self, device):
            self.reset = True
            self.headers[1].used = 20

        def waveInUnprepareHeader(self, device, header, size):
            assert self.reset
            self.headers.remove(header._obj)

        def waveInClose(self, device):
            self.closed = True

    device = Device()
    monkeypatch.setattr(voice.ct, "WinDLL", lambda name: device, raising=False)
    stop = threading.Event()
    chunks = voice.microphone(stop)
    assert len(next(chunks)) == 3200
    stop.set()
    assert list(chunks) == [bytes(20)]
    assert device.closed and not device.headers
