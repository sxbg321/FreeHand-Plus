"""Redacted Markdown recap, PR summary export, and human-reviewed knowledge distillation (AGENTS.md / Skill)."""
from __future__ import annotations

import json
from pathlib import Path
import re
import time
from typing import Any

from freehand import export, session
from freehand.plus import pricing
from freehand.workbench import inside, require

MODES = ("recap", "pr", "agents", "skill")

# Secret & token patterns scrubbed when redaction is enabled.
_SECRET_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\bsk-(?:proj-|ant-|live-|test-)?[A-Za-z0-9_-]{16,}\b"), "[REDACTED_API_KEY]"),
    (re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{20,}\b"), "[REDACTED_GITHUB_TOKEN]"),
    (re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}\b"), "[REDACTED_GITHUB_TOKEN]"),
    (re.compile(r"\bAKIA[0-9A-Z]{16}\b"), "[REDACTED_AWS_KEY]"),
    (re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{12,}\b"), "[REDACTED_SLACK_TOKEN]"),
    (re.compile(r"\bAIza[0-9A-Za-z_-]{30,}\b"), "[REDACTED_GOOGLE_KEY]"),
    (re.compile(r"(?i)(Bearer\s+)[A-Za-z0-9._~+/=-]{16,}"), r"\1[REDACTED_TOKEN]"),
    (re.compile(r"(?i)((?:x-api-key|api[-_]?key|access[-_]?token)\s*[:=]\s*['\"]?)[A-Za-z0-9._~+/=-]{12,}"),
     r"\1[REDACTED]"),
    (re.compile(r"\b([A-Z][A-Z0-9_]*(?:API_KEY|TOKEN|SECRET|PASSWORD)\s*=\s*['\"]?)[^\s'\"`]{6,}"),
     r"\1[REDACTED]"),
    (re.compile(r"(https?://)([^/\s:@]+):([^/\s@]+)@"), r"\1[REDACTED]:[REDACTED]@"),
)

_HOME_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"[A-Za-z]:[\\/]Users[\\/][^\\/\s'\"`<>|]+"),
    re.compile(r"/(?:Users|home)/[^/\s'\"`<>|]+"),
)


def redact_text(text: str, *, redact_secrets: bool = True, redact_paths: bool = True,
                workspace: Path | None = None) -> tuple[str, int]:
    """Scrub credentials/tokens and optionally normalize local filesystem paths."""
    out = str(text or "")
    count = 0
    if redact_secrets:
        for pattern, replacement in _SECRET_PATTERNS:
            out, n = pattern.subn(replacement, out)
            count += n
    if redact_paths:
        if workspace is not None:
            ws_str = str(workspace.resolve())
            for variant in dict.fromkeys((ws_str, ws_str.replace("\\", "/"))):
                if variant and variant in out:
                    hits = out.count(variant)
                    out = out.replace(variant, "<WORKSPACE>")
                    count += hits
        home_str = str(Path.home().resolve())
        for variant in dict.fromkeys((home_str, home_str.replace("\\", "/"))):
            if variant and variant in out:
                hits = out.count(variant)
                out = out.replace(variant, "<USER_HOME>")
                count += hits
        for pat in _HOME_PATTERNS:
            out, n = pat.subn("<USER_HOME>", out)
            count += n
    return out, count


def _slugify(raw: str, fallback: str = "session-workflow") -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", raw.lower()).strip("-")[:48]
    return slug or fallback


