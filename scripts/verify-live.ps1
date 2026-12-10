# Windows equivalent of `make verify-live` (C-09, brief §5.4). Run from the repository root in PowerShell:
#     powershell -ExecutionPolicy Bypass -File scripts\verify-live.ps1
# Needs: Docker Desktop running, Python 3.12 (the `py` launcher), the stack's .env with LLM_API_KEY.
# Costs money: VT_LIVE_RUNS (default 20) x 3 canary tests against the real provider, bounded by
# LLM_SPEND_CEILING_USD on the `verify` ledger bucket of a throwaway database.
$ErrorActionPreference = "Stop"
Set-Location (Split-Path $PSScriptRoot -Parent)

if (-not (Get-Command docker -ErrorAction SilentlyContinue)) { throw "Docker is not on PATH: start Docker Desktop." }
if (-not (Test-Path ".venv\Scripts\python.exe")) {
    & py -3.12 --version
    if ($LASTEXITCODE -ne 0) { throw "Python 3.12 not found: install it from python.org (tick 'py launcher')." }
    Write-Host "Creating .venv and installing the hash-locked backend requirements (one time)..."
    & py -3.12 -m venv .venv
    & .venv\Scripts\python.exe -m pip install --quiet --require-hashes -r backend\requirements.lock -r backend\dev-requirements.lock
    if ($LASTEXITCODE -ne 0) { throw "pip install failed" }
}

# Load .env into this process only (never printed). Lines like KEY=value; comments and blanks skipped.
Get-Content .env | ForEach-Object {
    $line = $_.Trim()
    if ($line -and -not $line.StartsWith("#") -and $line.Contains("=")) {
        $k, $v = $line.Split("=", 2)
        [Environment]::SetEnvironmentVariable($k.Trim(), $v.Trim(), "Process")
    }
}
$env:LLM_MODE = "live"
$env:VT_SUITE = "live"
$env:LLM_KEY_BUCKET = "verify"
if (-not $env:VT_LIVE_RUNS) { $env:VT_LIVE_RUNS = "20" }
if (-not $env:LLM_API_KEY) { throw "LLM_API_KEY is empty in .env" }
Write-Host "Model: $env:LLM_PROVIDER / $env:LLM_MODEL, effort $env:LLM_REASONING_EFFORT, runs per canary: $env:VT_LIVE_RUNS, ceiling USD $env:LLM_SPEND_CEILING_USD"

Push-Location tests\verification
try {
    & ..\..\.venv\Scripts\python.exe -m pytest . -p vtplugin -c ..\..\pytest.ini --rootdir ..\.. -m live -p no:cacheprovider
    $code = $LASTEXITCODE
} finally { Pop-Location }
& .venv\Scripts\python.exe scripts\vt_report.py
Write-Host "Results: docs\evidence\verification\results.md (pytest exit code $code)"
exit $code
