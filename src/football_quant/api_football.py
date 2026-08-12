"""Free-tier API-Football client with a persistent daily request budget."""

from __future__ import annotations

import json
import os
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Iterable

import requests

from .snapshots import LEAGUES, PREDICTION_HORIZONS, ensure_utc


API_BASE_URL = "https://v3.football.api-sports.io"
API_KEY_ENV = "API_FOOTBALL_KEY"
FREE_DAILY_LIMIT = 100
PREMATCH_BET_MATCH_WINNER = 1


class ApiFootballError(RuntimeError):
    """Base exception that intentionally omits URLs, bodies, and API keys."""


class ApiFootballConfigError(ApiFootballError):
    pass


class ApiFootballBudgetError(ApiFootballError):
    pass


class DailyRequestBudget:
    """Persist a conservative local count of requests made on each UTC day."""

    def __init__(
        self,
        root: Path = Path("data/api_football/budget"),
        *,
        limit: int = FREE_DAILY_LIMIT,
        current_date: date | None = None,
    ) -> None:
        if limit < 1:
            raise ValueError("daily request limit must be positive")
        self.root = root
        self.limit = int(limit)
        self.current_date = current_date

    @property
    def day(self) -> date:
        return self.current_date or datetime.now(timezone.utc).date()

    @property
    def path(self) -> Path:
        return self.root / f"{self.day.isoformat()}.json"

    def used(self) -> int:
        if not self.path.exists():
            return 0
        try:
            payload = json.loads(self.path.read_text(encoding="utf-8"))
            return int(payload["used"])
        except (OSError, ValueError, KeyError, TypeError, json.JSONDecodeError) as error:
            raise ApiFootballBudgetError("API-Football budget file is invalid") from error

    def remaining(self) -> int:
        return max(0, self.limit - self.used())

    def reserve(self) -> int:
        used = self.used()
        if used >= self.limit:
            raise ApiFootballBudgetError(
                f"API-Football daily request budget exhausted ({self.limit})"
            )
        updated = used + 1
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_suffix(".json.tmp")
        temporary.write_text(
            json.dumps(
                {"date_utc": self.day.isoformat(), "used": updated, "limit": self.limit},
                indent=2,
            ),
            encoding="utf-8",
        )
        temporary.replace(self.path)
        return self.limit - updated


