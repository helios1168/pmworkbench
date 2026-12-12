"""
test_run_sql.py -- `tools/run_sql.py`: a SQL file's last result, as Snowsight's Run All shows it.

A fake connector: the last statement with rows is what shows and what lands in last.csv, the snapshot stops at ROWS rows,
and a failing statement prints which one failed and returns 1.
"""
from __future__ import annotations

import contextlib
import csv
import io
import json
import os
import sys
import socket
import tempfile
import threading
import time
import types

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import run_sql  # noqa: E402
import atexit, importlib.util, shutil  # noqa: E402

_SCRATCH = tempfile.mkdtemp()  # main() writes _filled.sql, piped() _pipe.sql: both into here, never into the repo's data/safe
atexit.register(shutil.rmtree, _SCRATCH, True)
run_sql.FILLED = os.path.join(_SCRATCH, "_filled.sql")
run_sql.ROOT, run_sql.NAMES = _SCRATCH, os.path.join(_SCRATCH, "names.csv")


class Err(Exception):
    pass


def fake_split(stream, remove_comments):
    """connector 4.8.1's split_statements on these inputs (checked on a scratch install): pieces on ;, comment lines
    dropped, a comment-only piece as '' and a bare ; as ';'."""
    assert remove_comments
    text = "\n".join(l for l in stream.read().splitlines() if not l.strip().startswith("--"))
    parts = [p.strip() + ";" for p in text.split(";")]
    return [(p, False) for p in parts[:-1]] + [(parts[-1][:-1].strip(), None)]


SEEN = []


def fake_connector(results):
    """Each item: rows (a cursor with one column X), None (a cursor with no description) or Err (raised)."""
    def stream(f):
        SEEN.append(f.getvalue())
        for r in results:
            if r is Err:
                raise Err("SQL compilation error: bad")
            yield types.SimpleNamespace(description=[("X",)] if r is not None else None, fetchall=lambda r=r: r,
                                        sfqid=f"0000000{len(r) if r else 0}-0000-0000-0000-000000000000")
    conn = types.SimpleNamespace(execute_stream=stream)
    util = types.SimpleNamespace(split_statements=fake_split)
    sys.modules["snowflake.connector.util_text"] = util
    return types.SimpleNamespace(connect=lambda **kw: contextlib.nullcontext(conn), errors=types.SimpleNamespace(Error=Err))


def run(results):
    mod = fake_connector(results)
    saved = {k: sys.modules.get(k) for k in ("snowflake", "snowflake.connector")}
    sys.modules.update({"snowflake": types.SimpleNamespace(connector=mod), "snowflake.connector": mod})
    try:
        return _run()
    finally:
        for k, v in saved.items():
            if v is None:
                sys.modules.pop(k, None)
            else:
                sys.modules[k] = v


def _run():
    with tempfile.TemporaryDirectory() as d:
        run_sql.OUT = os.path.join(d, "safe", "last.csv")
        run_sql.URL = os.path.join(d, "none.txt")
        sql = os.path.join(d, "q.sql")
        open(sql, "w").write("select 1")
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = run_sql.main(sql)
        rows = list(csv.reader(open(run_sql.OUT))) if os.path.exists(run_sql.OUT) else None
    return code, buf.getvalue(), rows


def test_the_last_result_shows_and_is_saved_whole():
    code, out, rows = run([[(1,)], None, [(i,) for i in range(run_sql.ROWS + 5)]])
    assert code == 0
    assert rows == [["X"]] + [[str(i)] for i in range(run_sql.ROWS + 5)]
    assert f"{run_sql.ROWS + 5} rows x 1 columns, first {run_sql.ROWS} shown. 3 statements" in out
    assert str(run_sql.ROWS - 1) in out and f" {run_sql.ROWS + 4}\n" not in out


def test_a_failing_statement_says_which_and_returns_1():
    code, out, rows = run([[(1,)], Err])
    assert code == 1 and rows is None
    assert "\nERROR in statement 2 (1 ran):" in out and "bad" in out


def test_the_saved_snowsight_url_gets_the_new_query_id():
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, "u.txt")
        assert run_sql.snowsight_url("x", p) is None
        open(p, "w").write("https://app.example/#/compute/history/queries/01bc2d3e-0000-4a5b-0000-abcdefabcdef/detail\n")
        new = "01ffffff-1111-2222-3333-444444444444"
        assert run_sql.snowsight_url(new, p) == f"https://app.example/#/compute/history/queries/{new}/detail"
        open(p, "w").write("https://app.example/#/compute/history")
        try:
            run_sql.snowsight_url(new, p)
            raise AssertionError("a URL with no query ID must refuse")
        except SystemExit as e:
            assert "no query ID" in str(e)


