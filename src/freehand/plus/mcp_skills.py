"""Graphical management backend for MCP servers and Agent Skills."""
from __future__ import annotations

from copy import deepcopy
import ipaddress
import json
import os
from pathlib import Path
import re
import shutil
import sys
import time
from typing import Any
import urllib.error
import urllib.request
from urllib.parse import urlsplit

from freehand import mcp, session
from freehand.runtime import auth
from freehand.workbench import WorkbenchError, endpoint, inside, require

MCP_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,79}")
SKILL_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,80}")

RUNTIME_GUIDES: dict[str, dict[str, str]] = {
    "npx": {
        "label": "Node.js (npx)",
        "hint": "Install Node.js LTS to run npx-based MCP servers.",
        "hint_zh": "需要安装 Node.js LTS 以运行基于 npx 的 MCP 服务。",
        "install_win": "winget install OpenJS.NodeJS.LTS",
        "install_unix": "brew install node  # or https://nodejs.org",
    },
    "node": {
        "label": "Node.js",
        "hint": "Install Node.js LTS.",
        "hint_zh": "需要安装 Node.js LTS。",
        "install_win": "winget install OpenJS.NodeJS.LTS",
        "install_unix": "brew install node  # or https://nodejs.org",
    },
    "uvx": {
        "label": "uv (uvx)",
        "hint": "Install uv to run Python MCP servers via uvx.",
        "hint_zh": "需要安装 uv 以通过 uvx 运行 Python MCP 服务。",
        "install_win": 'powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"',
        "install_unix": "curl -LsSf https://astral.sh/uv/install.sh | sh",
    },
    "python": {
        "label": "Python",
        "hint": "Install Python 3.10+.",
        "hint_zh": "需要安装 Python 3.10 及以上版本。",
        "install_win": "winget install Python.Python.3.12",
        "install_unix": "brew install python",
    },
    "docker": {
        "label": "Docker",
        "hint": "Install Docker Desktop to run containerized MCP servers.",
        "hint_zh": "需要安装 Docker 以运行容器化 MCP 服务。",
        "install_win": "winget install Docker.DockerDesktop",
        "install_unix": "https://docs.docker.com/get-docker/",
    },
}

