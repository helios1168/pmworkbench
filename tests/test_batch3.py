"""
test_batch3.py -- `tools/batch3.py` on simulated data, no database.

The frame is test_fit_e's simulation plus the batch's extra columns (termination code and day, distribution code, dates over two OOS years,
rates, channel codes). The pull's SQL runs on a made-up table in DuckDB (names swapped). Checked: window eligibility and flags (and window 90
equal to the pulled LAPSE_90), the joint gate (one small cell suppresses the whole table), translation sign and that shift 0 gives 0, the D1 Wald
test, the heterogeneity skip rule (counted on E10's complete-case rows), a one-month subset recorded as an error, the 3-significant-figure rounding of
every AV sum (suppression, unit), the null NG2_BAND bucket of C9, the exchange / cash definitions of sql/11, frozen common rows of fit / twin pairs, R4 on
cohort x OOS-month cells, the E1 twins on the same rows, variance-weighted cluster covariance against statsmodels, R4, the zip's four
files, and that no metric is a minimum or maximum.
Run: `uv run --no-project --python <venv python> --with duckdb --with statsmodels --with scipy python tests/run_all.py`.
"""
from __future__ import annotations

import csv
import io
import os
import sys
import tempfile
import zipfile

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "tools"))
sys.path.insert(0, HERE)
import batch3  # noqa: E402
import fit_e  # noqa: E402
import test_fit_e as tf  # noqa: E402

_cache = {}


def sim3(n=12000, seed=21):
    rng = np.random.default_rng(seed)
    raw, _ = tf.sim(n, seed)
    late = np.arange(n) % 2 == 1  # half the units in OOS year 2023
    raw.loc[late, "OOS_QUARTER"] = raw.loc[late, "OOS_QUARTER"].str.replace("2022", "2023")
    raw.loc[late, "OOS_MONTH"] = raw.loc[late, "OOS_MONTH"].str.replace("2022", "2023")
    raw["POLICY_OUT_OF_SURRENDER_DATE"] = pd.to_datetime(raw["OOS_MONTH"] + "15", format="%Y%m%d")
    raw["TRANSACTION_FEED_DATE"] = pd.Timestamp("2024-06-01")
    lap, exch = raw["LAPSE_90"].to_numpy() == 1, raw["EXCHANGE_90"].to_numpy() == 1
    late_lapse = ~lap & (rng.random(n) < 0.06)
    tc = np.where(lap | late_lapse, "S", None).astype(object)
    tc[raw["DEATH_90"].to_numpy() == 1] = "D"
    raw["FIRST_TERMINATION_ON_OR_AFTER_OOS_TRAN_CODE"] = tc
    raw["FIRST_TERMINATION_ON_OR_AFTER_OOS_DIST_CODE"] = np.where(exch, "6", np.where(tc == "S", "1", None))
    days = np.where(lap, rng.integers(0, 91, n), np.where(late_lapse, rng.integers(91, 400, n), np.nan))
    days[tc == "D"] = 10
    raw["DAYS_TO_FIRST_TERM_AFTER_OOS"] = days
    raw["DIST_CH"] = rng.choice(["EDJ", "FI", "XX", None], n)
    raw["COHORT"] = rng.choice([f"coh{i}" for i in range(40)], n)
    raw["POLICY_INITIAL_CREDITING_RATE"] = raw["IG_EFF"]
    raw["POLICY_RENEWAL_CREDITING_RATE"] = raw["IG_EFF"] + raw["RG"]
    raw["TSY_1Y_AT_OOS"] = 2 + rng.normal(0, 0.3, n)
    raw["NM2_BAND_RATE"] = raw["POLICY_RENEWAL_CREDITING_RATE"] - raw["NG2_BAND"]
    raw["NM2_RATE"] = raw["RG"]
    raw["NM2_ISSUE_N"] = rng.integers(1, 30, n)
    return raw


def sim_cached():
    if "raw" not in _cache:
        _cache["raw"] = sim3()
    return _cache["raw"]


def read_zip(path):
    with zipfile.ZipFile(path) as z:
        return {n: list(csv.reader(io.StringIO(z.read(n).decode("utf-8")))) for n in z.namelist()}


def run_cached():
    if "run" not in _cache:
        with tempfile.TemporaryDirectory() as tmp:
            path = batch3.run(sim_cached(), out_dir=tmp, ndraw=100)
            assert os.path.isabs(path) and os.path.basename(path).startswith("batch3_") and path.endswith(".zip")
            _cache["run"] = read_zip(path)
    return _cache["run"]


def val(rows, section, item, col, metric):
    got = [r[4] for r in rows if r[0] == section and r[1] == item and r[2] == col and r[3] == metric]
    assert len(got) == 1, (section, item, col, metric, got)
    return got[0]


