# Creates .venv in this repo if missing and installs requirements.txt into it (what tools\run_sql.py and tools\fit_e.py need).
# From the repo root:  .\tools\dev\setup_venv.ps1
# Rerunning is safe: an existing .venv is kept and the pins are installed again. Needs Python 3.12 or newer (numpy and scipy require it; tested on 3.13); on PATH as `python` (or `py`) for the first run.
# An existing .venv on an older Python is not touched: the script stops before pip with the fix.
# With -Notebook: after the install, registers the .venv's own kernel, makes a NEW live copy of the renewal notebook in data\safe\notebooks (gitignored)
# and starts JupyterLab on it (browser, token login, loopback only). Rerun the same command to relaunch. Details: README.md.
param([switch]$Notebook)
$ErrorActionPreference = "Stop"
$repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
$py = Join-Path $repo ".venv\Scripts\python.exe"
if (-not (Test-Path $py)) {
    $base = if (Get-Command python -ErrorAction SilentlyContinue) { "python" } elseif (Get-Command py -ErrorAction SilentlyContinue) { "py" } else { throw "no python or py on PATH: install Python 3 first" }
    & $base -m venv (Join-Path $repo ".venv")
    if ($LASTEXITCODE -ne 0) { throw "python -m venv failed (exit $LASTEXITCODE)" }
}
if (-not (Test-Path $py)) { throw "no $py after creating the .venv" }
$ver = & $py -c "import sys; print('%d.%d' % sys.version_info[:2])"
if ($LASTEXITCODE -ne 0) { throw "could not read the Python version of $py (exit $LASTEXITCODE)" }
$ver = "$ver".Trim()
if ([version]$ver -lt [version]"3.12") { throw "$py is Python $ver; numpy and scipy need 3.12 or newer. Install Python 3.12+ (tested on 3.13), delete the .venv folder yourself, and rerun this script (it is not deleted for you)." }
& $py -m pip install -r (Join-Path $repo "requirements.txt")
if ($LASTEXITCODE -ne 0) { throw "pip install failed (exit $LASTEXITCODE)" }
& $py --version
if ($LASTEXITCODE -ne 0) { throw "python --version failed (exit $LASTEXITCODE)" }
& $py -c "import snowflake.connector as c; print('snowflake-connector-python', c.__version__)"
if ($LASTEXITCODE -ne 0) { throw "the connector does not import (exit $LASTEXITCODE)" }
& $py -c "import statsmodels, pandas; print('statsmodels', statsmodels.__version__, 'pandas', pandas.__version__)"
if ($LASTEXITCODE -ne 0) { throw "statsmodels does not import (exit $LASTEXITCODE)" }
Write-Output "venv ready: $py"
if ($Notebook) {
    & $py -c "import jupyterlab, ipykernel, matplotlib, scipy, numpy; print('jupyterlab', jupyterlab.__version__, 'ipykernel', ipykernel.__version__, 'matplotlib', matplotlib.__version__, 'scipy', scipy.__version__, 'numpy', numpy.__version__)"
    if ($LASTEXITCODE -ne 0) { throw "the notebook packages do not import (exit $LASTEXITCODE)" }
    & $py -I (Join-Path $repo "tools\notebook_setup.py")
    if ($LASTEXITCODE -ne 0) { throw "notebook_setup.py failed (exit $LASTEXITCODE); its message is above" }
}
