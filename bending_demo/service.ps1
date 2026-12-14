# Shared lifecycle checks. Compatible with Windows PowerShell 5.1.
function Get-DemoListener([int]$Port) {
    # Some Windows CIM builds omit or mislabel State, including closed sockets
    # reported as Listen with PID 0 and a nonzero peer port. A real listener has
    # an owner and no remote endpoint. Verify its script and health below too.
    @(Get-NetTCPConnection -LocalPort $Port -ErrorAction SilentlyContinue |
        Where-Object { $_.OwningProcess -gt 0 -and $_.RemotePort -eq 0 -and $_.RemoteAddress -in @('0.0.0.0','::') -and ($_.State -eq 'Listen' -or (-not $_.State)) } |
        Sort-Object OwningProcess -Unique) | Select-Object -First 1
}
function Test-DemoProcess($Record, [int]$Port) {
    if (-not $Record -or -not $Record.CommandLine) { return $false }
    $command = $Record.CommandLine.Replace('/', '\')
    $scriptPattern = '(?:^|[\s"])' + [regex]::Escape((Join-Path $PSScriptRoot 'server.py')) + '(?:"|\s|$)'
    return ($command -match $scriptPattern -and $command -match ('--port(?:\s+|=)' + $Port + '(?:\s|$)'))
}
function Get-DemoTargets([int]$Port) {
    $owner = Get-DemoListener $Port
    if (-not $owner) { return }
    $record = Get-CimInstance Win32_Process -Filter "ProcessId = $($owner.OwningProcess)"
    if (-not (Test-DemoProcess $record $Port)) {
        throw "Port $Port belongs to another application; nothing was stopped."
    }
    $record
    $parent = Get-CimInstance Win32_Process -Filter "ProcessId = $($record.ParentProcessId)" -ErrorAction SilentlyContinue
    if (Test-DemoProcess $parent $Port) { $parent }
}
function Get-DemoHealth([int]$Port) {
    Invoke-RestMethod -Uri "http://127.0.0.1:$Port/api/health" -TimeoutSec 5
}
function Assert-DemoIdle($Health, [int]$ListenerId) {
    if ($Health.app -ne 'bending-algorithm-demo' -or $Health.pid -ne $ListenerId) {
        throw 'Unexpected service identity; nothing was stopped.'
    }
    if ($null -eq $Health.active_jobs -or $Health.active_jobs -gt 0) {
        throw 'A job is still running. Finish or cancel it in the workbench before stopping.'
    }
    if ($Health.unsaved_jobs -gt 0) {
        throw 'Some results are only in memory. Export them first, then use STOP_DEMO.cmd -Force if necessary.'
    }
}
function Stop-DemoTargets($Targets, [int]$Port) {
    foreach ($record in $Targets) {
        $current = Get-CimInstance Win32_Process -Filter "ProcessId = $($record.ProcessId)" -ErrorAction SilentlyContinue
        if (-not $current) { continue }
        if ($current.CreationDate -ne $record.CreationDate -or -not (Test-DemoProcess $current $Port)) {
            throw 'Process identity changed; nothing further was stopped.'
        }
        Stop-Process -Id $record.ProcessId -ErrorAction Stop
        Wait-Process -Id $record.ProcessId -Timeout 5 -ErrorAction SilentlyContinue
    }
    if (Get-DemoListener $Port) { throw "Port $Port did not close." }
}
function Write-DemoState($State, [string]$Path) {
    $temp = $Path + '.' + [guid]::NewGuid().ToString('N') + '.tmp'
    try {
        $State | ConvertTo-Json | Set-Content -LiteralPath $temp -Encoding UTF8
        Move-Item -LiteralPath $temp -Destination $Path -Force
    } finally {
        if (Test-Path -LiteralPath $temp) { Remove-Item -LiteralPath $temp -Force }
    }
}
