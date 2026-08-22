"""Operational monitoring for scheduled captures and project artifacts."""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pandas as pd

from .doctor import project_health
from .temporal_audit import audit_prediction_tree


EXIT_PATTERN = re.compile(r"\b([a-z_]+_exit)=(-?\d+)\b")
HEADER_PATTERN = re.compile(r"^\[\d{4}-\d{2}-\d{2}T")


def _latest_header(source: Path) -> str | None:
    if not source.is_file():
        return None
    latest = None
    for line in source.read_text(encoding="utf-8-sig", errors="replace").splitlines():
        if HEADER_PATTERN.match(line):
            latest = line
    return latest


def _log_check(source: Path, name: str) -> dict[str, Any]:
    header = _latest_header(source)
    if header is None:
        return {"name": name, "status": "warn", "detail": "no run record"}
    exits = {key: int(value) for key, value in EXIT_PATTERN.findall(header)}
    failures = {
        key: value
        for key, value in exits.items()
        if value != 0 and f"{key[:-5]}_cached=True" not in header
    }
    return {
        "name": name,
        "status": "fail" if failures else "pass",
        "detail": "all recorded stages passed" if not failures else "failed stages: " + ", ".join(sorted(failures)),
        "last_record": header.split("]", 1)[0].lstrip("["),
    }


def _snapshot_check(root: Path, horizon: str, now: pd.Timestamp) -> dict[str, Any]:
    sources = sorted((root / "data/odds" / horizon).glob("*.json"))
    predictions = sorted((root / "reports/predictions" / horizon).glob("*.json"))
    if not sources:
        return {"name": f"snapshot_{horizon}", "status": "warn", "detail": "no snapshot"}
    latest = pd.Timestamp(sources[-1].stat().st_mtime, unit="s", tz="UTC")
    age_hours = max(0.0, (now - latest).total_seconds() / 3600)
    status = "pass" if predictions else "warn"
    return {
        "name": f"snapshot_{horizon}",
        "status": status,
        "detail": f"odds={len(sources)}, predictions={len(predictions)}, latest_age_hours={age_hours:.1f}",
    }


def _capture_coverage(root: Path, horizon: str) -> dict[str, Any]:
    expected: set[str] = set()
    captured: set[str] = set()
    for source in (root / "data/odds" / horizon).glob("*.json"):
        try:
            payload = json.loads(source.read_text(encoding="utf-8"))
            rows = ((payload.get("leagues") or {}).get("epl") or {}).get("eligible_summaries") or []
            expected.update(str(row.get("event_id")) for row in rows if row.get("event_id"))
        except (OSError, json.JSONDecodeError, AttributeError):
            continue
    for source in (root / "reports/predictions" / horizon).glob("*.json"):
        try:
            payload = json.loads(source.read_text(encoding="utf-8"))
            captured.update(
                str((row.get("market_snapshot") or {}).get("event_id"))
                for row in payload.get("predictions") or []
                if (row.get("market_snapshot") or {}).get("event_id")
            )
        except (OSError, json.JSONDecodeError, AttributeError):
            continue
    missing = sorted(expected - captured)
    rate = 1.0 if not expected else len(expected & captured) / len(expected)
    return {
        "name": f"capture_coverage_{horizon}",
        "status": "pass" if rate >= 0.98 else "fail",
        "detail": f"eligible_events={len(expected)}, predicted={len(expected & captured)}, rate={rate:.3f}, missing={len(missing)}",
        "missing_event_ids": missing[:20],
    }


def operations_status(root: Path = Path("."), *, now: datetime | None = None) -> dict[str, Any]:
    current = pd.Timestamp(now or datetime.now(timezone.utc)).tz_convert("UTC")
    checks: list[dict[str, Any]] = []
    health = project_health(root)
    checks.append({"name": "project_health", "status": "fail" if health["failures"] else "pass", "detail": f"failures={health['failures']}, warnings={health['warnings']}"})
    checks.extend(_snapshot_check(root, horizon, current) for horizon in ("24h", "30m"))
    checks.extend(_capture_coverage(root, horizon) for horizon in ("24h", "30m"))
    checks.append(_log_check(root / "reports/scheduled/odds-captures.log", "capture_log"))
    checks.append(_log_check(root / "reports/scheduled/odds-refresh.log", "weekly_refresh_log"))
    temporal = audit_prediction_tree(root / "reports/predictions")
    checks.append({"name": "temporal_audit", "status": "fail" if temporal["failures"] else ("warn" if temporal["warnings"] else "pass"), "detail": f"artifacts={temporal['artifacts']}, failures={temporal['failures']}, warnings={temporal['warnings']}"})
    budget_files = list((root / "data/api_football/budget").glob("*.json"))
    checks.append({"name": "api_budget_tracking", "status": "pass" if budget_files else "warn", "detail": f"daily_records={len(budget_files)}"})
    failures = sum(row["status"] == "fail" for row in checks)
    warnings = sum(row["status"] == "warn" for row in checks)
    return {
        "schema_version": 1,
        "generated_at_utc": current.isoformat(),
        "ready": failures == 0,
        "failures": failures,
        "warnings": warnings,
        "checks": checks,
        "recovery_guide": "docs/RECOVERY.md",
    }


def save_operations_status(report: dict[str, Any], destination: Path) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_suffix(destination.suffix + ".tmp")
    temporary.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(destination)
