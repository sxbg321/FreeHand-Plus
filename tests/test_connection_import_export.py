"""Offline tests for model configuration export and import."""
from __future__ import annotations

import pytest

from freehand import connections, session
from freehand.runtime import auth, providers
from freehand.workbench import WorkbenchError
from test_server import Client


def test_export_omits_keys_by_default_and_includes_only_saved_keys_when_requested(tmp_path, monkeypatch):
    client = Client(tmp_path / "project")
    try:
        monkeypatch.setenv("DEEPSEEK_API_KEY", "env-only-secret-value")
        code, c1 = client.request("/api/workbench/connection", {
            "name": "DeepSeek Env",
            "config": {"provider": providers.CHAT, "api_base": "https://api.deepseek.com/v1",
                       "api_key_env": "DEEPSEEK_API_KEY", "model": "deepseek-chat", "auth": "api_key"},
        })
        assert code == 200, c1
        code, c2 = client.request("/api/workbench/connection", {
            "name": "SiliconFlow Saved",
            "key": "local-test-saved-key",
            "models": ["Qwen/Qwen2.5-72B-Instruct", "deepseek-ai/DeepSeek-V3"],
            "config": {"provider": providers.CHAT, "api_base": "https://api.siliconflow.cn/v1",
                       "model": "Qwen/Qwen2.5-72B-Instruct", "auth": "api_key"},
        })
        assert code == 200, c2

        code, safe_export = client.request("/api/workbench/connections-export", {})
        assert code == 200 and safe_export["format"] == "freehand-connections"
        assert safe_export["includes_keys"] is False
        assert all("api_key" not in item for item in safe_export["connections"])

        code, keyed_export = client.request("/api/workbench/connections-export", {
            "include_keys": True, "ids": [c1["id"], c2["id"]],
        })
        assert code == 200 and keyed_export["includes_keys"] is True
        by_name = {item["name"]: item for item in keyed_export["connections"]}
        # Environment variables must never be exported; only explicitly saved keys are included.
        assert "api_key" not in by_name["DeepSeek Env"]
        assert by_name["SiliconFlow Saved"]["api_key"] == "local-test-saved-key"
        assert by_name["SiliconFlow Saved"]["models"] == ["Qwen/Qwen2.5-72B-Instruct", "deepseek-ai/DeepSeek-V3"]
    finally:
        client.close()


def test_import_conflict_modes_and_roundtrip(tmp_path):
    client = Client(tmp_path / "project")
    try:
        bundle = {
            "format": "freehand-connections",
            "version": 1,
            "active": "sf1",
            "connections": [
                {
                    "id": "sf1",
                    "name": "硅基流动",
                    "models": ["model-a", "model-b"],
                    "api_key": "imported-local-key",
                    "config": {
                        "provider": providers.CHAT,
                        "api_base": "https://api.siliconflow.cn/v1",
                        "model": "model-a",
                        "auth": "api_key",
                    },
                },
            ],
        }
        code, res = client.request("/api/workbench/connections-import", {
            "bundle": bundle, "conflict": "rename", "import_keys": True, "activate_imported": True,
        })
        assert code == 200 and res["imported"] == 1 and res["updated"] == 0 and res["skipped"] == 0
        overview = connections.overview()
        imported_item = next(item for item in overview["items"] if item["name"] == "硅基流动")
        assert imported_item["credential"]["saved"] is True
        assert imported_item["models"] == ["model-a", "model-b"]
        assert overview["active"] == imported_item["id"]

        # Skip conflict mode keeps existing untouched.
        code, res_skip = client.request("/api/workbench/connections-import", {
            "bundle": bundle, "conflict": "skip",
        })
        assert code == 200 and res_skip["skipped"] == 1 and res_skip["imported"] == 0

        # Rename conflict mode adds a numbered copy without overwriting.
        code, res_rename = client.request("/api/workbench/connections-import", {
            "bundle": bundle, "conflict": "rename", "import_keys": False,
        })
        assert code == 200 and res_rename["imported"] == 1
        names = {item["name"] for item in connections.overview()["items"]}
        assert "硅基流动 (2)" in names
        renamed = next(item for item in connections.overview()["items"] if item["name"] == "硅基流动 (2)")
        assert renamed["credential"]["saved"] is False

        # Overwrite conflict mode updates the existing profile in place.
        bundle["connections"][0]["config"]["model"] = "model-b"
        code, res_over = client.request("/api/workbench/connections-import", {
            "bundle": bundle, "conflict": "overwrite",
        })
        assert code == 200 and res_over["updated"] == 1
        updated = next(item for item in connections.overview()["items"] if item["name"] == "硅基流动")
        assert updated["config"]["model"] == "model-b"
        # Active connection flat settings stay synced too.
        assert session.read_settings()["model"] == "model-b"

        # Replace mode requires explicit confirmation.
        code, _ = client.request("/api/workbench/connections-import", {"bundle": bundle, "replace": True})
        assert code == 400
        code, res_rep = client.request("/api/workbench/connections-import", {
            "bundle": bundle, "replace": True, "confirm": True,
        })
        assert code == 200 and res_rep["total"] == 1
    finally:
        client.close()


def test_import_rejects_malformed_bundle_without_mutating_state():
    before = session.read_settings()
    keys_before = auth.Store().api_keys()
    for bad in (
        {"bundle": "not-an-object"},
        {"bundle": {"connections": []}},
        {"bundle": {"connections": [{"name": "Bad URL", "config": {
            "provider": providers.CHAT, "api_base": "http://public.example.com/v1", "auth": "none"}}]}},
        {"bundle": {"connections": [{"name": "Unknown Field", "config": {"unknown_setting": 1}}]}},
    ):
        with pytest.raises(WorkbenchError):
            connections.import_bundle(bad)
    assert session.read_settings() == before
    assert auth.Store().api_keys() == keys_before
