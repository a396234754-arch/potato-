from __future__ import annotations

import json
from datetime import datetime, timezone

import pandas as pd
import pytest

from football_quant.prematch import (
    PrematchContextError,
    load_api_football_context,
    load_fpl_context,
)
from football_quant.team_names import team_key, trained_teams


KICKOFF = datetime(2026, 8, 20, 19, 0, tzinfo=timezone.utc)


@pytest.mark.parametrize(
    ("provider_name", "model_name"),
    [
        ("Aston Villa FC", "Aston Villa"),
        ("Ipswich Town FC", "Ipswich"),
        ("Leeds United FC", "Leeds"),
        ("Manchester City FC", "Man City"),
        # Fantasy Premier League provider spellings.
        ("Man Utd", "Man United"),
        ("Spurs", "Tottenham"),
    ],
)
def test_team_key_matches_provider_and_model_names(provider_name, model_name):
    assert team_key(provider_name) == team_key(model_name)


def test_trained_teams_requires_minimum_observations():
    matches = pd.DataFrame(
        {
            "home_team": ["Established"] * 6 + ["New"],
            "away_team": ["Opponent"] * 7,
        }
    )
    assert trained_teams(matches) == {"Established", "Opponent"}


def save_json(tmp_path, name, payload):
    source = tmp_path / name
    source.write_text(json.dumps(payload), encoding="utf-8")
    return source


def test_fpl_context_matches_provider_aliases_and_filters_teams(tmp_path):
    source = save_json(
        tmp_path,
        "fpl.json",
        {
            "provider": "fantasy-premier-league-public",
            "horizon": "24h",
            "captured_at_utc": "2026-08-19T19:00:00+00:00",
            "unavailable": [
                {"team": "Manchester City", "web_name": "Home Out", "status": "i"},
                {"team": "Liverpool", "web_name": "Away Doubt", "status": "d"},
                {"team": "Arsenal", "web_name": "Other", "status": "i"},
            ],
        },
    )
    context = load_fpl_context(source, "Man City", "Liverpool", kickoff=KICKOFF)
    assert context["home"]["unavailable_count"] == 1
    assert context["away"]["players"][0]["name"] == "Away Doubt"
    assert context["confirmed_lineup_available"] is False


def test_api_context_reports_injuries_and_confirmed_starters(tmp_path):
    source = save_json(
        tmp_path,
        "api.json",
        {
            "provider": "api-football-free",
            "fixture_id": 42,
            "horizon": "30m",
            "captured_at_utc": "2026-08-20T18:30:00+00:00",
            "timing_error_seconds": 0,
            "lineups_requested": True,
            "injuries": [
                {
                    "team": {"name": "Arsenal FC"},
                    "player": {"name": "Player A"},
                    "type": "Missing Fixture",
                    "reason": "Injury",
                }
            ],
            "lineups": [
                {
                    "team": {"name": "Arsenal"},
                    "startXI": [{"player": {"name": "Starter A"}}],
                }
            ],
        },
    )
    context = load_api_football_context(source, "Arsenal", "Chelsea", kickoff=KICKOFF)
    assert context["home"]["injury_count"] == 1
    assert context["home"]["starters"] == ["Starter A"]
    assert context["home"]["confirmed_lineup_available"] is True
    assert context["away"]["injury_count"] == 0


def test_context_rejects_post_kickoff_snapshot(tmp_path):
    source = save_json(
        tmp_path,
        "late.json",
        {
            "provider": "fantasy-premier-league-public",
            "captured_at_utc": "2026-08-20T19:01:00+00:00",
            "unavailable": [],
        },
    )
    with pytest.raises(PrematchContextError, match="after kickoff"):
        load_fpl_context(source, "Arsenal", "Chelsea", kickoff=KICKOFF)


def test_context_rejects_snapshot_outside_cutoff_tolerance(tmp_path):
    source = save_json(
        tmp_path,
        "stale.json",
        {
            "provider": "fantasy-premier-league-public",
            "horizon": "24h",
            "captured_at_utc": "2026-08-18T00:00:00+00:00",
            "unavailable": [],
        },
    )
    with pytest.raises(PrematchContextError, match="outside the horizon tolerance"):
        load_fpl_context(source, "Arsenal", "Chelsea", kickoff=KICKOFF)


def test_fpl_context_rejects_snapshot_after_feature_cutoff(tmp_path):
    source = save_json(
        tmp_path,
        "future-feature.json",
        {
            "provider": "fantasy-premier-league-public",
            "horizon": "24h",
            "captured_at_utc": "2026-08-19T19:01:00+00:00",
            "unavailable": [],
        },
    )

    with pytest.raises(PrematchContextError, match="after the feature cutoff"):
        load_fpl_context(
            source,
            "Arsenal",
            "Chelsea",
            kickoff=KICKOFF,
            as_of=datetime(2026, 8, 19, 19, 0, tzinfo=timezone.utc),
        )
