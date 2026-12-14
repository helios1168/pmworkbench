"""
test_batch4.py -- `tools/batch4.py` end to end on simulated data, no database.

Checked: the SQL in DuckDB on made-up tables (population, the extra column, numeric conversion, no key), the production runner on test_b4_models.sim4 with
TI = I - IG_EFF (twelve files, five text columns, manifest status / synthetic rows, term 10 apart, nothing row-level), the check classes (fatal data issues stop the
run with a manifest-only zip; a failed core fit is an INCOMPLETE zip; sparse subgroup / exploratory / warning findings never change the status), a zip never
overwritten, and the cross-module seam (one definition of the shared transforms at zero, negative, below the floor, at the floor and missing; bins and fits on one sample).
Run: `uv run --no-project --python <venv python> --with duckdb --with statsmodels --with scipy python tests/run_all.py -k test_batch4`
Fixture (a deterministic synthetic zip, nothing real): `... python tests/test_batch4.py --export <directory outside the repo>`.
"""
from __future__ import annotations

import os
import sys
import tempfile
from decimal import Decimal

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "tools"))
sys.path.insert(0, HERE)
import b4_features as bf  # noqa: E402
import b4_models as b4  # noqa: E402
import batch3  # noqa: E402
import batch4  # noqa: E402
import fit_e  # noqa: E402
import test_b4_models as tm  # noqa: E402
import test_batch3 as tb3  # noqa: E402

T10 = (1234, 123)  # made-up term-10 count and lapses
_cache = {}


def synth_raw(**over):
    """The pull as the producer gets it: sim4's frame plus TSY_AT_TERM_AT_RATE_EFF with TI = I - IG_EFF (non-constant)."""
    raw, _ = tm.sim4()
    raw[batch4.TSY] = raw["POLICY_INITIAL_CREDITING_RATE"] - raw["IG_EFF"]
    for k, v in over.items():
        raw[k] = v
    return raw


def run_to(raw, tmp, **kw):
    log = []
    path, status = batch4.run(raw, T10, out_dir=tmp, log=log.append, **kw)
    return path, status, tb3.read_zip(path), log


def ok_run():
    if "ok" not in _cache:
        with tempfile.TemporaryDirectory() as tmp:
            path, status, z, log = run_to(synth_raw(), tmp, synthetic=True)
            _cache["ok"] = (os.path.basename(path), status, z, log)
    return _cache["ok"]


def manifest_val(z, item, metric):
    return tb3.val(z["manifest.csv"], "MANIFEST", item, "", metric)


def checks(z, cls=None):
    return [r for r in z["manifest.csv"] if r[0] == "RUN_CHECK" and (cls is None or r[1] == cls)]


