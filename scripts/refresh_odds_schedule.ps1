$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $PSScriptRoot
$python = Join-Path $projectRoot '.venv\Scripts\python.exe'
$installer = Join-Path $PSScriptRoot 'install_odds_tasks.ps1'
$logRoot = Join-Path $projectRoot 'reports\scheduled'
$logFile = Join-Path $logRoot 'odds-refresh.log'

function Invoke-NativeCommand {
    param(
        [Parameter(Mandatory = $true)]
        [scriptblock]$Command
    )

    $previousPreference = $ErrorActionPreference
    try {
        # Windows PowerShell 5.1 wraps native stderr as ErrorRecord objects. Some
        # dependencies write INFO logs there, so rely on the process exit code.
        $ErrorActionPreference = 'Continue'
        $output = & $Command 2>&1
        $exitCode = $LASTEXITCODE
    }
    finally {
        $ErrorActionPreference = $previousPreference
    }
    [pscustomobject]@{
        Output = @($output)
        ExitCode = $exitCode
    }
}

function Test-NonEmptyFile {
    param(
        [Parameter(Mandatory = $true)]
        [string]$Path
    )

    return (Test-Path -LiteralPath $Path -PathType Leaf) -and `
        ((Get-Item -LiteralPath $Path).Length -gt 0)
}

$token = [Environment]::GetEnvironmentVariable('THE_ODDS_API_KEY', 'User')
if ([string]::IsNullOrWhiteSpace($token)) {
    throw 'THE_ODDS_API_KEY is not configured for the current Windows user.'
}
$env:THE_ODDS_API_KEY = $token
Remove-Variable token -ErrorAction SilentlyContinue
New-Item -ItemType Directory -Path $logRoot -Force | Out-Null

Push-Location $projectRoot
try {
    $started = [DateTimeOffset]::Now.ToString('o')
    $snapshotResult = Invoke-NativeCommand {
        & $python -m football_quant odds-snapshot `
            --horizon 24h --leagues epl --regions eu
    }
    $snapshotOutput = $snapshotResult.Output
    $snapshotExit = $snapshotResult.ExitCode
    if ($snapshotExit -ne 0) {
        throw "Odds discovery failed: $($snapshotOutput | Out-String)"
    }
    $eloResult = Invoke-NativeCommand { & $python -m football_quant fetch-elo }
    $eloOutput = $eloResult.Output
    $eloExit = $eloResult.ExitCode
    $installResult = Invoke-NativeCommand {
        & powershell.exe -NoProfile -ExecutionPolicy Bypass -File $installer -Days 30
    }
    $installOutput = $installResult.Output
    $installExit = $installResult.ExitCode
    $matchesResult = Invoke-NativeCommand { & $python -m football_quant fetch }
    $matchesOutput = $matchesResult.Output
    $matchesExit = $matchesResult.ExitCode
    $xgResult = Invoke-NativeCommand { & $python -m football_quant fetch-xg }
    $xgOutput = $xgResult.Output
    $xgExit = $xgResult.ExitCode
    $eloHistoryResult = Invoke-NativeCommand { & $python -m football_quant fetch-elo-history }
    $eloHistoryOutput = $eloHistoryResult.Output
    $eloHistoryExit = $eloHistoryResult.ExitCode
    $backtestResult = Invoke-NativeCommand {
        & $python -m football_quant backtest `
            --test-start 2022-08-01 `
            --xg-data data\epl_xg.csv `
            --elo-data data\clubelo\history.csv `
            --elo-weight 0.1 `
            --refit-every 10 `
            --output reports\backtest_market.csv
    }
    $backtestOutput = $backtestResult.Output
    $backtestExit = $backtestResult.ExitCode
    if ($backtestExit -eq 0) {
        $marketCalibrationResult = Invoke-NativeCommand {
            & $python -m football_quant calibrate-market `
                --backtest reports\backtest_market.csv `
                --validation-start 2025-08-01 `
                --min-train 500
        }
        $marketCalibrationOutput = $marketCalibrationResult.Output
        $marketCalibrationExit = $marketCalibrationResult.ExitCode
    }
    else {
        $marketCalibrationOutput = @('Skipped because rolling backtest failed.')
        $marketCalibrationExit = 1
    }
    $evaluationResult = Invoke-NativeCommand { & $python -m football_quant evaluate-live }
    $evaluationOutput = $evaluationResult.Output
    $evaluationExit = $evaluationResult.ExitCode
    $calibrationResult = Invoke-NativeCommand { & $python -m football_quant calibration-report }
    $calibrationOutput = $calibrationResult.Output
    $calibrationExit = $calibrationResult.ExitCode
    $monitorResult = Invoke-NativeCommand { & $python -m football_quant operations-status }
    $monitorOutput = $monitorResult.Output
    $monitorExit = $monitorResult.ExitCode

    $eloSnapshotAvailable = $null -ne (Get-ChildItem `
        -LiteralPath (Join-Path $projectRoot 'data\clubelo') `
        -Filter '????-??-??.csv' -File | Where-Object { $_.Length -gt 0 } | Select-Object -First 1)
    $eloHistoryAvailable = Test-NonEmptyFile `
        (Join-Path $projectRoot 'data\clubelo\history.csv')
    $matchesAvailable = Test-NonEmptyFile (Join-Path $projectRoot 'data\epl_matches.csv')
    $marketCalibrationAvailable = Test-NonEmptyFile `
        (Join-Path $projectRoot 'models\market_calibration.json')
    $eloReady = $eloExit -eq 0 -or $eloSnapshotAvailable
    $eloHistoryReady = $eloHistoryExit -eq 0 -or $eloHistoryAvailable
    $matchesReady = $matchesExit -eq 0 -or $matchesAvailable
    $marketCalibrationReady = $marketCalibrationExit -eq 0 -or $marketCalibrationAvailable
    $record = @(
        "[$started] snapshot_exit=$snapshotExit elo_exit=$eloExit elo_cached=$($eloExit -ne 0 -and $eloSnapshotAvailable) install_exit=$installExit matches_exit=$matchesExit matches_cached=$($matchesExit -ne 0 -and $matchesAvailable) xg_exit=$xgExit elo_history_exit=$eloHistoryExit elo_history_cached=$($eloHistoryExit -ne 0 -and $eloHistoryAvailable) backtest_exit=$backtestExit market_calibration_exit=$marketCalibrationExit market_calibration_cached=$($marketCalibrationExit -ne 0 -and $marketCalibrationAvailable) evaluation_exit=$evaluationExit calibration_exit=$calibrationExit monitor_exit=$monitorExit"
        ($snapshotOutput | Out-String).TrimEnd()
        ($eloOutput | Out-String).TrimEnd()
        ($installOutput | Out-String).TrimEnd()
        ($matchesOutput | Out-String).TrimEnd()
        ($xgOutput | Out-String).TrimEnd()
        ($eloHistoryOutput | Out-String).TrimEnd()
        ($backtestOutput | Out-String).TrimEnd()
        ($marketCalibrationOutput | Out-String).TrimEnd()
        ($evaluationOutput | Out-String).TrimEnd()
        ($calibrationOutput | Out-String).TrimEnd()
        ($monitorOutput | Out-String).TrimEnd()
    ) -join [Environment]::NewLine
    Add-Content -LiteralPath $logFile -Value $record -Encoding UTF8
    if (-not $eloReady -or $installExit -ne 0 -or -not $matchesReady `
        -or $xgExit -ne 0 -or -not $eloHistoryReady -or $evaluationExit -ne 0 `
        -or -not $marketCalibrationReady -or $calibrationExit -ne 0 `
        -or $monitorExit -ne 0) {
        throw "Odds task refresh failed; see $logFile"
    }
}
finally {
    $env:THE_ODDS_API_KEY = $null
    Pop-Location
}
