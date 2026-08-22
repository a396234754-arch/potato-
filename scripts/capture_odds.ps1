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
    $availabilityOutput = & $python -m football_quant fpl-injuries `
        --horizon $Horizon 2>&1
    $availabilityExit = $LASTEXITCODE
    $oddsOutput = & $python -m football_quant odds-snapshot `
        --horizon $Horizon --leagues $League --regions eu 2>&1
    $oddsExit = $LASTEXITCODE
    $predictionOutput = @()
    $predictionExit = 0
    if ($oddsExit -eq 0 -and $availabilityExit -eq 0) {
        $oddsResult = ($oddsOutput | Out-String) | ConvertFrom-Json
        $availabilityResult = ($availabilityOutput | Out-String) | ConvertFrom-Json
        $eloSnapshot = Get-ChildItem -LiteralPath (Join-Path $projectRoot 'data\clubelo') `
            -Filter '????-??-??.csv' -File | Sort-Object Name | Select-Object -Last 1
        if ($null -eq $eloSnapshot) {
            throw 'No dated ClubElo snapshot is available for prediction.'
        }
        $predictionOutput = & $python -m football_quant predict-snapshot `
            --odds-snapshot $oddsResult.output `
            --elo-snapshot $eloSnapshot.FullName `
            --fpl-snapshot $availabilityResult.output `
            --bankroll $Bankroll 2>&1
        $predictionExit = $LASTEXITCODE
    }
    $record = @(
        "[$started] horizon=$Horizon league=$League bankroll=$Bankroll odds_exit=$oddsExit availability_exit=$availabilityExit prediction_exit=$predictionExit"
        ($oddsOutput | Out-String).TrimEnd()
        ($availabilityOutput | Out-String).TrimEnd()
        ($predictionOutput | Out-String).TrimEnd()
    ) -join [Environment]::NewLine
    Add-Content -LiteralPath $logFile -Value $record -Encoding UTF8
    if ($oddsExit -ne 0 -or $availabilityExit -ne 0 -or $predictionExit -ne 0) {
        throw "Scheduled odds capture failed; see $logFile"
    }
}
finally {
    $env:THE_ODDS_API_KEY = $null
    Pop-Location
}
