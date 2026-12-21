"""Token pricing, domestic CNY rate table, and user-configurable billing preferences."""
from __future__ import annotations

from typing import Any

from freehand import session
from freehand.runtime.agent import PRICING, base_model, cached_pricing
from freehand.workbench import require

DEFAULT_USD_CNY_RATE = 7.25

# CNY per 1M tokens (input, cached_input, output) for common Chinese domestic models absent from PRICING.
# Used for local workbench cost estimation only; never alters the runtime agent loop.
DOMESTIC_CNY_PER_M: dict[str, tuple[float, float, float]] = {
    "deepseek-v3": (2.0, 0.5, 8.0),
    "deepseek-r1": (4.0, 1.0, 16.0),
    "qwen-max": (2.4, 0.6, 9.6),
    "qwen-plus": (0.8, 0.2, 2.0),
    "qwen-turbo": (0.3, 0.1, 0.6),
    "qwen-vl-max": (3.0, 1.0, 9.0),
    "qwen-vl-plus": (1.5, 0.5, 4.5),
    "qwen2.5-72b-instruct": (4.0, 1.0, 12.0),
    "qwen3-235b-a22b": (2.0, 0.5, 8.0),
    "qwen3-32b": (1.0, 0.3, 4.0),
    "glm-4-plus": (5.0, 1.0, 5.0),
    "glm-4-air": (0.5, 0.1, 0.5),
    "glm-4v-plus": (4.0, 1.0, 4.0),
    "moonshot-v1-8k": (2.0, 0.5, 10.0),
    "moonshot-v1-32k": (5.0, 1.2, 20.0),
    "moonshot-v1-128k": (10.0, 2.5, 30.0),
    "kimi-k2": (4.0, 1.0, 16.0),
    "doubao-1.5-pro-32k": (0.8, 0.2, 2.0),
    "doubao-1.5-vision-pro-32k": (3.0, 0.8, 9.0),
    "doubao-seed-1.6": (0.8, 0.2, 2.0),
    "hunyuan-turbos-latest": (0.8, 0.2, 2.0),
    "hunyuan-t1-latest": (1.0, 0.25, 4.0),
    "hunyuan-vision": (3.0, 0.8, 9.0),
    "ernie-4.5-turbo-128k": (0.8, 0.2, 3.2),
    "ernie-x1-turbo-32k": (1.0, 0.25, 4.0),
    "step-2-16k": (38.0, 10.0, 120.0),
    "step-1v-8k": (5.0, 1.0, 20.0),
    "yi-lightning": (0.99, 0.25, 0.99),
    "baichuan4-turbo": (15.0, 4.0, 15.0),
    "generalv3.5": (1.5, 0.4, 3.0),
    "minimax-text-01": (1.0, 0.25, 8.0),
}


def usage_settings() -> dict[str, Any]:
    raw = session.load_settings().get("usage_billing")
    data = raw if isinstance(raw, dict) else {}
    currency = data.get("currency")
    if currency not in ("CNY", "USD", "BOTH"):
        currency = None
    rate = data.get("usd_cny_rate")
    if type(rate) not in (int, float) or not (0.1 <= float(rate) <= 100.0):
        rate = DEFAULT_USD_CNY_RATE
    custom_raw = data.get("custom_pricing")
    custom: dict[str, dict[str, Any]] = {}
    if isinstance(custom_raw, dict):
        for model, entry in custom_raw.items():
            if isinstance(model, str) and model.strip() and isinstance(entry, dict):
                cur = entry.get("currency") if entry.get("currency") in ("CNY", "USD") else "CNY"
                inp = float(entry.get("input_per_m") or 0)
                out = float(entry.get("output_per_m") or 0)
                cached = float(entry.get("cached_per_m") if entry.get("cached_per_m") is not None else inp)
                if inp >= 0 and out >= 0 and cached >= 0:
                    custom[model.strip()] = {
                        "input_per_m": inp,
                        "cached_per_m": cached,
                        "output_per_m": out,
                        "currency": cur,
                    }
    return {"currency": currency, "usd_cny_rate": round(float(rate), 4), "custom_pricing": custom}


