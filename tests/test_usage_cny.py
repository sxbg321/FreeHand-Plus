"""Offline tests for token usage statistics, domestic CNY pricing, and custom billing rates."""
from __future__ import annotations

import json
import pytest

from freehand import pricing, session, stats
from freehand.workbench import WorkbenchError
from test_server import Client


def test_domestic_cny_pricing_and_custom_overrides():
    usd, cny, known = pricing.compute_cost(
        "qwen-max", inp=1_000_000, cached=200_000, written=0, out=500_000,
        recorded_usd=0.0, recorded_known=False,
        billing={"usd_cny_rate": 7.2, "custom_pricing": {}},
    )
    # 800k plain * 2.4 + 200k cached * 0.6 + 500k output * 9.6 = 1.92 + 0.12 + 4.80 = 6.84 CNY
    assert known is True
    assert round(cny, 4) == 6.84
    assert round(usd, 4) == round(6.84 / 7.2, 4)

    # Custom CNY override beats built-in tables.
    saved = pricing.save_usage_settings({
        "currency": "CNY",
        "usd_cny_rate": 7.5,
        "model": "my-private-model",
        "price_currency": "CNY",
        "input_per_m": 10.0,
        "output_per_m": 20.0,
    })
    assert saved["currency"] == "CNY" and saved["usd_cny_rate"] == 7.5
    usd2, cny2, known2 = pricing.compute_cost(
        "my-private-model", inp=500_000, cached=0, written=0, out=250_000,
        recorded_usd=0.0, recorded_known=False, billing=saved,
    )
    assert known2 is True
    assert round(cny2, 4) == 10.0
    assert round(usd2, 4) == round(10.0 / 7.5, 4)

    for bad in (
        {"currency": "EUR"},
        {"usd_cny_rate": 0},
        {"usd_cny_rate": 500},
        {"model": "m", "input_per_m": -1, "output_per_m": 1},
    ):
        with pytest.raises(WorkbenchError):
            pricing.save_usage_settings(bad)


def test_workbench_usage_api_reports_tokens_and_cny_costs(tmp_path):
    client = Client(tmp_path / "project")
    try:
        sid = session.create(tmp_path / "project", interactive=True).name
        sdir = session.sessions_dir() / sid
        cfg = json.loads((sdir / "config.json").read_text(encoding="utf-8"))
        cfg["model"] = "deepseek-v3"
        (sdir / "config.json").write_text(json.dumps(cfg), encoding="utf-8")
        meta = {
            "turn": 1,
            "model_calls": 4,
            "input_tokens": 500_000,
            "cached_tokens": 100_000,
            "cache_write_tokens": 0,
            "output_tokens": 100_000,
            "cost_usd": 0.0,
            "cost_known": False,
            "status": "done",
        }
        (sdir / ".state").mkdir(exist_ok=True)
        (sdir / ".state" / "meta.json").write_text(json.dumps(meta), encoding="utf-8")
        (sdir / "transcript.json").write_text(
            json.dumps([{"type": "message", "role": "user", "content": "hi"}]), encoding="utf-8"
        )

        code, updated = client.request("/api/workbench/usage-settings", {"currency": "CNY", "usd_cny_rate": 7.25})
        assert code == 200 and updated["currency"] == "CNY"

        code, data = client.request("/api/workbench/usage")
        assert code == 200
        assert data["billing"]["currency"] == "CNY" and data["billing"]["usd_cny_rate"] == 7.25
        row = next(item for item in data["items"] if item["id"] == sid)
        assert row["input"] == 500_000 and row["cached"] == 100_000 and row["output"] == 100_000
        assert row["total_tokens"] == 600_000 and row["model_calls"] == 4
        # deepseek-v3: 400k * 2.0 + 100k * 0.5 + 100k * 8.0 = 0.80 + 0.05 + 0.80 = 1.65 CNY
        assert row["cost_known"] is True
        assert round(row["cost_cny"], 4) == 1.65
        assert round(row["cost"] * 7.25, 4) == 1.65
    finally:
        client.close()


def test_stats_report_supports_cny_and_both_currencies():
    totals = {"Freehand|gpt-6.1-sol": stats.Totals(sessions={"s1"}, calls=3, input=1_000_000,
                                                    cached=500_000, output=100_000, cost=2.0)}
    cny_rows = stats.report(totals, by_model=True, currency="CNY", rate=7.25)
    assert "¥14.50" in cny_rows[1]
    both_rows = stats.report(totals, by_model=True, currency="BOTH", rate=7.25)
    assert "¥14.50 ($2.00)" in both_rows[1]
