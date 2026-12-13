# pmworkbench

## Purpose and public-repo rule

SQL and scripts the owner runs on a Windows 11 work machine against the database. Context and analysis notes live in a private repo. **This repo is public**: never write a company name, a project or programme name, a product name, a person's name, any business context (what the data is for, what the analysis decides), or any data value or result. No database, schema, table or column name and no named literal value appears here: SQL holds only opaque tokens (see SQL conventions). Before every commit, run the masked-word grep kept in the private repo (`modeling/AGENTS.md`, "Public-repo rule"); it is not listed here because the list itself would leak. Fix each hit. Also check that every `{{...}}` in `sql/` matches the token pattern.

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
- Login is the credentials JSON named in `data\safe\credentials_path.txt` (set once with `.\tools\dev\use_credentials.ps1 <path>`), else `[default]` in connections.toml.
- Scripts cannot run on the Mac: say what was and was not tested.
- Mail: F7 previews, F8 sends `data\safe\last.csv` through the work relay (`.\.venv\Scripts\python.exe tools\send_mail.py [paths...] [--send]`). Settings are tokens in `data\safe\names.csv`: `{{V18}}` SMTP host, `{{V19}}` from, `{{V20}}` to (port 25, STARTTLS if offered, no login). Guards before any network: each file exists, is non-empty, is under `data\safe\`, at most 10 MB, at most 20 MB together. The owner reviews the F7 preview, then presses F8. The body has path, size, row count and time per file, nothing from inside it.
- Helix: F5 (whole file) and F6 (selection) run through `tools\run_sql.py`, bound in the repo-local `.helix/config.toml`; `.\tools\sql_session.ps1` in its own pane logs in once a day. It reloads a pulled `run_sql.py` by itself (not `serve`/`send`: restart it); Ctrl+C stops it. Key lines: https://github.com/helios1168/td/blob/m5-studio/maps/AGENTS.md, section "Developer experience".

## SQL conventions

SQL files go under `sql/`.

- Every database, schema, table, column and named literal is an opaque token: `{{D01}}`, `{{S01}}`, `{{T01}}` (full table path), `{{C001}}`, `{{V01}}`. Never a descriptive token name.
- The key is gitignored `data\safe\names.csv` (`token,real`); its master copy is in the private repo and reaches the work machine by email. `tools\run_sql.py` fills the tokens, stops on a missing one, and writes the filled query to `data\safe\_filled.sql` for reading.
- One Run All file ends in one result (parts are temporary tables with the same columns, unioned last).
- Test on made-up tables in DuckDB first. The database's behaviour is settled only by its docs or the owner, never by DuckDB passing.
- Tests run on the Mac, not the work machine: `uv run --no-project --python <the private repo's .venv python> --with duckdb python tests/run_all.py` (DuckDB is not in `requirements.txt`, which is the work machine's).

## Branch

The work clone tracks `m5-studio/modeling` and pulls fast-forward only. Never rebase or force-push it. `main` is the owner's.
