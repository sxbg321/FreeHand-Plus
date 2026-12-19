"""Graphical manager for human-defined slash commands (~/.freehand/commands and <project>/.freehand/commands)."""
from __future__ import annotations

from pathlib import Path
from typing import Any

from freehand import session, usercommands
from freehand.runtime import auth
from freehand.workbench import WorkbenchError, inside, require

# Keep in sync with server.PAGE_COMMANDS so users do not create commands shadowed by built-in UI commands.
RESERVED_COMMANDS = frozenset({
    "new", "model", "effort", "diff", "undo", "rewind", "context", "rename",
    "export", "copy", "mcp", "skills", "login", "settings", "help", "pin", "archive",
})
MAX_COMMAND_BYTES = 100_000

COMMAND_TEMPLATES: list[dict[str, str]] = [
    {
        "name": "commit",
        "label": "Conventional Commit Helper",
        "label_zh": "规范 Git 提交说明",
        "description": "Inspect staged/unstaged changes and draft a clean Conventional Commit message.",
        "description_zh": "检查当前 Git 暂存与工作区改动，生成清晰规范的提交说明。",
        "body": (
            "请检查当前仓库的 `git status`、`git diff --staged` 与 `git diff`，汇总核心改动并给出 1 条最贴切的\n"
            "Conventional Commits 提交说明（含简短标题和必要要点），不要主动执行 `git push`。\n\n"
            "$ARGUMENTS"
        ),
    },
    {
        "name": "fix-test",
        "label": "Fix Failing Tests",
        "label_zh": "定位并修复失败测试",
        "description": "Reproduce failing tests, identify root cause, apply minimal fix, and re-verify.",
        "description_zh": "复现失败测试，定位根因并以最小改动修复后完整回归验证。",
        "body": (
            "请先运行相关测试复现失败，定位真正的根因（不要绕过或削弱断言），以最小必要改动完成修复，\n"
            "然后重新运行受影响测试并汇报根因、改动文件与验证结果。\n\n"
            "$ARGUMENTS"
        ),
    },
    {
        "name": "explain",
        "label": "Deep Code Walkthrough",
        "label_zh": "代码逻辑深度解读",
        "description": "Explain architecture, call flow, edge cases, and design trade-offs without modifying files.",
        "description_zh": "逐层拆解模块结构、核心调用链与设计权衡（只读不改文件）。",
        "body": (
            "请在不修改任何文件的前提下，深入阅读目标代码并按以下结构讲解：\n"
            "1. 模块职责与数据流；\n"
            "2. 关键函数调用链（附文件路径与行号）；\n"
            "3. 容易忽略的边界条件与设计取舍。\n\n"
            "$ARGUMENTS"
        ),
    },
    {
        "name": "refactor",
        "label": "Behavior-Preserving Refactor",
        "label_zh": "保持行为不变重构",
        "description": "Clean up duplication and complexity while preserving behavior and verifying tests.",
        "description_zh": "消除重复与坏味道、提升可读性，同时保持对外行为不变并跑通测试。",
        "body": (
            "请在保持现有对外行为完全不变的前提下重构指定模块：先确认现有测试基线，拆解过长函数或重复逻辑，\n"
            "补齐缺失边界测试，并运行测试和静态检查确认无回归。\n\n"
            "$ARGUMENTS"
        ),
    },
    {
        "name": "code-audit",
        "label": "Security & Edge-Case Audit",
        "label_zh": "安全与边界专项审计",
        "description": "Audit security vulnerabilities, concurrency bugs, resource leaks, and failure modes.",
        "description_zh": "重点排查安全漏洞、路径越界、并发竞争、资源泄漏与异常路径。",
        "body": (
            "请以严格安全与可靠性审查员的视角审计目标代码或近期改动（不要修改文件），按严重程度排序列出：\n"
            "- 注入/越权/凭据泄露/路径穿越风险；\n"
            "- 并发竞争、超时卡死与资源未释放；\n"
            "- 空值/异常边界与具体修复建议（附文件名与行号）。\n\n"
            "$ARGUMENTS"
        ),
    },
    {
        "name": "pr-summary",
        "label": "Pull Request Summary",
        "label_zh": "生成结构化 PR 说明",
        "description": "Generate a concise PR summary, change checklist, and test plan from current branch diff.",
        "description_zh": "基于当前分支 diff 生成结构化 PR 描述、改动清单与验证记录。",
        "body": (
            "请查看当前分支相对主分支的提交与 diff，不要修改文件，直接输出一份可直接粘贴的中文 PR 描述：\n"
            "- 背景与目标；\n"
            "- 核心改动清单（按模块分组）；\n"
            "- 风险与兼容性说明；\n"
            "- 测试与验证结果。\n\n"
            "$ARGUMENTS"
        ),
    },
    {
        "name": "changelog",
        "label": "Release Changelog Draft",
        "label_zh": "整理版本更新日志",
        "description": "Summarize recent commits into user-facing Features, Fixes, and Notes.",
        "description_zh": "按新增功能、缺陷修复与注意事项整理面向用户的更新日志草稿。",
        "body": (
            "请查看最近未发布的 Git 提交记录，面向终端用户整理一份精炼清晰的中文更新日志草稿，\n"
            "分为「新增功能」「体验优化」「缺陷修复」「升级注意事项」，不直接修改 CHANGELOG.md。\n\n"
            "$ARGUMENTS"
        ),
    },
]


