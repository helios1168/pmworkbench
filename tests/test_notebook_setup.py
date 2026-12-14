"""
test_notebook_setup.py -- tools/notebook_setup.py: the live working copy of notebooks/renewal_analysis.ipynb and its Run All pull.

Offline: dummy writer value, a fake login / connection, temp directories. Nothing reads data/safe or any credentials setting, and
`_default_login` is never called. Only live_pull needs pandas (imported inside the tests that call it).
Run: `uv run --offline --no-project --python <venv python> --with duckdb --with statsmodels --with scipy python tests/run_all.py -k test_notebook_setup`.
"""
from __future__ import annotations

import contextlib
import hashlib
import json
import os
import sys
import tempfile
import types

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "tools"))
import notebook_setup as N  # noqa: E402

DUMMY = "dummy-writer"
SECRET = "SECRET-TEXT-IN-AN-ERROR"
CHANGED = ("c002", "c014", "c017")


def _src():
    with open(N.SRC, encoding="utf-8") as f:
        return json.load(f)


def _text(c):
    return "".join(c["source"])


def _raises(exc, fn, *a, **kw):
    try:
        fn(*a, **kw)
    except exc as e:
        return str(e)
    raise AssertionError(f"{fn.__name__} did not raise {exc.__name__}")


@contextlib.contextmanager
def _stub_f5(predicate):
    old = sys.modules.get("f5_inputs")
    sys.modules["f5_inputs"] = types.SimpleNamespace(WRITER_PREDICATE=predicate)
    try:
        yield
    finally:
        sys.modules.pop("f5_inputs")
        if old is not None:
            sys.modules["f5_inputs"] = old


def test_notebook_setup_parse_writer():
    assert N.parse_writer(f"POL.ORIG_WRITING_CBD_NAME NOT IN ('{DUMMY}')") == DUMMY
    for bad in ("", None, "POL.ORIG_WRITING_CBD_NAME NOT IN ('')", "POL.ORIG_WRITING_CBD_NAME NOT IN ('  ')",
                "POL.ORIG_WRITING_CBD_NAME NOT IN ('a', 'b')", "POL.ORIG_WRITING_CBD_NAME NOT IN ('a','b')", "POL.ORIG_WRITING_CBD_NAME NOT IN (?)",
                "POL.ORIG_WRITING_CBD_NAME NOT IN ('a;b')", "POL.ORIG_WRITING_CBD_NAME NOT IN ('a') OR 1=1", "POL.OTHER_COLUMN NOT IN ('a')",
                "POL.ORIG_WRITING_CBD_NAME IN ('a')", "POL.ORIG_WRITING_CBD_NAME NOT IN ('a'')"):
        msg = _raises(N.SourceError, N.parse_writer, bad)
        assert "a'" not in msg and "a;b" not in msg  # the offending text is not echoed


def test_notebook_setup_writer_value_reads_f5_inputs():
    with _stub_f5(f"POL.ORIG_WRITING_CBD_NAME NOT IN ('{DUMMY}')"):
        assert N.writer_value() == DUMMY
    with _stub_f5("POL.ORIG_WRITING_CBD_NAME NOT IN ('a', 'b')"):
        _raises(N.SourceError, N.writer_value)
    assert N.TOOLS not in sys.path[:1]


def test_notebook_setup_copy_keeps_analysis_and_queries():
    src = _src()
    live = N.live_notebook(src)
    assert live is not src and _src() == src  # a deep copy; the input dict is not mutated
    assert live["cells"][0]["id"] == "live-banner" and "LIVE COPY" in _text(live["cells"][0])
    old, new = src["cells"], live["cells"][1:]
    assert len(old) == len(new)
    for o, n in zip(old, new):
        if o["id"] in CHANGED:
            assert o != n
        else:
            assert o == n, o["id"]  # every other cell, both SQL strings included, is byte for byte the tracked one
    assert [c["id"] for c in new if c["id"] in ("c012", "c013")] == ["c012", "c013"]
    ids = [c["id"] for c in live["cells"]]
    assert len(ids) == len(set(ids))
    assert live["metadata"]["kernelspec"]["name"] == N.KERNEL and src["metadata"]["kernelspec"]["name"] == "python3"
    cells = {c["id"]: _text(c) for c in new}
    assert 'INPUT_MODE = "snowflake"' in cells["c002"] and 'INPUT_MODE = "synthetic"' not in cells["c002"]
    assert "SEED = 20261214" in cells["c002"] and "MIN_N = 10" in cells["c002"]  # the other settings stay
    for cid in CHANGED:
        compile(cells[cid], cid, "exec")
        assert "EXCLUDED_WRITER_ENV" not in cells[cid] and "SNOWFLAKE_CONNECTION_NAME" not in cells[cid].replace("# live copy", "")
        assert "make_synthetic" not in cells[cid] and "os.environ" not in cells[cid]
    assert "def assert_read_only(sql):" in cells["c014"] and "live_pull" in cells["c014"]
    assert "hist_raw, fc_raw = load_inputs()" in cells["c017"] and "pull_live(BATCH4_SQL_DATA, F5_INPUTS_SQL_DATA)" in cells["c017"]
    assert cells["c013"].count("<> ?") == 1
    assert not any(c.get("outputs") for c in live["cells"] if c["cell_type"] == "code")


