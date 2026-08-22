from __future__ import annotations

import json
from types import SimpleNamespace

import pandas as pd
import pytest

import football_quant.batch as batch


def test_predict_odds_snapshot_builds_market_ready_report(tmp_path, monkeypatch):
    source = tmp_path / "odds.json"
    source.write_text(
        json.dumps(
            {
                "captured_at_utc": "2026-08-19T19:00:00Z",
                "horizon": "24h",
                "leagues": {
                    "epl": {
                        "eligible_summaries": [
                            {
                                "event_id": "one",
                                "commence_time": "2026-08-20T19:00:00Z",
                                "home_team": "Arsenal FC",
                                "away_team": "Chelsea FC",
                                "best_available_odds": {"home": 2.1, "draw": 3.5, "away": 4.0},
                                "consensus_probabilities": {"home": 0.48, "draw": 0.29, "away": 0.23},
                                "timing_error_seconds": 0,
                                "bookmaker_count": 3,
                            }
                        ]
                    }
                },
            }
        ),
        encoding="utf-8",
    )
    matches = pd.DataFrame(
        [
            {
                "date": f"2025-01-{day:02d}",
                "home_team": "Arsenal",
                "away_team": "Chelsea",
                "goals_home": 1,
                "goals_away": 0,
            }
            for day in range(1, 7)
        ]
        + [
            {
                "date": "2026-08-20T20:00:00Z",
                "home_team": "Arsenal",
                "away_team": "Chelsea",
                "goals_home": 9,
                "goals_away": 9,
            }
        ]
    )
    prediction = SimpleNamespace(
        home=0.5,
        draw=0.3,
        away=0.2,
        to_dict=lambda: {"home_team": "Arsenal", "away_team": "Chelsea", "home": 0.5, "draw": 0.3, "away": 0.2},
    )
    fitted = {}

    def fake_fit(frame, xi=0.001):
        fitted["rows"] = len(frame)
        fitted["xi"] = xi
        return object()

    monkeypatch.setattr(batch, "fit_model", fake_fit)
    monkeypatch.setattr(batch, "load_xg", lambda _: pd.DataFrame())
    monkeypatch.setattr(batch, "load_clubelo_history", lambda _: pd.DataFrame())
    monkeypatch.setattr(batch, "load_clubelo", lambda _: pd.DataFrame())
    monkeypatch.setattr(batch, "predict_hybrid_1x2", lambda *args, **kwargs: prediction)

    result = batch.predict_odds_snapshot(
        source,
        matches,
        tmp_path / "xg.csv",
        tmp_path / "history.csv",
        tmp_path / "snapshot.csv",
        bankroll=1000,
        xi=0.002,
        xg_alpha=0.9,
        elo_weight=0.2,
    )
    assert result["prediction_count"] == 1
    row = result["predictions"][0]
    assert row["model_kind"] == "dixon-coles-hybrid"
    assert row["market_snapshot"]["event_id"] == "one"
    assert row["market"]["bankroll"] == 1000
    assert row["probability_layers"]["team_model"]["home"] == 0.5
    assert row["probability_layers"]["market_consensus"]["home"] == 0.48
    assert row["probability_layers"]["blended"]["home"] < 0.5
    assert "schedule" in row["prematch_context"]
    assert row["temporal_integrity"]["feature_as_of_utc"] == "2026-08-19T19:00:00+00:00"
    assert result["audit_manifest"]["capture_timestamp_source"] == "snapshot"
    assert result["model_config"] == {"xi": 0.002, "xg_alpha": 0.9, "elo_weight": 0.2}
    assert fitted["rows"] == 6
    assert fitted["xi"] == 0.002


def test_predict_odds_snapshot_rejects_invalid_payload(tmp_path):
    source = tmp_path / "bad.json"
    source.write_text("{}", encoding="utf-8")
    with pytest.raises(batch.BatchPredictionError, match="invalid"):
        batch.predict_odds_snapshot(
            source,
            pd.DataFrame(),
            tmp_path / "xg.csv",
            tmp_path / "history.csv",
            tmp_path / "snapshot.csv",
        )


def test_save_batch_predictions_refuses_overwrite(tmp_path):
    payload = {
        "generated_at_utc": "2026-08-19T19:00:00+00:00",
        "horizon": "24h",
        "predictions": [],
        "audit_manifest": {"sources": {}},
    }
    destination = batch.save_batch_predictions(payload, tmp_path / "reports" / "predictions")
    assert destination.is_file()
    with pytest.raises(FileExistsError):
        batch.save_batch_predictions(payload, tmp_path / "reports" / "predictions")