MCP_PRESETS: list[dict[str, Any]] = [
    {
        "id": "computer",
        "name": "computer",
        "builtin": True,
        "companion_skill": "computer-control",
        "label": "Computer Control (Built-in)",
        "label_zh": "电脑控制（内置插件）",
        "description": (
            "Built-in desktop automation: screenshots with coordinate grid, mouse clicks/drag/scroll, "
            "Unicode & Chinese typing, hotkeys, window management, and clipboard. Zero external dependencies."
        ),
        "description_zh": (
            "内置桌面自动化插件：屏幕截图（支持坐标网格）、鼠标点击/拖拽/滚轮、中英文与快捷键输入、"
            "窗口切换与剪贴板读写，零外部依赖。"
        ),
        "kind": "stdio",
        "command": mcp.BUILTIN_PYTHON,
        "args": ["-m", "freehand.plus.computer_mcp"],
        "env": {},
    },
    {
        "id": "filesystem",
        "name": "filesystem",
        "label": "Filesystem",
        "label_zh": "本地文件系统",
        "description": "Read, search and manage files inside allowed directories.",
        "description_zh": "读写、检索并管理指定目录内的本地文件。",
        "kind": "stdio",
        "command": "npx",
        "args": ["-y", "@modelcontextprotocol/server-filesystem", "."],
        "env": {},
    },
    {
        "id": "fetch",
        "name": "fetch",
        "label": "Fetch Web",
        "label_zh": "网页抓取 Fetch",
        "description": "Fetch web pages and convert HTML to clean Markdown.",
        "description_zh": "抓取网页内容并转换为易读的 Markdown。",
        "kind": "stdio",
        "command": "uvx",
        "args": ["mcp-server-fetch"],
        "env": {},
    },
    {
        "id": "memory",
        "name": "memory",
        "label": "Knowledge Graph Memory",
        "label_zh": "知识图谱记忆",
        "description": "Persistent entity-relation memory across sessions.",
        "description_zh": "基于实体关系图谱的跨会话持久记忆。",
        "kind": "stdio",
        "command": "npx",
        "args": ["-y", "@modelcontextprotocol/server-memory"],
        "env": {},
    },
    {
        "id": "git",
        "name": "git",
        "label": "Git Tools",
        "label_zh": "Git 仓库工具",
        "description": "Inspect Git history, diffs, branches and status.",
        "description_zh": "查询 Git 历史、差异、分支与仓库状态。",
        "kind": "stdio",
        "command": "uvx",
        "args": ["mcp-server-git", "--repository", "."],
        "env": {},
    },
    {
        "id": "sqlite",
        "name": "sqlite",
        "label": "SQLite Database",
        "label_zh": "SQLite 数据库",
        "description": "Query schemas and run SQL against a local SQLite database.",
        "description_zh": "查询表结构并对本地 SQLite 数据库执行 SQL。",
        "kind": "stdio",
        "command": "uvx",
        "args": ["mcp-server-sqlite", "--db-path", "./app.db"],
        "env": {},
    },
    {
        "id": "playwright",
        "name": "playwright",
        "label": "Playwright Browser",
        "label_zh": "Playwright 浏览器",
        "description": "Control a headless or visible browser for testing and scraping.",
        "description_zh": "控制浏览器进行页面交互、自动化测试与截图。",
        "kind": "stdio",
        "command": "npx",
        "args": ["-y", "@playwright/mcp@latest"],
        "env": {},
    },
    {
        "id": "github",
        "name": "github",
        "label": "GitHub",
        "label_zh": "GitHub 接口",
        "description": "Search repositories, issues, pull requests and files via GitHub API.",
        "description_zh": "通过 GitHub API 查询仓库、Issue、PR 与代码。",
        "kind": "stdio",
        "command": "npx",
        "args": ["-y", "@modelcontextprotocol/server-github"],
        "env": {"GITHUB_PERSONAL_ACCESS_TOKEN": "${GITHUB_TOKEN}"},
    },
    {
        "id": "context7",
        "name": "context7",
        "label": "Context7 Docs",
        "label_zh": "Context7 开发文档",
        "description": "Look up up-to-date library documentation and code examples.",
        "description_zh": "查询最新第三方库文档与官方代码示例。",
        "kind": "stdio",
        "command": "npx",
        "args": ["-y", "@upstash/context7-mcp"],
        "env": {},
    },
]

