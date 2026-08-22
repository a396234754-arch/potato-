"""Operational monitoring for scheduled captures and project artifacts."""

from __future__ import annotations

import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pandas as pd

from .doctor import project_health
from .team_names import team_key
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


def _prediction_latency(root: Path, horizon: str) -> dict[str, Any]:
    latencies: list[float] = []
    legacy_missing = 0
    invalid_missing = 0
    for source in (root / "reports/predictions" / horizon).glob("*.json"):
        payload: dict[str, Any] | None = None
        try:
            payload = json.loads(source.read_text(encoding="utf-8"))
            generated = pd.Timestamp(payload["generated_at_utc"])
            captured = pd.Timestamp(payload["odds_captured_at_utc"])
            latencies.append((generated - captured).total_seconds())
        except (OSError, json.JSONDecodeError, KeyError, TypeError, ValueError):
            if payload is not None and "audit_manifest" not in payload:
                legacy_missing += 1
            else:
                invalid_missing += 1
    if not latencies:
        return {
            "name": f"prediction_latency_{horizon}",
            "status": "fail" if invalid_missing else "pass",
            "detail": (
                "no current measurable artifacts, "
                f"legacy_missing={legacy_missing}, invalid_missing={invalid_missing}"
            ),
        }
    maximum = max(latencies)
    invalid = sum(value < 0 or value > 900 for value in latencies)
    return {
        "name": f"prediction_latency_{horizon}",
        "status": "fail" if invalid or invalid_missing else "pass",
        "detail": (
            f"measured={len(latencies)}, legacy_missing={legacy_missing}, "
            f"invalid_missing={invalid_missing}, max_seconds={maximum:.1f}, "
            f"invalid={invalid}"
        ),
    }


def _settlement_backlog(root: Path, now: pd.Timestamp) -> dict[str, Any]:
    matches_source = root / "data/epl_matches.csv"
    if not matches_source.is_file():
        return {"name": "settlement_backlog", "status": "warn", "detail": "match data unavailable"}
    try:
        matches = pd.read_csv(matches_source)
        match_dates = pd.to_datetime(matches["date"], errors="coerce", utc=True).dt.date
        settled = {
            (date, team_key(home), team_key(away))
            for date, home, away in zip(
                match_dates, matches["home_team"], matches["away_team"]
            )
            if pd.notna(date)
        }
    except (OSError, KeyError, pd.errors.ParserError):
        return {"name": "settlement_backlog", "status": "warn", "detail": "match data unreadable"}
    due: dict[str, tuple[object, str, str]] = {}
    cutoff = now - timedelta(hours=12)
    for source in (root / "reports/predictions").glob("*/*.json"):
        try:
            payload = json.loads(source.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        for row in payload.get("predictions") or []:
            market = row.get("market_snapshot") or {}
            try:
                kickoff = pd.Timestamp(market["commence_time"])
                if kickoff.tzinfo is None:
                    kickoff = kickoff.tz_localize("UTC")
                kickoff = kickoff.tz_convert("UTC")
            except (KeyError, TypeError, ValueError):
                continue
            if kickoff > cutoff:
                continue
            event_id = str(market.get("event_id") or source)
            due[event_id] = (
                kickoff.date(),
                team_key(market.get("provider_home_team") or row.get("home_team", "")),
                team_key(market.get("provider_away_team") or row.get("away_team", "")),
            )
    missing = sorted(event_id for event_id, fixture in due.items() if fixture not in settled)
    return {
        "name": "settlement_backlog",
        "status": "fail" if missing else "pass",
        "detail": f"due_events={len(due)}, unsettled={len(missing)}",
        "missing_event_ids": missing[:20],
    }


def operations_status(root: Path = Path("."), *, now: datetime | None = None) -> dict[str, Any]:
    current = pd.Timestamp(now or datetime.now(timezone.utc)).tz_convert("UTC")
    checks: list[dict[str, Any]] = []
    health = project_health(root)
    health_warning_names = [
        str(row.get("name"))
        for row in health.get("checks", [])
        if row.get("status") == "warn"
    ]
    checks.append(
        {
            "name": "project_health",
            "status": (
                "fail"
                if health["failures"]
                else ("warn" if health["warnings"] else "pass")
            ),
            "detail": (
                f"failures={health['failures']}, warnings={health['warnings']}, "
                f"warning_checks={','.join(health_warning_names) or 'none'}"
            ),
        }
    )
    checks.extend(_snapshot_check(root, horizon, current) for horizon in ("24h", "30m"))
    checks.extend(_capture_coverage(root, horizon) for horizon in ("24h", "30m"))
    checks.extend(_prediction_latency(root, horizon) for horizon in ("24h", "30m"))
    checks.append(_settlement_backlog(root, current))
    checks.append(_log_check(root / "reports/scheduled/odds-captures.log", "capture_log"))
    checks.append(_log_check(root / "reports/scheduled/daily-planner.log", "daily_planner_log"))
    checks.append(_log_check(root / "reports/scheduled/odds-refresh.log", "weekly_refresh_log"))
    temporal = audit_prediction_tree(root / "reports/predictions")
    checks.append(
        {
            "name": "temporal_audit",
            "status": (
                "fail"
                if temporal["failures"]
                else ("warn" if temporal["actionable_warnings"] else "pass")
            ),
            "detail": (
                f"artifacts={temporal['artifacts']}, failures={temporal['failures']}, "
                f"actionable_warnings={temporal['actionable_warnings']}, "
                f"controlled_warnings={temporal['controlled_warnings']}"
            ),
        }
    )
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