def test_sql_in_duckdb():
    import duckdb
    con = duckdb.connect()
    con.execute("""CREATE TABLE t5 (POLICY_NUM VARCHAR, IN_FORCE_AT_OOS INT, OOS_BEFORE_2021 INT, SURRENDER_CHARGE_PERIOD INT, OWNER_DATE_OF_BIRTH DATE,
        POLICY_OUT_OF_SURRENDER_DATE DATE, IG_EFF DOUBLE, RG DOUBLE, NG2 DOUBLE, NG2_BAND DOUBLE, OUT_OF_SURRENDER_ACCOUNT_VALUE DOUBLE,
        CMP_SHORT_NAME VARCHAR, Q_NQ_IND VARCHAR, INITIAL_ROW_NULL_CODE INT, DIST_CH VARCHAR, PROD_DESC_SHORT VARCHAR, NM2_MATCH_LEVEL INT,
        NM2_BAND_LEVEL INT, LAPSE_90 INT, EXCHANGE_90 INT, CASH_90 INT, DEATH_90 INT, ANNUIT_90 INT, cohort_test VARCHAR,
        DAYS_TO_FIRST_TERM_AFTER_OOS INT, FIRST_TERMINATION_ON_OR_AFTER_OOS_TRAN_CODE VARCHAR, FIRST_TERMINATION_ON_OR_AFTER_OOS_DIST_CODE VARCHAR,
        TRANSACTION_FEED_DATE DATE, POLICY_INITIAL_CREDITING_RATE DOUBLE, POLICY_RENEWAL_CREDITING_RATE DOUBLE, TSY_1Y_AT_OOS DOUBLE,
        NM2_RATE DOUBLE, NM2_BAND_RATE DOUBLE, NM2_ISSUE_N INT)""")
    for k, (inforce, pre, term) in enumerate([(1, 0, 5), (1, 0, 10), (0, 0, 5), (1, 1, 5)]):
        con.execute("INSERT INTO t5 VALUES (?, ?, ?, ?, '1950-01-01', '2022-03-01', 1, 2, 3, 3.5, 4, 'c', 'Q', 0, 'd', 'p', 1, 1, 1, 0, 1, 0, 0, 'coh', "
                    "12, 'S', '1', '2023-03-01', 3, 5, 2, 4, 3.5, 12)", [f"K{k}", inforce, pre, term])
    got = con.execute(batch3.SQL_DATA.replace("SSDB_PROD.LR_STRATEGY.nl_scratch_v5", "t5")).fetchdf()
    assert len(got) == 1 and "POLICY_NUM" not in got.columns and not any("KEY" in c.upper() for c in got.columns)
    need = {"DAYS_TO_FIRST_TERM_AFTER_OOS", batch3.TC, batch3.DC, "TRANSACTION_FEED_DATE", "POLICY_INITIAL_CREDITING_RATE", "POLICY_RENEWAL_CREDITING_RATE",
            "TSY_1Y_AT_OOS", "NM2_RATE", "NM2_BAND_RATE", "NM2_MATCH_LEVEL", "NM2_BAND_LEVEL", "NM2_ISSUE_N", "NG2", "NG2_BAND", "COHORT",
            "OUT_OF_SURRENDER_ACCOUNT_VALUE", "EXCHANGE_90", "CASH_90", "AGEBAND", "OOS_QUARTER", "OOS_MONTH"}
    assert need <= set(got.columns), need - set(got.columns)
    df = batch3.prepare(got)
    assert df["NMS_BAND"].iloc[0] == 1.5 and df["DROP"].iloc[0] == 2 and df["CHANNEL3"].iloc[0] == "other" and df["OOS_YEAR"].iloc[0] == "2022"
    assert df["W_LAPSE_90"].iloc[0] == 1 and df["W_LAPSE_30"].iloc[0] == 1 and df["W_LAPSE_365"].iloc[0] == 1  # the feed date is exactly 365 days after OOS: eligible
    assert np.isnan(batch3.window_flags(df.assign(TRANSACTION_FEED_DATE=pd.Timestamp("2023-02-28")), 365)[0]).all()


def test_window_flags_and_eligibility():
    base = dict(POLICY_OUT_OF_SURRENDER_DATE=pd.Timestamp("2022-01-01"), TRANSACTION_FEED_DATE=pd.Timestamp("2022-07-01"))  # 181 days of room
    rows = [("S", "6", 20), ("S", "1", 31), ("R", "6", 31), ("R", None, 200), ("D", None, 5), ("S", "1", -1), (None, None, np.nan), ("S", None, 90), ("S", "1", 91)]
    df = pd.DataFrame([{**base, batch3.TC: t, batch3.DC: c, "DAYS_TO_FIRST_TERM_AFTER_OOS": d} for t, c, d in rows])
    l30, x30, c30, ok30 = batch3.window_flags(df, 30)
    assert l30.tolist() == [1, 0, 0, 0, 0, 0, 0, 0, 0] and x30.tolist() == [1, 0, 0, 0, 0, 0, 0, 0, 0] and c30.tolist() == [0] * 9
    l90, x90, c90, _ = batch3.window_flags(df, 90)
    assert l90.tolist() == [1, 1, 1, 0, 0, 0, 0, 1, 0] and x90.tolist() == [1, 0, 0, 0, 0, 0, 0, 0, 0] and c90.tolist() == [0, 1, 0, 0, 0, 0, 0, 1, 0]  # R with 6: a lapse, neither exchange nor cash (sql/11)
    l180, _, c180, ok = batch3.window_flags(df, 180)  # 181 days of room: eligible
    assert ok.all() and l180.tolist() == [1, 1, 1, 0, 0, 0, 0, 1, 1] and c180.tolist() == [0, 1, 0, 0, 0, 0, 0, 1, 1]
    l365, x365, c365, ok365 = batch3.window_flags(df, 365)  # not eligible: nan, never 0
    assert not ok365.any() and np.isnan(l365).all() and np.isnan(x365).all() and np.isnan(c365).all()
    df["TRANSACTION_FEED_DATE"] = pd.Timestamp("2022-06-30")  # 180 days: 180 eligible; 181 not
    assert batch3.window_flags(df, 180)[3].all() and not batch3.window_flags(df.assign(TRANSACTION_FEED_DATE=pd.Timestamp("2022-06-29")), 180)[3].any()


