"""Run one SQL file against the database the way Snowsight's Run All does: every statement in one session, then a snapshot
of the last statement's result (its first rows) on screen and all of its rows in data/safe/last.csv (gitignored).

    .\\.venv\\Scripts\\python.exe tools\\run_sql.py <file.sql>

A line `--then <path>` (repo-relative) runs that file next in the same session, so its result is the one shown, and
that file's own --then lines after it: data/safe/prep.sql may end with `--then sql/profile.sql`, and a scratch
buffer holding only `--then data/safe/prep.sql` runs both with F6, the output under that line.  The file is always named:
guessing it (the .sql saved last) ran the wrong script. The popup's first
line names the file it ran. The connection is the credentials JSON named in
data/safe/credentials_path.txt (set with tools/dev/use_credentials.ps1), else [default] in
~/.snowflake/connections.toml. With data/safe/snowsight_url.txt holding any Snowsight query-detail URL copied from the
browser, it also opens that page for the last result (Snowsight shows a query's results to the user who ran it). It
always exits 0 and writes only to stdout: Helix's :sh hides the output of a failing command, and shows stderr instead of
stdout when a command writes both. This runs a file as it is.

Output into the buffer: `run_sql.py --stdin` (Helix F6, :pipe on the selection, any buffer, a scratch one too) runs the SQL
it reads and prints it back unchanged with the output after it as `-- ` comment lines, so the result lands under the
query and does not run next time, and opens no browser tab (F5 does).  It goes through data/safe/_pipe.sql, so the
session can run it.

One login a day: `run_sql.py --serve` (tools/sql_session.ps1, in its own terminal pane) logs in once, keeps that
session alive and runs each file F5 sends it on 127.0.0.1:PORT, guarded by a token in data/safe/sql_session.token.  With
no session running, F5 logs in itself (a browser login each time: the account's ALLOW_ID_TOKEN is false, owner
2026-11-18).  The session keeps SET variables and temporary tables between runs, as a Snowsight worksheet does.
A changed run_sql.py (after a git pull) is reloaded before the next run, keeping the login; a change to serve() or send() needs a manual restart.

Batches: a `.txt` file (batches/<name>.txt) lists repo-relative .sql paths, one per line, blank lines and `#` lines ignored.
`run_sql.py batches\\x.txt` (F5 on it, or through the session) runs each in order in one session and writes
data/safe/<name>_<yyyymmdd_HHMM>.zip: <NN>_<sql stem>.csv (the file's last result, as last.csv), or <NN>_<sql stem>_ERROR.txt
when it failed (the batch goes on), and manifest.csv (order, sql path, status, rows, seconds).  last.csv is not touched.
"""
from __future__ import annotations

import contextlib
import csv
import hashlib
import importlib.util
import io
import json
import os
import re
import secrets
import socket
import sys
import time
import traceback
import webbrowser
import zipfile

ROWS = 50
ROOT = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
OUT = os.path.join(ROOT, "data", "safe", "last.csv")
URL = os.path.join(ROOT, "data", "safe", "snowsight_url.txt")
THEN = re.compile(r"^\s*--\s*then\s+(\S+)\s*$", re.M | re.I)  # --then <path>, -- then, indented, any case
TOKEN = os.path.join(ROOT, "data", "safe", "sql_session.token")
CREDS = os.path.join(ROOT, "data", "safe", "credentials_path.txt")  # one line: path of the credentials JSON, left where it is
PORT = 47822  # td's copy uses 47821: a different port lets both sessions run at once
QID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", re.I)