def _user_commands_dir() -> Path:
    return auth.home() / "commands"


def _project_commands_dir(cwd: Path | None) -> Path | None:
    if cwd is None:
        return None
    base = session.git_root(cwd.resolve()) or cwd.resolve()
    return base / ".freehand" / "commands"


def _split_front_matter(text: str) -> tuple[str, str]:
    """Return (description, body_without_front_matter) from a command markdown file."""
    desc = str(session.front_matter(text).get("description") or "").strip()
    body = usercommands._without_front_matter(text).lstrip("\r\n")
    return desc, body


def _compose_markdown(description: str, body: str) -> str:
    clean_body = body.strip() + "\n"
    clean_desc = " ".join(description.split())[:200]
    if clean_desc:
        safe_desc = clean_desc.replace("\\", "\\\\").replace('"', '\\"')
        return f'---\ndescription: "{safe_desc}"\n---\n\n{clean_body}'
    return clean_body


def list_commands(cwd: Path | None = None, *, include_project: bool = False) -> dict[str, Any]:
    """List user, project (when trusted), and built-in slash commands along with starter templates."""
    items: list[dict[str, Any]] = []
    seen_scopes: set[tuple[str, str]] = set()

    for name, (about, body) in sorted(usercommands.BUILTIN.items()):
        items.append({
            "name": name,
            "scope": "builtin",
            "description": about,
            "body": body,
            "text": _compose_markdown(about, body),
            "path": "",
            "editable": False,
        })

    user_dir = _user_commands_dir()
    if user_dir.is_dir():
        for path in sorted(user_dir.glob("*.md")):
            name = path.stem.lower()
            if not usercommands.NAME.fullmatch(name) or path.is_symlink():
                continue
            try:
                raw = path.read_text(encoding="utf-8", errors="replace")[:MAX_COMMAND_BYTES]
            except OSError:
                continue
            desc, body = _split_front_matter(raw)
            seen_scopes.add(("user", name))
            items.append({
                "name": name,
                "scope": "user",
                "description": desc or usercommands._first_line(raw)[:200],
                "body": body,
                "text": raw,
                "path": str(path),
                "editable": True,
                "shadowed": name in RESERVED_COMMANDS,
            })

    proj_dir = _project_commands_dir(cwd) if include_project else None
    if proj_dir and proj_dir.is_dir():
        for path in sorted(proj_dir.glob("*.md")):
            name = path.stem.lower()
            if not usercommands.NAME.fullmatch(name) or path.is_symlink():
                continue
            try:
                raw = path.read_text(encoding="utf-8", errors="replace")[:MAX_COMMAND_BYTES]
            except OSError:
                continue
            desc, body = _split_front_matter(raw)
            seen_scopes.add(("project", name))
            items.append({
                "name": name,
                "scope": "project",
                "description": desc or usercommands._first_line(raw)[:200],
                "body": body,
                "text": raw,
                "path": str(path),
                "editable": True,
                "shadowed": name in RESERVED_COMMANDS,
            })

    return {
        "items": items,
        "templates": COMMAND_TEMPLATES,
        "reserved": sorted(RESERVED_COMMANDS),
        "user_dir": str(user_dir),
        "project_dir": str(proj_dir) if proj_dir else "",
        "can_save_project": bool(proj_dir),
    }