SKILL_TEMPLATES: list[dict[str, str]] = [
    {
        "id": "computer-control",
        "name": "computer-control",
        "label": "Computer Control",
        "label_zh": "电脑控制操作指南",
        "description": "Use the built-in computer MCP server safely to inspect the screen and automate desktop UI.",
        "description_zh": "指导模型通过内置 computer MCP 插件完成截图观测、鼠标键盘操作与窗口控制。",
        "text": (
            "---\n"
            "name: computer-control\n"
            "description: Automate the desktop GUI using the built-in computer MCP server "
            "(screenshot, mouse, keyboard, windows, clipboard)\n"
            "---\n\n"
            "# Computer Control\n\n"
            "When the user asks you to inspect or operate desktop applications via GUI, "
            "use the `computer` MCP server.\n\n"
            "## Workflow\n"
            "1. Discover available tools once if needed: `freehand mcp tools computer`.\n"
            "2. Start by checking the desktop layout or capturing a screenshot:\n"
            "   - `freehand mcp call computer screen_info '{}'`\n"
            "   - `freehand mcp call computer screenshot '{\"grid\": true}'`\n"
            "   - `screenshot` saves the image file and prints its path plus `origin_x`, `origin_y`, `scale_x`, "
            "`scale_y`.\n"
            "3. Inspect the saved screenshot before clicking so you never guess coordinates. The grid labels show "
            "exact screen pixel coordinates.\n"
            "4. Prefer keyboard shortcuts (`key_press`) and window actions (`list_windows`, `focus_window`) when "
            "more reliable than blind clicking. Use `key_type` for English or Chinese/Unicode text.\n"
            "5. After performing an action (or `wait`), take a fresh screenshot to verify the UI changed as expected.\n"
            "6. Before destructive GUI actions (deleting files, submitting payments, sending external messages), "
            "confirm with the user first.\n"
        ),
    },
    {
        "id": "code-review",
        "name": "code-review",
        "label": "Code Review",
        "label_zh": "代码评审",
        "description": "Review code changes for bugs, security risks and edge cases.",
        "description_zh": "系统性检查代码变更中的缺陷、安全隐患与边界情况。",
        "text": (
            "---\n"
            "name: code-review\n"
            "description: Review code changes for correctness, edge cases, security and maintainability\n"
            "---\n\n"
            "# Code Review\n\n"
            "1. Inspect modified files and git diff carefully.\n"
            "2. Prioritize real bugs, regressions, race conditions, and security issues.\n"
            "3. Report findings with exact file paths, line numbers, and concrete fixes.\n"
            "4. Avoid nitpicks unless explicitly asked.\n"
        ),
    },
    {
        "id": "release-notes",
        "name": "release-notes",
        "label": "Release Notes",
        "label_zh": "发布说明",
        "description": "Draft structured release notes from recent git commits.",
        "description_zh": "根据近期 Git 提交记录生成结构化版本发布说明。",
        "text": (
            "---\n"
            "name: release-notes\n"
            "description: Generate concise, user-facing release notes from git history\n"
            "---\n\n"
            "# Release Notes\n\n"
            "1. Inspect commits since the previous tag with `git log`.\n"
            "2. Group changes into Highlights, New Features, Fixes, and Breaking Changes.\n"
            "3. Write in clear, user-facing language without internal noise.\n"
        ),
    },
    {
        "id": "unit-tests",
        "name": "unit-tests",
        "label": "Unit Test Authoring",
        "label_zh": "单元测试编写",
        "description": "Write focused offline unit tests covering happy paths and edge cases.",
        "description_zh": "为模块编写覆盖正常流程与异常边界的离线单元测试。",
        "text": (
            "---\n"
            "name: unit-tests\n"
            "description: Design and implement fast, deterministic unit tests for modified modules\n"
            "---\n\n"
            "# Unit Tests\n\n"
            "1. Identify public functions, edge cases, and error paths.\n"
            "2. Keep tests deterministic and offline (mock network and external services).\n"
            "3. Run the targeted test suite and verify everything passes cleanly.\n"
        ),
    },
    {
        "id": "architecture-summary",
        "name": "architecture-summary",
        "label": "Architecture Summary",
        "label_zh": "架构梳理",
        "description": "Analyze repository structure, key modules and data flows.",
        "description_zh": "梳理代码仓库目录结构、核心模块职责与关键数据流。",
        "text": (
            "---\n"
            "name: architecture-summary\n"
            "description: Map out repository layout, module boundaries, and core execution flows\n"
            "---\n\n"
            "# Architecture Summary\n\n"
            "1. Map entry points, core modules, storage layers, and external interfaces.\n"
            "2. Highlight key invariants and configuration surfaces.\n"
            "3. Present a concise overview with clickable file references.\n"
        ),
    },
    {
        "id": "weekly-report",
        "name": "weekly-report",
        "label": "Weekly Report",
        "label_zh": "工作周报",
        "description": "Summarize completed work, ongoing tasks and next week's plan.",
        "description_zh": "整理本周已完成成果、进行中事项与下周工作计划。",
        "text": (
            "---\n"
            "name: weekly-report\n"
            "description: Summarize weekly progress from git commits and notes into a structured report\n"
            "---\n\n"
            "# Weekly Report\n\n"
            "Organize the summary into:\n"
            "- 本周完成（关键交付与量化结果）\n"
            "- 进行中与风险项\n"
            "- 下周计划\n"
        ),
    },
]


def _clean_pairs(raw: Any, label: str) -> dict[str, str]:
    if raw is None:
        return {}
    require(isinstance(raw, dict) and len(raw) <= 100, f"{label} must be a JSON object of up to 100 entries.")
    out: dict[str, str] = {}
    for k, v in raw.items():
        require(isinstance(k, str) and 0 < len(k.strip()) <= 200 and isinstance(v, str) and len(v) <= 20000,
                f"Invalid entry in {label}.")
        out[k.strip()] = v
    return out


