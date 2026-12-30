"""Offline integration tests for the Multi-Agent Collaboration Workbench."""
from __future__ import annotations

import time

from fake_providers import FakeChat
from freehand import session
from freehand.runtime import providers
from test_server import Client


def _wait_run_done(client: Client, team_id: str, run_id: str, timeout: float = 15.0) -> dict:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        code, data = client.request("/api/workbench/teams")
        assert code == 200
        team = next(t for t in data["teams"] if t["id"] == team_id)
        run = next(r for r in team["runs"] if r["id"] == run_id)
        if run["status"] != "running":
            return run
        time.sleep(0.05)
    raise AssertionError(f"Multi-agent run {run_id} did not finish within {timeout}s")


def test_multi_agent_parallel_broadcast_and_synthesize(tmp_path):
    model = FakeChat([
        ("json", {"content": "方案A：使用哈希索引加速查询。"}),
        ("json", {"content": "方案B：使用缓存与批量预取降低延迟。"}),
        ("json", {"content": "综合建议：先加索引再引入缓存。"}),
    ])
    client = Client(tmp_path / "project")
    try:
        session.write_settings({
            "provider": providers.CHAT, "model": "deepseek-v3", "api_base": model.url, "auth": "none",
        })
        code, created = client.request("/api/workbench/team", {
            "operation": "from-template", "template": "arena",
        })
        assert code == 200 and created["ok"]
        tid = created["team"]["id"]
        assert len(created["team"]["agents"]) == 2

        code, started = client.request("/api/workbench/team-run", {
            "id": tid, "mode": "parallel", "task": "如何优化列表查询性能？",
        })
        assert code == 200 and started["ok"]
        run = _wait_run_done(client, tid, started["run"]["id"])
        assert run["status"] == "done"
        replies = {step["reply"] for step in run["steps"]}
        assert replies == {"方案A：使用哈希索引加速查询。", "方案B：使用缓存与批量预取降低延迟。"}
        assert all(step["session_id"] for step in run["steps"])

        # Synthesize all replies into a consolidated recommendation via agent 0.
        target_id = created["team"]["agents"][0]["id"]
        code, syn = client.request("/api/workbench/team-handoff", {
            "id": tid, "run_id": run["id"], "target_agent_id": target_id,
        })
        assert code == 200 and syn["run"]["mode"] == "synthesize"
        syn_run = _wait_run_done(client, tid, syn["run"]["id"])
        assert syn_run["status"] == "done"
        assert syn_run["steps"][0]["reply"] == "综合建议：先加索引再引入缓存。"
        # Confirm both prior agent outputs were passed into the synthesizer prompt.
        last_req = model.requests[-1]
        user_msgs = [m["content"] for m in last_req["messages"] if m["role"] == "user"]
        assert "方案A：使用哈希索引加速查询。" in user_msgs[-1]
        assert "方案B：使用缓存与批量预取降低延迟。" in user_msgs[-1]
        # Runtime still exposes only the built-in Freehand tools (no sub-agent tool added).
        assert [t["function"]["name"] for t in last_req["tools"]] == ["bash", "request_user_input"]
    finally:
        client.close()
        model.close()


def test_multi_agent_pipeline_and_explicit_handoff_and_delete(tmp_path):
    model = FakeChat([
        ("json", {"content": "已完成实现：新增 retry_helper 函数。"}),
        ("json", {"content": "审查通过：边界处理完整，无回归风险。"}),
        ("json", {"content": "已收到审查意见并补充文档注释。"}),
    ])
    client = Client(tmp_path / "project")
    try:
        session.write_settings({
            "provider": providers.CHAT, "model": "qwen-max", "api_base": model.url, "auth": "none",
        })
        code, created = client.request("/api/workbench/team", {
            "operation": "from-template", "template": "coder-reviewer",
        })
        assert code == 200
        tid = created["team"]["id"]
        dev_id, rev_id = [a["id"] for a in created["team"]["agents"]]

        # Sequential pipeline: stage 2 automatically receives stage 1 output.
        code, started = client.request("/api/workbench/team-run", {
            "id": tid, "mode": "pipeline", "task": "实现请求重试工具并审查。",
        })
        assert code == 200
        run = _wait_run_done(client, tid, started["run"]["id"])
        assert run["status"] == "done"
        assert run["steps"][0]["reply"] == "已完成实现：新增 retry_helper 函数。"
        assert run["steps"][1]["reply"] == "审查通过：边界处理完整，无回归风险。"
        # Verify stage 2's request contained stage 1's output.
        stage2_prompt = [m["content"] for m in model.requests[1]["messages"] if m["role"] == "user"][-1]
        assert "已完成实现：新增 retry_helper 函数。" in stage2_prompt

        # Explicit handoff from reviewer back to developer.
        code, handoff = client.request("/api/workbench/team-handoff", {
            "id": tid, "run_id": run["id"], "source_agent_id": rev_id, "target_agent_id": dev_id,
            "note": "请根据审查意见完善注释",
        })
        assert code == 200 and handoff["run"]["mode"] == "handoff"
        hrun = _wait_run_done(client, tid, handoff["run"]["id"])
        assert hrun["status"] == "done" and "补充文档注释" in hrun["steps"][0]["reply"]

        # Delete requires confirm=True.
        assert client.request("/api/workbench/team", {"operation": "delete", "id": tid})[0] == 400
        assert client.request("/api/workbench/team", {"operation": "delete", "id": tid, "confirm": True})[0] == 200
        code, after = client.request("/api/workbench/teams")
        assert code == 200 and after["teams"] == []
    finally:
        client.close()
        model.close()
