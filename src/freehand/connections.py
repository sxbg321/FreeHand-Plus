"""Named, human-managed model connections. Flat settings remain the active connection for CLI compatibility."""
from __future__ import annotations

from copy import deepcopy
import json
import os
from pathlib import Path
import re
import time
from typing import Any
import uuid
import urllib.error
import urllib.request
from urllib.parse import quote, urlsplit

from freehand import session
from freehand.runtime import auth, osutil, providers
from freehand.workbench import WorkbenchError, endpoint, require, validate_advanced


# Workbench-only presets can ask for a deployment ID before saving, without a guessed CLI default.
DESKTOP_SERVICES = {
    "siliconflow": {"label": "SiliconFlow", "provider": providers.CHAT, "api_key_env": "SILICONFLOW_API_KEY",
                    "api_base": "https://api.siliconflow.cn/v1"},
    "volcengine": {"label": "Volcengine Ark", "provider": providers.CHAT, "api_key_env": "ARK_API_KEY",
                   "api_base": "https://ark.cn-beijing.volces.com/api/v3"},
    "hunyuan": {"label": "Tencent Hunyuan", "provider": providers.CHAT, "api_key_env": "HUNYUAN_API_KEY",
                "api_base": "https://api.hunyuan.cloud.tencent.com/v1", "model": "hunyuan-turbos-latest"},
    "qianfan": {"label": "Baidu Qianfan", "provider": providers.CHAT, "api_key_env": "QIANFAN_API_KEY",
                "api_base": "https://qianfan.baidubce.com/v2", "model": "ernie-4.5-turbo-128k"},
    "stepfun": {"label": "StepFun", "provider": providers.CHAT, "api_key_env": "STEPFUN_API_KEY",
                "api_base": "https://api.stepfun.com/v1", "model": "step-2-16k"},
    "yi": {"label": "01.AI Yi", "provider": providers.CHAT, "api_key_env": "YI_API_KEY",
           "api_base": "https://api.lingyiwanwu.com/v1", "model": "yi-lightning"},
    "baichuan": {"label": "Baichuan", "provider": providers.CHAT, "api_key_env": "BAICHUAN_API_KEY",
                 "api_base": "https://api.baichuan-ai.com/v1", "model": "Baichuan4-Turbo"},
    "spark": {"label": "iFlytek Spark", "provider": providers.CHAT, "api_key_env": "SPARK_API_KEY",
              "api_base": "https://spark-api-open.xf-yun.com/v1", "model": "generalv3.5"},
    "modelscope": {"label": "ModelScope", "provider": providers.CHAT, "api_key_env": "MODELSCOPE_API_KEY",
                   "api_base": "https://api-inference.modelscope.cn/v1"},
}


def valid_icon(icon: Any) -> bool:
    if not isinstance(icon, dict) or icon.keys() != {"text", "color"}:
        return False
    text, color = icon["text"], icon["color"]
    return (isinstance(text, str) and 1 <= len(text) <= 2 and text.strip() == text and text.isprintable()
            and isinstance(color, str) and bool(re.fullmatch(r"#[0-9a-fA-F]{6}", color)))


def config_of(settings: dict) -> dict:
    return {k: deepcopy(settings[k]) for k in session.CONNECTION_SETTINGS if k in settings}


def label(config: dict) -> str:
    if config.get("provider") == providers.COPILOT:
        return "GitHub Copilot"
    if config.get("gateway"):
        return "Gateway"
    name, base, env = identity(config)[:3]
    found = session.service_of(name, base)
    if found and env == identity(session.SERVICES[found])[2]:
        return session.SERVICES[found]["label"]
    for spec in DESKTOP_SERVICES.values():
        if identity(spec)[:3] == (name, base, env):
            return spec["label"]
    return "Current connection"


def identity(config: dict) -> tuple:
    name = config.get("provider") or providers.RESPONSES
    prov = providers.get(name)
    base = str(config.get("api_base") or prov.api_base).rstrip("/")
    mode = config.get("auth") or "auto"
    if mode == "auto" and (name != providers.RESPONSES or base != prov.api_base.rstrip("/")):
        mode = "api_key"
    return (name, base, providers.key_env(config, prov) or "", mode,
            config.get("gateway"))


def materialize(settings: dict) -> dict:
    """Migration happens only on an explicit write; merely opening Settings changes no files."""
    data = deepcopy(settings)
    profiles = data.setdefault("connections", {})
    require(isinstance(profiles, dict) and len(profiles) <= 100, "Invalid connection profiles.")
    require(all(isinstance(cid, str) and isinstance(p, dict) and isinstance(p.get("name"), str)
                and isinstance(p.get("config"), dict) for cid, p in profiles.items()),
            "Each saved connection needs an ID, a name and a configuration object.")
    cid = data.get("active_connection")
    if not cid or cid not in profiles:
        require(len(profiles) < 100, "Choose an active connection in config.json before adding another.")
        cid = "current" if "current" not in profiles else uuid.uuid4().hex[:12]
        profiles[cid] = {"name": label(config_of(data)), "config": config_of(data)}
        data["active_connection"] = cid
    session.sync_connection(data)
    return data


def activate(data: dict, cid: str) -> None:
    require(cid in data["connections"], "Connection not found.", 404)
    # Only the outgoing active connection's profile is brought in step with the flat settings; the incoming one
    # already was (materialize), and copying the flat settings over it would drop a model mutate just wrote.
    if cid != data.get("active_connection"):
        session.sync_connection(data)
    for key in session.CONNECTION_SETTINGS:
        data.pop(key, None)
    data.update(deepcopy(data["connections"][cid]["config"]))
    data.setdefault("provider", providers.RESPONSES)
    data["active_connection"] = cid


def switch_provider(settings: dict, name: str, extra: dict) -> tuple[dict, list[str]]:
    data = materialize(settings)
    config = {"provider": name, **{k: v for k, v in extra.items() if v is not None}}
    changed = identity(config) != identity(config_of(data))
    dropped = [k for k in session.PROVIDER_SETTINGS if k in data and k not in extra] if changed else []
    found = next((cid for cid, p in data["connections"].items()
                  if identity(p["config"]) == identity(config)), None)
    if found:
        activate(data, found)
    else:
        cid = uuid.uuid4().hex[:12]
        data["connections"][cid] = {"name": label(config), "config": config}
        activate(data, cid)
    return data, dropped


