from __future__ import annotations

import pandas as pd

from football_quant.doctor import project_health


def test_project_health_reports_missing_core_data(tmp_path, monkeypatch):
    for name in ("FOOTBALL_DATA_ORG_KEY", "THE_ODDS_API_KEY", "API_FOOTBALL_KEY"):
        monkeypatch.delenv(name, raising=False)
    health = project_health(tmp_path)
    assert health["ready"] is False
    assert health["failures"] >= 3
    assert all("KEY" not in check["detail"] for check in health["checks"])
