param(
    [string]$PythonPath = (Join-Path $PSScriptRoot 'bending_demo\.venv\Scripts\python.exe'),
    [string]$BuildRoot = (Join-Path $env:LOCALAPPDATA 'BendingDemo-Clean\build')
)
$ErrorActionPreference = 'Stop'
$native = Join-Path $PSScriptRoot 'bending_demo\native'
$bin = Join-Path $native 'bin'
if (-not (Test-Path -LiteralPath $PythonPath -PathType Leaf)) { throw 'Run bending_demo\setup_algorithms.ps1 with CPython 3.12 first.' }
foreach ($tool in @('cmake','git')) { Get-Command $tool -ErrorAction Stop | Out-Null }
New-Item -Path $bin -ItemType Directory -Force | Out-Null
$workerBuild = Join-Path $BuildRoot 'ompl-2.0.1'
& $PythonPath -B (Join-Path $native 'build_worker.py') --build-dir $workerBuild
if ($LASTEXITCODE -ne 0) { throw 'OMPL worker or solid geometry build failed.' }
$graphBuild = Join-Path $BuildRoot 'graph-collision'
& cmake -S (Join-Path $native 'graph_collision') -B $graphBuild -G 'Visual Studio 17 2022' -A x64
if ($LASTEXITCODE -ne 0) { throw 'Graph collision configuration failed.' }
& cmake --build $graphBuild --config Release --parallel 2
if ($LASTEXITCODE -ne 0) { throw 'Graph collision build failed.' }
Copy-Item -LiteralPath (Join-Path $graphBuild 'Release\graph_collision.dll') -Destination (Join-Path $bin 'graph_collision.dll') -Force
foreach ($file in @('planner_worker.exe','solid_collision.dll','graph_collision.dll')) {
    $target=Join-Path $bin $file
    if (-not (Test-Path -LiteralPath $target -PathType Leaf)) { throw "Missing $file" }
    Get-FileHash -LiteralPath $target -Algorithm SHA256
}