def test_sql_in_duckdb():
    import duckdb
    con = duckdb.connect()
    con.execute("""CREATE TABLE t5 (POLICY_NUM VARCHAR, IN_FORCE_AT_OOS INT, OOS_BEFORE_2021 INT, SURRENDER_CHARGE_PERIOD INT, OWNER_DATE_OF_BIRTH DATE,
        POLICY_OUT_OF_SURRENDER_DATE DATE, IG_EFF DOUBLE, RG DOUBLE, NG2 DOUBLE, NG2_BAND DOUBLE, OUT_OF_SURRENDER_ACCOUNT_VALUE DOUBLE,
        CMP_SHORT_NAME VARCHAR, Q_NQ_IND VARCHAR, INITIAL_ROW_NULL_CODE INT, DIST_CH VARCHAR, PROD_DESC_SHORT VARCHAR, NM2_MATCH_LEVEL INT,
        NM2_BAND_LEVEL INT, LAPSE_90 INT, EXCHANGE_90 INT, CASH_90 INT, DEATH_90 INT, ANNUIT_90 INT, cohort_test VARCHAR,
        DAYS_TO_FIRST_TERM_AFTER_OOS INT, FIRST_TERMINATION_ON_OR_AFTER_OOS_TRAN_CODE VARCHAR, FIRST_TERMINATION_ON_OR_AFTER_OOS_DIST_CODE VARCHAR,
        TRANSACTION_FEED_DATE DATE, POLICY_INITIAL_CREDITING_RATE DOUBLE, POLICY_RENEWAL_CREDITING_RATE DOUBLE, TSY_1Y_AT_OOS DOUBLE,
        NM2_RATE DOUBLE, NM2_BAND_RATE DOUBLE, NM2_ISSUE_N INT, TSY_AT_TERM_AT_RATE_EFF DECIMAL(9, 4))""")
    for k, (inforce, pre, term) in enumerate([(1, 0, 5), (1, 0, 10), (0, 0, 5), (1, 1, 5)]):
        con.execute("INSERT INTO t5 VALUES (?, ?, ?, ?, '1950-01-01', '2022-03-01', 1, 2, 3, 3.5, 4, 'c', 'Q', 0, 'd', 'p', 1, 1, 1, 0, 1, 0, 0, 'coh', "
                    "12, 'S', '1', '2023-03-01', 3, 5, 2, 4, 3.5, 12, 2.0625)", [f"K{k}", inforce, pre, term])
    sql = batch4.SQL_DATA.replace("SSDB_PROD.LR_STRATEGY.nl_scratch_v5", "t5")
    assert sql != batch4.SQL_DATA and "FROM SSDB_PROD.LR_STRATEGY.nl_scratch_v5" in batch4.SQL_DATA
    cur = con.execute(sql)
    got = pd.DataFrame(cur.fetchall(), columns=[c[0] for c in cur.description])  # Decimal objects, as the warehouse connector returns them
    assert len(got) == 1 and "POLICY_NUM" not in got.columns and not any("KEY" in c.upper() for c in got.columns)  # one in-force, pre-OOS-2021 excluded, term 10 out
    assert isinstance(got[batch4.TSY].iloc[0], Decimal) and set(batch4.RAW_REQUIRED) <= set(got.columns), set(batch4.RAW_REQUIRED) - set(got.columns)
    assert batch3.SQL_DATA.replace("NM2_ISSUE_N\n", "NM2_ISSUE_N, TSY_AT_TERM_AT_RATE_EFF\n", 1) == batch4.SQL_DATA  # batch3's pull plus the one column
    ck = batch4.Checks()
    df = batch4.prepare(got, ck)
    assert df is not None and df[batch4.TSY].iloc[0] == 2.0625 and df[batch4.TSY].dtype == "float64" and got[batch4.TSY].iloc[0] == Decimal("2.0625")  # raw not changed
    n10 = con.execute(fit_e.SQL_TERM10.replace("SSDB_PROD.LR_STRATEGY.nl_scratch_v5", "t5")).fetchone()
    assert tuple(int(x) for x in n10) == (1, 1)  # term 10 is counted by its own query


def test_full_run_writes_twelve_files_and_the_status_rows():
    name, status, z, log = ok_run()
    assert status == "ok" and name.startswith("batch4_synthetic_") and name.endswith(".zip") and "FATAL" not in name and "INCOMPLETE" not in name
    assert set(z) == set(batch4.FILES) and len(batch4.FILES) == 12
    for f, rows in z.items():
        assert rows[0] == fit_e.LAYOUT and all(len(r) == 5 for r in rows), f
        assert len(rows) > 1, f
    assert manifest_val(z, "run", "status") == "ok" and manifest_val(z, "run", "synthetic") == "1" and manifest_val(z, "input", "version") == "nl_scratch_v5"
    assert manifest_val(z, "run", "units") == "16000" and manifest_val(z, "run", "term10_units") == str(T10[0]) and manifest_val(z, "run", "n_fatal_data") == "0"
    assert manifest_val(z, "script_version", "git_short_hash") and manifest_val(z, "run", "version") == batch4.VERSION and manifest_val(z, "run", "models_version") == b4.VERSION
    assert tb3.val(z["support.csv"], "TERM10", "population", "SURRENDER_CHARGE_PERIOD", "n") == str(T10[0])  # term 10 apart, never in a fit
    assert not [r for r in z["support.csv"] if r[0] == "CHECK" and r[1] == "input_missing"]
    assert not checks(z, batch4.FATAL) or all(r[4] == "pass" or r[3] != "result" for r in checks(z, batch4.FATAL))
    assert not [r for r in checks(z, batch4.CORE) if r[4] == "fail"]
    assert [r for r in checks(z, batch4.FATAL) if r[2] == "window_90_vs_pulled|LAPSE_90" and r[3] == "units_differing"][0][4] == "0"
    assert [r for r in log if "features" in r] and any("E10: ok" in r for r in log)  # progress


