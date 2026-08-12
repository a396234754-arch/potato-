from datetime import date, datetime, timezone

import pytest
import requests

from football_quant.api_football import (
    ApiFootballBudgetError,
    ApiFootballClient,
    ApiFootballConfigError,
    ApiFootballError,
    DailyRequestBudget,
)


def payload(rows, *, current=1, total=1, errors=None):
    return {
        "response": rows,
        "errors": [] if errors is None else errors,
        "paging": {"current": current, "total": total},
    }


class FakeResponse:
    def __init__(self, body, status_code=200):
        self.body = body
        self.status_code = status_code

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(response=self)

    def json(self):
        return self.body


class FakeSession:
    def __init__(self, responses):
        self.headers = {}
        self.responses = list(responses)
        self.calls = []

    def get(self, url, *, params, timeout):
        self.calls.append((url, dict(params), timeout))
        return self.responses.pop(0)


def make_client(tmp_path, responses, *, limit=100):
    session = FakeSession([FakeResponse(response) for response in responses])
    budget = DailyRequestBudget(
        tmp_path, limit=limit, current_date=date(2026, 8, 10)
    )
    return ApiFootballClient("very-secret", session=session, budget=budget), session


def test_budget_persists_and_stops_before_free_limit(tmp_path):
    budget = DailyRequestBudget(tmp_path, limit=2, current_date=date(2026, 8, 10))
    assert budget.remaining() == 2
    assert budget.reserve() == 1
    assert budget.reserve() == 0
    with pytest.raises(ApiFootballBudgetError, match="exhausted"):
        budget.reserve()


def test_client_keeps_key_in_header_and_out_of_repr_and_params(tmp_path):
    client, session = make_client(tmp_path, [payload([{"fixture": {"id": 42}}])])
    assert client.fixture(42)["fixture"]["id"] == 42
    assert session.headers["x-apisports-key"] == "very-secret"
    assert "very-secret" not in repr(client)
    assert "very-secret" not in str(session.calls[0][1])


def test_odds_pagination_consumes_one_budget_unit_per_page(tmp_path):
    client, session = make_client(
        tmp_path,
        [payload([{"id": 1}], current=1, total=2), payload([{"id": 2}], current=2, total=2)],
    )
    rows = client.prematch_1x2_odds(42)
    assert [row["id"] for row in rows] == [1, 2]
    assert session.calls[0][1]["bet"] == 1
    assert session.calls[0][1]["page"] == 1
    assert session.calls[1][1]["page"] == 2
    assert client.budget.remaining() == 98


def test_fixtures_between_uses_premier_league_id(tmp_path):
    client, session = make_client(
        tmp_path,
        [
            payload([{"fixture": {"id": 1, "timestamp": 2}}]),
        ],
    )
    rows = client.fixtures_between(
        date(2026, 8, 1), date(2026, 8, 31), season=2026
    )
    assert [row["fixture"]["id"] for row in rows] == [1]
    assert session.calls[0][1]["league"] == 39


def test_24h_snapshot_uses_three_calls_and_skips_lineups(tmp_path):
    client, _ = make_client(
        tmp_path,
        [payload([{"fixture": {"id": 42}}]), payload([]), payload([])],
    )
    snapshot = client.capture_prediction_snapshot(
        42,
        horizon="24h",
        kickoff=datetime(2026, 9, 1, 19, 0, tzinfo=timezone.utc),
        captured_at=datetime(2026, 8, 31, 19, 0, tzinfo=timezone.utc),
    )
    assert snapshot["lineups"] == []
    assert snapshot["lineups_requested"] is False
    assert client.budget.remaining() == 97


def test_30m_snapshot_uses_four_calls_and_requests_lineups(tmp_path):
    client, session = make_client(
        tmp_path,
        [
            payload([{"fixture": {"id": 42}}]),
            payload([]),
            payload([{"team": {"id": 1}}]),
            payload([]),
        ],
    )
    snapshot = client.capture_prediction_snapshot(
        42,
        horizon="30m",
        kickoff=datetime(2026, 9, 1, 19, 0, tzinfo=timezone.utc),
        captured_at=datetime(2026, 9, 1, 18, 30, tzinfo=timezone.utc),
    )
    assert snapshot["lineups_requested"] is True
    assert snapshot["lineups"][0]["team"]["id"] == 1
    assert session.calls[2][0].endswith("/fixtures/lineups")
    assert client.budget.remaining() == 96


def test_missing_key_has_safe_configuration_error():
    with pytest.raises(ApiFootballConfigError, match="API_FOOTBALL_KEY"):
        ApiFootballClient("")


def test_http_error_does_not_expose_key_or_response_body(tmp_path):
    session = FakeSession([FakeResponse({"secret": "do-not-print"}, status_code=403)])
    budget = DailyRequestBudget(tmp_path, current_date=date(2026, 8, 10))
    client = ApiFootballClient("very-secret", session=session, budget=budget)
    with pytest.raises(ApiFootballError) as captured:
        client.fixture(42)
    message = str(captured.value)
    assert "very-secret" not in message
    assert "do-not-print" not in message
    assert "HTTP 403" in message


def test_plan_restriction_is_safe_and_actionable(tmp_path):
    session = FakeSession(
        [FakeResponse({"response": [], "errors": {"plan": "Use seasons 2022 to 2024."}})]
    )
    budget = DailyRequestBudget(tmp_path, current_date=date(2026, 8, 10))
    client = ApiFootballClient("very-secret", session=session, budget=budget)
    with pytest.raises(ApiFootballError, match="seasons 2022 to 2024") as captured:
        client.fixture(42)
    assert "very-secret" not in str(captured.value)
