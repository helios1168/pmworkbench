# pmworkbench

SQL and scripts run on a work machine. Rules: `AGENTS.md`.

## Live notebook (Windows, JupyterLab)

`notebooks/renewal_analysis.ipynb` stays as it is: synthetic by default, runnable anywhere. To run it live:

```
cd C:\Users\ntlee\pmworkbench
git pull
.\tools\dev\setup_venv.ps1 -Notebook
```

- **Needs** Python 3.11 or newer on PATH for the first run (pandas 3.0 needs it; checked on 3.13), and the usual login set up (`tools\dev\use_credentials.ps1`, else `[default]` in `connections.toml`).
- **The command** creates or updates `.venv`, installs `requirements.txt` (pinned, includes JupyterLab, ipykernel, matplotlib, scipy, numpy), checks the imports, registers one kernel for that `.venv` only (`pmworkbench-renewal-live`, `ipykernel install --sys-prefix`; nothing global), writes a **new** copy of the notebook and starts JupyterLab on `127.0.0.1` with the normal token login. No venv activation, no package or kernel edits by hand, no database call during setup. Ctrl+C in that window stops it; the same command relaunches.
- **Run All** in the opened copy. It pulls both frames read-only through the `tools\run_sql.py` login (one connection, closed afterwards); a browser sign-in may open. The one bound value (the writer exclusion) is read from `tools\f5_inputs.py`. Nothing is typed, edited or set in the environment. A problem stops the run with a short message (no synthetic fallback).
- **Where**: `C:\Users\ntlee\pmworkbench\data\safe\notebooks\renewal_analysis_live_<yyyymmdd_HHMMSS>.ipynb`, and that folder is the Jupyter root (the rest of `data\safe` is not reachable from Lab). A copy is never overwritten: each run of the command adds one. To reopen an earlier copy, use the Lab file browser. A copy opened from another venv's kernel refuses to pull.
- **Never commit a live copy** (or anything under `data\safe`): after Run All it holds output tables and plots. `data\safe\` is gitignored. Tracked notebook changes go through `notebooks\renewal_analysis.ipynb` only.
- Tests (Mac, no database): `tests/test_notebook_setup.py`. Not testable there: the Windows launch, the browser login, a real pull.
