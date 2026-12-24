"""Built-in stdio MCP server exposing FreeHand's computer-control tools.

Run directly with `python -m freehand.plus.computer_mcp` or via FreeHand's built-in
`computer` MCP preset (`builtin:python -m freehand.plus.computer_mcp`).
"""
from __future__ import annotations

import json
import sys
from typing import Any, BinaryIO

from freehand import __version__
from freehand.plus.computer import ComputerController, ComputerError, TOOL_DEFINITIONS, default_backend

PROTOCOL_VERSION = "2025-06-18"


def _write_message(stream: BinaryIO, payload: dict[str, Any]) -> None:
    stream.write((json.dumps(payload, ensure_ascii=False) + "\n").encode("utf-8"))
    stream.flush()


def handle_message(message: dict[str, Any], controller: ComputerController) -> dict[str, Any] | None:
    """Process one JSON-RPC 2.0 MCP message; return None for notifications."""
    method = message.get("method")
    req_id = message.get("id")
    if not isinstance(method, str):
        if req_id is not None:
            return {"jsonrpc": "2.0", "id": req_id, "error": {"code": -32600, "message": "Invalid Request"}}
        return None

    # Notifications carry no id and expect no reply.
    if req_id is None:
        return None

    params = message.get("params")
    if params is None:
        params = {}
    if not isinstance(params, dict):
        return {"jsonrpc": "2.0", "id": req_id, "error": {"code": -32602, "message": "params must be a JSON object"}}

    if method == "initialize":
        proto = str(params.get("protocolVersion") or PROTOCOL_VERSION)
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {
                "protocolVersion": proto,
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "freehand-computer", "version": __version__},
            },
        }
    if method == "ping":
        return {"jsonrpc": "2.0", "id": req_id, "result": {}}
    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": req_id, "result": {"tools": TOOL_DEFINITIONS}}
    if method == "tools/call":
        name = params.get("name")
        if not isinstance(name, str) or not name:
            return {"jsonrpc": "2.0", "id": req_id, "error": {"code": -32602, "message": "Missing tool name"}}
        arguments = params.get("arguments")
        if arguments is not None and not isinstance(arguments, dict):
            return {"jsonrpc": "2.0", "id": req_id,
                    "error": {"code": -32602, "message": "arguments must be a JSON object"}}
        try:
            result = controller.call_tool(name, arguments or {})
        except KeyError:
            return {"jsonrpc": "2.0", "id": req_id, "error": {"code": -32602, "message": f"Unknown tool: {name}"}}
        except ComputerError as exc:
            result = {"isError": True, "content": [{"type": "text", "text": str(exc)}]}
        except Exception as exc:
            result = {"isError": True, "content": [{"type": "text", "text": f"Unexpected error: {exc}"}]}
        return {"jsonrpc": "2.0", "id": req_id, "result": result}

    return {"jsonrpc": "2.0", "id": req_id, "error": {"code": -32601, "message": f"Method not found: {method}"}}


def serve(
    stdin: BinaryIO | None = None,
    stdout: BinaryIO | None = None,
    controller: ComputerController | None = None,
) -> int:
    in_stream = stdin or sys.stdin.buffer
    out_stream = stdout or sys.stdout.buffer
    ctrl = controller or ComputerController(default_backend())

    for raw in in_stream:
        line = raw.decode("utf-8", "replace").strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except ValueError as exc:
            _write_message(out_stream, {
                "jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": f"Parse error: {exc}"},
            })
            continue
        if not isinstance(msg, dict):
            _write_message(out_stream, {
                "jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "Invalid Request"},
            })
            continue
        reply = handle_message(msg, ctrl)
        if reply is not None:
            _write_message(out_stream, reply)
    return 0


def main() -> int:
    return serve()


if __name__ == "__main__":
    raise SystemExit(main())
