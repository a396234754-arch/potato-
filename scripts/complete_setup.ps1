[CmdletBinding(SupportsShouldProcess = $true)]
param(
    [switch]$ConfigureKeys,
    [switch]$RefreshData,
    [switch]$InstallTasks
)

$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $PSScriptRoot
$python = Join-Path $projectRoot '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $python -PathType Leaf)) {
    throw "Project Python was not found: $python"
}

function Set-MaskedUserVariable([string]$Name, [bool]$Required = $true) {
    $secure = Read-Host "$Name (input is hidden)" -AsSecureString
    $pointer = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secure)
    try {
        $value = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($pointer)
        if ([string]::IsNullOrWhiteSpace($value)) {
            if ($Required) { throw "$Name cannot be empty." }
            return
        }
        [Environment]::SetEnvironmentVariable($Name, $value, 'User')
        [Environment]::SetEnvironmentVariable($Name, $value, 'Process')
    }
    finally {
        if ($pointer -ne [IntPtr]::Zero) {
            [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($pointer)
        }
        Remove-Variable value, secure -ErrorAction SilentlyContinue
    }
}

if ($ConfigureKeys) {
    Set-MaskedUserVariable 'FOOTBALL_DATA_ORG_KEY'
    Set-MaskedUserVariable 'THE_ODDS_API_KEY'
    Write-Output 'API_FOOTBALL_KEY is optional; press Enter to skip it.'
    Set-MaskedUserVariable 'API_FOOTBALL_KEY' $false
}

Push-Location $projectRoot
try {
    & $python -m pip install -e . --no-deps --no-build-isolation `
        --no-index --disable-pip-version-check
    if ($LASTEXITCODE -ne 0) { throw 'Editable installation failed.' }
    $testTemp = Join-Path ([System.IO.Path]::GetTempPath()) `
        ("football-quant-setup-" + [Guid]::NewGuid().ToString('N'))
    & $python -m pytest -p no:cacheprovider --basetemp $testTemp -q
    if ($LASTEXITCODE -ne 0) { throw 'Test suite failed.' }

    if ($RefreshData) {
        foreach ($required in @('FOOTBALL_DATA_ORG_KEY', 'THE_ODDS_API_KEY')) {
            if ([string]::IsNullOrWhiteSpace([Environment]::GetEnvironmentVariable($required, 'Process'))) {
                throw "$required is required for -RefreshData."
            }
        }
        $today = [DateTime]::UtcNow.Date
        $start = $today.AddDays(-14)
        $end = $today.AddDays(60)
        & $python -m football_quant football-data-fixtures `
            --start $start.ToString('yyyy-MM-dd') --end $end.ToString('yyyy-MM-dd') --leagues epl
        if ($LASTEXITCODE -ne 0) { throw 'Fixture refresh failed.' }
        & $python -m football_quant sync-official-results
        if ($LASTEXITCODE -ne 0) { throw 'Official result synchronization failed.' }
        & $python -m football_quant odds-snapshot --horizon 24h --leagues epl --regions eu
        if ($LASTEXITCODE -ne 0) { throw 'Odds discovery failed.' }
        & $python -m football_quant fetch-elo --date $today.ToString('yyyy-MM-dd')
        if ($LASTEXITCODE -ne 0) { throw 'ClubElo refresh failed.' }
    }

    if ($InstallTasks) {
        if ([string]::IsNullOrWhiteSpace([Environment]::GetEnvironmentVariable('THE_ODDS_API_KEY', 'Process'))) {
            throw 'THE_ODDS_API_KEY is required for -InstallTasks.'
        }
        & powershell.exe -NoProfile -ExecutionPolicy Bypass `
            -File (Join-Path $PSScriptRoot 'install_odds_tasks.ps1') `
            -Days 30 -InstallMaintenanceTasks
        if ($LASTEXITCODE -ne 0) { throw 'Scheduled-task installation failed.' }
    }

    & $python -m football_quant doctor
    if ($LASTEXITCODE -ne 0) { throw 'Final readiness check failed.' }
}
finally {
    foreach ($name in @('FOOTBALL_DATA_ORG_KEY', 'THE_ODDS_API_KEY', 'API_FOOTBALL_KEY')) {
        [Environment]::SetEnvironmentVariable($name, $null, 'Process')
    }
    Pop-Location
}
