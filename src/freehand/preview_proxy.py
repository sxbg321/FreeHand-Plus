"""Isolated loopback dev-server proxy that injects a read-only DOM picker and error collector into HTML previews.

Runs on its own ephemeral loopback port (distinct from FreeHand's authenticated origin) so the main app's cookies,
localStorage and API bearer token are never exposed to the previewed development server.
"""
from __future__ import annotations

import gzip
from http.client import HTTPConnection, HTTPException
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import secrets
import threading
from urllib.parse import urlsplit
import zlib

from freehand.workbench import WorkbenchError, require

MAX_PROXIES = 8
MAX_BODY_BYTES = 16_000_000
HOP_BY_HOP = frozenset({
    "connection", "keep-alive", "proxy-authenticate", "proxy-authorization",
    "te", "trailers", "transfer-encoding", "upgrade",
})


def _inspector_script(token: str, parent_origin: str) -> str:
    cfg = json.dumps({"token": token, "parent": parent_origin}, ensure_ascii=True)
    return (
        "<script data-freehand-inspector>(()=>{"
        f"const C={cfg};"
        "if(window.top===window||window.__fhInspector)return;window.__fhInspector=1;"
        "const post=(d)=>{try{window.parent.postMessage({source:'freehand-preview-inspector',token:C.token,...d},"
        "C.parent);}catch{}};"
        "const txt=(v)=>{try{if(typeof v==='string')return v;if(v instanceof Error)return v.stack||v.message;"
        "return JSON.stringify(v);}catch{return String(v);}};"
        "const sendErr=(kind,message,detail='')=>post({type:'error',kind,message:String(message||'').slice(0,800),"
        "detail:String(detail||'').slice(0,1200),url:location.pathname+location.search,at:Date.now()});"
        "const origErr=console.error;console.error=function(...a){"
        "sendErr('console',a.map(txt).join(' '));return origErr.apply(this,a);};"
        "window.addEventListener('error',(e)=>{"
        "const loc=e.filename?`${e.filename}:${e.lineno}:${e.colno}`:'';"
        "sendErr('runtime',e.message||'Script error',e.error?.stack||loc);});"
        "window.addEventListener('unhandledrejection',(e)=>{"
        "sendErr('promise','Unhandled promise rejection',txt(e.reason));});"
        "const origFetch=window.fetch;if(typeof origFetch==='function'){window.fetch=async function(...a){"
        "const u=typeof a[0]==='string'?a[0]:a[0]?.url||'';"
        "try{const r=await origFetch.apply(this,a);"
        "if(!r.ok&&r.status>=400)sendErr('network',`HTTP ${r.status} ${r.statusText||''}`.trim(),u);return r;}"
        "catch(err){sendErr('network',`Fetch failed: ${err?.message||err}`,u);throw err;}};}"
        "let picking=false,box=null,tip=null;"
        "const ensureUI=()=>{if(box)return;"
        "box=document.createElement('div');box.dataset.fhInspector='1';"
        "box.style.cssText='position:fixed;pointer-events:none;z-index:2147483646;border:2px solid #2563eb;"
        "background:rgba(37,99,235,0.12);border-radius:3px;display:none;box-sizing:border-box;';"
        "tip=document.createElement('div');tip.dataset.fhInspector='1';"
        "tip.style.cssText='position:fixed;pointer-events:none;z-index:2147483647;background:#111827;color:#f9fafb;"
        "font:11px/1.35 ui-monospace,Consolas,monospace;padding:3px 7px;border-radius:4px;display:none;"
        "max-width:360px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;';"
        "document.documentElement.append(box,tip);};"
        "const hide=()=>{if(box)box.style.display='none';if(tip)tip.style.display='none';};"
        "const selOf=(el)=>{if(!el||el.nodeType!==1)return '';"
        "if(el.id)return '#'+CSS.escape(el.id);"
        "const parts=[];let cur=el;"
        "for(let d=0;cur&&cur.nodeType===1&&d<5;d++){let p=cur.tagName.toLowerCase();"
        "if(cur.id){parts.unshift('#'+CSS.escape(cur.id));break;}"
        "const cls=[...cur.classList].filter(Boolean).slice(0,2).map(c=>'.'+CSS.escape(c)).join('');"
        "p+=cls;if(cur.parentElement){const sib=[...cur.parentElement.children].filter(x=>x.tagName===cur.tagName);"
        "if(sib.length>1)p+=`:nth-of-type(${sib.indexOf(cur)+1})`;}parts.unshift(p);cur=cur.parentElement;}"
        "return parts.join(' > ');};"
        "const onMove=(e)=>{if(!picking)return;const t=e.target;"
        "if(!t||t.nodeType!==1||t.dataset?.fhInspector)return;ensureUI();"
        "const r=t.getBoundingClientRect();box.style.display='block';"
        "box.style.left=r.left+'px';box.style.top=r.top+'px';"
        "box.style.width=r.width+'px';box.style.height=r.height+'px';"
        "const cls=[...t.classList].slice(0,2).map(c=>'.'+c).join('');"
        "tip.textContent=`<${t.tagName.toLowerCase()}${t.id?'#'+t.id:''}${cls}> `"
        "+`${Math.round(r.width)}x${Math.round(r.height)}`;"
        "tip.style.display='block';tip.style.left=Math.max(4,Math.min(r.left,innerWidth-260))+'px';"
        "tip.style.top=Math.max(4,r.top>26?r.top-24:r.bottom+4)+'px';};"
        "const onClick=(e)=>{if(!picking)return;const t=e.target;"
        "if(!t||t.nodeType!==1||t.dataset?.fhInspector)return;"
        "e.preventDefault();e.stopImmediatePropagation();picking=false;hide();"
        "const r=t.getBoundingClientRect(),cs=getComputedStyle(t);"
        "const styles=['display','position','color','backgroundColor','fontSize','fontWeight','padding','margin',"
        "'gap','borderRadius'].map(k=>`${k}: ${cs[k]}`).join('; ');"
        "post({type:'picked',element:{selector:selOf(t),tag:t.tagName.toLowerCase(),id:t.id||'',"
        "classes:[...t.classList].slice(0,6),"
        "text:(t.innerText||t.textContent||'').replace(/\\s+/g,' ').trim().slice(0,160),"
        "rect:{x:Math.round(r.left),y:Math.round(r.top),w:Math.round(r.width),h:Math.round(r.height)},"
        "styles,url:location.pathname+location.search+location.hash,"
        "viewport:`${innerWidth}x${innerHeight}`}});};"
        "const onKey=(e)=>{if(picking&&e.key==='Escape'){e.preventDefault();picking=false;hide();"
        "post({type:'pick_cancelled'});}};"
        "document.addEventListener('mousemove',onMove,true);"
        "document.addEventListener('click',onClick,true);"
        "document.addEventListener('keydown',onKey,true);"
        "window.addEventListener('message',(e)=>{const d=e.data;"
        "if(e.origin!==C.parent||!d||d.source!=='freehand-preview-host'||d.token!==C.token)return;"
        "if(d.command==='pick'){picking=Boolean(d.active);if(!picking)hide();}});"
        "post({type:'ready',url:location.pathname+location.search+location.hash});"
        "})();</script>"
    )


