"""Read-only project readiness checks without exposing credentials."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any

import pandas as pd

from .team_names import team_key, trained_teams


def _result(name: str, status: str, detail: str) -> dict[str, str]:
    return {"name": name, "status": status, "detail": detail}


def project_health(root: Path = Path(".")) -> dict[str, Any]:
    checks: list[dict[str, str]] = []
    checks.append(
        _result(
            "python",
            "pass" if sys.version_info >= (3, 10) else "fail",
            f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}",
        )
    )
    required_p0_assets = {
        "dependency_lock": root / "requirements.lock",
        "recovery_manual": root / "docs/RECOVERY.md",
        "release_manual": root / "docs/RELEASE.md",
        "backup_script": root / "scripts/backup_state.ps1",
        "restore_script": root / "scripts/restore_state.ps1",
    }
    for name, source in required_p0_assets.items():
        checks.append(
            _result(name, "pass" if source.is_file() else "fail", str(source))
        )
    datasets = {
        "matches": root / "data/epl_matches.csv",
        "xg": root / "data/epl_xg.csv",
        "elo_history": root / "data/clubelo/history.csv",
    }
    frames: dict[str, pd.DataFrame] = {}
    for name, source in datasets.items():
        if not source.is_file():
            checks.append(_result(name, "fail", f"missing {source}"))
            continue
        try:
            frame = pd.read_csv(source)
        except Exception as error:
            checks.append(_result(name, "fail", f"unreadable: {type(error).__name__}"))
            continue
        frames[name] = frame
        checks.append(_result(name, "pass", f"rows={len(frame)}"))

    elo_snapshots = sorted((root / "data/clubelo").glob("????-??-??.csv"))
    checks.append(
        _result(
            "elo_snapshot",
            "pass" if elo_snapshots else "fail",
            elo_snapshots[-1].name if elo_snapshots else "no dated snapshot",
        )
    )
    if "matches" in frames:
        matches = frames["matches"]
        market_columns = ["market_home_odds", "market_draw_odds", "market_away_odds"]
        covered = (
            int(matches[market_columns].notna().all(axis=1).sum())
            if set(market_columns).issubset(matches.columns)
            else 0
        )
        checks.append(
            _result(
                "historical_market",
                "pass" if covered >= 500 else "warn",
                f"odds_matches={covered}",
            )
        )

    calibration_source = root / "models/market_calibration.json"
    if calibration_source.is_file():
        try:
            calibration = json.loads(calibration_source.read_text(encoding="utf-8"))
            detail = (
                f"sample={int(calibration.get('sample_size', 0))}, "
                f"model_weight={float(calibration['model_weight']):.2f}, "
                f"fatigue_weight={float(calibration.get('fatigue_weight', 0)):.2f}"
            )
        except (OSError, json.JSONDecodeError, KeyError, TypeError, ValueError):
            checks.append(_result("market_calibration", "fail", "invalid calibration config"))
        else:
            checks.append(_result("market_calibration", "pass", detail))
    else:
        checks.append(_result("market_calibration", "warn", "using conservative prior"))
    fixture_source = root / "data/football_data_org/fixtures.json"
    fixture_teams: set[str] = set()
    if fixture_source.is_file():
        try:
            payload = json.loads(fixture_source.read_text(encoding="utf-8"))
            fixtures = payload.get("fixtures") or []
            for fixture in fixtures:
                fixture_teams.add(str((fixture.get("homeTeam") or {}).get("name") or ""))
                fixture_teams.add(str((fixture.get("awayTeam") or {}).get("name") or ""))
            checks.append(_result("fixtures", "pass", f"fixtures={len(fixtures)}"))
        except (OSError, json.JSONDecodeError, AttributeError):
            checks.append(_result("fixtures", "fail", "invalid fixture snapshot"))
    else:
        checks.append(_result("fixtures", "warn", "no current fixture snapshot"))

    if fixture_teams and "matches" in frames:
        matches = frames["matches"]
        trained = {team_key(value) for value in trained_teams(matches)}
        unknown = sorted(team for team in fixture_teams if team and team_key(team) not in trained)
        snapshot_keys: set[str] = set()
        if elo_snapshots:
            try:
                ratings = pd.read_csv(elo_snapshots[-1])
                snapshot_keys = {team_key(value) for value in ratings.get("team", [])}
            except Exception:
                snapshot_keys = set()
        missing_fallback = [team for team in unknown if team_key(team) not in snapshot_keys]
        if missing_fallback:
            checks.append(
                _result(
                    "new_teams",
                    "fail",
                    "missing Elo fallback: " + ", ".join(missing_fallback),
                )
            )
        elif unknown:
            checks.append(
                _result(
                    "new_teams",
                    "pass",
                    "Elo fallback ready: " + ", ".join(unknown),
                )
            )
        else:
            checks.append(_result("new_teams", "pass", "all teams trained"))

    for horizon in ("24h", "30m"):
        odds = list((root / "data/odds" / horizon).glob("*.json"))
        fpl = list((root / "data/fpl/injuries" / horizon).glob("*.json"))
        checks.append(
            _result(
                f"snapshots_{horizon}",
                "pass" if odds and fpl else "warn",
                f"odds={len(odds)}, fpl={len(fpl)}",
            )
        )

    required_keys = ("FOOTBALL_DATA_ORG_KEY", "THE_ODDS_API_KEY")
    optional_keys = ("API_FOOTBALL_KEY",)
    for name in required_keys:
        checks.append(
            _result(name, "pass" if os.environ.get(name) else "warn", "configured" if os.environ.get(name) else "not configured")
        )
    for name in optional_keys:
        checks.append(
            _result(name, "pass" if os.environ.get(name) else "warn", "configured" if os.environ.get(name) else "optional; not configured")
        )
    failures = sum(check["status"] == "fail" for check in checks)
    warnings = sum(check["status"] == "warn" for check in checks)
    return {
        "ready": failures == 0,
        "failures": failures,
        "warnings": warnings,
        "checks": checks,
    }