def test_nothing_row_level_in_the_zip():
    _, _, z, _ = ok_run()
    flat = " ".join(" ".join(r) for rows in z.values() for r in rows)
    assert "POLICY_NUM" not in flat and "coh" not in flat.replace("cohort", "") and "KEY" not in flat.upper().replace("KEYS", "")
    assert not {r[3].lower() for rows in z.values() for r in rows} & {"min", "max", "minimum", "maximum"}
    assert max(len(rows) for rows in z.values()) < 200000  # aggregates, not the 16,000-unit frame multiplied out


def test_both_lanes_agree_on_one_sample_and_one_definition():
    _, _, z, _ = ok_run()
    n_e10 = tb3.val(z["models.csv"], "E10", "fit", "", "n")
    assert tb3.val(z["support.csv"], "CHECK", "units", "", "n") == "16000" and tb3.val(z["diagnostics.csv"], "SUPPORT", "ALL", "", "n") == n_e10
    for k in ("E1_cs", "R1", "I_AV", "I_TERM", "I_SIZE", "R_NOPERIOD", "R_NOPROD", "R_MONTHFE", "R_PRODQTR"):  # the planned same-sample fits share E10's rows
        assert tb3.val(z["models.csv"], k, "fit", "", "n") == n_e10 and tb3.val(z["models.csv"], k, "spec", "", "sample_vs_baseline") == "equal", k


def test_shared_transforms_have_one_definition_at_the_edges():
    """Zero, negative, below the 0.5 pp floor, at the floor and missing inputs: the two modules give the same value (nulls included), no inf, no 0 / 0."""
    n = np.nan
    d = pd.DataFrame({"POLICY_INITIAL_CREDITING_RATE": [0.0, -1.0, 0.25, 0.5, n, 4.0, 2.0, 0.5, 1.0, n],
                      "POLICY_RENEWAL_CREDITING_RATE": [3.0, 3.0, 3.0, 3.0, 3.0, 0.0, n, 0.5, 1.0, 1.0],
                      "NM2_BAND_RATE": [0.0, -2.0, 0.49, 0.5, 1.0, 2.0, 2.0, n, 0.0, n]})
    d["NG2_BAND"] = d["POLICY_RENEWAL_CREDITING_RATE"] - d["NM2_BAND_RATE"]
    d["DROP"] = d["POLICY_RENEWAL_CREDITING_RATE"] - d["POLICY_INITIAL_CREDITING_RATE"]
    d["IG_EFF"], d["RG"], d["LOG_AV"] = 1.0, 1.0, 10.0
    V, _ = bf.evaluate(d.assign(POLICY_INITIAL_CREDITING_RATE=d["POLICY_INITIAL_CREDITING_RATE"]))
    m = b4.derive(d.copy())
    for k in b4.SHARED:
        a, b = V[k].to_numpy(float), m[k].to_numpy(float)
        assert np.array_equal(np.isnan(a), np.isnan(b)) and np.allclose(a[~np.isnan(a)], b[~np.isnan(b)]), k
        assert not np.isinf(a).any() and not np.isinf(b).any(), k
    r, q = m["REL_DROP"].to_numpy(), m["R_OVER_NB"].to_numpy()
    assert np.isnan(r[[0, 1, 2, 4, 6, 9]]).all() and r[3] == 5.0 and r[5] == -1.0 and r[7] == 0.0  # initial rate 0, negative, 0.25, missing: null; the floor itself: a value
    assert np.isnan(q[[0, 1, 2, 6, 7, 8, 9]]).all() and q[3] == 6.0 and q[4] == 3.0 and q[5] == 0.0  # benchmark 0, negative, below the floor, missing: null
    assert np.allclose(m["POS_NGB"] + m["NEG_NGB"], m["NG2_BAND"], equal_nan=True) and (m["NEG_NGB"].dropna() <= 0).all() and (m["POS_NGB"].dropna() >= 0).all()  # signed parts sum


