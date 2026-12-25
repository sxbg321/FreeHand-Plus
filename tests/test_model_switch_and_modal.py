"""Tests for mid-session connection/source switching and grouped modal model picker (>5 models)."""
from __future__ import annotations

import json

from fake_providers import FakeChat
from fakes import FakeResponses, say
from freehand import connections, control, session
import test_web_e2e as e2e
import test_workbench as wb
from test_web_workbench import start

chrome_page = e2e.chrome_page
client = wb.client


def _save_conn(name: str, provider: str, api_base: str, api_key_env: str, key: str, model: str,
               models: list[str], *, make_default: bool = False) -> str:
    res = connections.mutate({
        "operation": "save",
        "name": name,
        "default": make_default,
        "key": key,
        "models": models,
        "config": {
            "provider": provider,
            "api_base": api_base,
            "api_key_env": api_key_env,
            "auth": "api_key",
            "model": model,
        },
    })
    return str(res["id"])


def test_session_switches_connection_and_provider_mid_conversation(tmp_path, monkeypatch):
    monkeypatch.setenv("FREEHAND_HOME", str(tmp_path / "fh-home"))
    work = tmp_path / "work"
    work.mkdir()
    session.set_trust(work, True)

    srv_a = FakeChat([{"content": "Reply from Chat A."}])
    srv_b = FakeResponses([[say("Reply from Responses B.")]])
    try:
        cid_a = _save_conn("Source A", "openai-chat", srv_a.url, "KEY_A", "sk-a", "model-a1",
                           ["model-a1", "model-a2"], make_default=True)
        cid_b = _save_conn("Source B", "openai-responses", srv_b.url, "KEY_B", "sk-b", "model-b1",
                           ["model-b1", "model-b2"], make_default=False)

        d = session.create(work, interactive=True)
        ctl = control.Controller(d, work)
        assert ctl.state()["connection"] == cid_a
        assert ctl.state()["model"] == "model-a1"

        # Turn 1 on Source A (Chat Completions).
        assert ctl.send("first question") == "started"
        ctl.worker.join(30)
        assert len(srv_a.requests) == 1
        assert srv_a.requests[0]["model"] == "model-a1"

        # Switch mid-conversation to Source B (Responses API) and ask Turn 2.
        ctl.configure("connection", {"id": cid_b, "model": "model-b2"})
        st = ctl.state()
        assert st["connection"] == cid_b
        assert st["model"] == "model-b2"
        assert st["provider"] == "openai-responses"

        assert ctl.send("second question") == "started"
        ctl.worker.join(30)
        assert len(srv_b.requests) == 1
        assert srv_b.requests[0]["model"] == "model-b2"
        # Prior turn from Source A was converted and carried into Source B's transcript.
        serialized = json.dumps(srv_b.requests[0]["input"])
        assert "first question" in serialized and "Reply from Chat A." in serialized
        assert "second question" in serialized

        persisted = json.loads((d / "config.json").read_text(encoding="utf-8"))
        assert persisted["connection_id"] == cid_b
        assert persisted["model"] == "model-b2"
        assert persisted["api_base"] == srv_b.url
    finally:
        srv_a.close()
        srv_b.close()


def test_modal_picker_groups_by_source_when_over_5_models_and_switches_in_open_session(
    client, chrome_page, monkeypatch,
):
    page = chrome_page
    srv_a = FakeChat([{"content": "Hello from A"}])
    srv_b = FakeChat([{"content": "Hello from B"}])
    try:
        cid_a = _save_conn("Alpha Relay", "openai-chat", srv_a.url, "KEY_ALPHA", "sk-alpha", "alpha-1",
                           ["alpha-1", "alpha-2", "alpha-3"], make_default=True)
        cid_b = _save_conn("Beta Cloud", "openai-chat", srv_b.url, "KEY_BETA", "sk-beta", "beta-1",
                           ["beta-1", "beta-2", "beta-3", "beta-4"], make_default=False)

        sid = wb.create(client)
        # Complete Turn 1 so this is an already-started conversation (with prior messages!).
        ctl = client.hub.controller(sid)
        assert ctl.send("turn one") == "started"
        ctl.worker.join(30)
        assert ctl.state()["model_calls"] == 1
        assert ctl.state()["connection"] == cid_a

        start(page, client, sid)
        # Open model picker inside the active conversation: 3 + 4 = 7 models (> 5) -> modal dialog!
        page.eval("document.getElementById('model').click()")
        page.wait_for("document.querySelectorAll('.pop.models .model-group button').length === 4", timeout=10)
        page.wait_for("document.querySelector('.pop.models')?.classList.contains('is-modal')", timeout=10)
        assert page.eval("Boolean(document.querySelector('.model-modal-backdrop'))")

        # Source tabs include All + Alpha Relay + Beta Cloud.
        tab_labels = page.eval(
            "[...document.querySelectorAll('.pop.models .source-tab-label')].map(el => el.textContent)"
        )
        assert "Alpha Relay" in tab_labels and "Beta Cloud" in tab_labels

        # Filter by Beta Cloud source tab -> only Beta Cloud models remain visible.
        page.eval(f"document.querySelector('.pop.models .source-tab[data-source=\"conn:{cid_b}\"]').click()")
        page.wait_for("document.querySelectorAll('.pop.models .model-list button').length === 0")
        assert page.eval("document.querySelectorAll('.pop.models .model-groups button').length") == 4

        # Click beta-3 to switch this ALREADY STARTED session to Beta Cloud!
        page.eval("[...document.querySelectorAll('.pop.models .model-groups button')]"
                  ".find(b => b.title === 'beta-3').click()")
        page.wait_for("modelNow() === 'beta-3' && !document.querySelector('.pop.models')", timeout=10)
        assert page.eval("document.querySelector('.model-modal-backdrop') === null")
        assert ctl.state()["connection"] == cid_b
        assert ctl.state()["model"] == "beta-3"
        assert not page.exceptions
    finally:
        srv_a.close()
        srv_b.close()


def test_picker_stays_dropdown_at_5_or_fewer_models_and_groups_vendors_over_5(client, chrome_page):
    page = chrome_page
    sid = wb.create(client)
    start(page, client, sid)

    # 5 models (<= threshold): stays compact dropdown (not modal).
    page.eval("closeMenus(); view.models = ['m1', 'm2', 'm3', 'm4', 'm5']; "
              "prefetchModels = async () => {}; pickModelAndEffort()")
    page.wait_for("document.querySelectorAll('.pop.models .model-list button').length === 5")
    assert not page.eval("document.querySelector('.pop.models').classList.contains('is-modal')")

    # 6 multi-vendor models (> 5) on a single connection -> upgrades to modal grouped by vendor source!
    page.eval("closeMenus(); view.models = ['gpt-4o', 'gpt-5', 'claude-sonnet-4', 'claude-opus-4', "
              "'gemini-2.5-pro', 'deepseek-chat']; pickModelAndEffort()")
    page.wait_for("document.querySelector('.pop.models')?.classList.contains('is-modal')")
    tabs = page.eval("[...document.querySelectorAll('.pop.models .source-tab-label')].map(el => el.textContent)")
    assert {"OpenAI", "Anthropic", "Google", "DeepSeek"} <= set(tabs)

    # Clicking OpenAI tab filters to only gpt-4o & gpt-5.
    page.eval("document.querySelector('.pop.models .source-tab[data-source=\"vendor:OpenAI\"]').click()")
    shown = page.eval("[...document.querySelectorAll('.pop.models .model-list button')].map(b => b.title)")
    assert shown == ["gpt-4o", "gpt-5"]
    assert not page.exceptions