def credential(config: dict) -> dict:
    prov = providers.get(config.get("provider") or providers.RESPONSES)
    if prov.name == providers.COPILOT:
        from freehand.runtime import copilot
        return {"source": "sign-in" if copilot.ready() else "", "variable": "COPILOT_GITHUB_TOKEN",
                "ready": copilot.ready(), "saved": False}
    mode = config.get("auth") or "auto"
    if mode == "google":                                    # Vertex AI: the Google Cloud sign-in, never a saved key
        ready = auth.google_problem() is None
        return {"source": "sign-in" if ready else "", "variable": "", "ready": ready, "saved": False}
    env = (config.get("gateway") or {}).get("api_key_env") or providers.key_env(config, prov) or ""
    source = ""
    if mode == "none":
        source = "none"
    else:
        from freehand.runtime.agent import plan_signs
        if plan_signs(config):
            source = "sign-in" if auth.Store().has_login() else ""
        elif os.environ.get(env):
            source = "environment"
        elif auth.Store().api_keys().get(env):
            source = "saved"
    return {"source": source, "variable": env, "ready": bool(source),
            "saved": bool(auth.Store().api_keys().get(env))}


def service_preset(name: str, spec: dict) -> dict:
    """A built-in service as the page offers it. An address that leaves places open ("{region}") comes with them,
    their patterns and the template, filled in with what is known so far; the page asks for the rest and fills the
    template itself (validate() refuses an address left open)."""
    config = {k: v for k, v in spec.items() if k not in ("label", "region", "deployment")}
    try:
        config.update(session.service_settings(name))
    except ValueError:                                  # an Azure resource: only the person knows its name
        pass
    places = {place: {"value": value, "pattern": session.PLACES[place][0].pattern, "what": session.PLACES[place][1]}
              for place, value in session.service_places(name).items()}
    return {"id": name, "name": spec["label"], "config": {**config, "auth": spec.get("auth", "api_key")},
            **({"places": places, "address": spec["api_base"]} if places else {}),
            **({"deployment": True} if spec.get("deployment") else {}),
            **({"signin": auth.google_problem() or ""} if spec.get("auth") == "google" else {})}


def overview() -> dict:
    data = materialize(session.read_settings())
    services = {**session.SERVICES, **DESKTOP_SERVICES}
    presets = [service_preset(name, spec) for name, spec in services.items()]
    items = [{"id": cid, "name": p["name"], "config": p["config"], "credential": credential(p["config"]),
              "default_model": session.DEFAULT_MODELS.get(p["config"].get("provider") or providers.RESPONSES),
              "icon": p.get("icon") if valid_icon(p.get("icon")) else None,
              "models": p.get("models") if isinstance(p.get("models"), list) else None}
             for cid, p in data["connections"].items()]
    presets[:0] = [
        {"id": "custom", "name": "Custom compatible service", "config": {"provider": providers.CHAT,
         "auth": "api_key"}},
        {"id": "copilot", "name": "GitHub Copilot", "config": {"provider": providers.COPILOT, "auth": "auto"}},
        {"id": "chatgpt", "name": "ChatGPT sign-in", "config": {"provider": providers.RESPONSES,
         "auth": "chatgpt"}},
        {"id": "ollama", "name": "Ollama (local)", "config": {"provider": providers.CHAT,
         "api_base": "http://localhost:11434/v1", "auth": "none"}},
        {"id": "lmstudio", "name": "LM Studio (local)", "config": {"provider": providers.CHAT,
         "api_base": "http://localhost:1234/v1", "auth": "none"}},
    ]
    return {"active": data["active_connection"], "items": items, "presets": presets,
            "scene_profiles": list_profiles(data)}


def validate(config: Any) -> dict:
    require(isinstance(config, dict) and set(config) <= set(session.CONNECTION_SETTINGS),
            "Unknown connection setting.")
    require(len(json.dumps(config)) <= 100_000, "Connection is too large.")
    validate_advanced({k: v for k, v in config.items() if k != "model_catalog"})
    config = {k: deepcopy(v) for k, v in config.items() if v is not None}
    config.setdefault("provider", providers.RESPONSES)
    require(config.get("auth") != "none" or config["provider"] != providers.ANTHROPIC,
            "Anthropic Messages currently requires an API key; use an API-key connection.")
    if config["provider"] == providers.COPILOT:
        require(config.get("auth") in (None, "auto") and not config.get("gateway")
                and not config.get("request_extra") and not config.get("max_output_tokens")
                and (config.get("api_base") or providers.Copilot.api_base)
                .rstrip("/") == providers.Copilot.api_base, "Copilot uses the official SDK sign-in, not a custom API.")
    if config.get("auth") == "google":
        require(config["provider"] in (providers.CHAT, providers.ANTHROPIC) and not config.get("gateway"),
                "The Google Cloud sign-in is for Vertex AI's Chat Completions or Claude.")
        require(config["provider"] != providers.ANTHROPIC or providers.VERTEX.fullmatch(str(config.get("api_base"))),
                "Claude on Vertex AI is reached at https://aiplatform.googleapis.com/v1/projects/<project>/locations/"
                "<location>.")
    if config.get("auth") == "chatgpt":
        require(config["provider"] == providers.RESPONSES and not config.get("gateway")
                and (config.get("api_base") or "https://api.openai.com/v1").rstrip("/")
                == "https://api.openai.com/v1", "ChatGPT sign-in requires the official OpenAI Responses endpoint.")
    if config.get("api_base"):
        require("{" not in str(config["api_base"]), "Fill in the region, resource or project in the service's address.")
        config["api_base"] = endpoint(config["api_base"], allow_lan=config["provider"] in
                                      (providers.CHAT, providers.RESPONSES))
    if "model_catalog" in config:
        require(config["provider"] in (providers.CHAT, providers.RESPONSES) and config.get("api_base"),
                "A model catalog belongs to an OpenAI-compatible endpoint.")
        catalog = config["model_catalog"]
        require(isinstance(catalog, dict) and len(catalog) <= 1000, "Invalid model catalog.")
        config["model_catalog"] = {name: catalog_entry(catalog[name]) for name in clean_models(list(catalog))
                                   if name in catalog}
    if "fallback_connection_id" in config:
        fb = config["fallback_connection_id"]
        require(isinstance(fb, str) and bool(re.fullmatch(r"[A-Za-z0-9_-]{1,80}", fb)),
                "Invalid fallback connection ID.")
    return config


