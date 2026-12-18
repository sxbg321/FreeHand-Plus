"""One short-lived worker for the Windows desktop. No speech dependencies in the app bundle."""
from __future__ import annotations

import array
import ctypes as ct
import hashlib
import http.client
import json
import os
from pathlib import Path
import shutil
import struct
import sys
import threading
import time
from urllib.request import Request, urlopen
from zipfile import ZipFile


MODEL = "sherpa-onnx-streaming-zipformer-bilingual-zh-en-2023-02-20"
SOURCES = (
    f"https://modelscope.cn/models/pkufool/{MODEL}/resolve/master/",
    f"https://huggingface.co/csukuangfj/{MODEL}/resolve/98590b7ed6443e77b714204da2757d75e1a642f4/",
)
WHEELS = ("https://files.pythonhosted.org/packages/", "https://pypi.tuna.tsinghua.edu.cn/packages/")
RUNTIME_SHA256 = "b5a4831115c2e483d7ce30add5b7708e9295cb6a341e7d571ff1cdc526409c3f"
RUNTIME = Path("runtime")
ENCODER, DECODER, JOINER = (f"{part}-epoch-99-avg-1.int8.onnx" for part in ("encoder", "decoder", "joiner"))
FILES = {
    "engine.whl": (2838263, "ede4c032ce527c953138c226e91228ed987c790987b7ac8c11b37da37ef66779",
                   [site + "3a/a0/496e2d83b04c884fe992bcccce93fc586b11769de85df724111fac96cfec/"
                    "sherpa_onnx-2.0.4-cp312-cp312-win_amd64.whl" for site in WHEELS]),
    "core.whl": (18346926, "c4ae7a06bedc35b52f1278c2dbddd5d33758ae0573a11357bcf87577c8502574",
                 [site + "17/1c/c257f40d17c228c627961f7d65fbb2aa4397c7393cb6779b99eeb32f9947/"
                  "sherpa_onnx_core-2.0.4-py3-none-win_amd64.whl" for site in WHEELS]),
    "tokens.txt": (56317, "a8e0e4ec53810e433789b54a5c0134a7eaa2ffca595a6334d54c00da858841d3",
                   [site + "tokens.txt" for site in SOURCES]),
    DECODER: (13091040, "1a70c593d71e53f023f5f55b0b4cfff5055abb786ee3992e5f63dc2e273cc4fa",
              [site + DECODER for site in SOURCES]),
    JOINER: (3228404, "1ed689c5ed19dbaa725d9d191bb4822b5f4855a39e1ffd28cbc1f340d25b2ee0",
             [site + JOINER for site in SOURCES]),
    ENCODER: (181895032, "8fa764187a261844f859d7143ebaa563af5d10adfece4c18a8f414c88cba2a9b",
              [site + ENCODER for site in SOURCES]),
}


def emit(**event):
    print(json.dumps(event, ensure_ascii=True), flush=True)


def checksum(path):
    digest = hashlib.sha256()
    with path.open("rb") as f:
        while block := f.read(1024 * 1024):
            digest.update(block)
    return digest.digest()


def valid(path, size, digest):
    return path.is_file() and path.stat().st_size == size and checksum(path).hex() == digest


def runtime_valid():
    # Pin names as well as contents so extra modules cannot shadow imports in the extracted package.
    digest = hashlib.sha256()
    for name in sorted(p.relative_to(RUNTIME).as_posix() for p in RUNTIME.rglob("*") if p.is_file()):
        digest.update(name.encode())
        digest.update(checksum(RUNTIME / name))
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


def install():
    total = sum(info[0] for info in FILES.values())
    done = 0
    cached = runtime_valid()
    for name, (size, digest, urls) in FILES.items():
        if not (cached and name.endswith(".whl")):
            fetch(Path(name), size, digest, urls, lambda n: emit(current=done + n, total=total))
        done += size
        emit(current=done, total=total)
    if not cached:
        extract_engine()
    for wheel in ("engine.whl", "core.whl"):
        Path(wheel).unlink(missing_ok=True)
    Path("ready").touch()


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
    return sherpa_onnx.OnlineRecognizer.from_transducer(
        tokens="tokens.txt", encoder=ENCODER, decoder=DECODER, joiner=JOINER, num_threads=2, provider="cpu")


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
        for _ in range(20):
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


def transcribe(engine, chunks):
    stream = engine.create_stream()
    previous = ""
    for data in chunks:
        samples = array.array("h", data)
        stream.accept_waveform(16000, [v / 32768 for v in samples])
        while engine.is_ready(stream):
            engine.decode_stream(stream)
        text = engine.get_result(stream).strip()
        level = min(1, max(map(abs, samples), default=0) / 8000)
        emit(level=level, **({"text": text} if text != previous else {}))
        previous = text
    stream.accept_waveform(16000, [0.0] * 8000)
    stream.input_finished()
    while engine.is_ready(stream):
        engine.decode_stream(stream)
    return engine.get_result(stream).strip()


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
    root = Path("voice-zh-en-v1")
    error = "storage"
    try:
        if action == "remove":
            if root.exists():
                shutil.rmtree(root)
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
            engine = recognizer()
            error = "microphone"
            emit(done=True, text=transcribe(engine, microphone(stop)))
    except Exception:
        emit(error="repair" if action == "record" and not Path("ready").exists() else error)


if __name__ == "__main__":
    main(sys.argv[1])
