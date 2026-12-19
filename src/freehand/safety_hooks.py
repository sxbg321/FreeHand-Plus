"""Human-managed local safety guardrails, lifecycle hooks, and post-turn webhooks.

Stored only in ~/.freehand/config.json (never loaded from a repository). Works identically on native Windows PowerShell,
Git Bash, macOS and Linux without changing prompt.md, model tools, or introducing interactive approval prompts.
"""
from __future__ import annotations

import json
from pathlib import Path
import re
import threading
import time
from typing import Any
import urllib.error
import urllib.request
from urllib.parse import urlsplit
import uuid

from freehand import session
from freehand.workbench import WorkbenchError, require

HOOK_EVENTS = ("on_session_start", "pre_bash", "post_bash", "post_turn")
WEBHOOK_KINDS = ("feishu", "wecom", "dingtalk", "generic")
MAX_CUSTOM_RULES = 50
MAX_WEBHOOKS = 10
MAX_HOOKS_PER_EVENT = 20
DEFAULT_HOOK_TIMEOUT_S = 15.0
MAX_HOOK_TIMEOUT_S = 120.0
WEBHOOK_TIMEOUT_S = 8.0


BUILTIN_GUARDRAILS: tuple[dict[str, Any], ...] = (
    {
        "id": "destructive_delete",
        "name": "Block catastrophic recursive deletes",
        "name_zh": "拦截高危递归删除",
        "description": "Blocks rm -rf on root/home/drive paths and PowerShell/CMD recursive force deletes on drives.",
        "description_zh": (
            "拦截针对根目录、用户目录或磁盘根目录的 rm -rf、Remove-Item -Recurse、rd /s /q、del /f /s /q 等高危删除。"
        ),
        "recommended": True,
        "reason": (
            "Blocked by safety guardrail (destructive_delete): "
            "recursive delete targets a root, home, or drive path."
        ),
        "patterns": (
            r"(?:^|[;&|]\s*)rm\s+[^\n]*-(?:[a-z]*r[a-z]*f|[a-z]*f[a-z]*r)\b[^\n]*"
            r"(?:\s+/(?:\s|$|\*)|\s+~(?:/|\s|$)|\s+[A-Za-z]:[/\\](?:\s|$|\*)|\s+\*(?:\s|$))",
            r"(?:^|[;&|]\s*)rm\s+[^\n]*--no-preserve-root\b",
            r"(?:^|[;&|]\s*)(?:remove-item|ri|del|erase)\b[^\n]*-(?:recurse|r)\b[^\n]*"
            r"(?:[A-Za-z]:[/\\](?:['\"\s]|$)|~[/\\]?(?:['\"\s]|$)|\$env:USERPROFILE)",
            r"(?:^|[;&|]\s*)(?:rd|rmdir)\s+[^\n]*(?:/s\b[^\n]*/q|/q\b[^\n]*/s)[^\n]*"
            r"(?:[A-Za-z]:[/\\](?:['\"\s]|$)|\\(?:['\"\s]|$))",
            r"(?:^|[;&|]\s*)del\s+[^\n]*(?:/[fsq]\b[^\n]*){2,}[^\n]*[A-Za-z]:[/\\]",
        ),
    },
    {
        "id": "force_git_push",
        "name": "Block force git push & hard remote reset",
        "name_zh": "拦截 Git 强制推送与破坏性重写",
        "description": "Blocks git push --force / -f, refspec +branch pushes, and git clean -fdx.",
        "description_zh": "拦截 git push --force / -f、+分支强推以及 git clean -fdx 等不可逆仓库破坏操作。",
        "recommended": True,
        "reason": (
            "Blocked by safety guardrail (force_git_push): "
            "destructive Git force push or hard clean is disabled."
        ),
        "patterns": (
            r"(?:^|[;&|]\s*)git\s+(?:-\S+\s+)*push\b[^\n]*"
            r"(?:\s--force(?:-with-lease|-if-includes)?\b|\s-[a-zA-Z]*f[a-zA-Z]*\b|\s\+[A-Za-z0-9_./-]+)",
            r"(?:^|[;&|]\s*)git\s+(?:-\S+\s+)*clean\b[^\n]*"
            r"-(?:[a-z]*f[a-z]*d[a-z]*x|[a-z]*x[a-z]*f[a-z]*d|[a-z]*d[a-z]*f[a-z]*x)\b",
        ),
    },
    {
        "id": "secret_exfiltration",
        "name": "Protect local credentials & SSH keys",
        "name_zh": "保护本机凭据与私钥文件",
        "description": (
            "Blocks commands reading ~/.freehand/auth.json, ~/.ssh private keys, "
            "~/.aws/credentials, or uploading .env."
        ),
        "description_zh": (
            "拦截读取 ~/.freehand/auth.json、SSH 私钥、AWS 凭据或通过网络外传 .env 密钥文件的命令。"
        ),
        "recommended": True,
        "reason": (
            "Blocked by safety guardrail (secret_exfiltration): "
            "accessing local credential stores or exfiltrating .env is blocked."
        ),
        "patterns": (
            r"\.freehand[/\\]auth\.json\b",
            r"(?:~|\$HOME|\$env:USERPROFILE|%USERPROFILE%)[/\\]\.ssh[/\\]id_(?:rsa|ed25519|ecdsa|dsa)\b",
            r"(?:~|\$HOME|\$env:USERPROFILE|%USERPROFILE%)[/\\]\.aws[/\\]credentials\b",
            r"\b(?:curl|wget|invoke-webrequest|iwr|invoke-restmethod|irm)\b[^\n]*"
            r"(?:\.env\b|auth\.json\b|id_rsa\b|id_ed25519\b)",
        ),
    },
    {
        "id": "system_damage",
        "name": "Block disk, registry & shutdown commands",
        "name_zh": "拦截磁盘格式化、注册表删除与关机",
        "description": "Blocks format, diskpart, bcdedit, reg delete HKLM, mkfs, raw dd, and shutdown/reboot.",
        "description_zh": "拦截 format、diskpart、bcdedit、reg delete HKLM、mkfs、dd 写盘及系统关机重启命令。",
        "recommended": True,
        "reason": (
            "Blocked by safety guardrail (system_damage): "
            "OS, disk, or system registry modification is disabled."
        ),
        "patterns": (
            r"(?:^|[;&|]\s*)(?:format(?:\.com)?\s+[A-Za-z]:|diskpart\b|bcdedit\b)",
            r"(?:^|[;&|]\s*)reg(?:\.exe)?\s+delete\s+[^\n]*(?:HKLM|HKEY_LOCAL_MACHINE|HKCR|HKEY_CLASSES_ROOT)",
            r"(?:^|[;&|]\s*)(?:mkfs(?:\.[a-z0-9]+)?\b|dd\s+[^\n]*of=/dev/)",
            r"(?:^|[;&|]\s*)(?:shutdown(?:\.exe)?\s+[^\n]*(?:/[sr]|-[hr])|stop-computer\b|restart-computer\b)",
        ),
    },
    {
        "id": "remote_pipe_exec",
        "name": "Block remote script pipe-to-shell",
        "name_zh": "拦截远程脚本管道直接执行",
        "description": "Blocks curl/wget piped to sh/bash and PowerShell irm/iwr piped to iex.",
        "description_zh": "拦截 curl/wget 直接管道给 sh/bash，以及 PowerShell 的 irm/iwr | iex 远程脚本执行。",
        "recommended": False,
        "reason": (
            "Blocked by safety guardrail (remote_pipe_exec): "
            "piping remote content directly into a shell is blocked."
        ),
        "patterns": (
            r"\b(?:curl|wget)\b[^\n]*\|\s*(?:sudo\s+)?(?:sh|bash|zsh|pwsh|powershell)\b",
            r"\b(?:irm|iwr|invoke-restmethod|invoke-webrequest)\b[^\n]*\|\s*(?:iex|invoke-expression)\b",
        ),
    },
)

