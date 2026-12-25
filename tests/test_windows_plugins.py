"""Offline, subprocess, and browser E2E tests for built-in Windows plugins (browser, office, win-tools)."""
from __future__ import annotations

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import threading
import zipfile

from PIL import Image, ImageDraw
import pytest

from freehand import mcp
from freehand.plus import browser_mcp, computer_win, mcp_skills, office_mcp, wintools_mcp
import test_web_e2e as e2e
import test_workbench as wb
from test_web_workbench import start

chrome_page = e2e.chrome_page
client = wb.client


def _json_payload(result: dict) -> dict:
    texts = [p["text"] for p in result["content"] if p.get("type") == "text"]
    assert texts
    return json.loads(texts[-1])


def _start_test_http():
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            if self.path == "/file.txt":
                body = b"FreeHand Plus download payload 2026"
                self.send_response(200)
                self.send_header("Content-Type", "text/plain; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            html = (
                "<!doctype html><html><head><meta charset='utf-8'><title>Demo Page</title></head>"
                "<body><h1>Hello Windows</h1><p>Welcome to <code>FreeHand</code>.</p>"
                "<input id='q' type='text' placeholder='Search'/>"
                "<button id='go' onclick=\"document.getElementById('out').textContent="
                "document.getElementById('q').value\">"
                "Submit</button><div id='out'></div>"
                "<a href='https://example.com/docs'>Docs</a></body></html>"
            ).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(html)))
            self.end_headers()
            self.wfile.write(html)

    srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=srv.serve_forever, daemon=True)
    thread.start()
    return srv, f"http://127.0.0.1:{srv.server_address[1]}"


