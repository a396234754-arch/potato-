"""Verify and replay one immutable saved prediction artifact."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .batch import predict_odds_snapshot
from .data import load_matches
from .provenance import sha256_file
from .temporal_audit import audit_prediction_payload


def _source(record: dict[str, Any]) -> Path:
    archived = record.get("audit_object")
    if archived and Path(str(archived)).is_file():
        return Path(str(archived))
    return Path(str(record["path"]))


def replay_prediction(source: Path, *, tolerance: float = 1e-12) -> dict[str, Any]:
    payload = json.loads(source.read_text(encoding="utf-8"))
    manifest = payload.get("audit_manifest") or {}
    records = manifest.get("sources") or {}
    required = ("odds", "matches", "xg", "elo_history", "elo_snapshot")
    missing = [name for name in required if name not in records or not records[name].get("sha256")]
    if missing:
        return {"source": str(source), "replayable": False, "matched": False, "reason": "missing immutable inputs: " + ", ".join(missing)}
    integrity = {}
    for name, record in records.items():
        if not record.get("sha256"):
            continue
        path = _source(record)
        integrity[name] = path.is_file() and sha256_file(path) == record["sha256"]
    if not all(integrity.values()):
        return {"source": str(source), "replayable": False, "matched": False, "source_integrity": integrity, "reason": "one or more immutable inputs are unavailable or changed"}
    fpl_record = records.get("fpl") or {}
    calibration_record = records.get("calibration") or {}
    model_config = payload.get("model_config") or {}
    try:
        replayed = predict_odds_snapshot(
            _source(records["odds"]),
            load_matches(_source(records["matches"])),
            _source(records["xg"]),
            _source(records["elo_history"]),
            _source(records["elo_snapshot"]),
            matches_source=_source(records["matches"]),
            fpl_source=_source(fpl_record) if fpl_record.get("sha256") else None,
            calibration_source=_source(calibration_record) if calibration_record.get("sha256") else None,
            bankroll=float(payload.get("bankroll") or 0),
            xi=float(model_config.get("xi", 0.001)),
            xg_alpha=float(model_config.get("xg_alpha", 1.0)),
            elo_weight=float(model_config.get("elo_weight", 0.1)),
        )
    except (OSError, KeyError, TypeError, ValueError) as error:
        return {
            "source": str(source),
            "replayable": False,
            "matched": False,
            "source_integrity": integrity,
            "temporal_audit": audit_prediction_payload(payload, source=source),
            "reason": f"replay rejected: {error}",
        }
    original = {str((row.get("market_snapshot") or {}).get("event_id")): row for row in payload.get("predictions") or []}
    comparisons = []
    for row in replayed.get("predictions") or []:
        event_id = str((row.get("market_snapshot") or {}).get("event_id"))
        prior = original.get(event_id)
        if prior is None:
            comparisons.append({"event_id": event_id, "matched": False, "reason": "event missing from original"})
            continue
        maximum = 0.0
        for layer in ("team_model", "schedule_adjusted", "context_adjusted", "market_consensus", "blended"):
            for outcome in ("home", "draw", "away"):
                maximum = max(maximum, abs(float(row["probability_layers"][layer][outcome]) - float(prior["probability_layers"][layer][outcome])))
        comparisons.append({"event_id": event_id, "matched": maximum <= tolerance, "maximum_probability_difference": maximum})
    matched = len(comparisons) == len(original) and all(item["matched"] for item in comparisons)
    return {
        "source": str(source),
        "replayable": True,
        "matched": matched,
        "source_integrity": integrity,
        "temporal_audit": audit_prediction_payload(payload, source=source),
        "comparisons": comparisons,
    }
