"""Leakage-safe summaries of saved Premier League pre-match context."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .snapshots import PREDICTION_HORIZONS
from .team_names import team_key


class PrematchContextError(ValueError):
    pass


def _number(value: Any, default: float = 0.0) -> float:
    try:
        result = float(value)
    except (TypeError, ValueError):
        return default
    return result if result >= 0 else default


def _availability_probability(player: dict[str, Any], horizon: str) -> float:
    chance_field = "chance_this_round" if horizon == "30m" else "chance_next_round"
    chance = player.get(chance_field)
    if chance is not None:
        return min(1.0, max(0.0, _number(chance) / 100.0))
    status = str(player.get("status") or "").lower()
    return {"a": 1.0, "d": 0.75, "i": 0.0, "s": 0.0, "u": 0.0}.get(status, 0.5)


def _player_strength(player: dict[str, Any]) -> float:
    """Conservative free FPL strength proxy; normalized within each squad."""
    minutes = _number(player.get("minutes"))
    starts = _number(player.get("starts"))
    points = _number(player.get("total_points"))
    cost = _number(player.get("now_cost")) / 10.0
    influence = _number(player.get("influence"))
    return max(0.1, minutes / 900.0 + starts / 10.0 + points / 25.0 + cost / 20.0 + influence / 250.0)


def _load_object(source: Path) -> dict[str, Any]:
    try:
        payload = json.loads(source.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise PrematchContextError(f"invalid pre-match snapshot: {source}") from error
    if not isinstance(payload, dict):
        raise PrematchContextError(f"pre-match snapshot must be an object: {source}")
    return payload


def _utc(value: str | datetime, *, field: str) -> datetime:
    try:
        parsed = value if isinstance(value, datetime) else datetime.fromisoformat(str(value))
    except ValueError as error:
        raise PrematchContextError(f"invalid {field}") from error
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise PrematchContextError(f"{field} must include a timezone")
    return parsed.astimezone(timezone.utc)


def _validate_capture(
    payload: dict[str, Any], kickoff: datetime, *, as_of: datetime | None = None
) -> float:
    captured = _utc(payload.get("captured_at_utc", ""), field="captured_at_utc")
    if captured > kickoff:
        raise PrematchContextError("pre-match snapshot was captured after kickoff")
    if as_of is not None and captured > _utc(as_of, field="as_of"):
        raise PrematchContextError("pre-match snapshot was captured after the feature cutoff")
    horizon = str(payload.get("horizon") or "")
    try:
        scheduled = kickoff - PREDICTION_HORIZONS[horizon]
    except KeyError as error:
        raise PrematchContextError("pre-match snapshot has an invalid horizon") from error
    timing_error = (captured - scheduled).total_seconds()
    tolerance_seconds = 3600 if horizon == "24h" else 900
    if abs(timing_error) > tolerance_seconds:
        raise PrematchContextError("pre-match snapshot is outside the horizon tolerance")
    return timing_error


def _player_summary(player: dict[str, Any]) -> dict[str, Any]:
    return {
        "name": player.get("web_name")
        or player.get("name")
        or " ".join(
            str(player.get(part) or "").strip()
            for part in ("first_name", "second_name")
        ).strip(),
        "status": player.get("status"),
        "news": player.get("news") or player.get("reason") or "",
        "chance_next_round": player.get("chance_next_round"),
        "position": player.get("position"),
        "minutes": player.get("minutes"),
        "starts": player.get("starts"),
        "total_points": player.get("total_points"),
    }


def load_fpl_context(
    source: Path,
    home_team: str,
    away_team: str,
    *,
    kickoff: datetime,
    as_of: datetime | None = None,
) -> dict[str, Any]:
    payload = _load_object(source)
    if payload.get("provider") != "fantasy-premier-league-public":
        raise PrematchContextError("snapshot is not an FPL availability snapshot")
    kickoff_utc = _utc(kickoff, field="kickoff")
    timing_error = _validate_capture(payload, kickoff_utc, as_of=as_of)
    result: dict[str, Any] = {
        "source": str(source),
        "provider": payload["provider"],
        "horizon": payload.get("horizon"),
        "captured_at_utc": payload.get("captured_at_utc"),
        "timing_error_seconds": timing_error,
        "confirmed_lineup_available": False,
    }
    all_players = [row for row in payload.get("players") or [] if isinstance(row, dict)]
    unavailable = payload.get("unavailable") or []
    for label, team in (("home", home_team), ("away", away_team)):
        squad = [row for row in all_players if team_key(row.get("team", "")) == team_key(team)]
        squad_strength = sum(_player_strength(row) for row in squad)
        players = []
        unavailable_impact = 0.0
        for row in unavailable:
            if not isinstance(row, dict) or team_key(row.get("team", "")) != team_key(team):
                continue
            strength_share = 0.0 if squad_strength <= 0 else _player_strength(row) / squad_strength
            availability = _availability_probability(row, str(payload.get("horizon") or ""))
            impact = strength_share * (1.0 - availability)
            summary = _player_summary(row)
            summary.update(
                {
                    "availability_probability": availability,
                    "squad_strength_share": strength_share,
                    "unavailable_impact": impact,
                }
            )
            players.append(summary)
            unavailable_impact += impact
        result[label] = {
            "team": team,
            "unavailable_count": len(players),
            "unavailable_impact": min(1.0, unavailable_impact),
            "players": players,
        }
    return result


def _api_team(row: dict[str, Any]) -> str:
    team = row.get("team") or {}
    return str(team.get("name") or "") if isinstance(team, dict) else str(team)


def _api_player(row: dict[str, Any]) -> dict[str, Any]:
    player = row.get("player") or {}
    name = player.get("name") if isinstance(player, dict) else player
    return {
        "name": name,
        "type": row.get("type"),
        "reason": row.get("reason"),
    }


def load_api_football_context(
    source: Path, home_team: str, away_team: str, *, kickoff: datetime
) -> dict[str, Any]:
    payload = _load_object(source)
    if payload.get("provider") != "api-football-free":
        raise PrematchContextError("snapshot is not an API-Football snapshot")
    kickoff_utc = _utc(kickoff, field="kickoff")
    timing_error = _validate_capture(payload, kickoff_utc)
    injuries = [row for row in payload.get("injuries") or [] if isinstance(row, dict)]
    lineups = [row for row in payload.get("lineups") or [] if isinstance(row, dict)]
    result: dict[str, Any] = {
        "source": str(source),
        "provider": payload["provider"],
        "fixture_id": payload.get("fixture_id"),
        "horizon": payload.get("horizon"),
        "captured_at_utc": payload.get("captured_at_utc"),
        "timing_error_seconds": timing_error,
        "lineups_requested": bool(payload.get("lineups_requested")),
    }
    for label, team in (("home", home_team), ("away", away_team)):
        team_injuries = [
            _api_player(row) for row in injuries if team_key(_api_team(row)) == team_key(team)
        ]
        team_lineups = [row for row in lineups if team_key(_api_team(row)) == team_key(team)]
        lineup = team_lineups[0] if len(team_lineups) == 1 else None
        starters = []
        if lineup is not None:
            for entry in lineup.get("startXI") or []:
                player = entry.get("player") or {}
                starters.append(player.get("name") if isinstance(player, dict) else player)
        result[label] = {
            "team": team,
            "injury_count": len(team_injuries),
            "injuries": team_injuries,
            "confirmed_lineup_available": len(starters) > 0,
            "starters": starters,
        }
    return result
