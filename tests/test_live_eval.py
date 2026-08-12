from __future__ import annotations

import json
import math

import pandas as pd
import pytest

from football_quant.live_eval import evaluate_saved_predictions


def test_evaluate_saved_predictions_settles_metrics_and_profit(tmp_path):
    root = tmp_path / "predictions" / "24h"
    root.mkdir(parents=True)
    (root / "one.json").write_text(
        json.dumps(
            {
                "horizon": "24h",
                "predictions": [
                    {
                        "home": 0.6,
                        "draw": 0.25,
                        "away": 0.15,
                        "market_snapshot": {
                            "event_id": "event-1",
                            "commence_time": "2026-08-20T19:00:00Z",
                            "provider_home_team": "Arsenal FC",
                            "provider_away_team": "Chelsea FC",
                            "timing_error_seconds": 0,
                        },
                        "market": {
                            "selections": [
                                {"outcome": "home", "stake": 10, "decimal_odds": 2.0}
                            ]
                        },
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    matches = pd.DataFrame(
        [
            {
                "date": "2026-08-20T19:00:00",
                "home_team": "Arsenal",
                "away_team": "Chelsea",
                "goals_home": 2,
                "goals_away": 1,
            }
        ]
    )
    rows, summary = evaluate_saved_predictions(tmp_path / "predictions", matches)
    assert len(rows) == 1
    assert summary["accuracy"] == 1
    assert summary["profit"] == 10
    assert summary["roi"] == 1
    assert summary["log_loss"] == pytest.approx(-math.log(0.6))


def test_evaluate_saved_predictions_handles_no_settled_matches(tmp_path):
    rows, summary = evaluate_saved_predictions(tmp_path, pd.DataFrame(columns=["date", "home_team", "away_team", "goals_home", "goals_away"]))
    assert rows.empty
    assert summary == {"matches": 0, "staked": 0.0, "profit": 0.0, "roi": 0.0}
