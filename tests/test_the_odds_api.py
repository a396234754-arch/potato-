from __future__ import annotations

import json
from datetime import datetime, timezone

import pytest
import requests

from football_quant.the_odds_api import (
    OddsApiClient,
    OddsApiConfigError,
    OddsApiError,
    capture_odds_snapshot,
    load_market_summary,
    plan_odds_captures,
    save_odds_snapshot,
    summarize_1x2_event,
)


class FakeResponse:
    def __init__(self, payload, status_code=200, headers=None):
        self.payload = payload
        self.status_code = status_code
        self.headers = headers or {}

    def raise_for_status(self):
        if self.status_code >= 400:
            error = requests.HTTPError("https://example.test/?apiKey=very-secret")
            error.response = self
            raise error

    def json(self):
        return self.payload


class FakeSession:
    def __init__(self, responses):
        self.responses = iter(responses)
        self.calls = []

    def get(self, url, params, timeout):
        self.calls.append((url, params, timeout))
        return next(self.responses)


def event():
    return {
        "id": "event-1",
        "commence_time": "2026-08-20T19:00:00Z",
        "home_team": "Arsenal",
        "away_team": "Chelsea",
        "bookmakers": [
            {
                "key": "one",
                "title": "One",
                "markets": [
                    {
                        "key": "h2h",
                        "outcomes": [
                            {"name": "Chelsea", "price": 4.0},
                            {"name": "Draw", "price": 3.5},
                            {"name": "Arsenal", "price": 2.0},
                        ],
                    }
                ],
            },
            {
                "key": "two",
                "title": "Two",
                "markets": [
                    {
                        "key": "h2h",
                        "outcomes": [
                            {"name": "Arsenal", "price": 2.1},
                            {"name": "Draw", "price": 3.4},
                            {"name": "Chelsea", "price": 3.9},
                        ],
                    }
                ],
            },
        ],
    }


def test_summarize_event_calculates_consensus_and_best_prices():
    summary = summarize_1x2_event(event())
    assert summary is not None
    assert summary["bookmaker_count"] == 2
    assert sum(summary["consensus_probabilities"].values()) == pytest.approx(1)
    assert summary["best_available_odds"] == {
        "home": 2.1,
        "draw": 3.5,
        "away": 4.0,
    }


def test_consensus_is_median_and_ignores_outlier_bookmaker():
    from football_quant.market import devig_1x2

    payload = event()
    payload["bookmakers"].append(
        {
            "key": "outlier",
            "title": "Outlier",
            "markets": [
                {
                    "key": "h2h",
                    "outcomes": [
                        {"name": "Arsenal", "price": 1.01},
                        {"name": "Draw", "price": 101.0},
                        {"name": "Chelsea", "price": 101.0},
                    ],
                }
            ],
        }
    )
    summary = summarize_1x2_event(payload)
    assert summary["bookmaker_count"] == 3
    # With three books the median per outcome equals the middle book's
    # de-vigged value, so the extreme outlier contributes nothing.
    expected = dict(zip(("home", "draw", "away"), devig_1x2((2.0, 3.5, 4.0))))
    assert summary["consensus_probabilities"] == pytest.approx(expected)


def test_capture_snapshot_records_quota_and_horizon():
    headers = {
        "x-requests-remaining": "499",
        "x-requests-used": "1",
        "x-requests-last": "1",
    }
    session = FakeSession([FakeResponse([event()], headers=headers)])
    client = OddsApiClient("secret", session=session)
    snapshot = capture_odds_snapshot(
        client,
        leagues=("epl",),
        horizon="24h",
        captured_at=datetime(2026, 8, 19, 19, tzinfo=timezone.utc),
    )
    assert snapshot["horizon"] == "24h"
    assert len(snapshot["leagues"]["epl"]["summaries"]) == 1
    assert len(snapshot["leagues"]["epl"]["eligible_summaries"]) == 1
    assert snapshot["leagues"]["epl"]["summaries"][0][
        "timing_error_seconds"
    ] == 0
    assert snapshot["quota"]["remaining"] == 499