def clean_models(models: Any) -> list[str]:
    """The model list a connection saves: nonempty IDs without control characters, de-duplicated in order,
    within the same bounds as the rest of a connection. The error names the limit and the offending count."""
    require(isinstance(models, list), "models is a list of model IDs.")
    clean = []
    seen: set[str] = set()
    for name in models:
        require(isinstance(name, str), "models is a list of model IDs.")
        name = name.strip()
        if not name:
            continue
        require(len(name) <= 1000, f"Each model ID is 1-1000 characters (got {len(name)}).")
        require(not any(ord(c) < 32 or ord(c) == 127 for c in name),
                "Each model ID must be a single line without control characters.")
        if name not in seen:
            seen.add(name)
            clean.append(name)
    require(len(clean) <= 1000, f"models is a list of up to 1000 model IDs (got {len(clean)}).")
    require(len(json.dumps(clean)) <= 100_000,
            f"models is a list whose JSON is up to 100000 characters (got {len(json.dumps(clean))}).")
    return clean


def catalog_entry(raw: Any) -> dict:
    """Only known metadata can become configuration. In particular, never import arbitrary request parameters."""
    if not isinstance(raw, dict):
        return {}
    result = {}
    for name in (raw.get("display_name"), raw.get("name")):
        if isinstance(name, str) and 0 < len(name.strip()) <= 160 and name.isprintable():
            result["name"] = name.strip()
            break
    top = raw.get("top_provider")
    top = top if isinstance(top, dict) else {}
    fields = {
        "context_window": (raw.get("context_window"), raw.get("context_length"), raw.get("max_context_length"),
                           raw.get("max_context_tokens"), raw.get("max_model_len"),
                           top.get("context_length")),
        "max_output_tokens": (raw.get("max_output_tokens"), raw.get("max_completion_tokens"),
                              top.get("max_completion_tokens")),
    }
    for field, candidates in fields.items():
        value = next((value for value in candidates if type(value) is int and 0 < value <= 100_000_000), None)
        if value is not None:
            result[field] = value
    capabilities = raw.get("capabilities")
    capabilities = capabilities if isinstance(capabilities, dict) else {}
    for source in (raw, capabilities):
        for field in ("image_input", "supports_image_input", "supports_vision", "vision"):
            if type(source.get(field)) is bool:
                result["image_input"] = source[field]
                return result
    architecture = raw.get("architecture")
    modalities = raw.get("modalities")
    for inputs in (raw.get("input_modalities"),
                   architecture.get("input_modalities") if isinstance(architecture, dict) else None,
                   modalities.get("input") if isinstance(modalities, dict) else None):
        if isinstance(inputs, list) and 0 < len(inputs) <= 32 and all(isinstance(value, str) for value in inputs):
            kinds = {value.casefold() for value in inputs}
            if kinds & {"text", "image", "image_url", "vision", "audio", "video"}:
                result["image_input"] = bool(kinds & {"image", "image_url", "vision"})
                break
    return result


class NoCatalogRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None  # A pasted API key may be sent only to the address the person supplied.


def draft_key(value: Any) -> str | None:
    require(value is None or (isinstance(value, str) and 0 < len(value.strip()) <= 20000
                              and value.strip().isprintable() and value.strip().isascii()),
            "Invalid API key.")
    return value.strip() if value else None


def catalog_json(address: str, key: str | None, timeout: float) -> Any:
    headers = {"Accept": "application/json", "User-Agent": auth.USER_AGENT}
    if key:
        headers["Authorization"] = "Bearer " + key
    request = urllib.request.Request(address, headers=headers)
    with urllib.request.build_opener(NoCatalogRedirect).open(request, timeout=timeout) as reply:
        raw = reply.read(4_000_001)
    if len(raw) > 4_000_000:
        raise WorkbenchError("The model list exceeded the size limit.", 502, code="discovery_too_large")
    return json.loads(raw)


def import_key(request: dict, base: str) -> str | None:
    key = draft_key(request.get("key"))
    preset = request.get("preset")
    if preset is not None:
        spec = {**session.SERVICES, **DESKTOP_SERVICES}.get(preset) if isinstance(preset, str) else None
        require(spec and spec.get("api_base") == base and spec.get("provider") == providers.CHAT
                and spec.get("api_key_env") and "{" not in base, "Invalid preset address.")
        key = key or draft_key(providers.api_key(spec["api_key_env"]))
        if not key:
            raise WorkbenchError("Check the API key.", code="discovery_credentials")
    return key


def discover_openai(request: dict) -> dict:
    base = endpoint(request.get("api_base"), allow_lan=True)
    key = import_key(request, base)
    for suffix in ("/chat/completions", "/responses", "/models"):
        if base.lower().endswith(suffix):
            base = base[:-len(suffix)]
            break
    root = not urlsplit(base).path
    candidates = [base + "/v1", base] if root else [base]
    model = request.get("model")
    if model is not None:
        require(isinstance(model, str) and 0 < len(model) <= 200 and model.isprintable()
                and model not in (".", ".."), "Invalid model ID.")
        try:
            # The list may come from an endpoint with no version segment, so use the exact resolved base.
            return {"metadata": catalog_entry(catalog_json(base + "/models/" + quote(model, safe=""), key, 2.5))}
        except (WorkbenchError, OSError, ValueError):
            return {"metadata": {}}  # Many compatible services provide the list but no per-model endpoint.
    catalog: dict = {}
    names: list[str] = []
    try:
        for address in candidates:
            try:
                response = catalog_json(address + "/models", key, 6)
                break
            except urllib.error.HTTPError as exc:
                if address == candidates[-1] or exc.code not in (404, 405):
                    raise
        rows = response.get("data") if isinstance(response, dict) else None
        if not isinstance(rows, list):
            raise WorkbenchError("The endpoint did not return an OpenAI model list.", 502, code="discovery_invalid")
        budget = 65_000
        truncated = False
        for row in rows:
            name = row.get("id") if isinstance(row, dict) else None
            if not isinstance(name, str) or not 0 < len(name) <= 200 or not name.isprintable() or name != name.strip():
                continue
            if name in catalog:
                continue
            meta = catalog_entry(row)
            budget -= len(json.dumps({name: meta})) + len(json.dumps(name)) + 6
            if len(names) == 1000 or budget < 0:
                truncated = True
                break
            names.append(name)
            catalog[name] = meta
        return {"api_base": address, "models": names, "metadata": catalog, "truncated": truncated}
    except WorkbenchError:
        raise
    except (OSError, ValueError) as exc:
        code, message = discovery_error(exc)
        raise WorkbenchError(message, 502, code="discovery_" + code) from None


