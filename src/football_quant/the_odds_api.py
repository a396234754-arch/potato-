"""Current 1X2 snapshots from The Odds API free usage plan."""

from __future__ import annotations

import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
from statistics import median
from typing import Any, Iterable

import requests

from .market import devig_1x2
from .snapshots import PREDICTION_HORIZONS, ensure_utc
from .team_names import team_key


API_BASE_URL = "https://api.the-odds-api.com/v4"
API_KEY_ENV = "THE_ODDS_API_KEY"
SPORT_KEYS = {
    "epl": "soccer_epl",
}


class OddsApiError(RuntimeError):
    """Provider error that intentionally omits URLs, bodies, and API keys."""


class OddsApiConfigError(OddsApiError):
    pass


class OddsSnapshotError(ValueError):
    pass


class OddsApiClient:
    def __init__(
        self,
        api_key: str,
        *,
        session: requests.Session | None = None,
        timeout: float = 30,
        base_url: str = API_BASE_URL,
    ) -> None:
        if not api_key or not api_key.strip():
            raise OddsApiConfigError(
                f"set {API_KEY_ENV} before using current odds commands"
            )
        self._api_key = api_key.strip()
        self._session = session or requests.Session()
        self._timeout = timeout
        self._base_url = base_url.rstrip("/")
        self.last_quota: dict[str, int | None] = {
            "remaining": None,
            "used": None,
            "last_cost": None,
        }

    @classmethod
    def from_env(cls, **kwargs: Any) -> "OddsApiClient":
        return cls(os.environ.get(API_KEY_ENV, ""), **kwargs)

    def current_1x2(self, league: str, *, regions: str = "eu") -> list[dict[str, Any]]:
        try:
            sport = SPORT_KEYS[league]
        except KeyError as error:
            raise ValueError(f"unknown league: {league}") from error
        try:
            response = self._session.get(
                f"{self._base_url}/sports/{sport}/odds",
                params={
                    "apiKey": self._api_key,
                    "regions": regions,
                    "markets": "h2h",
                    "oddsFormat": "decimal",
                    "dateFormat": "iso",
                },
                timeout=self._timeout,
            )
            response.raise_for_status()
            payload = response.json()
        except requests.RequestException as error:
            status = getattr(getattr(error, "response", None), "status_code", None)
            suffix = f" (HTTP {status})" if status is not None else ""
            # Do not chain requests exceptions: their URL contains the API key.
            raise OddsApiError(f"The Odds API request failed{suffix}") from None
        except ValueError:
            raise OddsApiError("The Odds API returned invalid JSON") from None
        self.last_quota = {
            "remaining": _header_int(response.headers, "x-requests-remaining"),
            "used": _header_int(response.headers, "x-requests-used"),
            "last_cost": _header_int(response.headers, "x-requests-last"),
        }
        if not isinstance(payload, list):
            raise OddsApiError("The Odds API response is invalid")
        return payload


def _header_int(headers: Any, name: str) -> int | None:
    try:
        value = headers.get(name)
        return None if value is None else int(value)
    except (AttributeError, TypeError, ValueError):
        return None


