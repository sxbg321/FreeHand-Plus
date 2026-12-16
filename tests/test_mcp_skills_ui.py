"""Offline tests for graphical MCP server and Agent Skills management."""
from __future__ import annotations

import sys

from freehand import mcp, session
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
