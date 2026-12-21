"""Real-browser E2E smoke test covering all new FreeHand Plus workbench panels and dialogs."""
from __future__ import annotations

import os
import shutil

from freehand import connections
from freehand.plus import gittools
import test_gittools
import test_web_e2e as e2e
import test_workbench as wb
from test_web_workbench import start

chrome_page = e2e.chrome_page
client = wb.client
pinned = test_gittools.pinned


def test_mingit_for_undo_from_dialog_to_updated_settings(pinned, client, chrome_page, monkeypatch):
    sid = wb.create(client)
    original = shutil.which

    def which(name, *args, **kwargs):
        if name != "git":
            return original(name, *args, **kwargs)
        if gittools.installed() and os.environ["PATH"].split(os.pathsep)[0] == str(gittools.bin_dir()):
            return str(gittools.bin_dir() / "git.exe")
        return None

    monkeypatch.setenv("PATH", os.environ["PATH"])
    monkeypatch.setattr(shutil, "which", which)
    monkeypatch.setattr(gittools, "_version", lambda git: "git version test")
    monkeypatch.setattr(gittools, "INSTALLER", gittools.Installer(sources=()))
    gittools.tools_dir().mkdir(parents=True)
    (gittools.tools_dir() / gittools.ARCHIVE).write_bytes(pinned)
    snaps = client.hub.controller(sid).snaps
    snaps.disabled = "undo is off for this session: git is not installed"
    snaps.missing_git = True
    page = chrome_page
    start(page, client, sid)
    page.eval("void undo()")
    page.wait_for("Boolean(document.querySelector('dialog.git-tools[open] .ink'))")
    assert not gittools.installed()
    page.eval("dialog.close()")
    page.wait_for("!dialog.open")
    page.eval("void openSettings('about')")
    page.wait_for("Boolean(dialog.querySelector('.manage-git'))")
    page.eval("dialog.querySelector('.manage-git').click()")
    page.wait_for("Boolean(document.querySelector('dialog.git-tools.stacked .ink'))")
    page.eval("document.querySelector('dialog.git-tools.stacked .ink').click()")
    page.wait_for("dialog.textContent.includes('git version test') && !document.querySelector('dialog.stacked')")
    assert gittools.installed()
    page.eval("dialog.querySelector('.manage-git').click()")
    page.wait_for("Boolean(document.querySelector('dialog.git-tools.stacked .danger'))")
    page.eval("document.querySelector('dialog.git-tools.stacked .danger').click()")
    page.wait_for("Boolean(document.querySelector('dialog.stacked:not(.git-tools) .danger'))")
    page.eval("document.querySelector('dialog.stacked .danger').click()")
    page.wait_for("!dialog.textContent.includes('git version test') && Boolean(dialog.querySelector('.manage-git'))")
    assert not gittools.installed()
    assert not page.exceptions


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


def test_slash_commands_i18n_goal_command_and_composer_hint(client, chrome_page):
    sid = wb.create(client)
    start(chrome_page, client, sid)
    chrome_page.wait_for("view.commands.some(c => c.name === 'goal')")

    # Chinese mode: composer hint includes `/ 使用命令`, slash popup shows localized descriptions with `/goal` first
    chrome_page.eval("window.freehandLanguage('zh'); hint();")
    zh_hint = chrome_page.eval("document.getElementById('hint').textContent")
    assert "/ 使用命令" in zh_hint

    zh_popup = chrome_page.eval("""(() => {
      const inp = document.getElementById('input');
      inp.focus();
      setInput('/', 1);
      suggest();
      return [...document.querySelectorAll('#popup button')].map(b => ({
        key: b.querySelector('.k')?.textContent || '',
        detail: b.querySelector('.d')?.textContent || '',
      }));
    })()""")
    assert zh_popup[0]["key"] == "/goal"
    assert "以目标为导向" in zh_popup[0]["detail"]
    zh_map = {item["key"]: item["detail"] for item in zh_popup}
    assert zh_map["/new"] == "在当前目录新建会话"
    assert zh_map["/model"] == "切换模型"
    assert zh_map["/diff"] == "查看上次消息后的文件改动"
    assert zh_map["/export"] == "将当前会话导出为网页"
    assert zh_map["/review"] == "审查当前未提交的代码改动"

    # Clicking /goal fills `/goal ` into the composer without immediately submitting
    chrome_page.eval(
        "document.querySelector('#popup button').dispatchEvent(new MouseEvent('mousedown', {bubbles:true}))"
    )
    assert chrome_page.eval("document.getElementById('input').value") == "/goal "

    # /help dialog also translates `/` and `/goal` in Chinese
    chrome_page.eval("help()")
    chrome_page.wait_for("dialog.open")
    help_text = chrome_page.eval("dialog.textContent")
    assert "使用斜杠命令" in help_text and "以目标为导向" in help_text
    chrome_page.eval("dialog.close()")
    chrome_page.wait_for("!dialog.open")

    # Switching to English flips composer hint and slash popup descriptions cleanly back to English
    chrome_page.eval("window.freehandLanguage('en'); hint();")
    en_hint = chrome_page.eval("document.getElementById('hint').textContent")
    assert "/ commands" in en_hint and "使用命令" not in en_hint

    en_popup = chrome_page.eval("""(() => {
      const inp = document.getElementById('input');
      inp.focus();
      setInput('/', 1);
      suggest();
      return [...document.querySelectorAll('#popup button')].map(b => ({
        key: b.querySelector('.k')?.textContent || '',
        detail: b.querySelector('.d')?.textContent || '',
      }));
    })()""")
    en_map = {item["key"]: item["detail"] for item in en_popup}
    assert en_map["/goal"] == "work autonomously toward a goal until verified complete"
    assert en_map["/new"] == "start a new session in this folder"
    assert en_map["/model"] == "switch the model"
    assert en_map["/diff"] == "what the files changed since your last message"
    assert en_map["/export"] == "save this session as a web page"
    assert not chrome_page.exceptions
