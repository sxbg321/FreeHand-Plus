"""Drive the actual freehand -p CLI. Keep only numeric counters and fixed outcome codes."""
from __future__ import annotations

from base64 import b64encode
from contextlib import contextmanager
from dataclasses import dataclass
import json
import os
from pathlib import Path
import re
import shlex
import subprocess
import sys
import tempfile
import time

from freehand import session

from .cases import Case, prepare
from .grading import OutputLimit, child, grade

ROOT = Path(__file__).resolve().parents[2]
PRESETS = {"deepseek": "deepseek", "qwen": "qwen-cn", "glm": "zhipu", "kimi": "kimi-cn"}
METRICS = ("model_calls", "tool_calls", "input_tokens", "cached_tokens", "output_tokens")


@dataclass(frozen=True)
class Target:
    name: str
    model: str
    base: str
    key_env: str = ""

    @property
    def label(self) -> str:
        return f"{self.name}/{self.model}"


def preset(spec: str) -> Target:
    name, equal, model = spec.partition("=")
    if name not in PRESETS:
        raise ValueError("模型预设须为 deepseek、qwen、glm 或 kimi。")
    cfg = session.SERVICES[PRESETS[name]]
    if not equal:
        model = cfg["model"]
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9./:_-]{0,119}", model):
        raise ValueError("模型 ID 格式无效。")
    return Target(name, model, cfg["api_base"], cfg["api_key_env"])


def environment(home: Path) -> dict:
    # Avoid inheriting provider credentials, user skills, global hooks and repository overrides.
    allow = {"PATH", "PATHEXT", "SYSTEMROOT", "WINDIR", "COMSPEC", "SYSTEMDRIVE", "PROGRAMFILES", "PROGRAMFILES(X86)",
             "PROGRAMW6432", "NUMBER_OF_PROCESSORS", "PROCESSOR_ARCHITECTURE", "LANG", "LC_ALL", "TZ", "SHELL",
             "PSMODULEPATH", "PROGRAMDATA", "SSL_CERT_FILE", "SSL_CERT_DIR"}
    env = {k: v for k, v in os.environ.items() if k.upper() in allow}
    env.update(PATH=os.pathsep.join([str(Path(sys.executable).parent), env.get("PATH", "")]),
               PYTHONUTF8="1", PYTHONIOENCODING="utf-8", PYTHONDONTWRITEBYTECODE="1", PYTHONNOUSERSITE="1",
               HOME=str(home), USERPROFILE=str(home), FREEHAND_HOME=str(home / "freehand"),
               TEMP=str(home), TMP=str(home), TMPDIR=str(home), GIT_CONFIG_NOSYSTEM="1",
               APPDATA=str(home), LOCALAPPDATA=str(home))
    return env


def reference_command(case: Case) -> str:
    # Exercise the real shell, including quoting and UTF-8 paths, without running an external model.
    lines = ["from pathlib import Path", "from base64 import b64decode"]
    for name, data in case.outputs.items():
        lines.extend([f"p=Path({ascii(name)})", "p.parent.mkdir(parents=True, exist_ok=True)",
                      f"p.write_bytes(b64decode('{b64encode(data).decode()}'))"])
    lines.extend(f"Path({ascii(name)}).unlink()" for name in case.removed)
    python = "python" if os.name == "nt" else shlex.quote(sys.executable)
    return python + ' -I -c "' + "; ".join(lines) + '"'


@contextmanager
def endpoint(target: Target, case: Case):
    if target.name != "offline":
        yield target.base
        return
    # The offline server exists only for the duration of a single CLI invocation.
    sys.path.insert(0, str(ROOT / "tests"))
    try:
        from fake_providers import FakeChat
    finally:
        sys.path.pop(0)
    fake = FakeChat([{"tool_calls": [("bash", {"command": reference_command(case)})]}, {"content": "完成"}])
    try:
        yield fake.url
    finally:
        fake.close()


def events(out: bytes, rc: int) -> tuple[str, dict]:
    result = None
    shell_errors = 0
    for line in out.splitlines():
        try:
            event = json.loads(line)
        except (ValueError, RecursionError):
            return "protocol", {}
        if not isinstance(event, dict):
            return "protocol", {}
        if event.get("type") == "result":
            if result is not None:
                return "protocol", {}
            result = event
        if event.get("type") == "tool_end" and event.get("name") == "bash":
            tail = str(event.get("result", "")).rstrip().rsplit("\n", 1)[-1]
            if re.match(r"\[exit (?!0\b)|\[killed after |bash:", tail):
                shell_errors += 1
    if result is None:
        return ("cli" if rc else "protocol"), {}
    usage = result.get("usage") or {}
    if not isinstance(usage, dict):
        return "protocol", {}
    counters = {k: usage[k] for k in METRICS if type(usage.get(k)) is int and usage[k] >= 0}
    counters["shell_errors"] = shell_errors
    if rc or result.get("status") != "done":
        return "cli", counters
    return "", counters


def evaluate(case: Case, target: Target, timeout: int, windows_shell: str) -> dict:
    started = time.monotonic()
    counters = {}
    try:
        with tempfile.TemporaryDirectory(prefix="fh-eval-") as temp:
            home = Path(temp)
            work = home / "评测 项目"
            work.mkdir()
            prepare(case, work)
            env = environment(home)
            config = {
                "provider": "openai-chat", "windows_shell": windows_shell, "session_titles": "off",
                "auth": "api_key" if target.key_env else "none", "request_max_retries": 1,
                "stream_max_retries": 1, "retry_budget_s": 10, "unbounded_connection_retries": False,
                "shell_environment_policy": {"ignore_default_excludes": False, "exclude": ["PYTHONPATH"]},
            }
            settings = Path(env["FREEHAND_HOME"])
            settings.mkdir()
            (settings / "config.json").write_text(json.dumps(config), encoding="utf-8")
            cli_env = dict(env, PYTHONPATH=str(ROOT / "src"))
            with endpoint(target, case) as base:
                args = [sys.executable, "-m", "freehand", "-p", "-", "--json", "--provider", "openai-chat",
                        "--model", target.model, "--api-base", base]
                if target.key_env:
                    cli_env[target.key_env] = os.environ[target.key_env]
                    args.extend(["--api-key-env", target.key_env])
                rc, out = child(args, work, cli_env, case.prompt.encode(), timeout)
            issue, counters = events(out, rc)
            if not issue:
                issue = grade(case, work, env)
    except subprocess.TimeoutExpired:
        issue = "timeout"
    except OutputLimit:
        issue = "output_limit"
    except OSError:
        issue = "environment"
    return {"case": case.id, "target": target.label, "issue": issue,
            "seconds": round(time.monotonic() - started, 3), **counters}
