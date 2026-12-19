"""Offline and browser tests for the Windows WebView2 native Snip & Annotate draft attachment."""
from __future__ import annotations

import base64
from pathlib import Path
import subprocess

from freehand import server


# Minimal valid 1x1 PNG bytes for offline attachment tests.
PNG_1X1_B64 = (
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
)


def test_capture_script_is_served_and_wired_in_index():
    assert "/capture.js" in server.STATIC
    index_html = server.STATIC["/"][0].decode("utf-8")
    assert '<script src="/capture.js"></script>' in index_html


def test_webview2_bridge_script_covers_capture_screen():
    root = Path(__file__).resolve().parents[1]
    done = subprocess.run(["node", str(root / "tests" / "webview2_bridge.js")],
                          capture_output=True, text=True, timeout=20, check=True)
    assert done.stdout.strip() == "ok"


def test_capture_js_attaches_png_to_draft_without_auto_sending():
    root = Path(__file__).resolve().parents[1]
    capture_js = (root / "src" / "freehand" / "web" / "capture.js").read_text(encoding="utf-8")
    harness = f"""
    const assert = require("node:assert/strict");
    const vm = require("node:vm");
    const attached = [];
    const toasts = [];
    const commands = [];
    let focused = false;
    const makeEl = (tag, cls) => ({{
      tag, className: cls || "", attrs: {{}}, children: [], listeners: {{}},
      append(...xs) {{ this.children.push(...xs); }},
      after(n) {{ this.next = n; }},
      setAttribute(k, v) {{ this.attrs[k] = v; }},
      addEventListener(k, fn) {{ this.listeners[k] = fn; }},
    }});
    const attachBtn = makeEl("button", "icon");
    const ctx = {{
      desktop: {{
        captureScreen: async () => ({{ name: "snip-test.png", data: "{PNG_1X1_B64}" }}),
        onCommand: (fn) => commands.push(fn),
      }},
      document: {{ documentElement: {{ lang: "zh-CN" }} }},
      MutationObserver: class {{ observe() {{}} }},
      el: makeEl,
      icon: (name) => ({{ icon: name }}),
      $: (id) => (id === "attach" ? attachBtn : null),
      guard: (fn) => fn,
      view: {{ sending: false }},
      dialog: {{ open: false }},
      input: {{ focus: () => {{ focused = true; }} }},
      toast: (msg) => toasts.push(msg),
      attach: (files) => attached.push(...files),
      File: class {{
        constructor(parts, name, opts) {{ this.parts = parts; this.name = name; this.type = opts.type; }}
      }},
      atob: (s) => Buffer.from(s, "base64").toString("binary"),
      Uint8Array,
      window: {{}},
    }};
    vm.runInNewContext({capture_js!r}, ctx);
    (async () => {{
      assert.equal(attachBtn.next.id, "capture");
      await ctx.window.freehandCapture.run();
      assert.equal(attached.length, 1);
      assert.equal(attached[0].name, "snip-test.png");
      assert.equal(attached[0].type, "image/png");
      assert.equal(focused, true);
      assert.equal(toasts.length, 1);
      // Global shortcut command attaches directly to draft as well
      commands[0]("capture", {{ name: "global-snip.png", data: "{PNG_1X1_B64}" }});
      assert.equal(attached.length, 2);
      assert.equal(attached[1].name, "global-snip.png");
      // Cancelled capture leaves draft untouched
      assert.equal(ctx.window.freehandCapture.attachCaptured({{ cancelled: true }}), false);
      assert.equal(attached.length, 2);
      console.log("CAPTURE_JS_OK");
    }})().catch((e) => {{ console.error(e); process.exit(1); }});
    """
    assert len(base64.b64decode(PNG_1X1_B64)) > 0
    done = subprocess.run(["node", "-e", harness], capture_output=True, text=True, timeout=20, check=True)
    assert done.stdout.strip() == "CAPTURE_JS_OK"
