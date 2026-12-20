"""One short-lived worker for the Windows desktop. No speech dependencies in the app bundle."""
from __future__ import annotations

import array
import ctypes as ct
import hashlib
import http.client
import json
import os
from pathlib import Path
import queue
import re
import shutil
import struct
import sys
import threading
import time
from urllib.request import Request, urlopen
from zipfile import ZipFile


PACK_DIR = "voice-zh-en-v2"
LEGACY_DIR = "voice-zh-en-v1"
MODEL = "sherpa-onnx-sense-voice-zh-en-ja-ko-yue-2024-07-17"
MODEL_SOURCES = (
    "https://modelscope.cn/models/pengzhendong/sherpa-onnx-sense-voice-zh-en-ja-ko-yue/resolve/master/",
    f"https://huggingface.co/csukuangfj/{MODEL}/resolve/2365baeacb507f821a0c8120fcee3d484dba7a07/",
)
VAD_SOURCES = (
    "https://modelscope.cn/models/manyeyes/silero-vad-onnx/resolve/master/silero_vad.onnx",
    "https://huggingface.co/csukuangfj/vad/resolve/fba88cd2e921609e7675c3aaf51e0b9b295da4bc/silero_vad.onnx",
    "https://raw.githubusercontent.com/snakers4/silero-vad/v4.0/files/silero_vad.onnx",
)
WHEELS = ("https://files.pythonhosted.org/packages/", "https://pypi.tuna.tsinghua.edu.cn/packages/")
RUNTIME_SHA256 = "b5a4831115c2e483d7ce30add5b7708e9295cb6a341e7d571ff1cdc526409c3f"
RUNTIME = Path("runtime")
ASR_MODEL = "model.int8.onnx"
VAD_MODEL = "silero_vad.onnx"
TOKENS = "tokens.txt"
FILES = {
    "engine.whl": (2838263, "ede4c032ce527c953138c226e91228ed987c790987b7ac8c11b37da37ef66779",
                   [site + "3a/a0/496e2d83b04c884fe992bcccce93fc586b11769de85df724111fac96cfec/"
                    "sherpa_onnx-2.0.4-cp312-cp312-win_amd64.whl" for site in WHEELS]),
    "core.whl": (18346926, "c4ae7a06bedc35b52f1278c2dbddd5d33758ae0573a11357bcf87577c8502574",
                 [site + "17/1c/c257f40d17c228c627961f7d65fbb2aa4397c7393cb6779b99eeb32f9947/"
                  "sherpa_onnx_core-2.0.4-py3-none-win_amd64.whl" for site in WHEELS]),
    TOKENS: (315894, "f449eb28dc567533d7fa59be34e2abca8784f771850c78a47fb731a31429a1dc",
             [site + TOKENS for site in MODEL_SOURCES]),
    VAD_MODEL: (1807522, "a35ebf52fd3ce5f1469b2a36158dba761bc47b973ea3382b3186ca15b1f5af28", list(VAD_SOURCES)),
    ASR_MODEL: (239233841, "c71f0ce00bec95b07744e116345e33d8cbbe08cef896382cf907bf4b51a2cd51",
                [site + ASR_MODEL for site in MODEL_SOURCES]),
}

_EMIT_LOCK = threading.Lock()
_TAG_RE = re.compile(r"<\|[^|]+\|>")
_CJK_END_RE = re.compile(r"[\u3400-\u9fff\u3000-\u303f\uff00-\uffef]$")
_CJK_START_RE = re.compile(r"^[\u3400-\u9fff\u3000-\u303f\uff00-\uffef]")
_DUP_PUNCT_RE = re.compile(r"([，。！？；：、])\1+")


def emit(**event):
    with _EMIT_LOCK:
        print(json.dumps(event, ensure_ascii=True), flush=True)


def checksum(path):
    digest = hashlib.sha256()
    with path.open("rb") as f:
        while block := f.read(1024 * 1024):
            digest.update(block)
    return digest.digest()


def valid(path, size, digest):
    return path.is_file() and path.stat().st_size == size and checksum(path).hex() == digest


def runtime_valid(root=RUNTIME):
    # Pin names as well as contents so extra modules cannot shadow imports in the extracted package.
    if not root.is_dir():
        return False
    digest = hashlib.sha256()
    for name in sorted(p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file()):
        digest.update(name.encode())
        digest.update(checksum(root / name))
    return digest.hexdigest() == RUNTIME_SHA256


def fetch(path, size, digest, urls, progress):
    if valid(path, size, digest):
        return
    partial = path.with_suffix(".part")
    for url in urls:
        if valid(partial, size, digest):
            break
        offset = partial.stat().st_size if partial.exists() else 0
        if offset >= size:
            offset = 0
        headers = {"Range": f"bytes={offset}-"} if offset else {}
        try:
            with urlopen(Request(url, headers=headers), timeout=25) as response:
                if response.status == 200:
                    offset = 0
                elif response.status != 206 or not response.headers.get("Content-Range", "").startswith(
                        f"bytes {offset}-"):
                    continue
                with partial.open("ab" if offset else "wb") as out:
                    while block := response.read(256 * 1024):
                        offset += len(block)
                        if offset > size:
                            break
                        out.write(block)
                        progress(offset)
            if valid(partial, size, digest):
                break
            if offset >= size:
                partial.unlink(missing_ok=True)
        except (OSError, http.client.HTTPException):
            continue
    else:
        raise OSError("download")
    partial.replace(path)