def _validate_mcp_spec(data: dict[str, Any]) -> dict[str, Any]:
    kind = data.get("kind")
    if not kind:
        kind = "http" if data.get("url") else "stdio"
    require(kind in ("stdio", "http"), "MCP transport kind must be stdio or http.")
    disabled = data.get("disabled")
    if "enabled" in data and disabled is None:
        require(type(data["enabled"]) is bool, "enabled must be true or false.")
        disabled = not data["enabled"]
    else:
        require(disabled is None or type(disabled) is bool, "disabled must be true or false.")
    spec: dict[str, Any] = {}
    if kind == "http":
        url = endpoint(data.get("url"), allow_lan=True)
        headers = _clean_pairs(data.get("headers"), "headers")
        spec = {"url": url, **({"headers": headers} if headers else {})}
    else:
        cmd = data.get("command")
        require(isinstance(cmd, str) and 0 < len(cmd.strip()) <= 1000, "Command is required for stdio MCP servers.")
        raw_args = data.get("args", [])
        require(isinstance(raw_args, list) and len(raw_args) <= 100
                and all(isinstance(a, str) and len(a) <= 4000 for a in raw_args),
                "args must be a list of strings.")
        env = _clean_pairs(data.get("env"), "env")
        cwd = data.get("cwd")
        require(cwd is None or (isinstance(cwd, str) and len(cwd.strip()) <= 1000), "Invalid working directory.")
        spec = {
            "command": cmd.strip(),
            "args": list(raw_args),
            **({"env": env} if env else {}),
            **({"cwd": cwd.strip()} if isinstance(cwd, str) and cwd.strip() else {}),
        }
    if disabled:
        spec["disabled"] = True
    return spec


def _find_command(cmd: str) -> str:
    raw = str(cmd or "").strip()
    if not raw:
        return ""
    if raw == mcp.BUILTIN_PYTHON:
        return sys.executable
    found = shutil.which(raw)
    if found:
        return found
    p = Path(raw)
    return str(p) if p.is_file() else ""


def _runtime_key(cmd: str) -> str:
    stem = Path(str(cmd or "").strip()).stem.lower()
    if stem in ("python3", "py"):
        return "python"
    return stem


def _install_cmd(key: str) -> str:
    guide = RUNTIME_GUIDES.get(key)
    if not guide:
        return ""
    return guide["install_win"] if os.name == "nt" else guide["install_unix"]


def detect_mcp_runtimes() -> list[dict[str, Any]]:
    rows = []
    for name in ("npx", "uvx", "python", "docker"):
        path = _find_command(name) or (_find_command("python3") if name == "python" else "")
        guide = RUNTIME_GUIDES[name]
        rows.append({
            "name": name,
            "label": guide["label"],
            "available": bool(path),
            "path": path,
            "hint": guide["hint"],
            "hint_zh": guide["hint_zh"],
            "install_command": _install_cmd(name),
        })
    return rows


def list_mcp() -> dict[str, Any]:
    raw = mcp.servers(session.load_settings(), include_disabled=True)
    items = []
    for name, spec in raw.items():
        kind = "http" if spec.get("url") else "stdio"
        cmd = str(spec.get("command") or "")
        cmd_path = _find_command(cmd) if kind == "stdio" else ""
        rkey = _runtime_key(cmd) if kind == "stdio" else ""
        guide = RUNTIME_GUIDES.get(rkey)
        items.append({
            "name": name,
            "kind": kind,
            "builtin": cmd == mcp.BUILTIN_PYTHON,
            "enabled": not bool(spec.get("disabled")),
            "target": mcp.describe(spec),
            "command": cmd,
            "command_available": True if kind == "http" else bool(cmd_path),
            "command_path": cmd_path,
            "missing_hint": "" if (kind == "http" or cmd_path or not guide) else guide["hint"],
            "missing_hint_zh": "" if (kind == "http" or cmd_path or not guide) else guide["hint_zh"],
            "install_command": "" if (kind == "http" or cmd_path) else _install_cmd(rkey),
            "args": list(spec.get("args") or []),
            "env": dict(spec.get("env") or {}),
            "cwd": str(spec.get("cwd") or ""),
            "url": str(spec.get("url") or ""),
            "headers": dict(spec.get("headers") or {}),
        })
    presets = []
    for preset in MCP_PRESETS:
        cmd = str(preset.get("command") or "")
        avail = True if preset.get("kind") == "http" else bool(_find_command(cmd))
        rkey = _runtime_key(cmd)
        presets.append({
            **preset,
            "command_available": avail,
            "install_command": "" if avail else _install_cmd(rkey),
        })
    return {"items": items, "presets": presets, "runtimes": detect_mcp_runtimes()}


