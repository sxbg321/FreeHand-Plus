"""Model-level image capabilities are enforced without altering stored conversations."""
import base64
import json

import pytest

from freehand import connections
from freehand.runtime import providers
from fakes import FakeResponses, say
from repl_driver import wait_until
from test_server import Client


PNG = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR4nGNgYAAAAAMAASsJTYQAAAAASUVORK5CYII="


def test_provider_supports_explicit_boolean_and_modalities():
    assert connections.catalog_entry({"supports_vision": False}) == {"image_input": False}
    assert connections.catalog_entry({"architecture": {"input_modalities": ["text", "image"]}}) == {
        "image_input": True,
    }
    assert connections.catalog_entry({"modalities": {"input": ["text"]}}) == {"image_input": False}
    assert connections.catalog_entry({"image_input": "true"}) == {}


@pytest.mark.parametrize(("provider", "part"), [
    (providers.Responses(), {"type": "message", "role": "user",
                             "content": [{"type": "input_image", "image_url": PNG}]}),
    (providers.Chat(), {"role": "user", "content": [{"type": "image_url", "image_url": {"url": PNG}}]}),
    (providers.Anthropic(), {"role": "user", "content": [{"type": "image", "source": {"data": PNG}}]}),
])
def test_text_models_omit_images_without_mutating_the_transcript(provider, part):
    from types import SimpleNamespace

    agent = SimpleNamespace(cfg={"image_input": False}, items=[part])
    assert PNG not in json.dumps(providers.wire_items(agent, provider))
    assert PNG in json.dumps(agent.items)


def test_image_override_updates_a_running_profiles_existing_conversation(tmp_path):
    model = FakeResponses([[say("seen")], [say("text reply")], [say("seen again")]])
    client = Client(tmp_path / "project")
    form = "/api/workbench/connection"
    config = {"provider": "openai-responses", "auth": "none", "api_base": model.url, "model": "demo",
              "model_catalog": {"demo": {"input_modalities": ["text", "image"]}}}

    def save(cid=None, override=None):
        payload = {**config, "model_options": {"demo": {"image_input": override}} if override is not None else None}
        code, result = client.request(form, {"id": cid, "name": "Test", "config": payload, "default": True})
        assert code == 200, result
        return result["id"]

    def done(count):
        wait_until(lambda: len(model.requests) == count and not client.hub.controller(sid).busy, what="a model turn")

    try:
        cid = save()
        code, data = client.request("/api/sessions", {"project": None})
        assert code == 200, data
        sid = data["id"]
        url = f"/api/sessions/{sid}/message"
        pic = {"name": "sample.png", "data": PNG}
        assert client.request(url, {"text": "See this", "images": [pic]})[0] == 200
        done(1)
        save(cid, False)
        status, data = client.request(url, {"images": [pic]})
        assert status == 409 and "text only" in data["error"]
        assert len(model.requests) == 1
        assert client.request(url, {"text": "Text only"})[0] == 200
        done(2)
        assert PNG not in json.dumps(model.requests[1])
        stored = client.hub.controller(sid).dir / "images"
        assert any(file.read_bytes() == base64.b64decode(PNG) for file in stored.iterdir())
        save(cid, True)
        assert client.request(url, {"text": "Back to images", "images": [pic]})[0] == 200
        done(3)
        assert PNG in json.dumps(model.requests[2])
    finally:
        client.close()
        model.close()
