# Logs in to the database once (one browser login) and keeps that session for F5 in Helix: run it in its own terminal pane
# (Alt+Shift+D, then .venv\Scripts\Activate.ps1 is not needed) and leave it open.  Ctrl+C stops it.
# From the repo root:  .\tools\sql_session.ps1
.\.venv\Scripts\python.exe tools\run_sql.py --serve
