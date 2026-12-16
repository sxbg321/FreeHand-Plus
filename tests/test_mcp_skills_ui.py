"""Offline tests for graphical MCP server and Agent Skills management."""
from __future__ import annotations

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import sys
import threading

import pytest

from freehand import mcp, mcp_skills, session
from freehand.runtime import auth
from freehand.workbench import WorkbenchError
from test_server import Client

FAKE_MCP_SERVER = """
import json, sys
for line in sys.stdin:
    line = line.strip()
    if not line:
        continue
    msg = json.loads(line)
    mid = msg.get("id")
    method = msg.get("method")
    if method == "initialize":
        out = {"jsonrpc": "2.0", "id": mid, "result": {
            "protocolVersion": "2025-06-18",
            "capabilities": {"tools": {}},
            "serverInfo": {"name": "fake", "version": "1.0"},
        }}
    elif method == "tools/list":
        out = {"jsonrpc": "2.0", "id": mid, "result": {"tools": [
            {"name": "echo", "description": "Echo a message",
             "inputSchema": {"type": "object", "properties": {"text": {"type": "string"}}}}
        ]}}
    elif method == "tools/call":
        args = (msg.get("params") or {}).get("arguments") or {}
        out = {"jsonrpc": "2.0", "id": mid, "result": {
            "content": [{"type": "text", "text": "echo:" + str(args.get("text", ""))}]
        }}
    else:
        continue
    sys.stdout.write(json.dumps(out) + "\\n")
    sys.stdout.flush()
"""


def test_mcp_graphical_crud_import_export_and_live_tool_test(tmp_path):
    script = tmp_path / "fake_mcp.py"
    script.write_text(FAKE_MCP_SERVER, encoding="utf-8")
    client = Client(tmp_path / "project")
    try:
        code, initial = client.request("/api/workbench/mcp")
        assert code == 200 and initial["items"] == [] and len(initial["presets"]) >= 6

        # Save stdio server
        code, res = client.request("/api/workbench/mcp", {
            "operation": "save",
            "name": "local-echo",
            "kind": "stdio",
            "command": sys.executable,
            "args": [str(script)],
            "env": {"DEMO_FLAG": "1"},
            "enabled": True,
        })
        assert code == 200 and res["ok"]

        # Test connection + list tools with schema
        code, tested = client.request("/api/workbench/mcp-test", {"name": "local-echo"})
        assert code == 200 and tested["ok"] and tested["latency_ms"] >= 1
        assert tested["tools"][0]["name"] == "echo"
        assert tested["tools"][0]["inputSchema"]["type"] == "object"

        # Interactive tool test-call
        code, called = client.request("/api/workbench/mcp-test", {
            "name": "local-echo", "tool": "echo", "arguments": {"text": "你好MCP"},
        })
        assert code == 200 and called["ok"] and "echo:你好MCP" in called["output"]

        # Toggle disabled: hidden from agent mcp.servers(), kept in graphical list_mcp()
        code, _ = client.request("/api/workbench/mcp", {"operation": "toggle", "name": "local-echo", "enabled": False})
        assert code == 200
        assert "local-echo" not in mcp.servers(session.load_settings())
        code, listed = client.request("/api/workbench/mcp")
        assert listed["items"][0]["name"] == "local-echo" and listed["items"][0]["enabled"] is False

        # Edit & rename server
        code, _ = client.request("/api/workbench/mcp", {
            "operation": "save",
            "previous_name": "local-echo",
            "name": "echo-v2",
            "kind": "stdio",
            "command": sys.executable,
            "args": [str(script)],
            "enabled": True,
        })
        assert code == 200
        assert "echo-v2" in mcp.servers(session.load_settings())
        assert "local-echo" not in mcp.servers(session.load_settings(), include_disabled=True)

        # Export & import Claude/Cursor mcpServers format
        code, exported = client.request("/api/workbench/mcp", {"operation": "export"})
        assert code == 200 and "echo-v2" in exported["mcpServers"]
        code, imported = client.request("/api/workbench/mcp", {
            "operation": "import",
            "conflict": "skip",
            "bundle": {"mcpServers": {
                "echo-v2": {"command": "ignored"},
                "remote-docs": {"url": "https://example.com/mcp", "headers": {"X-Test": "1"}},
            }},
        })
        assert code == 200 and imported["imported"] == 1 and imported["skipped"] == 1

        # Remove requires confirm=True
        code, _ = client.request("/api/workbench/mcp", {"operation": "remove", "name": "remote-docs"})
        assert code == 400
        code, _ = client.request("/api/workbench/mcp", {"operation": "remove", "name": "remote-docs", "confirm": True})
        assert code == 200
    finally:
        client.close()