def matching_profile(cfg: dict) -> dict | None:
    """Find a session's current profile without borrowing options from a changed endpoint or another account."""
    profiles = session.load_settings().get("connections")
    profile = profiles.get(cfg.get("connection_id")) if isinstance(profiles, dict) else None
    config = profile.get("config") if isinstance(profile, dict) else None
    if not isinstance(config, dict):
        return None
    if cfg.get("gateway") != config.get("gateway"):
        return None
    if not cfg.get("gateway") and identity(cfg) != identity(config):
        return None
    return profile


def saved_models(cfg: dict) -> list[str] | None:
    models = (matching_profile(cfg) or {}).get("models")
    if not isinstance(models, list) or not models or not all(isinstance(m, str) and m for m in models):
        return None
    return list(models)


def live_image_input(cfg: dict) -> bool | None:
    profile = matching_profile(cfg)
    return session.model_image_input(profile["config"] if profile else cfg, str(cfg.get("model") or ""))


def mutate(request: dict) -> dict:
    operation = request.get("operation", "save")
    require(operation in ("save", "activate", "delete", "models", "icon"), "Unknown connection operation.")
    for flag in ("default", "remove_key", "confirm"):
        require(flag not in request or type(request[flag]) is bool, f"{flag} must be true or false.")
    cid = request.get("id")
    require(cid is None or isinstance(cid, str) and re.fullmatch(r"[A-Za-z0-9_-]{1,80}", cid),
            "Invalid connection ID.")
    config = validate(request.get("config")) if operation == "save" else None
    if operation == "save":
        name = request.get("name")
        require(isinstance(name, str) and 0 < len(name.strip()) <= 80, "Name the connection (1–80 characters).")
        key = draft_key(request.get("key"))
        require(not (key or request.get("remove_key")) or config["provider"] != providers.COPILOT,
                "Use GitHub Copilot sign-in instead of saving an API key.")
        require(not (key and request.get("remove_key")), "Choose either replacing or removing the key.")
    models = clean_models(request.get("models")) if operation == "models" or (
        operation == "save" and "models" in request) else None
    if operation in ("models", "icon"):
        require(cid is not None, "Choose a connection.")
    if operation == "icon":
        require("icon" in request and (request["icon"] is None or valid_icon(request["icon"])),
                "Choose one or two characters and a background color.")
    check_required = False
    with session._settings_lock():
        data = materialize(session.read_settings())
        profiles = data["connections"]
        if cid:
            require(cid in profiles, "Connection not found.", 404)
        if operation == "save":
            if "preset" in request:
                # Add connection can finish an existing profile long after the form opened. Apply the preset
                # to the current profile, keeping edits made in the meantime, before writing any key.
                preset = request["preset"]
                require(cid and isinstance(preset, dict), "Choose an existing connection and a service preset.")
                current = profiles[cid]["config"]
                require(identity(current) == identity(config), "Connection changed. Reopen Models and try again.", 409)
                name = profiles[cid]["name"]
                changes = {k: v for k, v in preset.items() if current.get(k) == config.get(k)}
                config = validate({**current, **changes})
            require(not (key or request.get("remove_key")) or config["provider"] != providers.COPILOT,
                    "Use GitHub Copilot sign-in instead of saving an API key.")
            if cid == data["active_connection"] or request.get("default") is True:
                require(config.get("model") or session.DEFAULT_MODELS.get(config["provider"]),
                        "Choose a default model before using this connection for new conversations.")
            require(cid or len(profiles) < 100, "At most 100 connections may be saved.")
            cid = cid or uuid.uuid4().hex[:12]
            fb_id = config.get("fallback_connection_id")
            if fb_id:
                require(fb_id != cid, "A connection cannot use itself as its own fallback.")
                require(fb_id in profiles, "Selected fallback connection was not found.", 404)
                # Detect cycles (e.g. A -> B -> A) before saving.
                seen_chain = {cid, fb_id}
                cur = fb_id
                while cur in profiles:
                    nxt = profiles[cur].get("config", {}).get("fallback_connection_id")
                    if not nxt:
                        break
                    require(nxt not in seen_chain, "Fallback connections cannot form a loop.")
                    seen_chain.add(nxt)
                    cur = nxt
            # Custom connections get isolated credentials unless the person explicitly shares a variable (and those
            # signed by a sign-in, Copilot's or Google's, take none).
            if (not config.get("api_key_env") and not config.get("gateway") and cid != "current"
                    and config["provider"] != providers.COPILOT and config.get("auth") != "google"):
                config["api_key_env"] = f"FREEHAND_CONNECTION_{cid.upper()}_API_KEY"
            previous = profiles.get(cid)
            same_service = previous is not None and identity(previous["config"]) == identity(config)
            if same_service and "model_catalog" not in config and previous["config"].get("model_catalog"):
                config["model_catalog"] = deepcopy(previous["config"]["model_catalog"])
            elif previous and not same_service and models is None:
                config.pop("model_catalog", None)
            check_required = (not same_service
                              or bool(key) or request.get("remove_key", False))
            if key or request.get("remove_key"):
                env = (config.get("gateway") or {}).get("api_key_env")
                env = env or providers.key_env(config, providers.get(config["provider"]))
                # never under the provider's own name for another address: that would replace the provider's key
                require(env, "Name the environment variable that holds the key for this address.")
                auth.Store().set_api_key(env, key.strip() if key else None)
            if cid == data["active_connection"]:
                for setting in session.CONNECTION_SETTINGS:
                    data.pop(setting, None)
                data.update(deepcopy(config))
            profile = {"name": name.strip(), "config": config}
            if models:
                profile["models"] = models
            elif models is None and previous and isinstance(previous.get("models"), list) and previous["models"]:
                profile["models"] = list(previous["models"])
            if previous and valid_icon(previous.get("icon")):
                profile["icon"] = previous["icon"]
            profiles[cid] = profile
            if request.get("default") is True:
                activate(data, cid)
        elif operation == "activate":
            require(cid is not None, "Choose a connection.")
            config = profiles[cid]["config"]
            if request.get("model") is not None:
                # A pick from the grouped picker for a connection without a default model: only the model is
                # set on the stored profile, never a config snapshot from the client (edits made elsewhere survive).
                models = clean_models([request["model"]])
                require(bool(models), "Choose a model (1–1000 characters).")
                config = deepcopy(config)
                config["model"] = models[0]
                profiles[cid]["config"] = config
            require(config.get("model") or session.DEFAULT_MODELS.get(config.get("provider") or providers.RESPONSES),
                    "Choose a default model before using this connection for new conversations.")
            activate(data, cid)
        elif operation == "icon":
            if request["icon"] is None:
                profiles[cid].pop("icon", None)
            else:
                profiles[cid]["icon"] = request["icon"]
        elif operation == "models":
            # Saving none removes the key: with a list and without one are the only two states.
            if models:
                profiles[cid]["models"] = models
            else:
                profiles[cid].pop("models", None)
        else:
            require(cid is not None and cid != data["active_connection"],
                    "Choose another default connection before deleting this one.", 409)
            require(request.get("confirm") is True, "Confirm connection removal.")
            del profiles[cid]
            if data.get("fallback_connection_id") == cid:
                data.pop("fallback_connection_id", None)
            for other in profiles.values():
                if isinstance(other.get("config"), dict) and other["config"].get("fallback_connection_id") == cid:
                    other["config"].pop("fallback_connection_id", None)
            if isinstance(data.get("scene_profiles"), list):
                for sp in data["scene_profiles"]:
                    if isinstance(sp, dict) and sp.get("fallback_connection_id") == cid:
                        sp.pop("fallback_connection_id", None)
        # Removing a connection never removes a shared key or changes existing sessions.
        try:
            session.write_settings(data)
        except OSError:
            require(False, "Could not save the connection. A submitted credential change may already be saved; "
                    "check disk permissions and try again.", 500)
    return {"id": cid, "ok": True, "check_required": check_required}