def test_window_90_equals_pulled_lapse():
    df = batch3.prepare(sim_cached())
    for pulled, mine in (("LAPSE_90", "W_LAPSE_90"), ("EXCHANGE_90", "W_EXCH_90"), ("CASH_90", "W_CASH_90")):
        assert (df[pulled] == df[mine]).all(), pulled
    assert df["W_LAPSE_365"].notna().sum() < df["W_LAPSE_180"].notna().sum() < len(df) == df["W_LAPSE_90"].notna().sum()
    assert df["LAPSE_180"].equals(df["W_LAPSE_180"])
    assert run_cached()["metrics.csv"] and val(run_cached()["metrics.csv"][1:], "CHECK", "window_90_vs_pulled", "LAPSE_90", "units_differing") == "0"


def test_joint_gate_one_small_cell_suppresses_the_table():
    ok = [("a", "x", 50, {"rate": "0.1", "av_total": "5.00"}), ("b", "x", 10, {"rate": "0.2"}), ("c", "x", 0, {"rate": "nan"})]
    rows = batch3.table("T", ok)
    assert {r[3] for r in rows} == {"n", "rate", "av_total"} and not [r for r in rows if r[1] == "gate"]  # n = 0: an empty cell, not a disclosure
    rows = batch3.table("T", ok[:2] + [("d", "x", 9, {"rate": "0.3"})])
    assert {r[3] for r in rows} == {"n", "suppressed_small_cell"} and [r[4] for r in rows if r[3] == "n"] == ["50", "10", "9"], rows
    # the same through a real table builder: one thin year suppresses all of B_WINDOWS
    df = batch3.prepare(sim_cached())
    thin = pd.concat([df, df.iloc[:5].assign(OOS_YEAR="2019")], ignore_index=True)
    assert {r[3] for r in batch3.table("B_WINDOWS", batch3.windows_cells(thin))} == {"n", "suppressed_small_cell"}
    full = batch3.table("B_WINDOWS", batch3.windows_cells(df))
    assert {"lapse_rate", "exchange_rate", "cash_rate", "av_weighted_lapse_rate", "av_total", "lapsed_av_total"} <= {r[3] for r in full}


def fits():
    if "fits" not in _cache:
        df = batch3.prepare(sim_cached())
        store, ms = {}, batch3.all_models()
        for k in ("E1", "E10"):
            fit_e.fit_one(df, k, ms[k], store)
        _cache["fits"] = (df, store)
    return _cache["fits"]


def test_translation_sign_zero_and_cost():
    _, store = fits()
    for k in ("E1", "E10"):
        cells = batch3.translate(store[k], k, shifts=(0.0, 0.25, 0.5), ndraw=100)
        by = {(c[0], c[1]): c for c in cells}
        assert {c[0].split("|")[1] for c in cells} == {"ALL", "2022", "2023"}
        z = by[(f"{k}|ALL", "shift_0bp")][3]
        assert float(z["delta_lapse"]) == 0 and float(z["delta_lapse_av_weighted"]) == 0 and float(z["delta_lapse_ci_low"]) == float(z["delta_lapse_ci_high"]) == 0
        base = by[(f"{k}|ALL", "baseline")][3]
        assert float(z["retained_av"]) == float(base["retained_av"]) and float(z["extra_annual_cost"]) == 0
        for s, bp in ((0.25, "25"), (0.5, "50")):
            m = by[(f"{k}|ALL", f"shift_{bp}bp")][3]
            assert float(m["delta_lapse"]) < 0 and float(m["delta_lapse_av_weighted"]) < 0  # the RG coefficient is negative
            assert float(m["delta_lapse_ci_low"]) <= float(m["delta_lapse"]) <= float(m["delta_lapse_ci_high"]) or float(m["delta_lapse_ci_high"]) < 0
            assert float(m["retained_av"]) > float(base["retained_av"])
            assert abs(float(m["extra_annual_cost"]) - s / 100 * float(m["retained_av"])) <= 1.5 * batch3.AV_UNIT  # both rounded to the 10,000,000 unit
        assert float(by[(f"{k}|ALL", "shift_50bp")][3]["delta_lapse"]) < float(by[(f"{k}|ALL", "shift_25bp")][3]["delta_lapse"])
        assert by[(f"{k}|ALL", "baseline")][2] == len(store[k]["d"]) and float(base["av_total"]) > 0
    again = batch3.translate(store["E1"], "E1", shifts=(0.25,), ndraw=100)  # fixed seed: same draws
    assert again[1][3] == batch3.translate(store["E1"], "E1", shifts=(0.25,), ndraw=100)[1][3]


def test_d1_wald_runs():
    m = run_cached()["metrics.csv"][1:]
    assert val(m, "D1", "fit", "", "status") == "ok"
    ci = {r[3]: float(r[4]) for r in m if r[0] == "D1" and r[1] == "wald"}
    assert {"sum_coef", "se", "chi2", "p", "se_cohort", "chi2_cohort", "p_cohort"} == set(ci)
    assert 0 <= ci["p"] <= 1 and 0 <= ci["p_cohort"] <= 1 and ci["se"] > 0 and abs(ci["chi2"] - (ci["sum_coef"] / ci["se"]) ** 2) < 1e-3 * max(1, ci["chi2"])
    assert {r[2] for r in m if r[0] == "D1" and r[1] == "ame_x100"} == {"IG_EFF", "RG", "NMS_BAND"}
    assert {r[2] for r in m if r[0] == "D2" and r[1] == "ame_x100"} == {"IG_EFF", "DROP", "NG2_BAND"}


