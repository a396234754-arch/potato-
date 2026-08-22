param(
    [Parameter(Mandatory = $true)]
    [ValidateSet('24h', '30m')]
    [string]$Horizon,

    [Parameter(Mandatory = $true)]
    [ValidateSet('epl')]
    [string]$League,

    [ValidateRange(0, 1000000000)]
    [double]$Bankroll = 10000
)

$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $PSScriptRoot
$python = Join-Path $projectRoot '.venv\Scripts\python.exe'
$logRoot = Join-Path $projectRoot 'reports\scheduled'
$logFile = Join-Path $logRoot 'odds-captures.log'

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

if (-not (Test-Path -LiteralPath $python -PathType Leaf)) {
    throw "Project Python was not found: $python"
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
    $healthResult = Invoke-NativeCommand { & $python -m football_quant doctor }
    $healthOutput = $healthResult.Output
    $healthExit = $healthResult.ExitCode
    if ($healthExit -eq 0) {
        $availabilityResult = Invoke-NativeCommand {
            & $python -m football_quant fpl-injuries --horizon $Horizon
        }
        $availabilityOutput = $availabilityResult.Output
        $availabilityExit = $availabilityResult.ExitCode
        $oddsResult = Invoke-NativeCommand {
            & $python -m football_quant odds-snapshot `
                --horizon $Horizon --leagues $League --regions eu
        }
        $oddsOutput = $oddsResult.Output
        $oddsExit = $oddsResult.ExitCode
    }
    else {
        $availabilityOutput = @('Skipped because project health failed.')
        $availabilityExit = 1
        $oddsOutput = @('Skipped because project health failed.')
        $oddsExit = 1
    }
    $predictionOutput = @()
    $predictionExit = 0
    if ($oddsExit -eq 0 -and $availabilityExit -eq 0) {
        $oddsPayload = ($oddsOutput | Out-String) | ConvertFrom-Json
        $availabilityPayload = ($availabilityOutput | Out-String) | ConvertFrom-Json
        $eloSnapshot = Get-ChildItem -LiteralPath (Join-Path $projectRoot 'data\clubelo') `
            -Filter '????-??-??.csv' -File | Sort-Object Name | Select-Object -Last 1
        if ($null -eq $eloSnapshot) {
            throw 'No dated ClubElo snapshot is available for prediction.'
        }
        $predictionResult = Invoke-NativeCommand {
            & $python -m football_quant predict-snapshot `
            --odds-snapshot $oddsPayload.output `
            --elo-snapshot $eloSnapshot.FullName `
            --fpl-snapshot $availabilityPayload.output `
            --bankroll $Bankroll
        }
        $predictionOutput = $predictionResult.Output
        $predictionExit = $predictionResult.ExitCode
    }
    $replayOutput = @()
    $replayExit = 0
    if ($predictionExit -eq 0 -and $predictionOutput.Count -gt 0) {
        $predictionPayload = ($predictionOutput | Out-String) | ConvertFrom-Json
        if ([int]$predictionPayload.predictions -lt 1) {
            $replayOutput = @('Prediction artifact contains no eligible fixtures.')
            $replayExit = 1
        }
        else {
            $replayResult = Invoke-NativeCommand {
                & $python -m football_quant replay-prediction $predictionPayload.output
            }
            $replayOutput = $replayResult.Output
            $replayExit = $replayResult.ExitCode
        }
    }
    $record = @(
        "[$started] horizon=$Horizon league=$League bankroll=$Bankroll health_exit=$healthExit odds_exit=$oddsExit availability_exit=$availabilityExit prediction_exit=$predictionExit replay_exit=$replayExit"
        ($healthOutput | Out-String).TrimEnd()
        ($oddsOutput | Out-String).TrimEnd()
        ($availabilityOutput | Out-String).TrimEnd()
        ($predictionOutput | Out-String).TrimEnd()
        ($replayOutput | Out-String).TrimEnd()
    ) -join [Environment]::NewLine
    Add-Content -LiteralPath $logFile -Value $record -Encoding UTF8
    if ($healthExit -ne 0 -or $oddsExit -ne 0 -or $availabilityExit -ne 0 `
        -or $predictionExit -ne 0 -or $replayExit -ne 0) {
        throw "Scheduled odds capture failed; see $logFile"
    }
}
finally {
    $env:THE_ODDS_API_KEY = $null
    Pop-Location
}
