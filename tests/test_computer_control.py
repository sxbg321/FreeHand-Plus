"""Tests for the built-in computer-control engine, stdio MCP server, and UI preset."""
from __future__ import annotations

import base64
import ctypes
import io
import json
import os
from pathlib import Path

from PIL import Image
import pytest

from freehand import cli, mcp, session
from freehand.plus import computer, computer_mcp, mcp_skills
import test_web_e2e as e2e
import test_workbench as wb
from test_web_workbench import start

chrome_page = e2e.chrome_page
client = wb.client


def _json_payload(result: dict) -> dict:
    texts = [p["text"] for p in result["content"] if p.get("type") == "text"]
    assert texts
    return json.loads(texts[-1])


def test_screen_info_and_screenshot_variants(tmp_path: Path):
    backend = computer.MockBackend(1920, 1080)
    ctrl = computer.ComputerController(backend)

    info = _json_payload(ctrl.call_tool("screen_info", {}))
    assert info["platform"] == "MockOS"
    assert info["virtual_screen"] == {"left": 0, "top": 0, "width": 1920, "height": 1080}
    assert info["cursor"] == {"x": 960, "y": 540}
    assert info["foreground_window"]["title"] == "Notepad - scratch.txt"

    # Default screenshot downscales 1920 -> 1280 and preserves aspect ratio.
    res_plain = ctrl.call_tool("screenshot", {})
    assert res_plain["content"][0]["type"] == "image"
    assert res_plain["content"][0]["mimeType"] == "image/png"
    meta_plain = _json_payload(res_plain)
    assert meta_plain["screen_width"] == 1920 and meta_plain["image_width"] == 1280
    assert meta_plain["image_height"] == 720
    assert meta_plain["scale_x"] == 1.5 and meta_plain["scale_y"] == 1.5
    plain_bytes = base64.b64decode(res_plain["content"][0]["data"])
    with Image.open(io.BytesIO(plain_bytes)) as img:
        assert img.size == (1280, 720)

    # Coordinate grid overlay alters image pixels while keeping dimensions identical.
    res_grid = ctrl.call_tool("screenshot", {"grid": True, "grid_step": 200})
    grid_bytes = base64.b64decode(res_grid["content"][0]["data"])
    assert grid_bytes != plain_bytes

    # Region + JPEG + save_path.
    saved = tmp_path / "shots" / "crop.jpg"
    res_reg = ctrl.call_tool("screenshot", {
        "region": {"x": 100, "y": 50, "width": 400, "height": 300},
        "max_width": 0,
        "format": "jpeg",
        "quality": 80,
        "save_path": str(saved),
    })
    assert res_reg["content"][0]["mimeType"] == "image/jpeg"
    meta_reg = _json_payload(res_reg)
    assert meta_reg["origin_x"] == 100 and meta_reg["origin_y"] == 50
    assert meta_reg["image_width"] == 400 and meta_reg["image_height"] == 300
    assert saved.is_file() and saved.read_bytes() == base64.b64decode(res_reg["content"][0]["data"])

    # Window capture by title substring, and error on minimized window.
    res_win = ctrl.call_tool("screenshot", {"window": "freehand"})
    meta_win = _json_payload(res_win)
    assert meta_win["origin_x"] == 200 and meta_win["screen_width"] == 1280
    with pytest.raises(computer.ComputerError, match="minimized"):
        ctrl.call_tool("screenshot", {"window": "Calculator"})


