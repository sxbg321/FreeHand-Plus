"""Offline tests for the isolated loopback Preview Visual Inspector & Console Error proxy."""
from __future__ import annotations

import gzip
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, HTTPServer
import threading
from urllib.parse import urlsplit
import urllib.request

import pytest

from freehand.preview_proxy import PreviewProxies, inject_html
from freehand.workbench import WorkbenchError
import test_workbench as wb

client = wb.client


def test_inject_html_places_script_before_closing_body():
    out = inject_html(b"<html><body><h1>Hi</h1></body></html>", "tok123", "http://127.0.0.1:9000")
    text = out.decode("utf-8")
    assert "data-freehand-inspector" in text
    assert '"tok123"' in text
    assert text.index("data-freehand-inspector") < text.index("</body>")


def test_preview_proxy_injects_html_preserves_assets_and_enforces_boundaries():
    class DevApp(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            if self.path == "/index.html":
                raw = b"<!doctype html><html><body><button id='go'>Go</button></body></html>"
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("X-Frame-Options", "DENY")
                self.send_header("Content-Security-Policy", "default-src 'self'; frame-ancestors 'none'")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)
            elif self.path == "/gzip":
                raw = gzip.compress(b"<html><body><p>Compressed</p></body></html>")
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Encoding", "gzip")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)
            else:
                raw = b'{"ok":true}'
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

    dev = HTTPServer(("127.0.0.1", 0), DevApp)
    threading.Thread(target=dev.serve_forever, daemon=True).start()
    proxies = PreviewProxies()
    try:
        # Reject remote, non-HTTP, missing port, or FreeHand's own port
        with pytest.raises(WorkbenchError):
            proxies.open_target("https://example.com:3000", app_origin="http://127.0.0.1:9999", app_port=9999)
        with pytest.raises(WorkbenchError):
            proxies.open_target("http://127.0.0.1:9999/", app_origin="http://127.0.0.1:9999", app_port=9999)

        info = proxies.open_target(f"http://127.0.0.1:{dev.server_port}/index.html",
                                   app_origin="http://127.0.0.1:9999", app_port=9999)
        parsed = urlsplit(info["proxy_url"])
        # Distinct hostname (localhost vs 127.0.0.1) isolates cookies from FreeHand's origin
        assert parsed.hostname == "localhost"
        assert parsed.port != dev.server_port

        # Self-proxy loop rejected
        with pytest.raises(WorkbenchError):
            proxies.open_target(f"http://127.0.0.1:{parsed.port}/",
                                app_origin="http://127.0.0.1:9999", app_port=9999)

        # HTML gets injected script, X-Frame-Options stripped, frame-ancestors stripped
        with urllib.request.urlopen(info["proxy_url"], timeout=5) as resp:
            html = resp.read().decode("utf-8")
            assert "data-freehand-inspector" in html
            assert info["token"] in html
            assert resp.headers.get("X-Frame-Options") is None
            assert "frame-ancestors" not in (resp.headers.get("Content-Security-Policy") or "")

        # Gzip HTML decompressed and injected cleanly
        with urllib.request.urlopen(f"http://127.0.0.1:{parsed.port}/gzip", timeout=5) as resp:
            html = resp.read().decode("utf-8")
            assert "Compressed" in html and "data-freehand-inspector" in html

        # Non-HTML JSON passed through untouched
        with urllib.request.urlopen(f"http://127.0.0.1:{parsed.port}/api", timeout=5) as resp:
            assert resp.read() == b'{"ok":true}'

        # Foreign Host header rejected (DNS rebinding guard)
        conn = HTTPConnection("127.0.0.1", parsed.port, timeout=5)
        conn.request("GET", "/index.html", headers={"Host": "evil.example"})
        assert conn.getresponse().status == 403
        conn.close()
    finally:
        proxies.close()
        dev.shutdown()
        dev.server_close()


def test_server_preview_inspect_api_route(client):
    # Refuses FreeHand's own server port
    own_port = client.httpd.server_address[1]
    status, _ = client.request("/api/workbench/preview-inspect", {"url": f"http://127.0.0.1:{own_port}/"})
    assert status == 400

    # Grants isolated proxy URL for a different local port
    status, info = client.request("/api/workbench/preview-inspect", {"url": "http://localhost:3456/app"})
    assert status == 200
    assert info["proxy_url"].endswith("/app")
    assert info["token"]
    assert info["proxy_origin"].startswith("http://localhost:")