def mutate_mcp(data: dict[str, Any]) -> dict[str, Any]:
    require(isinstance(data, dict), "Invalid MCP request.")
    op = data.get("operation", "save")
    require(op in ("save", "toggle", "remove", "import", "export"), "Unknown MCP operation.")
    if op == "export":
        raw = mcp.servers(session.load_settings(), include_disabled=True)
        return {"mcpServers": deepcopy(raw)}
    with session._settings_lock():
        settings = session.read_settings()
        current = settings.get("mcp_servers")
        servers_map: dict[str, Any] = deepcopy(current) if isinstance(current, dict) else {}
        if op == "import":
            payload = data.get("bundle")
            require(isinstance(payload, dict), "Import payload must be a JSON object.")
            source = payload.get("mcpServers") if isinstance(payload.get("mcpServers"), dict) else (
                payload.get("mcp_servers") if isinstance(payload.get("mcp_servers"), dict) else None
            )
            require(isinstance(source, dict) and 0 < len(source) <= 100,
                    "JSON must contain an mcpServers or mcp_servers object with 1–100 entries.")
            conflict = data.get("conflict", "overwrite")
            require(conflict in ("overwrite", "skip"), "conflict must be overwrite or skip.")
            imported = updated = skipped = 0
            for srv_name, srv_spec in source.items():
                require(isinstance(srv_name, str) and MCP_NAME.fullmatch(srv_name),
                        f"Invalid MCP server name: {srv_name}")
                require(isinstance(srv_spec, dict), f"Server {srv_name} must be an object.")
                clean_spec = _validate_mcp_spec(srv_spec)
                if srv_name in servers_map:
                    if conflict == "skip":
                        skipped += 1
                        continue
                    updated += 1
                else:
                    imported += 1
                servers_map[srv_name] = clean_spec
            require(len(servers_map) <= 100, "At most 100 MCP servers can be configured.")
            settings["mcp_servers"] = servers_map
            session.write_settings(settings)
            return {"ok": True, "imported": imported, "updated": updated, "skipped": skipped,
                    "total": len(servers_map)}

        name = data.get("name", "")
        require(isinstance(name, str) and MCP_NAME.fullmatch(name),
                "Server name must use letters, digits, _, . or - (1–80 chars).")
        if op == "remove":
            require(data.get("confirm") is True, "Confirm removing the MCP server.")
            require(name in servers_map, "MCP server not found.", 404)
            del servers_map[name]
        elif op == "toggle":
            require(name in servers_map, "MCP server not found.", 404)
            enabled = data.get("enabled")
            require(type(enabled) is bool, "enabled must be true or false.")
            spec = deepcopy(servers_map[name])
            if enabled:
                spec.pop("disabled", None)
            else:
                spec["disabled"] = True
            servers_map[name] = spec
        else:
            prev = data.get("previous_name")
            require(prev is None or (isinstance(prev, str) and MCP_NAME.fullmatch(prev)), "Invalid previous name.")
            spec = _validate_mcp_spec(data)
            if prev and prev != name and prev in servers_map:
                del servers_map[prev]
            servers_map[name] = spec
            require(len(servers_map) <= 100, "At most 100 MCP servers can be configured.")
        settings["mcp_servers"] = servers_map
        session.write_settings(settings)
    return {"ok": True, "name": name}


