"""League identifiers and leakage-safe pre-match snapshot schedules."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone


@dataclass(frozen=True)
class League:
    key: str
    name: str
    api_football_id: int


LEAGUES = {
    "epl": League("epl", "Premier League", 39),
}

PREDICTION_HORIZONS = {
    "24h": timedelta(hours=24),
    "30m": timedelta(minutes=30),
}


def ensure_utc(value: datetime) -> datetime:
    """Return an aware UTC datetime and reject ambiguous naive values."""
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("datetime must include a timezone")
    return value.astimezone(timezone.utc)


def parse_utc_datetime(value: str) -> datetime:
    """Parse an ISO-8601 datetime and normalize it to UTC."""
    normalized = value[:-1] + "+00:00" if value.endswith("Z") else value
    try:
        parsed = datetime.fromisoformat(normalized)
    except ValueError as error:
        raise ValueError(f"invalid ISO-8601 datetime: {value}") from error
    return ensure_utc(parsed)


def prediction_cutoffs(kickoff: datetime) -> dict[str, datetime]:
    """Return the two agreed snapshot times for a fixture."""
    kickoff_utc = ensure_utc(kickoff)
    return {
        name: kickoff_utc - offset
        for name, offset in PREDICTION_HORIZONS.items()
    }