def test_bins_and_fits_use_the_same_sample_for_the_derived_transforms():
    df, _ = tm.frame()
    V, _ = bf.evaluate(df)
    d = b4.derive(df.copy())
    t, feats = tm.built(), bf.build(df)["features.csv"]
    e10 = fit_e.complete_index(d, batch3.E10)
    for fid, model in (("REL_DROP", "X_REL"), ("R_OVER_NB", "X_RATIO"), ("NGB_SQ", "X_QUAD"), ("NGB_HINGE", "X_HINGE"), ("IG_X_NGB", "X_IGxNGB"), ("R_X_NB", "X_RxNB")):
        assert V[fid].notna().equals(d[fid].notna()), fid  # one null pattern in both modules
        n_fit = int(tm.val(t["models.csv"], model, "fit", "", "n"))
        assert n_fit == int(d.loc[e10, fid].notna().sum()), (fid, n_fit)  # the fit keeps exactly the baseline rows the guard leaves
        bins = sum(int(r[4]) for r in feats if r[0] == "BIN" and r[1].startswith(fid + "|") and r[3] == "n")
        assert bins == int(V[fid].notna().sum()), fid  # and the bins hold exactly the units with a value


def test_fatal_data_issues_stop_the_run_with_a_manifest_only_zip():
    cases = {
        "pull_columns": lambda r: r.drop(columns=[batch4.TSY]),
        "tsy_values": lambda r: r.assign(**{batch4.TSY: np.nan}),
        "identity_units_differing": lambda r: r.assign(**{batch4.TSY: r["POLICY_INITIAL_CREDITING_RATE"] + r["IG_EFF"]}),  # orientation flipped
        "identity_units_null_mismatch": lambda r: r.assign(**{batch4.TSY: r[batch4.TSY].where(np.arange(len(r)) % 7 != 0)}),
        "window_90_vs_pulled": lambda r: r.assign(LAPSE_90=np.where(np.arange(len(r)) < 5, 1 - r["LAPSE_90"], r["LAPSE_90"])),
        "term10_out": lambda r: r.assign(SURRENDER_CHARGE_PERIOD=np.where(np.arange(len(r)) < 3, 10, r["SURRENDER_CHARGE_PERIOD"])),
        "pull_rows": lambda r: r.iloc[0:0],
        "prepare": lambda r: r.assign(**{batch4.TSY: "not a number"}),
    }
    base = synth_raw().iloc[:3000].reset_index(drop=True)
    for want, make in cases.items():
        with tempfile.TemporaryDirectory() as tmp:
            raw = make(base.copy())
            path, status, z, _ = run_to(raw, tmp)
            assert status == "fatal" and path.endswith("_FATAL.zip") and set(z) == {"manifest.csv"}, (want, status, list(z))
            assert manifest_val(z, "run", "status") == "fatal" and manifest_val(z, "run", "synthetic") == "0", want
            fails = [r for r in checks(z, batch4.FATAL) if r[3] == "result" and r[4] == "fail"]
            assert any(want in r[2] for r in fails), (want, fails)
            assert os.listdir(tmp) == [os.path.basename(path)]  # no partial file left