def _format_tool_result(result: dict[str, Any]) -> str:
    parts: list[str] = []
    for item in result.get("content") or []:
        if not isinstance(item, dict):
            continue
        kind = item.get("type")
        if kind == "text" and isinstance(item.get("text"), str):
            parts.append(item["text"])
        elif kind == "image":
            parts.append(f"[image: {item.get('mimeType') or 'image'}]")
        elif kind == "resource":
            res = item.get("resource") if isinstance(item.get("resource"), dict) else {}
            parts.append(str(res.get("text") or res.get("uri") or "[resource]"))
        else:
            parts.append(json.dumps(item, ensure_ascii=False))
    if parts:
        return "\n".join(parts)
    if "structuredContent" in result:
        return json.dumps(result["structuredContent"], ensure_ascii=False, indent=2)
    return json.dumps(result, ensure_ascii=False, indent=2)


def test_mcp(data: dict[str, Any]) -> dict[str, Any]:
    require(isinstance(data, dict), "Invalid MCP test request.")
    name = data.get("name", "")
    require(isinstance(name, str) and MCP_NAME.fullmatch(name), "Invalid MCP server name.")
    spec = mcp.servers(session.load_settings(), include_disabled=True).get(name)
    require(spec is not None, "No such MCP server.", 404)
    tool_name = data.get("tool")
    start = time.monotonic()
    try:
        with mcp.Client(name, spec, timeout=25) as client:
            if tool_name is not None:
                require(isinstance(tool_name, str) and 0 < len(tool_name) <= 200, "Invalid tool name.")
                args = data.get("arguments") or {}
                require(isinstance(args, dict), "Tool arguments must be a JSON object.")
                result = client.call(tool_name, args)
                elapsed = max(1, round((time.monotonic() - start) * 1000))
                return {
                    "ok": True,
                    "name": name,
                    "tool": tool_name,
                    "latency_ms": elapsed,
                    "is_error": bool(result.get("isError")),
                    "output": _format_tool_result(result),
                }
            tools = client.tools()
    except mcp.McpError as exc:
        raise WorkbenchError(f"{name}: {exc}", 502, code="mcp_error") from None
    elapsed = max(1, round((time.monotonic() - start) * 1000))
    return {
        "ok": True,
        "name": name,
        "latency_ms": elapsed,
        "tools": [
            {
                "name": str(t.get("name") or ""),
                "description": str(t.get("description") or "").strip()[:400],
                "inputSchema": t.get("inputSchema") if isinstance(t.get("inputSchema"), dict) else {},
            }
            for t in tools
        ],
    }


def list_skills(cwd: Path | None = None, *, include_project: bool = False) -> dict[str, Any]:
    disabled_raw = session.load_settings().get("disabled_skills")
    disabled = {str(x).lower() for x in disabled_raw} if isinstance(disabled_raw, list) else set()
    user_root = auth.home() / "skills"
    rows: list[dict[str, Any]] = []
    seen_paths: set[str] = set()
    for path in sorted(user_root.glob("*/SKILL.md")) if user_root.is_dir() else []:
        if path.is_symlink() or path.parent.is_symlink():
            continue
        try:
            stat = path.stat()
            if stat.st_size > 1_000_000:
                continue
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        meta = session.front_matter(text[:8000])
        folder_name = path.parent.name
        rows.append({
            "name": folder_name,
            "title": meta.get("name") or folder_name,
            "description": " ".join((meta.get("description") or "").split())[:500],
            "text": text,
            "path": str(path),
            "scope": "user",
            "editable": True,
            "enabled": folder_name.lower() not in disabled and (meta.get("name") or "").lower() not in disabled,
            "bytes": stat.st_size,
            "updated": stat.st_mtime,
        })
        seen_paths.add(str(path.resolve()))
    if include_project and cwd is not None:
        for item in session.skills(cwd, project=True, include_disabled=True):
            p = Path(item["path"])
            try:
                resolved = str(p.resolve())
                if resolved in seen_paths or not p.is_file():
                    continue
                stat = p.stat()
                if stat.st_size > 1_000_000:
                    continue
                text = p.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            rows.append({
                "name": item["name"],
                "title": item["name"],
                "description": item.get("description") or "",
                "text": text,
                "path": str(p),
                "scope": "project",
                "editable": False,
                "enabled": item["name"].lower() not in disabled,
                "bytes": stat.st_size,
                "updated": stat.st_mtime,
            })
            seen_paths.add(resolved)
    return {"items": rows, "templates": SKILL_TEMPLATES}