def test_heterogeneity_skip_rule():
    t = run_cached()["tables.csv"][1:]
    het = [r for r in t if r[0].startswith("HET_")]
    assert {r[0] for r in het} == {f"HET_{v}" for v in batch3.HET_VARS}
    skipped = {r[1] for r in het if r[3] == "status" and r[4].startswith("skipped_lt_")}
    n = {r[1]: int(r[4]) for r in het if r[3] == "n"}
    assert "CMP_SHORT_NAME=C3" in skipped and n["CMP_SHORT_NAME=C3"] == 5 and all(n[k] < batch3.HET_MIN for k in skipped)
    assert any(k.startswith("AGEBAND=") for k in skipped), "7 age bands of ~1,100 units each"
    fitted = {k for k in n if n[k] >= batch3.HET_MIN}
    assert {"TERM=3", "TERM=5", "OOS_YEAR=2022", "OOS_YEAR=2023", "CMP_SHORT_NAME=C1"} <= fitted and not fitted & skipped
    for lv in fitted:
        got = {(r[2], r[3]) for r in het if r[1] == lv}
        assert {("RG", "ame_x100_estimate"), ("RG", "ame_x100_se"), ("RG", "ame_x100_se_cohort"), ("NG2_BAND", "ame_x100_se"), ("NG2_BAND", "ame_x100_se_cohort")} <= got, lv
    assert not [r for r in het if r[1] in skipped and r[3] not in ("n", "status")]
    assert {r[1] for r in het if r[0] == "HET_CHANNEL3"} == {f"CHANNEL3={c}" for c in ("EDJ", "FI", "missing", "other")}
    # a level just under the limit is skipped, at the limit is fitted
    df, _ = fits()
    big = batch3.heterogeneity(df, het_min=10**9)
    assert all(r[3] in ("n", "status") for r in big) and len(big) == 2 * len([r for r in big if r[3] == "n"])
    low = batch3.heterogeneity(df.assign(CMP_SHORT_NAME="C1"), het_min=1)
    assert val(low, "HET_CMP_SHORT_NAME", "CMP_SHORT_NAME=C1", "", "status") == "ok"


def test_e1_twins_use_the_same_rows():
    m = run_cached()["metrics.csv"][1:]
    ms = batch3.all_models()
    twins = {k for k in ms if k.endswith("_E1cs")} | {"E1_cs"}
    assert twins == {f"{k}_E1cs" for k in ("D1", "D2", "R1", "R2", "R3", "X1", "X2", "X2n", "X3", "X4", "E10w", "E10_180")} | {"E1_cs"}
    assert {"X2n", "Y1", "Y2", "E1_cs", "E1w", "E10w", "E1_180", "E10_180"} <= set(ms)
    for t in twins:
        k = "E10" if t == "E1_cs" else t[:-5]
        for metric, col in (("n", ""), ("events", ms[k]["y"])):
            assert val(m, t, "fit", col, metric) == val(m, k, "fit", col, metric), (t, metric)
        assert val(m, t, "fit", "", "status") == "ok" == val(m, k, "fit", "", "status")
        assert {r[2] for r in m if r[0] == t and r[1] == "ame_x100"} == {"IG_EFF", "RG"}
    n = lambda k: int(val(m, k, "fit", "", "n"))
    assert n("R2") < n("E10") and n("R3") < n("E10") and n("X1") < n("E10") and n("Y1") < n("E1") and n("E10_180") < n("E10") and n("E1_180") < n("E1")
    assert n("X3") + n("X4") == n("E10") and n("X2n") == n("X4") and n("D1") == n("E10")


def test_weighted_cluster_cov_equals_statsmodels():
    import statsmodels.api as sm
    rng = np.random.default_rng(5)
    n = 3000
    X = np.column_stack([np.ones(n), rng.normal(size=n), rng.normal(size=n)])
    y = (rng.random(n) < 1 / (1 + np.exp(-(X @ [-1, 0.5, -0.3])))).astype(float)
    wt = rng.uniform(0.2, 3, n)
    wt /= wt.mean()
    g = rng.integers(0, 40, n)
    res = sm.GLM(y, X, family=sm.families.Binomial(), var_weights=wt).fit(maxiter=100, cov_type="cluster", cov_kwds={"groups": g})
    assert np.allclose(fit_e.cluster_cov(X, y, res.params, g, wt), res.cov_params(), rtol=1e-6, atol=1e-12)
    assert not np.allclose(fit_e.cluster_cov(X, y, res.params, g), res.cov_params(), rtol=1e-3)


def test_weighted_fits_differ_and_ok():
    m = run_cached()["metrics.csv"][1:]
    for k in ("E1w", "E10w"):
        assert val(m, k, "fit", "", "status") == "ok"
    e, w = float(val(m, "E1", "ame_x100", "RG", "estimate")), float(val(m, "E1w", "ame_x100", "RG", "estimate"))
    assert e != w and abs(e - w) < 2 * abs(e)
    assert int(val(m, "E1w", "fit", "", "n")) + int(val(m, "E1w", "fit", "", "excluded")) == len(sim_cached())


