param([ValidateRange(1024,65535)][int]$Port = 8775, [switch]$NoBrowser)
$ErrorActionPreference = 'Stop'
. "$PSScriptRoot\service.ps1"
$runtimeDir = Join-Path $PSScriptRoot 'runtime'
$statePath = Join-Path $runtimeDir "service-$Port.json"
$serverPath = Join-Path $PSScriptRoot 'server.py'
$drive = New-Object System.IO.DriveInfo ([System.IO.Path]::GetPathRoot($PSScriptRoot))
if ($drive.AvailableFreeSpace -lt 32MB) { throw 'Not enough disk space to save work. Free at least 32 MB on the project drive, then try again.' }
. "$PSScriptRoot\find_python.ps1"
New-Item -ItemType Directory -Path $runtimeDir -Force | Out-Null
$expected = (& $PythonExe -B (Join-Path $PSScriptRoot 'runtime_build.py') | ConvertFrom-Json)
if ($LASTEXITCODE -ne 0 -or -not $expected.build_id) { throw 'Cannot identify the installed build.' }
$targets = @(Get-DemoTargets $Port)
if ($targets.Count) {
    $health = Get-DemoHealth $Port
    if ($health.app -ne 'bending-algorithm-demo' -or $health.pid -ne $targets[0].ProcessId) { throw 'Unexpected service identity.' }
    if ($health.build_id -eq $expected.build_id -and -not $health.restart_required) {
        Write-DemoState @{pid=$health.pid;port=$Port;server=$serverPath;build_id=$expected.build_id;started=$targets[0].CreationDate.ToString('o')} $statePath
        if (-not $NoBrowser) { Start-Process "http://127.0.0.1:$Port" }
        Write-Output "ALREADY_RUNNING http://127.0.0.1:$Port BUILD=$($expected.build_id)"
        exit 0
    }
    Assert-DemoIdle $health $targets[0].ProcessId
    Stop-DemoTargets $targets $Port
}
$errorLog = Join-Path $runtimeDir "server-$Port-error.log"
$serverArguments = '-B "{0}" --port {1}' -f $serverPath,$Port
$child = Start-Process -FilePath $PythonExe -ArgumentList $serverArguments -WorkingDirectory $PSScriptRoot -WindowStyle Hidden -PassThru -RedirectStandardOutput (Join-Path $runtimeDir "server-$Port.log") -RedirectStandardError $errorLog
$ready = $false
for ($attempt=0; $attempt -lt 50; $attempt++) {
    try {
        $health = Get-DemoHealth $Port
        $owner = Get-DemoListener $Port
        if ($health.app -eq 'bending-algorithm-demo' -and $health.pid -eq $owner.OwningProcess -and $health.build_id -eq $expected.build_id -and -not $health.restart_required) { $ready=$true; break }
    } catch {}
    $child.Refresh()
    if ($child.HasExited) { break }
    Start-Sleep -Milliseconds 200
}
if (-not $ready) {
    $targets = @(Get-DemoTargets $Port)
    if ($targets.Count) { Stop-DemoTargets $targets $Port }
    $child.Refresh()
    if (-not $child.HasExited) { Stop-Process -Id $child.Id }
    throw "Server did not start with the expected build. See $errorLog."
}
Write-DemoState @{pid=$health.pid;launcher_pid=$child.Id;port=$Port;server=$serverPath;build_id=$expected.build_id;started=(Get-Date).ToString('o')} $statePath
if (-not $NoBrowser) { Start-Process "http://127.0.0.1:$Port" }
Write-Output "READY http://127.0.0.1:$Port PID=$($health.pid) BUILD=$($expected.build_id)"
