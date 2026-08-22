from __future__ import annotations

from football_quant.temporal_audit import audit_prediction_payload


def payload():
    return {
        "generated_at_utc": "2026-08-20T18:01:00Z",
        "audit_manifest": {
            "feature_as_of_utc": "2026-08-20T18:00:00Z",
            "sources": {"matches": {"exists": True, "sha256": "abc", "as_of_utc": "2026-08-20T18:00:00Z"}},
        },
        "predictions": [
            {
                "market_snapshot": {"event_id": "one", "commence_time": "2026-08-20T19:00:00Z", "captured_at_utc": "2026-08-20T18:00:00Z"},
                "temporal_integrity": {"training_data_max_utc": "2026-08-19T19:00:00Z"},
            }
        ],
    }


def test_temporal_audit_accepts_strictly_prematch_features():
    report = audit_prediction_payload(payload())
    assert report["ready"] is True
    assert report["failures"] == 0


def test_temporal_audit_rejects_target_leakage():
    value = payload()
    value["predictions"][0]["temporal_integrity"]["training_data_max_utc"] = "2026-08-20T18:00:00Z"
    report = audit_prediction_payload(value)
    assert report["ready"] is False
    assert any(row["name"] == "target_leakage" for row in report["checks"])


def test_temporal_audit_marks_missing_legacy_timestamps():
    report = audit_prediction_payload({"predictions": []})
    assert report["failures"] == 1
    assert report["warnings"] == 1
    assert report["controlled_warnings"] == 1
    assert report["actionable_warnings"] == 0


def test_temporal_audit_rejects_feature_after_declared_cutoff():
    value = payload()
    value["predictions"][0]["temporal_integrity"]["feature_timestamps"] = {
        "fpl_captured_at_utc": "2026-08-20T18:00:01Z"
    }

    report = audit_prediction_payload(value)

    assert report["ready"] is False
    assert any(
        row["name"] == "feature_fpl_captured_at_utc"
        and "feature cutoff" in row["detail"]
        for row in report["checks"]
    )


def test_temporal_audit_warns_for_late_zero_weight_fpl_context():
    value = payload()
    value["predictions"][0]["prematch_context"] = {
        "availability_adjustment_applied": False
    }
    value["predictions"][0]["temporal_integrity"]["feature_timestamps"] = {
        "fpl_captured_at_utc": "2026-08-20T18:00:01Z"
    }

    report = audit_prediction_payload(value)

    assert report["ready"] is True
    assert report["failures"] == 0
    assert report["controlled_warnings"] == 1
    assert report["actionable_warnings"] == 0
    assert any(
        row["name"] == "feature_fpl_captured_at_utc"
        and row["status"] == "warn"
        and "weight was zero" in row["detail"]
        for row in report["checks"]
    )