def login(**extra):
    """snowflake.connector.connect with the JSON named in CREDS (key `authentication` renamed `authenticator`), else [default]."""
    import snowflake.connector
    if not os.path.exists(CREDS):
        return snowflake.connector.connect(connection_name="default", **extra)
    with open(CREDS, encoding="utf-8-sig") as f:
        path = f.read().strip().strip("\"'")
    try:
        with open(path, encoding="utf-8-sig") as f:
            params = json.load(f)
        if not isinstance(params, dict):
            raise ValueError("top level is not an object")
    except (OSError, ValueError) as e:  # values never printed: JSON errors can quote them, so only the type and path
        raise SystemExit(f"credentials file {path!r} (named in {CREDS}) cannot be read as a JSON object: {type(e).__name__}. "
                         "Fix the path with tools\\dev\\use_credentials.ps1 <path> or delete credentials_path.txt to use [default].")
    if "authentication" in params:
        params["authenticator"] = params.pop("authentication")
    return snowflake.connector.connect(**params, **extra)


def snowsight_url(qid, path=None):
    """The saved query-detail URL with its query ID swapped for qid, or None when no URL is saved."""
    path = path or URL
    if not os.path.exists(path):
        return None
    with open(path, encoding="utf-8") as f:
        url = f.read().strip()
    if not QID.search(url):
        raise SystemExit(f"{path}: no query ID in it; paste a Snowsight query-detail URL from the browser")
    return QID.sub(qid, url, count=1)


def with_then(sql, seen=()):
    """sql with each `--then <path>` file appended after it, and theirs after them (a loop is refused)."""
    for then in THEN.findall(sql):
        key = os.path.normcase(os.path.normpath(then))
        if key in seen:
            raise SystemExit(f"--then loop: {then} runs itself")
        print(f"then {then}")
        with open(os.path.join(ROOT, then), encoding="utf-8") as f:
            sql += "\n" + with_then(f.read(), seen + (key,))
    return sql


def statements(sql, split):
    """sql as its statements, comments removed, without the pieces the database refuses as empty: a comment-only one (a
    last --then line, F6's earlier output) or a bare ; (a doubled ;;).  split is the connector's split_statements."""
    return "\n".join(s for s, _ in split(io.StringIO(sql), remove_comments=True) if s.strip(" \t\r\n;"))


def snapshot(cols, rows, n_stmt, secs):
    """The last result as Snowsight shows it: a table of its first ROWS rows, then its size."""
    import pandas as pd
    df = pd.DataFrame(rows, columns=cols)
    more = f", first {ROWS} shown" if len(df) > ROWS else ""
    return (df.head(ROWS).to_string(index=False, max_colwidth=40) +
            f"\n\n{len(df)} rows x {len(cols)} columns{more}. {n_stmt} statements in {secs:.0f} s. All rows: data/safe/last.csv")


def batch_files(text):
    """The repo-relative SQL paths a batch file lists: one per line, blank lines and `#` lines ignored."""
    return [l.strip() for l in text.splitlines() if l.strip() and not l.strip().startswith("#")]


