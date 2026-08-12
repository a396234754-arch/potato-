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
    & $python -m pytest -q
    if ($LASTEXITCODE -ne 0) { throw 'Test suite failed.' }
    & $python -m football_quant doctor
    if ($LASTEXITCODE -ne 0) { throw 'Project readiness check failed.' }
    $tasks = @(Get-ScheduledTask -TaskName 'FootballQuant-*' -ErrorAction SilentlyContinue)
    Write-Output "scheduled-task-count=$($tasks.Count)"
    if ($tasks.Count -eq 0) {
        Write-Warning 'No FootballQuant scheduled tasks are installed.'
    }
}
finally {
    Pop-Location
}
