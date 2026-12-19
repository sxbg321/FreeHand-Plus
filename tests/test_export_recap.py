"""Offline tests for redacted Markdown recap export, PR summary, and AGENTS.md / Skill distillation."""
from __future__ import annotations

import json
from pathlib import Path

from freehand import mcp_skills, recap, session
import test_workbench as wb

client = wb.client


def _seed_session(tmp_path: Path) -> tuple[Path, Path]:
    cwd = tmp_path / "demo-app"
    cwd.mkdir()
    sdir = session.create(cwd, interactive=True, web=True)
    session.set_title(sdir, "Fix Auth Retry")
    # Write synthetic journal entries containing fake secrets and local paths to verify redaction.
    journal = sdir / "log" / "journal.jsonl"
    journal.parent.mkdir(parents=True, exist_ok=True)
    fake_sk = "sk-proj-FAKE1234567890ABCDEFGH"
    fake_gh = "ghp_FAKE1234567890ABCDEFGHIJKL"
    entries = [
        {"kind": "user", "text": f"Fix timeout when calling API with {fake_sk} in {cwd}\\src\\api.py", "ts": 100.0},
        {"kind": "tool_call", "tool": "bash", "args": json.dumps({"command": f"pytest -q {cwd}\\tests\\test_api.py"}),
         "ts": 101.0},
        {"kind": "tool_result", "tool": "bash", "exit_code": 0, "duration_s": 1.2, "ts": 102.2},
        {"kind": "changes", "files": [{"path": "src/api.py", "status": "M"}], "ts": 103.0},
        {"kind": "assistant",
         "text": f"Fixed retry backoff. Do not leak Bearer {fake_gh} or OPENAI_API_KEY=secret123456.",
         "ts": 104.0},
    ]
    journal.write_text("\n".join(json.dumps(e) for e in entries) + "\n", encoding="utf-8")
    return cwd, sdir


def test_redact_text_scrubs_secrets_and_local_paths(tmp_path):
    ws = tmp_path / "myproj"
    ws.mkdir()
    sample = (
        f"Path: {ws}\\config.py and C:\\Users\\alice\\secret.txt\n"
        "OPENAI_API_KEY=my_secret_value_123\n"
        "Token: sk-ant-ABCDEFGHIJKLMNOPQRSTUVWX\n"
        "GitHub: ghp_1234567890abcdefghij123456\n"
        "URL: https://admin:superpass@git.example.com/repo.git\n"
    )
    cleaned, count = recap.redact_text(sample, redact_secrets=True, redact_paths=True, workspace=ws)
    assert count >= 6
    assert "my_secret_value_123" not in cleaned
    assert "sk-ant-ABCDEFGHIJKLMNOPQRSTUVWX" not in cleaned
    assert "ghp_1234567890abcdefghij123456" not in cleaned
    assert "superpass" not in cleaned
    assert "alice" not in cleaned
    assert "<WORKSPACE>" in cleaned
    assert "<USER_HOME>" in cleaned


def test_build_recap_all_four_modes_and_distill_actions(isolated_home, tmp_path):
    cwd, sdir = _seed_session(tmp_path)

    r_recap = recap.build_recap(sdir, mode="recap", redact=True, redact_paths=True, lang="zh")
    assert r_recap["redactions"] > 0
    assert "FAKE1234567890" not in r_recap["markdown"]
    assert "secret123456" not in r_recap["markdown"]
    assert "src/api.py" in r_recap["markdown"]
    assert "pytest -q" in r_recap["markdown"]

    r_pr = recap.build_recap(sdir, mode="pr", redact=True, lang="en")
    assert "## Summary" in r_pr["markdown"]
    assert "- [x] `pytest -q" in r_pr["markdown"]
    assert "FAKE1234567890" not in r_pr["markdown"]

    r_agents = recap.build_recap(sdir, mode="agents", redact=True, lang="zh")
    assert r_agents["can_append_agents"]
    res1 = recap.append_agents_md(cwd, r_agents["markdown"])
    assert res1["created"] is True
    agents_file = cwd / "AGENTS.md"
    assert agents_file.is_file()
    assert "Fix Auth Retry" in agents_file.read_text(encoding="utf-8")

    # Appending again preserves earlier content
    res2 = recap.append_agents_md(cwd, "## Extra Note\n\nKeep tests offline.")
    assert res2["created"] is False
    full = agents_file.read_text(encoding="utf-8")
    assert "Fix Auth Retry" in full and "Keep tests offline." in full

    # Distill to Skill
    r_skill = recap.build_recap(sdir, mode="skill", redact=True, lang="zh")
    assert r_skill["markdown"].startswith("---\nname: fix-auth-retry")
    saved = recap.save_distilled_skill("fix-auth-retry", r_skill["markdown"])
    assert saved["ok"]
    listed = mcp_skills.list_skills(cwd, include_project=False)
    assert any(s["name"] == "fix-auth-retry" for s in listed["items"])


def test_workbench_recap_and_distill_api(client):
    sid = wb.create(client)
    status, data = wb.get(client, "session-recap", sid, mode="pr", redact="1", lang="zh")
    assert status == 200
    assert data["mode"] == "pr"
    assert "## 变更摘要" in data["markdown"]

    status, res = wb.post(client, "session-distill", sid, operation="append-agents",
                          content="## Session Notes\n\n- Run pyflakes before commit.")
    assert status == 200 and res["ok"]
    assert "Run pyflakes before commit." in (client.hub.controller(sid).cwd / "AGENTS.md").read_text(encoding="utf-8")