def test_then_runs_the_named_file_after_in_one_session():
    with tempfile.TemporaryDirectory() as d:
        os.makedirs(os.path.join(d, "tools"))
        open(os.path.join(d, "tools", "after.sql"), "w").write("select 'after'")
        root, run_sql.ROOT = run_sql.ROOT, d
        try:
            SEEN.clear()
            fake = fake_connector([[(1,)]])
            saved = {k: sys.modules.get(k) for k in ("snowflake", "snowflake.connector")}
            sys.modules.update({"snowflake": types.SimpleNamespace(connector=fake), "snowflake.connector": fake})
            run_sql.OUT, run_sql.URL = os.path.join(d, "last.csv"), os.path.join(d, "none.txt")
            sql = os.path.join(d, "fix.sql")
            open(sql, "w").write("update x\n--then tools/after.sql\n")
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                run_sql.main(sql)
        finally:
            run_sql.ROOT = root
            for k, v in saved.items():
                if v is None:
                    sys.modules.pop(k, None)
                else:
                    sys.modules[k] = v
        assert SEEN == ["update x\n\nselect 'after'"], SEEN  # the --then file appended, the --then line itself a comment
        assert "then tools/after.sql" in buf.getvalue()


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def test_the_session_runs_what_f5_sends_and_refuses_a_wrong_token():
    with tempfile.TemporaryDirectory() as d:
        run_sql.TOKEN, run_sql.OUT, run_sql.URL = os.path.join(d, "tok"), os.path.join(d, "last.csv"), os.path.join(d, "none.txt")
        port = free_port()
        assert run_sql.send(os.path.join(d, "q.sql"), port) is None  # no session: F5 logs in itself
        fake = fake_connector([[(7,)]])
        logins = []
        conn = fake.connect()
        conn.__enter__().is_closed = lambda: False
        saved = {k: sys.modules.get(k) for k in ("snowflake", "snowflake.connector")}
        sys.modules.update({"snowflake": types.SimpleNamespace(connector=fake), "snowflake.connector": fake})
        try:
            th = threading.Thread(target=run_sql.serve, args=(port, lambda: logins.append(1) or conn.__enter__()), daemon=True)
            th.start()
            for _ in range(100):
                if os.path.exists(run_sql.TOKEN):
                    break
                time.sleep(0.02)
            time.sleep(0.1)
            sql = os.path.join(d, "q.sql")
            open(sql, "w").write("select 7")
            opened = []
            run_sql.webbrowser.open = opened.append
            open(run_sql.URL, "w").write("https://app.example/#/q/00000000-0000-0000-0000-000000000000/detail")
            out1, out2 = run_sql.send(sql, port), run_sql.send(sql, port, browser=False)
            open(run_sql.TOKEN, "w").write("wrong")
            out3 = run_sql.send(sql, port)
        finally:
            for k, v in saved.items():
                if v is None:
                    sys.modules.pop(k, None)
                else:
                    sys.modules[k] = v
        assert out1.startswith("ran ") and "1 rows x 1 columns" in out1 and "opened https://app.example" in out1, out1
        assert "opened" not in out2 and "1 rows x 1 columns" in out2 and len(opened) == 1, (out2, opened)
        assert logins == [1], logins  # one login for both runs
        assert out3.startswith("refused"), out3


def test_stdin_gives_the_selection_back_then_the_output_as_comments():
    seen = []
    def fake_run(path, browser=True):
        assert browser is False  # F6 opens no browser tab
        seen.append(open(path, encoding="utf-8", newline="").read())
        return "ran x\nA  B\n1  2"
    assert run_sql.piped(b"select 1;\n", fake_run) == b"select 1;\n-- ran x\n-- A  B\n-- 1  2\n"
    assert run_sql.piped(b"select 1;", fake_run) == b"select 1;\n-- ran x\n-- A  B\n-- 1  2\n"
    assert run_sql.piped(b"select\r\n 1;\r\n", fake_run) == b"select\r\n 1;\r\n-- ran x\r\n-- A  B\r\n-- 1  2\r\n"
    assert seen == ["select 1;\n", "select 1;", "select\r\n 1;\r\n"]  # the SQL run is the selection, unchanged