_COMPILED_BUILTIN: dict[str, list[re.Pattern[str]]] = {
    rule["id"]: [re.compile(pat, re.IGNORECASE) for pat in rule["patterns"]]
    for rule in BUILTIN_GUARDRAILS
}
_BUILTIN_MAP: dict[str, dict[str, Any]] = {rule["id"]: rule for rule in BUILTIN_GUARDRAILS}


def validate_webhook_url(raw: Any) -> str:
    """Allow HTTPS webhooks (including query tokens used by Feishu/WeCom/DingTalk) and loopback HTTP."""
    require(isinstance(raw, str) and raw.strip(), "Webhook URL is required.")
    value = raw.strip()
    require(len(value) <= 2000 and not any(ord(c) < 32 for c in value), "Invalid webhook URL.")
    try:
        parsed = urlsplit(value)
        _ = parsed.port
    except ValueError:
        raise WorkbenchError("Invalid webhook URL.") from None
    require(parsed.scheme in ("https", "http") and bool(parsed.hostname)
            and not parsed.username and not parsed.password and not parsed.fragment,
            "Use an HTTPS webhook URL (or loopback HTTP) without embedded credentials.")
    local = parsed.hostname in ("127.0.0.1", "localhost", "::1")
    require(parsed.scheme == "https" or local, "Remote webhooks must use HTTPS. HTTP is allowed only on loopback.")
    return value


