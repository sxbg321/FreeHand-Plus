"""Build the session rows shared by Usage and Activity."""
from __future__ import annotations

import json
from typing import Any

from freehand import ui, workbench_state
from freehand.plus import pricing
from freehand.workbench import locked, read_json


def overview(hub: Any) -> dict:
    billing = pricing.usage_settings()
    rows = []
    seen = json.loads(workbench_state.read().get("freehand.seen", "{}"))
    for s in hub.listed_sessions():
        row = hub.row(s)
        meta = s.get("meta") or {}
        row["busy"] = row["busy"] or locked(s["path"])
        ended = read_json(s["path"] / ".state" / "workbench.json")
        outcome = ended.get("outcome")
        state = outcome or meta.get("status", "")
        if not row["busy"] and meta.get("status") == "running":
            state = "interrupted"
        config = read_json(s["path"] / "config.json")
        service = ui.service_text(config, str(meta.get("auth") or ""))
        inp = int(meta.get("input_tokens") or 0)
        cached = int(meta.get("cached_tokens") or 0)
        cache_write = int(meta.get("cache_write_tokens") or 0)
        out = int(meta.get("output_tokens") or 0)
        model_name = str(config.get("model") or "")
        cost_usd, cost_cny, cost_known = pricing.compute_cost(
            model_name, inp, cached, cache_write, out,
            recorded_usd=float(meta.get("cost_usd") or 0),
            recorded_known=bool(meta.get("cost_known", True)),
            billing=billing,
        )
        row.update({"updated": s["updated"], "cost": cost_usd, "cost_cny": cost_cny,
                    "cost_known": cost_known, "model": model_name,
                    # a plan is not billed by the token: its cost is what the same use would cost by key
                    "service": service, "plan": service in ui.PLAN_SERVICES,
                    "input": inp, "cached": cached, "cache_write": cache_write,
                    "output": out, "total_tokens": inp + out,
                    "model_calls": int(meta.get("model_calls") or 0),
                    "status": state, "seen": seen.get(s["id"], 0),
                    "summary": str(ended.get("summary") or "") if outcome == state else ""})
        c = hub.controllers.get(s["id"])
        if row["busy"]:                         # for Activity: since when, and what it is at now
            live = (c.agent.meta if c else None) or meta
            row.update({"since": (c and (c.asked_at or c.elsewhere_since)) or s.get("asked") or s["updated"],
                        "doing": c.doing if c and c.busy else None,
                        "steps": live.get("model_calls", 0), "commands": live.get("bash_calls", 0)})
        rows.append(row)
    return {"items": rows, "billing": billing,
            "note": "Local session estimates, not a provider bill or remaining subscription quota."}