def test_a_failed_core_fit_is_an_incomplete_zip_not_a_success():
    raw = synth_raw()
    raw["NG2_BAND"] = 0.5  # a constant gap is the span of the constant: E10 is absorbed
    raw["NM2_BAND_RATE"] = raw["POLICY_RENEWAL_CREDITING_RATE"] - 0.5
    with tempfile.TemporaryDirectory() as tmp:
        path, status, z, _ = run_to(raw, tmp)
        assert status == "incomplete" and path.endswith("_INCOMPLETE.zip") and set(z) == set(batch4.FILES)
        assert manifest_val(z, "run", "status") == "incomplete" and manifest_val(z, "run", "synthetic") == "0"
        core = [r for r in checks(z, batch4.CORE) if r[4] == "fail"]
        assert any(r[2] == "fit_status|E10" for r in core) and int(manifest_val(z, "run", "n_failed_core")) >= 1
        assert tb3.val(z["models.csv"], "E10", "fit", "", "status") == "rate_absorbed"  # the evidence stays in the tables


def tables_for(models):
    """Minimal model tables for the check classification: models = {name: (role, group, status, extra spec / fit rows)}."""
    m = []
    for name, (role, group, status, extra) in models.items():
        m += [(name, "spec", "", "role", role), (name, "spec", "", "group", group), (name, "spec", "", "same_sample_group", "0"), (name, "spec", "", "scenarios", "0"),
              (name, "spec", "", "curves", "0"), (name, "fit", "", "status", status), (name, "fit", "", "n", "100")] + extra
    eff = [("SLOPE", n, "R_alone|ALL", "status", "ok") for n in models]
    return {"models.csv": m, "effects.csv": eff, "scenarios.csv": [], "curves.csv": [], "diagnostics.csv": [("SUPPORT", "ALL", "", "n", "100")]}


def classify(models):
    ck = batch4.Checks()
    batch4.model_checks(tables_for(models), ck)
    return ck


def test_check_classes_keep_sparse_exploratory_and_warnings_apart_from_failures():
    base = {"E10": ("planned", "baseline", "ok", [])}
    ck = classify({**base, "S_TERM=3": ("planned", "subgroup", "skipped_lt_2000", []), "S_AVBAND=6": ("planned", "subgroup", "separation", []),
                   "X_QUAD": ("exploratory", "nonlinear", "not_converged", []), "R1": ("planned", "baseline", "ok", [("R1", "fit", "", "warnings", "RuntimeWarning")])})
    assert ck.status == "ok" and ck.n == {batch4.FATAL: 0, batch4.CORE: 0, batch4.UNSUP: 2, batch4.WARN: 1, batch4.EXPL: 1}, ck.n  # sparse / exploratory never fail the run
    assert not ck.lines
    for bad, cls in ((("planned", "robustness", "error", []), batch4.CORE), (("planned", "baseline", "ok", [("X", "fit", "", "postfit_error", "scenarios.csv: boom")]), batch4.CORE),
                     (("planned", "baseline", "ok", [("X", "fit", "", "sample_mismatch", "subset")]), batch4.CORE)):
        ck = classify({**base, "X": bad})
        assert ck.status == "incomplete" and ck.n[cls] >= 1 and ck.lines, bad
    ck = classify({"X_REL": ("exploratory", "nonlinear", "ok", [("X_REL", "fit", "", "postfit_error", "curves.csv: boom")])})  # no E10 at all
    assert ck.status == "incomplete" and any("models_present" in line for line in ck.lines)
    ck = classify({**base, "X_REL": ("exploratory", "nonlinear", "ok", [("X_REL", "fit", "", "postfit_error", "curves.csv: boom")])})
    assert ck.status == "ok" and ck.n[batch4.EXPL] == 1


def test_same_sample_and_slope_status_are_required_for_planned_fits():
    t = tables_for({"E10": ("planned", "baseline", "ok", []), "I_AV": ("planned", "interaction", "ok", [])})
    t["models.csv"] = [(a, b, c, "same_sample_group", "1") if (a == "I_AV" and d == "same_sample_group") else (a, b, c, d, e) for a, b, c, d, e in t["models.csv"]]
    t["models.csv"] += [("I_AV", "spec", "", "sample_vs_baseline", "subset"), ("I_AV", "spec", "", "n_baseline_rows", "100")]
    ck = batch4.Checks()
    batch4.model_checks(t, ck)
    assert ck.status == "incomplete" and any("same_sample I_AV" in line for line in ck.lines)
    t = tables_for({"E10": ("planned", "baseline", "ok", [])})
    t["effects.csv"] = [("SLOPE", "E10", "R_alone|ALL", "status", "no_valid_se")]
    ck = batch4.Checks()
    batch4.model_checks(t, ck)
    assert ck.status == "incomplete" and any("slope_status E10" in line for line in ck.lines)