def _extract_session_facts(session_dir: Path) -> dict[str, Any]:
    info = session.info(session_dir)
    meta = info.get("meta") or {}
    try:
        cfg = json.loads((session_dir / "config.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        cfg = {}
    cwd_raw = str(cfg.get("workdir") or info.get("cwd") or "")
    cwd = Path(cwd_raw).resolve() if cwd_raw and Path(cwd_raw).exists() else None
    model = str(cfg.get("model") or "")
    billing = pricing.usage_settings()
    inp = int(meta.get("input_tokens") or 0)
    cached = int(meta.get("cached_tokens") or 0)
    cache_write = int(meta.get("cache_write_tokens") or 0)
    out_tok = int(meta.get("output_tokens") or 0)
    cost_usd, cost_cny, cost_known = pricing.compute_cost(
        model, inp, cached, cache_write, out_tok,
        recorded_usd=float(meta.get("cost_usd") or 0),
        recorded_known=bool(meta.get("cost_known", True)),
        billing=billing,
    )

    users: list[str] = []
    replies: list[str] = []
    commands: list[dict[str, Any]] = []
    changed_files: list[str] = []
    seen_files: set[str] = set()

    def _add_file(path_str: str) -> None:
        clean = str(path_str or "").strip()
        if not clean:
            return
        if cwd is not None:
            try:
                p = Path(clean)
                if p.is_absolute():
                    clean = str(p.resolve().relative_to(cwd)).replace("\\", "/")
            except (OSError, ValueError):
                pass
        if clean not in seen_files:
            seen_files.add(clean)
            changed_files.append(clean)

    for ev in export.timeline(session_dir):
        kind = ev.get("kind")
        if kind == "user":
            txt = str(ev.get("text") or "").strip()
            if txt:
                users.append(txt)
        elif kind == "assistant":
            txt = str(ev.get("text") or "").strip()
            if txt:
                replies.append(txt)
        elif kind == "finish":
            txt = str(ev.get("summary") or "").strip()
            if txt:
                replies.append(txt)
        elif kind == "changes":
            for item in ev.get("files") or []:
                if isinstance(item, dict) and item.get("path"):
                    _add_file(item["path"])
                elif isinstance(item, str):
                    _add_file(item)
        elif kind == "apply_patch":
            r = ev.get("result") or {}
            for f in r.get("files") or []:
                _add_file(str(f))
        elif kind == "bash":
            cmd = str((ev.get("args") or {}).get("command") or "").strip()
            if not cmd:
                continue
            r = ev.get("result") or {}
            code = r.get("exit_code")
            ok = code == 0 and not r.get("killed")
            commands.append({
                "command": cmd.splitlines()[0][:200],
                "ok": ok,
                "exit_code": code,
                "duration_s": r.get("duration_s"),
            })

    return {
        "id": session_dir.name,
        "title": str(info.get("title") or "").strip() or session_dir.name,
        "created": str(info.get("created") or "").replace("T", " ")[:16],
        "cwd": cwd,
        "cwd_name": cwd.name if cwd else (Path(cwd_raw).name if cwd_raw else "workspace"),
        "model": model or "default",
        "input_tokens": inp,
        "cached_tokens": cached,
        "output_tokens": out_tok,
        "cost_usd": cost_usd,
        "cost_cny": cost_cny,
        "cost_known": cost_known,
        "users": users,
        "replies": replies,
        "commands": commands,
        "changed_files": changed_files,
    }


def _clip(text: str, limit: int = 800) -> str:
    clean = text.strip()
    if len(clean) <= limit:
        return clean
    return clean[:limit].rstrip() + "\n…（已截断）"


def build_recap(session_dir: Path, mode: str = "recap", *, redact: bool = True,
                redact_paths: bool = True, lang: str = "zh") -> dict[str, Any]:
    """Generate redacted Markdown recap, PR summary, AGENTS.md draft, or Skill draft."""
    require(mode in MODES, "Mode must be recap, pr, agents, or skill.")
    facts = _extract_session_facts(session_dir)
    zh = lang != "en"
    title = facts["title"]
    cost_line = (f"¥{facts['cost_cny']:.4f} (${facts['cost_usd']:.4f})"
                 if facts["cost_known"] else ("未知" if zh else "unknown"))
    date_str = time.strftime("%Y-%m-%d")

    lines: list[str] = []
    if mode == "recap":
        lines.append(f"# {('会话技术复盘：' if zh else 'Session Technical Recap: ')}{title}")
        lines.append("")
        lines.append(f"- **{'工作区' if zh else 'Workspace'}**：`{facts['cwd_name']}`")
        lines.append(f"- **{'模型' if zh else 'Model'}**：`{facts['model']}`")
        lines.append(f"- **{'时间' if zh else 'Date'}**：{facts['created'] or date_str}")
        lines.append(
            f"- **{'用量与估算费用' if zh else 'Tokens & Est. Cost'}**："
            f"In {facts['input_tokens']:,} (Cached {facts['cached_tokens']:,}) / "
            f"Out {facts['output_tokens']:,} · {cost_line}"
        )
        lines.append("")
        lines.append("## " + ("任务目标" if zh else "Goals"))
        if facts["users"]:
            for i, ask in enumerate(facts["users"][:8], 1):
                lines.append(f"{i}. {_clip(ask, 280)}")
        else:
            lines.append("- " + ("暂无用户输入记录。" if zh else "No user prompts recorded."))
        lines.append("")
        lines.append("## " + ("改动文件" if zh else "Changed Files"))
        if facts["changed_files"]:
            for path in facts["changed_files"][:60]:
                lines.append(f"- `{path}`")
        else:
            lines.append("- " + ("本会话未检测到文件改动。" if zh else "No file changes recorded."))
        lines.append("")
        lines.append("## " + ("执行与验证命令" if zh else "Commands & Verification"))
        if facts["commands"]:
            for c in facts["commands"][-20:]:
                mark = "PASS" if c["ok"] else f"EXIT {c['exit_code']}"
                dur = f" ({c['duration_s']}s)" if c.get("duration_s") is not None else ""
                lines.append(f"- [{mark}{dur}] `{c['command']}`")
        else:
            lines.append("- " + ("未运行命令行工具。" if zh else "No shell commands executed."))
        lines.append("")
        lines.append("## " + ("核心结论" if zh else "Key Outcome"))
        if facts["replies"]:
            lines.append(_clip(facts["replies"][-1], 2400))
        else:
            lines.append("- " + ("暂无模型回复。" if zh else "No assistant replies recorded."))

    elif mode == "pr":
        lines.append(f"## {('变更摘要' if zh else 'Summary')}")
        lines.append("")
        if facts["users"]:
            lines.append(f"- **{'需求背景' if zh else 'Goal'}**：{_clip(facts['users'][0], 300)}")
        if facts["replies"]:
            first_para = facts["replies"][-1].strip().splitlines()[0][:300]
            lines.append(f"- **{'实现结果' if zh else 'Result'}**：{first_para}")
        lines.append("")
        lines.append("## " + ("改动文件清单" if zh else "Changed Files"))
        if facts["changed_files"]:
            for path in facts["changed_files"][:60]:
                lines.append(f"- `{path}`")
        else:
            lines.append("- " + ("（无文件改动）" if zh else "(No file changes)"))
        lines.append("")
        lines.append("## " + ("测试与验证" if zh else "Verification"))
        passed = [c for c in facts["commands"] if c["ok"]]
        failed = [c for c in facts["commands"] if not c["ok"]]
        if passed:
            for c in passed[-10:]:
                lines.append(f"- [x] `{c['command']}`")
        if failed:
            for c in failed[-5:]:
                lines.append(f"- [ ] `{c['command']}` (exit {c['exit_code']})")
        if not passed and not failed:
            lines.append("- [ ] " + ("待补充测试验证步骤" if zh else "Add verification steps"))
        lines.append("")
        lines.append(f"> Generated with FreeHand Plus · `{facts['model']}` · {cost_line}")

    elif mode == "agents":
        lines.append(f"## {('经验沉淀：' if zh else 'Session Learnings: ')}{title} ({date_str})")
        lines.append("")
        if facts["changed_files"]:
            lines.append("### " + ("涉及关键模块" if zh else "Key Touched Files"))
            for path in facts["changed_files"][:20]:
                lines.append(f"- `{path}`")
            lines.append("")
        passed_cmds = list(dict.fromkeys(c["command"] for c in facts["commands"] if c["ok"]))
        if passed_cmds:
            lines.append("### " + ("已验证常用命令" if zh else "Verified Commands"))
            lines.append("```bash")
            for cmd in passed_cmds[-8:]:
                lines.append(cmd)
            lines.append("```")
            lines.append("")
        lines.append("### " + ("注意事项与约定" if zh else "Notes & Conventions"))
        if facts["replies"]:
            lines.append(_clip(facts["replies"][-1], 1200))
        else:
            lines.append("- " + ("在此补充本次排查发现的约束或最佳实践。" if zh else "Add conventions or pitfalls discovered."))

    else:  # skill
        slug = _slugify(title)
        desc = (facts["users"][0].splitlines()[0][:140] if facts["users"] else f"Workflow distilled from {title}")
        safe_desc = desc.replace('"', "'")
        lines.append("---")
        lines.append(f"name: {slug}")
        lines.append(f'description: "{safe_desc}"')
        lines.append("---")
        lines.append("")
        lines.append(f"# {title}")
        lines.append("")
        lines.append("## " + ("适用场景" if zh else "When to Use"))
        lines.append(f"- {desc}")
        lines.append("")
        lines.append("## " + ("关键步骤与命令" if zh else "Workflow & Commands"))
        passed_cmds = list(dict.fromkeys(c["command"] for c in facts["commands"] if c["ok"]))
        if passed_cmds:
            for cmd in passed_cmds[-8:]:
                lines.append(f"- `{cmd}`")
        else:
            lines.append("- " + ("根据项目结构定位目标模块并运行针对性测试。" if zh else "Locate target files and run targeted tests."))
        lines.append("")
        if facts["changed_files"]:
            lines.append("## " + ("常见涉及文件" if zh else "Typical Files"))
            for path in facts["changed_files"][:15]:
                lines.append(f"- `{path}`")
            lines.append("")
        if facts["replies"]:
            lines.append("## " + ("参考要点" if zh else "Reference Notes"))
            lines.append(_clip(facts["replies"][-1], 1000))

    raw_md = "\n".join(lines).rstrip() + "\n"
    final_md, redaction_count = redact_text(
        raw_md,
        redact_secrets=redact,
        redact_paths=redact_paths,
        workspace=facts["cwd"],
    )
    agents_root = (session.git_root(facts["cwd"]) or facts["cwd"]) if facts["cwd"] else None
    agents_path = (agents_root / "AGENTS.md") if agents_root else None
    slug = _slugify(title)
    filename = f"freehand-{mode}-{slug}.md"
    return {
        "mode": mode,
        "markdown": final_md,
        "redactions": redaction_count,
        "filename": filename,
        "suggested_skill_name": slug,
        "agents_path": str(agents_path) if agents_path else "",
        "can_append_agents": bool(agents_path and agents_root and agents_root.is_dir()),
        "stats": {
            "files": len(facts["changed_files"]),
            "commands": len(facts["commands"]),
            "cost_cny": round(facts["cost_cny"], 4),
            "cost_usd": round(facts["cost_usd"], 4),
        },
    }


def append_agents_md(cwd: Path, content: str) -> dict[str, Any]:
    """Safely create or append human-reviewed notes to <repo>/AGENTS.md without clobbering existing content."""
    require(cwd.is_dir(), "Working directory does not exist.", 409)
    text = str(content or "").strip()
    require(0 < len(text) <= 200_000, "Content cannot be empty or larger than 200 KB.")
    root = (session.git_root(cwd.resolve()) or cwd.resolve()).resolve()
    target = inside(root, "AGENTS.md", exists=False)
    require(not target.is_symlink(), "Refusing to write through a symlinked AGENTS.md.", 403)
    existed = target.is_file()
    if existed:
        existing = target.read_text(encoding="utf-8", errors="replace").rstrip()
        combined = (existing + "\n\n" + text + "\n") if existing else (text + "\n")
    else:
        combined = "# AGENTS.md\n\n" + text + "\n"
    tmp = target.with_name("AGENTS.md.tmp")
    tmp.write_text(combined, encoding="utf-8")
    tmp.replace(target)
    return {"ok": True, "path": str(target), "created": not existed}


def save_distilled_skill(name: str, content: str) -> dict[str, Any]:
    """Save a distilled Skill draft via the standard mcp_skills manager."""
    from freehand.plus import mcp_skills
    clean_name = str(name or "").strip()
    text = str(content or "").strip()
    require(bool(clean_name) and bool(text), "Skill name and content are required.")
    mcp_skills.mutate_skill({"operation": "save", "name": clean_name, "text": text})
    return {"ok": True, "name": clean_name}
