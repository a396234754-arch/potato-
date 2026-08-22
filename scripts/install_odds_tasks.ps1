[CmdletBinding(SupportsShouldProcess = $true)]
param(
    [int]$Days = 30,
    [switch]$InstallWeeklyRefresh,
    [switch]$InstallMaintenanceTasks
)

$ErrorActionPreference = 'Stop'
if ($Days -lt 1) {
    throw 'Days must be at least 1.'
}

$projectRoot = Split-Path -Parent $PSScriptRoot
$python = Join-Path $projectRoot '.venv\Scripts\python.exe'
$captureScript = Join-Path $PSScriptRoot 'capture_odds.ps1'
$refreshScript = Join-Path $PSScriptRoot 'refresh_odds_schedule.ps1'
$dailyScript = Join-Path $PSScriptRoot 'refresh_fixture_tasks_daily.ps1'
foreach ($required in @($python, $captureScript, $refreshScript, $dailyScript)) {
    if (-not (Test-Path -LiteralPath $required -PathType Leaf)) {
        throw "Required file was not found: $required"
    }
}

Push-Location $projectRoot
try {
    $planText = & $python -m football_quant odds-plan --days $Days 2>&1
    if ($LASTEXITCODE -ne 0) {
        throw "Unable to build odds plan: $($planText | Out-String)"
    }
    $plan = ($planText | Out-String) | ConvertFrom-Json
}
finally {
    Pop-Location
}

$groups = $plan.captures | Group-Object {
    "$($_.league)|$($_.horizon)|$($_.capture_at_utc)"
}
$expiredTasks = @(
    Get-ScheduledTask -TaskName 'FootballQuant-Odds-epl-*' `
        -ErrorAction SilentlyContinue | Where-Object {
            $triggerStart = [DateTimeOffset]::Parse($_.Triggers[0].StartBoundary).LocalDateTime
            $taskInfo = Get-ScheduledTaskInfo -TaskName $_.TaskName
            $triggerStart -lt (Get-Date) -and `
                [string]::IsNullOrWhiteSpace([string]$taskInfo.NextRunTime)
        }
)
if ($WhatIfPreference) {
    $preview = @()
    foreach ($group in $groups) {
        $sample = $group.Group[0]
        $captureUtc = [DateTimeOffset]::Parse($sample.capture_at_utc).ToUniversalTime()
        $captureLocal = $captureUtc.LocalDateTime
        if ($captureLocal -le (Get-Date).AddMinutes(1)) {
            continue
        }
        $preview += [pscustomobject]@{
            TaskName = "FootballQuant-Odds-$($sample.league)-$($sample.horizon)-$($captureUtc.ToString('yyyyMMdd-HHmm'))"
            LocalTime = $captureLocal.ToString('yyyy-MM-dd HH:mm:ss')
            UtcTime = $captureUtc.ToString('o')
            League = $sample.league
            Horizon = $sample.horizon
            Matches = $group.Count
        }
    }
    $preview | Sort-Object LocalTime, TaskName | Format-Table -AutoSize
    Write-Output "capture-task-count=$($preview.Count)"
    Write-Output "expired-task-count=$($expiredTasks.Count) (preview only)"
    if ($InstallWeeklyRefresh -or $InstallMaintenanceTasks) {
        Write-Output 'daily-planner=06:00 China Standard Time (preview only)'
        Write-Output 'weekly-refresh=Monday 09:00 China Standard Time (preview only)'
    }
    return
}

foreach ($expired in $expiredTasks) {
    if ($PSCmdlet.ShouldProcess($expired.TaskName, 'Remove expired one-time capture task')) {
        Unregister-ScheduledTask -TaskName $expired.TaskName -Confirm:$false
    }
}

$principal = New-ScheduledTaskPrincipal `
    -UserId ([Security.Principal.WindowsIdentity]::GetCurrent().Name) `
    -LogonType Interactive -RunLevel Limited
$captureSettings = New-ScheduledTaskSettingsSet `
    -ExecutionTimeLimit (New-TimeSpan -Minutes 15) `
    -MultipleInstances IgnoreNew -StartWhenAvailable -WakeToRun `
    -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 5) `
    -RunOnlyIfNetworkAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