def test_mouse_keyboard_windows_clipboard_and_wait():
    backend = computer.MockBackend(1920, 1080)
    ctrl = computer.ComputerController(backend)

    # Mouse move & bounds checking.
    moved = _json_payload(ctrl.call_tool("mouse_move", {"x": 120, "y": 240}))
    assert moved == {"ok": True, "x": 120, "y": 240}
    with pytest.raises(computer.ComputerError, match="outside the virtual screen"):
        ctrl.call_tool("mouse_move", {"x": 5000, "y": 10})

    # Mouse click (double-click + right click at current cursor).
    clicked = _json_payload(ctrl.call_tool("mouse_click", {"x": 300, "y": 400, "clicks": 2}))
    assert clicked["clicks"] == 2 and clicked["x"] == 300 and clicked["y"] == 400
    right = _json_payload(ctrl.call_tool("mouse_click", {"button": "right"}))
    assert right["button"] == "right" and right["x"] == 300
    with pytest.raises(computer.ComputerError, match="both x and y"):
        ctrl.call_tool("mouse_click", {"x": 10})

    # Mouse drag interpolates and always releases the button even on failure.
    dragged = _json_payload(ctrl.call_tool("mouse_drag", {
        "start_x": 10, "start_y": 20, "end_x": 110, "end_y": 120, "steps": 4, "duration": 0.0,
    }))
    assert dragged["end"] == {"x": 110, "y": 120}
    button_events = [e for e in backend.events if e[0] == "mouse_button"]
    assert button_events[-1][1][1] is False

    # Mouse scroll.
    scrolled = _json_payload(ctrl.call_tool("mouse_scroll", {"delta_y": -3, "x": 500, "y": 500}))
    assert scrolled["delta_y"] == -3 and scrolled["x"] == 500
    with pytest.raises(computer.ComputerError, match="non-zero"):
        ctrl.call_tool("mouse_scroll", {"delta_y": 0, "delta_x": 0})

    # Unicode & Chinese typing + hotkeys.
    typed = _json_payload(ctrl.call_tool("key_type", {"text": "你好 FreeHand\n测试", "enter": True}))
    assert typed == {"ok": True, "typed_chars": 14, "enter": True}
    assert ("key_type", ("你好 FreeHand\n测试", 0.0)) in backend.events
    assert ("key_combo", ["enter"]) in backend.events

    pressed = _json_payload(ctrl.call_tool("key_press", {"keys": "Ctrl + Shift + S", "repeat": 2}))
    assert pressed == {"ok": True, "keys": "ctrl+shift+s", "repeat": 2}
    assert computer.parse_hotkey("plus") == ["equal"]
    with pytest.raises(computer.ComputerError, match="Unknown key"):
        ctrl.call_tool("key_press", {"keys": "ctrl+notakey"})

    # Windows list & actions.
    listed = _json_payload(ctrl.call_tool("list_windows", {"include_minimized": False}))
    assert listed["count"] == 2
    focused = _json_payload(ctrl.call_tool("focus_window", {"title": "calculator", "action": "focus"}))
    assert focused["hwnd"] == 1003
    after = _json_payload(ctrl.call_tool("list_windows", {"filter": "calc"}))
    assert after["windows"][0]["foreground"] is True and after["windows"][0]["minimized"] is False

    ctrl.call_tool("focus_window", {"hwnd": 1001, "action": "move", "x": 50, "y": 60, "width": 700, "height": 500})
    notepad = _json_payload(ctrl.call_tool("list_windows", {"filter": "notepad"}))["windows"][0]
    assert (notepad["left"], notepad["top"], notepad["width"], notepad["height"]) == (50, 60, 700, 500)
    ctrl.call_tool("focus_window", {"hwnd": 1001, "action": "close"})
    assert _json_payload(ctrl.call_tool("list_windows", {"filter": "notepad"}))["count"] == 0

    # Clipboard round-trip & truncation.
    ctrl.call_tool("clipboard_set", {"text": "中文剪贴板内容 123456"})
    got = _json_payload(ctrl.call_tool("clipboard_get", {"max_chars": 5}))
    assert got == {"text": "中文剪贴板", "length": 14, "truncated": True}

    # Wait.
    waited = _json_payload(ctrl.call_tool("wait", {"seconds": 0.25}))
    assert waited == {"ok": True, "slept_seconds": 0.25}
    assert ("sleep", 0.25) in backend.events

    # UI Automation tree, find, click, set_value, and Set-of-Mark annotated screenshot.
    tree = _json_payload(ctrl.call_tool("ui_tree", {"window": "freehand"}))
    assert tree["count"] == 3 and tree["elements"][2]["name"] == "Save"
    found = _json_payload(ctrl.call_tool("ui_find", {"control_type": "Button", "name": "save"}))
    assert found["count"] == 1 and found["matches"][0]["automation_id"] == "BtnSave"
    invoked = _json_payload(ctrl.call_tool("ui_click", {"automation_id": "BtnSave"}))
    assert invoked["ok"] is True and invoked["method"] == "InvokePattern"
    phys = _json_payload(ctrl.call_tool("ui_click", {"name": "Save", "physical_click": True}))
    assert phys["ok"] is True and phys["method"] == "mouse_left_click"
    filled = _json_payload(ctrl.call_tool("ui_set_value", {"control_type": "Edit", "value": "你好世界", "enter": True}))
    assert filled["ok"] is True and filled["method"] == "ValuePattern" and filled["enter"] is True

    plain_shot = base64.b64decode(ctrl.call_tool("screenshot", {})["content"][0]["data"])
    som_res = ctrl.call_tool("screenshot", {"annotate_ui": True})
    som_meta = _json_payload(som_res)
    assert som_meta["annotate_ui"] is True and len(som_meta["ui_elements"]) == 3
    assert base64.b64decode(som_res["content"][0]["data"]) != plain_shot

    # Native OCR screen & click_text (English + Chinese).
    ocr = _json_payload(ctrl.call_tool("ocr_screen", {}))
    assert ocr["line_count"] == 2 and "提交" in ocr["text"]
    clicked_txt = _json_payload(ctrl.call_tool("click_text", {"text": "提交"}))
    assert clicked_txt["ok"] is True and clicked_txt["x"] == 162 and clicked_txt["y"] == 50

    # Launch app, wait_for_window, list/kill processes, system_info, and notify.
    launched = _json_payload(ctrl.call_tool("launch_app", {"target": "demo-app", "wait_window": "demo-app"}))
    assert launched["ok"] is True and launched["window"]["title"] == "demo-app - Launched"
    waited_win = _json_payload(ctrl.call_tool("wait_for_window", {"title": "demo-app", "state": "present"}))
    assert waited_win["window"]["title"] == "demo-app - Launched"
    procs = _json_payload(ctrl.call_tool("list_processes", {"filter": "notepad"}))
    assert procs["count"] == 1 and procs["processes"][0]["pid"] == 4242
    killed = _json_payload(ctrl.call_tool("kill_process", {"pid": 4242, "force": True}))
    assert killed["ok"] is True
    assert _json_payload(ctrl.call_tool("list_processes", {"filter": "notepad"}))["count"] == 0
    sysinfo = _json_payload(ctrl.call_tool("system_info", {}))
    assert sysinfo["hostname"] == "MOCK-PC" and sysinfo["cpu_cores"] == 8
    notified = _json_payload(ctrl.call_tool("notify", {"title": "Done", "message": "Task complete"}))
    assert notified["ok"] is True and ("notify", ("Done", "Task complete")) in backend.events


