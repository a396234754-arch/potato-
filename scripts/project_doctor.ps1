$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $PSScriptRoot
$python = Join-Path $projectRoot '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $python -PathType Leaf)) {
    throw "Project Python was not found: $python"
}
Push-Location $projectRoot
try {
    & $python -m pip check
    if ($LASTEXITCODE -ne 0) { throw 'Dependency check failed.' }
    $testTemp = Join-Path ([System.IO.Path]::GetTempPath()) `
        ("football-quant-doctor-" + [Guid]::NewGuid().ToString('N'))
    & $python -m pytest -p no:cacheprovider --basetemp $testTemp -q
    if ($LASTEXITCODE -ne 0) { throw 'Test suite failed.' }
    & $python -m football_quant doctor
    if ($LASTEXITCODE -ne 0) { throw 'Project readiness check failed.' }
    & $python -m football_quant audit-time
    if ($LASTEXITCODE -ne 0) { throw 'Temporal integrity audit failed.' }
    & $python -m football_quant operations-status
    if ($LASTEXITCODE -ne 0) { throw 'Operations status failed.' }
    & $python -m football_quant release-manifest
    if ($LASTEXITCODE -ne 0) { throw 'Reproducibility manifest failed.' }
    $tasks = @(Get-ScheduledTask -TaskName 'FootballQuant-*' -ErrorAction SilentlyContinue)
    Write-Output "scheduled-task-count=$($tasks.Count)"
    if ($tasks.Count -eq 0) {
        Write-Warning 'No FootballQuant scheduled tasks are installed.'
    }
}
finally {
    Pop-Location
}
