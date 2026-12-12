# pmworkbench

## Purpose and public-repo rule

SQL and scripts the owner runs on a Windows 11 work machine against Snowflake. Context and analysis notes live in a private repo. **This repo is public**: never write a company name, a project or programme name, a product name, a person's name, any business context (what the data is for, what the analysis decides), or any data value or result. Real Snowflake column names are allowed; table names are `SET` variables. Before every commit, run the masked-word grep kept in the private repo (`modeling/AGENTS.md`, "Public-repo rule"); it is not listed here because the list itself would leak. Fix each hit.

## Data boundary

Nothing with company values leaves the work machine. Only metadata and counts come back, in one long layout: `SECTION, TABLE_NAME, COLUMN_NAME, METRIC, VALUE`.

- `METRIC` is one of: `data_type`, `is_nullable`, `row_count`, `null_share`, `distinct_count`, `min_date`, `max_date`, `rows_in_month`, `last_altered`.
- Anything else stays in `data\safe\`. Say which it is, every time: "this one stays on your machine" or "send `data\safe\last.csv`, it is inside the allowlist".
- Results reach the agent by email or described in words.

## Work machine

Clone: `C:\Users\ntlee\pmworkbench`, branch `m5-studio/modeling`. PowerShell, not bash.

- First time: `git clone -b m5-studio/modeling https://github.com/helios1168/pmworkbench.git C:\Users\ntlee\pmworkbench`, then `.\tools\dev\setup_venv.ps1`. Afterwards: `git pull`.
- **Nothing is pasted.** Every command, query or edit is a committed file; tell the owner the one line to type, e.g. `git pull` or "open `sql\profile.sql`, F5".
- Full Windows path for every file named, e.g. `C:\Users\ntlee\pmworkbench\data\safe\last.csv`. Scripts print the absolute paths they write.
- Login is the credentials JSON named in `data\safe\credentials_path.txt` (set once with `.\tools\dev\use_credentials.ps1 <path>`), else `[default]` in connections.toml.
- Scripts cannot run on the Mac: say what was and was not tested.
- Helix: F5 (whole file) and F6 (selection) run through `tools\snowflake\run_sql.py`; `.\tools\snowflake\sql_session.ps1` in its own pane logs in once a day. Key lines: https://github.com/helios1168/td/blob/m5-studio/maps/AGENTS.md, section "Developer experience".

## SQL conventions

SQL files go under `sql/`.

- Full `database.schema.table` paths everywhere (CTEs exempt).
- Role, database, schema and table names are `SET` variables in gitignored `data\safe\vars.sql`, read with `IDENTIFIER($name)`; the owner types the values there. Example: `SET tbl_a = 'db.schema.table';` then `FROM IDENTIFIER($tbl_a)`.
- One Run All file ends in one result (parts are temporary tables with the same columns, unioned last).
- Test on made-up tables in DuckDB first. Snowflake behaviour is settled only by the Snowflake docs or the owner, never by DuckDB passing.

## Branch

The work clone tracks `m5-studio/modeling` and pulls fast-forward only. Never rebase or force-push it. `main` is the owner's.