def mask_url(url: str) -> str:
    """Mask sensitive webhook path tokens and query parameters for display and diagnostics."""
    try:
        parsed = urlsplit(url)
    except ValueError:
        return "https://***"
    host = parsed.netloc
    parts = [p for p in parsed.path.split("/") if p]
    if parts:
        last = parts[-1]
        masked_last = f"****{last[-4:]}" if len(last) > 6 else "****"
        path = "/" + "/".join(parts[:-1] + [masked_last])
    else:
        path = ""
    query = "?***" if parsed.query else ""
    return f"{parsed.scheme}://{host}{path}{query}"


def _guardrails_state(settings: dict[str, Any]) -> dict[str, Any]:
    raw = settings.get("guardrails")
    if not isinstance(raw, dict):
        return {"presets": {}, "custom": []}
    raw_presets = raw.get("presets") if isinstance(raw.get("presets"), dict) else {}
    presets = {rule["id"]: bool(raw_presets.get(rule["id"], False)) for rule in BUILTIN_GUARDRAILS}
    custom: list[dict[str, Any]] = []
    for item in raw.get("custom") if isinstance(raw.get("custom"), list) else []:
        if not isinstance(item, dict):
            continue
        pattern = str(item.get("pattern") or "").strip()
        if not pattern:
            continue
        custom.append({
            "id": str(item.get("id") or uuid.uuid4().hex[:8]),
            "name": str(item.get("name") or pattern[:40]).strip()[:80],
            "pattern": pattern[:300],
            "is_regex": bool(item.get("is_regex", False)),
            "message": str(item.get("message") or "").strip()[:300],
            "enabled": item.get("enabled", True) is not False,
        })
    return {"presets": presets, "custom": custom[:MAX_CUSTOM_RULES]}


def _webhooks_state(settings: dict[str, Any]) -> list[dict[str, Any]]:
    raw = settings.get("webhook_notifications")
    if not isinstance(raw, list):
        return []
    items: list[dict[str, Any]] = []
    for item in raw[:MAX_WEBHOOKS]:
        if not isinstance(item, dict) or not isinstance(item.get("url"), str) or not item["url"].strip():
            continue
        kind = str(item.get("kind") or "generic").lower()
        if kind not in WEBHOOK_KINDS:
            kind = "generic"
        try:
            min_s = max(0.0, min(float(item.get("min_duration_s") or 0), 86400.0))
        except (TypeError, ValueError):
            min_s = 0.0
        events = item.get("events")
        if not isinstance(events, list) or not events:
            clean_events = ["replied", "done", "error", "interrupted"]
        else:
            clean_events = [str(e) for e in events if isinstance(e, str)][:10]
        items.append({
            "id": str(item.get("id") or uuid.uuid4().hex[:8]),
            "name": str(item.get("name") or kind.title()).strip()[:80],
            "kind": kind,
            "url": item["url"].strip(),
            "enabled": item.get("enabled", True) is not False,
            "min_duration_s": min_s,
            "events": clean_events,
        })
    return items


