from __future__ import annotations

from datetime import datetime, timezone

import pandas as pd

import football_quant.operations as operations


def test_operations_report_fails_when_latest_log_has_failed_stages(tmp_path, monkeypatch):
    log = tmp_path / "reports" / "scheduled"
    log.mkdir(parents=True)
    (log / "odds-captures.log").write_text("[2026-08-20T00:00:00Z] odds_exit=1 prediction_exit=1\n", encoding="utf-8")
    monkeypatch.setattr(operations, "project_health", lambda root: {"failures": 0, "warnings": 0})
    report = operations.operations_status(tmp_path, now=datetime(2026, 8, 22, tzinfo=timezone.utc))
    capture = next(row for row in report["checks"] if row["name"] == "capture_log")
    assert capture["status"] == "fail"
    assert "odds_exit" in capture["detail"]
    assert report["ready"] is False
    assert report["failures"] >= 1


def test_capture_coverage_requires_prediction_for_each_eligible_event(tmp_path):
    odds = tmp_path / "data" / "odds" / "24h"
    predictions = tmp_path / "reports" / "predictions" / "24h"
    odds.mkdir(parents=True)
    predictions.mkdir(parents=True)
    (odds / "one.json").write_text('{"leagues":{"epl":{"eligible_summaries":[{"event_id":"one"}]}}}', encoding="utf-8")
    check = operations._capture_coverage(tmp_path, "24h")
    assert check["status"] == "fail"
    (predictions / "one.json").write_text('{"predictions":[{"market_snapshot":{"event_id":"one"}}]}', encoding="utf-8")
    assert operations._capture_coverage(tmp_path, "24h")["status"] == "pass"


def test_prediction_latency_rejects_slow_artifact(tmp_path):
    predictions = tmp_path / "reports" / "predictions" / "24h"
    predictions.mkdir(parents=True)
    (predictions / "one.json").write_text(
        '{"generated_at_utc":"2026-08-20T18:20:00Z",'
        '"odds_captured_at_utc":"2026-08-20T18:00:00Z"}',
        encoding="utf-8",
    )

    check = operations._prediction_latency(tmp_path, "24h")

    assert check["status"] == "fail"
    assert "invalid=1" in check["detail"]


def test_prediction_latency_accepts_missing_legacy_fields(tmp_path):
    predictions = tmp_path / "reports" / "predictions" / "24h"
    predictions.mkdir(parents=True)
    (predictions / "legacy.json").write_text(
        '{"generated_at_utc":"2026-08-20T18:20:00Z"}',
        encoding="utf-8",
    )

    check = operations._prediction_latency(tmp_path, "24h")

    assert check["status"] == "pass"
    assert "legacy_missing=1" in check["detail"]


def test_prediction_latency_rejects_missing_current_fields(tmp_path):
    predictions = tmp_path / "reports" / "predictions" / "24h"
    predictions.mkdir(parents=True)
    (predictions / "current.json").write_text(
        '{"generated_at_utc":"2026-08-20T18:20:00Z","audit_manifest":{}}',
        encoding="utf-8",
    )

    check = operations._prediction_latency(tmp_path, "24h")

    assert check["status"] == "fail"
    assert "invalid_missing=1" in check["detail"]


def test_operations_surfaces_project_health_warnings(tmp_path, monkeypatch):
    monkeypatch.setattr(
        operations,
        "project_health",
        lambda root: {
            "failures": 0,
            "warnings": 2,
            "checks": [
                {"name": "xg_freshness", "status": "warn"},
                {"name": "elo_snapshot_freshness", "status": "warn"},
            ],
        },
    )

    report = operations.operations_status(
        tmp_path, now=datetime(2026, 8, 22, tzinfo=timezone.utc)
    )

    health = next(row for row in report["checks"] if row["name"] == "project_health")
    assert health["status"] == "warn"
    assert "xg_freshness" in health["detail"]


def test_settlement_backlog_detects_unmatched_finished_prediction(tmp_path):
    data = tmp_path / "data"
    data.mkdir()
    (data / "epl_matches.csv").write_text(
        "date,home_team,away_team,goals_home,goals_away\n"
        "2026-08-19,Other,Teams,1,0\n",
        encoding="utf-8",
    )
    predictions = tmp_path / "reports" / "predictions" / "24h"
    predictions.mkdir(parents=True)
    (predictions / "one.json").write_text(
        '{"predictions":[{"market_snapshot":{"event_id":"one",'
        '"commence_time":"2026-08-20T19:00:00Z",'
        '"provider_home_team":"Arsenal","provider_away_team":"Chelsea"}}]}',
        encoding="utf-8",
    )

    check = operations._settlement_backlog(
        tmp_path, pd.Timestamp("2026-08-21T12:00:00Z")
    )

    assert check["status"] == "fail"
    assert check["missing_event_ids"] == ["one"]
