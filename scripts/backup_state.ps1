[CmdletBinding(SupportsShouldProcess = $true)]
param(
    [string]$Destination,
    [switch]$ManifestOnly
)

$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $PSScriptRoot
if ([string]::IsNullOrWhiteSpace($Destination)) {
    $stamp = [DateTime]::UtcNow.ToString('yyyyMMddTHHmmssZ')
    $Destination = Join-Path $projectRoot "backups\football-quant-$stamp.zip"
}
$destinationPath = [System.IO.Path]::GetFullPath($Destination)
$backupRoot = [System.IO.Path]::GetFullPath((Join-Path $projectRoot 'backups'))
if (-not $destinationPath.StartsWith($backupRoot + [System.IO.Path]::DirectorySeparatorChar, [StringComparison]::OrdinalIgnoreCase)) {
    throw "Backup destination must be inside $backupRoot"
}
if (Test-Path -LiteralPath $destinationPath) {
    throw "Backup already exists: $destinationPath"
}
$sources = @('data','models','reports','src','scripts','tests','docs','README.md','pyproject.toml','requirements.lock','.gitignore','.gitattributes') |
    ForEach-Object { Join-Path $projectRoot $_ } |
    Where-Object { Test-Path -LiteralPath $_ }
if ($ManifestOnly) {
    $count = @($sources | ForEach-Object { if (Test-Path -LiteralPath $_ -PathType Container) { Get-ChildItem -LiteralPath $_ -File -Recurse } else { Get-Item -LiteralPath $_ } }).Count
    Write-Output "backup-file-count=$count"
    Write-Output "backup-destination=$destinationPath"
    return
}
New-Item -ItemType Directory -Path $backupRoot -Force | Out-Null
if ($PSCmdlet.ShouldProcess($destinationPath, 'Create credential-free project backup')) {
    Compress-Archive -LiteralPath $sources -DestinationPath $destinationPath -CompressionLevel Optimal
}
Write-Output "backup=$destinationPath"