def _hooks_state(settings: dict[str, Any]) -> dict[str, list[dict[str, Any]]]:
    raw = settings.get("hooks")
    if not isinstance(raw, dict):
        return {ev: [] for ev in HOOK_EVENTS}
    out: dict[str, list[dict[str, Any]]] = {}
    for ev in HOOK_EVENTS:
        entries = raw.get(ev)
        if isinstance(entries, (str, dict)):
            entries = [entries]
        clean: list[dict[str, Any]] = []
        for item in entries if isinstance(entries, list) else []:
            if isinstance(item, str) and item.strip():
                clean.append({"command": item.strip(), "timeout_s": DEFAULT_HOOK_TIMEOUT_S})
            elif isinstance(item, dict) and isinstance(item.get("command"), str) and item["command"].strip():
                try:
                    timeout_s = max(1.0, min(float(item.get("timeout_s", DEFAULT_HOOK_TIMEOUT_S)), MAX_HOOK_TIMEOUT_S))
                except (TypeError, ValueError):
                    timeout_s = DEFAULT_HOOK_TIMEOUT_S
                clean.append({"command": item["command"].strip(), "timeout_s": timeout_s})
        out[ev] = clean[:MAX_HOOKS_PER_EVENT]
    return out


def evaluate_command(command: str, settings: dict[str, Any] | None = None) -> dict[str, Any]:
    """Evaluate *command* against enabled built-in guardrails and custom rules without side effects."""
    cfg = settings if isinstance(settings, dict) else session.load_settings()
    state = _guardrails_state(cfg)
    text = str(command or "")
    for rule in BUILTIN_GUARDRAILS:
        rid = rule["id"]
        if not state["presets"].get(rid):
            continue
        for regex in _COMPILED_BUILTIN[rid]:
            if regex.search(text):
                return {
                    "blocked": True,
                    "source": "preset",
                    "rule_id": rid,
                    "rule_name": rule["name"],
                    "rule_name_zh": rule["name_zh"],
                    "reason": rule["reason"],
                }
    for custom in state["custom"]:
        if not custom.get("enabled", True):
            continue
        pat = custom["pattern"]
        matched = False
        if custom.get("is_regex"):
            try:
                matched = bool(re.search(pat, text, re.IGNORECASE))
            except re.error:
                matched = False
        else:
            matched = pat.lower() in text.lower()
        if matched:
            msg = custom.get("message") or f"Blocked by custom safety rule ({custom['name']})."
            return {
                "blocked": True,
                "source": "custom",
                "rule_id": custom["id"],
                "rule_name": custom["name"],
                "rule_name_zh": custom["name"],
                "reason": msg,
            }
    return {"blocked": False, "source": "", "rule_id": None, "rule_name": "", "rule_name_zh": "", "reason": ""}


def check_command(command: str, cwd: Path | None = None) -> str | None:
    """Fast pre_bash hook entrypoint: returns refusal reason string when blocked, else None."""
    del cwd
    try:
        result = evaluate_command(command)
    except Exception:  # noqa: BLE001 - guardrails must never crash the agent loop
        return None
    return result["reason"] if result["blocked"] else None


