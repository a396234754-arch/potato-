from datetime import datetime, timezone

import pytest

from football_quant.snapshots import LEAGUES, parse_utc_datetime, prediction_cutoffs


def test_api_football_league_ids():
    assert LEAGUES["epl"].api_football_id == 39


def test_prediction_cutoffs_are_24h_and_30m_before_kickoff():
    kickoff = datetime(2026, 9, 1, 19, 0, tzinfo=timezone.utc)
    cutoffs = prediction_cutoffs(kickoff)
    assert cutoffs["24h"] == datetime(2026, 8, 31, 19, 0, tzinfo=timezone.utc)
    assert cutoffs["30m"] == datetime(2026, 9, 1, 18, 30, tzinfo=timezone.utc)


def test_parse_datetime_normalizes_to_utc():
    assert parse_utc_datetime("2026-09-01T20:00:00+01:00") == datetime(
        2026, 9, 1, 19, 0, tzinfo=timezone.utc
    )


def test_naive_datetime_is_rejected():
    with pytest.raises(ValueError, match="timezone"):
        prediction_cutoffs(datetime(2026, 9, 1, 19, 0))
