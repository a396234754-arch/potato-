from __future__ import annotations

import json
from datetime import datetime, timezone

import pandas as pd

from football_quant.doctor import project_health


def test_project_health_reports_missing_core_data(tmp_path, monkeypatch):
    for name in ("FOOTBALL_DATA_ORG_KEY", "THE_ODDS_API_KEY", "API_FOOTBALL_KEY"):
        monkeypatch.delenv(name, raising=False)
    health = project_health(tmp_path)
    assert health["ready"] is False
    assert health["failures"] >= 3
    assert all("KEY" not in check["detail"] for check in health["checks"])


def test_project_health_fails_stale_live_inputs(tmp_path, monkeypatch):
    for relative in (
        "docs/RECOVERY.md",
        "docs/RELEASE.md",
        "scripts/backup_state.ps1",
        "scripts/restore_state.ps1",
        "requirements.lock",
    ):
        source = tmp_path / relative
        source.parent.mkdir(parents=True, exist_ok=True)
        source.write_text("ok", encoding="utf-8")
    data = tmp_path / "data"
    (data / "clubelo").mkdir(parents=True)
    pd.DataFrame(
        [{"date": "2026-05-24", "home_team": "A", "away_team": "B"}]
    ).to_csv(data / "epl_matches.csv", index=False)
    pd.DataFrame([{"date": "2026-05-24"}]).to_csv(data / "epl_xg.csv", index=False)
    pd.DataFrame([{"team": "A"}]).to_csv(data / "clubelo/history.csv", index=False)
    pd.DataFrame([{"team": "A"}]).to_csv(data / "clubelo/2026-08-01.csv", index=False)
    fixtures = data / "football_data_org" / "fixtures.json"
    fixtures.parent.mkdir(parents=True)
    fixtures.write_text(
        json.dumps(
            {
                "captured_at_utc": "2026-08-12T20:00:00Z",
                "fixtures": [
                    {
                        "utcDate": "2026-08-21T19:00:00Z",
                        "homeTeam": {"name": "A"},
                        "awayTeam": {"name": "B"},
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setenv("FOOTBALL_DATA_ORG_KEY", "configured")
    monkeypatch.setenv("THE_ODDS_API_KEY", "configured")

    health = project_health(
        tmp_path, now=datetime(2026, 8, 23, tzinfo=timezone.utc)
    )
    statuses = {row["name"]: row["status"] for row in health["checks"]}

    assert statuses["elo_snapshot_freshness"] == "fail"
    assert statuses["fixtures_freshness"] == "fail"
    assert statuses["matches_freshness"] == "fail"
    assert health["ready"] is False


def test_project_health_warns_during_small_early_season_xg_gap(tmp_path, monkeypatch):
    matches = pd.DataFrame(
        [
            {"date": "2026-05-24", "home_team": "A", "away_team": "B"},
            {"date": "2026-08-21", "home_team": "A", "away_team": "C"},
        ]
    )
    xg = pd.DataFrame([{"date": "2026-05-24"}])
    data = tmp_path / "data"
    data.mkdir()
    matches.to_csv(data / "epl_matches.csv", index=False)
    xg.to_csv(data / "epl_xg.csv", index=False)
    (data / "clubelo").mkdir()
    pd.DataFrame([{"team": "A"}]).to_csv(data / "clubelo/history.csv", index=False)
    pd.DataFrame([{"team": "A"}]).to_csv(data / "clubelo/2026-08-22.csv", index=False)

    health = project_health(
        tmp_path, now=datetime(2026, 8, 23, tzinfo=timezone.utc)
    )
    xg_check = next(row for row in health["checks"] if row["name"] == "xg_freshness")

    assert xg_check["status"] == "warn"
    assert "matches_without_xg=1" in xg_check["detail"]
