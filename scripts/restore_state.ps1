[CmdletBinding(SupportsShouldProcess = $true)]
param(
    [Parameter(Mandatory = $true)]
    [string]$Archive,
    [Parameter(Mandatory = $true)]
    [string]$Destination
)

$ErrorActionPreference = 'Stop'
$archivePath = [System.IO.Path]::GetFullPath($Archive)
$destinationPath = [System.IO.Path]::GetFullPath($Destination)
if (-not (Test-Path -LiteralPath $archivePath -PathType Leaf)) {
    throw "Backup archive does not exist: $archivePath"
}
if (Test-Path -LiteralPath $destinationPath) {
    throw 'Restore destination must not already exist.'
}
$parent = Split-Path -Parent $destinationPath
if (-not (Test-Path -LiteralPath $parent -PathType Container)) {
    throw "Restore parent does not exist: $parent"
}
if ($PSCmdlet.ShouldProcess($destinationPath, "Restore $archivePath")) {
    Expand-Archive -LiteralPath $archivePath -DestinationPath $destinationPath
}
Write-Output "restored=$destinationPath"