def batch(path, conn=None):
    """Run each SQL file the batch file lists, in order, in one session; zip each file's last result with a manifest."""
    import snowflake.connector
    from snowflake.connector.util_text import split_statements
    print(f"ran {os.path.relpath(path, ROOT)}")
    with open(path, encoding="utf-8-sig") as f:
        files = batch_files(f.read())
    if not files:
        print("nothing to run: the batch lists no .sql files (one repo-relative path per line, # for comments)")
        return 0
    stem, stamp = os.path.splitext(os.path.basename(path))[0], time.strftime("%Y%m%d_%H%M")
    zpath = os.path.join(os.path.dirname(OUT), f"{stem}_{stamp}.zip")
    os.makedirs(os.path.dirname(zpath), exist_ok=True)
    manifest, lines = [["order", "sql_path", "status", "rows", "seconds"]], []
    with (contextlib.nullcontext(conn) if conn else login()) as conn, zipfile.ZipFile(zpath, "w", zipfile.ZIP_DEFLATED) as z:
        for i, rel in enumerate(files, 1):
            name, t, n, last, status, rows = f"{i:02d}_{os.path.splitext(os.path.basename(rel))[0]}", time.time(), 0, None, "ok", 0
            try:
                with open(os.path.join(ROOT, rel), encoding="utf-8") as f:
                    sql = with_then(f.read())
                for cur in conn.execute_stream(io.StringIO(statements(sql, split_statements))):
                    n += 1
                    if cur.description:
                        last = ([d[0] for d in cur.description], cur.fetchall())
                if last is None:
                    status = "no_result"  # ran, nothing came back: no CSV
                else:
                    buf = io.StringIO(newline="")
                    w = csv.writer(buf)
                    w.writerow(last[0])
                    w.writerows(last[1])
                    z.writestr(f"{name}.csv", buf.getvalue().encode("utf-8"))
                    rows = len(last[1])
            except (snowflake.connector.errors.Error, OSError, SystemExit) as e:  # the batch goes on after a failed file
                status = "error"
                z.writestr(f"{name}_ERROR.txt", f"ERROR in statement {n + 1} ({n} ran) of {rel}:\n{e}\n".encode("utf-8"))
            secs = time.time() - t
            manifest.append([i, rel, status, rows, f"{secs:.1f}"])
            lines.append(f"{i:02d} {status:<9} {rows:>9} rows  {rel}")
        buf = io.StringIO(newline="")
        csv.writer(buf).writerows(manifest)
        z.writestr("manifest.csv", buf.getvalue().encode("utf-8"))
    print(zpath)
    print("\n".join(lines))
    print("Upload this one file.")
    return 0


def main(path, conn=None, browser=True):
    import snowflake.connector
    if path.lower().endswith(".txt"):
        return batch(path, conn)
    print(f"ran {os.path.relpath(path, ROOT)}")
    with open(path, encoding="utf-8") as f:
        sql = f.read()
    sql = with_then(sql)
    t, n, last, qid = time.time(), 0, None, None
    with (contextlib.nullcontext(conn) if conn else login()) as conn:
        try:
            from snowflake.connector.util_text import split_statements
            for cur in conn.execute_stream(io.StringIO(statements(sql, split_statements))):
                n += 1
                if cur.description:
                    last, qid = ([d[0] for d in cur.description], cur.fetchall()), cur.sfqid
        except snowflake.connector.errors.Error as e:
            print(f"ERROR in statement {n + 1} ({n} ran):\n{e}")
            return 1
    if n == 0:
        print("nothing to run: the SQL is only comments (a line that runs a file reads --then <path from the repo root>)")
        return 0
    if last is None:
        print(f"{n} statements, none returned rows")
        return 0
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(last[0])
        w.writerows(last[1])
    print(snapshot(*last, n, time.time() - t))
    url = snowsight_url(qid) if browser else None
    if url:
        webbrowser.open(url)
        print(f"opened {url}")
    else:
        print(f"query ID {qid}" + ("" if not browser else " (save a Snowsight query-detail URL in data/safe/snowsight_url.txt to open it in the browser)"))
    return 0