def test_drift_between_the_two_modules_is_fatal():
    df = tm.frame()[0].assign(**{batch4.TSY: lambda x: x["POLICY_INITIAL_CREDITING_RATE"] - x["IG_EFF"]})
    feats = bf.build(df)
    good = batch4.Checks()
    batch4.feature_checks(df, feats, good)
    assert good.status == "ok", good.lines
    real = b4.derive

    def drifted(d):
        d = real(d)
        d["NEG_NGB"] = d["NEG_NGB"].abs()  # the unsigned definition: parts no longer sum to NG2_BAND
        return d
    b4.derive = drifted
    try:
        ck = batch4.Checks()
        batch4.feature_checks(df, feats, ck)
    finally:
        b4.derive = real
    assert ck.status == "fatal" and any("shared_transform_drift NEG_NGB" in line for line in ck.lines), ck.lines


def test_an_existing_zip_is_never_overwritten_and_no_partial_is_left():
    with tempfile.TemporaryDirectory() as tmp:
        p = os.path.join(tmp, "batch4_x.zip")
        batch4.write(p, {"manifest.csv": [("MANIFEST", "run", "", "status", "ok")]})
        before = open(p, "rb").read()
        try:
            batch4.write(p, {"manifest.csv": [("MANIFEST", "run", "", "status", "other")]})
        except FileExistsError as e:
            assert os.path.abspath(p) in str(e)
        else:
            raise AssertionError("overwrote an existing zip")
        assert open(p, "rb").read() == before and os.listdir(tmp) == ["batch4_x.zip"]


SENTINEL = "SYNTHETIC_EXAMPLE_BAD_RATE"


def zip_text(path):
    """Every byte of the returned archive as text: all members, manifest included."""
    import zipfile
    with zipfile.ZipFile(path) as z:
        return "\n".join(z.read(n).decode("utf-8") for n in z.namelist())


def no_repeated_keys(z, *files):
    for f in files:
        keys = [tuple(r[:4]) for r in z[f][1:]]
        assert len(keys) == len(set(keys)), (f, [k for k in keys if keys.count(k) > 1][:3])


class patched:
    """Replace module attributes for the length of a with-block."""

    def __init__(self, *items):
        self.items = items

    def __enter__(self):
        self.old = [(m, k, getattr(m, k)) for m, k, _ in self.items]
        for m, k, v in self.items:
            setattr(m, k, v)

    def __exit__(self, *a):
        for m, k, v in self.old:
            setattr(m, k, v)


def boom(*a, **k):
    raise ValueError(f"could not convert string to float: '{SENTINEL}'")


