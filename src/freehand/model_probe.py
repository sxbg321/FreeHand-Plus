"""Explicit, stateless model checks. No agent, tools, session history or provider text reaches the UI."""
from __future__ import annotations

import base64
import json
import re
import secrets
import struct
import time
import urllib.error
import urllib.request
import zlib

from freehand import connections, session
from freehand.runtime import auth, providers
from freehand.workbench import endpoint, require, WorkbenchError


COLORS = {"R": "ed1818", "G": "12bd36", "B": "144eff", "Y": "ffe000", "K": "000000", "W": "ffffff"}


def challenge() -> tuple[str, str]:
    """Render four randomly ordered squares. The answer never appears in the prompt or PNG metadata."""
    answer = "".join(secrets.SystemRandom().sample(list(COLORS), 4))

    def chunk(tag, data):
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data))

    header = struct.pack(">IIBBBBB", 384, 96, 8, 2, 0, 0, 0)
    row = b"\0" + b"".join(bytes.fromhex(COLORS[c]) * 96 for c in answer)
    png = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(row * 96)) + chunk(b"IEND", b"")
    return answer, base64.b64encode(png).decode("ascii")


def target(data: dict) -> tuple[str, str, str | None, str]:
    if "id" in data:
        # Never combine a stored credential with a destination supplied by the caller.
        profiles = connections.materialize(session.read_settings())["connections"]
        cid = data["id"]
        require(isinstance(cid, str) and cid in profiles, "Connection not found.", 404)
        cfg = profiles[cid]["config"]
        name = cfg.get("provider") or providers.RESPONSES
        require(not cfg.get("gateway") and cfg.get("auth") in ("none", "api_key", "auto", None)
                and connections.credential(cfg)["source"] != "sign-in", "Choose an API connection.")
        prov = providers.get(name)
        base = cfg.get("api_base") or prov.api_base
        model = cfg.get("model") or session.DEFAULT_MODELS.get(name)
        key = None if cfg.get("auth") == "none" else providers.api_key(cfg.get("api_key_env") or prov.api_key_env)
        if not key and cfg.get("auth") != "none":
            raise WorkbenchError("Check the API key.", code="discovery_credentials")
    else:
        name, base, model = data.get("provider"), data.get("api_base"), data.get("model")
        key = connections.import_key(data, base)
    require(name in (providers.CHAT, providers.RESPONSES, providers.ANTHROPIC), "Unsupported protocol.")
    require(isinstance(model, str) and 0 < len(model.strip()) <= 200 and model.isprintable(), "Invalid model ID.")
    return name, endpoint(base, allow_lan=True), connections.draft_key(key), model.strip()


def payload(name: str, model: str, image: str) -> tuple[str, dict]:
    prompt = ("Read the four equal squares from left to right. Encode red=R, green=G, blue=B, yellow=Y, "
              "black=K, white=W. Reply with just the four letters.") if image else "Reply with just OK."
    url = "data:image/png;base64," + image
    responses = name == providers.RESPONSES
    parts = [{"type": "input_text" if responses else "text", "text": prompt}]
    if image:
        if responses:
            parts.append({"type": "input_image", "image_url": url})
        elif name == providers.ANTHROPIC:
            parts.append({"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": image}})
        else:
            parts.append({"type": "image_url", "image_url": {"url": url}})
    message = {"role": "user", "content": parts if image or responses else prompt}
    if responses:
        return "/responses", {"model": model, "input": [message], "max_output_tokens": 512, "store": False}
    route = "/messages" if name == providers.ANTHROPIC else "/chat/completions"
    modern = name == providers.CHAT and model.startswith(("gpt-5", "gpt-6", "o1", "o3", "o4"))
    cap = "max_completion_tokens" if modern else "max_tokens"
    return route, {"model": model, "messages": [message], cap: 512}


def read_text(name: str, result: dict) -> str:
    if name == providers.CHAT:
        parts = result["choices"][0]["message"]["content"]
        if isinstance(parts, str):
            return parts.strip()
    elif name == providers.RESPONSES:
        parts = [p for item in result["output"] if item.get("type") == "message" for p in item["content"]]
    else:
        parts = result["content"]
    return "".join(p["text"] for p in parts if p.get("type") in ("text", "output_text")).strip()


def _headers(name: str, base: str, route: str, key: str | None, accept: str) -> tuple[str, dict[str, str]]:
    headers = {"Content-Type": "application/json", "Accept": accept, "User-Agent": auth.USER_AGENT}
    if name == providers.ANTHROPIC:
        if not base.endswith("/v1"):
            route = "/v1" + route
        headers.update({"anthropic-version": "2023-06-01", "x-api-key": key or ""})
    elif key:
        headers["Authorization"] = "Bearer " + key
    return base + route, headers


