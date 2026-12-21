"""Optional workbench pages served by the same local service as the main app."""
from __future__ import annotations

from freehand import server
import test_web_e2e as e2e
import test_workbench as wb
from test_web_workbench import start

chrome_page = e2e.chrome_page
client = wb.client


def test_plus_modules_are_served_as_javascript():
    for name in ("usage", "money", "agents", "mcp", "skills"):
        data, mime = server.STATIC[f"/plus/{name}.js"]
        assert mime.startswith("text/javascript")
        assert data == (server.WEB / "plus" / f"{name}.js").read_bytes()


def test_plus_pages_load_on_demand_and_edit_without_a_model(client, chrome_page):
    sid = wb.create(client)
    page = chrome_page
    start(page, client, sid)
    resources = "performance.getEntriesByType('resource').map(r => new URL(r.name).pathname)"
    assert not any(url.startswith("/plus/") for url in page.eval(resources))
    page.eval("void freehandWorkbench.open('agents')")
    page.wait_for("Boolean(document.querySelector('.workbench[data-section=agents] .preset-card button'))")
    page.eval("document.querySelector('.workbench[data-section=agents] .preset-card button').click()")
    page.wait_for("Boolean(document.querySelector('.ma-dispatch'))")
    page.eval("void openSettings('mcp')")
    page.wait_for("Boolean(dialog.querySelector('[data-section=mcp] .section-head button'))")
    page.eval("dialog.querySelector('[data-section=mcp] .section-head .ink').click()")
    page.wait_for("Boolean(dialog.querySelector('.kv-editor'))")
    page.eval("dialog.querySelector('nav [data-tab=skills]').click()")
    page.wait_for("Boolean(dialog.querySelector('[data-section=skills] .section-head .ink'))")
    page.eval("dialog.querySelector('[data-section=skills] .section-head .ink').click()")
    page.wait_for("Boolean(dialog.querySelector('[data-section=skills] textarea')?.getClientRects().length)")
    page.eval("dialog.querySelector('nav [data-tab=usage]').click()")
    page.wait_for("Boolean(dialog.querySelector('[data-section=usage] .usage-billing-bar'))")
    assert {f"/plus/{name}.js" for name in ("agents", "mcp", "skills", "usage", "money")} <= set(page.eval(resources))
    assert not page.exceptions
    assert client.hub.controller(sid).agent.meta["model_calls"] == 0