def test_skills_graphical_manager_user_project_and_toggle(tmp_path):
    project = tmp_path / "project"
    project.mkdir()
    proj_skill = project / ".freehand" / "skills" / "proj-helper" / "SKILL.md"
    proj_skill.parent.mkdir(parents=True)
    proj_skill.write_text("---\nname: proj-helper\ndescription: Project helper skill\n---\nHello\n", encoding="utf-8")

    client = Client(project)
    try:
        session.set_trust(project, True)
        code, res = client.request("/api/workbench/skill", {
            "name": "my-review",
            "text": "---\nname: my-review\ndescription: Custom review rules\n---\nCheck tests.\n",
        })
        assert code == 200 and res["ok"]

        code, data = client.request(f"/api/workbench/skills?folder={project}")
        assert code == 200 and len(data["templates"]) >= 4
        by_name = {item["name"]: item for item in data["items"]}
        assert by_name["my-review"]["scope"] == "user" and by_name["my-review"]["editable"] is True
        assert by_name["proj-helper"]["scope"] == "project" and by_name["proj-helper"]["editable"] is False
        assert by_name["my-review"]["enabled"] is True

        # Disable user skill: excluded from session.skills() but still visible in workbench manager
        code, toggled = client.request("/api/workbench/skill", {
            "operation": "toggle", "name": "my-review", "enabled": False,
        })
        assert code == 200 and toggled["enabled"] is False
        active_names = {s["name"] for s in session.skills(project, project=True)}
        assert "my-review" not in active_names and "proj-helper" in active_names
        code, after = client.request(f"/api/workbench/skills?folder={project}")
        assert next(i for i in after["items"] if i["name"] == "my-review")["enabled"] is False

        # Re-enable
        code, _ = client.request("/api/workbench/skill", {"operation": "toggle", "name": "my-review", "enabled": True})
        assert code == 200
        assert "my-review" in {s["name"] for s in session.skills(project, project=True)}
    finally:
        client.close()


def test_mcp_runtime_dependency_detection_and_missing_command_hint(tmp_path):
    client = Client(tmp_path / "project")
    try:
        code, res = client.request("/api/workbench/mcp", {
            "operation": "save",
            "name": "missing-bin",
            "kind": "stdio",
            "command": "nonexistent_mcp_cmd_xyz",
            "args": [],
        })
        assert code == 200 and res["ok"]

        code, listed = client.request("/api/workbench/mcp")
        assert code == 200
        rt_names = {r["name"] for r in listed["runtimes"]}
        assert {"npx", "uvx", "python", "docker"} <= rt_names
        assert any(r["name"] == "python" and r["available"] for r in listed["runtimes"])
        srv = next(i for i in listed["items"] if i["name"] == "missing-bin")
        assert srv["command_available"] is False
    finally:
        client.close()


def test_skill_github_url_resolution_and_fetch_for_review(tmp_path):
    assert mcp_skills.resolve_skill_urls("https://github.com/acme/repo/blob/main/skills/foo/SKILL.md") == [
        "https://raw.githubusercontent.com/acme/repo/main/skills/foo/SKILL.md",
    ]
    assert mcp_skills.resolve_skill_urls("https://github.com/acme/repo/tree/dev/skills/bar") == [
        "https://raw.githubusercontent.com/acme/repo/dev/skills/bar/SKILL.md",
    ]
    assert mcp_skills.resolve_skill_urls("acme/repo/skills/baz") == [
        "https://raw.githubusercontent.com/acme/repo/main/skills/baz/SKILL.md",
        "https://raw.githubusercontent.com/acme/repo/master/skills/baz/SKILL.md",
    ]
    for bad in ("http://example.com/SKILL.md", "https://192.168.1.5/SKILL.md", "not a url"):
        with pytest.raises(WorkbenchError):
            mcp_skills.resolve_skill_urls(bad)

    skill_body = "---\nname: remote-audit\ndescription: Audit Python dependencies safely\n---\n# Audit\nRun checks.\n"

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            if self.path == "/skills/remote-audit/SKILL.md":
                raw = skill_body.encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/markdown; charset=utf-8")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)
            else:
                self.send_response(404)
                self.end_headers()

    srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()
    client = Client(tmp_path / "project")
    try:
        url = f"http://127.0.0.1:{srv.server_port}/skills/remote-audit/SKILL.md"
        code, got = client.request("/api/workbench/skill-fetch", {"url": url})
        assert code == 200 and got["ok"]
        assert got["name"] == "remote-audit"
        assert got["description"] == "Audit Python dependencies safely"
        assert got["text"] == skill_body
        assert got["source_url"] == url
        # Fetching only previews for human review; nothing is saved to disk yet.
        assert not (auth.home() / "skills" / "remote-audit" / "SKILL.md").exists()
    finally:
        client.close()
        srv.shutdown()
        srv.server_close()
