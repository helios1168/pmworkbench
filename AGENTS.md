# pmworkbench

## Purpose and public-repo rule

SQL and scripts the owner runs on a Windows 11 work machine against the database. Context and analysis notes live in a private repo. **This repo is public**. Owner, 2026-12-13: real database, schema, table and column names and literal values in the SQL are allowed. Never written here: a data value or result, row-level output, a value of the record key, a person's name, or business context (what the data is for, what the analysis decides) in SQL comments, docs or code. Before every commit, run the masked-word grep kept in the private repo (`modeling/AGENTS.md`, "Public-repo rule"); it is not listed here because the list itself would leak. Fix each hit in prose (docs, comments, tools, tests); a hit that is a real identifier or literal in `sql/` is allowed.

## Data boundary

Owner, 2026-12-11: "we can't export any actual extracts but profile queries are fine"; the record key is never shared in any form.

- What may come back: aggregates only (counts, shares, distinct counts, min / p50 / max, value frequencies, buckets, rows by month) and metadata. Never a row-level extract, never the record key (counts of it only).
- One result per Run All, long layout `SECTION, ITEM, COLUMN_NAME, METRIC, VALUE`, so it can be checked by eye before sending.
- Anything else stays in `data\safe\`. Say which it is, every time: "this one stays on your machine" or "send `data\safe\last.csv`".
- Results reach the agent by email or described in words.

## Work machine

Clone: `C:\Users\ntlee\pmworkbench`, branch `m5-studio/modeling`. PowerShell, not bash.

- First time: `git clone -b m5-studio/modeling https://github.com/helios1168/pmworkbench.git C:\Users\ntlee\pmworkbench`, then `.\tools\dev\setup_venv.ps1`. Afterwards: `git pull`.
- **Nothing is pasted.** Every command, query or edit is a committed file; tell the owner the one line to type, e.g. `git pull` or "open `sql\profile.sql`, F5".
- Full Windows path for every file named, e.g. `C:\Users\ntlee\pmworkbench\data\safe\last.csv`. Scripts print the absolute paths they write.
- Batches: `batches\*.txt` lists repo-relative `.sql` paths, one per line (`#` comments). F5 on a batch file (or `.\.venv\Scripts\python.exe tools\run_sql.py batches\<name>.txt`) runs them in order in one session, and a file that errors is logged and skipped past.
- A batch writes one `data\safe\<name>_<yyyymmdd_HHMM>.zip` (a CSV or `_ERROR.txt` per file, plus `manifest.csv`); the script prints its full path. Upload that one zip; `last.csv` is not touched.
- Login is the credentials JSON named in `data\safe\credentials_path.txt` (set once with `.\tools\dev\use_credentials.ps1 <path>`), else `[default]` in connections.toml.
- Scripts cannot run on the Mac: say what was and was not tested.
- Mail: F7 previews, F8 sends `data\safe\last.csv` through the work relay (`.\.venv\Scripts\python.exe tools\send_mail.py [paths...] [--send]`). Settings are three lines in gitignored `data\safe\mail.txt`: `host=...` (SMTP host), `from=...`, `to=...`; a missing file or key prints `ERROR:` with the full path (port 25, STARTTLS if offered, no login). Guards before any network: each file exists, is non-empty, is under `data\safe\`, at most 10 MB, at most 20 MB together. The owner reviews the F7 preview, then presses F8. The body has path, size, row count and time per file, nothing from inside it.
- Helix: F5 (whole file) and F6 (selection) run through `tools\run_sql.py`, bound in the repo-local `.helix/config.toml`; `.\tools\sql_session.ps1` in its own pane logs in once a day. It reloads a pulled `run_sql.py` by itself (not `serve`/`send`: restart it); Ctrl+C stops it. Key lines: https://github.com/helios1168/td/blob/m5-studio/maps/AGENTS.md, section "Developer experience".

## SQL conventions

SQL files go under `sql/`.

- Real names and literals are written in the SQL as they are; `tools\run_sql.py` runs a file unchanged. Comments say what a step does, never what the result decides.
- Every table in DDL and queries, temporary ones included, uses its full database.schema.table path (owner, 2026-12-13); temporary tables go in SSDB_PROD.LR_STRATEGY.
- One Run All file ends in one result (parts are temporary tables with the same columns, unioned last).
- Test on made-up tables in DuckDB first (`tests/test_master_checks.py` `FAKE` / `VALUES` swap the real names for made-up ones in the SQL text). The database's behaviour is settled only by its docs or the owner, never by DuckDB passing.
- Tests run on the Mac, not the work machine: `uv run --no-project --python <the private repo's .venv python> --with duckdb python tests/run_all.py` (DuckDB is not in `requirements.txt`, which is the work machine's).

## Branch

The work clone tracks `m5-studio/modeling` and pulls fast-forward only. Never rebase or force-push it. `main` is the owner's.