def test_then_follows_nested_files_and_refuses_a_loop():
    with tempfile.TemporaryDirectory() as d:
        os.makedirs(os.path.join(d, "s"))
        open(os.path.join(d, "s", "fix.sql"), "w").write("update x\n--then s/unmatched.sql\n")
        open(os.path.join(d, "s", "unmatched.sql"), "w").write("select u")
        open(os.path.join(d, "s", "loop.sql"), "w").write("--then s/loop.sql\n")
        root, run_sql.ROOT = run_sql.ROOT, d
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                got = run_sql.with_then("--then s/fix.sql\n")
                try:
                    run_sql.with_then("--then s/loop.sql\n")
                    raise AssertionError("a --then loop must refuse")
                except SystemExit as e:
                    assert "loop" in str(e)
        finally:
            run_sql.ROOT = root
        assert got == "--then s/fix.sql\n\nupdate x\n--then s/unmatched.sql\n\nselect u", got
        for line in ("-- then s/unmatched.sql", "  --then s/unmatched.sql", "--THEN s/unmatched.sql\r"):
            assert run_sql.THEN.findall(line) == ["s/unmatched.sql"], line


def test_statements_drops_what_the_database_refuses_as_empty():
    got = run_sql.statements("select 1;;\n-- c\nselect 2;\n;\n-- ran x\n-- A B\n", fake_split)
    assert got == "select 1;\nselect 2;", repr(got)


def run_tokens(sql, names_text, results=([(1,)],)):
    """(exit code, output, SQL the fake database got, connect calls, _filled.sql text or None) for sql with names.csv
    holding names_text (None: no file), all of it in a temp dir; nothing lands in the repo."""
    mod = fake_connector(list(results))
    connects, real_connect = [], mod.connect
    mod.connect = lambda **kw: connects.append(kw) or real_connect(**kw)
    saved = {k: sys.modules.get(k) for k in ("snowflake", "snowflake.connector")}
    sys.modules.update({"snowflake": types.SimpleNamespace(connector=mod), "snowflake.connector": mod})
    old = run_sql.ROOT, run_sql.NAMES, run_sql.FILLED, run_sql.OUT, run_sql.URL, run_sql.CREDS
    SEEN.clear()
    try:
        with tempfile.TemporaryDirectory() as d:
            run_sql.ROOT, run_sql.NAMES, run_sql.FILLED = d, os.path.join(d, "safe", "names.csv"), os.path.join(d, "safe", "_filled.sql")
            run_sql.OUT, run_sql.URL, run_sql.CREDS = os.path.join(d, "safe", "last.csv"), os.path.join(d, "none.txt"), os.path.join(d, "none2.txt")
            if names_text is not None:
                os.makedirs(os.path.join(d, "safe"))
                open(run_sql.NAMES, "w", encoding="utf-8", newline="").write(names_text)
            sql_path = os.path.join(d, "q.sql")
            open(sql_path, "w").write(sql)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                code = run_sql.main(sql_path)
            filled = open(run_sql.FILLED, encoding="utf-8").read() if os.path.exists(run_sql.FILLED) else None
            where = run_sql.NAMES
    finally:
        run_sql.ROOT, run_sql.NAMES, run_sql.FILLED, run_sql.OUT, run_sql.URL, run_sql.CREDS = old
        for k, v in saved.items():
            if v is None:
                sys.modules.pop(k, None)
            else:
                sys.modules[k] = v
    return code, buf.getvalue().replace(where, "<NAMES>"), list(SEEN), connects, filled


NAMES_CSV = ('token,real\r\nD01,dbx\r\nS01,sch\r\nT01,dbx.sch.tbl\r\nC001,col_a\r\n'
             'V01,"a, ""b"""\r\n')


def test_tokens_of_all_five_kinds_are_filled_and_the_filled_sql_is_saved():
    sql = "select {{C001}} from {{T01}} where x = '{{V01}}' and y = {{D01}}.{{S01}}.z;"
    want = "select col_a from dbx.sch.tbl where x = 'a, \"b\"' and y = dbx.sch.z;"
    for text in (NAMES_CSV, "\ufeff" + NAMES_CSV):  # a BOM (Excel's UTF-8) is accepted
        code, out, seen, connects, filled = run_tokens(sql, text)
        assert code == 0 and seen == [want] and filled == want and len(connects) == 1, (code, out, seen, filled)
        assert "dbx" not in out and "col_a" not in out  # real names are not printed


