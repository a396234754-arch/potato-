"""Small, explicit team-name matching helpers for Premier League providers."""

from __future__ import annotations

import re

import pandas as pd


ALIASES = {
    "afcbournemouth": "bournemouth",
    "astonvilla": "astonvilla",
    "brightonandhovealbion": "brighton",
    "brightonhovealbion": "brighton",
    "coventrycity": "coventry",
    "hullcity": "hull",
    "ipswichtown": "ipswich",
    "leedsunited": "leeds",
    "manchestercity": "mancity",
    "manchesterunited": "manunited",
    # Fantasy Premier League provider spellings.
    "manutd": "manunited",
    "spurs": "tottenham",
    "newcastleunited": "newcastle",
    "nottinghamforest": "nottmforest",
    "tottenhamhotspur": "tottenham",
    "westhamunited": "westham",
    "wolverhamptonwanderers": "wolves",
}


def team_key(name: str) -> str:
    """Return a conservative provider-independent comparison key."""
    words = re.findall(r"[a-z0-9]+", str(name).casefold())
    if words[-2:] == ["football", "club"]:
        words = words[:-2]
    elif words and words[-1] in {"afc", "fc"}:
        words = words[:-1]
    key = "".join(words)
    return ALIASES.get(key, key)


def resolve_team_name(name: str, candidates: set[str]) -> str:
    """Resolve one provider name to exactly one available canonical name."""
    matches = [candidate for candidate in candidates if team_key(candidate) == team_key(name)]
    if len(matches) > 1:
        raise ValueError(f"ambiguous team name: {name}")
    return matches[0] if matches else name


def trained_teams(matches: pd.DataFrame, *, min_matches: int = 6) -> set[str]:
    """Return teams with enough league observations for a team-specific model."""
    if min_matches < 1:
        raise ValueError("min_matches must be at least 1")
    counts = pd.concat([matches["home_team"], matches["away_team"]]).value_counts()
    return set(counts.loc[counts >= min_matches].index.astype(str))