def test_r4_cohort_level():
    z = run_cached()
    m = [r for r in z["metrics.csv"][1:] if r[0] == "R4"]
    assert val(m, "R4", "fit", "", "status") == "ok"
    cells, units = int(val(m, "R4", "fit", "", "n_cells")), int(val(m, "R4", "fit", "", "n_units"))
    assert cells >= 20 and units >= batch3.MIN_N * cells and int(val(m, "R4", "fit", "", "n_cohort_renewal_rate_offers")) >= int(val(m, "R4", "fit", "", "n_cohorts"))
    assert int(val(m, "R4", "fit", "", "clusters_oos_month")) >= 2
    c = [r for r in z["coefficients.csv"][1:] if r[0] == "R4"]
    assert {r[1] for r in c} == {"const", "IG_EFF", "RG", "NG2_BAND"} and float(val(c, "R4", "RG", "RG", "se")) > 0
    df = batch3.prepare(sim_cached())
    coef, met = batch3.r4(df.iloc[:30])  # no cell with n >= MIN_N
    assert val(met, "R4", "fit", "", "status") == "error" and not coef


def test_zip_layout_tables_and_no_min_max():
    z = run_cached()
    assert sorted(z) == ["coefficients.csv", "manifest.csv", "metrics.csv", "tables.csv"]
    for name, rows in z.items():
        assert rows[0] == fit_e.LAYOUT and all(len(r) == 5 for r in rows), name
        if name != "manifest.csv":
            bad = [r for r in rows[1:] if any(t in ("min", "max", "minimum", "maximum") or t.startswith(("min_", "max_")) for t in [r[3]] + r[3].split("_"))]
            assert not bad, bad[:3]
    t = z["tables.csv"][1:]
    assert {r[0] for r in t if not r[0].startswith("HET_")} == {"B_WINDOWS", "C9", "TRANSLATION"}
    w = [r for r in t if r[0] == "B_WINDOWS"]
    assert {r[2] for r in w} == {f"window_{d}" for d in batch3.WINDOWS} and {r[1] for r in w} == {"2022", "2023"}
    assert not [r for r in t if r[1] == "gate" and r[0] != "C9"], "only C9 has thin buckets in the simulation"
    c9 = [r for r in t if r[0] == "C9"]
    assert {r[3] for r in c9} == {"n", "suppressed_small_cell"}, "thin -0.50 bucket in both simulated years: n only"
    assert {r[1] for r in c9 if r[3] == "suppressed_small_cell"} == {"2022|gate", "2023|gate"}
    assert all(r[1].split("|")[0] in ("2022", "2023") and r[2] in ("NG2_BAND", "") for r in c9)
    assert {r[1].split("|")[0] for r in t if r[0] == "TRANSLATION"} == {"E1", "E10"}
    assert {r[2] for r in t if r[0] == "TRANSLATION"} == {"baseline", "shift_25bp", "shift_35bp", "shift_50bp"}
    mf = {(r[1], r[3]): r[4] for r in z["manifest.csv"][1:]}
    assert ("run", "time") in mf and mf[("package", "statsmodels")] != "not installed"
    # nothing row-level: no value of RG or account value is in any output
    raw = sim_cached()
    row_level = {f"{v:.6g}" for c in ("RG", "IG_EFF", "OUT_OF_SURRENDER_ACCOUNT_VALUE") for v in raw[c].iloc[:300]}
    assert not {r[4] for rows in z.values() for r in rows[1:]} & row_level


def c9_frame(spec):
    """spec = [(year, NG2_BAND value, count)] -> frame with the columns c9_cells reads (lapse alternates 0/1)."""
    v = [(y, x) for y, x, k in spec for _ in range(k)]
    n = len(v)
    return pd.DataFrame({"OOS_YEAR": [y for y, _ in v], "NG2_BAND": [x for _, x in v], "LAPSE_90": [i % 2 for i in range(n)],
                         "EXCHANGE_90": 0, "CASH_90": 0, batch3.AV: 1.0})


def test_c9_end_buckets():
    cells = {c[0]: c[2] for c in batch3.c9_cells(c9_frame([
        ("2022", -9.0, 11), ("2022", -4.01, 12), ("2022", -4.0, 13), ("2022", -3.51, 14), ("2022", -0.01, 15), ("2022", 0.0, 16), ("2022", 7.3, 17)]))}
    assert cells == {"2022|<=-4.00": 23, "2022|-4.00": 27, "2022|-0.50": 15, "2022|>=0.00": 33}


def test_c9_gate_is_per_year():
    rows = batch3.c9_table(c9_frame([("2022", -1.0, 30), ("2022", 1.0, 3), ("2023", -1.0, 30), ("2023", 1.0, 20)]))
    y22 = [r for r in rows if r[1].startswith("2022|")]
    y23 = [r for r in rows if r[1].startswith("2023|")]
    assert {r[3] for r in y22} == {"n", "suppressed_small_cell"} and {r[4] for r in y22 if r[3] == "n"} == {"30", "3"}
    assert {r[3] for r in y23} == {"n", "lapse_rate", "exchange_rate", "cash_rate"}
    assert {r[1] for r in rows if "|" not in r[1] or r[1].endswith("gate")} == {"2022|gate"}, "one gate row, for 2022; no all-years total"


