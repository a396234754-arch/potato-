from __future__ import annotations

from datetime import datetime, timezone

import pytest
import requests

from football_quant.fpl import FplClient, FplError, capture_availability


class FakeResponse:
    def __init__(self, payload, status_code=200):
        self.payload = payload
        self.status_code = status_code

    def raise_for_status(self):
        if self.status_code >= 400:
            error = requests.HTTPError("provider body")
            error.response = self
            raise error

    def json(self):
        return self.payload


class FakeSession:
    def __init__(self, response):
        self.response = response

    def get(self, url, timeout):
        return self.response


def payload():
    return {
        "teams": [{"id": 1, "name": "Arsenal"}],
        "element_types": [{"id": 3, "singular_name_short": "MID"}],
        "elements": [
            {
                "id": 10,
                "team": 1,
                "first_name": "Fit",
                "second_name": "Player",
                "web_name": "Fit",
                "status": "a",
                "news": "",
                "news_added": None,
                "chance_of_playing_this_round": None,
                "chance_of_playing_next_round": None,
                "element_type": 3,
                "minutes": 900,
                "starts": 10,
                "total_points": 50,
                "now_cost": 80,
                "influence": "200.0",
            },
            {
                "id": 11,
                "team": 1,
                "first_name": "Injured",
                "second_name": "Player",
                "web_name": "Injured",
                "status": "i",
                "news": "Hamstring injury",
                "news_added": "2026-08-09T10:00:00Z",
                "chance_of_playing_this_round": 0,
                "chance_of_playing_next_round": 25,
                "element_type": 3,
                "minutes": 800,
                "starts": 9,
                "total_points": 45,
                "now_cost": 75,
                "influence": "180.0",
            },
        ],
    }


def test_capture_availability_separates_unavailable_players():
    client = FplClient(session=FakeSession(FakeResponse(payload())))
    snapshot = capture_availability(
        client,
        horizon="24h",
        captured_at=datetime(2026, 8, 10, tzinfo=timezone.utc),
    )
    assert snapshot["player_count"] == 2
    assert snapshot["unavailable_count"] == 1
    assert snapshot["unavailable"][0]["team"] == "Arsenal"
    assert snapshot["confirmed_lineup_available"] is False
    assert snapshot["players"][0]["position"] == "MID"
    assert snapshot["players"][0]["minutes"] == 900


def test_unavailable_filter_uses_this_round_chance_for_30m():
    data = payload()
    # Out of this round but available next round: only the 30m horizon flags it.
    data["elements"][1]["status"] = "a"
    data["elements"][1]["news"] = ""
    data["elements"][1]["chance_of_playing_this_round"] = 0
    data["elements"][1]["chance_of_playing_next_round"] = 100
    client = FplClient(session=FakeSession(FakeResponse(data)))
    snapshot = capture_availability(
        client,
        horizon="30m",
        captured_at=datetime(2026, 8, 10, tzinfo=timezone.utc),
    )
    assert snapshot["unavailable_count"] == 1


def test_unavailable_filter_ignores_this_round_chance_for_24h():
    data = payload()
    # The 24h horizon only considers next-round availability.
    data["elements"][1]["status"] = "a"
    data["elements"][1]["news"] = ""
    data["elements"][1]["chance_of_playing_this_round"] = 0
    data["elements"][1]["chance_of_playing_next_round"] = 100
    client = FplClient(session=FakeSession(FakeResponse(data)))
    snapshot = capture_availability(
        client,
        horizon="24h",
        captured_at=datetime(2026, 8, 10, tzinfo=timezone.utc),
    )
    assert snapshot["unavailable_count"] == 0


def test_fpl_error_hides_provider_body():
    client = FplClient(session=FakeSession(FakeResponse({}, status_code=500)))
    with pytest.raises(FplError) as captured:
        client.bootstrap()
    assert "provider body" not in str(captured.value)
    assert "HTTP 500" in str(captured.value)