def summarize_1x2_event(event: dict[str, Any]) -> dict[str, Any] | None:
    """Calculate de-vig bookmaker probabilities and a consensus for one event."""
    home = str(event.get("home_team", ""))
    away = str(event.get("away_team", ""))
    if not home or not away:
        return None
    books: list[dict[str, Any]] = []
    for bookmaker in event.get("bookmakers") or []:
        for market in bookmaker.get("markets") or []:
            if market.get("key") != "h2h":
                continue
            prices = {
                str(outcome.get("name")): outcome.get("price")
                for outcome in market.get("outcomes") or []
            }
            try:
                odds = (float(prices[home]), float(prices["Draw"]), float(prices[away]))
                fair = devig_1x2(odds)
            except (KeyError, TypeError, ValueError):
                continue
            books.append(
                {
                    "key": bookmaker.get("key"),
                    "title": bookmaker.get("title"),
                    "last_update": market.get("last_update")
                    or bookmaker.get("last_update"),
                    "odds": {"home": odds[0], "draw": odds[1], "away": odds[2]},
                    "fair_probabilities": {
                        "home": fair[0],
                        "draw": fair[1],
                        "away": fair[2],
                    },
                }
            )
    if not books:
        return None
    # Median consensus: a single outlier bookmaker cannot skew the blend.
    consensus = tuple(
        median(book["fair_probabilities"][label] for book in books)
        for label in ("home", "draw", "away")
    )
    best = tuple(
        max(book["odds"][label] for book in books)
        for label in ("home", "draw", "away")
    )
    return {
        "event_id": event.get("id"),
        "commence_time": event.get("commence_time"),
        "home_team": home,
        "away_team": away,
        "bookmaker_count": len(books),
        "consensus_probabilities": {
            "home": consensus[0],
            "draw": consensus[1],
            "away": consensus[2],
        },
        "consensus_fair_odds": {
            "home": 1 / consensus[0],
            "draw": 1 / consensus[1],
            "away": 1 / consensus[2],
        },
        "best_available_odds": {"home": best[0], "draw": best[1], "away": best[2]},
        "bookmakers": books,
    }


def capture_odds_snapshot(
    client: OddsApiClient,
    *,
    leagues: Iterable[str],
    horizon: str,
    regions: str = "eu",
    captured_at: datetime | None = None,
    tolerance_minutes: int | None = None,
) -> dict[str, Any]:
    if horizon not in PREDICTION_HORIZONS:
        raise ValueError(f"unknown horizon: {horizon}")
    captured = ensure_utc(captured_at or datetime.now(timezone.utc))
    if tolerance_minutes is None:
        tolerance_minutes = 60 if horizon == "24h" else 15
    if tolerance_minutes < 0:
        raise ValueError("tolerance_minutes cannot be negative")
    tolerance_seconds = tolerance_minutes * 60
    league_payloads: dict[str, Any] = {}
    for league in leagues:
        events = client.current_1x2(league, regions=regions)
        summaries = [summary for event in events if (summary := summarize_1x2_event(event))]
        for summary in summaries:
            try:
                kickoff = ensure_utc(datetime.fromisoformat(summary["commence_time"]))
                scheduled = kickoff - PREDICTION_HORIZONS[horizon]
                timing_error = (captured - scheduled).total_seconds()
            except (TypeError, ValueError):
                summary["scheduled_cutoff_utc"] = None
                summary["timing_error_seconds"] = None
                summary["within_tolerance"] = False
            else:
                summary["scheduled_cutoff_utc"] = scheduled.isoformat()
                summary["timing_error_seconds"] = timing_error
                summary["within_tolerance"] = abs(timing_error) <= tolerance_seconds
        league_payloads[league] = {
            "events": events,
            "summaries": summaries,
            "eligible_summaries": [
                summary for summary in summaries if summary["within_tolerance"]
            ],
        }
    return {
        "schema_version": 1,
        "provider": "the-odds-api",
        "horizon": horizon,
        "captured_at_utc": captured.isoformat(),
        "tolerance_minutes": tolerance_minutes,
        "regions": regions,
        "leagues": league_payloads,
        "quota": client.last_quota,
    }


