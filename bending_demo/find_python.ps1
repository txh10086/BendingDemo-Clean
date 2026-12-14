$ErrorActionPreference = 'Stop'
$PythonExe = $null
$localPython = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
if (Test-Path -LiteralPath $localPython) { $PythonExe = $localPython }
$bundledPython = Join-Path $env:USERPROFILE '.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe'
if (-not $PythonExe -and (Test-Path -LiteralPath $bundledPython)) { $PythonExe = $bundledPython }
if (-not $PythonExe -and (Get-Command py -ErrorAction SilentlyContinue)) { $PythonExe = (& py -3 -c 'import sys; print(sys.executable)' 2>$null | Select-Object -First 1) }
if (-not $PythonExe -and (Get-Command python -ErrorAction SilentlyContinue)) { $PythonExe = (& python -c 'import sys; print(sys.executable)' 2>$null | Select-Object -First 1) }
if (-not $PythonExe -or -not (Test-Path -LiteralPath $PythonExe)) { throw 'Python is required. Run setup_algorithms.ps1 for open-source algorithm dependencies.' }
& $PythonExe -c 'import sys; sys.exit(0 if sys.version_info >= (3,10) else 1)'
if ($LASTEXITCODE -ne 0) { throw 'Python 3.10+ is required.' }
$env:PYTHONIOENCODING = 'utf-8'
