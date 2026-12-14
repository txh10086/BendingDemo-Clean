param([string]$PythonPath)
$ErrorActionPreference='Stop'
if (-not $PythonPath) { . "$PSScriptRoot\find_python.ps1"; $PythonPath=$PythonExe }
$envDir=Join-Path $PSScriptRoot '.venv'
$envPython=Join-Path $envDir 'Scripts\python.exe'
if (-not (Test-Path -LiteralPath $envPython)) {
    & $PythonPath -m venv $envDir
    if ($LASTEXITCODE -ne 0) { throw 'Could not create local Python environment.' }
}
& $envPython -c 'import sys; sys.exit(0 if sys.version_info[:2] == (3,12) else 1)'
if ($LASTEXITCODE -ne 0) { throw 'The pinned Windows wheels require CPython 3.12. Use -PythonPath to select Python 3.12.' }
& $envPython -m pip install --disable-pip-version-check --require-hashes -r "$PSScriptRoot\requirements-algorithms.lock.txt"
if ($LASTEXITCODE -ne 0) { throw 'Dependency installation failed.' }
& $envPython -c 'import numpy, scipy, networkx, pathfinding3d; print("Python algorithm dependencies ready.")'
if (-not (Test-Path "$PSScriptRoot\native\bin\planner_worker.exe")) { Write-Warning 'OMPL worker not found; see native/README.md to rebuild.' }
