"""Graphical management backend for MCP servers and Agent Skills."""
from __future__ import annotations

from copy import deepcopy
import json
import os
from pathlib import Path
import re
import time
from typing import Any

from freehand import mcp, session
from freehand.runtime import auth
from freehand.workbench import WorkbenchError, endpoint, inside, require

MCP_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,79}")
SKILL_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,80}")

MCP_PRESETS: list[dict[str, Any]] = [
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


def list_mcp() -> dict[str, Any]:
    raw = mcp.servers(session.load_settings(), include_disabled=True)
    items = []
    for name, spec in raw.items():
        kind = "http" if spec.get("url") else "stdio"
        items.append({
            "name": name,
            "kind": kind,
            "enabled": not bool(spec.get("disabled")),
            "target": mcp.describe(spec),
            "command": str(spec.get("command") or ""),
            "args": list(spec.get("args") or []),
            "env": dict(spec.get("env") or {}),
            "cwd": str(spec.get("cwd") or ""),
            "url": str(spec.get("url") or ""),
            "headers": dict(spec.get("headers") or {}),
        })
    return {"items": items, "presets": MCP_PRESETS}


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
