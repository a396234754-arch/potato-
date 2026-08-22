$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $PSScriptRoot
$python = Join-Path $projectRoot '.venv\Scripts\python.exe'
$installer = Join-Path $PSScriptRoot 'install_odds_tasks.ps1'
$logRoot = Join-Path $projectRoot 'reports\scheduled'
$logFile = Join-Path $logRoot 'daily-planner.log'

function Invoke-NativeCommand {
    param(
        [Parameter(Mandatory = $true)]
        [scriptblock]$Command
    )

    $previousPreference = $ErrorActionPreference
    try {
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

$oddsKey = [Environment]::GetEnvironmentVariable('THE_ODDS_API_KEY', 'User')
if ([string]::IsNullOrWhiteSpace($oddsKey)) {
    throw 'THE_ODDS_API_KEY is not configured for the current Windows user.'
}
$fixturesKey = [Environment]::GetEnvironmentVariable('FOOTBALL_DATA_ORG_KEY', 'User')
if ([string]::IsNullOrWhiteSpace($fixturesKey)) {
    throw 'FOOTBALL_DATA_ORG_KEY is not configured for the current Windows user.'
}
$env:THE_ODDS_API_KEY = $oddsKey
$env:FOOTBALL_DATA_ORG_KEY = $fixturesKey
Remove-Variable oddsKey, fixturesKey -ErrorAction SilentlyContinue
New-Item -ItemType Directory -Path $logRoot -Force | Out-Null

Push-Location $projectRoot
try {
    $started = [DateTimeOffset]::Now.ToString('o')
    $today = [DateTime]::UtcNow.Date
    $start = $today.AddDays(-14)
    $end = $today.AddDays(60)
    $matchesResult = Invoke-NativeCommand {
        & $python -m football_quant fetch
    }
    $matchesOutput = $matchesResult.Output
    $matchesExit = $matchesResult.ExitCode
    $fixturesResult = Invoke-NativeCommand {
        & $python -m football_quant football-data-fixtures `
            --start $start.ToString('yyyy-MM-dd') `
            --end $end.ToString('yyyy-MM-dd') --leagues epl
    }
    $fixturesOutput = $fixturesResult.Output
    $fixturesExit = $fixturesResult.ExitCode
    if ($fixturesExit -eq 0) {
        $syncResult = Invoke-NativeCommand {
            & $python -m football_quant sync-official-results
        }
        $syncOutput = $syncResult.Output
        $syncExit = $syncResult.ExitCode
    }
    else {
        $syncOutput = @('Skipped because fixture refresh failed.')
        $syncExit = 1
    }
    $eloResult = Invoke-NativeCommand {
        & $python -m football_quant fetch-elo --date $today.ToString('yyyy-MM-dd')
    }
    $eloOutput = $eloResult.Output
    $eloExit = $eloResult.ExitCode
    $latestElo = Get-ChildItem -LiteralPath (Join-Path $projectRoot 'data\clubelo') `
        -Filter '????-??-??.csv' -File | Sort-Object Name | Select-Object -Last 1
    $eloCachedFresh = $false
    if ($null -ne $latestElo) {
        $eloDate = [DateTime]::ParseExact(
            $latestElo.BaseName,
            'yyyy-MM-dd',
            [Globalization.CultureInfo]::InvariantCulture
        )
        $eloCachedFresh = ([DateTime]::UtcNow.Date - $eloDate.Date).TotalDays -le 14
    }
    $eloReady = $eloExit -eq 0 -or $eloCachedFresh
    if ($matchesExit -eq 0 -and $fixturesExit -eq 0 -and $syncExit -eq 0 `
        -and $eloReady) {
        $snapshotResult = Invoke-NativeCommand {
            & $python -m football_quant odds-snapshot `
                --horizon 24h --leagues epl --regions eu
        }
        $snapshotOutput = $snapshotResult.Output
        $snapshotExit = $snapshotResult.ExitCode
    }
    else {
        $snapshotOutput = @('Skipped because one or more required data refreshes failed.')
        $snapshotExit = 1
    }
    if ($snapshotExit -eq 0) {
        $installResult = Invoke-NativeCommand {
            & powershell.exe -NoProfile -ExecutionPolicy Bypass `
                -File $installer -Days 30
        }
        $installOutput = $installResult.Output
        $installExit = $installResult.ExitCode
    }
    else {
        $installOutput = @('Skipped because odds discovery failed.')
        $installExit = 1
    }
    $monitorResult = Invoke-NativeCommand {
        & $python -m football_quant operations-status
    }
    $monitorOutput = $monitorResult.Output
    $monitorExit = $monitorResult.ExitCode
    $record = @(
        "[$started] matches_exit=$matchesExit fixtures_exit=$fixturesExit sync_exit=$syncExit elo_exit=$eloExit elo_cached=$($eloExit -ne 0 -and $eloCachedFresh) snapshot_exit=$snapshotExit install_exit=$installExit monitor_exit=$monitorExit"
        ($matchesOutput | Out-String).TrimEnd()
        ($fixturesOutput | Out-String).TrimEnd()
        ($syncOutput | Out-String).TrimEnd()
        ($eloOutput | Out-String).TrimEnd()
        ($snapshotOutput | Out-String).TrimEnd()
        ($installOutput | Out-String).TrimEnd()
        ($monitorOutput | Out-String).TrimEnd()
    ) -join [Environment]::NewLine
    Add-Content -LiteralPath $logFile -Value $record -Encoding UTF8
    if ($matchesExit -ne 0 -or $fixturesExit -ne 0 -or $syncExit -ne 0 `
        -or -not $eloReady `
        -or $snapshotExit -ne 0 -or $installExit -ne 0 -or $monitorExit -ne 0) {
        throw "Daily EPL planner failed; see $logFile"
    }
}
finally {
    $env:THE_ODDS_API_KEY = $null
    $env:FOOTBALL_DATA_ORG_KEY = $null
    Pop-Location
}
