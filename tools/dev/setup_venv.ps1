# Creates .venv in this repo if missing and installs requirements.txt into it (what tools\run_sql.py and tools\fit_e.py need).
# From the repo root:  .\tools\dev\setup_venv.ps1
# Rerunning is safe: an existing .venv is kept and the pins are installed again. Needs Python 3 on PATH as `python` (or `py`) for the first run.
$ErrorActionPreference = "Stop"
$repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
$py = Join-Path $repo ".venv\Scripts\python.exe"
if (-not (Test-Path $py)) {
    $base = if (Get-Command python -ErrorAction SilentlyContinue) { "python" } elseif (Get-Command py -ErrorAction SilentlyContinue) { "py" } else { throw "no python or py on PATH: install Python 3 first" }
    & $base -m venv (Join-Path $repo ".venv")
    if ($LASTEXITCODE -ne 0) { throw "python -m venv failed (exit $LASTEXITCODE)" }
}
if (-not (Test-Path $py)) { throw "no $py after creating the .venv" }
& $py -m pip install -r (Join-Path $repo "requirements.txt")
if ($LASTEXITCODE -ne 0) { throw "pip install failed (exit $LASTEXITCODE)" }
& $py --version
if ($LASTEXITCODE -ne 0) { throw "python --version failed (exit $LASTEXITCODE)" }
& $py -c "import snowflake.connector as c; print('snowflake-connector-python', c.__version__)"
if ($LASTEXITCODE -ne 0) { throw "the connector does not import (exit $LASTEXITCODE)" }
& $py -c "import statsmodels, pandas; print('statsmodels', statsmodels.__version__, 'pandas', pandas.__version__)"
if ($LASTEXITCODE -ne 0) { throw "statsmodels does not import (exit $LASTEXITCODE)" }
Write-Output "venv ready: $py"
