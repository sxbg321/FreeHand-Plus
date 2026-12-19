"""Offline tests for API connection failover (Fallback) and Scene Profiles."""
from __future__ import annotations

import json

import pytest

from fake_providers import FakeChat
from freehand import connections, session
from freehand.runtime.agent import Agent, ModelError
from freehand.workbench import WorkbenchError
import test_workbench as wb

client = wb.client


def _add_chat_connection(name: str, api_base: str, model: str, *, default: bool = False,
                         fallback_id: str | None = None) -> str:
    cfg = {"provider": "openai-chat", "api_base": api_base, "auth": "none", "model": model}
    if fallback_id:
        cfg["fallback_connection_id"] = fallback_id
    res = connections.mutate({"operation": "save", "name": name, "config": cfg, "default": default})
    return res["id"]


def test_fallback_validation_prevents_cycles_and_cleans_deleted_refs(isolated_home):
    cid_b = _add_chat_connection("Backup", "http://127.0.0.1:18082/v1", "backup-model")
    cid_a = _add_chat_connection("Primary", "http://127.0.0.1:18081/v1", "primary-model",
                                 default=True, fallback_id=cid_b)

    # Self-fallback rejected
    with pytest.raises(WorkbenchError, match="itself"):
        connections.mutate({
            "operation": "save", "id": cid_a, "name": "Primary",
            "config": {"provider": "openai-chat", "api_base": "http://127.0.0.1:18081/v1",
                       "auth": "none", "model": "primary-model", "fallback_connection_id": cid_a},
        })

    # Cycle B -> A when A -> B rejected
    with pytest.raises(WorkbenchError, match="loop"):
        connections.mutate({
            "operation": "save", "id": cid_b, "name": "Backup",
            "config": {"provider": "openai-chat", "api_base": "http://127.0.0.1:18082/v1",
                       "auth": "none", "model": "backup-model", "fallback_connection_id": cid_a},
        })

    # Deleting Backup clears dangling fallback_connection_id on Primary
    connections.mutate({"operation": "delete", "id": cid_b, "confirm": True})
    ov = connections.overview()
    primary = next(item for item in ov["items"] if item["id"] == cid_a)
    assert not primary["config"].get("fallback_connection_id")


def test_runtime_automatic_failover_on_429_and_not_on_400(isolated_home, tmp_path):
    primary_srv = FakeChat([("error", 429, {"error": {"message": "Rate limit hit", "code": "rate_limit_exceeded"}})])
    backup_srv = FakeChat([{"content": "Recovered from backup provider!"}])
    bad_srv = FakeChat([("error", 400, {"error": {"message": "Bad request", "code": "invalid_request_error"}})])
    try:
        cid_backup = _add_chat_connection("Backup CN", backup_srv.url + "/v1", "qwen-plus")
        _add_chat_connection("Primary CN", primary_srv.url + "/v1", "deepseek-chat",
                             default=True, fallback_id=cid_backup)

        sdir = session.create(tmp_path, interactive=True, web=True,
                              overrides={"request_max_retries": 0, "stream_max_retries": 0})
        cfg = json.loads((sdir / "config.json").read_text(encoding="utf-8"))
        assert len(cfg.get("fallback_routes") or []) == 1
        assert cfg["fallback_routes"][0]["model"] == "qwen-plus"

        events: list[tuple[str, dict]] = []
        agent = Agent(sdir)
        agent.log_to_stderr = False
        agent.observer = lambda kind, data: events.append((kind, data))
        agent.start()
        status, summary = agent.run_turn("hello failover")

        assert status == "replied"
        assert "Recovered from backup provider!" in summary
        assert len(primary_srv.requests) == 1
        assert len(backup_srv.requests) == 1
        assert backup_srv.requests[0]["model"] == "qwen-plus"
        assert any(k == "transport_fallback" and "Backup CN" in d.get("message", "") for k, d in events)
        updated_cfg = json.loads((sdir / "config.json").read_text(encoding="utf-8"))
        assert updated_cfg["model"] == "qwen-plus"

        # 400 invalid_request_error must NOT fail over to backup
        _add_chat_connection("Bad Primary", bad_srv.url + "/v1", "bad-model",
                             default=True, fallback_id=cid_backup)
        sdir2 = session.create(tmp_path, interactive=True, web=True,
                               overrides={"request_max_retries": 0, "stream_max_retries": 0})
        agent2 = Agent(sdir2)
        agent2.log_to_stderr = False
        agent2.start()
        with pytest.raises(ModelError) as exc_info:
            agent2.call_model()
        assert exc_info.value.status == 400
        assert len(backup_srv.requests) == 1
    finally:
        primary_srv.close()
        backup_srv.close()
        bad_srv.close()


def test_scene_profiles_crud_and_apply_api(client):
    cid_fast = _add_chat_connection("Fast CN", "http://127.0.0.1:18091/v1", "deepseek-chat", default=True)
    cid_deep = _add_chat_connection("Deep CN", "http://127.0.0.1:18092/v1", "deepseek-reasoner")

    status, listed = wb.get(client, "scene-profiles")
    assert status == 200 and len(listed["templates"]) >= 4

    status, saved = wb.post(client, "scene-profile", operation="save", name="深度重构", tag="deep",
                            description="Complex tasks", connection_id=cid_deep, model="deepseek-reasoner",
                            reasoning_effort="high", fallback_connection_id=cid_fast)
    assert status == 200 and len(saved["items"]) == 1
    pid = saved["items"][0]["id"]
    assert saved["items"][0]["fallback_name"] == "Fast CN"

    status, applied = wb.post(client, "scene-profile", operation="apply", id=pid)
    assert status == 200 and applied["ok"]
    assert applied["connection_id"] == cid_deep
    assert applied["model"] == "deepseek-reasoner"
    assert applied["active"] == pid

    # Settings reflect the switched connection, effort, and fallback
    cfg = session.read_settings()
    assert cfg["active_connection"] == cid_deep
    assert cfg["model"] == "deepseek-reasoner"
    assert cfg["reasoning_effort"] == "high"
    assert cfg["fallback_connection_id"] == cid_fast

    status, after = wb.post(client, "scene-profile", operation="delete", id=pid)
    assert status == 200 and after["items"] == []
