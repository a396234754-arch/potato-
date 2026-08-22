from __future__ import annotations

import json

import pandas as pd

import football_quant.replay as replay
from football_quant.provenance import source_record


def test_replay_verifies_hashes_and_probability_layers(tmp_path, monkeypatch):
    files = {}
    for name in ("odds", "matches", "xg", "elo_history", "elo_snapshot"):
        path = tmp_path / f"{name}.json"
        path.write_text("{}", encoding="utf-8")
        files[name] = source_record(path)
    layers = {
        label: {"home": 0.5, "draw": 0.3, "away": 0.2}
        for label in ("team_model", "schedule_adjusted", "context_adjusted", "market_consensus", "blended")
    }
    prediction = {
        "market_snapshot": {"event_id": "one", "commence_time": "2026-08-20T19:00:00Z", "captured_at_utc": "2026-08-20T18:00:00Z"},
        "probability_layers": layers,
        "temporal_integrity": {"training_data_max_utc": "2026-08-19T00:00:00Z"},
    }
    payload = {
        "generated_at_utc": "2026-08-20T18:01:00Z",
        "bankroll": 10000,
        "model_config": {"xi": 0.002, "xg_alpha": 0.9, "elo_weight": 0.2},
        "audit_manifest": {"feature_as_of_utc": "2026-08-20T18:00:00Z", "sources": files},
        "predictions": [prediction],
    }
    source = tmp_path / "prediction.json"
    source.write_text(json.dumps(payload), encoding="utf-8")
    monkeypatch.setattr(replay, "load_matches", lambda _: pd.DataFrame())
    passed = {}

    def fake_predict(*args, **kwargs):
        passed.update(kwargs)
        return {"predictions": [prediction]}

    monkeypatch.setattr(replay, "predict_odds_snapshot", fake_predict)
    report = replay.replay_prediction(source)
    assert report["replayable"] is True
    assert report["matched"] is True
    assert all(report["source_integrity"].values())
    assert passed["xi"] == 0.002
    assert passed["xg_alpha"] == 0.9
    assert passed["elo_weight"] == 0.2


def test_replay_reports_validation_rejection_without_crashing(tmp_path, monkeypatch):
    files = {}
    for name in ("odds", "matches", "xg", "elo_history", "elo_snapshot"):
        path = tmp_path / f"{name}.json"
        path.write_text("{}", encoding="utf-8")
        files[name] = source_record(path)
    source = tmp_path / "prediction.json"
    source.write_text(
        json.dumps(
            {
                "generated_at_utc": "2026-08-20T18:01:00Z",
                "audit_manifest": {
                    "feature_as_of_utc": "2026-08-20T18:00:00Z",
                    "sources": files,
                },
                "predictions": [],
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(replay, "load_matches", lambda _: pd.DataFrame())
    monkeypatch.setattr(
        replay,
        "predict_odds_snapshot",
        lambda *args, **kwargs: (_ for _ in ()).throw(ValueError("late feature")),
    )

    report = replay.replay_prediction(source)

    assert report["replayable"] is False
    assert report["matched"] is False
    assert report["reason"] == "replay rejected: late feature"
    assert all(report["source_integrity"].values())
