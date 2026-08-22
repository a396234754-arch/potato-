from __future__ import annotations

import pandas as pd

from football_quant.metrics import live_metrics_report


def test_live_metrics_split_horizons_and_bootstrap_market_gain():
    frame = pd.DataFrame(
        [
            {"date": "2026-08-01", "horizon": "24h", "actual": "home", "predicted": "home", "p_home": 0.6, "p_draw": 0.2, "p_away": 0.2, "log_loss": 0.51, "brier": 0.24, "market_log_loss": 0.7, "market_brier": 0.3, "stake": 10, "profit": 10, "clv": 0.02},
            {"date": "2026-08-02", "horizon": "30m", "actual": "away", "predicted": "away", "p_home": 0.2, "p_draw": 0.2, "p_away": 0.6, "log_loss": 0.51, "brier": 0.24, "market_log_loss": 0.65, "market_brier": 0.28, "stake": 10, "profit": -10, "clv": None},
        ]
    )
    report = live_metrics_report(frame, bootstrap_samples=20, seed=1)
    assert set(report["horizons"]) == {"overall", "24h", "30m"}
    assert report["horizons"]["overall"]["metrics"]["log_loss_gain_vs_market"] > 0
    assert report["horizons"]["overall"]["metrics"]["max_drawdown"] == 10
    assert "log_loss" in report["horizons"]["overall"]["bootstrap_95_ci"]
    assert report["horizons"]["overall"]["calibration_curve"]["home"]


def test_clv_is_explicitly_unavailable_without_closing_prices():
    frame = pd.DataFrame(
        [{"date": "2026-08-01", "horizon": "24h", "actual": "draw", "predicted": "home", "p_home": 0.4, "p_draw": 0.35, "p_away": 0.25, "log_loss": 1.05, "brier": 0.7, "market_log_loss": None, "market_brier": None, "stake": 0, "profit": 0, "clv": None}]
    )
    metrics = live_metrics_report(frame, bootstrap_samples=0)["horizons"]["24h"]["metrics"]
    assert metrics["mean_clv"] is None
    assert metrics["clv_matches"] == 0


def test_empty_live_metrics_report_is_collecting():
    report = live_metrics_report(pd.DataFrame(), bootstrap_samples=0)
    assert report["horizons"]["overall"]["metrics"]["matches"] == 0
    assert report["horizons"]["overall"]["status"] == "collecting"