def mutate_skill(data: dict[str, Any]) -> dict[str, Any]:
    require(isinstance(data, dict), "Invalid skill request.")
    op = data.get("operation")
    name = data.get("name", "")
    require(isinstance(name, str) and SKILL_NAME.fullmatch(name),
            "Use letters, numbers, dots, underscores or dashes for the skill name.")
    if op == "toggle":
        enabled = data.get("enabled")
        require(type(enabled) is bool, "enabled must be true or false.")
        with session._settings_lock():
            settings = session.read_settings()
            cur = settings.get("disabled_skills")
            disabled = [str(x) for x in cur if isinstance(x, str)] if isinstance(cur, list) else []
            low = name.lower()
            disabled = [x for x in disabled if x.lower() != low]
            if not enabled:
                disabled.append(name)
            if disabled:
                settings["disabled_skills"] = disabled
            else:
                settings.pop("disabled_skills", None)
            session.write_settings(settings)
        return {"ok": True, "name": name, "enabled": enabled}

    root = auth.home() / "skills"
    path = inside(root, name, exists=False)
    require(path.parent == root.resolve() and not path.is_symlink(), "Invalid skill folder.")
    target = path / "SKILL.md"
    require(not target.is_symlink(), "A linked skill cannot be edited here.")
    if data.get("remove"):
        require(data.get("confirm") is True, "Confirm removal.")
        target.unlink()
        try:
            path.rmdir()
        except OSError:
            pass
    else:
        text = data.get("text")
        require(isinstance(text, str) and 0 < len(text.encode()) <= 1_000_000,
                "Skill text is empty or too large.")
        require(not target.exists() or data.get("replace") is True,
                "This skill exists. Confirm replacement.", 409)
        path.mkdir(parents=True, exist_ok=True)
        temp = path / ".SKILL.md.tmp"
        temp.write_text(text, encoding="utf-8")
        os.replace(temp, target)
    return {"ok": True, "name": name}


_GH_SHORTHAND = re.compile(r"^([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+)(?:/(.+))?$")
_GH_BLOB = re.compile(r"^/([^/]+)/([^/]+)/blob/([^/]+)/(.+)$")
_GH_TREE = re.compile(r"^/([^/]+)/([^/]+)/tree/([^/]+)(?:/(.*))?$")
_GH_REPO = re.compile(r"^/([^/]+)/([^/]+)/?$")


def _validate_skill_url(url: str) -> str:
    parsed = urlsplit(url)
    require(parsed.scheme in ("http", "https") and parsed.hostname and not parsed.username
            and not parsed.password and not parsed.fragment,
            "Enter a valid https:// URL or GitHub owner/repo path.")
    host = parsed.hostname.lower()
    local = host in ("127.0.0.1", "localhost", "::1")
    if not local:
        require(parsed.scheme == "https", "Remote skill URLs must use HTTPS.")
        ip = None
        try:
            ip = ipaddress.ip_address(host)
        except ValueError:
            ip = None
        if ip is not None:
            require(not (ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved),
                    "Private or reserved IP addresses are not allowed.")
    return url


