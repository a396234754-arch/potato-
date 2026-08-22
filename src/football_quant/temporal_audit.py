"""Point-in-time and target-leakage audits for saved prediction artifacts."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pandas as pd


def _time(value: Any) -> pd.Timestamp | None:
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    try:
        result = pd.Timestamp(value)
    except (TypeError, ValueError):
        return None
    if result.tzinfo is None:
        result = result.tz_localize("UTC")
    return result.tz_convert("UTC")


def _check(
    checks: list[dict[str, Any]],
    name: str,
    status: str,
    detail: str,
    event_id: str | None = None,
    *,
    controlled: bool = False,
) -> None:
    checks.append(
        {
            "name": name,
            "status": status,
            "detail": detail,
            "event_id": event_id,
            "controlled": controlled,
        }
    )


def audit_prediction_payload(payload: dict[str, Any], *, source: Path | None = None) -> dict[str, Any]:
    checks: list[dict[str, Any]] = []
    generated = _time(payload.get("generated_at_utc"))
    if generated is None:
        _check(checks, "generated_at", "fail", "missing or invalid generated_at_utc")
    manifest = payload.get("audit_manifest") or {}
    feature_as_of = _time(manifest.get("feature_as_of_utc"))
    if feature_as_of is None:
        _check(
            checks,
            "feature_as_of",
            "warn",
            "legacy artifact has no feature_as_of_utc",
            controlled=True,
        )
    for name, record in (manifest.get("sources") or {}).items():
        if not isinstance(record, dict):
            _check(checks, f"source_{name}", "fail", "invalid source record")
            continue
        as_of = _time(record.get("as_of_utc"))
        if record.get("exists") and as_of is None:
            _check(checks, f"source_{name}", "fail", "existing source is missing captured_at/as_of")
        if as_of is not None and generated is not None and as_of > generated:
            _check(checks, f"source_{name}", "fail", "source as_of is later than prediction generation")
        if record.get("exists") and not record.get("sha256"):
            _check(checks, f"source_{name}", "fail", "source hash is missing")
    for row in payload.get("predictions") or []:
        market = row.get("market_snapshot") or {}
        event_id = str(market.get("event_id") or "") or None
        kickoff = _time(market.get("commence_time"))
        captured = _time(market.get("captured_at_utc") or payload.get("odds_captured_at_utc"))
        if kickoff is None:
            _check(checks, "kickoff", "fail", "missing or invalid kickoff", event_id)
            continue
        if captured is None:
            _check(
                checks,
                "odds_capture",
                "warn",
                "legacy artifact has no odds capture timestamp",
                event_id,
                controlled=True,
            )
        elif captured >= kickoff:
            _check(checks, "odds_capture", "fail", "odds were captured at or after kickoff", event_id)
        if generated is not None and generated >= kickoff:
            _check(checks, "generation_cutoff", "fail", "prediction was generated at or after kickoff", event_id)
        if feature_as_of is not None and feature_as_of >= kickoff:
            _check(checks, "feature_cutoff", "fail", "feature cutoff is at or after kickoff", event_id)
        temporal = row.get("temporal_integrity") or {}
        prematch = row.get("prematch_context") or {}
        training_max = _time(temporal.get("training_data_max_utc"))
        if training_max is not None and feature_as_of is not None and training_max >= feature_as_of:
            _check(checks, "target_leakage", "fail", "training data reaches or exceeds feature cutoff", event_id)
        for name, value in (temporal.get("feature_timestamps") or {}).items():
            timestamp = _time(value)
            if timestamp is not None and feature_as_of is not None and timestamp > feature_as_of:
                non_decision_fpl = (
                    name == "fpl_captured_at_utc"
                    and prematch.get("availability_adjustment_applied") is False
                )
                _check(
                    checks,
                    f"feature_{name}",
                    "warn" if non_decision_fpl else "fail",
                    (
                        "feature timestamp is later than the feature cutoff but its calibrated weight was zero"
                        if non_decision_fpl
                        else "feature timestamp is later than the feature cutoff"
                    ),
                    event_id,
                    controlled=non_decision_fpl,
                )
            if timestamp is not None and generated is not None and timestamp > generated:
                _check(checks, f"feature_{name}", "fail", "feature timestamp is later than prediction generation", event_id)
            if timestamp is not None and timestamp >= kickoff:
                _check(checks, f"feature_{name}", "fail", "feature timestamp is at or after kickoff", event_id)
    failures = sum(row["status"] == "fail" for row in checks)
    warnings = sum(row["status"] == "warn" for row in checks)
    controlled_warnings = sum(
        row["status"] == "warn" and row.get("controlled", False) for row in checks
    )
    return {
        "source": None if source is None else str(source),
        "ready": failures == 0,
        "failures": failures,
        "warnings": warnings,
        "controlled_warnings": controlled_warnings,
        "actionable_warnings": warnings - controlled_warnings,
        "checks": checks,
    }


def audit_prediction_tree(root: Path) -> dict[str, Any]:
    artifacts = []
    invalid_files = 0
    for source in sorted(root.glob("*/*.json")):
        try:
            payload = json.loads(source.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            invalid_files += 1
            continue
        artifacts.append(audit_prediction_payload(payload, source=source))
    failures = invalid_files + sum(item["failures"] for item in artifacts)
    warnings = sum(item["warnings"] for item in artifacts)
    controlled_warnings = sum(item["controlled_warnings"] for item in artifacts)
    return {
        "schema_version": 1,
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "artifacts": len(artifacts),
        "invalid_files": invalid_files,
        "failures": failures,
        "warnings": warnings,
        "controlled_warnings": controlled_warnings,
        "actionable_warnings": warnings - controlled_warnings,
        "ready": failures == 0,
        "results": artifacts,
    }
