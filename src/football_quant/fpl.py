"""Public Premier League player availability from Fantasy Premier League."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import requests

from .snapshots import PREDICTION_HORIZONS, ensure_utc


FPL_BOOTSTRAP_URL = "https://fantasy.premierleague.com/api/bootstrap-static/"


class FplError(RuntimeError):
    pass


class FplClient:
    def __init__(
        self,
        *,
        session: requests.Session | None = None,
        timeout: float = 30,
        url: str = FPL_BOOTSTRAP_URL,
    ) -> None:
        self._session = session or requests.Session()
        self._timeout = timeout
        self._url = url

    def bootstrap(self) -> dict[str, Any]:
        try:
            response = self._session.get(self._url, timeout=self._timeout)
            response.raise_for_status()
            payload = response.json()
        except requests.RequestException as error:
            status = getattr(getattr(error, "response", None), "status_code", None)
            suffix = f" (HTTP {status})" if status is not None else ""
            raise FplError(f"FPL availability request failed{suffix}") from None
        except ValueError:
            raise FplError("FPL returned invalid JSON") from None
        if not isinstance(payload, dict):
            raise FplError("FPL response is invalid")
        return payload


def capture_availability(
    client: FplClient,
    *,
    horizon: str,
    captured_at: datetime | None = None,
) -> dict[str, Any]:
    if horizon not in PREDICTION_HORIZONS:
        raise ValueError(f"unknown horizon: {horizon}")
    payload = client.bootstrap()
    teams = {
        int(team["id"]): str(team["name"])
        for team in payload.get("teams") or []
        if team.get("id") is not None
    }
    positions = {
        int(position["id"]): str(position.get("singular_name_short") or "")
        for position in payload.get("element_types") or []
        if position.get("id") is not None
    }
    players = []
    for player in payload.get("elements") or []:
        team_id = player.get("team")
        players.append(
            {
                "player_id": player.get("id"),
                "team_id": team_id,
                "team": teams.get(team_id),
                "first_name": player.get("first_name"),
                "second_name": player.get("second_name"),
                "web_name": player.get("web_name"),
                "status": player.get("status"),
                "news": player.get("news") or "",
                "news_added": player.get("news_added"),
                "chance_this_round": player.get("chance_of_playing_this_round"),
                "chance_next_round": player.get("chance_of_playing_next_round"),
                "position": positions.get(player.get("element_type")),
                "minutes": player.get("minutes"),
                "starts": player.get("starts"),
                "total_points": player.get("total_points"),
                "now_cost": player.get("now_cost"),
                "influence": player.get("influence"),
                "ict_index": player.get("ict_index"),
                "expected_goal_involvements": player.get(
                    "expected_goal_involvements"
                ),
            }
        )
    chance_field = "chance_this_round" if horizon == "30m" else "chance_next_round"
    unavailable = [
        player
        for player in players
        if player["status"] != "a"
        or bool(player["news"])
        or (
            player[chance_field] is not None
            and player[chance_field] < 100
        )
    ]
    captured = ensure_utc(captured_at or datetime.now(timezone.utc))
    return {
        "schema_version": 1,
        "provider": "fantasy-premier-league-public",
        "horizon": horizon,
        "captured_at_utc": captured.isoformat(),
        "confirmed_lineup_available": False,
        "confirmed_lineup_reason": (
            "FPL provides player availability, not confirmed starting lineups"
        ),
        "team_count": len(teams),
        "player_count": len(players),
        "unavailable_count": len(unavailable),
        "players": players,
        "unavailable": unavailable,
    }


def save_availability(snapshot: dict[str, Any], root: Path) -> Path:
    captured = datetime.fromisoformat(str(snapshot["captured_at_utc"]))
    timestamp = ensure_utc(captured).strftime("%Y%m%dT%H%M%SZ")
    destination = root / str(snapshot["horizon"]) / f"{timestamp}.json"
    destination.parent.mkdir(parents=True, exist_ok=True)
    if destination.exists():
        raise FileExistsError(f"availability snapshot already exists: {destination}")
    temporary = destination.with_suffix(".json.tmp")
    temporary.write_text(
        json.dumps(snapshot, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    temporary.replace(destination)
    return destination
