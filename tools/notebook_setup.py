"""Live JupyterLab for notebooks/renewal_analysis.ipynb: one command, then Run All.

    .\\tools\\dev\\setup_venv.ps1 -Notebook        (installs the pins, then runs this file with the .venv's python)

What it does, in order, and nothing else (no database call, no credentials read):
  1. refuses to run outside the repo's own .venv;
  2. registers a kernel for that venv only (`ipykernel install --sys-prefix`, unique name KERNEL): nothing global changes;
  3. writes a NEW working copy of the tracked notebook to data/safe/notebooks/ (gitignored, never overwritten) with three cells switched to
     live mode (settings, the pull functions, load_inputs) and a banner on top; every other cell, and both SQL strings, are copied unchanged;
  4. starts JupyterLab (loopback, normal token login, root = data/safe/notebooks only) on that copy.
Earlier copies stay in that folder: open them from the JupyterLab file browser. Rerun the command for a fresh copy.

At Run All the copy calls `live_pull` here: login = tools/run_sql.py `login` (credentials file named in data/safe/credentials_path.txt, else
[default]), one connection with qmark binding for both queries, closed on success or failure. The one bound value is the single writer exclusion
of f5_inputs.WRITER_PREDICATE, parsed strictly (anything else stops the run before any connection). Nothing secret is put in the kernelspec,
the environment, argv or the notebook; errors name only an exception type.
"""
from __future__ import annotations

import contextlib
import datetime
import importlib.util
import json
import os
import re
import subprocess
import sys

TOOLS = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.normpath(os.path.join(TOOLS, ".."))
SRC = os.path.join(ROOT, "notebooks", "renewal_analysis.ipynb")
LIVE_DIR = os.path.join(ROOT, "data", "safe", "notebooks")
KERNEL = "pmworkbench-renewal-live"
KERNEL_TITLE = "pmworkbench .venv (live)"
WRITER_RE = re.compile(r"POL\.ORIG_WRITING_CBD_NAME NOT IN \('([^'\\;?]+)'\)")  # exactly one quoted value


class SourceError(RuntimeError):
    """The tracked notebook or the predicate is not what this tool was written for: stop, never guess."""


def parse_writer(predicate):
    """The single excluded value of `POL.ORIG_WRITING_CBD_NAME NOT IN ('<value>')`; anything else (list, empty, other column) fails closed."""
    m = WRITER_RE.fullmatch(predicate) if isinstance(predicate, str) else None
    if not m or not m.group(1).strip():
        raise SourceError("f5_inputs.WRITER_PREDICATE is not a single-value writer exclusion; live mode stops before any connection")
    return m.group(1)


def writer_value():
    """The value bound to the forecast query, read from f5_inputs.WRITER_PREDICATE (the checked-in sql/17_master_v5.sql line)."""
    sys.path.insert(0, TOOLS)
    try:
        import f5_inputs
    finally:
        sys.path.remove(TOOLS)
    return parse_writer(f5_inputs.WRITER_PREDICATE)


# ---------------------------------------------------------------- the live copy

def _lines(text):
    return text.splitlines(keepends=True)


def _cell(nb, cid):
    hits = [c for c in nb["cells"] if c.get("id") == cid]
    if len(hits) != 1 or hits[0].get("cell_type") != "code":
        raise SourceError(f"tracked notebook: expected exactly one code cell {cid}, found {len(hits)}")
    return hits[0]


def _set(cell, text):
    cell["source"] = _lines(text)


def _one_line(text, prefix, new):
    """text with the single line starting with prefix replaced by new (None = removed)."""
    ls = _lines(text)
    idx = [i for i, l in enumerate(ls) if l.startswith(prefix)]
    if len(idx) != 1:
        raise SourceError(f"tracked notebook: expected exactly one line starting {prefix!r}, found {len(idx)}")
    ls[idx[0]:idx[0] + 1] = [] if new is None else [new + "\n"]
    return "".join(ls)


BANNER = """# LIVE COPY: this notebook reads the database

Made by `tools/notebook_setup.py` from the tracked `notebooks/renewal_analysis.ipynb`. It sits in `data/safe/notebooks/` (gitignored): **never commit, copy out or share it**; once run, it holds output tables and plots.

- **Run All** pulls the two frames read-only through the workbench login (`tools/run_sql.py`: the credentials file named in `data/safe/credentials_path.txt`, else `[default]`). A browser sign-in may open. There is no synthetic fallback: a problem stops the run with a short message.
- Only three cells differ from the tracked notebook: **Settings** (`INPUT_MODE`), the **live pull** cell and `load_inputs`. The instructions below about setting `INPUT_MODE`, a connection name or an environment variable do not apply here.
- Re-running `.\\tools\\dev\\setup_venv.ps1 -Notebook` makes a new copy and never touches this one. Earlier copies are in this folder: open them from the JupyterLab file browser.
"""

SETTINGS_NOTE = ("# live copy: login = tools/run_sql.py login (credentials_path.txt, else [default]); "
                 "the writer exclusion comes from tools/f5_inputs.py. Nothing to set here.")

