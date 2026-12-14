# pmworkbench

SQL and scripts run on a work machine. Rules: `AGENTS.md`.

## Live notebook (Windows, JupyterLab)

`notebooks/renewal_analysis.ipynb` stays as it is: synthetic by default, runnable anywhere. To run it live:

```
cd C:\Users\ntlee\pmworkbench
git pull
.\tools\dev\setup_venv.ps1 -Notebook
```

- **Needs** Python 3.12 or newer on PATH for the first run (minimum 3.12: the pinned numpy and scipy require it; tested on 3.13). An existing `.venv` on an older Python stops the script before pip with a message; delete that folder yourself and rerun (the script never deletes or recreates it). Also needed: the usual login set up (`tools\dev\use_credentials.ps1`, else `[default]` in `connections.toml`).
- **The command** creates or updates `.venv`, installs `requirements.txt` (pinned, includes JupyterLab, ipykernel, matplotlib, scipy, numpy), checks the imports, registers one kernel for that `.venv` only (`pmworkbench-renewal-live`, `ipykernel install --sys-prefix`; nothing global), writes a **new** copy of the notebook and starts JupyterLab on `127.0.0.1` with the normal token login. No venv activation, no package or kernel edits by hand, no database call during setup. Ctrl+C in that window stops it; the same command relaunches.
- **Run All** in the opened copy. It pulls both frames read-only through the `tools\run_sql.py` login (one connection, closed afterwards); a browser sign-in may open. The one bound value (the writer exclusion) is read from `tools\f5_inputs.py`. Nothing is typed, edited or set in the environment. A problem stops the run with a short message (no synthetic fallback).
- **Where**: `C:\Users\ntlee\pmworkbench\data\safe\notebooks\renewal_analysis_live_<yyyymmdd_HHMMSS>.ipynb`, and that folder is the Jupyter file-browser root (the rest of `data\safe` is not shown in Lab). This is not a security sandbox: kernels run with your Windows permissions. A copy is never overwritten: each run of the command adds one. To reopen an earlier copy, use the Lab file browser. The notebook is meant for the `pmworkbench-renewal-live` kernel; open it with that one.
- **Never commit a live copy** (or anything under `data\safe`): after Run All it holds output tables and plots. `data\safe\` is gitignored. Tracked notebook changes go through `notebooks\renewal_analysis.ipynb` only.
- Tests (Mac, no database): `tests/test_notebook_setup.py`. Not testable there: the Windows launch, the browser login, a real pull.
