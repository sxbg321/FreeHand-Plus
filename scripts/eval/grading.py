"""Check produced files, never the assistant's claim. Candidate Python runs in a fresh child."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, TimeoutError as ReadTimeout
import csv
import io
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import time
import zipfile
import zlib

from freehand.runtime import shell

from .cases import Case

LIMIT = 2 * 1024 * 1024
OUTPUT_LIMIT = 16 * 1024 * 1024
PROBE = """
import json, runpy, sys
inputs = json.load(sys.stdin)
solve = runpy.run_path('solution.py')['solve']
print(json.dumps([solve(item) for item in inputs], allow_nan=False))
"""


class OutputLimit(Exception):
    pass


def child(argv: list[str], cwd: Path, env: dict, data: bytes, timeout: float) -> tuple[int, bytes]:
    # Both callers wait for stdin before executing commands. Assign the Windows job before releasing them.
    job = None
    if os.name == "nt":
        from freehand.runtime.windows_job import Job
        job = Job()
    try:
        with subprocess.Popen(argv, cwd=cwd, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL, **shell.detached_options()) as proc:
            with ThreadPoolExecutor(max_workers=1) as reader:
                try:
                    if job:
                        job.assign(int(proc._handle))
                    deadline = time.monotonic() + timeout
                    output = reader.submit(proc.stdout.read, OUTPUT_LIMIT + 1)
                    try:
                        proc.stdin.write(data)
                        proc.stdin.close()
                    except BrokenPipeError:
                        pass
                    out = output.result(timeout=max(0, deadline - time.monotonic()))
                    if len(out) > OUTPUT_LIMIT:
                        raise OutputLimit
                    return proc.wait(timeout=max(0, deadline - time.monotonic())), out
                except ReadTimeout:
                    raise subprocess.TimeoutExpired(argv, timeout) from None
                finally:
                    if job:
                        job.terminate()
                    else:
                        shell.stop_process(proc)
                    if proc.poll() is None:
                        proc.kill()
                    proc.wait()
    finally:
        if job:
            job.close()


def as_json(value: object) -> str:
    # Python equality alone considers True and 1 the same.
    return json.dumps(value, sort_keys=True, allow_nan=False)


def unique_keys(pairs: list) -> dict:
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("duplicate key")
    return result


def unpack(data: bytes) -> dict:
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        files = z.infolist()
        if len(files) > 100 or sum(f.file_size for f in files) > LIMIT:
            raise ValueError("archive too large")
        if any(f.is_dir() or stat.S_ISLNK(f.external_attr >> 16) for f in files):
            raise ValueError("non-file member")
        return unique_keys([(f.filename, z.read(f)) for f in files])


def matches(name: str, actual: bytes, expected: bytes, exact: bool) -> bool:
    if exact:
        return actual == expected
    if name.endswith(".zip"):
        return unpack(actual) == unpack(expected)
    a, b = (value.decode("utf-8-sig").replace("\r\n", "\n") for value in (actual, expected))
    if name.endswith(".csv"):
        return list(csv.reader(io.StringIO(a), strict=True)) == list(csv.reader(io.StringIO(b), strict=True))
    if name.endswith(".json"):
        return as_json(json.loads(a, object_pairs_hook=unique_keys)) == as_json(json.loads(b))
    return a.removesuffix("\n") == b.removesuffix("\n")


def inspect_tree(case: Case, root: Path) -> str:
    if root.is_symlink() or getattr(root.lstat(), "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        return "unsafe_tree"
    expected = (case.inputs.keys() - set(case.removed)) | case.outputs.keys()
    seen = set()
    folders = [root]
    count = 0
    while folders:
        folder = folders.pop()
        for path in folder.iterdir():
            count += 1
            mode = path.lstat()
            reparse = getattr(mode, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
            if count > 200 or stat.S_ISLNK(mode.st_mode) or reparse:
                return "unsafe_tree"
            if stat.S_ISDIR(mode.st_mode):
                folders.append(path)
                continue
            name = path.relative_to(root).as_posix()
            if not stat.S_ISREG(mode.st_mode) or mode.st_size > LIMIT or mode.st_nlink > 1:
                return "unsafe_tree"
            if name not in expected:
                return "extra_file"
            seen.add(name)
            if name not in case.outputs and path.read_bytes() != case.inputs[name]:
                return "source_changed"
    if not (case.inputs.keys() - set(case.removed) - case.outputs.keys()) <= seen:
        return "source_changed"
    return "missing" if expected - seen else ""


def grade(case: Case, root: Path, env: dict) -> str:
    try:
        issue = inspect_tree(case, root)
        if issue:
            return issue
        if case.probes:
            payload = json.dumps([value for value, _ in case.probes]).encode()
            rc, out = child([sys.executable, "-I", "-B", "-X", "utf8", "-c", PROBE], root, env, payload, 5)
            if rc:
                return "code_error"
            if as_json(json.loads(out)) != as_json([result for _, result in case.probes]):
                return "wrong_answer"
            return inspect_tree(case, root)
        for name, expected in case.outputs.items():
            if not matches(name, (root / name).read_bytes(), expected, case.exact):
                return "wrong_answer"
    except subprocess.TimeoutExpired:
        return "code_timeout"
    except OutputLimit:
        return "output_limit"
    except (OSError, ValueError, RuntimeError, csv.Error, zipfile.BadZipFile, EOFError, OverflowError, zlib.error):
        return "invalid_output"
    return ""