def save_usage_settings(request: dict[str, Any]) -> dict[str, Any]:
    require(isinstance(request, dict), "Invalid usage settings.")
    current = usage_settings()
    if "currency" in request:
        cur = request["currency"]
        require(cur in (None, "CNY", "USD", "BOTH"), "Currency must be CNY, USD or BOTH.")
        current["currency"] = cur
    if "usd_cny_rate" in request:
        rate = request["usd_cny_rate"]
        require(type(rate) in (int, float) and 0.1 <= float(rate) <= 100.0,
                "Exchange rate must be between 0.1 and 100.")
        current["usd_cny_rate"] = round(float(rate), 4)
    if "custom_pricing" in request:
        raw_map = request["custom_pricing"]
        require(isinstance(raw_map, dict) and len(raw_map) <= 200, "Custom pricing accepts up to 200 models.")
        cleaned: dict[str, dict[str, Any]] = {}
        for model, entry in raw_map.items():
            require(isinstance(model, str) and 0 < len(model.strip()) <= 200, "Invalid model ID in custom pricing.")
            if entry is None:
                continue
            require(isinstance(entry, dict), "Each custom pricing entry must be an object.")
            cur = entry.get("currency", "CNY")
            require(cur in ("CNY", "USD"), "Custom price currency must be CNY or USD.")
            for field in ("input_per_m", "output_per_m"):
                val = entry.get(field)
                require(type(val) in (int, float) and 0 <= float(val) <= 100_000,
                        f"{field} must be between 0 and 100000.")
            cached = entry.get("cached_per_m", entry["input_per_m"])
            require(type(cached) in (int, float) and 0 <= float(cached) <= 100_000,
                    "cached_per_m must be between 0 and 100000.")
            cleaned[model.strip()] = {
                "input_per_m": float(entry["input_per_m"]),
                "cached_per_m": float(cached),
                "output_per_m": float(entry["output_per_m"]),
                "currency": cur,
            }
        current["custom_pricing"] = cleaned
    if "model" in request:
        model = request.get("model")
        require(isinstance(model, str) and 0 < len(model.strip()) <= 200, "Invalid model ID.")
        key = model.strip()
        if request.get("remove"):
            current["custom_pricing"].pop(key, None)
        else:
            cur = request.get("price_currency", "CNY")
            require(cur in ("CNY", "USD"), "Price currency must be CNY or USD.")
            inp = request.get("input_per_m")
            out = request.get("output_per_m")
            cached = request.get("cached_per_m", inp)
            for label, val in (("input_per_m", inp), ("output_per_m", out), ("cached_per_m", cached)):
                require(type(val) in (int, float) and 0 <= float(val) <= 100_000,
                        f"{label} must be between 0 and 100000.")
            current["custom_pricing"][key] = {
                "input_per_m": float(inp),
                "cached_per_m": float(cached),
                "output_per_m": float(out),
                "currency": cur,
            }
            require(len(current["custom_pricing"]) <= 200, "Custom pricing accepts up to 200 models.")
    with session._settings_lock():
        settings = session.read_settings()
        settings["usage_billing"] = current
        session.write_settings(settings)
    return current


def _domestic_rates_cny(model: str) -> tuple[float, float, float] | None:
    low = model.strip().lower()
    slug = low.rsplit("/", 1)[-1].split(":", 1)[0]
    for candidate in (low, slug, base_model(model).lower()):
        if candidate in DOMESTIC_CNY_PER_M:
            return DOMESTIC_CNY_PER_M[candidate]
    for prefix, rates in DOMESTIC_CNY_PER_M.items():
        if slug.startswith(prefix):
            return rates
    return None


def compute_cost(
    model: str | None,
    inp: int,
    cached: int,
    written: int,
    out: int,
    *,
    recorded_usd: float | None = None,
    recorded_known: bool = True,
    billing: dict[str, Any] | None = None,
) -> tuple[float, float, bool]:
    """Return (cost_usd, cost_cny, cost_known) for a session or aggregate."""
    cfg = billing if billing is not None else usage_settings()
    rate = float(cfg.get("usd_cny_rate") or DEFAULT_USD_CNY_RATE)
    custom = cfg.get("custom_pricing") or {}
    name = str(model or "").strip()
    plain = max(inp - cached - written, 0)

    # 1. Explicit user custom price takes top priority.
    override = custom.get(name) or custom.get(base_model(name)) if name else None
    if override:
        raw_cost = (
            plain * (override["input_per_m"] / 1e6)
            + cached * (override["cached_per_m"] / 1e6)
            + written * (override["input_per_m"] / 1e6)
            + out * (override["output_per_m"] / 1e6)
        )
        if override["currency"] == "CNY":
            return raw_cost / rate, raw_cost, True
        return raw_cost, raw_cost * rate, True

    # 2. Session already recorded a known USD cost.
    if recorded_known and recorded_usd is not None and recorded_usd > 0:
        return float(recorded_usd), float(recorded_usd) * rate, True

    # 3. Runtime built-in USD pricing or models.json cache.
    pr = PRICING.get(name) or PRICING.get(base_model(name)) or cached_pricing(name) if name else None
    if pr:
        usd = (
            plain * pr["input"]
            + cached * pr["cached_input"]
            + written * pr.get("cache_write", pr["input"])
            + out * pr["output"]
        )
        return usd, usd * rate, True

    # 4. Built-in Chinese domestic CNY pricing table.
    dom = _domestic_rates_cny(name) if name else None
    if dom:
        inp_cny, cached_cny, out_cny = dom
        cny = (plain + written) * (inp_cny / 1e6) + cached * (cached_cny / 1e6) + out * (out_cny / 1e6)
        return cny / rate, cny, True

    if recorded_known and recorded_usd == 0 and (inp == 0 and out == 0):
        return 0.0, 0.0, True
    return 0.0, 0.0, False