def _target_dir(scope: str, cwd: Path | None, include_project: bool) -> Path:
    if scope == "user":
        return _user_commands_dir()
    if scope == "project":
        require(cwd is not None and include_project,
                "Open a trusted project folder before creating project slash commands.", 409)
        proj = _project_commands_dir(cwd)
        require(proj is not None, "Choose a project folder first.", 409)
        return proj
    raise WorkbenchError("Scope must be user or project.")


def mutate_command(data: dict[str, Any], cwd: Path | None = None, *, include_project: bool = False) -> dict[str, Any]:
    """Create, update, or remove a user/project slash command markdown file."""
    operation = str(data.get("operation") or ("delete" if data.get("remove") else "save"))
    scope = str(data.get("scope") or "user").lower()
    raw_name = str(data.get("name") or "").strip().lstrip("/").lower()
    require(bool(usercommands.NAME.fullmatch(raw_name)),
            "Command name must start with a letter or digit and use only a-z, 0-9, _ or - (max 40 chars).")

    folder = _target_dir(scope, cwd, include_project)
    if operation == "delete":
        require(folder.is_dir(), "Command not found.", 404)
        path = inside(folder, f"{raw_name}.md", exists=True)
        require(not path.is_symlink() and path.is_file(), "Command not found.", 404)
        path.unlink()
        return list_commands(cwd, include_project=include_project)

    if operation == "save":
        require(raw_name not in RESERVED_COMMANDS,
                f"/{raw_name} is a built-in interface command and cannot be overridden.")
        description = str(data.get("description") or "").strip()
        body = str(data.get("body") or "").strip()
        if not body and isinstance(data.get("text"), str):
            d2, b2 = _split_front_matter(data["text"])
            description = description or d2
            body = b2.strip()
        require(bool(body), "Write the command prompt body before saving.")
        content = _compose_markdown(description, body)
        require(len(content.encode("utf-8")) <= MAX_COMMAND_BYTES, "Command file is too large (max 100 KB).")
        folder.mkdir(parents=True, exist_ok=True)
        path = inside(folder, f"{raw_name}.md", exists=False)
        require(not path.is_symlink(), "Refusing to overwrite a symbolic link.", 403)
        tmp = path.with_suffix(".md.tmp")
        tmp.write_text(content, encoding="utf-8")
        tmp.replace(path)
        return list_commands(cwd, include_project=include_project)

    raise WorkbenchError("Unknown command operation.")


def preview_command(body: str, arguments: str = "", description: str = "") -> dict[str, str]:
    """Preview how a slash command expands with sample $ARGUMENTS text."""
    raw = str(body or "")
    _, clean_body = _split_front_matter(raw) if raw.lstrip().startswith("---") else ("", raw)
    args = str(arguments or "").strip()
    if "$ARGUMENTS" in clean_body:
        expanded = clean_body.replace("$ARGUMENTS", args).strip()
    elif args:
        expanded = (clean_body.rstrip() + "\n\n" + args).strip()
    else:
        expanded = clean_body.strip()
    desc = " ".join(str(description or "").split())[:200] or usercommands._first_line(raw)[:200]
    return {"expanded": expanded, "description": desc}
