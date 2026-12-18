"""Lightweight smoke test for the MarketSim benchmark suite."""
from __future__ import annotations

import json
from pathlib import Path

from benchmarks.run_benchmarks import main as run_bench_main


def test_benchmarks_quick_smoke(tmp_path: Path) -> None:
    out_json = tmp_path / "results.json"
    out_md = tmp_path / "REPORT.md"

    rc = run_bench_main(["--quick", "--out-json", str(out_json), "--out-md", str(out_md)])
    assert rc == 0
    assert out_json.exists()
    assert out_md.exists()

    data = json.loads(out_json.read_text(encoding="utf-8"))
    for section in (
        "meta",
        "calm_stylized_facts",
        "crisis_calibration",
        "circuit_breaker_ab",
        "invariants",
        "performance",
    ):
        assert section in data

    assert data["invariants"]["all_pass"] is True
    assert data["invariants"]["pure_ai_zero_oracle"]["pass"] is True
    assert data["invariants"]["moc_closing_cross"]["pass"] is True
    assert data["invariants"]["determinism"]["pass"] is True
    assert data["performance"]["ticks_per_sec"] > 0
    assert data["performance"]["ws_delta_kb"] < data["performance"]["ws_full_kb"]

    md = out_md.read_text(encoding="utf-8")
    assert "zero live LLM API spend" in md
    assert "Calm-Market Stylized Facts" in md