def resolve_skill_urls(raw: str) -> list[str]:
    """Convert GitHub web links or owner/repo shorthands into raw SKILL.md candidate URLs."""
    text = str(raw or "").strip()
    require(0 < len(text) <= 2000, "Enter a GitHub link, owner/repo path, or HTTPS SKILL.md URL.")
    if not text.startswith(("http://", "https://")):
        m = _GH_SHORTHAND.fullmatch(text.strip("/"))
        require(m is not None, "Use an https:// URL or GitHub shorthand like owner/repo/skills/my-skill.")
        owner, repo, sub = m.group(1), m.group(2), (m.group(3) or "").strip("/")
        suffix = sub if sub.lower().endswith(".md") else (f"{sub}/SKILL.md" if sub else "SKILL.md")
        return [
            f"https://raw.githubusercontent.com/{owner}/{repo}/main/{suffix}",
            f"https://raw.githubusercontent.com/{owner}/{repo}/master/{suffix}",
        ]
    url = _validate_skill_url(text)
    parsed = urlsplit(url)
    if parsed.hostname and parsed.hostname.lower() in ("github.com", "www.github.com"):
        m = _GH_BLOB.fullmatch(parsed.path)
        if m:
            return [f"https://raw.githubusercontent.com/{m.group(1)}/{m.group(2)}/{m.group(3)}/{m.group(4)}"]
        m = _GH_TREE.fullmatch(parsed.path)
        if m:
            sub = (m.group(4) or "").strip("/")
            suffix = f"{sub}/SKILL.md" if sub else "SKILL.md"
            return [f"https://raw.githubusercontent.com/{m.group(1)}/{m.group(2)}/{m.group(3)}/{suffix}"]
        m = _GH_REPO.fullmatch(parsed.path)
        if m:
            owner, repo = m.group(1), m.group(2).removesuffix(".git")
            return [
                f"https://raw.githubusercontent.com/{owner}/{repo}/main/SKILL.md",
                f"https://raw.githubusercontent.com/{owner}/{repo}/master/SKILL.md",
            ]
    return [url]


class _NoUnsafeRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        _validate_skill_url(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _suggest_skill_name(text: str, source_url: str) -> str:
    meta = session.front_matter(text[:8000])
    candidates = [meta.get("name") or ""]
    parts = [p for p in urlsplit(source_url).path.split("/") if p]
    if parts:
        last = parts[-1]
        if last.lower() == "skill.md" and len(parts) >= 2:
            candidates.append(parts[-2])
        else:
            candidates.append(re.sub(r"\.md$", "", last, flags=re.I))
    for cand in candidates:
        cleaned = re.sub(r"[^A-Za-z0-9_.-]+", "-", str(cand).strip()).strip("-._")[:80]
        if cleaned and SKILL_NAME.fullmatch(cleaned):
            return cleaned
    return "imported-skill"


def fetch_skill(data: dict[str, Any]) -> dict[str, Any]:
    """Download a remote SKILL.md for human review in the editor without writing it to disk."""
    require(isinstance(data, dict), "Invalid skill fetch request.")
    candidates = resolve_skill_urls(str(data.get("url") or ""))
    opener = urllib.request.build_opener(_NoUnsafeRedirect)
    last_error = "Could not fetch SKILL.md."
    for url in candidates:
        req = urllib.request.Request(url, headers={
            "Accept": "text/plain, text/markdown, */*",
            "User-Agent": auth.USER_AGENT,
        })
        try:
            with opener.open(req, timeout=15) as reply:
                raw = reply.read(524_289)
            if len(raw) > 524_288:
                raise WorkbenchError("Skill file exceeds the 512 KB limit.", 413)
            try:
                text = raw.decode("utf-8-sig")
            except UnicodeDecodeError:
                raise WorkbenchError("Skill file must be UTF-8 text.", 415) from None
            require(text.strip() and "\x00" not in text, "Fetched file is empty or binary.", 415)
            meta = session.front_matter(text[:8000])
            return {
                "ok": True,
                "name": _suggest_skill_name(text, url),
                "description": " ".join((meta.get("description") or "").split())[:500],
                "text": text,
                "source_url": url,
            }
        except WorkbenchError:
            raise
        except urllib.error.HTTPError as exc:
            last_error = f"HTTP {exc.code} fetching {url}"
            if exc.code == 404 and url != candidates[-1]:
                continue
            raise WorkbenchError(last_error, 502, code="skill_fetch_http") from None
        except OSError as exc:
            raise WorkbenchError(f"Could not reach remote host: {exc}", 502, code="skill_fetch_network") from None
    raise WorkbenchError(last_error, 502, code="skill_fetch_failed")