# ---- review fixes -------------------------------------------------------------------------------------------------------------------------
def test_window_90_check_covers_exchange_and_cash_with_r_and_6():
    raw = sim_cached().copy()
    r6 = np.flatnonzero((raw["LAPSE_90"] == 1) & (raw["EXCHANGE_90"] == 0))[:20]
    raw.loc[r6, batch3.TC], raw.loc[r6, batch3.DC] = "R", "6"
    raw.loc[r6, "CASH_90"] = 0  # sql/11: R with 6 is a lapse, neither exchange nor cash
    df = batch3.prepare(raw)
    for pulled, mine in (("LAPSE_90", "W_LAPSE_90"), ("EXCHANGE_90", "W_EXCH_90"), ("CASH_90", "W_CASH_90")):
        assert (df[pulled] == df[mine]).all(), pulled
    assert (df.loc[r6, "W_CASH_90"] == 0).all() and (df.loc[r6, "W_LAPSE_90"] == 1).all()
    old = raw.assign(CASH_90=np.where(raw.index.isin(r6), 1, raw["CASH_90"]))  # the earlier definition would be flagged by the check
    assert (batch3.prepare(old)["CASH_90"] != batch3.prepare(old)["W_CASH_90"]).sum() == 20
    with tempfile.TemporaryDirectory() as tmp:
        m = read_zip(batch3.run(raw, out_dir=tmp, models={"E1": batch3.all_models()["E1"]}, het_min=10**9, ndraw=20))["metrics.csv"][1:]
    assert [r[4] for r in m if r[0] == "CHECK"] == ["0", "0", "0"] and {r[2] for r in m if r[0] == "CHECK"} == {"LAPSE_90", "EXCHANGE_90", "CASH_90"}


def test_av_sum_is_suppressed_below_min_n_and_rounded_to_ten_million():
    U = batch3.AV_UNIT
    assert U == 10_000_000
    for x, want in ((1_234_567_890.0, "1230000000"), (14_999_999.0, "10000000"), (15_000_000.0, "20000000"), (4_999_999.0, "0"), (0.0, "0")):
        assert batch3.av_sum(x, 50) == want, (x, batch3.av_sum(x, 50))
    assert batch3.av_sum(10**9, batch3.MIN_N) == "1000000000" and batch3.av_sum(10**9, batch3.MIN_N - 1) is None
    assert batch3.av_sum(10**9, 0) is None
    # 11 vs 10 unit populations: the published totals differ by a multiple of the unit, so one unit is bounded only to +/- one unit
    base = [3_000_000_000.0] * 10
    for single in (1_000_000.0, 4_000_000.0, 14_000_000.0, 123_456_789.0):
        d = int(batch3.av_sum(sum(base) + single, 11)) - int(batch3.av_sum(sum(base), 10))
        assert d % U == 0 and abs(d - single) <= U, (single, d)
    # a cell with one lapse: lapsed_av_total is suppressed, av_total (11 units) is not
    g = pd.DataFrame({batch3.AV: [2e9] * 11, "L": [1] + [0] * 10, "X": [0] * 11})
    r = batch3.rates(g, "L", "X", "X", sums=True)
    assert r["lapsed_av_total"] is None and r["av_total"] == "22000000000"
    rows = batch3.table("T", [("a", "x", 11, r)])
    assert {x[3] for x in rows} == {"n", "lapse_rate", "exchange_rate", "cash_rate", "av_total"}, "suppressed metric and the AV-weighted rate are omitted"
    assert r["av_weighted_lapse_rate"] is None, "rate x av_total would recover the one lapser's AV"
    g["L"] = [1] * 10 + [0]  # ten lapses: published, but one non-lapsed unit: no rate
    r = batch3.rates(g, "L", "X", "X", sums=True)
    assert r["lapsed_av_total"] == "20000000000" and r["av_weighted_lapse_rate"] is None
    # the sums go through the helper in the real tables: every published value is a multiple of the unit
    t = run_cached()["tables.csv"][1:]
    names = ("av_total", "lapsed_av_total", "retained_av", "extra_annual_cost")
    got = {k: [r[4] for r in t if r[3] == k] for k in names}
    assert all(got[k] for k in names), {k: len(v) for k, v in got.items()}
    assert {r[0] for r in t if r[3] in ("av_total", "lapsed_av_total")} == {"B_WINDOWS", "TRANSLATION"}
    assert all(int(v) % U == 0 for vs in got.values() for v in vs) and any(int(v) > 0 for vs in got.values() for v in vs)


def test_av_weighted_rate_is_a_ratio_of_the_two_published_sums():
    n = batch3.MIN_N
    # unrounded 14e6 / 1014e6 = 0.0138; the published sums are 10e6 and 1010e6
    g = pd.DataFrame({batch3.AV: [1.4e6] * n + [1e8] * n, "L": [1] * n + [0] * n, "X": 0})
    r = batch3.rates(g, "L", "X", "X", sums=True)
    assert (r["lapsed_av_total"], r["av_total"], r["av_weighted_lapse_rate"]) == ("10000000", "1010000000", "0.0099")
    assert r["av_weighted_lapse_rate"] != f"{14e6 / 1014e6:.4f}", "not from unit values"
    g["L"] = [1] * n + [0] * (n - 1) + [1]  # n + 1 lapsers, n - 1 others: complement under MIN_N
    assert batch3.rates(g, "L", "X", "X", sums=True)["av_weighted_lapse_rate"] is None
    assert batch3.rates(g, "L", "X", "X")["lapse_rate"] and "av_weighted_lapse_rate" not in batch3.rates(g, "L", "X", "X"), "no sums, no rate"
    assert batch3.av_rate(None, "5") is None and batch3.av_rate("5", None) is None and batch3.av_rate("5", "0") is None
    # the 11-unit one-lapser fixture publishes no AV-weighted rate through the table
    one = pd.DataFrame({batch3.AV: [2e9] * 11, "L": [1] + [0] * 10, "X": 0})
    rows = batch3.table("T", [("a", "x", 11, batch3.rates(one, "L", "X", "X", sums=True))])
    assert "av_weighted_lapse_rate" not in {x[3] for x in rows}