def test_a_token_in_a_then_file_is_filled_too():
    with tempfile.TemporaryDirectory() as d:
        os.makedirs(os.path.join(d, "sql"))
        open(os.path.join(d, "sql", "b.sql"), "w").write("select {{C001}} from {{T01}}")
        old = run_sql.ROOT
        run_sql.ROOT = d
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                text = run_sql.with_then("--then sql/b.sql\n")
        finally:
            run_sql.ROOT = old
        assert run_sql.FIND.findall(text) == ["C001", "T01"]  # inlined before fill() looks


def test_a_missing_malformed_or_unreadable_token_stops_before_connecting():
    for sql, names, must in (
            ("select {{C002}} from {{T01}}", NAMES_CSV, ["{{C002}}"]),  # well-formed, no row
            ("select {{name}}", NAMES_CSV, ["malformed token {{name}}"]),
            ("select {{C1}}", NAMES_CSV, ["malformed token {{C1}}"]),
            ("select {{C001}}", None, ["names.csv not found", "{{C001}}"]),  # no key file at all
            ("select {{ C001 }}", NAMES_CSV, ["malformed token"])):
        code, out, seen, connects, filled = run_tokens(sql, names)
        assert code == 1 and connects == [] and seen == [] and filled is None, (sql, code, out)
        assert all(m in out for m in must) and "<NAMES>" in out and "latest email" in out, (sql, out)
        assert "col_a" not in out and "dbx" not in out


def test_sql_without_tokens_runs_unchanged_with_no_names_file():
    code, out, seen, connects, filled = run_tokens("select 1", None)
    assert code == 0 and seen == ["select 1"] and len(connects) == 1 and filled == "select 1", (code, out)


def test_database_error_text_shows_tokens_not_real_names():
    code, out, *_ = run_tokens("select {{C001}}", NAMES_CSV, results=(Err,))
    assert code == 1 and "ERROR in statement 1" in out
    # fake Err text has no names; mask() itself:
    old = run_sql.NAMES
    with tempfile.TemporaryDirectory() as d:
        run_sql.NAMES = os.path.join(d, "n.csv")
        open(run_sql.NAMES, "w").write(NAMES_CSV)
        try:
            assert run_sql.mask("Object 'dbx.sch.tbl' does not exist") == "Object '{{T01}}' does not exist"
        finally:
            run_sql.NAMES = old


KEYS = {"account": "a", "user": "u", "authentication": "externalbrowser", "role": "r", "warehouse": "w", "database": "d", "schema": "s"}


def login_calls(creds_text, json_text=None, keepalive=False):
    """The kwargs run_sql.login (and serve's default connect) passes the connector, or the error text, with CREDS in a temp dir."""
    got = []
    mod = types.SimpleNamespace(connect=lambda **kw: got.append(kw) or "conn")
    saved = {k: sys.modules.get(k) for k in ("snowflake", "snowflake.connector")}
    sys.modules.update({"snowflake": types.SimpleNamespace(connector=mod), "snowflake.connector": mod})
    with tempfile.TemporaryDirectory() as d:
        creds, token, sock = run_sql.CREDS, run_sql.TOKEN, run_sql.socket
        run_sql.CREDS = os.path.join(d, "credentials_path.txt")
        try:
            if json_text is not None:
                open(os.path.join(d, "c.json"), "w").write(json_text)
            if creds_text is not None:
                open(run_sql.CREDS, "w").write(creds_text.replace("<d>", d))
            try:
                if keepalive:  # serve's own connect: stop it right after the login, before it listens
                    run_sql.TOKEN = os.path.join(d, "tok")
                    run_sql.socket = types.SimpleNamespace(create_server=lambda *a: (_ for _ in ()).throw(KeyboardInterrupt))
                    try:
                        run_sql.serve()
                    except KeyboardInterrupt:
                        pass
                else:
                    run_sql.login()
            except SystemExit as e:
                return str(e)
            return got
        finally:
            run_sql.CREDS, run_sql.TOKEN, run_sql.socket = creds, token, sock
            for k, v in saved.items():
                if v is None:
                    sys.modules.pop(k, None)
                else:
                    sys.modules[k] = v


