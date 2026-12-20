"""Exercise the desktop-only dictation controls in Chromium with a fake speech worker."""
import pytest

from browser_ui import click, key, review_screenshots
from fakes import FakeResponses
import test_web_e2e_more as e2e

page = e2e.page


@pytest.fixture()
def voice(tmp_path, isolated_home, page):
    model = FakeResponses([])
    stub = """
      window.calls = [];
      window.installed = false;
      const listeners = [];
      window.voiceEvent = data => listeners.forEach(fn => fn("voice", data));
      window.freehandDesktop = {
        platform: "win32", onCommand(fn) { listeners.push(fn); },
        async voice(action) {
          calls.push(action);
          if (action === "status") return {
            ready: installed, partial: installed, upgrade: Boolean(window.upgradeVoice), microphone: window.device,
          };
          if (action === "record" || action === "download")
            return new Promise(resolve => { window.resolveVoice = resolve; });
          if (action === "finish" || action === "cancel") resolveVoice({done: true, text: "中英 API"});
          if (action === "remove") { installed = false; return { done: true }; }
        }
      };
    """
    httpd, _ = e2e.serve(tmp_path, model.url, page, before=stub)
    try:
        yield page
        assert not page.exceptions
        assert not model.requests
    finally:
        e2e.stop(httpd, model)


def test_voice_pack_requires_confirmation_and_never_starts_after_install(voice):
    p = voice
    assert p.eval("calls.length") == 0
    click(p, "#voice")
    p.wait_for("document.querySelector('dialog.voice-pack[open]') !== null")
    assert p.eval("calls.every(x => x === 'status')")
    assert "260 MB" in p.eval("dialog.textContent")
    assert "SenseVoice" in p.eval("dialog.textContent")
    click(p, ".voice-pack .ink")
    p.wait_for("calls.includes('download')")
    p.eval("voiceEvent({current: 22, total: 100})")
    assert p.eval("document.querySelector('progress').value") == 22
    click(p, ".voice-pack .btn")
    p.wait_for("calls.includes('cancel') && !$('voice').disabled")
    click(p, "#voice")
    click(p, ".voice-pack .ink")
    p.wait_for("calls.filter(x => x === 'download').length === 2")
    p.eval("installed = true; resolveVoice({done: true})")
    p.wait_for("!dialog.open && !$('voice').disabled")
    assert not p.eval("calls.includes('record')")
    p.eval("void freehandVoice.manage()")
    p.wait_for("!!document.querySelector('.voice-pack .danger')")
    click(p, ".voice-pack .danger")
    click(p, "dialog[open] .danger")
    p.wait_for("calls.includes('remove')")


def test_voice_preview_finish_and_cancellation_do_not_send_or_cross_drafts(voice):
    p = voice
    p.eval("installed = true; setInput('原文后缀', 2); grow(); freehandLanguage('zh')")
    click(p, "#voice")
    p.wait_for("freehandVoice.active()")
    p.eval("voiceEvent({recording:true}); voiceEvent({text:'临时', level:0.7})")
    assert p.eval("document.querySelector('.dictation .raw').textContent") == "临时"
    assert p.eval("input.value") == "原文后缀"
    p.set_viewport(390, 760)
    review_screenshots(p, "voice-recording")
    click(p, ".dictation .ink")
    p.wait_for("!freehandVoice.active()")
    assert p.eval("input.value") == "原文中英 API后缀"
    assert p.eval("drafts[draftKey()] === input.value && input.selectionStart === 8")
    click(p, "#voice")
    p.wait_for("freehandVoice.active()")
    key(p, "Escape")
    p.wait_for("!freehandVoice.active()")
    assert p.eval("input.value") == "原文中英 API后缀"
    click(p, "#voice")
    p.wait_for("freehandVoice.active()")
    p.eval("keepDraft(); view.session = 'other'; bringDraft()")
    p.wait_for("!freehandVoice.active()")
    assert p.eval("input.value") == ""
    assert p.eval("calls.filter(x => x === 'cancel').length") == 2


def test_no_microphone_or_failed_recording_keeps_draft(voice):
    p = voice
    p.eval("installed = true; window.device = false; setInput('未发草稿'); grow()")
    click(p, "#voice")
    p.wait_for("calls.includes('status') && !$('voice').disabled")
    assert not p.eval("calls.includes('record')")
    p.eval("device = true")
    click(p, "#voice")
    p.wait_for("freehandVoice.active()")
    p.eval("resolveVoice({error: 'microphone'})")
    p.wait_for("!freehandVoice.active() && !$('notice').hidden")
    assert p.eval("input.value") == "未发草稿"


def test_voice_upgrade_prompt_for_legacy_v1_pack(voice):
    p = voice
    p.eval("window.upgradeVoice = true; freehandLanguage('zh')")
    click(p, "#voice")
    p.wait_for("document.querySelector('dialog.voice-pack[open]') !== null")
    text = p.eval("dialog.textContent")
    assert "SenseVoice" in text and "240 MB" in text and "更新语音包" in text
    assert p.eval("document.querySelector('.voice-pack .ink').textContent") == "更新语音包"
    assert p.eval("Boolean(document.querySelector('.voice-pack .danger'))")
    click(p, ".voice-pack .btn:not(.danger):not(.ink)")
    p.wait_for("!dialog.open")
