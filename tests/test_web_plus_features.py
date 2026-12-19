"""Real-browser E2E smoke test covering all new FreeHand Plus workbench panels and dialogs."""
from __future__ import annotations

from freehand import connections
import test_web_e2e as e2e
import test_workbench as wb
from test_web_workbench import start

chrome_page = e2e.chrome_page
client = wb.client


def test_plus_features_ui_flows_without_exceptions(client, chrome_page):
    # Seed two ready local connections so Models shows the connections list, fallback selector, and Scene Profiles.
    cid_b = connections.mutate({
        "operation": "save", "name": "Backup Local",
        "config": {"provider": "openai-chat", "api_base": "http://127.0.0.1:18082/v1",
                   "auth": "none", "model": "backup-m"},
    })["id"]
    connections.mutate({
        "operation": "save", "name": "Primary Local", "default": True,
        "config": {"provider": "openai-chat", "api_base": "http://127.0.0.1:18081/v1",
                   "auth": "none", "model": "primary-m", "fallback_connection_id": cid_b},
    })
    sid = wb.create(client)
    start(chrome_page, client, sid)

    # 1. Safety & Hooks settings tab + live command dry-run tester
    chrome_page.eval("void openSettings('hooks')")
    chrome_page.wait_for("Boolean(document.querySelector('.guardrail-test-input'))")
    chrome_page.eval("""(() => {
      const btns = [...document.querySelectorAll('dialog.settings button')];
      btns.find(b => b.textContent.includes('Enable recommended') || b.textContent.includes('一键开启推荐')).click();
    })()""")
    chrome_page.wait_for("document.querySelectorAll('dialog.settings .switch[aria-checked=true]').length >= 4")
    chrome_page.eval("""(() => {
      const inp = document.querySelector('.guardrail-test-input');
      inp.value = 'git push --force origin main';
      const btns = [...document.querySelectorAll('dialog.settings button')];
      btns.find(b => b.textContent.includes('Test command') || b.textContent.includes('测试命令')).click();
    })()""")
    chrome_page.wait_for("document.querySelector('.guardrail-verdict.blocked') !== null")

    # 2. Slash Commands settings tab + template gallery
    chrome_page.eval("document.querySelector('.settings nav button[data-tab=commands]').click()")
    chrome_page.wait_for("Boolean(document.querySelector('.workbench[data-section=commands] .section-head button'))")
    chrome_page.eval("""(() => {
      const btns = [...document.querySelectorAll('.workbench[data-section=commands] button')];
      btns.find(b => b.textContent.includes('Templates') || b.textContent.includes('模板')).click();
    })()""")
    chrome_page.wait_for("document.querySelectorAll('dialog.settings .preset-card').length >= 7")

    # 3. Models settings tab -> Fallback connection selector & Scene Profiles section
    chrome_page.eval("document.querySelector('.settings nav button[data-tab=account]').click()")
    chrome_page.wait_for("document.querySelector('dialog.settings').textContent.includes('Scene profiles') "
                         "|| document.querySelector('dialog.settings').textContent.includes('场景配置档')")
    chrome_page.eval("document.querySelector('.model-conn').click()")
    chrome_page.wait_for("Boolean(document.querySelector('select[aria-label=\"Fallback connection\"], "
                         "select[aria-label=\"备用容灾连接\"]'))")
    chrome_page.eval("document.querySelector('.settings-close').click()")
    chrome_page.wait_for("!dialog.open")

    # 4. Session Recap & Knowledge Distill modal
    chrome_page.eval(f"void window.freehandWorkbench.recap({sid!r})")
    chrome_page.wait_for("dialog.open && Boolean(dialog.querySelector('textarea.ma-task-input'))")
    chrome_page.wait_for("dialog.querySelector('textarea.ma-task-input').value.length > 20")
    chrome_page.eval("dialog.close()")
    chrome_page.wait_for("!dialog.open")

    # 5. Preview panel -> Pick element & console errors controls exist and toggle cleanly
    chrome_page.eval("window.freehandPanels.openPanel('preview')")
    chrome_page.wait_for("Boolean(document.querySelector('.preview-errors-btn'))")
    chrome_page.eval("document.querySelector('.preview-errors-btn').click()")
    chrome_page.wait_for("Boolean(document.querySelector('.preview-errors-panel:not([hidden])'))")

    assert client.hub.controller(sid).agent.meta["model_calls"] == 0
    assert not chrome_page.exceptions
