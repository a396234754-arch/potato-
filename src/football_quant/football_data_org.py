"""Current Premier League fixtures from football-data.org's free tier."""

from __future__ import annotations

import os
from datetime import date
from typing import Any, Iterable

import requests


API_BASE_URL = "https://api.football-data.org/v4"
API_KEY_ENV = "FOOTBALL_DATA_ORG_KEY"
COMPETITION_CODES = {"epl": "PL"}


class FootballDataOrgError(RuntimeError):
    """Provider error that intentionally omits response bodies and API keys."""


class FootballDataOrgConfigError(FootballDataOrgError):
    pass


class FootballDataOrgClient:
    def __init__(
        self,
        api_key: str,
        *,
        session: requests.Session | None = None,
        timeout: float = 30,
        base_url: str = API_BASE_URL,
    ) -> None:
        if not api_key or not api_key.strip():
            raise FootballDataOrgConfigError(
                f"set {API_KEY_ENV} before using football-data.org commands"
            )
        self._session = session or requests.Session()
        self._session.headers.update({"X-Auth-Token": api_key.strip()})
        self._timeout = timeout
        self._base_url = base_url.rstrip("/")

    @classmethod
    def from_env(cls, **kwargs: Any) -> "FootballDataOrgClient":
        return cls(os.environ.get(API_KEY_ENV, ""), **kwargs)

    def _request(self, path: str, params: dict[str, Any]) -> dict[str, Any]:
        if not path.startswith("/") or "://" in path:
            raise ValueError("path must be relative and begin with /")
        try:
            response = self._session.get(
                f"{self._base_url}{path}", params=params, timeout=self._timeout
            )
            response.raise_for_status()
            payload = response.json()
        except requests.RequestException as error:
            status = getattr(getattr(error, "response", None), "status_code", None)
            suffix = f" (HTTP {status})" if status is not None else ""
            raise FootballDataOrgError(
                f"football-data.org request failed{suffix}"
            ) from error
        except ValueError as error:
            raise FootballDataOrgError(
                "football-data.org returned invalid JSON"
            ) from error
        if not isinstance(payload, dict):
            raise FootballDataOrgError("football-data.org response is invalid")
        return payload

    def matches_between(
        self,
        start: date,
        end: date,
        *,
        leagues: Iterable[str] = ("epl",),
    ) -> list[dict[str, Any]]:
        if end < start:
            raise ValueError("end date cannot be before start date")
        matches: list[dict[str, Any]] = []
        for league in leagues:
            try:
                code = COMPETITION_CODES[league]
            except KeyError as error:
                raise ValueError(f"unknown league: {league}") from error
            payload = self._request(
                f"/competitions/{code}/matches",
                {"dateFrom": start.isoformat(), "dateTo": end.isoformat()},
            )
            rows = payload.get("matches")
            if not isinstance(rows, list):
                raise FootballDataOrgError(
                    "football-data.org matches response is invalid"
                )
            matches.extend(rows)
        return sorted(matches, key=lambda row: row.get("utcDate", ""))