def _saved_key_for(config: dict, stored_keys: dict[str, str]) -> str | None:
    prov_name = config.get("provider") or providers.RESPONSES
    if prov_name == providers.COPILOT or config.get("auth") in ("google", "chatgpt", "none"):
        return None
    env = (config.get("gateway") or {}).get("api_key_env") or config.get("api_key_env")
    env = env or providers.get(prov_name).api_key_env
    key = stored_keys.get(env)
    return key if isinstance(key, str) and key.strip() else None


def export_bundle(request: dict | None = None) -> dict:
    """Export saved model connections as portable JSON. API keys are omitted unless explicitly opted in."""
    req = request if isinstance(request, dict) else {}
    include_keys = req.get("include_keys", False)
    require(type(include_keys) is bool, "include_keys must be true or false.")
    raw_ids = req.get("ids")
    require(raw_ids is None or (isinstance(raw_ids, list) and all(isinstance(i, str) for i in raw_ids)),
            "ids must be a list of connection IDs.")
    data = materialize(session.read_settings())
    profiles = data["connections"]
    chosen = list(profiles) if not raw_ids else [cid for cid in raw_ids if cid in profiles]
    require(bool(chosen), "Choose at least one connection to export.")
    stored_keys = auth.Store().api_keys() if include_keys else {}
    items = []
    for cid in chosen:
        profile = profiles[cid]
        entry: dict[str, Any] = {
            "id": cid,
            "name": profile["name"],
            "config": deepcopy(profile["config"]),
        }
        if isinstance(profile.get("models"), list) and profile["models"]:
            entry["models"] = list(profile["models"])
        if include_keys:
            key = _saved_key_for(profile["config"], stored_keys)
            if key:
                entry["api_key"] = key
        items.append(entry)
    return {
        "format": "freehand-connections",
        "version": 1,
        "exported_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "active": data["active_connection"] if data["active_connection"] in chosen else None,
        "includes_keys": include_keys,
        "connections": items,
    }


def _normalize_import_items(bundle: Any) -> tuple[list[dict], str | None]:
    if isinstance(bundle, list):
        raw_items, active = bundle, None
    elif isinstance(bundle, dict):
        if "connections" in bundle:
            raw_conns = bundle["connections"]
            if isinstance(raw_conns, dict):
                raw_items = [{"id": cid, **entry} for cid, entry in raw_conns.items() if isinstance(entry, dict)]
            elif isinstance(raw_conns, list):
                raw_items = raw_conns
            else:
                require(False, "Invalid connections list in bundle.")
            active = bundle.get("active") if isinstance(bundle.get("active"), str) else None
        elif "config" in bundle and "name" in bundle:
            raw_items, active = [bundle], None
        else:
            require(False, "Unrecognized model configuration format.")
    else:
        require(False, "Bundle must be a JSON object or array.")
    require(isinstance(raw_items, list) and 0 < len(raw_items) <= 100,
            "Import bundle must contain between 1 and 100 connections.")
    parsed = []
    for idx, item in enumerate(raw_items):
        require(isinstance(item, dict), f"Connection #{idx + 1} must be an object.")
        name = item.get("name")
        require(isinstance(name, str) and 0 < len(name.strip()) <= 80,
                f"Connection #{idx + 1} needs a name (1–80 characters).")
        cfg = validate(item.get("config"))
        models = clean_models(item["models"]) if "models" in item and item["models"] is not None else None
        key = draft_key(item.get("api_key")) if item.get("api_key") is not None else None
        raw_id = item.get("id")
        cid = raw_id if isinstance(raw_id, str) and re.fullmatch(r"[A-Za-z0-9_-]{1,80}", raw_id) else None
        parsed.append({"id": cid, "name": name.strip(), "config": cfg, "models": models, "api_key": key})
    return parsed, active