def test_drag_releases_button_even_if_move_fails():
    class FailingMoveBackend(computer.MockBackend):
        def mouse_move(self, x: int, y: int) -> tuple[int, int]:
            if x > 50:
                raise computer.ComputerError("injected failure")
            return super().mouse_move(x, y)

    backend = FailingMoveBackend()
    ctrl = computer.ComputerController(backend)
    with pytest.raises(computer.ComputerError, match="injected failure"):
        ctrl.call_tool("mouse_drag", {
            "start_x": 10, "start_y": 10, "end_x": 100, "end_y": 10, "steps": 2, "duration": 0,
        })
    button_events = [e[1] for e in backend.events if e[0] == "mouse_button"]
    assert button_events[0][:2] == ("left", True)
    assert button_events[-1][:2] == ("left", False)


@pytest.mark.skipif(os.name != "nt", reason="Windows-only Win32 ctypes sanity check")
def test_windows_backend_readonly_queries():
    expected_size = 40 if ctypes.sizeof(ctypes.c_void_p) == 8 else 28
    assert ctypes.sizeof(computer._INPUT) == expected_size
    backend = computer.WindowsBackend()
    vs = backend.virtual_screen()
    assert vs.width > 0 and vs.height > 0
    mons = backend.monitors()
    assert len(mons) >= 1 and mons[0].width > 0
    try:
        x, y = backend.cursor_pos()
    except computer.ComputerError as exc:
        # Locked or non-interactive Windows desktops deny GetCursorPos with Win32 error 5.
        assert "Win32 error 5" in str(exc)
    else:
        assert isinstance(x, int) and isinstance(y, int)


