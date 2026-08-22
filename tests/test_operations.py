from __future__ import annotations

from datetime import datetime, timezone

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