def import_bundle(request: dict) -> dict:
    """Validate and import a connection bundle into config.json (and optionally auth.json)."""
    require(isinstance(request, dict), "Invalid import request.")
    conflict = request.get("conflict", "rename")
    require(conflict in ("rename", "overwrite", "skip"), "conflict must be rename, overwrite or skip.")
    replace = request.get("replace", False)
    import_keys = request.get("import_keys", True)
    activate_imported = request.get("activate_imported", False)
    for flag_name, val in (("replace", replace), ("import_keys", import_keys),
                           ("activate_imported", activate_imported)):
        require(type(val) is bool, f"{flag_name} must be true or false.")
    if replace:
        require(request.get("confirm") is True, "Confirm replacing existing connections.")
    items, bundle_active = _normalize_import_items(request.get("bundle"))
    imported = updated = skipped = 0
    warnings: list[str] = []
    id_map: dict[str, str] = {}

    def unique_name(base: str, taken: set[str]) -> str:
        if base not in taken:
            return base
        for n in range(2, 500):
            cand = f"{base[:74]} ({n})"
            if cand not in taken:
                return cand
        return f"{base[:68]}-{uuid.uuid4().hex[:6]}"

    with session._settings_lock():
        data = materialize(session.read_settings())
        profiles = {} if replace else deepcopy(data["connections"])
        pending_keys: list[tuple[str, str]] = []
        for entry in items:
            cfg = deepcopy(entry["config"])
            name = entry["name"]
            existing_id = next((k for k, p in profiles.items() if p["name"] == name), None)
            if existing_id is not None:
                if conflict == "skip":
                    skipped += 1
                    if entry["id"]:
                        id_map[entry["id"]] = existing_id
                    continue
                if conflict == "overwrite":
                    cid = existing_id
                    updated += 1
                else:
                    taken_names = {p["name"] for p in profiles.values()}
                    name = unique_name(name, taken_names)
                    cid = entry["id"] if entry["id"] and entry["id"] not in profiles else uuid.uuid4().hex[:12]
                    imported += 1
            else:
                cid = entry["id"] if entry["id"] and entry["id"] not in profiles else uuid.uuid4().hex[:12]
                imported += 1
            require(len(profiles) < 100 or cid in profiles, "At most 100 connections may be saved.")
            if (not cfg.get("api_key_env") and not cfg.get("gateway") and cid != "current"
                    and cfg["provider"] != providers.COPILOT and cfg.get("auth") != "google"):
                cfg["api_key_env"] = f"FREEHAND_CONNECTION_{cid.upper()}_API_KEY"
            profile: dict[str, Any] = {"name": name, "config": cfg}
            if entry["models"]:
                profile["models"] = entry["models"]
            profiles[cid] = profile
            if entry["id"]:
                id_map[entry["id"]] = cid
            if import_keys and entry["api_key"]:
                if cfg["provider"] == providers.COPILOT or cfg.get("auth") in ("google", "chatgpt", "none"):
                    warnings.append(f"{name}: skipped API key for non-API-key auth mode.")
                else:
                    env = (cfg.get("gateway") or {}).get("api_key_env") or cfg.get("api_key_env")
                    env = env or providers.get(cfg["provider"]).api_key_env
                    pending_keys.append((env, entry["api_key"]))
        require(bool(profiles), "No connections remained after import.")
        data["connections"] = profiles
        target_active = id_map.get(bundle_active) if bundle_active else None
        if replace:
            chosen_active = target_active or next(iter(profiles))
            data["active_connection"] = chosen_active
            activate(data, chosen_active)
        else:
            if data["active_connection"] in profiles:
                # Re-sync active flat settings if active profile was overwritten.
                for setting in session.CONNECTION_SETTINGS:
                    data.pop(setting, None)
                data.update(deepcopy(profiles[data["active_connection"]]["config"]))
            if activate_imported and target_active and target_active in profiles:
                tcfg = profiles[target_active]["config"]
                if tcfg.get("model") or session.DEFAULT_MODELS.get(tcfg.get("provider") or providers.RESPONSES):
                    activate(data, target_active)
        store = auth.Store()
        for env, key_val in pending_keys:
            store.set_api_key(env, key_val)
        session.write_settings(data)
    return {"ok": True, "imported": imported, "updated": updated, "skipped": skipped,
            "total": len(profiles), "active": data["active_connection"], "warnings": warnings}


def picker_config(cid: str | None, cwd: Path) -> dict:
    """The config a new session would get were *cid* active: the models route answers what a saved connection's
    picker shows without activating it. The active connection's gateway and overrides must not leak into it."""
    data = materialize(session.read_settings())
    require(isinstance(cid, str) and cid in data["connections"], "Connection not found.", 404)
    config = data["connections"][cid]["config"]
    cfg = session.new_config(cwd, interactive=True, overrides={"provider": config.get("provider")
                                                              or providers.RESPONSES})
    # Do not let the active connection's gateway or model overrides leak into the selected connection.
    for key in (*session.CONNECTION_SETTINGS, "accounts", "model_defaults", "connection_id"):
        cfg.pop(key, None)
    prov = providers.get(config.get("provider") or providers.RESPONSES)
    cfg.update(provider=prov.name, api_base=prov.api_base, api_key_env=None, auth="auto", gateway=None)
    cfg.update(config)
    cfg["api_key_env"] = providers.key_env(cfg, prov)       # the provider's own key only at the provider's own address
    # A profile without an explicit model runs the provider's default (new_config sets it); current answers it.
    cfg.setdefault("model", session.DEFAULT_MODELS.get(prov.name))
    gw = config.get("gateway")
    if gw:
        cfg.update(session.gateway_route(str(config.get("model") or session.DEFAULT_MODEL), gw))
    cfg["connection_id"] = cid
    return cfg