def test_computer_mcp_server_in_process_protocol():
    ctrl = computer.ComputerController(computer.MockBackend())
    hello = computer_mcp.handle_message(
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}},
        ctrl,
    )
    assert hello is not None and hello["result"]["serverInfo"]["name"] == "freehand-computer"
    assert computer_mcp.handle_message({"jsonrpc": "2.0", "method": "notifications/initialized"}, ctrl) is None

    tools = computer_mcp.handle_message({"jsonrpc": "2.0", "id": 2, "method": "tools/list"}, ctrl)
    assert tools is not None
    names = {t["name"] for t in tools["result"]["tools"]}
    assert {"screen_info", "screenshot", "mouse_click", "key_type", "key_press",
            "list_windows", "focus_window", "clipboard_get", "clipboard_set", "wait"} <= names

    err = computer_mcp.handle_message(
        {
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {"name": "mouse_move", "arguments": {"x": 99999, "y": 1}},
        },
        ctrl,
    )
    assert err is not None and err["result"]["isError"] is True

    unknown = computer_mcp.handle_message(
        {"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "no_such_tool"}},
        ctrl,
    )
    assert unknown is not None and unknown["error"]["code"] == -32602


def test_builtin_computer_mcp_end_to_end_via_client_and_cli(tmp_path: Path, monkeypatch, capsys):
    monkeypatch.setenv("FREEHAND_HOME", str(tmp_path / "fh-home"))
    monkeypatch.setenv("FREEHAND_COMPUTER_BACKEND", "mock")
    spec = {"command": mcp.BUILTIN_PYTHON, "args": ["-m", "freehand.plus.computer_mcp"]}

    with mcp.Client("computer", spec, timeout=20) as c:
        listed = c.tools()
        assert len(listed) == len(computer.TOOL_DEFINITIONS)
        res = c.call("screenshot", {"grid": True})
        saved_dir = tmp_path / "saved"
        saved_dir.mkdir()
        out = mcp.result_text(res, save_dir=saved_dir)
        assert "[image (image/png) saved to " in out
        assert (saved_dir / "image-1.png").is_file()

    # Register in settings and invoke through `freehand mcp tools` and `freehand mcp call`.
    session.write_settings({"mcp_servers": {"computer": spec}})
    assert cli.main(["mcp", "tools", "computer"]) == 0
    tools_out = capsys.readouterr().out
    assert "screenshot" in tools_out and "mouse_click" in tools_out and "key_type" in tools_out

    assert cli.main(["mcp", "call", "computer", "screen_info", "{}"]) == 0
    info_out = json.loads(capsys.readouterr().out)
    assert info_out["platform"] == "MockOS"


def test_mcp_skills_exposes_builtin_computer_preset_and_skill(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("FREEHAND_HOME", str(tmp_path / "fh-home"))
    monkeypatch.setenv("FREEHAND_COMPUTER_BACKEND", "mock")

    listing = mcp_skills.list_mcp()
    preset = listing["presets"][0]
    assert preset["id"] == "computer"
    assert preset["builtin"] is True
    assert preset["command"] == mcp.BUILTIN_PYTHON
    assert preset["command_available"] is True
    assert preset["companion_skill"] == "computer-control"

    skills_listing = mcp_skills.list_skills()
    assert any(t["name"] == "computer-control" for t in skills_listing["templates"])

    mcp_skills.mutate_mcp({
        "operation": "save",
        "name": preset["name"],
        "kind": preset["kind"],
        "enabled": True,
        "command": preset["command"],
        "args": preset["args"],
    })
    after = mcp_skills.list_mcp()
    assert after["items"][0]["name"] == "computer"
    assert after["items"][0]["builtin"] is True
    assert after["items"][0]["command_available"] is True

    tested = mcp_skills.test_mcp({"name": "computer"})
    assert tested["ok"] is True
    assert len(tested["tools"]) == len(computer.TOOL_DEFINITIONS)


def test_web_mcp_panel_enables_builtin_computer_plugin_in_one_click(client, chrome_page, monkeypatch):
    monkeypatch.setenv("FREEHAND_COMPUTER_BACKEND", "mock")
    sid = wb.create(client)
    page = chrome_page
    start(page, client, sid)

    page.eval("void openSettings('mcp')")
    page.wait_for("Boolean(dialog.querySelector('[data-builtin-preset=computer] button'))")
    page.eval("dialog.querySelector('[data-builtin-preset=computer] button').click()")
    page.wait_for("Boolean(dialog.querySelector('[data-section=mcp] .mcp-server-wrap'))")
    assert page.eval("dialog.querySelector('[data-builtin-preset=computer]') === null")

    # Click "Test & tools" and verify all 28 built-in computer tools load.
    page.eval("Array.from(dialog.querySelectorAll('[data-section=mcp] .mcp-server-wrap button'))"
              ".find(b => /Test|测试/.test(b.textContent)).click()")
    page.wait_for("dialog.querySelectorAll('[data-section=mcp] .mcp-tool-item').length >= 28", timeout=15)

    # Companion skill should have been installed automatically.
    page.eval("dialog.querySelector('nav [data-tab=skills]').click()")
    page.wait_for("dialog.querySelector('[data-section=skills]').textContent.includes('computer-control')")
    assert not page.exceptions


def test_high_speed_tools_snapshot_batch_and_wait_for_change():
    class DynamicCaptureBackend(computer.MockBackend):
        def __init__(self) -> None:
            super().__init__(1280, 720)
            self._frame = 0

        def capture(self, bbox: tuple[int, int, int, int]) -> Image.Image:
            self._frame += 1
            color = (30, 40, 50) if self._frame <= 2 else (220, 230, 240)
            return Image.new("RGB", (max(1, bbox[2] - bbox[0]), max(1, bbox[3] - bbox[1])), color)

    backend = DynamicCaptureBackend()
    ctrl = computer.ComputerController(backend)

    # Single-call screen_snapshot returns fast JPEG + foreground window + cursor + UIA controls.
    snap = ctrl.call_tool("screen_snapshot", {"annotate_ui": True})
    assert snap["content"][0]["mimeType"] == "image/jpeg"
    snap_meta = _json_payload(snap)
    assert snap_meta["foreground_window"]["title"] == "Notepad - scratch.txt"
    assert len(snap_meta["ui_elements"]) == 3

    # wait_for_change triggers on the first frame whose pixels differ significantly.
    backend._frame = 0
    changed = ctrl.call_tool("wait_for_change", {
        "timeout": 2.0, "interval": 0.05, "threshold": 0.05, "screenshot_after": True,
    })
    assert changed["content"][0]["mimeType"] == "image/jpeg"
    chg_meta = _json_payload(changed)
    assert chg_meta["changed"] is True and chg_meta["polls"] == 2 and chg_meta["diff_ratio"] > 0.5

    # action_batch runs multiple steps in one call and attaches post-action JPEG screenshot.
    batched = ctrl.call_tool("action_batch", {
        "actions": [
            {"tool": "mouse_move", "args": {"x": 150, "y": 200}},
            {"tool": "mouse_click", "args": {"button": "left"}},
            {"tool": "key_type", "args": {"text": "fast batch"}},
            {"tool": "key_press", "args": {"keys": "enter"}},
        ],
        "delay_ms": 0,
        "screenshot_after": True,
    })
    assert batched["content"][0]["mimeType"] == "image/jpeg"
    b_meta = _json_payload(batched)
    assert b_meta["ok"] is True and b_meta["completed"] == 4 and b_meta["total"] == 4

    # stop_on_error halts on first error, and nested action_batch is rejected.
    stopped = _json_payload(ctrl.call_tool("action_batch", {
        "actions": [
            {"tool": "mouse_move", "args": {"x": 99999, "y": 1}},
            {"tool": "key_press", "args": {"keys": "enter"}},
        ],
        "delay_ms": 0,
        "stop_on_error": True,
    }))
    assert stopped["ok"] is False and stopped["completed"] == 1 and stopped["steps"][0]["ok"] is False
    with pytest.raises(computer.ComputerError, match="Nested action_batch"):
        ctrl.call_tool("action_batch", {"actions": [{"tool": "action_batch", "args": {}}]})


def test_persistent_computer_daemon_reuses_hot_process_across_calls(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("FREEHAND_HOME", str(tmp_path / "fh-home"))
    monkeypatch.setenv("FREEHAND_COMPUTER_BACKEND", "mock")
    spec = {"command": mcp.BUILTIN_PYTHON, "args": ["-m", "freehand.plus.computer_mcp"], "persistent": True}
    session.write_settings({"mcp_servers": {"computer": spec}})

    sock_path = mcp._socket_path("computer", spec)
    try:
        with mcp.open_client("computer", spec, timeout=20) as c1:
            assert isinstance(c1, mcp.PersistentClient)
            tools = c1.tools()
            assert len(tools) == len(computer.TOOL_DEFINITIONS)
            res1 = _json_payload(c1.call("screen_info", {}))
            assert res1["platform"] == "MockOS"
        # Second client hits the already-running warm daemon immediately.
        assert sock_path.exists()
        with mcp.open_client("computer", spec, timeout=20) as c2:
            res2 = _json_payload(c2.call("action_batch", {
                "actions": [{"tool": "mouse_move", "args": {"x": 100, "y": 100}}],
                "delay_ms": 0,
            }))
            assert res2["ok"] is True and res2["completed"] == 1
    finally:
        if sock_path.exists():
            try:
                mcp._sock_call(sock_path, {"op": "stop"}, timeout=3.0)
            except Exception:
                pass

