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


def test_voice_clean_and_join_segments_handles_cjk_english_and_tags(voice):
    assert voice.clean_text("<|zh|><|NEUTRAL|>测试一下，。") == "测试一下。"
    assert voice.clean_text("没有重复字。。") == "没有重复字。"
    assert voice.join_segments(["第一句。", "第二句。"]) == "第一句。第二句。"
    assert voice.join_segments(["Hello.", "World!"]) == "Hello. World!"
    assert voice.join_segments(["连接到", "API", "服务器。"]) == "连接到 API 服务器。"
    assert voice.join_segments(["", "  ", "<|ko|>"]) == ""


def test_voice_transcribe_vad_segmentation_preview_and_flush(voice, monkeypatch):
    events = []
    monkeypatch.setattr(voice, "emit", lambda **ev: events.append(ev))

    class FakeStream:
        def __init__(self):
            self.samples = []
            self.result = type("Result", (), {"text": ""})()

        def accept_waveform(self, sr, samples):
            assert sr == 16000
            self.samples.extend(samples)

    class FakeEngine:
        def __init__(self):
            self.calls = 0

        def create_stream(self):
            return FakeStream()

        def decode_stream(self, stream):
            self.calls += 1
            stream.result.text = "第一段。" if self.calls == 1 else "第二段。"

    class FakeVad:
        def __init__(self):
            self.queue = []
            self.buf = []
            self.speech = False

        def accept_waveform(self, samples):
            self.buf.extend(samples)
            self.speech = True
            if len(self.buf) >= 3200:
                self.queue.append(type("Seg", (), {"samples": list(self.buf)})())
                self.buf.clear()
                self.speech = False

        def empty(self):
            return not self.queue

        @property
        def front(self):
            return self.queue[0]

        def pop(self):
            self.queue.pop(0)

        def is_speech_detected(self):
            return self.speech

        @property
        def current_segment(self):
            return type("Seg", (), {"samples": list(self.buf)})()

        def flush(self):
            if self.buf:
                self.queue.append(type("Seg", (), {"samples": list(self.buf)})())
                self.buf.clear()

    pcm = (b"\x00\x04" * 1600)
    result = voice.transcribe((FakeEngine(), FakeVad()), [pcm, pcm, pcm])
    assert result == "第一段。第二段。"
    assert any("level" in e for e in events)
    assert any(e.get("text") == "第一段。" for e in events)


def test_voice_install_reuses_legacy_runtime_and_removes_v1(tmp_path, voice, monkeypatch):
    v1 = tmp_path / voice.LEGACY_DIR
    v2 = tmp_path / voice.PACK_DIR
    (v1 / "runtime").mkdir(parents=True)
    (v1 / "runtime" / "stub.py").write_text("ok", encoding="utf-8")
    (v1 / "old.onnx").write_bytes(b"legacy")
    v2.mkdir()
    monkeypatch.chdir(v2)

    digest = hashlib.sha256()
    digest.update(b"stub.py")
    digest.update(hashlib.sha256(b"ok").digest())
    monkeypatch.setattr(voice, "RUNTIME_SHA256", digest.hexdigest())

    model_bytes = b"sensevoice"
    model_sha = hashlib.sha256(model_bytes).hexdigest()
    monkeypatch.setattr(voice, "FILES", {
        "engine.whl": (99, "0" * 64, ["https://example.invalid/engine.whl"]),
        "model.int8.onnx": (len(model_bytes), model_sha, ["https://example.invalid/model.int8.onnx"]),
    })

    fetched = []

    def fake_fetch(path, size, sha, urls, progress):
        fetched.append(path.name)
        path.write_bytes(model_bytes)

    monkeypatch.setattr(voice, "fetch", fake_fetch)
    monkeypatch.setattr(voice, "emit", lambda **ev: None)
    voice.install()

    assert fetched == ["model.int8.onnx"]  # wheels skipped because verified v1 runtime was reused
    assert (v2 / "ready").is_file()
    assert (v2 / "runtime" / "stub.py").read_text(encoding="utf-8") == "ok"
    assert not v1.exists()