def overview() -> dict[str, Any]:
    """Return full graphical state for Settings -> Safety & Hooks (with webhook URLs masked)."""
    settings = session.read_settings()
    guardrails = _guardrails_state(settings)
    presets = [
        {
            "id": r["id"],
            "name": r["name"],
            "name_zh": r["name_zh"],
            "description": r["description"],
            "description_zh": r["description_zh"],
            "recommended": bool(r["recommended"]),
            "enabled": bool(guardrails["presets"].get(r["id"], False)),
        }
        for r in BUILTIN_GUARDRAILS
    ]
    webhooks = [
        {
            "id": w["id"],
            "name": w["name"],
            "kind": w["kind"],
            "url_masked": mask_url(w["url"]),
            "enabled": w["enabled"],
            "min_duration_s": w["min_duration_s"],
            "events": w["events"],
        }
        for w in _webhooks_state(settings)
    ]
    return {
        "presets": presets,
        "custom_rules": guardrails["custom"],
        "webhooks": webhooks,
        "hooks": _hooks_state(settings),
        "events": list(HOOK_EVENTS),
        "webhook_kinds": list(WEBHOOK_KINDS),
    }


def save_guardrails(data: dict[str, Any]) -> dict[str, Any]:
    """Update preset toggles or custom guardrail rules in ~/.freehand/config.json."""
    settings = session.read_settings()
    state = _guardrails_state(settings)
    operation = str(data.get("operation") or "save")

    if operation == "enable-recommended":
        for rule in BUILTIN_GUARDRAILS:
            if rule["recommended"]:
                state["presets"][rule["id"]] = True
    elif operation == "disable-all":
        for rule in BUILTIN_GUARDRAILS:
            state["presets"][rule["id"]] = False
    elif operation == "toggle-preset":
        rid = str(data.get("id") or "")
        require(rid in _BUILTIN_MAP, "Unknown safety guardrail preset.")
        state["presets"][rid] = bool(data.get("enabled"))
    elif operation == "save-custom":
        name = str(data.get("name") or "").strip()
        pattern = str(data.get("pattern") or "").strip()
        is_regex = bool(data.get("is_regex", False))
        message = str(data.get("message") or "").strip()
        enabled = data.get("enabled", True) is not False
        require(0 < len(name) <= 80, "Rule name must be 1 to 80 characters.")
        require(0 < len(pattern) <= 300, "Match pattern must be 1 to 300 characters.")
        if is_regex:
            try:
                re.compile(pattern)
            except re.error as exc:
                raise WorkbenchError(f"Invalid regular expression: {exc}") from None
        rid = str(data.get("id") or "").strip() or uuid.uuid4().hex[:8]
        entry = {
            "id": rid,
            "name": name,
            "pattern": pattern,
            "is_regex": is_regex,
            "message": message[:300],
            "enabled": enabled,
        }
        idx = next((i for i, item in enumerate(state["custom"]) if item["id"] == rid), None)
        if idx is not None:
            state["custom"][idx] = entry
        else:
            require(len(state["custom"]) < MAX_CUSTOM_RULES, f"At most {MAX_CUSTOM_RULES} custom rules are supported.")
            state["custom"].append(entry)
    elif operation == "toggle-custom":
        rid = str(data.get("id") or "")
        found = next((item for item in state["custom"] if item["id"] == rid), None)
        require(found is not None, "Custom rule not found.", 404)
        found["enabled"] = bool(data.get("enabled"))
    elif operation == "delete-custom":
        rid = str(data.get("id") or "")
        before = len(state["custom"])
        state["custom"] = [item for item in state["custom"] if item["id"] != rid]
        require(len(state["custom"]) < before, "Custom rule not found.", 404)
    else:
        raise WorkbenchError("Unknown guardrail operation.")

    settings["guardrails"] = state
    session.write_settings(settings)
    return overview()


