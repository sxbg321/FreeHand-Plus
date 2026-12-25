"""Built-in zero-dependency Edge/Chrome CDP browser automation MCP server.

Uses the system's pre-installed Microsoft Edge or Google Chrome via Chrome DevTools
Protocol (CDP) over FreeHand's stdlib WebSocket client (`freehand.runtime.wsclient`).
Persists the running browser session in `~/.freehand/runtime/browser_cdp.json` so
separate `freehand mcp call browser ...` commands stay attached to the same browser.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import time
from typing import Any, BinaryIO
import urllib.error
import urllib.request

from freehand.plus import mcp_stdio
from freehand.runtime import auth, wsclient


class BrowserError(Exception):
    """Raised when a browser automation command cannot be completed."""


def _json_result(payload: dict[str, Any]) -> dict[str, Any]:
    return {"content": [{"type": "text", "text": json.dumps(payload, ensure_ascii=False, indent=2)}]}


def find_browser_binary() -> str:
    """Locate Microsoft Edge or Google Chrome on Windows, macOS, or Linux."""
    override = os.environ.get("FREEHAND_CHROME", "").strip()
    if override and Path(override).is_file():
        return override
    if os.name == "nt":
        candidates = [
            Path(os.environ.get("PROGRAMFILES(X86)", r"C:\Program Files (x86)"))
            / "Microsoft/Edge/Application/msedge.exe",
            Path(os.environ.get("PROGRAMFILES", r"C:\Program Files"))
            / "Microsoft/Edge/Application/msedge.exe",
            Path(os.environ.get("PROGRAMFILES", r"C:\Program Files"))
            / "Google/Chrome/Application/chrome.exe",
            Path(os.environ.get("PROGRAMFILES(X86)", r"C:\Program Files (x86)"))
            / "Google/Chrome/Application/chrome.exe",
            Path(os.environ.get("LOCALAPPDATA", "")) / "Google/Chrome/Application/chrome.exe",
        ]
        for c in candidates:
            if c.is_file():
                return str(c)
    for name in ("msedge", "google-chrome", "chromium", "chromium-browser", "chrome"):
        found = shutil.which(name)
        if found:
            return found
    return ""


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _http_json(url: str, *, method: str = "GET", timeout: float = 5.0) -> Any:
    req = urllib.request.Request(url, method=method)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read().decode("utf-8", "replace")
        return json.loads(raw) if raw.strip() else {}


def _state_path() -> Path:
    folder = auth.home() / "runtime"
    folder.mkdir(parents=True, exist_ok=True)
    return folder / "browser_cdp.json"


_SNAPSHOT_JS = r"""(() => {
  const sel = [
    'a', 'button', 'input', 'textarea', 'select',
    '[role="button"]', '[role="link"]', '[role="textbox"]', '[role="tab"]', '[contenteditable="true"]'
  ].join(',');
  const els = [];
  let idx = 0;
  for (const el of document.querySelectorAll(sel)) {
    const r = el.getBoundingClientRect();
    if (r.width < 2 || r.height < 2) continue;
    const style = getComputedStyle(el);
    if (style.visibility === 'hidden' || style.display === 'none' || Number(style.opacity) === 0) continue;
    idx += 1;
    el.setAttribute('data-fh-id', String(idx));
    const rawTxt = el.innerText || el.value || el.getAttribute('aria-label')
      || el.getAttribute('placeholder') || el.title || '';
    const text = rawTxt.replace(/\s+/g, ' ').trim().slice(0, 120);
    els.push({
      id: idx,
      tag: el.tagName.toLowerCase(),
      type: el.getAttribute('type') || '',
      role: el.getAttribute('role') || '',
      text,
      href: el.tagName === 'A' ? (el.getAttribute('href') || '').slice(0, 200) : '',
      x: Math.round(r.left + r.width / 2),
      y: Math.round(r.top + r.height / 2),
      width: Math.round(r.width),
      height: Math.round(r.height),
    });
    if (idx >= 120) break;
  }
  const bodyText = (document.body ? document.body.innerText : '').replace(/\n{3,}/g, '\n\n').trim().slice(0, 6000);
  return {
    title: document.title || '',
    url: location.href || '',
    viewport: { width: window.innerWidth, height: window.innerHeight, scrollY: Math.round(window.scrollY) },
    text: bodyText,
    elements: els,
  };
})()"""


class CdpSession:
    """Thin synchronous Chrome DevTools Protocol client over wsclient.WebSocket."""

    def __init__(self, ws_url: str, timeout: float = 20.0) -> None:
        self.ws = wsclient.WebSocket(ws_url, headers={}, timeout=timeout)
        self._id = 0

    def __enter__(self) -> "CdpSession":
        return self

    def __exit__(self, *exc: Any) -> None:
        try:
            self.ws.close()
        except Exception:
            pass

    def send(self, method: str, params: dict[str, Any] | None = None, timeout: float = 20.0) -> dict[str, Any]:
        self._id += 1
        wanted = self._id
        self.ws.send_json({"id": wanted, "method": method, **({"params": params} if params else {})})
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            self.ws.sock.settimeout(max(0.5, deadline - time.monotonic()))
            try:
                msg = self.ws.recv_json()
            except (TimeoutError, socket.timeout):
                break
            if not isinstance(msg, dict):
                continue
            if msg.get("id") == wanted:
                if "error" in msg:
                    err = msg["error"]
                    raise BrowserError(f"CDP {method} failed: {err.get('message', err)}")
                return dict(msg.get("result") or {})
        raise BrowserError(f"CDP {method} timed out after {timeout:g}s.")

    def eval_js(self, expr: str, *, await_promise: bool = True, timeout: float = 20.0) -> Any:
        res = self.send(
            "Runtime.evaluate",
            {
                "expression": expr,
                "returnByValue": True,
                "awaitPromise": await_promise,
                "userGesture": True,
            },
            timeout=timeout,
        )
        if "exceptionDetails" in res:
            details = res["exceptionDetails"]
            text = (details.get("exception") or {}).get("description") or details.get("text") or "JS error"
            raise BrowserError(f"JavaScript error: {text}")
        return (res.get("result") or {}).get("value")


class BrowserBackend:
    """Manages a persistent Edge/Chrome CDP browser instance."""

    def _load_state(self) -> dict[str, Any]:
        p = _state_path()
        if not p.is_file():
            return {}
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    def _save_state(self, state: dict[str, Any]) -> None:
        _state_path().write_text(json.dumps(state, indent=2), encoding="utf-8")

    def _list_pages(self, port: int) -> list[dict[str, Any]]:
        raw = _http_json(f"http://127.0.0.1:{port}/json/list", timeout=3.0)
        if not isinstance(raw, list):
            return []
        return [t for t in raw if isinstance(t, dict) and t.get("type") == "page" and t.get("webSocketDebuggerUrl")]

    def _is_alive(self, port: int) -> bool:
        try:
            _http_json(f"http://127.0.0.1:{port}/json/version", timeout=1.5)
            return True
        except (OSError, urllib.error.URLError, ValueError):
            return False

    def ensure_open(
        self, *, url: str = "", visible: bool = True, width: int = 1280, height: int = 860,
    ) -> dict[str, Any]:
        state = self._load_state()
        port = int(state.get("port") or 0)
        reused = bool(port and self._is_alive(port))
        if not reused:
            binary = find_browser_binary()
            if not binary:
                raise BrowserError(
                    "Could not find Microsoft Edge or Google Chrome. Install Edge/Chrome or set FREEHAND_CHROME."
                )
            port = _free_port()
            profile = auth.home() / "runtime" / "browser-profile"
            profile.mkdir(parents=True, exist_ok=True)
            argv = [
                binary,
                f"--remote-debugging-port={port}",
                f"--user-data-dir={profile}",
                f"--window-size={width},{height}",
                "--no-first-run",
                "--no-default-browser-check",
                "--disable-features=TranslateUI",
            ]
            if not visible:
                argv.append("--headless=new")
            argv.append(url or "about:blank")
            kwargs: dict[str, Any] = {
                "stdin": subprocess.DEVNULL,
                "stdout": subprocess.DEVNULL,
                "stderr": subprocess.DEVNULL,
            }
            if os.name == "nt":
                kwargs["creationflags"] = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
            else:
                kwargs["start_new_session"] = True
            proc = subprocess.Popen(argv, **kwargs)
            deadline = time.monotonic() + 15.0
            while time.monotonic() < deadline:
                if self._is_alive(port):
                    break
                time.sleep(0.15)
            else:
                raise BrowserError(f"Browser started ({binary}) but CDP port {port} did not become ready.")
            state = {"port": port, "pid": proc.pid, "binary": binary, "visible": visible, "active_target": ""}
            self._save_state(state)

        pages = self._list_pages(port)
        if not pages:
            created = _http_json(f"http://127.0.0.1:{port}/json/new?about:blank", method="PUT", timeout=5.0)
            pages = [created] if isinstance(created, dict) else self._list_pages(port)
        target = self._pick_target(state, pages)
        state["active_target"] = target["id"]
        self._save_state(state)
        if reused and url:
            self.navigate(url=url)
        return {
            "ok": True,
            "reused": reused,
            "port": port,
            "binary": state.get("binary", ""),
            "target_id": target["id"],
            "url": target.get("url", ""),
            "title": target.get("title", ""),
        }

    def _pick_target(self, state: dict[str, Any], pages: list[dict[str, Any]]) -> dict[str, Any]:
        active = str(state.get("active_target") or "")
        for p in pages:
            if p.get("id") == active:
                return p
        return pages[0]

    def _active_ws(self) -> tuple[dict[str, Any], dict[str, Any]]:
        state = self._load_state()
        port = int(state.get("port") or 0)
        if not port or not self._is_alive(port):
            self.ensure_open()
            state = self._load_state()
            port = int(state["port"])
        pages = self._list_pages(port)
        if not pages:
            raise BrowserError("No open browser tab is available. Call browser_open first.")
        target = self._pick_target(state, pages)
        state["active_target"] = target["id"]
        self._save_state(state)
        return state, target

    def navigate(self, *, url: str = "", action: str = "goto", wait_seconds: float = 1.0) -> dict[str, Any]:
        _, target = self._active_ws()
        with CdpSession(target["webSocketDebuggerUrl"]) as cdp:
            cdp.send("Page.enable")
            if action == "back":
                cdp.eval_js("history.back(); true")
            elif action == "forward":
                cdp.eval_js("history.forward(); true")
            elif action == "reload":
                cdp.send("Page.reload", {"ignoreCache": False})
            else:
                if not url:
                    raise BrowserError("url is required when action='goto'.")
                cdp.send("Page.navigate", {"url": url})
            deadline = time.monotonic() + max(0.5, min(wait_seconds + 8.0, 20.0))
            while time.monotonic() < deadline:
                try:
                    ready = cdp.eval_js("document.readyState", await_promise=False, timeout=4.0)
                    if ready in ("interactive", "complete"):
                        break
                except BrowserError:
                    pass
                time.sleep(0.15)
            if wait_seconds > 0:
                time.sleep(min(wait_seconds, 5.0))
            info = cdp.eval_js("({ title: document.title || '', url: location.href || '' })")
        return {"ok": True, "action": action, **(info if isinstance(info, dict) else {})}

    def snapshot(self) -> dict[str, Any]:
        _, target = self._active_ws()
        with CdpSession(target["webSocketDebuggerUrl"]) as cdp:
            snap = cdp.eval_js(_SNAPSHOT_JS)
        return snap if isinstance(snap, dict) else {"title": "", "url": "", "text": "", "elements": []}

    def click(self, *, element_id: int | None = None, selector: str = "", text: str = "") -> dict[str, Any]:
        _, target = self._active_ws()
        payload = json.dumps({"id": element_id, "selector": selector, "text": text})
        js = f"""(() => {{
          const q = {payload};
          let el = null;
          if (q.id !== null) el = document.querySelector(`[data-fh-id="${{q.id}}"]`);
          else if (q.selector) el = document.querySelector(q.selector);
          else if (q.text) {{
            const low = q.text.toLowerCase();
            for (const c of document.querySelectorAll('a,button,[role="button"],[role="link"],input,label,span,div')) {{
              const t = (c.innerText || c.value || c.getAttribute('aria-label') || '').trim().toLowerCase();
              if (t && t.includes(low)) {{ el = c; break; }}
            }}
          }}
          if (!el) return {{ ok: false, error: 'Element not found' }};
          el.scrollIntoView({{ block: 'center', inline: 'center' }});
          if (typeof el.focus === 'function') el.focus();
          el.click();
          const label = (el.innerText || el.value || '').trim().slice(0, 120);
          return {{ ok: true, tag: el.tagName.toLowerCase(), text: label, url: location.href }};
        }})()"""
        with CdpSession(target["webSocketDebuggerUrl"]) as cdp:
            res = cdp.eval_js(js)
        if not isinstance(res, dict) or not res.get("ok"):
            raise BrowserError(str((res or {}).get("error") or "Element not found."))
        return res

    def type_text(
        self,
        *,
        text: str,
        element_id: int | None = None,
        selector: str = "",
        clear: bool = True,
        submit: bool = False,
    ) -> dict[str, Any]:
        _, target = self._active_ws()
        payload = json.dumps({
            "id": element_id, "selector": selector, "text": text, "clear": clear, "submit": submit,
        })
        js = f"""(() => {{
          const q = {payload};
          let el = q.id !== null ? document.querySelector(`[data-fh-id="${{q.id}}"]`)
                   : (q.selector ? document.querySelector(q.selector) : document.activeElement);
          if (!el) return {{ ok: false, error: 'Input element not found' }};
          el.scrollIntoView({{ block: 'center' }});
          el.focus();
          if (el.isContentEditable) {{
            el.textContent = q.clear ? q.text : ((el.textContent || '') + q.text);
          }} else {{
            const nextVal = q.clear ? q.text : ((el.value || '') + q.text);
            const proto = Object.getPrototypeOf(el);
            const desc = Object.getOwnPropertyDescriptor(proto, 'value');
            if (desc && desc.set) desc.set.call(el, nextVal);
            else el.value = nextVal;
          }}
          el.dispatchEvent(new Event('input', {{ bubbles: true }}));
          el.dispatchEvent(new Event('change', {{ bubbles: true }}));
          if (q.submit) {{
            const ev = {{ key: 'Enter', code: 'Enter', keyCode: 13, bubbles: true }};
            el.dispatchEvent(new KeyboardEvent('keydown', ev));
            el.dispatchEvent(new KeyboardEvent('keyup', ev));
            if (el.form && typeof el.form.requestSubmit === 'function') el.form.requestSubmit();
          }}
          return {{ ok: true, tag: el.tagName.toLowerCase(), length: q.text.length, submitted: q.submit }};
        }})()"""
        with CdpSession(target["webSocketDebuggerUrl"]) as cdp:
            res = cdp.eval_js(js)
        if not isinstance(res, dict) or not res.get("ok"):
            raise BrowserError(str((res or {}).get("error") or "Input element not found."))
        return res

    def scroll(self, *, delta_y: int = 600, to: str = "", selector: str = "") -> dict[str, Any]:
        _, target = self._active_ws()
        payload = json.dumps({"delta_y": delta_y, "to": to, "selector": selector})
        js = f"""(() => {{
          const q = {payload};
          if (q.selector) {{
            const el = document.querySelector(q.selector);
            if (!el) return {{ ok: false, error: 'Selector not found' }};
            el.scrollIntoView({{ block: 'center' }});
          }} else if (q.to === 'top') window.scrollTo(0, 0);
          else if (q.to === 'bottom') window.scrollTo(0, document.documentElement.scrollHeight);
          else window.scrollBy(0, q.delta_y);
          const sh = document.documentElement.scrollHeight;
          return {{ ok: true, scrollY: Math.round(window.scrollY), scrollHeight: sh }};
        }})()"""
        with CdpSession(target["webSocketDebuggerUrl"]) as cdp:
            res = cdp.eval_js(js)
        if not isinstance(res, dict) or not res.get("ok"):
            raise BrowserError(str((res or {}).get("error") or "Scroll failed."))
        return res

    def screenshot(self, *, full_page: bool = False) -> tuple[str, dict[str, Any]]:
        _, target = self._active_ws()
        with CdpSession(target["webSocketDebuggerUrl"]) as cdp:
            cdp.send("Page.enable")
            params: dict[str, Any] = {"format": "png"}
            if full_page:
                params["captureBeyondViewport"] = True
            shot = cdp.send("Page.captureScreenshot", params)
            info = cdp.eval_js("({ title: document.title || '', url: location.href || '' })")
        data_b64 = str(shot.get("data") or "")
        if not data_b64:
            raise BrowserError("Browser returned an empty screenshot.")
        return data_b64, {"full_page": full_page, **(info if isinstance(info, dict) else {})}

    def eval_js(self, expression: str) -> Any:
        _, target = self._active_ws()
        with CdpSession(target["webSocketDebuggerUrl"]) as cdp:
            return cdp.eval_js(expression)

    def tabs(self, *, action: str = "list", target_id: str = "", url: str = "") -> dict[str, Any]:
        state, active = self._active_ws()
        port = int(state["port"])
        if action == "new":
            dest = url or "about:blank"
            created = _http_json(f"http://127.0.0.1:{port}/json/new?{dest}", method="PUT", timeout=5.0)
            if isinstance(created, dict) and created.get("id"):
                state["active_target"] = created["id"]
                self._save_state(state)
                return {"ok": True, "action": "new", "target_id": created["id"], "url": created.get("url", dest)}
            raise BrowserError("Failed to open a new browser tab.")
        if action == "switch":
            if not target_id:
                raise BrowserError("target_id is required to switch tabs.")
            pages = self._list_pages(port)
            found = next((p for p in pages if p.get("id") == target_id), None)
            if not found:
                raise BrowserError(f"Tab {target_id!r} not found.")
            _http_json(f"http://127.0.0.1:{port}/json/activate/{target_id}", timeout=3.0)
            state["active_target"] = target_id
            self._save_state(state)
            return {"ok": True, "action": "switch", "target_id": target_id, "title": found.get("title", "")}
        if action == "close":
            tid = target_id or active["id"]
            _http_json(f"http://127.0.0.1:{port}/json/close/{tid}", timeout=3.0)
            return {"ok": True, "action": "close", "target_id": tid}
        pages = self._list_pages(port)
        return {
            "active_target": state.get("active_target", ""),
            "tabs": [
                {"target_id": p["id"], "title": p.get("title", ""), "url": p.get("url", "")}
                for p in pages
            ],
        }

    def close(self) -> dict[str, Any]:
        state = self._load_state()
        port = int(state.get("port") or 0)
        pid = int(state.get("pid") or 0)
        if port and self._is_alive(port):
            try:
                ver = _http_json(f"http://127.0.0.1:{port}/json/version", timeout=2.0)
                ws_url = ver.get("webSocketDebuggerUrl")
                if ws_url:
                    with CdpSession(ws_url, timeout=3.0) as cdp:
                        cdp.send("Browser.close")
            except Exception:
                pass
        if pid and os.name == "nt":
            subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"],
                           stdin=subprocess.DEVNULL, capture_output=True, timeout=5)
        try:
            _state_path().unlink(missing_ok=True)
        except OSError:
            pass
        return {"ok": True, "closed": True}


class MockBrowserBackend(BrowserBackend):
    """In-memory mock browser backend for deterministic offline tests."""

    def __init__(self) -> None:
        self.url = "about:blank"
        self.title = "Mock Browser"
        self.inputs: dict[str, str] = {}
        self.scroll_y = 0
        self.tabs_list = [{"target_id": "tab-1", "title": "Mock Home", "url": "https://example.test"}]
        self.active = "tab-1"
        self.is_open = False

    def ensure_open(
        self, *, url: str = "", visible: bool = True, width: int = 1280, height: int = 860,
    ) -> dict[str, Any]:
        self.is_open = True
        if url:
            self.url = url
            self.title = f"Page: {url}"
        return {"ok": True, "reused": False, "port": 9222, "binary": "mock-edge", "target_id": self.active,
                "url": self.url, "title": self.title}

    def navigate(self, *, url: str = "", action: str = "goto", wait_seconds: float = 1.0) -> dict[str, Any]:
        if action == "goto":
            if not url:
                raise BrowserError("url is required when action='goto'.")
            self.url = url
            self.title = f"Loaded: {url}"
        return {"ok": True, "action": action, "url": self.url, "title": self.title}

    def snapshot(self) -> dict[str, Any]:
        return {
            "title": self.title,
            "url": self.url,
            "viewport": {"width": 1280, "height": 860, "scrollY": self.scroll_y},
            "text": "Welcome to Mock Browser",
            "elements": [
                {"id": 1, "tag": "input", "type": "text", "role": "textbox", "text": "Search",
                 "href": "", "x": 300, "y": 100, "width": 240, "height": 34},
                {"id": 2, "tag": "button", "type": "submit", "role": "button", "text": "Go",
                 "href": "", "x": 580, "y": 100, "width": 80, "height": 34},
            ],
        }

    def click(self, *, element_id: int | None = None, selector: str = "", text: str = "") -> dict[str, Any]:
        if element_id == 999 or selector == "#missing":
            raise BrowserError("Element not found")
        return {"ok": True, "tag": "button", "text": text or "Go", "url": self.url}

    def type_text(
        self, *, text: str, element_id: int | None = None, selector: str = "",
        clear: bool = True, submit: bool = False,
    ) -> dict[str, Any]:
        key = str(element_id if element_id is not None else selector or "active")
        self.inputs[key] = text if clear else (self.inputs.get(key, "") + text)
        return {"ok": True, "tag": "input", "length": len(text), "submitted": submit}

    def scroll(self, *, delta_y: int = 600, to: str = "", selector: str = "") -> dict[str, Any]:
        self.scroll_y = 0 if to == "top" else (2000 if to == "bottom" else max(0, self.scroll_y + delta_y))
        return {"ok": True, "scrollY": self.scroll_y, "scrollHeight": 2000}

    def screenshot(self, *, full_page: bool = False) -> tuple[str, dict[str, Any]]:
        import base64
        import io
        from PIL import Image
        buf = io.BytesIO()
        Image.new("RGB", (320, 200), (24, 34, 48)).save(buf, format="PNG")
        b64 = base64.b64encode(buf.getvalue()).decode("ascii")
        return b64, {"full_page": full_page, "url": self.url, "title": self.title}

    def eval_js(self, expression: str) -> Any:
        return {"evaluated": expression}

    def tabs(self, *, action: str = "list", target_id: str = "", url: str = "") -> dict[str, Any]:
        if action == "new":
            tid = f"tab-{len(self.tabs_list) + 1}"
            self.tabs_list.append({"target_id": tid, "title": "New Tab", "url": url or "about:blank"})
            self.active = tid
            return {"ok": True, "action": "new", "target_id": tid, "url": url or "about:blank"}
        if action == "switch":
            self.active = target_id
            return {"ok": True, "action": "switch", "target_id": target_id}
        if action == "close":
            self.tabs_list = [t for t in self.tabs_list if t["target_id"] != (target_id or self.active)]
            return {"ok": True, "action": "close", "target_id": target_id or self.active}
        return {"active_target": self.active, "tabs": list(self.tabs_list)}

    def close(self) -> dict[str, Any]:
        self.is_open = False
        return {"ok": True, "closed": True}


class BrowserController:
    def __init__(self, backend: BrowserBackend | None = None) -> None:
        if backend is None:
            use_mock = os.environ.get("FREEHAND_BROWSER_BACKEND", "").strip().lower() == "mock"
            backend = MockBrowserBackend() if use_mock else BrowserBackend()
        self.backend = backend

    def call_tool(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        args = arguments if isinstance(arguments, dict) else {}
        if name == "browser_open":
            return _json_result(self.backend.ensure_open(
                url=str(args.get("url") or "").strip(),
                visible=bool(args.get("visible", True)),
                width=int(args.get("width", 1280)),
                height=int(args.get("height", 860)),
            ))
        if name == "browser_navigate":
            return _json_result(self.backend.navigate(
                url=str(args.get("url") or "").strip(),
                action=str(args.get("action") or "goto").strip().lower(),
                wait_seconds=float(args.get("wait_seconds", 0.8)),
            ))
        if name == "browser_snapshot":
            return _json_result(self.backend.snapshot())
        if name == "browser_click":
            eid = int(args["id"]) if args.get("id") is not None else None
            sel = str(args.get("selector") or "").strip()
            txt = str(args.get("text") or "").strip()
            if eid is None and not sel and not txt:
                raise BrowserError("Provide one of: id, selector, or text.")
            return _json_result(self.backend.click(element_id=eid, selector=sel, text=txt))
        if name == "browser_type":
            txt = args.get("text")
            if not isinstance(txt, str):
                raise BrowserError("text must be a string.")
            eid = int(args["id"]) if args.get("id") is not None else None
            sel = str(args.get("selector") or "").strip()
            return _json_result(self.backend.type_text(
                text=txt,
                element_id=eid,
                selector=sel,
                clear=bool(args.get("clear", True)),
                submit=bool(args.get("submit", False)),
            ))
        if name == "browser_scroll":
            return _json_result(self.backend.scroll(
                delta_y=int(args.get("delta_y", 600)),
                to=str(args.get("to") or "").strip().lower(),
                selector=str(args.get("selector") or "").strip(),
            ))
        if name == "browser_screenshot":
            b64, meta = self.backend.screenshot(full_page=bool(args.get("full_page", False)))
            return {
                "content": [
                    {"type": "image", "data": b64, "mimeType": "image/png"},
                    {"type": "text", "text": json.dumps(meta, ensure_ascii=False, indent=2)},
                ]
            }
        if name == "browser_eval":
            expr = str(args.get("expression") or "").strip()
            if not expr:
                raise BrowserError("expression must be a non-empty JavaScript string.")
            return _json_result({"ok": True, "value": self.backend.eval_js(expr)})
        if name == "browser_tabs":
            return _json_result(self.backend.tabs(
                action=str(args.get("action") or "list").strip().lower(),
                target_id=str(args.get("target_id") or "").strip(),
                url=str(args.get("url") or "").strip(),
            ))
        if name == "browser_close":
            return _json_result(self.backend.close())
        raise KeyError(name)


TOOL_DEFINITIONS: list[dict[str, Any]] = [
    {
        "name": "browser_open",
        "description": "Launch or reuse Microsoft Edge / Google Chrome with CDP debugging and optionally open a URL.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "url": {"type": "string", "description": "Optional URL to open immediately."},
                "visible": {"type": "boolean", "description": "Show visible browser window (default true)."},
                "width": {"type": "integer"},
                "height": {"type": "integer"},
            },
        },
    },
    {
        "name": "browser_navigate",
        "description": "Navigate the active tab to a URL, or go back, forward, or reload.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "url": {"type": "string"},
                "action": {"type": "string", "enum": ["goto", "back", "forward", "reload"]},
                "wait_seconds": {"type": "number"},
            },
        },
    },
    {
        "name": "browser_snapshot",
        "description": (
            "Extract page title, URL, visible text, and numbered interactive elements "
            "(#1, #2, ...) for clicking/typing."
        ),
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "browser_click",
        "description": "Click an element on the page by snapshot id, CSS selector, or visible text.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "id": {"type": "integer", "description": "Element id returned by browser_snapshot."},
                "selector": {"type": "string", "description": "CSS selector."},
                "text": {"type": "string", "description": "Visible text substring."},
            },
        },
    },
    {
        "name": "browser_type",
        "description": "Fill or type text into an input/textarea by snapshot id or CSS selector.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "text": {"type": "string"},
                "id": {"type": "integer"},
                "selector": {"type": "string"},
                "clear": {"type": "boolean", "description": "Replace existing value (default true)."},
                "submit": {"type": "boolean", "description": "Press Enter / submit form after typing."},
            },
            "required": ["text"],
        },
    },
    {
        "name": "browser_scroll",
        "description": "Scroll the page vertically by delta_y, jump to top/bottom, or scroll a selector into view.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "delta_y": {"type": "integer"},
                "to": {"type": "string", "enum": ["top", "bottom"]},
                "selector": {"type": "string"},
            },
        },
    },
    {
        "name": "browser_screenshot",
        "description": "Capture a PNG screenshot of the browser viewport or full page.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "full_page": {"type": "boolean", "description": "Capture full scrollable page."},
            },
        },
    },
    {
        "name": "browser_eval",
        "description": "Evaluate a JavaScript expression in the active page and return its JSON value.",
        "inputSchema": {
            "type": "object",
            "properties": {"expression": {"type": "string"}},
            "required": ["expression"],
        },
    },
    {
        "name": "browser_tabs",
        "description": "List open tabs, open a new tab, switch active tab, or close a tab.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": ["list", "new", "switch", "close"]},
                "target_id": {"type": "string"},
                "url": {"type": "string"},
            },
        },
    },
    {
        "name": "browser_close",
        "description": "Close the managed browser instance cleanly.",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
]


def serve(stdin: BinaryIO | None = None, stdout: BinaryIO | None = None) -> int:
    ctrl = BrowserController()
    return mcp_stdio.serve(
        server_name="freehand-browser",
        tools=TOOL_DEFINITIONS,
        call_tool=ctrl.call_tool,
        error_types=(BrowserError, ValueError),
        stdin=stdin,
        stdout=stdout,
    )


def main() -> int:
    return serve()


if __name__ == "__main__":
    raise SystemExit(main())