def reuse_legacy_runtime():
    """Copy a verified sherpa-onnx runtime from voice-zh-en-v1 so upgrades avoid re-downloading 21 MB of wheels."""
    if runtime_valid(RUNTIME):
        return True
    legacy = Path("..") / LEGACY_DIR / RUNTIME
    if not runtime_valid(legacy):
        return False
    if RUNTIME.exists():
        shutil.rmtree(RUNTIME)
    shutil.copytree(legacy, RUNTIME)
    if runtime_valid(RUNTIME):
        return True
    shutil.rmtree(RUNTIME, ignore_errors=True)
    return False


def install():
    cached = reuse_legacy_runtime()
    total = sum(info[0] for name, info in FILES.items() if not (cached and name.endswith(".whl")))
    done = 0
    for name, (size, digest, urls) in FILES.items():
        if cached and name.endswith(".whl"):
            continue
        fetch(Path(name), size, digest, urls, lambda n: emit(current=done + n, total=total))
        done += size
        emit(current=done, total=total)
    if not cached:
        extract_engine()
    for wheel in ("engine.whl", "core.whl"):
        Path(wheel).unlink(missing_ok=True)
    Path("ready").touch()
    # Clean up the superseded v1 pack only after the v2 pack is verified ready.
    legacy = Path("..") / LEGACY_DIR
    if legacy.is_dir():
        shutil.rmtree(legacy, ignore_errors=True)


def extract_engine():
    if RUNTIME.exists():
        shutil.rmtree(RUNTIME)
    RUNTIME.mkdir()
    for wheel in ("engine.whl", "core.whl"):
        with ZipFile(wheel) as package:
            for name in package.namelist():
                if name.startswith("sherpa_onnx/") and name.endswith((".py", ".pyd", "/onnxruntime.dll")):
                    package.extract(name, RUNTIME)
                elif name.endswith("/licenses/LICENSE"):
                    package.extract(name, RUNTIME)
    if not runtime_valid():
        raise ValueError("engine")


def recognizer():
    if not runtime_valid() or not all(valid(Path(name), size, digest)
                                      for name, (size, digest, _) in FILES.items() if not name.endswith(".whl")):
        Path("ready").unlink(missing_ok=True)
        raise ValueError("repair")
    sys.path.insert(0, str(RUNTIME.absolute()))
    import sherpa_onnx
    threads = min(4, max(2, os.cpu_count() or 2))
    asr = sherpa_onnx.OfflineRecognizer.from_sense_voice(
        model=ASR_MODEL, tokens=TOKENS, num_threads=threads, language="auto", use_itn=True, provider="cpu")
    vad_cfg = sherpa_onnx.VadModelConfig()
    vad_cfg.silero_vad.model = VAD_MODEL
    vad_cfg.silero_vad.threshold = 0.38
    vad_cfg.silero_vad.min_silence_duration = 0.55
    vad_cfg.silero_vad.min_speech_duration = 0.15
    vad_cfg.silero_vad.max_speech_duration = 20.0
    vad_cfg.silero_vad.window_size = 512
    vad_cfg.sample_rate = 16000
    vad_cfg.num_threads = 1
    vad_cfg.provider = "cpu"
    vad = sherpa_onnx.VoiceActivityDetector(vad_cfg, buffer_size_in_seconds=60)
    return asr, vad


class Header(ct.Structure):
    # WAVEHDR includes pointer-sized dwUser and reserved fields on x64.
    _fields_ = [("data", ct.c_void_p), ("length", ct.c_uint32), ("used", ct.c_uint32),
                ("user", ct.c_size_t), ("flags", ct.c_uint32), ("loops", ct.c_uint32),
                ("next", ct.c_void_p), ("reserved", ct.c_size_t)]