def save_hook(data: dict[str, Any]) -> dict[str, Any]:
    """Add, update, or remove a lifecycle shell hook under config.json['hooks']."""
    settings = session.read_settings()
    hooks_map = _hooks_state(settings)
    event = str(data.get("event") or "")
    require(event in HOOK_EVENTS, "Unknown hook event.")
    operation = str(data.get("operation") or "save")

    if operation == "delete":
        index = data.get("index")
        require(isinstance(index, int) and 0 <= index < len(hooks_map[event]), "Hook entry not found.", 404)
        hooks_map[event].pop(index)
    elif operation == "save":
        command = str(data.get("command") or "").strip()
        require(0 < len(command) <= 2000 and not any(ord(c) < 32 for c in command),
                "Hook command must be a single line up to 2000 characters.")
        try:
            timeout_s = float(data.get("timeout_s", DEFAULT_HOOK_TIMEOUT_S))
        except (TypeError, ValueError):
            raise WorkbenchError("Timeout must be a number in seconds.") from None
        require(1.0 <= timeout_s <= MAX_HOOK_TIMEOUT_S,
                f"Timeout must be between 1 and {int(MAX_HOOK_TIMEOUT_S)} seconds.")
        entry = {"command": command, "timeout_s": timeout_s}
        index = data.get("index")
        if isinstance(index, int) and 0 <= index < len(hooks_map[event]):
            hooks_map[event][index] = entry
        else:
            require(len(hooks_map[event]) < MAX_HOOKS_PER_EVENT,
                    f"At most {MAX_HOOKS_PER_EVENT} hooks per event are supported.")
            hooks_map[event].append(entry)
    else:
        raise WorkbenchError("Unknown hook operation.")

    cleaned = {ev: items for ev, items in hooks_map.items() if items}
    if cleaned:
        settings["hooks"] = cleaned
    else:
        settings.pop("hooks", None)
    session.write_settings(settings)
    return overview()


def save_webhook(data: dict[str, Any]) -> dict[str, Any]:
    """Create, update, toggle, or remove a post-turn webhook notification."""
    settings = session.read_settings()
    items = _webhooks_state(settings)
    operation = str(data.get("operation") or "save")

    if operation == "delete":
        wid = str(data.get("id") or "")
        before = len(items)
        items = [w for w in items if w["id"] != wid]
        require(len(items) < before, "Webhook not found.", 404)
    elif operation == "toggle":
        wid = str(data.get("id") or "")
        found = next((w for w in items if w["id"] == wid), None)
        require(found is not None, "Webhook not found.", 404)
        found["enabled"] = bool(data.get("enabled"))
    elif operation == "save":
        wid = str(data.get("id") or "").strip()
        existing = next((w for w in items if w["id"] == wid), None) if wid else None
        name = str(data.get("name") or "").strip()
        kind = str(data.get("kind") or "generic").lower()
        require(0 < len(name) <= 80, "Webhook name must be 1 to 80 characters.")
        require(kind in WEBHOOK_KINDS, "Unsupported webhook provider.")
        raw_url = str(data.get("url") or "").strip()
        if existing and not raw_url:
            url = existing["url"]
        else:
            url = validate_webhook_url(raw_url)
        try:
            min_s = float(data.get("min_duration_s") or 0)
        except (TypeError, ValueError):
            raise WorkbenchError("Minimum duration must be a number.") from None
        require(0 <= min_s <= 86400, "Minimum duration must be between 0 and 86400 seconds.")
        events = data.get("events")
        if isinstance(events, list) and events:
            clean_events = [str(e) for e in events if str(e) in ("replied", "done", "error", "interrupted")]
            require(bool(clean_events), "Select at least one status event.")
        else:
            clean_events = ["replied", "done", "error", "interrupted"]
        entry = {
            "id": existing["id"] if existing else uuid.uuid4().hex[:8],
            "name": name,
            "kind": kind,
            "url": url,
            "enabled": data.get("enabled", True) is not False,
            "min_duration_s": min_s,
            "events": clean_events,
        }
        if existing:
            items[items.index(existing)] = entry
        else:
            require(len(items) < MAX_WEBHOOKS, f"At most {MAX_WEBHOOKS} webhooks are supported.")
            items.append(entry)
    else:
        raise WorkbenchError("Unknown webhook operation.")

    if items:
        settings["webhook_notifications"] = items
    else:
        settings.pop("webhook_notifications", None)
    session.write_settings(settings)
    return overview()