def test_notebook_setup_new_copy_never_overwrites():
    before = hashlib.sha256(open(N.SRC, "rb").read()).hexdigest()
    with tempfile.TemporaryDirectory() as d:
        out = os.path.join(d, "nbs")
        import datetime
        now = datetime.datetime(2026, 1, 2, 3, 4, 5)
        a = N.new_copy(out_dir=out, now=now)
        with open(a, "a", encoding="utf-8") as f:  # the user edits / has this copy open
            f.write(" ")
        edited = open(a, "rb").read()
        b = N.new_copy(out_dir=out, now=now)
        c = N.new_copy(out_dir=out, now=now)
        assert len({a, b, c}) == 3 and all(os.path.dirname(p) == out for p in (a, b, c))
        assert os.path.basename(a) == "renewal_analysis_live_20260102_030405.ipynb"
        assert open(a, "rb").read() == edited
        assert json.load(open(b, encoding="utf-8")) == json.load(open(c, encoding="utf-8"))
        assert sorted(os.listdir(out)) == sorted(os.path.basename(p) for p in (a, b, c))
    assert hashlib.sha256(open(N.SRC, "rb").read()).hexdigest() == before  # the tracked notebook is not touched


def test_notebook_setup_bad_source_fails_loudly():
    def bad(mutate):
        nb = _src()
        mutate(nb)
        return _raises(N.SourceError, N.live_notebook, nb)

    def drop(cid):
        return lambda nb: nb.__setitem__("cells", [c for c in nb["cells"] if c["id"] != cid])

    def edit(cid, old, new):
        def f(nb):
            c = next(c for c in nb["cells"] if c["id"] == cid)
            c["source"] = [l.replace(old, new) for l in c["source"]]
        return f

    for cid in CHANGED + ("c012", "c013"):
        bad(drop(cid))
    bad(edit("c017", "def load_inputs():", "def load_inputs(x=1):"))
    bad(edit("c014", "def writer_exclusion():", "def writer_value():"))
    bad(edit("c014", "connection_name=SNOWFLAKE_CONNECTION_NAME", "connection_name='x'"))
    bad(edit("c002", "INPUT_MODE = ", "INPUT_MODE_X = "))
    bad(edit("c013", "<> ?", "<> 'x'"))
    bad(lambda nb: nb["cells"][2].__setitem__("outputs", [{"output_type": "stream"}]))
    bad(lambda nb: nb.__setitem__("nbformat", 3))
    with tempfile.TemporaryDirectory() as d:
        for text in ("{not json", ""):
            p = os.path.join(d, "x.ipynb")
            open(p, "w").write(text)
            _raises(N.SourceError, N.new_copy, src=p, out_dir=os.path.join(d, "o"))
        _raises(N.SourceError, N.new_copy, src=os.path.join(d, "missing.ipynb"), out_dir=os.path.join(d, "o"))
        assert not os.path.exists(os.path.join(d, "o")) or not os.listdir(os.path.join(d, "o"))


class FakeConn:
    def __init__(self, fail_on=None, cursor_fails=False):
        self.calls, self.closed, self.fail_on, self.cursor_fails = [], False, fail_on, cursor_fails

    def cursor(self):
        if self.cursor_fails:
            raise RuntimeError(f"no cursor {SECRET}")
        return FakeCur(self)

    def close(self):
        self.closed = True


class FakeCur:
    description = [("A",), ("B",)]

    def __init__(self, conn):
        self.conn = conn

    def execute(self, sql, params=None):
        if self.conn.fail_on is not None and len(self.conn.calls) == self.conn.fail_on:
            raise RuntimeError(f"boom {SECRET}")
        self.conn.calls.append((sql, params))

    def fetchall(self):
        return [(1, 2), (3, 4)]

    def close(self):
        pass


H, F = "SELECT 1 AS A, 2 AS B", "WITH X AS (SELECT 1) SELECT * FROM X WHERE W <> ?"


def test_notebook_setup_live_pull_one_login_binds_and_closes():
    conn, logins = FakeConn(), []

    def login(**kw):
        logins.append(kw)
        return conn

    with _stub_f5(f"POL.ORIG_WRITING_CBD_NAME NOT IN ('{DUMMY}')"):
        hist, fc = N.live_pull(H, F, login=login)
    assert logins == [{"paramstyle": "qmark"}]
    assert conn.calls == [(H, None), (F, [DUMMY])] and conn.closed
    assert list(hist.columns) == ["A", "B"] and len(fc) == 2