def serve(port=PORT, connect=None):
    """Log in once and run each file a client sends, in that one session, until stopped (Ctrl+C).  Before each request a
    changed run_sql.py (sha256 of its bytes) is loaded afresh and its main() runs on the same connection; a load that
    fails sends its traceback as the output and the old code stays.  serve() and send() are not reloaded."""
    # ponytail: only main() and what it calls reload; a change to serve/send/the wire protocol needs a manual restart
    here, live = os.path.abspath(__file__), main
    with open(here, "rb") as f:
        seen = hashlib.sha256(f.read()).hexdigest()  # before the login, which can take minutes: a pull meanwhile reloads
    connect = connect or (lambda: login(client_session_keep_alive=True))
    conn, token = connect(), secrets.token_hex(16)
    os.makedirs(os.path.dirname(TOKEN), exist_ok=True)
    with open(TOKEN, "w") as f:
        f.write(token)
    try:
        with socket.create_server(("127.0.0.1", port)) as srv:
            srv.settimeout(1)  # Windows never lets Ctrl+C through a blocking accept(): wake up each second to see it
            print(f"logged in; F5 now runs in this session (port {port}). Ctrl+C stops it.", flush=True)
            while True:
                try:
                    c, _ = srv.accept()
                except socket.timeout:
                    continue
                c.settimeout(None)
                with c, c.makefile("rw", encoding="utf-8", newline="\n") as f:
                    req = json.loads(f.readline() or "{}")
                    if req.get("token") != token:
                        f.write("refused: wrong session token (restart sql_session.ps1)\n")
                        continue
                    if conn.is_closed():
                        conn = connect()
                    try:
                        with open(here, "rb") as g:
                            now = hashlib.sha256(g.read()).hexdigest()
                        if now != seen:
                            seen = now  # once per change, loaded or not: a broken file is reported once, then the old code runs
                            spec = importlib.util.spec_from_file_location("_run_sql_live", here)
                            fresh = importlib.util.module_from_spec(spec)
                            spec.loader.exec_module(fresh)
                            live = fresh.main
                            print("reloaded run_sql.py", flush=True)
                    except Exception:
                        f.write(traceback.format_exc())
                        continue
                    buf = io.StringIO()
                    with contextlib.redirect_stdout(buf):
                        try:
                            live(req["path"], conn, req.get("browser", True))
                        except BaseException:
                            traceback.print_exc(file=buf)
                    f.write(buf.getvalue())
                print(f"ran {os.path.relpath(req['path'], ROOT)}", flush=True)
    except KeyboardInterrupt:
        print("session stopped", flush=True)


def piped(data, runner=None):
    """The selection back unchanged, then the output of running it as `-- ` comments, in the selection's line ending."""
    text = data.decode("utf-8")
    path = os.path.join(ROOT, "data", "safe", "_pipe.sql")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="") as f:
        f.write(text)
    out = (runner or run)(path, browser=False)  # F6: no browser tab, F5 opens it
    nl = "\r\n" if "\r\n" in text else "\n"
    sep = "" if text.endswith("\n") else nl
    return (text + sep + "".join(f"-- {line}{nl}" for line in out.splitlines())).encode("utf-8")


def run(path, browser=True):
    """The output of running path: by the session when one is running, else after logging in."""
    out = send(path, browser=browser)
    if out is None:
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            print("no SQL session running (start .\\tools\\sql_session.ps1 to log in once): logging in")
            try:
                main(path, browser=browser)
            except BaseException:
                traceback.print_exc(file=buf)
        out = buf.getvalue()
    return out


def send(path, port=PORT, browser=True):
    """The output of path run by the session, or None when no session is running."""
    try:
        with open(TOKEN) as f:
            token = f.read().strip()
        c = socket.create_connection(("127.0.0.1", port), timeout=2)
    except OSError:
        return None
    with c, c.makefile("rw", encoding="utf-8", newline="\n") as f:
        c.settimeout(None)
        f.write(json.dumps({"token": token, "path": os.path.abspath(path), "browser": browser}) + "\n")
        f.flush()
        return f.read()


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr = sys.stdout  # Helix 25.07.1 shows stderr instead of stdout when there is any (the connector's login notes)
    try:
        args = sys.argv[1:]
        if args == ["--serve"]:
            serve()
        elif args == ["--stdin"]:
            sys.stdout.flush()
            sys.stdout.buffer.write(piped(sys.stdin.buffer.read()))  # bytes: no CRLF translation of the echoed SQL
        elif len(args) != 1:
            raise SystemExit("name the SQL file: run_sql.py <file.sql> (Helix: %{buffer_name}), or --stdin, or --serve")
        else:
            print(run(args[0]), end="")
    except BaseException:  # ponytail: exit 0 with the traceback printed, or Helix's :sh shows only "status 1"
        traceback.print_exc(file=sys.stdout)