PULL_LIVE = '''import importlib.util
import sys


def _live_helper():
    """The repo's trusted tools/notebook_setup.py, found from this kernel's own venv (<repo>/.venv), never from the working directory."""
    venv = os.path.normpath(sys.prefix)
    path = os.path.join(os.path.dirname(venv), "tools", "notebook_setup.py")
    if os.path.basename(venv) != ".venv" or not os.path.isfile(path):
        raise RuntimeError("this live copy must run on the repo's .venv kernel (no tools/notebook_setup.py beside the kernel's venv); relaunch with .\\\\tools\\\\dev\\\\setup_venv.ps1 -Notebook")
    spec = importlib.util.spec_from_file_location("notebook_setup", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def pull_live(hist_sql, fc_sql):
    """Both read-only queries on ONE connection (workbench login, qmark binding; the single writer-exclusion value is bound to the forecast query), closed afterwards. Logs counts only."""
    assert_read_only(hist_sql)
    assert_read_only(fc_sql)
    return _live_helper().live_pull(hist_sql, fc_sql)
'''

LOAD_LIVE = '''def load_inputs():
    """THE input source in this live copy. Returns (hist_raw, fc_raw)."""
    return pull_live(BATCH4_SQL_DATA, F5_INPUTS_SQL_DATA)
'''

OLD_LOAD = '''def load_inputs():
    """THE input switch. Returns (hist_raw, fc_raw)."""
    if INPUT_MODE == "synthetic":
        return make_synthetic(SEED, SYNTH_POLICIES_PER_MONTH, SYNTH_FEED_DATE)
    writer = writer_exclusion()           # live mode only: checked before any query is sent
    return pull(BATCH4_SQL_DATA, "hist_raw"), pull(F5_INPUTS_SQL_DATA, "fc_raw", (writer,))
'''


def live_notebook(nb):
    """A live-mode deep copy of the tracked notebook dict nb. Strict: any cell that is not as expected raises SourceError."""
    nb = json.loads(json.dumps(nb))
    if not isinstance(nb.get("cells"), list) or nb.get("nbformat") != 4:
        raise SourceError("tracked notebook: not an nbformat 4 notebook")
    for c in nb["cells"]:
        if c.get("cell_type") == "code" and c.get("outputs"):
            raise SourceError("tracked notebook has saved outputs; it must stay clean")
    sql = [''.join(_cell(nb, cid)["source"]) for cid in ("c012", "c013")]
    if not sql[0].startswith("# The historical frame") or sql[1].count("<> ?") != 1:
        raise SourceError("tracked notebook: the two query cells are not as expected")
    # cell c002: settings
    c = _cell(nb, "c002")
    t = ''.join(c["source"])
    t = _one_line(t, "INPUT_MODE = ", 'INPUT_MODE = "snowflake"           # LIVE COPY: read-only pull through the workbench login; no synthetic fallback')
    t = _one_line(t, "SNOWFLAKE_CONNECTION_NAME = ", SETTINGS_NOTE)
    t = _one_line(t, "EXCLUDED_WRITER_ENV = ", None)
    _set(c, t)
    # cell c014: keep assert_read_only, swap the env / named-connection pull for the shared-login one
    c = _cell(nb, "c014")
    t = ''.join(c["source"])
    head, sep, tail = t.partition("def writer_exclusion():")
    if not sep or "def assert_read_only(sql):" not in head or "def pull(sql, label, params=())" not in tail or "connection_name=SNOWFLAKE_CONNECTION_NAME" not in tail:
        raise SourceError("tracked notebook: the live-pull cell is not as expected")
    _set(c, head.replace("(only called when INPUT_MODE == \"snowflake\")", "(live copy)") + PULL_LIVE)
    # cell c017: load_inputs, then the unchanged display line
    c = _cell(nb, "c017")
    t = ''.join(c["source"])
    if t.count(OLD_LOAD) != 1:
        raise SourceError("tracked notebook: load_inputs is not as expected")
    _set(c, t.replace(OLD_LOAD, LOAD_LIVE))
    nb["cells"].insert(0, {"cell_type": "markdown", "id": "live-banner", "metadata": {}, "source": _lines(BANNER)})
    nb["metadata"]["kernelspec"] = {"display_name": KERNEL_TITLE, "language": "python", "name": KERNEL}
    nb["metadata"]["pmworkbench_mode"] = "live"
    return nb


def new_copy(src=SRC, out_dir=LIVE_DIR, now=None):
    """Write the live copy to a NEW file in out_dir (exclusive create: an existing or open copy is never touched). Returns its path."""
    try:
        with open(src, encoding="utf-8") as f:
            nb = live_notebook(json.load(f))
    except (OSError, ValueError) as e:  # JSON errors can quote content: type and path only
        raise SourceError(f"cannot read the tracked notebook {src}: {type(e).__name__}") from None
    os.makedirs(out_dir, exist_ok=True)
    stamp = (now or datetime.datetime.now()).strftime("%Y%m%d_%H%M%S")
    for i in range(1000):
        path = os.path.join(out_dir, f"renewal_analysis_live_{stamp}{f'_{i}' if i else ''}.ipynb")
        try:
            f = open(path, "x", encoding="utf-8")
        except FileExistsError:
            continue
        with f:
            json.dump(nb, f, indent=1, ensure_ascii=False)
            f.write("\n")
        return path
    raise RuntimeError(f"no free file name in {out_dir}")