class ApiFootballClient:
    def __init__(
        self,
        api_key: str,
        *,
        session: requests.Session | None = None,
        budget: DailyRequestBudget | None = None,
        timeout: float = 30,
        base_url: str = API_BASE_URL,
    ) -> None:
        if not api_key or not api_key.strip():
            raise ApiFootballConfigError(f"set {API_KEY_ENV} before using free API commands")
        self._session = session or requests.Session()
        self._session.headers.update({"x-apisports-key": api_key.strip()})
        self._budget = budget or DailyRequestBudget()
        self._timeout = timeout
        self._base_url = base_url.rstrip("/")

    @classmethod
    def from_env(cls, **kwargs: Any) -> "ApiFootballClient":
        return cls(os.environ.get(API_KEY_ENV, ""), **kwargs)

    def __repr__(self) -> str:
        return f"{type(self).__name__}(base_url={self._base_url!r})"

    @property
    def budget(self) -> DailyRequestBudget:
        return self._budget

    def _request(self, path: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        if not path.startswith("/") or "://" in path:
            raise ValueError("path must be a relative API path beginning with /")
        self._budget.reserve()
        try:
            response = self._session.get(
                f"{self._base_url}{path}", params=params or {}, timeout=self._timeout
            )
            response.raise_for_status()
            payload = response.json()
        except requests.RequestException as error:
            status = getattr(getattr(error, "response", None), "status_code", None)
            suffix = f" (HTTP {status})" if status is not None else ""
            raise ApiFootballError(f"API-Football request failed{suffix}") from error
        except ValueError as error:
            raise ApiFootballError("API-Football returned invalid JSON") from error
        if not isinstance(payload, dict) or "response" not in payload:
            raise ApiFootballError("API-Football response is missing data")
        errors = payload.get("errors")
        if errors:
            # Plan messages are useful for diagnosing free-tier season restrictions
            # and do not contain credentials. Other provider bodies stay hidden.
            if isinstance(errors, dict) and isinstance(errors.get("plan"), str):
                plan_message = errors["plan"].strip()
                if plan_message and len(plan_message) <= 300:
                    raise ApiFootballError(
                        f"API-Football plan restriction: {plan_message}"
                    )
            raise ApiFootballError("API-Football returned an API error")
        return payload

    def _request_all(
        self, path: str, params: dict[str, Any] | None = None
    ) -> list[dict[str, Any]]:
        request_params = dict(params or {})
        rows: list[dict[str, Any]] = []
        page = 1
        while True:
            request_params["page"] = page
            payload = self._request(path, request_params)
            data = payload["response"]
            if not isinstance(data, list):
                raise ApiFootballError("paginated API-Football data must be a list")
            rows.extend(data)
            paging = payload.get("paging") or {}
            current = int(paging.get("current", page))
            total = int(paging.get("total", current))
            if current >= total:
                return rows
            page += 1

    def league_coverage(self, league: str, season: int) -> dict[str, Any]:
        league_config = _league(league)
        payload = self._request(
            "/leagues", {"id": league_config.api_football_id, "season": int(season)}
        )
        rows = payload["response"]
        if not isinstance(rows, list) or len(rows) != 1:
            raise ApiFootballError("league coverage response must contain one league")
        return rows[0]

    def fixtures_between(
        self,
        start: date,
        end: date,
        *,
        season: int,
        leagues: Iterable[str] = ("epl",),
    ) -> list[dict[str, Any]]:
        if end < start:
            raise ValueError("end date cannot be before start date")
        rows: list[dict[str, Any]] = []
        for league_key in leagues:
            league = _league(league_key)
            rows.extend(
                self._request_all(
                    "/fixtures",
                    {
                        "league": league.api_football_id,
                        "season": int(season),
                        "from": start.isoformat(),
                        "to": end.isoformat(),
                        "timezone": "UTC",
                    },
                )
            )
        return sorted(rows, key=lambda row: row.get("fixture", {}).get("timestamp", 0))

    def fixture(self, fixture_id: int) -> dict[str, Any]:
        payload = self._request("/fixtures", {"id": int(fixture_id), "timezone": "UTC"})
        rows = payload["response"]
        if not isinstance(rows, list) or len(rows) != 1:
            raise ApiFootballError("fixture response must contain one fixture")
        return rows[0]

    def injuries(self, fixture_id: int) -> list[dict[str, Any]]:
        return self._request_all("/injuries", {"fixture": int(fixture_id)})

    def lineups(self, fixture_id: int) -> list[dict[str, Any]]:
        return self._request_all("/fixtures/lineups", {"fixture": int(fixture_id)})

    def prematch_1x2_odds(self, fixture_id: int) -> list[dict[str, Any]]:
        return self._request_all(
            "/odds", {"fixture": int(fixture_id), "bet": PREMATCH_BET_MATCH_WINNER}
        )

    def capture_prediction_snapshot(
        self,
        fixture_id: int,
        *,
        horizon: str,
        kickoff: datetime,
        captured_at: datetime | None = None,
    ) -> dict[str, Any]:
        if horizon not in PREDICTION_HORIZONS:
            raise ValueError(f"unknown horizon: {horizon}")
        kickoff_utc = ensure_utc(kickoff)
        captured_utc = ensure_utc(captured_at or datetime.now(timezone.utc))
        scheduled = kickoff_utc - PREDICTION_HORIZONS[horizon]
        return {
            "schema_version": 1,
            "provider": "api-football-free",
            "fixture_id": int(fixture_id),
            "horizon": horizon,
            "kickoff_utc": kickoff_utc.isoformat(),
            "scheduled_for_utc": scheduled.isoformat(),
            "captured_at_utc": captured_utc.isoformat(),
            "timing_error_seconds": (captured_utc - scheduled).total_seconds(),
            "fixture": self.fixture(fixture_id),
            "injuries": self.injuries(fixture_id),
            "lineups": self.lineups(fixture_id) if horizon == "30m" else [],
            "lineups_requested": horizon == "30m",
            "prematch_1x2_odds": self.prematch_1x2_odds(fixture_id),
        }


def _league(key: str):
    try:
        return LEAGUES[key]
    except KeyError as error:
        raise ValueError(f"unknown league key: {key}") from error


def save_api_football_snapshot(
    snapshot: dict[str, Any], root: Path = Path("data/api_football")
) -> Path:
    fixture_id = int(snapshot["fixture_id"])
    horizon = str(snapshot["horizon"])
    if horizon not in PREDICTION_HORIZONS:
        raise ValueError(f"unknown horizon: {horizon}")
    captured = str(snapshot["captured_at_utc"]).replace(":", "-")
    destination = root / "snapshots" / str(fixture_id) / f"{horizon}_{captured}.json"
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_suffix(".json.tmp")
    temporary.write_text(
        json.dumps(snapshot, ensure_ascii=False, indent=2, sort_keys=True),
        encoding="utf-8",
    )
    temporary.replace(destination)
    return destination
