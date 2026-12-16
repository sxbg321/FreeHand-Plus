"""Local-only checks for the explicit model tests and the composer's latest-call metrics."""
import base64
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import threading
import zlib

import pytest

from fakes import send_json
from freehand import connections, model_probe, session
from freehand.runtime import providers
from freehand.runtime.agent import Agent
from freehand.workbench import WorkbenchError
from test_server import Client


@pytest.fixture
def gateway():
    seen = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            seen.append((self.path, data))
            if data["model"] == "redirect":
                return send_json(self, 302, {}, {"Location": "/elsewhere"})
            if data["model"] == "denied":
                return send_json(self, 401, {"error": "external message"})
            if data["model"] == "empty":
                return send_json(self, 200, {})
            if data.get("stream") and data["model"] == "stream-ok":
                if self.path.endswith("/responses"):
                    chunk = json.dumps({"type": "response.output_text.delta", "delta": "OK"})
                elif self.path.endswith("/messages"):
                    chunk = json.dumps({"type": "content_block_delta", "delta": {"text": "OK"}})
                else:
                    chunk = json.dumps({"choices": [{"delta": {"content": "OK"}}]})
                body = f"data: {chunk}\n\ndata: [DONE]\n\n".encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            text = "OK"
            if data["model"] == "read":
                part = (data.get("messages") or data["input"])[0]["content"][1]
                image = part.get("image_url") or part.get("source", {}).get("data")
                if isinstance(image, dict):
                    image = image["url"]
                png = base64.b64decode(image.split(",")[-1])
                pos = png.index(b"IDAT")
                size = int.from_bytes(png[pos - 4:pos], "big")
                scan = zlib.decompress(png[pos + 4:pos + 4 + size])
                colors = {v: k for k, v in model_probe.COLORS.items()}
                text = "".join(colors[scan[j:j + 3].hex()] for j in range(1, 1153, 288))
            if self.path.endswith("/responses"):
                reply = {"output": [{"type": "message", "content": [{"type": "output_text", "text": text}]}]}
            elif self.path.endswith("/messages"):
                reply = {"content": [{"type": "text", "text": text}]}
            else:
                reply = {"choices": [{"message": {"content": text}}]}
            send_json(self, 200, reply)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, kwargs={"poll_interval": .02}, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{server.server_port}/v1", seen
    finally:
        server.shutdown()
        server.server_close()


@pytest.mark.parametrize("proto,route", [(providers.CHAT, "/chat/completions"),
                                        (providers.RESPONSES, "/responses"), (providers.ANTHROPIC, "/messages")])
def test_text_and_vision_challenge(gateway, proto, route):
    base, requests = gateway
    before = session.read_settings()
    draft = {"api_base": base, "provider": proto, "model": "read", "kind": "vision"}
    result = model_probe.probe(draft)
    assert result["passed"] and result["vision_supported"] is True and result["latency_ms"] > 0
    bad_vision = model_probe.probe(dict(draft, model="ignores_image"))
    assert not bad_vision["passed"] and bad_vision["vision_supported"] is False
    assert model_probe.probe(dict(draft, model="plain", kind="text"))["passed"]
    lat = model_probe.probe(dict(draft, model="stream-ok", kind="latency", samples=3))
    assert lat["passed"] and lat["ttft_ms"] > 0 and len(lat["samples_ms"]) == 3
    assert lat["min_ms"] <= lat["avg_ms"] <= lat["max_ms"]
    assert len(requests) == 6 and all(path == "/v1" + route and "tools" not in body for path, body in requests)
    assert session.read_settings() == before


def test_latency_probe_json_fallback_and_sample_bounds(gateway):
    base, requests = gateway
    draft = {"api_base": base, "provider": providers.CHAT, "model": "plain", "kind": "latency", "samples": 2}
    result = model_probe.probe(draft)
    assert result["passed"] and result["ttft_ms"] > 0 and len(result["samples_ms"]) == 2
    assert len(requests) == 2
    for invalid in (0, 6, "2", True):
        with pytest.raises(WorkbenchError):
            model_probe.probe({**draft, "samples": invalid})


def test_saved_probe_ignores_address_override_and_never_follows_redirects(tmp_path, gateway):
    base, requests = gateway
    c = Client(tmp_path / "project")
    probe = "/api/workbench/connection-probe"
    try:
        config = {"provider": providers.CHAT, "model": "plain", "api_base": base, "auth": "none"}
        code, saved = c.request("/api/workbench/connection", {"name": "Test", "config": config})
        assert code == 200
        code, result = c.request(probe, {"kind": "text", "id": saved["id"], "api_base": base + "/bad"})
        assert code == 200 and result["passed"] and requests[0][0] == "/v1/chat/completions"
        for model, status in [("redirect", 302), ("denied", 401)]:
            code, result = c.request(probe, dict(config, kind="text", model=model))
            assert code == 200 and result == {"error_status": status}
        assert c.request(probe, dict(config, kind="text", model="empty"))[0] == 502
        assert len(requests) == 4
    finally:
        c.close()


def test_presets_cannot_forward_keys_to_another_host(gateway):
    base, seen = gateway
    ids = {p["id"] for p in connections.overview()["presets"]}
    assert {"deepseek", "qwen-cn", "kimi-cn", "minimax-cn", "zhipu", "volcengine", "hunyuan", "siliconflow",
            "qianfan", "stepfun", "yi", "baichuan", "spark", "modelscope"} <= ids
    for preset in ("qwen-cn", "siliconflow", "qianfan", "stepfun", "modelscope", "unknown"):
        with pytest.raises(WorkbenchError):
            connections.discover_openai({"api_base": base, "preset": preset})
        with pytest.raises(WorkbenchError):
            model_probe.probe({"api_base": base, "preset": preset, "kind": "vision", "model": "m"})
    assert not seen


def test_usage_distinguishes_missing_cache_and_zero(tmp_path):
    agent = Agent(tmp_path)
    for details, cached in [({}, None), ({"prompt_cache_hit_tokens": 0}, 0),
                            ({"prompt_tokens_details": {"cached_tokens": 75}}, 75)]:
        usage = providers.Chat.usage({"prompt_tokens": 100, "completion_tokens": 10, **details})
        agent.account({"usage": usage, "_latency_s": .5})
        last = agent.meta["last_usage"]
        assert last["cached"] == cached and last["output"] / last["latency"] == 20
        assert agent.meta["last_context_tokens"] == 100