# ---------------------------------------------------------------- the live pull (called by the copy at Run All)

def _read_only(sql):
    body = "\n".join(l for l in sql.splitlines() if not l.strip().startswith("--"))
    if not body.strip() or body.lstrip().split(None, 1)[0].upper() not in ("SELECT", "WITH") or ";" in body:
        raise ValueError("live pull: not a single SELECT / WITH statement")


def _why(e):
    """Exception type (and the connector's numeric error code) only: messages can quote SQL, account or user names."""
    code = getattr(e, "errno", None)
    return type(e).__name__ + (f" errno {code}" if isinstance(code, int) else "")


def _default_login():
    spec = importlib.util.spec_from_file_location("run_sql", os.path.join(TOOLS, "run_sql.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.login


def live_pull(hist_sql, fc_sql, login=None):
    """(hist_raw, fc_raw) DataFrames. Checks first (read-only statements, one `?` bound in the forecast query, the writer value), then one login
    (`login(paramstyle="qmark")`, default tools/run_sql.py login) shared by both queries and closed on success or failure."""
    import pandas as pd
    jobs = [(hist_sql, "hist_raw", ()), (fc_sql, "fc_raw", None)]
    for sql, _, _ in jobs:
        _read_only(sql)
    if hist_sql.count("?") != 0 or fc_sql.count("?") != 1:
        raise ValueError("live pull: expected no ? in the historical query and exactly one in the forecast query")
    jobs[1] = (fc_sql, "fc_raw", (writer_value(),))  # before any connection
    try:
        conn = (login or _default_login())(paramstyle="qmark")
    except (Exception, SystemExit) as e:  # run_sql.login may sys.exit("<message naming a file>"): type only, never the message
        raise RuntimeError(f"live login failed: {_why(e)}") from None
    try:
        out = []
        for sql, label, params in jobs:
            cur = None
            try:
                cur = conn.cursor()
                cur.execute(sql, list(params)) if params else cur.execute(sql)
                df = pd.DataFrame(cur.fetchall(), columns=[c[0] for c in cur.description])
            except Exception as e:
                raise RuntimeError(f"live pull of {label} failed: {_why(e)}") from None
            finally:
                if cur is not None:
                    with contextlib.suppress(Exception):
                        cur.close()
            print(f"{label}: {len(df):,} rows x {df.shape[1]} columns pulled")
            out.append(df)
        return tuple(out)
    finally:
        with contextlib.suppress(Exception):
            conn.close()


# ---------------------------------------------------------------- launcher (what setup_venv.ps1 -Notebook runs)

def check_venv(prefix=None, root=ROOT):
    """Refuse any python but the repo's .venv (the kernel and Lab must be that venv)."""
    prefix = os.path.normcase(os.path.realpath(prefix or sys.prefix))
    want = os.path.normcase(os.path.realpath(os.path.join(root, ".venv")))
    if prefix != want:
        raise RuntimeError(f"run this with the repo's .venv python ({want}), not {prefix}: use .\\tools\\dev\\setup_venv.ps1 -Notebook")


def kernel_command(py):
    return [py, "-m", "ipykernel", "install", "--sys-prefix", "--name", KERNEL, "--display-name", KERNEL_TITLE]


def lab_command(py, root_dir, notebook):
    """JupyterLab on loopback with the normal token login, rooted at root_dir only, opening notebook (absolute, inside root_dir)."""
    nb, rd = os.path.realpath(notebook), os.path.realpath(root_dir)
    if os.path.commonpath([nb, rd]) != rd:
        raise RuntimeError("the notebook is outside the Jupyter root")
    return [py, "-m", "jupyterlab", "--ServerApp.ip=127.0.0.1", f"--ServerApp.root_dir={rd}", nb]


def main(py=None, run=subprocess.call):
    py = py or sys.executable
    check_venv()
    for mod in ("jupyterlab", "ipykernel"):
        if importlib.util.find_spec(mod) is None:
            raise RuntimeError(f"{mod} is not installed in this venv: run .\\tools\\dev\\setup_venv.ps1 -Notebook")
    if run(kernel_command(py)) != 0:
        raise RuntimeError("ipykernel install failed (see its output above)")
    path = new_copy()
    print(f"live copy: {path}")
    print(f"kernel: {KERNEL} ({os.path.join(ROOT, '.venv')}); Jupyter root: {LIVE_DIR}")
    print("JupyterLab opens in your browser (token login on 127.0.0.1). Run All in the notebook; Ctrl+C here stops it.")
    try:
        return run(lab_command(py, LIVE_DIR, path), cwd=LIVE_DIR)
    except KeyboardInterrupt:
        return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (RuntimeError, ValueError) as e:  # SourceError is a RuntimeError
        print(f"ERROR: {e}")
        sys.exit(1)