def save_odds_snapshot(snapshot: dict[str, Any], root: Path) -> Path:
    captured = datetime.fromisoformat(str(snapshot["captured_at_utc"]))
    timestamp = ensure_utc(captured).strftime("%Y%m%dT%H%M%SZ")
    destination = root / str(snapshot["horizon"]) / f"{timestamp}.json"
    destination.parent.mkdir(parents=True, exist_ok=True)
    if destination.exists():
        raise FileExistsError(f"odds snapshot already exists: {destination}")
    temporary = destination.with_suffix(".json.tmp")
    temporary.write_text(
        json.dumps(snapshot, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    temporary.replace(destination)
    return destination


def latest_odds_snapshot(root: Path) -> Path:
    candidates = sorted(root.glob("*/*.json"), key=lambda path: path.stat().st_mtime)
    if not candidates:
        raise FileNotFoundError(f"no odds snapshots found below {root}")
    return candidates[-1]


def load_market_summary(
    source: Path, home_team: str, away_team: str, *, league: str = "epl"
) -> tuple[dict[str, tuple[float, float, float]], dict[str, Any]]:
    """Load one eligible fixture from a saved, cutoff-validated odds snapshot."""
    try:
        payload = json.loads(source.read_text(encoding="utf-8"))
        league_payload = payload["leagues"][league]
    except (OSError, json.JSONDecodeError, KeyError, TypeError) as error:
        raise OddsSnapshotError("invalid odds snapshot") from error
    rows = [
        row
        for row in league_payload.get("eligible_summaries") or []
        if team_key(row.get("home_team", "")) == team_key(home_team)
        and team_key(row.get("away_team", "")) == team_key(away_team)
    ]
    if len(rows) != 1:
        raise OddsSnapshotError(
            "odds snapshot must contain exactly one eligible matching fixture"
        )
    row = rows[0]
    try:
        best = tuple(float(row["best_available_odds"][label]) for label in ("home", "draw", "away"))
        consensus = tuple(
            float(row["consensus_probabilities"][label])
            for label in ("home", "draw", "away")
        )
    except (KeyError, TypeError, ValueError) as error:
        raise OddsSnapshotError("matching odds summary is incomplete") from error
    market = {"best_available_odds": best, "consensus_probabilities": consensus}
    metadata = {
        "source": str(source),
        "provider": payload.get("provider"),
        "horizon": payload.get("horizon"),
        "captured_at_utc": payload.get("captured_at_utc"),
        "event_id": row.get("event_id"),
        "commence_time": row.get("commence_time"),
        "timing_error_seconds": row.get("timing_error_seconds"),
        "bookmaker_count": row.get("bookmaker_count"),
    }
    return market, metadata


def plan_odds_captures(
    snapshot: dict[str, Any],
    *,
    now: datetime | None = None,
    days: int = 30,
    credits_per_capture: int = 1,
) -> dict[str, Any]:
    """Build a no-network list of future T-24h/T-30m capture commands.

    The plan is capped by the remaining credit quota recorded in the
    snapshot so scheduled captures cannot silently exhaust the free plan.
    """
    if days < 1:
        raise ValueError("days must be at least 1")
    if credits_per_capture < 1:
        raise ValueError("credits_per_capture must be positive")
    current = ensure_utc(now or datetime.now(timezone.utc))
    end = current + timedelta(days=days)
    planned: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for league, payload in (snapshot.get("leagues") or {}).items():
        for summary in payload.get("summaries") or []:
            event_id = str(summary.get("event_id") or "")
            commence_time = summary.get("commence_time")
            if not event_id or not commence_time:
                continue
            try:
                kickoff = ensure_utc(datetime.fromisoformat(str(commence_time)))
            except ValueError:
                continue
            for horizon, delta in PREDICTION_HORIZONS.items():
                key = (event_id, horizon)
                capture_at = kickoff - delta
                if key in seen or not current <= capture_at <= end:
                    continue
                seen.add(key)
                planned.append(
                    {
                        "event_id": event_id,
                        "league": league,
                        "home_team": summary.get("home_team"),
                        "away_team": summary.get("away_team"),
                        "kickoff_utc": kickoff.isoformat(),
                        "horizon": horizon,
                        "capture_at_utc": capture_at.isoformat(),
                        "estimated_credits": credits_per_capture,
                        "command": (
                            ".venv\\Scripts\\python.exe -m football_quant "
                            f"odds-snapshot --horizon {horizon} --leagues {league} "
                            "--regions eu"
                        ),
                    }
                )
    planned = sorted(planned, key=lambda item: (item["capture_at_utc"], item["event_id"]))
    remaining = (snapshot.get("quota") or {}).get("remaining")
    truncated = False
    if isinstance(remaining, int) and remaining >= 0:
        limit = remaining // credits_per_capture
        if len(planned) > limit:
            planned = planned[:limit]
            truncated = True
    return {
        "captures": planned,
        "credit_estimate": len(planned) * credits_per_capture,
        "quota_remaining": remaining,
        "credits_per_capture": credits_per_capture,
        "quota_truncated": truncated,
    }
