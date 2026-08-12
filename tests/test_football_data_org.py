from __future__ import annotations

from datetime import date

import pytest
import requests

from football_quant.football_data_org import (
    FootballDataOrgClient,
    FootballDataOrgConfigError,
    FootballDataOrgError,
)


class FakeResponse:
    def __init__(self, payload, status_code=200):
        self.payload = payload
        self.status_code = status_code

    def raise_for_status(self):
        if self.status_code >= 400:
            error = requests.HTTPError("provider body must stay hidden")
            error.response = self
            raise error

    def json(self):
        return self.payload


class FakeSession:
    def __init__(self, responses):
        self.headers = {}
        self.responses = iter(responses)
        self.calls = []

    def get(self, url, params, timeout):
        self.calls.append((url, params, timeout))
        return next(self.responses)


def test_matches_between_uses_premier_league_code():
    session = FakeSession(
        [
            FakeResponse({"matches": [{"id": 1, "utcDate": "2026-08-20T19:00:00Z"}]}),
        ]
    )
    client = FootballDataOrgClient("secret", session=session)
    rows = client.matches_between(date(2026, 8, 1), date(2026, 8, 31))
    assert [row["id"] for row in rows] == [1]
    assert session.calls[0][0].endswith("/competitions/PL/matches")


def test_missing_key_is_actionable():
    with pytest.raises(FootballDataOrgConfigError, match="FOOTBALL_DATA_ORG_KEY"):
        FootballDataOrgClient("")


def test_http_error_does_not_expose_key_or_body():
    session = FakeSession([FakeResponse({"secret": "do-not-print"}, status_code=403)])
    client = FootballDataOrgClient("very-secret", session=session)
    with pytest.raises(FootballDataOrgError) as captured:
        client.matches_between(date(2026, 8, 1), date(2026, 8, 2), leagues=("epl",))
    message = str(captured.value)
    assert "very-secret" not in message
    assert "do-not-print" not in message
    assert "HTTP 403" in message
