from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]


def test_scheduled_capture_uses_virtual_bankroll() -> None:
    script = (PROJECT_ROOT / "scripts" / "capture_odds.ps1").read_text(encoding="utf-8")

    assert "[double]$Bankroll = 10000" in script
    assert "--bankroll $Bankroll" in script
    assert "health_exit=$healthExit" in script
    assert "$healthExit -eq 0" in script
    assert "replay-prediction $predictionPayload.output" in script
    assert "replay_exit=$replayExit" in script
    assert "Prediction artifact contains no eligible fixtures" in script


def test_weekly_refresh_uses_native_exit_codes() -> None:
    script = (PROJECT_ROOT / "scripts" / "refresh_odds_schedule.ps1").read_text(
        encoding="utf-8"
    )

    assert "function Invoke-NativeCommand" in script
    assert "$ErrorActionPreference = 'Continue'" in script
    assert "$eloExit = $eloResult.ExitCode" in script
    assert "$eloReady = $eloExit -eq 0 -or $eloSnapshotAvailable" in script
    assert "elo_cached=" in script
    assert "$matchesReady = $matchesExit -eq 0 -or $matchesAvailable" in script
    assert "matches_cached=" in script
    assert "calibration-report" in script
    assert "calibration_exit=" in script
    assert "calibrate-market" in script
    assert "market_calibration_cached=" in script


def test_task_installer_adds_daily_planner_retries_and_long_weekly_limit() -> None:
    script = (PROJECT_ROOT / "scripts" / "install_odds_tasks.ps1").read_text(encoding="utf-8")
    assert "FootballQuant-Odds-DailyPlanner" in script
    assert "-RestartCount 3" in script
    assert "New-TimeSpan -Hours 2" in script
    assert "RunOnlyIfNetworkAvailable" in script
    assert "Unregister-ScheduledTask" in script
    assert "expired-task-removed=" in script


def test_daily_planner_uses_native_exit_codes() -> None:
    script = (PROJECT_ROOT / "scripts" / "refresh_fixture_tasks_daily.ps1").read_text(
        encoding="utf-8"
    )

    assert "function Invoke-NativeCommand" in script
    assert "$ErrorActionPreference = 'Continue'" in script
    assert "$snapshotExit = $snapshotResult.ExitCode" in script
    assert "$installExit = $installResult.ExitCode" in script
    assert "$monitorExit = $monitorResult.ExitCode" in script
    assert "football-data-fixtures" in script
    assert "$matchesExit = $matchesResult.ExitCode" in script
    assert "$fixturesExit = $fixturesResult.ExitCode" in script
    assert "sync-official-results" in script
    assert "$syncExit = $syncResult.ExitCode" in script
    assert "$eloExit = $eloResult.ExitCode" in script
    assert "$eloReady = $eloExit -eq 0 -or $eloCachedFresh" in script
    assert "elo_cached=" in script