def format_webhook_payload(kind: str, event_payload: dict[str, Any]) -> dict[str, Any]:
    """Build provider-specific JSON payloads for Feishu, WeCom, DingTalk, or generic webhooks."""
    status = str(event_payload.get("status") or "done")
    elapsed = event_payload.get("elapsed_s")
    elapsed_text = f"{float(elapsed):.1f}s" if isinstance(elapsed, (int, float)) else "-"
    cwd = Path(str(event_payload.get("cwd") or "")).name or str(event_payload.get("cwd") or "workspace")
    sid = str(event_payload.get("session") or "")[:16]
    is_test = bool(event_payload.get("test"))
    headline = "FreeHand Plus 测试通知" if is_test else f"FreeHand Plus 任务状态：{status}"
    summary = (
        f"{headline}\n"
        f"工作区：{cwd}\n"
        f"耗时：{elapsed_text}" + (f"\n会话：{sid}" if sid else "")
    )
    if kind == "feishu":
        return {"msg_type": "text", "content": {"text": summary}}
    if kind == "wecom":
        md = (
            f"**{headline}**\n"
            f"> 工作区：`{cwd}`\n"
            f"> 耗时：`{elapsed_text}`" + (f"\n> 会话：`{sid}`" if sid else "")
        )
        return {"msgtype": "markdown", "markdown": {"content": md}}
    if kind == "dingtalk":
        return {"msgtype": "text", "text": {"content": summary}}
    return {
        "event": "post_turn",
        "test": is_test,
        "status": status,
        "workspace": cwd,
        "session": sid,
        "elapsed_s": elapsed if isinstance(elapsed, (int, float)) else 0.0,
        "timestamp": int(time.time()),
    }


def _post_webhook(url: str, body: dict[str, Any], timeout: float = WEBHOOK_TIMEOUT_S) -> tuple[bool, int, str]:
    raw = json.dumps(body, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(url, data=raw, method="POST",
                                 headers={"Content-Type": "application/json; charset=utf-8",
                                          "User-Agent": "FreeHand-Plus/Webhook"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            status = getattr(resp, "status", 200)
            resp.read(2048)
            return 200 <= status < 300, int(status), f"HTTP {status}"
    except urllib.error.HTTPError as exc:
        return False, int(exc.code), f"HTTP {exc.code}"
    except (urllib.error.URLError, OSError, TimeoutError) as exc:
        return False, 0, str(getattr(exc, "reason", exc))[:160]


def dispatch_webhooks(payload: dict[str, Any], *, blocking: bool = False) -> None:
    """Send configured post_turn notifications without leaking URLs or blocking the turn."""
    try:
        items = _webhooks_state(session.load_settings())
    except Exception:  # noqa: BLE001
        return
    status = str(payload.get("status") or "done")
    elapsed = float(payload.get("elapsed_s") or 0.0)
    targets = [
        w for w in items
        if w.get("enabled") and elapsed >= float(w.get("min_duration_s") or 0.0)
        and (not w.get("events") or status in w["events"])
    ]
    if not targets:
        return

    def _run() -> None:
        for w in targets:
            try:
                _post_webhook(w["url"], format_webhook_payload(w["kind"], payload))
            except Exception:  # noqa: BLE001 - observational only
                continue

    if blocking:
        _run()
    else:
        threading.Thread(target=_run, name="freehand-webhook", daemon=True).start()


def test_webhook(webhook_id: str) -> dict[str, Any]:
    """Send a synthetic test notification to a saved webhook and return status without echoing the URL."""
    items = _webhooks_state(session.read_settings())
    target = next((w for w in items if w["id"] == webhook_id), None)
    require(target is not None, "Webhook not found.", 404)
    body = format_webhook_payload(target["kind"], {"status": "replied", "elapsed_s": 1.2,
                                                   "cwd": "FreeHand-Plus", "session": "test", "test": True})
    ok, status, detail = _post_webhook(target["url"], body)
    return {"ok": ok, "status": status, "detail": detail, "name": target["name"]}


def dry_run(command: str) -> dict[str, Any]:
    """Test a command string against guardrails and list any configured pre_bash shell hooks."""
    settings = session.read_settings()
    result = evaluate_command(command, settings)
    shell_hooks = _hooks_state(settings).get("pre_bash") or []
    return {
        **result,
        "pre_bash_shell_hooks": len(shell_hooks),
    }