# ---- Browser CDP plugin ------------------------------------------------------------------------------------------ #
def test_browser_mcp_mock_protocol_end_to_end(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("FREEHAND_HOME", str(tmp_path / "fh-home"))
    monkeypatch.setenv("FREEHAND_BROWSER_BACKEND", "mock")
    spec = {"command": mcp.BUILTIN_PYTHON, "args": ["-m", "freehand.plus.browser_mcp"]}

    with mcp.Client("browser", spec, timeout=20) as c:
        tools = c.tools()
        assert len(tools) == len(browser_mcp.TOOL_DEFINITIONS)
        opened = _json_payload(c.call("browser_open", {"url": "https://example.test", "visible": False}))
        assert opened["ok"] is True and opened["url"] == "https://example.test"
        snap = _json_payload(c.call("browser_snapshot", {}))
        assert len(snap["elements"]) == 2
        typed = _json_payload(c.call("browser_type", {"id": 1, "text": "hello", "submit": True}))
        assert typed["ok"] is True and typed["submitted"] is True
        clicked = _json_payload(c.call("browser_click", {"id": 2}))
        assert clicked["ok"] is True
        shot = c.call("browser_screenshot", {})
        assert shot["content"][0]["type"] == "image"
        closed = _json_payload(c.call("browser_close", {}))
        assert closed["closed"] is True


@pytest.mark.browser
def test_browser_mcp_real_edge_cdp_headless(tmp_path: Path, monkeypatch):
    binary = browser_mcp.find_browser_binary()
    if not binary:
        pytest.skip("No Edge/Chrome binary available")
    monkeypatch.setenv("FREEHAND_HOME", str(tmp_path / "fh-home"))
    monkeypatch.delenv("FREEHAND_BROWSER_BACKEND", raising=False)
    srv, base_url = _start_test_http()
    backend = browser_mcp.BrowserBackend()
    try:
        opened = backend.ensure_open(url=base_url, visible=False)
        assert opened["ok"] is True
        nav = backend.navigate(url=base_url, wait_seconds=0.3)
        assert nav["title"] == "Demo Page"
        snap = backend.snapshot()
        assert snap["title"] == "Demo Page"
        assert any(el["tag"] == "input" for el in snap["elements"])
        assert any(el["tag"] == "button" for el in snap["elements"])
        backend.type_text(selector="#q", text="Windows MCP", clear=True)
        backend.click(selector="#go")
        assert backend.eval_js("document.getElementById('out').textContent") == "Windows MCP"
        b64, meta = backend.screenshot()
        assert len(b64) > 200 and meta["title"] == "Demo Page"
    finally:
        backend.close()
        srv.shutdown()


# ---- Office plugin ----------------------------------------------------------------------------------------------- #
def test_office_mcp_docx_xlsx_pptx_csv_and_search(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("FREEHAND_HOME", str(tmp_path / "fh-home"))
    docs = tmp_path / "docs"
    docs.mkdir()

    # DOCX write + read round-trip.
    docx_path = docs / "report.docx"
    w_res = office_mcp.docx_write(
        docx_path,
        title="2026 年度报告",
        paragraphs=["## 核心进展", "已完成 Windows 电脑操控与文档插件。"],
        tables=[[["模块", "状态"], ["Computer", "完成"], ["Office", "完成"]]],
    )
    assert w_res["ok"] is True
    r_doc = office_mcp.docx_read(docx_path)
    assert "2026 年度报告" in r_doc["text"] and r_doc["table_count"] == 1
    assert r_doc["tables"][0][1] == ["Computer", "完成"]

    # XLSX write + read round-trip.
    xlsx_path = docs / "metrics.xlsx"
    x_res = office_mcp.xlsx_write(xlsx_path, {
        "Summary": [["Name", "Score", "Passed"], ["Alice", 98, True], ["张三", 92.5, True]],
        "Notes": [["Key", "Value"], ["Region", "CN"]],
    })
    assert x_res["ok"] is True
    r_xls = office_mcp.xlsx_read(xlsx_path, sheet="Summary")
    assert r_xls["sheets"] == ["Summary", "Notes"]
    assert r_xls["rows"][1] == ["Alice", 98, True]
    assert r_xls["rows"][2] == ["张三", 92.5, True]

    # PPTX read on a minimal valid OOXML deck.
    pptx_path = docs / "deck.pptx"
    with zipfile.ZipFile(pptx_path, "w") as zf:
        zf.writestr(
            "ppt/slides/slide1.xml",
            '<p:sld xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" '
            'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main">'
            "<a:t>FreeHand Plus Pitch</a:t><a:t>Zero dependency Windows plugins</a:t></p:sld>",
        )
        zf.writestr(
            "ppt/notesSlides/notesSlide1.xml",
            '<p:notes xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" '
            'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main">'
            "<a:t>Mention UI Automation and OCR</a:t></p:notes>",
        )
    r_ppt = office_mcp.pptx_read(pptx_path)
    assert r_ppt["slide_count"] == 1
    assert "FreeHand Plus Pitch" in r_ppt["slides"][0]["text"]
    assert "UI Automation" in r_ppt["slides"][0]["notes"]

    # CSV summary with GBK encoding.
    csv_path = docs / "sales.csv"
    csv_path.write_bytes("城市,金额\n北京,1200\n上海,2400\n".encode("gb18030"))
    r_csv = office_mcp.csv_summary(csv_path)
    assert r_csv["columns"] == ["城市", "金额"] and r_csv["row_count"] == 2

    # Folder-wide search across Office documents.
    found = office_mcp.office_search(docs, "Windows")
    assert found["count"] >= 2

    # Full stdio MCP subprocess check.
    spec = {"command": mcp.BUILTIN_PYTHON, "args": ["-m", "freehand.plus.office_mcp"]}
    with mcp.Client("office", spec, timeout=20) as c:
        assert len(c.tools()) == len(office_mcp.TOOL_DEFINITIONS)
        got = _json_payload(c.call("docx_read", {"path": str(docx_path)}))
        assert got["paragraph_count"] >= 3


# ---- Win-Tools plugin -------------------------------------------------------------------------------------------- #
def test_wintools_mcp_fetch_download_search_env_archive(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("FREEHAND_HOME", str(tmp_path / "fh-home"))
    monkeypatch.setenv("FREEHAND_TEST_SECRET_TOKEN", "super-secret-value")
    srv, base_url = _start_test_http()
    try:
        with pytest.raises(wintools_mcp.WinToolsError, match="allow_local"):
            wintools_mcp.web_fetch(base_url, allow_local=False)

        fetched = wintools_mcp.web_fetch(base_url, allow_local=True)
        assert fetched["title"] == "Demo Page"
        assert "# Hello Windows" in fetched["content"]
        assert "https://example.com/docs" in fetched["content"]

        dl_path = tmp_path / "downloaded.txt"
        dl = wintools_mcp.web_download(f"{base_url}/file.txt", dl_path, allow_local=True)
        assert dl["ok"] is True and dl_path.read_text() == "FreeHand Plus download payload 2026"
        assert len(dl["sha256"]) == 64
    finally:
        srv.shutdown()

    # File search (walk fallback).
    sub = tmp_path / "tree" / "nested"
    sub.mkdir(parents=True)
    (sub / "quarterly_report.xlsx").write_text("x")
    found = wintools_mcp.file_search("report", directory=str(tmp_path / "tree"), extension="xlsx", use_everything=False)
    assert found["engine"] == "walk" and found["count"] == 1

    # Redacted env inspection.
    env_info = wintools_mcp.env_inspect(filter_text="FREEHAND_TEST_SECRET")
    assert env_info["variables"]["FREEHAND_TEST_SECRET_TOKEN"] == "<REDACTED>"

    # Safe ZIP create, list, extract + zip-slip protection.
    arc = tmp_path / "bundle.zip"
    created = wintools_mcp.archive_manage(action="create", archive_path=arc, sources=[str(sub)])
    assert created["files_added"] == 1
    listed = wintools_mcp.archive_manage(action="list", archive_path=arc)
    assert listed["total"] == 1
    out_dir = tmp_path / "unzipped"
    extracted = wintools_mcp.archive_manage(action="extract", archive_path=arc, target_dir=out_dir)
    assert extracted["extracted_files"] == 1

    evil_zip = tmp_path / "evil.zip"
    with zipfile.ZipFile(evil_zip, "w") as zf:
        zf.writestr("../../escape.txt", "nope")
    with pytest.raises(wintools_mcp.WinToolsError, match="unsafe zip member"):
        wintools_mcp.archive_manage(action="extract", archive_path=evil_zip, target_dir=tmp_path / "safe")

    # Full stdio MCP subprocess check.
    spec = {"command": mcp.BUILTIN_PYTHON, "args": ["-m", "freehand.plus.wintools_mcp"]}
    with mcp.Client("win-tools", spec, timeout=20) as c:
        assert len(c.tools()) == len(wintools_mcp.TOOL_DEFINITIONS)
        res = _json_payload(c.call("env_inspect", {"filter": "FREEHAND_TEST_SECRET", "include_path": False}))
        assert res["variables"]["FREEHAND_TEST_SECRET_TOKEN"] == "<REDACTED>"


@pytest.mark.skipif(os.name != "nt", reason="Windows-only native WinRT OCR check")
def test_windows_native_ocr_helper_on_synthetic_image():
    img = Image.new("RGB", (400, 90), "white")
    draw = ImageDraw.Draw(img)
    draw.rectangle([0, 0, 399, 89], fill="white")
    res = computer_win.ocr_image(img)
    assert isinstance(res, dict) and "lines" in res and "language" in res


# ---- Preset registry & Web UI one-click enable all --------------------------------------------------------------- #
def test_mcp_skills_lists_all_four_builtin_windows_plugins(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("FREEHAND_HOME", str(tmp_path / "fh-home"))
    listing = mcp_skills.list_mcp()
    builtins = [p for p in listing["presets"] if p.get("builtin")]
    assert [p["name"] for p in builtins] == ["computer", "browser", "office", "win-tools"]
    assert all(p["command_available"] is True for p in builtins)

    skill_names = {t["name"] for t in mcp_skills.list_skills()["templates"]}
    assert {"computer-control", "windows-browser", "windows-office", "windows-tools"} <= skill_names


def test_web_mcp_panel_enables_all_builtin_windows_plugins_in_one_click(client, chrome_page, monkeypatch):
    monkeypatch.setenv("FREEHAND_COMPUTER_BACKEND", "mock")
    monkeypatch.setenv("FREEHAND_BROWSER_BACKEND", "mock")
    sid = wb.create(client)
    page = chrome_page
    start(page, client, sid)

    page.eval("void openSettings('mcp')")
    page.wait_for("dialog.querySelectorAll('[data-builtin-preset]').length === 4")
    page.eval("Array.from(dialog.querySelectorAll('[data-section=mcp] .settings-block .section-head button'))"
              ".find(b => /Enable all|一键全部启用/.test(b.textContent)).click()")
    page.wait_for("dialog.querySelectorAll('[data-section=mcp] .mcp-server-wrap').length === 4", timeout=15)
    assert page.eval("dialog.querySelectorAll('[data-builtin-preset]').length") == 0

    page.eval("dialog.querySelector('nav [data-tab=skills]').click()")
    page.wait_for("dialog.querySelector('[data-section=skills]').textContent.includes('windows-office')")
    skills_text = page.eval("dialog.querySelector('[data-section=skills]').textContent")
    for expected in ("computer-control", "windows-browser", "windows-office", "windows-tools"):
        assert expected in skills_text
    assert not page.exceptions
