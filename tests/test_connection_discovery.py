"""The setup form probes an OpenAI-compatible service without changing any saved settings."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import threading

import pytest

from freehand import session
from freehand.runtime import auth
from fake_providers import FakeChat
from fakes import send_json
from repl_driver import wait_until
from test_server import Client


@pytest.fixture
def gateway():
    requests = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            requests.append((self.path, self.headers.get("Authorization")))
            if self.path == "/proxy/v1/models":
                send_json(self, 200, {"data": [
                    {"id": "team/model-a", "name": "中文模型 A", "context_length": 65536,
                     "top_provider": {"max_completion_tokens": 4096}, "request_extra": {"temperature": 1}},
                    {"id": "team/model-b"},
                ]})
            elif self.path == "/proxy/v1/models/team%2Fmodel-b":
                send_json(self, 200, {"id": "team/model-b", "display_name": "中文模型 B", "max_model_len": 32768})
            elif self.path == "/models":
                send_json(self, 200, {"data": [{"id": "root-model"}]})
            elif self.path == "/redirect/models":
                send_json(self, 302, {}, {"Location": "/proxy/v1/models"})
            else:
                send_json(self, 404, {})

    service = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=service.serve_forever, kwargs={"poll_interval": .02}, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{service.server_port}", requests
    finally:
        service.shutdown()
        service.server_close()


def test_preview_selected_details_and_save(tmp_path, gateway):
    base, requests = gateway
    client = Client(tmp_path / "project")
    probe = "/api/workbench/connection-discover"
    save = "/api/workbench/connection"
    key = "sample-key-for-local-test"
    workspace = client.hub.cwd
    try:
        before = session.read_settings()
        code, found = client.request(probe, {"api_base": base + "/proxy/v1/chat/completions", "key": key})
        assert code == 200 and found["api_base"] == base + "/proxy/v1"
        assert found["models"] == ["team/model-a", "team/model-b"]
        assert found["metadata"]["team/model-a"] == {
            "name": "中文模型 A", "context_window": 65536, "max_output_tokens": 4096,
        }
        code, detail = client.request(probe, {"api_base": found["api_base"], "model": "team/model-b", "key": key})
        assert code == 200 and detail["metadata"] == {"name": "中文模型 B", "context_window": 32768}
        assert requests == [("/proxy/v1/models", f"Bearer {key}"),
                            ("/proxy/v1/models/team%2Fmodel-b", f"Bearer {key}")]
        assert session.read_settings() == before and not auth.Store().api_keys()
        catalog = {**found["metadata"], "team/model-b": detail["metadata"]}
        code, saved = client.request(save, {"name": "自定义接口", "key": key, "models": found["models"], "default": True,
            "config": {"provider": "openai-chat", "auth": "api_key", "api_base": found["api_base"],
                       "model": "team/model-a", "model_catalog": catalog}})
        assert code == 200, saved
        config = session.new_config(workspace, interactive=True)
        assert config["context_window"] == 65536 and config["max_output_tokens"] == 4096
        assert config["model_catalog"]["team/model-b"]["name"] == "中文模型 B"
        assert session.model_changes(config, "team/model-b")["context_window"] == 32768
        assert session.model_changes(config, "team/model-b")["max_output_tokens"] is None
        assert key not in session.settings_path().read_text(encoding="utf-8")
        assert session.read_settings()["connections"][saved["id"]]["models"] == found["models"]
        config["model_options"] = {"team/model-a": {"max_output_tokens": 1024}}
        assert session.model_changes(config, "team/model-a")["max_output_tokens"] == 1024
    finally:
        client.close()


def test_root_without_v1_and_no_credential_forwarding(tmp_path, gateway):
    base, requests = gateway
    client = Client(tmp_path / "project")
    path = "/api/workbench/connection-discover"
    try:
        code, found = client.request(path, {"api_base": base})
        assert code == 200 and found["api_base"] == base and found["models"] == ["root-model"]
        assert requests == [("/v1/models", None), ("/models", None)]
        requests.clear()
        code, result = client.request(path, {"api_base": base + "/redirect", "key": "local-test-key"})
        assert code == 502 and "local-test-key" not in str(result)
        assert requests == [("/redirect/models", "Bearer local-test-key")]
    finally:
        client.close()


def test_a_compatible_service_that_returns_json_still_shows_the_reply_live(tmp_path):
    model = FakeChat([("json", {"content": "你好，Freehand。"})])
    client = Client(tmp_path / "project")
    try:
        session.write_settings({"provider": "openai-chat", "model": "fake", "api_base": model.url, "auth": "none"})
        code, created = client.request("/api/sessions", {"project": None})
        assert code == 200, created
        path = "/api/sessions/" + created["id"]
        events = []
        client.events(created["id"], events)
        assert client.request(path + "/message", {"text": "你好"})[0] == 200
        wait_until(lambda: any(event["type"] == "idle" for event in events), what="model turn to finish")
        assert [event["delta"] for event in events if event["type"] == "text"] == ["你好，Freehand。"]
    finally:
        client.close()
        model.close()
