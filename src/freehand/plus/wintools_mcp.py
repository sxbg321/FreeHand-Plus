"""Built-in zero-dependency Windows productivity & system tools MCP server.

Provides native web fetching (HTML -> Markdown, replacing uvx fetch), file downloads,
fast Windows file search (with Everything es.exe acceleration when installed),
shortcut inspection/creation, redacted environment inspection, safe ZIP management,
and Windows Explorer reveal.
"""
from __future__ import annotations

import fnmatch
import hashlib
from html.parser import HTMLParser
import ipaddress
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
from typing import Any, BinaryIO
import urllib.error
import urllib.parse
import urllib.request
import zipfile

from freehand.plus import mcp_stdio
from freehand.runtime import auth

_SECRET_KEY_RE = re.compile(r"(KEY|TOKEN|SECRET|PASSWORD|PASSWD|AUTH|COOKIE|CREDENTIAL)", re.I)


class WinToolsError(Exception):
    """Raised when a Windows utility tool cannot complete."""


def _json_result(payload: dict[str, Any]) -> dict[str, Any]:
    return {"content": [{"type": "text", "text": json.dumps(payload, ensure_ascii=False, indent=2)}]}


def _validate_url(url: str, *, allow_local: bool = False) -> str:
    parsed = urllib.parse.urlsplit(str(url or "").strip())
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise WinToolsError("URL must be a valid http:// or https:// address.")
    host = parsed.hostname.lower()
    if not allow_local:
        if host in ("localhost", "127.0.0.1", "::1"):
            raise WinToolsError("Localhost URLs require allow_local=true.")
        try:
            ip = ipaddress.ip_address(host)
        except ValueError:
            ip = None
        if ip is not None and (ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved):
            raise WinToolsError("Private/internal IP addresses require allow_local=true.")
    return parsed.geturl()