def inject_html(body: bytes, token: str, parent_origin: str) -> bytes:
    """Inject the inspector script cleanly into an HTML document."""
    snippet = _inspector_script(token, parent_origin).encode("utf-8")
    lower = body.lower()
    idx = lower.rfind(b"</body>")
    if idx != -1:
        return body[:idx] + snippet + body[idx:]
    idx = lower.rfind(b"</head>")
    if idx != -1:
        return body[:idx] + snippet + body[idx:]
    return body + snippet


def _strip_frame_ancestors(csp: str) -> str:
    parts = [p.strip() for p in csp.split(";") if p.strip()]
    kept = [p for p in parts if not p.lower().startswith("frame-ancestors")]
    return "; ".join(kept)


def _decode_body(raw: bytes, encoding: str) -> tuple[bytes, bool]:
    enc = encoding.lower().strip()
    if not enc or enc == "identity":
        return raw, True
    try:
        if enc == "gzip":
            return gzip.decompress(raw), True
        if enc == "deflate":
            return zlib.decompress(raw), True
    except OSError:
        return raw, False
    return raw, False


class _TargetProxy:
    def __init__(self, target_host: str, target_port: int, parent_origin: str) -> None:
        self.target_host = target_host
        self.target_port = target_port
        self.parent_origin = parent_origin
        self.token = secrets.token_urlsafe(18)
        proxy = self

        class ProxyHandler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *args: object) -> None:
                pass

            def _allowed_host(self) -> bool:
                port = self.server.server_address[1]
                return self.headers.get("Host") in (f"127.0.0.1:{port}", f"localhost:{port}")

            def _handle(self) -> None:
                if not self._allowed_host():
                    self.send_response(403)
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                raw_len = int(self.headers.get("Content-Length") or "0")
                if raw_len < 0 or raw_len > MAX_BODY_BYTES:
                    self.send_response(413)
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                req_body = self.rfile.read(raw_len) if raw_len else None
                fwd_headers = {
                    k: v for k, v in self.headers.items()
                    if k.lower() not in HOP_BY_HOP and k.lower() not in ("host", "accept-encoding")
                }
                fwd_headers["Host"] = f"{proxy.target_host}:{proxy.target_port}"
                fwd_headers["Accept-Encoding"] = "identity"
                conn = HTTPConnection(proxy.target_host, proxy.target_port, timeout=15)
                try:
                    conn.request(self.command, self.path, body=req_body, headers=fwd_headers)
                    resp = conn.getresponse()
                    data = resp.read(MAX_BODY_BYTES + 1)
                    if len(data) > MAX_BODY_BYTES:
                        self.send_response(502)
                        self.send_header("Content-Length", "0")
                        self.end_headers()
                        return
                    ctype = resp.getheader("Content-Type") or ""
                    cenc = resp.getheader("Content-Encoding") or ""
                    is_html = "text/html" in ctype.lower() and self.command != "HEAD"
                    if is_html:
                        decoded, ok = _decode_body(data, cenc)
                        if ok:
                            data = inject_html(decoded, proxy.token, proxy.parent_origin)
                            cenc = ""
                    self.send_response(resp.status, resp.reason)
                    for k, v in resp.getheaders():
                        kl = k.lower()
                        if kl in HOP_BY_HOP or kl in ("content-length", "x-frame-options"):
                            continue
                        if kl == "content-encoding" and is_html and not cenc:
                            continue
                        if kl == "content-security-policy":
                            cleaned = _strip_frame_ancestors(v)
                            if cleaned:
                                self.send_header(k, cleaned)
                            continue
                        self.send_header(k, v)
                    self.send_header("Content-Length", str(len(data)))
                    self.send_header("Cache-Control", "no-store")
                    self.end_headers()
                    if self.command != "HEAD":
                        self.wfile.write(data)
                except (OSError, HTTPException):
                    msg = b"Could not reach local development server."
                    self.send_response(502)
                    self.send_header("Content-Type", "text/plain; charset=utf-8")
                    self.send_header("Content-Length", str(len(msg)))
                    self.end_headers()
                    if self.command != "HEAD":
                        self.wfile.write(msg)
                finally:
                    conn.close()

            do_GET = _handle
            do_HEAD = _handle
            do_POST = _handle
            do_PUT = _handle
            do_PATCH = _handle
            do_DELETE = _handle
            do_OPTIONS = _handle

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), ProxyHandler)
        self.httpd.daemon_threads = True
        threading.Thread(target=self.httpd.serve_forever, kwargs={"poll_interval": 0.1}, daemon=True).start()

    @property
    def port(self) -> int:
        return int(self.httpd.server_address[1])

    def close(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()


class PreviewProxies:
    """Manages isolated loopback inspector proxies for local development servers."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._proxies: dict[tuple[str, int, str], _TargetProxy] = {}

    def open_target(self, raw_url: str, *, app_origin: str, app_port: int) -> dict[str, str]:
        require(isinstance(raw_url, str) and raw_url.strip(), "Enter a local development server URL.")
        text = raw_url.strip()
        if not text.startswith(("http://", "https://")):
            text = "http://" + text
        try:
            parsed = urlsplit(text)
            port = parsed.port
        except ValueError:
            raise WorkbenchError("Invalid local development server URL.") from None
        require(parsed.scheme == "http", "Inspector mode supports local HTTP development servers.")
        require(parsed.hostname in ("127.0.0.1", "localhost") and port is not None
                and not parsed.username and not parsed.password,
                "Inspector mode only accepts loopback addresses (localhost or 127.0.0.1) with an explicit port.")
        require(port != app_port, "Use a different local development port, not Freehand's own service.")

        try:
            app_host = urlsplit(app_origin).hostname or "127.0.0.1"
        except ValueError:
            app_host = "127.0.0.1"
        proxy_host = "127.0.0.1" if app_host == "localhost" else "localhost"
        key = (parsed.hostname, int(port), app_origin)

        with self._lock:
            existing_ports = {p.port for p in self._proxies.values()}
            require(int(port) not in existing_ports, "Cannot proxy an inspector port onto itself.")
            proxy = self._proxies.get(key)
            if proxy is None:
                while len(self._proxies) >= MAX_PROXIES:
                    oldest_key = next(iter(self._proxies))
                    self._proxies.pop(oldest_key).close()
                proxy = _TargetProxy(parsed.hostname, int(port), app_origin)
                self._proxies[key] = proxy

        path = parsed.path or "/"
        query = f"?{parsed.query}" if parsed.query else ""
        frag = f"#{parsed.fragment}" if parsed.fragment else ""
        origin = f"http://{proxy_host}:{proxy.port}"
        return {
            "proxy_url": f"{origin}{path}{query}{frag}",
            "proxy_origin": origin,
            "token": proxy.token,
        }

    def close(self) -> None:
        with self._lock:
            items = list(self._proxies.values())
            self._proxies.clear()
        for proxy in items:
            try:
                proxy.close()
            except OSError:
                pass