def test_capture_snapshot_rejects_events_outside_cutoff_tolerance():
    session = FakeSession([FakeResponse([event()])])
    client = OddsApiClient("secret", session=session)
    snapshot = capture_odds_snapshot(
        client,
        leagues=("epl",),
        horizon="24h",
        captured_at=datetime(2026, 8, 18, 10, tzinfo=timezone.utc),
    )
    summary = snapshot["leagues"]["epl"]["summaries"][0]
    assert summary["within_tolerance"] is False
    assert snapshot["leagues"]["epl"]["eligible_summaries"] == []


def test_missing_key_is_actionable():
    with pytest.raises(OddsApiConfigError, match="THE_ODDS_API_KEY"):
        OddsApiClient("")


def test_http_error_does_not_expose_query_key():
    client = OddsApiClient(
        "very-secret", session=FakeSession([FakeResponse({}, status_code=401)])
    )
    with pytest.raises(OddsApiError) as captured:
        client.current_1x2("epl")
    assert "very-secret" not in str(captured.value)
    assert "HTTP 401" in str(captured.value)


def test_plan_odds_captures_builds_both_cutoffs_without_network():
    snapshot = {
        "leagues": {"epl": {"summaries": [summarize_1x2_event(event())]}}
    }
    plan = plan_odds_captures(
        snapshot,
        now=datetime(2026, 8, 18, 0, tzinfo=timezone.utc),
        days=7,
    )
    captures = plan["captures"]
    assert [capture["horizon"] for capture in captures] == ["24h", "30m"]
    assert captures[0]["capture_at_utc"] == "2026-08-19T19:00:00+00:00"
    assert captures[1]["capture_at_utc"] == "2026-08-20T18:30:00+00:00"
    assert "--leagues epl" in captures[0]["command"]
    assert plan["quota_remaining"] is None
    assert plan["quota_truncated"] is False
    assert plan["credit_estimate"] == 2


def test_plan_caps_captures_to_remaining_quota():
    snapshot = {
        "leagues": {"epl": {"summaries": [summarize_1x2_event(event())]}},
        "quota": {"remaining": 1},
    }
    plan = plan_odds_captures(
        snapshot,
        now=datetime(2026, 8, 18, 0, tzinfo=timezone.utc),
        days=7,
    )
    assert plan["quota_truncated"] is True
    assert plan["credit_estimate"] == 1
    assert [capture["horizon"] for capture in plan["captures"]] == ["24h"]


def test_save_odds_snapshot_refuses_overwrite(tmp_path):
    snapshot = {
        "captured_at_utc": "2026-08-19T19:00:00+00:00",
        "horizon": "24h",
        "leagues": {},
    }
    destination = save_odds_snapshot(snapshot, tmp_path)
    assert destination.is_file()
    with pytest.raises(FileExistsError):
        save_odds_snapshot(snapshot, tmp_path)


def test_load_market_summary_matches_alias_and_requires_eligible(tmp_path):
    summary = summarize_1x2_event(event())
    summary["within_tolerance"] = True
    summary["timing_error_seconds"] = 0
    source = tmp_path / "snapshot.json"
    source.write_text(
        json.dumps(
            {
                "provider": "the-odds-api",
                "horizon": "24h",
                "captured_at_utc": "2026-08-19T19:00:00+00:00",
                "leagues": {"epl": {"eligible_summaries": [summary]}},
            }
        ),
        encoding="utf-8",
    )
    market, metadata = load_market_summary(source, "Arsenal FC", "Chelsea")
    assert market["best_available_odds"] == (2.1, 3.5, 4.0)
    assert sum(market["consensus_probabilities"]) == pytest.approx(1)
    assert metadata["horizon"] == "24h"