$maintenanceSettings = New-ScheduledTaskSettingsSet `
    -ExecutionTimeLimit (New-TimeSpan -Hours 2) `
    -MultipleInstances IgnoreNew -StartWhenAvailable -WakeToRun `
    -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 10) `
    -RunOnlyIfNetworkAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries

$installed = @()
foreach ($group in $groups) {
    $sample = $group.Group[0]
    $captureUtc = [DateTimeOffset]::Parse($sample.capture_at_utc).ToUniversalTime()
    $captureLocal = $captureUtc.LocalDateTime
    if ($captureLocal -le (Get-Date).AddMinutes(1)) {
        continue
    }
    $stamp = $captureUtc.ToString('yyyyMMdd-HHmm')
    $taskName = "FootballQuant-Odds-$($sample.league)-$($sample.horizon)-$stamp"
    $arguments = @(
        '-NoProfile'
        '-ExecutionPolicy Bypass'
        "-File `"$captureScript`""
        "-Horizon $($sample.horizon)"
        "-League $($sample.league)"
    ) -join ' '
    $action = New-ScheduledTaskAction -Execute 'powershell.exe' -Argument $arguments
    $trigger = New-ScheduledTaskTrigger -Once -At $captureLocal
    $task = New-ScheduledTask `
        -Action $action -Trigger $trigger -Principal $principal -Settings $captureSettings `
        -Description "FootballQuant $($sample.league) $($sample.horizon) odds capture"
    if ($PSCmdlet.ShouldProcess($taskName, "Register capture at $captureLocal")) {
        Register-ScheduledTask -TaskName $taskName -InputObject $task -Force | Out-Null
    }
    $installed += [pscustomobject]@{
        TaskName = $taskName
        LocalTime = $captureLocal.ToString('yyyy-MM-dd HH:mm:ss')
        UtcTime = $captureUtc.ToString('o')
        League = $sample.league
        Horizon = $sample.horizon
        Matches = $group.Count
    }
}

if ($InstallWeeklyRefresh -or $InstallMaintenanceTasks) {
    $dailyName = 'FootballQuant-Odds-DailyPlanner'
    $dailyArguments = @(
        '-NoProfile'
        '-ExecutionPolicy Bypass'
        "-File `"$dailyScript`""
    ) -join ' '
    $dailyAction = New-ScheduledTaskAction -Execute 'powershell.exe' -Argument $dailyArguments
    $dailyTrigger = New-ScheduledTaskTrigger -Daily -At '06:00'
    $dailyTask = New-ScheduledTask `
        -Action $dailyAction -Trigger $dailyTrigger -Principal $principal `
        -Settings $maintenanceSettings -Description 'Refresh EPL fixture capture tasks daily'
    if ($PSCmdlet.ShouldProcess($dailyName, 'Register daily fixture planner at 06:00')) {
        Register-ScheduledTask -TaskName $dailyName -InputObject $dailyTask -Force | Out-Null
    }
    $weeklyName = 'FootballQuant-Odds-WeeklyRefresh'
    $weeklyArguments = @(
        '-NoProfile'
        '-ExecutionPolicy Bypass'
        "-File `"$refreshScript`""
    ) -join ' '
    $weeklyAction = New-ScheduledTaskAction `
        -Execute 'powershell.exe' -Argument $weeklyArguments
    $weeklyTrigger = New-ScheduledTaskTrigger -Weekly -DaysOfWeek Monday -At '09:00'
    $weeklyTask = New-ScheduledTask `
        -Action $weeklyAction -Trigger $weeklyTrigger -Principal $principal `
        -Settings $maintenanceSettings -Description 'Refresh EPL data, backtest and calibration weekly'
    if ($PSCmdlet.ShouldProcess($weeklyName, 'Register weekly refresh Monday 09:00')) {
        Register-ScheduledTask -TaskName $weeklyName -InputObject $weeklyTask -Force | Out-Null
    }
}

$installed | Sort-Object LocalTime, TaskName | Format-Table -AutoSize
Write-Output "capture-task-count=$($installed.Count)"
Write-Output "expired-task-removed=$($expiredTasks.Count)"
if ($InstallWeeklyRefresh -or $InstallMaintenanceTasks) {
    Write-Output 'daily-planner=06:00 China Standard Time'
    Write-Output 'weekly-refresh=Monday 09:00 China Standard Time'
}