def test_the_credentials_json_is_the_login_with_authenticator_renamed():
    want = {**{k: v for k, v in KEYS.items() if k != "authentication"}, "authenticator": "externalbrowser"}
    for quoted in ("<d>/c.json\n", '  "<d>/c.json"  \n'):
        assert login_calls(quoted, json.dumps(KEYS)) == [want]
    assert login_calls("<d>/c.json", json.dumps(KEYS), keepalive=True) == [{**want, "client_session_keep_alive": True}]


def test_without_the_credentials_file_the_default_connection_is_used():
    assert login_calls(None) == [{"connection_name": "default"}]
    assert login_calls(None, keepalive=True) == [{"connection_name": "default", "client_session_keep_alive": True}]


def test_a_missing_or_bad_credentials_file_fails_naming_the_path():
    for text, json_text in (("<d>/nope.json", None), ("<d>/c.json", "{not json SECRETVALUE"), ("<d>/c.json", '["SECRETVALUE"]')):
        err = login_calls(text, json_text)
        assert isinstance(err, str) and ("nope.json" if json_text is None else "c.json") in err and "SECRETVALUE" not in err, err


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
    print("ok")


def session_copy(d, extra=""):
    """tools/run_sql.py copied into d/tools (so its ROOT is d), plus extra source, loaded as a module of its own: serve() reads
    its own file, so the repo's file is never touched."""
    os.makedirs(os.path.join(d, "tools"))
    path = os.path.join(d, "tools", "run_sql.py")
    shutil.copy(os.path.join(ROOT, "tools", "run_sql.py"), path)
    spec = importlib.util.spec_from_file_location("_copy_run_sql", path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    m.TOKEN = os.path.join(d, "tok")
    return m, path


def test_serve_stops_on_ctrl_c_seen_after_a_timeout_tick():
    ticks = []

    class Srv:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            pass

        def settimeout(self, t):
            ticks.append(("timeout", t))

        def accept(self):
            ticks.append("accept")
            if ticks.count("accept") < 3:
                raise socket.timeout
            raise KeyboardInterrupt

    with tempfile.TemporaryDirectory() as d:
        m, _ = session_copy(d)
        m.socket = types.SimpleNamespace(create_server=lambda *a: Srv(), timeout=socket.timeout)
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            m.serve(0, lambda: types.SimpleNamespace(is_closed=lambda: False))  # returns instead of raising
    assert ticks == [("timeout", 1), "accept", "accept", "accept"], ticks
    assert buf.getvalue().rstrip().endswith("session stopped"), buf.getvalue()


def start_session(m, d, conn):
    port = free_port()
    th = threading.Thread(target=m.serve, args=(port, lambda: conn), daemon=True)
    th.start()
    for _ in range(100):
        if os.path.exists(m.TOKEN):
            break
        time.sleep(0.02)
    time.sleep(0.1)
    q = os.path.join(d, "q.sql")
    open(q, "w").write("select 1")
    return port, q


def test_a_changed_run_sql_runs_its_new_main_on_the_same_connection_and_says_so_once():
    with tempfile.TemporaryDirectory() as d:
        m, path = session_copy(d)
        conn = types.SimpleNamespace(is_closed=lambda: False, tag="the one login")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            port, q = start_session(m, d, conn)
            with open(path, "a") as f:
                f.write("\ndef main(path, conn=None, browser=True):\n    print('NEW', conn.tag, browser)\n")
            r1, r2 = m.send(q, port, browser=False), m.send(q, port)
        assert r1 == "NEW the one login False\n" and r2 == "NEW the one login True\n", (r1, r2)
        assert out.getvalue().count("reloaded run_sql.py") == 1, out.getvalue()


def test_a_run_sql_that_does_not_load_returns_its_traceback_and_the_old_code_keeps_running():
    with tempfile.TemporaryDirectory() as d:
        m, path = session_copy(d)
        m.main = lambda path, conn=None, browser=True: print("OLD", conn.tag)
        conn = types.SimpleNamespace(is_closed=lambda: False, tag="login")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            port, q = start_session(m, d, conn)
            with open(path, "a") as f:
                f.write("\ndef main(:\n")
            r1, r2 = m.send(q, port), m.send(q, port)
        assert "SyntaxError" in r1 and "OLD" not in r1, r1
        assert r2 == "OLD login\n", r2
        assert "reloaded" not in out.getvalue(), out.getvalue()
