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

$key = [Environment]::GetEnvironmentVariable('THE_ODDS_API_KEY', 'User')
if ([string]::IsNullOrWhiteSpace($key)) {
    throw 'THE_ODDS_API_KEY is not configured for the current Windows user.'
}
$env:THE_ODDS_API_KEY = $key
Remove-Variable key -ErrorAction SilentlyContinue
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
        "[$started] snapshot_exit=$snapshotExit install_exit=$installExit monitor_exit=$monitorExit"
        ($snapshotOutput | Out-String).TrimEnd()
        ($installOutput | Out-String).TrimEnd()
        ($monitorOutput | Out-String).TrimEnd()
    ) -join [Environment]::NewLine
    Add-Content -LiteralPath $logFile -Value $record -Encoding UTF8
    if ($snapshotExit -ne 0 -or $installExit -ne 0 -or $monitorExit -ne 0) {
        throw "Daily EPL planner failed; see $logFile"
    }
}
finally {
    $env:THE_ODDS_API_KEY = $null
    Pop-Location
}