def _stream_chunk_has_text(name: str, item: dict) -> bool:
    if name == providers.CHAT:
        choices = item.get("choices") or []
        delta = choices[0].get("delta") if choices and isinstance(choices[0], dict) else None
        return bool(isinstance(delta, dict) and (delta.get("content") or delta.get("reasoning_content")))
    if name == providers.RESPONSES:
        return item.get("type") in ("response.output_text.delta", "response.output_text.done") and bool(
            item.get("delta") or item.get("text"))
    delta = item.get("delta") if isinstance(item.get("delta"), dict) else {}
    return bool(delta.get("text") or item.get("type") == "content_block_delta")


def _single_probe(name: str, base: str, key: str | None, model: str, image: str,
                  *, measure_ttft: bool = False) -> dict:
    route, body = payload(name, model, image)
    if measure_ttft:
        body = {**body, "stream": True}
    accept = "text/event-stream, application/json" if measure_ttft else "application/json"
    url, headers = _headers(name, base, route, key, accept)
    req = urllib.request.Request(url, json.dumps(body).encode(), headers=headers)
    start = time.monotonic()
    ttft_ms: int | None = None
    try:
        with urllib.request.build_opener(connections.NoCatalogRedirect).open(req, timeout=35) as reply:
            ctype = (reply.headers.get("Content-Type") or "").lower()
            if measure_ttft and "text/event-stream" in ctype:
                total = 0
                got_text = False
                for raw_line in reply:
                    total += len(raw_line)
                    if total > 1_000_000:
                        raise ValueError
                    line = raw_line.decode("utf-8", "replace").strip()
                    if not line.startswith("data:"):
                        continue
                    chunk = line[5:].strip()
                    if not chunk or chunk == "[DONE]":
                        continue
                    try:
                        item = json.loads(chunk)
                    except ValueError:
                        continue
                    if isinstance(item, dict) and _stream_chunk_has_text(name, item):
                        if ttft_ms is None:
                            ttft_ms = max(1, round((time.monotonic() - start) * 1000))
                        got_text = True
                elapsed = max(1, round((time.monotonic() - start) * 1000))
                if not got_text:
                    raise ValueError
                text = "OK"
            else:
                raw = reply.read(1_000_001)
                elapsed = max(1, round((time.monotonic() - start) * 1000))
                if len(raw) > 1_000_000:
                    raise ValueError
                text = re.sub(r"<think>.*?</think>", "", read_text(name, json.loads(raw)), flags=re.S).strip()
                if not text:
                    raise ValueError
                if measure_ttft:
                    ttft_ms = elapsed
    except urllib.error.HTTPError as exc:
        return {"error_status": exc.code}
    except OSError as exc:
        code, message = connections.discovery_error(exc)
        raise WorkbenchError(message, 502, code="discovery_" + code) from None
    except (KeyError, IndexError, TypeError, AttributeError, ValueError, RecursionError):
        raise WorkbenchError("No readable reply. Check the model and protocol.", 502, code="probe_empty") from None
    return {"text": text, "latency_ms": elapsed, **({"ttft_ms": ttft_ms} if ttft_ms is not None else {})}


def probe(data: dict) -> dict:
    name, base, key, model = target(data)
    kind = data.get("kind")
    require(kind in ("text", "latency", "vision"), "Choose a test.")
    if kind == "latency":
        raw_samples = data.get("samples", 3)
        require(type(raw_samples) is int and 1 <= raw_samples <= 5, "Samples must be between 1 and 5.")
        samples_ms: list[int] = []
        ttft_ms: int | None = None
        for idx in range(raw_samples):
            res = _single_probe(name, base, key, model, "", measure_ttft=(idx == 0))
            if "error_status" in res:
                return res
            samples_ms.append(res["latency_ms"])
            if idx == 0 and "ttft_ms" in res:
                ttft_ms = res["ttft_ms"]
        avg_ms = max(1, round(sum(samples_ms) / len(samples_ms)))
        return {
            "passed": True,
            "model": model,
            "latency_ms": avg_ms,
            "avg_ms": avg_ms,
            "min_ms": min(samples_ms),
            "max_ms": max(samples_ms),
            "samples_ms": samples_ms,
            "ttft_ms": ttft_ms if ttft_ms is not None else samples_ms[0],
        }
    answer, image = challenge() if kind == "vision" else ("", "")
    res = _single_probe(name, base, key, model, image)
    if "error_status" in res:
        return res
    verified = not answer or re.sub(r"[\s.,'\"，。*\x60-]", "", res["text"].upper()) == answer
    out = {"passed": verified, "latency_ms": res["latency_ms"], "model": model}
    if kind == "vision":
        out["vision_supported"] = verified
    return out
