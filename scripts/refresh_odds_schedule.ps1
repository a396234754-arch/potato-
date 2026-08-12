$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $PSScriptRoot
$python = Join-Path $projectRoot '.venv\Scripts\python.exe'
$installer = Join-Path $PSScriptRoot 'install_odds_tasks.ps1'
$logRoot = Join-Path $projectRoot 'reports\scheduled'
$logFile = Join-Path $logRoot 'odds-refresh.log'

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
    $snapshotOutput = & $python -m football_quant odds-snapshot `
        --horizon 24h --leagues epl --regions eu 2>&1
    $snapshotExit = $LASTEXITCODE
    if ($snapshotExit -ne 0) {
        throw "Odds discovery failed: $($snapshotOutput | Out-String)"
    }
    $eloOutput = & $python -m football_quant fetch-elo 2>&1
    $eloExit = $LASTEXITCODE
    $installOutput = & powershell.exe -NoProfile -ExecutionPolicy Bypass `
        -File $installer -Days 30 2>&1
    $installExit = $LASTEXITCODE
    $matchesOutput = & $python -m football_quant fetch 2>&1
    $matchesExit = $LASTEXITCODE
    $xgOutput = & $python -m football_quant fetch-xg 2>&1
    $xgExit = $LASTEXITCODE
    $eloHistoryOutput = & $python -m football_quant fetch-elo-history 2>&1
    $eloHistoryExit = $LASTEXITCODE
    $evaluationOutput = & $python -m football_quant evaluate-live 2>&1
    $evaluationExit = $LASTEXITCODE
    $record = @(
        "[$started] snapshot_exit=$snapshotExit elo_exit=$eloExit install_exit=$installExit matches_exit=$matchesExit xg_exit=$xgExit elo_history_exit=$eloHistoryExit evaluation_exit=$evaluationExit"
        ($snapshotOutput | Out-String).TrimEnd()
        ($eloOutput | Out-String).TrimEnd()
        ($installOutput | Out-String).TrimEnd()
        ($matchesOutput | Out-String).TrimEnd()
        ($xgOutput | Out-String).TrimEnd()
        ($eloHistoryOutput | Out-String).TrimEnd()
        ($evaluationOutput | Out-String).TrimEnd()
    ) -join [Environment]::NewLine
    Add-Content -LiteralPath $logFile -Value $record -Encoding UTF8
    if ($eloExit -ne 0 -or $installExit -ne 0 -or $matchesExit -ne 0 `
        -or $xgExit -ne 0 -or $eloHistoryExit -ne 0 -or $evaluationExit -ne 0) {
        throw "Odds task refresh failed; see $logFile"
    }
}
finally {
    $env:THE_ODDS_API_KEY = $null
    Pop-Location
}
