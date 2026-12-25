"""Built-in stdio MCP server exposing FreeHand's computer-control tools.

Run directly with `python -m freehand.plus.computer_mcp` or via FreeHand's built-in
`computer` MCP preset (`builtin:python -m freehand.plus.computer_mcp`).
"""
from __future__ import annotations

from typing import Any, BinaryIO

from freehand.plus import mcp_stdio
from freehand.plus.computer import ComputerController, ComputerError, TOOL_DEFINITIONS, default_backend

PROTOCOL_VERSION = mcp_stdio.PROTOCOL_VERSION


def handle_message(message: dict[str, Any], controller: ComputerController) -> dict[str, Any] | None:
    return mcp_stdio.handle_message(
        message,
        server_name="freehand-computer",
        tools=TOOL_DEFINITIONS,
        call_tool=controller.call_tool,
        error_types=(ComputerError,),
    )


def serve(
    stdin: BinaryIO | None = None,
    stdout: BinaryIO | None = None,
    controller: ComputerController | None = None,
) -> int:
    ctrl = controller or ComputerController(default_backend())
    return mcp_stdio.serve(
        server_name="freehand-computer",
        tools=TOOL_DEFINITIONS,
        call_tool=ctrl.call_tool,
        error_types=(ComputerError,),
        stdin=stdin,
        stdout=stdout,
    )


def main() -> int:
    return serve()


if __name__ == "__main__":
    raise SystemExit(main())