def microphone(stop):
    win = ct.WinDLL("winmm")
    device = ct.c_void_p()
    fmt = struct.pack("<HHIIHHH", 1, 1, 16000, 32000, 2, 16, 0)
    if win.waveInOpen(ct.byref(device), -1, fmt, 0, 0, 0):
        raise OSError("microphone")
    buffers = []

    def submit(function, header):
        if function(device, ct.byref(header), ct.sizeof(header)):
            raise OSError("microphone")

    try:
        for _ in range(30):
            buf = ct.create_string_buffer(3200)
            header = Header(ct.addressof(buf), len(buf))
            submit(win.waveInPrepareHeader, header)
            buffers.append((buf, header))
            submit(win.waveInAddBuffer, header)
        if win.waveInStart(device):
            raise OSError("microphone")
        emit(recording=True)
        start = last = time.monotonic()
        index = 0
        while not stop.is_set() and time.monotonic() - start < 300:
            buf, header = buffers[index]
            if not header.flags & 1:  # WHDR_DONE
                if time.monotonic() - last > 5:
                    raise OSError("microphone")
                stop.wait(0.015)
                continue
            last = time.monotonic()
            data = buf.raw[:header.used]
            header.used = 0
            header.flags &= ~1
            submit(win.waveInAddBuffer, header)
            index = (index + 1) % len(buffers)
            yield data
        # Reset returns the partial final buffer, including words just before the stop click.
        win.waveInReset(device)
        for buf, header in buffers[index:] + buffers[:index]:
            if header.used:
                yield buf.raw[:header.used]
    finally:
        win.waveInReset(device)
        for _, header in buffers:
            win.waveInUnprepareHeader(device, ct.byref(header), ct.sizeof(header))
        win.waveInClose(device)


def clean_text(text):
    text = _TAG_RE.sub("", text or "").strip()
    text = text.replace("，。", "。").replace(",。", "。")
    text = _DUP_PUNCT_RE.sub(r"\1", text)
    return " ".join(text.split())


def join_segments(parts):
    out = ""
    for part in parts:
        piece = clean_text(part)
        if not piece:
            continue
        if not out:
            out = piece
        elif _CJK_END_RE.search(out) and _CJK_START_RE.search(piece):
            out += piece
        else:
            out += " " + piece
    return out


def decode_segment(engine, samples):
    if len(samples) < 1600:
        return ""
    stream = engine.create_stream()
    stream.accept_waveform(16000, samples)
    engine.decode_stream(stream)
    return clean_text(stream.result.text)


def transcribe(engine_pair, chunks):
    engine, vad = engine_pair
    pending: queue.Queue[bytes | BaseException | None] = queue.Queue()

    def reader():
        try:
            for data in chunks:
                samples = array.array("h", data)
                level = min(1, max(map(abs, samples), default=0) / 8000)
                emit(level=level)
                pending.put(data)
        except BaseException as exc:
            pending.put(exc)
        else:
            pending.put(None)

    worker = threading.Thread(target=reader, daemon=True)
    worker.start()

    committed: list[str] = []
    previous = ""
    last_preview_at = 0.0
    last_preview_len = 0

    def emit_preview(text):
        nonlocal previous
        if text != previous:
            emit(text=text)
            previous = text

    while True:
        item = pending.get()
        if item is None:
            break
        if isinstance(item, BaseException):
            raise item
        # Drain any queued audio chunks before running inference so preview never lags behind speech.
        batch = [item]
        eof = False
        while True:
            try:
                nxt = pending.get_nowait()
            except queue.Empty:
                break
            if nxt is None:
                eof = True
                break
            if isinstance(nxt, BaseException):
                raise nxt
            batch.append(nxt)

        for data in batch:
            samples = array.array("h", data)
            vad.accept_waveform([v / 32768.0 for v in samples])
            while not vad.empty():
                seg = list(vad.front.samples)
                vad.pop()
                text = decode_segment(engine, seg)
                if text:
                    committed.append(text)
                    last_preview_len = 0
                    emit_preview(join_segments(committed))

        if eof:
            break

        if vad.is_speech_detected():
            now = time.monotonic()
            seg = vad.current_segment
            current = list(seg.samples) if seg is not None else []
            if len(current) >= 4800 and (now - last_preview_at >= 0.65) and (len(current) - last_preview_len >= 3200):
                partial = decode_segment(engine, current)
                last_preview_at = now
                last_preview_len = len(current)
                emit_preview(join_segments([*committed, partial]))

    vad.flush()
    while not vad.empty():
        seg = list(vad.front.samples)
        vad.pop()
        text = decode_segment(engine, seg)
        if text:
            committed.append(text)
    worker.join(timeout=1.0)
    return join_segments(committed)


def main(action):
    stop = threading.Event()

    def watch_host():
        # The host owns the pipe. A crash must not leave an orphan recording or downloading.
        try:
            while os.read(0, 1):
                stop.set()
        finally:
            os._exit(0)

    threading.Thread(target=watch_host, daemon=True).start()
    root = Path(PACK_DIR)
    legacy = Path(LEGACY_DIR)
    error = "storage"
    try:
        if action == "remove":
            for folder in (root, legacy):
                if folder.exists():
                    shutil.rmtree(folder)
            emit(done=True)
            return
        root.mkdir(exist_ok=True)
        os.chdir(root)
        if action == "download":
            error = "download"
            install()
            emit(done=True)
        elif action == "record":
            error = "engine"
            engine_pair = recognizer()
            error = "microphone"
            emit(done=True, text=transcribe(engine_pair, microphone(stop)))
    except Exception:
        emit(error="repair" if action == "record" and not Path("ready").exists() else error)


if __name__ == "__main__":
    main(sys.argv[1])
