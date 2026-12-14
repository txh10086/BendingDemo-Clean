param([switch]$NoBrowser, [switch]$DiagnoseOnly)
$ErrorActionPreference = 'Stop'
try {
    $appRoot = Split-Path -Parent $PSScriptRoot
    $configPath = Join-Path $appRoot 'portable_config.json'
    $config = Get-Content -LiteralPath $configPath -Raw -Encoding UTF8 | ConvertFrom-Json
    $runtimePath = Join-Path $appRoot 'runtime'
    $runtimeArchive = Join-Path $appRoot 'runtime.zip'
    $extractionMarker = Join-Path $runtimePath '.extracted'
    if ((Test-Path -LiteralPath $runtimeArchive) -and !(Test-Path -LiteralPath $extractionMarker)) {
        Write-Host 'Extracting the bundled Python environment. This may take several minutes...'
        Expand-Archive -LiteralPath $runtimeArchive -DestinationPath $runtimePath -Force
        Set-Content -LiteralPath $extractionMarker -Value 'ok' -Encoding ASCII
    }
    $pythonPath = $env:VISION_PYTHON
    if (!$pythonPath -and $config.python_path) {
        $pythonPath = [string]$config.python_path
        if (![System.IO.Path]::IsPathRooted($pythonPath)) { $pythonPath = Join-Path $appRoot $pythonPath }
    }
    if (!$pythonPath -and (Test-Path -LiteralPath (Join-Path $runtimePath 'python.exe'))) {
        $pythonPath = Join-Path $runtimePath 'python.exe'
    }
    if (!$pythonPath) {
        $command = Get-Command python.exe -ErrorAction SilentlyContinue
        if ($command) {
            $environmentPython = Join-Path (Split-Path -Parent $command.Source) 'envs\yolo26\python.exe'
            $pythonPath = if (Test-Path -LiteralPath $environmentPython) { $environmentPython } else { $command.Source }
        }
    }
    if (!$pythonPath -or !(Test-Path -LiteralPath $pythonPath)) {
        throw 'Python not found. Include runtime.zip, set VISION_PYTHON, or configure python_path in portable_config.json.'
    }
    $pythonRoot = Split-Path -Parent $pythonPath
    $env:PATH = ($pythonRoot, (Join-Path $pythonRoot 'Scripts'), (Join-Path $pythonRoot 'Library\bin'), $env:PATH) -join ';'
    $env:PYTHONIOENCODING = 'utf-8'
    $env:PYTHONUTF8 = '1'
    $env:PYTHONNOUSERSITE = '1'
    $unpackScript = Join-Path $runtimePath 'Scripts\conda-unpack-script.py'
    $runtimeMarker = Join-Path $runtimePath '.relocated'
    if (($pythonRoot -eq $runtimePath) -and (Test-Path -LiteralPath $unpackScript)) {
        if (Test-Path -LiteralPath $runtimeMarker) {
            $previousRoot = (Get-Content -LiteralPath $runtimeMarker -Raw -Encoding UTF8).Trim()
            if ($previousRoot -ne $runtimePath) { throw 'The initialized runtime was moved. Extract a fresh copy of the portable package at the final location.' }
        } else {
            Write-Host 'Fixing Python environment paths for this computer...'
            & $pythonPath $unpackScript --verbose
            if ($LASTEXITCODE -ne 0) { throw 'conda-unpack failed. Extract a fresh runtime.zip and try again.' }
            Set-Content -LiteralPath $runtimeMarker -Value $runtimePath -Encoding UTF8
        }
    }
    $launchOptions = @()
    if ($NoBrowser) { $launchOptions += '--no-browser' }
    if ($DiagnoseOnly) { $launchOptions += '--diagnose-only' }
    & $pythonPath (Join-Path $PSScriptRoot 'launch_app.py') @launchOptions
    if ($LASTEXITCODE -ne 0) { throw 'Startup failed. See the diagnostics and service log in the configured output directory.' }
} catch {
    Write-Host $_.Exception.Message -ForegroundColor Red
    exit 1
}
