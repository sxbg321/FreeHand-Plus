"""Offline coverage for Windows process, path, and session handling."""
from __future__ import annotations

import subprocess
import sys
import threading
import time

import pytest

from freehand import inputs, session
from freehand.runtime import filelock, shell
from freehand.terminals import WindowsTerminal
from test_server import Client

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


def test_native_powershell_respects_cwd_utf8_and_exit_codes(tmp_path, monkeypatch):
    monkeypatch.setenv("FREEHAND_SHELL", "powershell")
    cwd = tmp_path / "ps folder"
    cwd.mkdir()
    rc, output = inputs.run_shell(
        "[System.IO.File]::WriteAllText((Join-Path (Get-Location) 'with space.txt'), '你好世界', "
        "[System.Text.UTF8Encoding]::new($false)); Get-Content -Encoding UTF8 'with space.txt'",
        cwd,
    )
    assert rc == 0
    assert "你好世界" in output
    assert (cwd / "with space.txt").read_text(encoding="utf-8") == "你好世界"

    rc_exit, _ = inputs.run_shell("exit 7", cwd)
    assert rc_exit == 7
    rc_err, _ = inputs.run_shell("Get-Item 'nonexistent-file-xyz-12345' -ErrorAction Stop", cwd)
    assert rc_err != 0


def test_auto_mode_falls_back_to_powershell_without_git_bash(tmp_path, monkeypatch):
    monkeypatch.delenv("FREEHAND_SHELL", raising=False)
    monkeypatch.delenv("FREEHAND_BASH", raising=False)
    monkeypatch.setattr(shell, "find_git_bash", lambda: None)

    argv = shell.bash_command("Write-Output 'no-git-bash-ok'")
    assert shell.is_powershell(argv)
    rc, output = inputs.run_shell("Write-Output 'no-git-bash-ok'", tmp_path)
    assert rc == 0 and "no-git-bash-ok" in output

    terminal = WindowsTerminal(tmp_path, "offline-ps-test")
    try:
        assert terminal.shell_kind == "powershell"
        terminal.resize(24, 90)
        terminal.write('Write-Output ("ps-pty-" + (20 + 2))\r')
        deadline = time.monotonic() + 12
        while "ps-pty-22" not in terminal.read()["output"]:
            if time.monotonic() > deadline:
                pytest.fail("No command output from PowerShell WindowsTerminal.")
            time.sleep(.05)
    finally:
        terminal.close()
    assert not terminal.running


def test_terminated_powershell_stops_child_process(tmp_path, monkeypatch):
    monkeypatch.setenv("FREEHAND_SHELL", "powershell")
    completed = tmp_path / "unexpected_ps"
    script = "Start-Sleep -Seconds 4; Set-Content -Path 'unexpected_ps' -Value 'boom'"
    processes = []
    thread = threading.Thread(target=inputs.run_shell, args=(script, tmp_path),
                              kwargs={"started": processes.append})
    started = time.monotonic()
    thread.start()
    deadline = time.monotonic() + 5
    try:
        while not processes and time.monotonic() < deadline:
            time.sleep(.03)
        assert processes
        time.sleep(.4)
        inputs.stop_shell(processes[0])
        thread.join(5)
        assert not thread.is_alive()
        time.sleep(max(0, started + 4.2 - time.monotonic()))
        assert not completed.exists()
    finally:
        if thread.is_alive() and processes:
            inputs.stop_shell(processes[0])


def test_windows_shell_setting_and_health_reporting(tmp_path):
    client = Client(tmp_path / "project")
    try:
        code, health = client.request("/api/workbench/health")
        assert code == 200 and "shells" in health and health["shells"]["powershell"]
        code, resp = client.request("/api/settings", {"key": "windows_shell", "value": "powershell"})
        assert code == 200, resp
        code, settings = client.request("/api/settings")
        assert code == 200 and settings["values"]["windows_shell"] == "powershell"
        assert settings["windows_shells"]["active"] == "powershell"
    finally:
        client.close()


def test_windows_clipboard_image_reads_png_via_powershell(monkeypatch):
    seen = []
    png_stub = b"\x89PNG\r\n\x1a\nfake-png-payload"

    def fake_run(argv, **kwargs):
        seen.append(argv)
        assert "-STA" in argv
        script = argv[-1]
        # Extract the temporary output path from $img.Save('<path>', ...)
        start = script.index("$img.Save('") + len("$img.Save('")
        out_path = script[start:script.index("'", start)]
        with open(out_path, "wb") as f:
            f.write(png_stub)
        return subprocess.CompletedProcess(argv, 0)

    monkeypatch.setattr(inputs.subprocess, "run", fake_run)
    assert inputs.clipboard_image() == png_stub
    assert seen and shell.is_powershell(seen[0])


def test_windows_terminal_reports_shell_kind_and_available_shells(tmp_path):
    terminal = WindowsTerminal(tmp_path, "offline-shell-meta", preferred_shell="powershell")
    try:
        snapshot = terminal.read()
        assert snapshot["shell"] == "powershell"
    finally:
        terminal.close()
    client = Client(tmp_path / "project")
    try:
        sid = session.create(tmp_path / "project", interactive=True).name
        code, data = client.request(f"/api/workbench/terminals?session={sid}")
        assert code == 200 and data["shells"]["powershell"]
    finally:
        client.close()