def session_route(cid: Any, model: Any, cwd: Path, effort: Any = None) -> tuple[dict, list[str]]:
    """What moves a running session to saved connection *cid* with *model*: the settings a new session there would
    get, and the connection settings to drop because that connection does not set them. The session keeps its
    reasoning *effort* where the model takes it."""
    cfg = picker_config(cid, cwd)
    profile = materialize(session.read_settings())["connections"][cid]
    names = clean_models([model])
    require(bool(names), "Choose a model (1–1000 characters).")
    # A compatible endpoint may run without a key; every other service fails its first call when not signed in.
    require(cfg.get("provider") == providers.CHAT or credential(profile["config"])["ready"],
            f"Sign in to {profile['name']} in Settings before using its models.", 409)
    cfg["model"] = names[0]
    if cfg.get("gateway"):
        cfg.update(session.gateway_route(names[0], cfg["gateway"]))
    cfg["model_defaults"] = {k: cfg.get(k) for k in ("reasoning_effort", "context_window", "max_output_tokens",
                                                     "image_max_bytes", "request_extra", "service_tier")}
    if effort and not cfg.get("model_options"):
        cfg["reasoning_effort"] = effort
    cfg.update(session.model_changes(cfg, names[0]))
    # Persistent, say, is one service's mode: what the session had becomes the nearest level this model takes.
    cfg["reasoning_effort"] = session.fit_effort(cfg.get("reasoning_effort"), session.model_efforts(cfg, names[0]))
    keys = (*session.CONNECTION_SETTINGS, "accounts", "model_defaults", "connection_id")
    return {k: cfg[k] for k in keys if cfg.get(k) is not None}, [k for k in keys if cfg.get(k) is None]


def move_session(agent: Any, changes: dict, removed: list[str]) -> bool:
    """Point a running session at another saved connection, between turns. Another API format converts the
    transcript, as a gateway's /model switch does. The same format only changes where requests go: reasoning the new
    service rejects is removed by the runtime's own recovery. Returns whether the transcript was converted."""
    before, provider = agent.cfg.get("connection_id"), changes["provider"]
    converted = provider != agent.provider.name
    if converted:
        agent.switch_api(changes["model"], provider,
                         **{k: v for k, v in changes.items() if k not in ("model", "provider")})
    else:
        if hasattr(agent.provider, "close"):
            agent.provider.close()                       # a connection kept open belongs to the old address
        agent.provider = providers.get(provider)
        agent.cfg.update(changes)
        agent.request_ends = []                          # cache points of the old service
        agent._last_wire, agent._keepalive_off = None, False
    for key in removed:
        agent.cfg.pop(key, None)
    agent.journal("connection_switch", model=changes["model"], before=before, after=changes["connection_id"])
    return converted


def write_session_route(path: Path, changes: dict, removed: list[str]) -> None:
    cfg = json.loads(osutil.read_text(path))
    cfg.update(changes)
    for key in removed:
        cfg.pop(key, None)
    session._atomic_write_json(path, cfg)


def models(request: dict, cwd: Path) -> dict:
    from freehand import ui
    cfg = picker_config(request.get("id"), cwd)
    try:
        names = ui.list_models(cfg)
        cache = session.models_cache().get("models") or {}
        catalog = cfg.get("model_catalog") or {}
        return {"models": names, "current": cfg.get("model"),
                "metadata": {name: {**session.model_metadata(name, cache=cache), **catalog_entry(catalog.get(name))}
                             for name in names}}
    except Exception as exc:
        code, message = discovery_error(exc)
        raise WorkbenchError(message, 502, code="discovery_" + code) from None


class DiscoveryGuidance(LookupError):
    """Freehand's own model-discovery advice, rather than an untrusted service error."""


def discovery_error(exc: Exception) -> tuple[str, str]:
    if isinstance(exc, DiscoveryGuidance):
        return "credentials", str(exc)
    # Only known categories and numeric status codes leave the server: third-party text can contain credentials.
    status = exc.code if isinstance(exc, urllib.error.HTTPError) else getattr(exc, "status_code", None)
    if type(status) is int:
        if status == 401:
            return "unauthorized", "Authentication failed (HTTP 401). Check the API key or sign in again."
        if status == 403:
            return "forbidden", "Access denied (HTTP 403). Check this credential's permissions."
        if status in (404, 405):
            return "unsupported", (f"Model list endpoint not found or unsupported (HTTP {status}). "
                                   "Check the address; a model ID can still be entered manually.")
        if status in (408, 504):
            return "timeout", "Connection check timed out. Try again later."
        return "http", f"The service could not list models (HTTP {status}). Try again later."
    reason = exc.reason if isinstance(exc, urllib.error.URLError) else exc
    if isinstance(reason, TimeoutError) or type(reason).__name__ == "APITimeoutError":
        return "timeout", "Connection check timed out. Try again later."
    if isinstance(exc, (auth.NeedLogin, LookupError)):
        return "credentials", "Credentials are unavailable. Check the key variable or sign in again."
    if isinstance(exc, auth.AuthError):
        return "signin", "Could not refresh the sign-in. Check the network or sign in again."
    if isinstance(exc, (urllib.error.URLError, ConnectionError, OSError)) or type(exc).__name__ == "APIConnectionError":
        return "network", "Could not reach the service. Check the address, network and TLS certificates."
    return "unknown", ("Could not load models. This service may not support model discovery; "
                       "a model ID can still be entered manually.")


SCENE_TEMPLATES: list[dict[str, str]] = [
    {
        "id": "economy",
        "tag": "economy",
        "name": "Daily Economy",
        "name_zh": "省钱日常",
        "description": "Fast, low-cost model for everyday questions, scripts and quick edits.",
        "description_zh": "轻量高性价比模型，适合日常问答、脚本和快速修改。",
        "reasoning_effort": "low",
    },
    {
        "id": "deep-code",
        "tag": "deep",
        "name": "Deep Refactor",
        "name_zh": "深度重构",
        "description": "High-reasoning model for complex debugging, architecture and refactoring.",
        "description_zh": "强推理模型配高推理强度，适合复杂排错、架构设计与大型重构。",
        "reasoning_effort": "high",
    },
    {
        "id": "vision",
        "tag": "vision",
        "name": "Vision & UI Debug",
        "name_zh": "看图调试",
        "description": "Vision-capable model for screenshots, UI layout review and visual bugs.",
        "description_zh": "支持识图的视觉模型，适合截图排错、报错弹窗识别与前端界面调整。",
        "reasoning_effort": "medium",
    },
    {
        "id": "local-offline",
        "tag": "local",
        "name": "Offline Local",
        "name_zh": "纯离线本地",
        "description": "Ollama or LM Studio local endpoint so code never leaves your computer.",
        "description_zh": "Ollama / LM Studio 本地模型，断网可用且代码不出本机。",
        "reasoning_effort": "",
    },
]
MAX_SCENE_PROFILES = 20