class _HtmlToMarkdown(HTMLParser):
    """Lightweight stdlib HTML-to-Markdown extractor skipping scripts/styles/nav chrome."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._skip = 0
        self._in_title = False
        self.title = ""
        self._parts: list[str] = []
        self._link_href = ""

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        t = tag.lower()
        if t in ("script", "style", "noscript", "svg"):
            self._skip += 1
            return
        if self._skip:
            return
        if t == "title":
            self._in_title = True
        elif t in ("h1", "h2", "h3", "h4"):
            self._parts.append(f"\n\n{'#' * int(t[1])} ")
        elif t in ("p", "div", "section", "article", "tr", "br"):
            self._parts.append("\n")
        elif t == "li":
            self._parts.append("\n- ")
        elif t == "pre":
            self._parts.append("\n```\n")
        elif t == "code":
            self._parts.append("`")
        elif t == "a":
            self._link_href = dict(attrs).get("href") or ""

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t in ("script", "style", "noscript", "svg"):
            self._skip = max(0, self._skip - 1)
            return
        if self._skip:
            return
        if t == "title":
            self._in_title = False
        elif t == "pre":
            self._parts.append("\n```\n")
        elif t == "code":
            self._parts.append("`")
        elif t == "a" and self._link_href:
            if self._link_href.startswith(("http://", "https://")):
                self._parts.append(f" ({self._link_href})")
            self._link_href = ""

    def handle_data(self, data: str) -> None:
        if self._skip:
            return
        if self._in_title:
            self.title += data
            return
        cleaned = re.sub(r"[ \t\r]+", " ", data)
        if cleaned.strip():
            self._parts.append(cleaned)

    def markdown(self) -> str:
        raw = "".join(self._parts)
        return re.sub(r"\n{3,}", "\n\n", raw).strip()


def web_fetch(url: str, *, max_chars: int = 30_000, allow_local: bool = False, timeout: float = 20.0) -> dict[str, Any]:
    clean = _validate_url(url, allow_local=allow_local)
    req = urllib.request.Request(clean, headers={
        "User-Agent": auth.USER_AGENT,
        "Accept": "text/html,application/xhtml+xml,text/markdown,text/plain,application/json;q=0.9,*/*;q=0.8",
    })
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            ctype = resp.headers.get("Content-Type") or ""
            status = getattr(resp, "status", 200)
            final_url = resp.geturl()
            raw = resp.read(2_000_000)
    except urllib.error.HTTPError as exc:
        raise WinToolsError(f"HTTP {exc.code} fetching {clean}") from None
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise WinToolsError(f"Could not fetch {clean}: {exc}") from None

    text = raw.decode("utf-8", errors="replace")
    title = ""
    if "html" in ctype.lower() or "<html" in text[:400].lower():
        parser = _HtmlToMarkdown()
        parser.feed(text)
        title = " ".join(parser.title.split())
        content = parser.markdown()
    else:
        content = text.strip()
    return {
        "url": final_url,
        "status": status,
        "content_type": ctype,
        "title": title,
        "length": len(content),
        "truncated": len(content) > max_chars,
        "content": content[:max_chars],
    }


def web_download(
    url: str,
    save_path: Path,
    *,
    max_mb: int = 50,
    allow_local: bool = False,
    timeout: float = 60.0,
) -> dict[str, Any]:
    clean = _validate_url(url, allow_local=allow_local)
    limit = max(1, min(max_mb, 200)) * 1024 * 1024
    req = urllib.request.Request(clean, headers={"User-Agent": auth.USER_AGENT})
    save_path.parent.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha256()
    total = 0
    tmp = save_path.with_suffix(save_path.suffix + ".part")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp, tmp.open("wb") as out:
            while True:
                chunk = resp.read(65_536)
                if not chunk:
                    break
                total += len(chunk)
                if total > limit:
                    raise WinToolsError(f"Download exceeded the {max_mb} MB limit.")
                out.write(chunk)
                digest.update(chunk)
        os.replace(tmp, save_path)
    except Exception:
        tmp.unlink(missing_ok=True)
        raise
    return {
        "ok": True,
        "url": clean,
        "path": str(save_path.resolve()),
        "bytes": total,
        "sha256": digest.hexdigest(),
    }


def file_search(
    pattern: str,
    *,
    directory: str = ".",
    extension: str = "",
    limit: int = 50,
    use_everything: bool = True,
) -> dict[str, Any]:
    pat = str(pattern or "*").strip() or "*"
    ext = str(extension or "").strip().lower()
    if ext and not ext.startswith("."):
        ext = "." + ext
    cap = max(1, min(limit, 200))

    # Prefer Voidtools Everything CLI (`es.exe`) on Windows when installed for millisecond global search.
    es = shutil.which("es.exe") if (os.name == "nt" and use_everything) else None
    if es:
        query_parts = []
        if directory and directory != ".":
            query_parts.extend(["-path", str(Path(directory).expanduser().resolve())])
        query_parts.extend(["-n", str(cap), pat])
        if ext:
            query_parts.append(f"ext:{ext.lstrip('.')}")
        proc = subprocess.run([es, *query_parts], stdin=subprocess.DEVNULL, capture_output=True,
                              text=True, encoding="utf-8", errors="replace", timeout=10)
        if proc.returncode == 0:
            found = [line.strip() for line in proc.stdout.splitlines() if line.strip()]
            return {"engine": "everything", "count": len(found), "files": found[:cap]}

    root = Path(directory or ".").expanduser()
    if not root.is_dir():
        raise WinToolsError(f"Directory not found: {root}")
    skip = {".git", "node_modules", "__pycache__", ".venv", "venv", "$RECYCLE.BIN"}
    low_pat = pat.lower()
    wildcard = any(c in low_pat for c in "*?[]")
    matches: list[dict[str, Any]] = []
    for cur, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d not in skip]
        for fname in files:
            low = fname.lower()
            if ext and not low.endswith(ext):
                continue
            if wildcard:
                if not fnmatch.fnmatch(low, low_pat):
                    continue
            elif low_pat not in low:
                continue
            p = Path(cur) / fname
            try:
                st = p.stat()
                matches.append({"path": str(p.resolve()), "bytes": st.st_size, "mtime": round(st.st_mtime, 1)})
            except OSError:
                matches.append({"path": str(p), "bytes": 0, "mtime": 0})
            if len(matches) >= cap:
                return {"engine": "walk", "count": len(matches), "truncated": True, "files": matches}
    return {"engine": "walk", "count": len(matches), "truncated": False, "files": matches}


def env_inspect(filter_text: str = "", include_path: bool = True) -> dict[str, Any]:
    needle = filter_text.strip().lower()
    variables: dict[str, str] = {}
    for k, v in sorted(os.environ.items()):
        if needle and needle not in k.lower():
            continue
        variables[k] = "<REDACTED>" if _SECRET_KEY_RE.search(k) else v
    out: dict[str, Any] = {"count": len(variables), "variables": variables}
    if include_path:
        entries = [p for p in os.environ.get("PATH", "").split(os.pathsep) if p]
        out["path_entries"] = [{"path": p, "exists": Path(p).is_dir()} for p in entries]
    return out


def archive_manage(
    *,
    action: str,
    archive_path: Path,
    target_dir: Path | None = None,
    sources: list[str] | None = None,
) -> dict[str, Any]:
    act = action.strip().lower()
    if act == "list":
        if not archive_path.is_file():
            raise WinToolsError(f"Archive not found: {archive_path}")
        with zipfile.ZipFile(archive_path) as zf:
            entries = [
                {"name": info.filename, "size": info.file_size, "compressed": info.compress_size}
                for info in zf.infolist()[:500]
            ]
            return {"path": str(archive_path.resolve()), "total": len(zf.infolist()), "entries": entries}
    if act == "extract":
        if not archive_path.is_file():
            raise WinToolsError(f"Archive not found: {archive_path}")
        dest = (target_dir or archive_path.with_suffix("")).expanduser().resolve()
        dest.mkdir(parents=True, exist_ok=True)
        extracted = 0
        with zipfile.ZipFile(archive_path) as zf:
            for info in zf.infolist():
                out_path = (dest / info.filename).resolve()
                if not out_path.is_relative_to(dest):
                    raise WinToolsError(f"Refusing unsafe zip member path: {info.filename}")
                if info.is_dir():
                    out_path.mkdir(parents=True, exist_ok=True)
                else:
                    out_path.parent.mkdir(parents=True, exist_ok=True)
                    with zf.open(info) as src_f, out_path.open("wb") as dst_f:
                        shutil.copyfileobj(src_f, dst_f)
                    extracted += 1
        return {"ok": True, "destination": str(dest), "extracted_files": extracted}
    if act == "create":
        if not sources:
            raise WinToolsError("sources list is required to create a zip archive.")
        archive_path.parent.mkdir(parents=True, exist_ok=True)
        added = 0
        with zipfile.ZipFile(archive_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            for raw in sources:
                p = Path(raw).expanduser().resolve()
                if p.is_file():
                    zf.write(p, arcname=p.name)
                    added += 1
                elif p.is_dir():
                    for sub in p.rglob("*"):
                        if sub.is_file():
                            zf.write(sub, arcname=str(Path(p.name) / sub.relative_to(p)))
                            added += 1
                else:
                    raise WinToolsError(f"Source path not found: {raw}")
        return {"ok": True, "archive": str(archive_path.resolve()), "files_added": added}
    raise WinToolsError("action must be 'list', 'extract', or 'create'.")


_PS_SHORTCUT = r"""
$ws = New-Object -ComObject WScript.Shell
$lnkPath = $env:FH_LNK
if ($env:FH_ACT -eq 'read') {
    $sc = $ws.CreateShortcut($lnkPath)
    @{
        path = $lnkPath
        target = $sc.TargetPath
        arguments = $sc.Arguments
        working_directory = $sc.WorkingDirectory
        description = $sc.Description
    } | ConvertTo-Json -Compress
} else {
    $sc = $ws.CreateShortcut($lnkPath)
    $sc.TargetPath = $env:FH_TARGET
    if ($env:FH_ARGS) { $sc.Arguments = $env:FH_ARGS }
    if ($env:FH_WORKDIR) { $sc.WorkingDirectory = $env:FH_WORKDIR }
    if ($env:FH_DESC) { $sc.Description = $env:FH_DESC }
    $sc.Save()
    @{ ok = $true; path = $lnkPath; target = $sc.TargetPath } | ConvertTo-Json -Compress
}
"""


def shortcut_manage(
    *,
    action: str,
    path: Path,
    target: str = "",
    arguments: str = "",
    working_directory: str = "",
    description: str = "",
) -> dict[str, Any]:
    if os.name != "nt":
        raise WinToolsError("Windows .lnk shortcuts are only supported on Windows.")
    from freehand.plus import computer_win
    act = action.strip().lower()
    if act not in ("read", "create"):
        raise WinToolsError("action must be 'read' or 'create'.")
    if act == "read" and not path.is_file():
        raise WinToolsError(f"Shortcut not found: {path}")
    if act == "create" and not target.strip():
        raise WinToolsError("target is required when creating a shortcut.")
    path.parent.mkdir(parents=True, exist_ok=True)
    res = computer_win.run_ps_json(
        _PS_SHORTCUT,
        env_extra={
            "FH_ACT": act,
            "FH_LNK": str(path.resolve()),
            "FH_TARGET": target,
            "FH_ARGS": arguments,
            "FH_WORKDIR": working_directory,
            "FH_DESC": description,
        },
        timeout=10.0,
    )
    return res if isinstance(res, dict) else {"ok": True}


def open_explorer(path: Path, *, select: bool = False) -> dict[str, Any]:
    if os.name != "nt":
        raise WinToolsError("open_explorer is only supported on Windows.")
    resolved = path.expanduser().resolve()
    if not resolved.exists():
        raise WinToolsError(f"Path does not exist: {resolved}")
    cmd = ["explorer.exe", f"/select,{resolved}"] if (select or resolved.is_file()) else ["explorer.exe", str(resolved)]
    subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return {"ok": True, "path": str(resolved), "selected": bool(select or resolved.is_file())}


def call_tool(name: str, arguments: dict[str, Any]) -> dict[str, Any]:
    args = arguments if isinstance(arguments, dict) else {}
    if name == "web_fetch":
        return _json_result(web_fetch(
            str(args.get("url") or ""),
            max_chars=int(args.get("max_chars", 30_000)),
            allow_local=bool(args.get("allow_local", False)),
        ))
    if name == "web_download":
        raw_save = str(args.get("save_path") or "").strip()
        if not raw_save:
            raise WinToolsError("save_path is required.")
        return _json_result(web_download(
            str(args.get("url") or ""),
            Path(raw_save).expanduser(),
            max_mb=int(args.get("max_mb", 50)),
            allow_local=bool(args.get("allow_local", False)),
        ))
    if name == "file_search":
        return _json_result(file_search(
            str(args.get("pattern") or "*"),
            directory=str(args.get("directory") or "."),
            extension=str(args.get("extension") or ""),
            limit=int(args.get("limit", 50)),
            use_everything=bool(args.get("use_everything", True)),
        ))
    if name == "env_inspect":
        return _json_result(env_inspect(
            filter_text=str(args.get("filter") or ""),
            include_path=bool(args.get("include_path", True)),
        ))
    if name == "archive_manage":
        raw_arc = str(args.get("archive_path") or "").strip()
        if not raw_arc:
            raise WinToolsError("archive_path is required.")
        td = str(args.get("target_dir") or "").strip()
        return _json_result(archive_manage(
            action=str(args.get("action") or "list"),
            archive_path=Path(raw_arc).expanduser(),
            target_dir=Path(td).expanduser() if td else None,
            sources=list(args.get("sources") or []),
        ))
    if name == "shortcut_manage":
        raw_p = str(args.get("path") or "").strip()
        if not raw_p:
            raise WinToolsError("path is required.")
        return _json_result(shortcut_manage(
            action=str(args.get("action") or "read"),
            path=Path(raw_p).expanduser(),
            target=str(args.get("target") or ""),
            arguments=str(args.get("arguments") or ""),
            working_directory=str(args.get("working_directory") or ""),
            description=str(args.get("description") or ""),
        ))
    if name == "open_explorer":
        raw_p = str(args.get("path") or ".").strip()
        return _json_result(open_explorer(Path(raw_p), select=bool(args.get("select", False))))
    raise KeyError(name)


TOOL_DEFINITIONS: list[dict[str, Any]] = [
    {
        "name": "web_fetch",
        "description": "Fetch an HTTP/HTTPS web page and convert HTML to clean readable Markdown (zero external deps).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "url": {"type": "string"},
                "max_chars": {"type": "integer"},
                "allow_local": {"type": "boolean"},
            },
            "required": ["url"],
        },
    },
    {
        "name": "web_download",
        "description": "Download a file from an HTTP/HTTPS URL to disk and return byte count and SHA-256 checksum.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "url": {"type": "string"},
                "save_path": {"type": "string"},
                "max_mb": {"type": "integer"},
                "allow_local": {"type": "boolean"},
            },
            "required": ["url", "save_path"],
        },
    },
    {
        "name": "file_search",
        "description": "Search files by name/glob/extension; auto-accelerates with Everything (es.exe) if installed.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "pattern": {
                    "type": "string",
                    "description": "Substring or wildcard pattern such as '*.pdf' or 'report'.",
                },
                "directory": {"type": "string", "description": "Root folder to search (default current directory)."},
                "extension": {"type": "string", "description": "Optional extension filter like 'xlsx' or '.py'."},
                "limit": {"type": "integer"},
                "use_everything": {"type": "boolean"},
            },
            "required": ["pattern"],
        },
    },
    {
        "name": "env_inspect",
        "description": (
            "Inspect environment variables and PATH entries "
            "(sensitive keys like TOKEN/KEY/SECRET are redacted)."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "filter": {"type": "string"},
                "include_path": {"type": "boolean"},
            },
        },
    },
    {
        "name": "archive_manage",
        "description": "List, safely extract (with zip-slip protection), or create .zip archives.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": ["list", "extract", "create"]},
                "archive_path": {"type": "string"},
                "target_dir": {"type": "string"},
                "sources": {"type": "array", "items": {"type": "string"}},
            },
            "required": ["action", "archive_path"],
        },
    },
    {
        "name": "shortcut_manage",
        "description": "Read or create Windows .lnk shortcuts (e.g. on Desktop or Start Menu).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": ["read", "create"]},
                "path": {"type": "string"},
                "target": {"type": "string"},
                "arguments": {"type": "string"},
                "working_directory": {"type": "string"},
                "description": {"type": "string"},
            },
            "required": ["action", "path"],
        },
    },
    {
        "name": "open_explorer",
        "description": "Open a folder in Windows Explorer or highlight a specific file.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "path": {"type": "string"},
                "select": {"type": "boolean", "description": "Highlight the file in Explorer."},
            },
            "required": ["path"],
        },
    },
]


def serve(stdin: BinaryIO | None = None, stdout: BinaryIO | None = None) -> int:
    return mcp_stdio.serve(
        server_name="freehand-wintools",
        tools=TOOL_DEFINITIONS,
        call_tool=call_tool,
        error_types=(WinToolsError, ValueError),
        stdin=stdin,
        stdout=stdout,
    )


def main() -> int:
    return serve()


if __name__ == "__main__":
    raise SystemExit(main())
