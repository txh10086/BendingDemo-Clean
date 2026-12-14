param([ValidateRange(1024,65535)][int]$Port = 8775, [switch]$Force)
$ErrorActionPreference = 'Stop'
. "$PSScriptRoot\service.ps1"
$statePath = Join-Path $PSScriptRoot "runtime\service-$Port.json"
$targets = @(Get-DemoTargets $Port)
if (-not $targets.Count) {
    if (Test-Path -LiteralPath $statePath) { Remove-Item -LiteralPath $statePath -Force }
    Write-Output "NOT_RUNNING port=$Port"
    exit 0
}
if (-not $Force) { Assert-DemoIdle (Get-DemoHealth $Port) $targets[0].ProcessId }
Stop-DemoTargets $targets $Port
if (Test-Path -LiteralPath $statePath) { Remove-Item -LiteralPath $statePath -Force }
Write-Output "STOPPED port=$Port"