def test_zip_has_no_av_weighted_rate_without_its_sums():
    t = run_cached()["tables.csv"][1:]
    seen = 0
    for sec, item in {(r[0], r[1]) for r in t}:
        if sec == "C9":
            assert not [r for r in t if r[0] == sec and r[3] == "av_weighted_lapse_rate"]
            continue
        for col in {r[2] for r in t if (r[0], r[1]) == (sec, item)}:
            m = {r[3]: r[4] for r in t if (r[0], r[1], r[2]) == (sec, item, col)}
            if "av_weighted_lapse_rate" in m:  # windows: both sums, rate = their ratio
                assert "av_total" in m and "lapsed_av_total" in m
                assert m["av_weighted_lapse_rate"] == f"{int(m['lapsed_av_total']) / int(m['av_total']):.4f}"
                seen += 1
            if "predicted_lapse_av_weighted" in m:
                assert "av_total" in m and "retained_av" in m
                assert m["predicted_lapse_av_weighted"] == f"{(int(m['av_total']) - int(m['retained_av'])) / int(m['av_total']):.4f}"
                seen += 1
    assert seen, "the simulation publishes some AV-weighted rates"
    assert not [r for r in t if r[0] != "TRANSLATION" and "av_weighted" in r[3] and r[3] != "av_weighted_lapse_rate"]


def test_every_av_sum_metric_passes_through_the_helper():
    seen, orig = [], batch3.av_sum
    batch3.av_sum = lambda x, n: (seen.append(n), "7")[1]
    try:
        df = batch3.prepare(sim_cached())
        _, store = fits()
        cells = batch3.windows_cells(df) + batch3.translate(store["E1"], "E1", shifts=(0.25,), ndraw=20)
    finally:
        batch3.av_sum = orig
    names = ("av_total", "lapsed_av_total", "retained_av", "extra_annual_cost")
    pub = [(k, v) for c in cells for k, v in c[3].items() if "av_total" in k or "retained_av" in k or "cost" in k]
    assert {k for k, _ in pub} == set(names) and {v for _, v in pub} == {"7"} and len(seen) == len(pub) and all(n >= 0 for n in seen)


def test_c9_null_bucket_completes_the_year():
    f = c9_frame([("2022", -1.0, 30), ("2022", np.nan, 12), ("2023", 1.0, 40), ("2023", np.nan, 25)])
    cells = {c[0]: c[2] for c in batch3.c9_cells(f)}
    assert cells == {"2022|-1.00": 30, "2022|null": 12, "2023|>=0.00": 40, "2023|null": 25}
    for y in ("2022", "2023"):
        assert sum(n for k, n in cells.items() if k.startswith(y)) == (f["OOS_YEAR"] == y).sum(), "buckets partition the year"
    rows = batch3.c9_table(f)
    assert {r[3] for r in rows if r[1] == "2022|null"} == {"n", "lapse_rate", "exchange_rate", "cash_rate"}
    thin = batch3.c9_table(c9_frame([("2022", -1.0, 30), ("2022", np.nan, 4), ("2023", -1.0, 30), ("2023", np.nan, 12)]))
    assert {r[3] for r in thin if r[1].startswith("2022|")} == {"n", "suppressed_small_cell"}, "a thin null group is gated with its year"
    assert {r[4] for r in thin if r[1] == "2022|null" and r[3] == "n"} == {"4"} and "lapse_rate" in {r[3] for r in thin if r[1].startswith("2023|")}


def test_one_month_subset_is_an_error_row_and_the_zip_is_written():
    raw = sim_cached().copy()
    one = (raw["CMP_SHORT_NAME"] == "C1").to_numpy()  # a heterogeneity level with all units in one OOS month
    raw.loc[one, "OOS_MONTH"], raw.loc[one, "OOS_QUARTER"] = "202203", "2022Q1"
    raw.loc[one, "POLICY_OUT_OF_SURRENDER_DATE"] = pd.Timestamp("2022-03-15")
    with tempfile.TemporaryDirectory() as tmp:
        z = read_zip(batch3.run(raw, out_dir=tmp, ndraw=20))
    assert sorted(z) == ["coefficients.csv", "manifest.csv", "metrics.csv", "tables.csv"]
    het = [r for r in z["tables.csv"][1:] if r[0] == "HET_CMP_SHORT_NAME"]
    assert val(het, "HET_CMP_SHORT_NAME", "CMP_SHORT_NAME=C1", "", "status") == "error"
    assert val(het, "HET_CMP_SHORT_NAME", "CMP_SHORT_NAME=C2", "", "status") == "ok", "the run goes on"