def test_no_exception_text_or_raw_input_reaches_the_archive():
    """A raw string in the pull, and exceptions raised inside every stage, leave only classes, statuses and counts in any member of the zip."""
    base = synth_raw().iloc[:3000].reset_index(drop=True)
    # 1. the raw value that makes the conversion fail (object column, one bad string)
    raw = base.copy()
    raw[batch4.TSY] = (raw["POLICY_INITIAL_CREDITING_RATE"] - raw["IG_EFF"]).astype(object)
    raw.loc[0, batch4.TSY] = SENTINEL
    with tempfile.TemporaryDirectory() as tmp:
        path, status, z, log = run_to(raw, tmp)
        assert status == "fatal" and set(z) == {"manifest.csv"} and SENTINEL not in zip_text(path) and not [x for x in log if SENTINEL in x]
        assert [r for r in checks(z, batch4.FATAL) if r[2] == "prepare|all" and r[3] == "detail"][0][4] == "ValueError"  # the class stays
    # 2. an unexpected exception in either module
    for mod, name in ((bf, "build"), (b4, "build")):
        with tempfile.TemporaryDirectory() as tmp, patched((mod, name, boom)):
            path, status, z, log = run_to(base.copy(), tmp)
            assert status == "fatal" and SENTINEL not in zip_text(path) and not [x for x in log if SENTINEL in x]
            want = "b4_features" if mod is bf else "b4_models"
            assert [r for r in checks(z, batch4.FATAL) if r[2] == f"build_error|{want}" and r[3] == "detail"][0][4] == "ValueError"
    # 3. a failed fit whose exception text carries the raw string (E10 errors: the zip is INCOMPLETE and says so)
    real_fit = fit_e.fit_one

    def failing_fit(d, name, spec, store=None):
        if name != "E10":
            return real_fit(d, name, spec, store)
        return [], [("E10", "fit", "", "status", "error"), ("E10", "fit", "", "error", SENTINEL), ("E10", "fit", "", "cohort_se_error", SENTINEL)], []
    with tempfile.TemporaryDirectory() as tmp, patched((fit_e, "fit_one", failing_fit)):
        path, status, z, log = run_to(synth_raw(), tmp)
        assert status == "incomplete" and path.endswith("_INCOMPLETE.zip") and SENTINEL not in zip_text(path) and not [x for x in log if SENTINEL in x]
        assert tb3.val(z["models.csv"], "E10", "fit", "", "status") == "error" and tb3.val(z["models.csv"], "E10", "fit", "", "error") == "redacted"
        assert tb3.val(z["models.csv"], "E10", "fit", "", "cohort_se_error") == "redacted"
        assert any(r[2] == "fit_status|E10" and r[4] == "fail" for r in checks(z, batch4.CORE))
    # 4. post-fit steps that raise: one row per model (two failing steps on the same model), class and file only, never "ok"
    with tempfile.TemporaryDirectory() as tmp, patched((b4, "scenarios", boom), (b4, "curves", boom)):
        path, status, z, log = run_to(synth_raw(), tmp)
        assert status == "incomplete" and SENTINEL not in zip_text(path) and not [x for x in log if SENTINEL in x]
        post = [r for r in z["models.csv"] if r[3] == "postfit_error"]
        assert post and all(r[4] and set(r[4].replace("; ", ";").split(";")) <= {"scenarios.csv: ValueError", "curves.csv: ValueError"} for r in post), post
        assert any(r[0] == "E10" and r[4].startswith("scenarios.csv: ValueError") for r in post)
        no_repeated_keys(z, "models.csv", "manifest.csv")
        assert any(r[2] == "postfit_error|E10" and r[4] == "fail" for r in checks(z, batch4.CORE))
    # 5. a terms table that raises
    with tempfile.TemporaryDirectory() as tmp, patched((b4, "terms_rows", boom)):
        path, status, z, log = run_to(synth_raw(), tmp)
        assert status == "incomplete" and SENTINEL not in zip_text(path) and tb3.val(z["models.csv"], "E10", "fit", "", "terms_error") == "ValueError"
        no_repeated_keys(z, "models.csv", "manifest.csv")


def export(out_dir):
    """The deterministic synthetic fixture through the production runner (no database): one zip, MANIFEST,run,,synthetic,1."""
    out_dir = os.path.abspath(out_dir)
    if os.path.commonpath([out_dir, os.path.abspath(os.path.join(HERE, ".."))]) == os.path.abspath(os.path.join(HERE, "..")):
        raise SystemExit(f"--export needs a directory outside the repository, not {out_dir}")
    path, status = batch4.run(synth_raw(), T10, out_dir=out_dir, synthetic=True)
    print(path)
    print("status:", status)
    return 0 if status == "ok" else 1


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--export":
        sys.exit(export(sys.argv[2]))
    raise SystemExit("usage: python tests/test_batch4.py --export <directory outside the repo>   (tests: tests/run_all.py -k test_batch4)")
