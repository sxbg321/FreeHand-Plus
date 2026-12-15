"""Offline coverage for Windows process, path, and session handling."""
from __future__ import annotations

import subprocess
import sys
import threading
import time

import pytest

from freehand import inputs, session
from freehand.runtime import filelock
from freehand.terminals import WindowsTerminal

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="Windows compatibility checks")


def test_git_bash_respects_windows_cwd_and_preserves_utf8(tmp_path):
    cwd = tmp_path / "sample folder"
    cwd.mkdir()
    result, output = inputs.run_shell('printf "%s" "中文" > "with space.txt"; cat "with space.txt"', cwd)
    assert result == 0
    assert output == (cwd / "with space.txt").read_text(encoding="utf-8") == "中文"


def test_session_lock_is_shared_with_another_process_and_allows_trash(tmp_path):
    workspace = tmp_path / "project"
    workspace.mkdir()
    directory = session.create(workspace, interactive=True)
    lock_path = directory / ".state" / "session.lock"
    child = (
        "from pathlib import Path; import sys; from freehand.runtime.filelock import lock\n"
        "try:\n"
        "    with lock(Path(sys.argv[1]), blocking=False): pass\n"
        "except BlockingIOError:\n"
        "    sys.exit(5)\n"
    )
    argv = [sys.executable, "-c", child, str(lock_path)]
    with filelock.lock(lock_path):
        assert subprocess.run(argv, timeout=10).returncode == 5
    assert subprocess.run(argv, timeout=10).returncode == 0
    assert session.trash(directory).is_dir()
    assert not directory.exists()


def test_windows_terminal_accepts_input_and_closes(tmp_path):
    terminal = WindowsTerminal(tmp_path, "offline-test")
    try:
        terminal.resize(24, 90)
        terminal.write('printf "conpty-%s\\n" "$((20+2))"\r')
        deadline = time.monotonic() + 8
        while "conpty-22" not in terminal.read()["output"]:
            if time.monotonic() > deadline:
                pytest.fail("No command output from Windows integrated terminal.")
            time.sleep(.05)
    finally:
        terminal.close()
    assert not terminal.running


def test_terminated_shell_does_not_finish_its_child_command(tmp_path):
    completed = tmp_path / "unexpected"
    script = 'sleep 3 && touch unexpected'
    processes = []
    thread = threading.Thread(target=inputs.run_shell, args=(script, tmp_path),
                              kwargs={"started": processes.append})
    started = time.monotonic()
    thread.start()
    deadline = time.monotonic() + 3
    try:
        while not processes and time.monotonic() < deadline:
            time.sleep(.03)
        assert processes
        time.sleep(.25)
        inputs.stop_shell(processes[0])
        thread.join(3)
        assert not thread.is_alive()
        time.sleep(max(0, started + 3.5 - time.monotonic()))
        assert not completed.exists()
    finally:
        if thread.is_alive() and processes:
            inputs.stop_shell(processes[0])
