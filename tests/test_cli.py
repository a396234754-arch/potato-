from __future__ import annotations

import json
import sys

import pytest

from football_quant import cli


def run_cli(monkeypatch, capsys, *arguments: str) -> dict:
    monkeypatch.setattr(sys, "argv", ["football-quant", *arguments])
    cli.main()
    return json.loads(capsys.readouterr().out)


def test_parser_exposes_safe_prediction_defaults():
    args = cli._parser().parse_args(["predict", "Arsenal", "Chelsea"])

    assert args.xi == pytest.approx(0.001)
    assert args.bankroll == 0
    assert args.kelly_multiplier == pytest.approx(0.25)
    assert args.max_total == pytest.approx(0.02)


def test_snapshot_plan_prints_utc_cutoffs(monkeypatch, capsys):
    output = run_cli(
        monkeypatch,
        capsys,
        "snapshot-plan",
        "42",
        "2026-08-23T15:00:00+01:00",
    )

    assert output["fixture_id"] == 42
    assert output["kickoff_utc"] == "2026-08-23T14:00:00+00:00"
    assert output["cutoffs"]["24h"] == "2026-08-22T14:00:00+00:00"
    assert output["cutoffs"]["30m"] == "2026-08-23T13:30:00+00:00"


def test_compare_market_prints_probabilities_and_stakes(monkeypatch, capsys):
    output = run_cli(
        monkeypatch,
        capsys,
        "compare-market",
        "--model",
        "0.6",
        "0.25",
        "0.15",
        "--odds",
        "2.0",
        "3.5",
        "5.0",
        "--bankroll",
        "1000",
    )

    selections = {row["outcome"]: row for row in output["selections"]}
    assert selections["home"]["model_probability"] == pytest.approx(0.6)
    assert selections["away"]["decimal_odds"] == pytest.approx(5.0)
    assert sum(row["stake"] for row in output["selections"]) <= 20


def test_calibration_report_handles_missing_input(monkeypatch, capsys, tmp_path):
    destination = tmp_path / "nested" / "calibration.json"

    output = run_cli(
        monkeypatch,
        capsys,
        "calibration-report",
        "--input",
        str(tmp_path / "missing.csv"),
        "--output",
        str(destination),
        "--bins",
        "7",
    )

    assert output["status"] == "collecting"
    assert output["matches"] == 0
    assert output["bins"] == 7
    assert json.loads(destination.read_text(encoding="utf-8"))["status"] == "collecting"


def test_doctor_returns_nonzero_when_health_checks_fail(monkeypatch, capsys):
    monkeypatch.setattr(
        "football_quant.doctor.project_health",
        lambda: {"ready": False, "failures": 2, "checks": []},
    )
    monkeypatch.setattr(sys, "argv", ["football-quant", "doctor"])

    with pytest.raises(SystemExit) as error:
        cli.main()

    assert error.value.code == 1
    assert json.loads(capsys.readouterr().out)["failures"] == 2


def test_replay_returns_nonzero_for_mismatch(monkeypatch, capsys, tmp_path):
    source = tmp_path / "prediction.json"
    monkeypatch.setattr(
        "football_quant.replay.replay_prediction",
        lambda path, tolerance: {
            "matched": False,
            "source": str(path),
            "tolerance": tolerance,
        },
    )
    monkeypatch.setattr(
        sys,
        "argv",
        ["football-quant", "replay-prediction", str(source), "--tolerance", "1e-8"],
    )

    with pytest.raises(SystemExit) as error:
        cli.main()

    assert error.value.code == 1
    printed = capsys.readouterr().out
    assert json.loads(printed[printed.find("{") :])["tolerance"] == pytest.approx(1e-8)