def list_profiles(data: dict | None = None) -> dict:
    """Return user-managed scene profiles enriched with resolved connection names."""
    settings = data if isinstance(data, dict) else materialize(session.read_settings())
    conns = settings.get("connections") if isinstance(settings.get("connections"), dict) else {}
    raw = settings.get("scene_profiles")
    items = []
    for entry in raw if isinstance(raw, list) else []:
        if not isinstance(entry, dict) or not entry.get("id") or not entry.get("name"):
            continue
        cid = str(entry.get("connection_id") or "")
        fb_id = str(entry.get("fallback_connection_id") or "")
        conn = conns.get(cid)
        fb = conns.get(fb_id) if fb_id else None
        items.append({
            "id": str(entry["id"]),
            "name": str(entry["name"]),
            "tag": str(entry.get("tag") or "custom"),
            "description": str(entry.get("description") or ""),
            "connection_id": cid,
            "connection_name": conn["name"] if isinstance(conn, dict) else "",
            "model": str(entry.get("model") or (conn["config"].get("model") if isinstance(conn, dict) else "") or ""),
            "reasoning_effort": str(entry.get("reasoning_effort") or ""),
            "fallback_connection_id": fb_id if fb else "",
            "fallback_name": fb["name"] if isinstance(fb, dict) else "",
            "ready": bool(isinstance(conn, dict) and credential(conn["config"]).get("ready")),
        })
    return {
        "items": items[:MAX_SCENE_PROFILES],
        "active": str(settings.get("active_scene_profile") or ""),
        "templates": SCENE_TEMPLATES,
    }


def mutate_profile(request: dict) -> dict:
    """Create, update, delete, or explicitly apply a Scene Profile."""
    require(isinstance(request, dict), "Invalid scene profile request.")
    op = str(request.get("operation") or "save")
    require(op in ("save", "delete", "apply"), "Unknown scene profile operation.")
    with session._settings_lock():
        data = materialize(session.read_settings())
        conns = data["connections"]
        raw = data.get("scene_profiles")
        profiles: list[dict[str, Any]] = (
            [deepcopy(x) for x in raw if isinstance(x, dict)] if isinstance(raw, list) else []
        )

        if op == "delete":
            pid = str(request.get("id") or "")
            before = len(profiles)
            profiles = [p for p in profiles if p.get("id") != pid]
            require(len(profiles) < before, "Scene profile not found.", 404)
            if data.get("active_scene_profile") == pid:
                data.pop("active_scene_profile", None)
            data["scene_profiles"] = profiles
            session.write_settings(data)
            return list_profiles(data)

        if op == "apply":
            pid = str(request.get("id") or "")
            target = next((p for p in profiles if p.get("id") == pid), None)
            require(target is not None, "Scene profile not found.", 404)
            cid = str(target.get("connection_id") or "")
            require(cid in conns, "The connection linked to this profile no longer exists.", 404)
            cfg = deepcopy(conns[cid]["config"])
            model = str(target.get("model") or "").strip()
            if model:
                cfg["model"] = model
            effort = str(target.get("reasoning_effort") or "").strip()
            if effort:
                cfg["reasoning_effort"] = effort
            fb_id = str(target.get("fallback_connection_id") or "").strip()
            if fb_id and fb_id != cid and fb_id in conns:
                cfg["fallback_connection_id"] = fb_id
            elif "fallback_connection_id" in target and not fb_id:
                cfg.pop("fallback_connection_id", None)
            require(cfg.get("model") or session.DEFAULT_MODELS.get(cfg.get("provider") or providers.RESPONSES),
                    "Set a model on this profile or connection before activating it.")
            conns[cid]["config"] = cfg
            activate(data, cid)
            data["active_scene_profile"] = pid
            session.write_settings(data)
            return {
                "ok": True,
                "applied": target["name"],
                "connection_id": cid,
                "model": data.get("model") or "",
                "reasoning_effort": data.get("reasoning_effort") or "",
                **list_profiles(data),
            }

        # save
        name = str(request.get("name") or "").strip()
        require(0 < len(name) <= 60, "Profile name must be 1 to 60 characters.")
        cid = str(request.get("connection_id") or "").strip()
        require(cid in conns, "Choose a saved connection for this scene profile.", 404)
        fb_id = str(request.get("fallback_connection_id") or "").strip()
        if fb_id:
            require(fb_id != cid, "Fallback connection must be different from the primary connection.")
            require(fb_id in conns, "Selected fallback connection was not found.", 404)
        model = str(request.get("model") or "").strip()[:200]
        effort = str(request.get("reasoning_effort") or "").strip()[:32]
        tag = str(request.get("tag") or "custom").strip()[:24]
        desc = str(request.get("description") or "").strip()[:200]
        pid = str(request.get("id") or "").strip() or uuid.uuid4().hex[:8]
        entry = {
            "id": pid,
            "name": name,
            "tag": tag,
            "description": desc,
            "connection_id": cid,
            "model": model,
            "reasoning_effort": effort,
            "fallback_connection_id": fb_id,
        }
        idx = next((i for i, p in enumerate(profiles) if p.get("id") == pid), None)
        if idx is not None:
            profiles[idx] = entry
        else:
            require(len(profiles) < MAX_SCENE_PROFILES, f"At most {MAX_SCENE_PROFILES} scene profiles are supported.")
            profiles.append(entry)
        data["scene_profiles"] = profiles
        session.write_settings(data)
        return list_profiles(data)