def test_twin_pairs_share_frozen_complete_case_rows():
    raw = sim_cached().copy()
    miss = np.flatnonzero(raw["NM2_BAND_LEVEL"].notna().to_numpy())[:40]
    raw.loc[miss, "RG"] = np.nan  # D2 does not use RG, its twin does
    df = batch3.prepare(raw)
    ms = {k: v for k, v in batch3.all_models().items() if k in ("D2", "D2_E1cs", "E10", "E1_cs")}
    d2 = fit_e.complete_index(df, ms["D2"])
    assert len(d2.intersection(fit_e.complete_index(df, ms["D2_E1cs"]))) == len(d2) - 40, "without freezing, D2 would keep the 40 rows"
    frozen, ns = batch3.freeze_pairs(df, ms)
    assert ns["D2_E1cs"] == len(d2) - 40 and ns["E1_cs"] > 0
    assert frozen["D2"]["common"].equals(frozen["D2_E1cs"]["common"])
    store = {}
    for k in ("D2", "D2_E1cs"):
        fit_e.fit_one(df, k, frozen[k], store)
    assert store["D2"]["d"].index.equals(store["D2_E1cs"]["d"].index) and len(store["D2"]["d"]) == ns["D2_E1cs"]
    with tempfile.TemporaryDirectory() as tmp:
        m = read_zip(batch3.run(raw, out_dir=tmp, models=ms, het_min=10**9, ndraw=20))["metrics.csv"][1:]
    n = ns["D2_E1cs"]
    for k in ("D2", "D2_E1cs"):
        assert val(m, k, "fit", "", "n") == val(m, k, "fit", "", "n_common_twin") == str(n), k
        assert val(m, k, "fit", "", "status") == "ok"
    assert val(m, "E10", "fit", "", "n_common_twin") == val(m, "E1_cs", "fit", "", "n_common_twin") == val(m, "E10", "fit", "", "n")


def test_r4_cells_are_cohort_by_oos_month():
    df = batch3.prepare(sim_cached())
    coef, met = batch3.r4(df)
    pop = df[df["NM2_BAND_LEVEL"].notna() & (df["COHORT"] != "missing")].dropna(subset=["LAPSE_90", "IG_EFF", "RG", "NG2_BAND", "PRODUCT", "OOS_QUARTER", "OOS_MONTH"])
    g = pop.groupby(["COHORT", "OOS_MONTH"]).size()
    g = g[g >= batch3.MIN_N]
    assert val(met, "R4", "fit", "", "n_cells") == str(len(g)) and val(met, "R4", "fit", "", "n_units") == str(int(g.sum()))
    assert val(met, "R4", "fit", "", "clusters_oos_month") == str(g.index.get_level_values("OOS_MONTH").nunique())
    q = pop.groupby(["COHORT", "OOS_QUARTER"]).size()
    assert len(g) > (q >= batch3.MIN_N).sum() and val(met, "R4", "fit", "", "status") == "ok"


def test_heterogeneity_counts_complete_case_rows():
    df, _ = fits()
    df = df.copy()
    t3 = np.flatnonzero(((df["TERM"] == "3") & df["NM2_BAND_LEVEL"].notna() & df["NG2_BAND"].notna()).to_numpy())
    df.loc[df.index[t3[50:]], "NG2_BAND"] = np.nan  # TERM 3 keeps 50 estimation rows, still thousands before the drop
    pre = int(((df["TERM"] == "3") & df["NM2_BAND_LEVEL"].notna()).sum())
    assert pre > 1000
    het = batch3.heterogeneity(df, het_min=1000)
    assert val(het, "HET_TERM", "TERM=3", "", "n") == str(len(fit_e.complete_index(df[df["TERM"] == "3"], batch3.sub(batch3.E10)))) == "50"
    assert val(het, "HET_TERM", "TERM=3", "", "status") == "skipped_lt_1000"
    assert val(het, "HET_TERM", "TERM=5", "", "status") == "ok"


def r4_cells_frame(months=("202201", "202202"), cohorts=("c1", "c2")):
    """cohort x month cells of ten units each, full-rank cell means, one product and quarter."""
    rng = np.random.default_rng(5)
    rows = []
    for ci, coh in enumerate(cohorts):
        for mi, mo in enumerate(months):
            rows.append(pd.DataFrame({"COHORT": coh, "OOS_MONTH": mo, "NM2_BAND_LEVEL": 1.0, "LAPSE_90": rng.integers(0, 2, 10).astype(float),
                                      "IG_EFF": 3 + ci + rng.normal(0, 1, 10) * (mi + 1), "RG": rng.normal(0, 1, 10) + 2 * mi + ci * 0.3,
                                      "NG2_BAND": rng.normal(0, 1, 10) + mi - ci, "PRODUCT": "P1", "OOS_QUARTER": "2022Q1",
                                      "POLICY_RENEWAL_CREDITING_RATE": 4.0 + ci}))
    return pd.concat(rows, ignore_index=True)


def test_r4_saturated_or_single_cluster_is_an_error_row_not_a_crash():
    for months, cohorts, why in ((("202201", "202202"), ("c1", "c2"), "do not exceed"), (("202201",), ("c1", "c2", "c3", "c4", "c5", "c6"), "fewer than two clusters")):
        coef, met = batch3.r4(r4_cells_frame(months, cohorts))
        assert val(met, "R4", "fit", "", "status") == "error" and why in val(met, "R4", "fit", "", "error") and not coef, months
    # the batch goes on and writes the zip when R4 cannot be fitted: only four such cells survive
    raw = sim_cached()
    keep = raw.groupby(["COHORT", "OOS_MONTH"]).cumcount() < 10
    cells = raw[keep].groupby(["COHORT", "OOS_MONTH"]).size()
    pick = cells[cells == 10].index[:3]
    sel = raw[keep].set_index(["COHORT", "OOS_MONTH"]).loc[list(pick)].reset_index()
    with tempfile.TemporaryDirectory() as tmp:
        z = read_zip(batch3.run(sel, out_dir=tmp, models={"E1": batch3.all_models()["E1"]}, het_min=10**9, ndraw=20))
    m = [r for r in z["metrics.csv"][1:] if r[0] == "R4"]
    assert val(m, "R4", "fit", "", "status") == "error" and sorted(z) == ["coefficients.csv", "manifest.csv", "metrics.csv", "tables.csv"]