def test_notebook_setup_live_pull_checks_before_login():
    def login(**kw):
        raise AssertionError("login must not be reached")

    with _stub_f5(f"POL.ORIG_WRITING_CBD_NAME NOT IN ('{DUMMY}')"):
        for h, f in (("DROP TABLE X", F), (H, "DELETE FROM X"), ("SELECT 1; SELECT 2", F), (H, "SELECT 1"), (H, F + " AND ?"), ("SELECT ?", F), ("", F)):
            _raises((ValueError,), N.live_pull, h, f, login=login)
    with _stub_f5("POL.ORIG_WRITING_CBD_NAME NOT IN ('a', 'b')"):  # malformed exclusion: no connection
        _raises(N.SourceError, N.live_pull, H, F, login=login)
    with _stub_f5(None):
        _raises(N.SourceError, N.live_pull, H, F, login=login)


def test_notebook_setup_live_pull_errors_sanitized_and_connection_closed():
    for fail_on in (0, 1):
        conn = FakeConn(fail_on=fail_on)
        with _stub_f5(f"POL.ORIG_WRITING_CBD_NAME NOT IN ('{DUMMY}')"):
            try:
                N.live_pull(H, F, login=lambda **kw: conn)
            except RuntimeError as e:
                assert SECRET not in str(e) and DUMMY not in str(e) and "RuntimeError" in str(e) and e.__cause__ is None and e.__suppress_context__
            else:
                raise AssertionError("no error")
        assert conn.closed
    conn = FakeConn(cursor_fails=True)  # cursor creation fails: same sanitized handler, nothing to close but the connection
    with _stub_f5(f"POL.ORIG_WRITING_CBD_NAME NOT IN ('{DUMMY}')"):
        msg = _raises(RuntimeError, N.live_pull, H, F, login=lambda **kw: conn)
    assert SECRET not in msg and msg == "live pull of hist_raw failed: RuntimeError" and conn.closed and conn.calls == []
    for exc in (RuntimeError(f"bad {SECRET}"), SystemExit(f"credentials file {SECRET} cannot be read")):
        def login(**kw):
            raise exc

        with _stub_f5(f"POL.ORIG_WRITING_CBD_NAME NOT IN ('{DUMMY}')"):
            msg = _raises(RuntimeError, N.live_pull, H, F, login=login)
        assert SECRET not in msg and msg == f"live login failed: {type(exc).__name__}"


def test_notebook_setup_copy_finds_helper_from_kernel_venv_only():
    nb = N.live_notebook(_src())
    code = _text(next(c for c in nb["cells"] if c["id"] == "c014"))
    with tempfile.TemporaryDirectory() as d:
        os.makedirs(os.path.join(d, "tools"))
        open(os.path.join(d, "tools", "notebook_setup.py"), "w").write("def live_pull(h, f):\n    return ('stub', h, f)\n")
        ns = {"os": os, "re": __import__("re")}
        exec(code, ns)
        old = sys.prefix
        try:
            sys.prefix = os.path.join(d, ".venv")
            assert ns["pull_live"](H, F) == ("stub", H, F)
            _raises(AssertionError, ns["pull_live"], "DROP TABLE X", F)  # the notebook's own read-only check still runs first
            sys.prefix = os.path.join(d, "other")  # not a .venv: never fall back to the working directory
            os.makedirs(sys.prefix)
            os.chdir(d)
            assert "relaunch" in _raises(RuntimeError, ns["pull_live"], H, F)
            sys.prefix = os.path.join(d, "nope", ".venv")  # a .venv with no tools beside it
            assert "relaunch" in _raises(RuntimeError, ns["pull_live"], H, F)
        finally:
            sys.prefix = old
            os.chdir(HERE)


def test_notebook_setup_launcher_commands():
    py = os.path.join("x", ".venv", "Scripts", "python.exe")
    k = N.kernel_command(py)
    assert k[:3] == [py, "-m", "ipykernel"] and "--sys-prefix" in k and k[k.index("--name") + 1] == N.KERNEL and "--user" not in k
    with tempfile.TemporaryDirectory() as d:
        nb = os.path.join(d, "a.ipynb")
        open(nb, "w").close()
        cmd = N.lab_command(py, d, nb)
        assert cmd[:3] == [py, "-m", "jupyterlab"] and "--ServerApp.ip=127.0.0.1" in cmd
        assert f"--ServerApp.root_dir={os.path.realpath(d)}" in cmd and cmd[-1] == os.path.realpath(nb)
        assert not any("token" in a.lower() or "password" in a.lower() or "disable_check" in a.lower() or "0.0.0.0" in a for a in cmd)
        other = tempfile.mkdtemp()
        try:
            _raises(RuntimeError, N.lab_command, py, d, os.path.join(other, "a.ipynb"))
        finally:
            os.rmdir(other)
    here = N.check_venv(prefix=os.path.join(N.ROOT, ".venv")) is None
    assert here
    assert ".venv" in _raises(RuntimeError, N.check_venv, prefix=os.path.join(tempfile.gettempdir(), "not-the-venv"))
