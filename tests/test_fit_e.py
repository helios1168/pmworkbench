"""
test_fit_e.py -- `tools/fit_e.py` on simulated data, no database.

The frame is simulated with known coefficients (IG_EFF 0.5, RG -0.4, LOG_AV 0.3, product and quarter effects) and put through
prepare() and the fitting functions as the script does after the pull. The pull's SQL is run on a made-up table in DuckDB (names
swapped) as a smoke test of its syntax and of the selection, AGEBAND, quarter, month and cohort columns. Checked: estimates close to
the truth, the AME against the truth, the disclosure rule (coefficient levels and calibration cells), the cohort-clustered covariance
(equal to statsmodels' own cluster fit for the same groups; its columns, cluster counts and failure record), E10, a singular model
recorded while the next one is fitted, the zip's four files and layout, and that no row-level value is in them.
Run: `uv run --no-project --python <venv python> --with duckdb --with pandas --with statsmodels python tests/run_all.py`.
"""
from __future__ import annotations

import csv
import io
import os
import sys
import tempfile
import zipfile
from decimal import Decimal

import numpy as np
import pandas as pd

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import fit_e  # noqa: E402

TRUE = {"IG_EFF": 0.5, "RG": -0.4, "LOG_AV": 0.3}
PROD = {"P1": 0.0, "P2": 0.5, "P3": -0.4, "P4": 0.2}
QTR = {"2022Q1": 0.0, "2022Q2": 0.3, "2022Q3": -0.2, "2022Q4": 0.1}
AGEBANDS = ["1_lt_60", "2_60_to_64", "3_65_to_69", "4_70_to_74", "5_75_to_79", "6_80_plus", "missing"]
_cache = {}


def sim(n=30000, seed=7):
    """Raw frame (the SQL_DATA columns) and the true probabilities. 5 units of company C3 and 3 units with an extreme RG are added."""
    rng = np.random.default_rng(seed)
    ig = rng.normal(3, 1, n)
    rg = 0.5 * ig + rng.normal(2.5, 1, n)
    rg[:3] = 15.2
    av = np.exp(rng.uniform(9, 12, n)) - 1
    prod = rng.choice(list(PROD), n)
    qtr = rng.choice(list(QTR), n)
    month = np.array([f"2022{3 * (int(q[-1]) - 1) + rng.integers(1, 4):02d}" for q in qtr])
    cmp_ = rng.choice(["C1", "C2"], n)
    cmp_[:5] = "C3"
    eta = (-4.5 + TRUE["IG_EFF"] * ig + TRUE["RG"] * rg + TRUE["LOG_AV"] * np.log1p(av) + np.array([PROD[p] for p in prod])
           + np.array([QTR[q] for q in qtr]) + 0.2 * (cmp_ == "C2"))
    p = 1 / (1 + np.exp(-eta))
    lapse = (rng.random(n) < p).astype(float)
    exch = lapse * (rng.random(n) < 0.4)
    death = ((rng.random(n) < 0.02) & (lapse == 0)).astype(float)
    match = rng.choice([1, 2, 3], n)
    band = rng.choice([1, 2, np.nan], n)
    df = pd.DataFrame({
        "IG_EFF": ig, "RG": rg, "NG2": np.where(match < 3, rg + rng.normal(0, 0.5, n), np.nan),
        "NG2_BAND": np.where(np.isnan(band), np.nan, rg + rng.normal(0, 0.5, n)), "NM2_BAND_LEVEL": band,
        "OUT_OF_SURRENDER_ACCOUNT_VALUE": av,
        "SURRENDER_CHARGE_PERIOD": rng.choice([3, 5], n), "CMP_SHORT_NAME": cmp_, "Q_NQ_IND": rng.choice(["Q", "N"], n),
        "INITIAL_ROW_NULL_CODE": rng.choice([0, 1], n, p=[0.9, 0.1]), "DIST_CH": rng.choice(["D1", "D2", None], n),
        "PROD_DESC_SHORT": prod, "NM2_MATCH_LEVEL": match, "LAPSE_90": lapse, "EXCHANGE_90": exch, "CASH_90": lapse - exch,
        "DEATH_90": death, "ANNUIT_90": 0.0, "AGEBAND": rng.choice(AGEBANDS, n), "OOS_QUARTER": qtr, "OOS_MONTH": month,
        "COHORT": rng.choice([f"coh{i}" for i in range(150)] + [None], n)})
    return df, p


def fitted():
    if "fit" not in _cache:
        raw, p = sim()
        df = fit_e.prepare(raw)
        _cache["fit"] = (raw, p, df, fit_e.fit_all(df))
    return _cache["fit"]


def val(rows, model, item, col, metric):
    got = [r[4] for r in rows if r[0] == model and r[1] == item and r[2] == col and r[3] == metric]
    assert len(got) == 1, (model, item, col, metric, got)
    return got[0]


def test_estimates_near_truth():
    _, _, _, (coef, met, _) = fitted()
    for k, t in TRUE.items():
        assert abs(float(val(coef, "E1", k, fit_e.SRC.get(k, k), "estimate")) - t) < 0.1, k
        assert float(val(coef, "E1", k, fit_e.SRC.get(k, k), "se")) > 0
    pe = {r[1]: float(r[4]) for r in coef if r[0] == "E1" and r[1].startswith("PRODUCT=") and r[3] == "estimate"}
    ref = ({f"PRODUCT={p}" for p in PROD} - set(pe)).pop()
    tr = lambda k: PROD[k.split("=")[1]] - PROD[ref.split("=")[1]]
    assert pe and all(abs(v - tr(k)) < 0.2 for k, v in pe.items()), (pe, ref)
    qe = {r[1]: float(r[4]) for r in coef if r[0] == "E1" and r[1].startswith("OOS_QUARTER=") and r[3] == "estimate"}
    qref = ({f"OOS_QUARTER={q}" for q in QTR} - set(qe)).pop()
    assert all(abs(v - (QTR[k.split("=")[1]] - QTR[qref.split("=")[1]])) < 0.2 for k, v in qe.items()), qe
    assert {r[0] for r in met if r[3] == "status"} == set(fit_e.MODELS)
    assert all(r[4] == "ok" for r in met if r[3] == "status"), [r for r in met if r[3] == "status"]


def test_ame_matches_truth():
    _, p, df, (_, met, _) = fitted()
    for v, b in (("RG", TRUE["RG"]), ("IG_EFF", TRUE["IG_EFF"])):
        est, se = float(val(met, "E1", "ame_x100", v, "estimate")), float(val(met, "E1", "ame_x100", v, "se"))
        assert abs(est - 100 * b * np.mean(p * (1 - p))) < 0.8, (v, est)
        assert 0 < se < 1
    assert not [r for r in met if r[0] == "E6" and r[1] == "ame_x100"]  # bucket dummies: no linear term
    assert val(met, "E8", "ame_x100", "NG2", "estimate") and not [r for r in met if r[0] == "E8" and r[2] == "RG" and r[1] == "ame_x100"]
    assert {r[2] for r in met if r[0] == "E9" and r[1] == "ame_x100"} == {"IG_EFF", "RG", "NG2"}
    assert {r[2] for r in met if r[0] == "E10" and r[1] == "ame_x100"} == {"IG_EFF", "RG", "NG2_BAND"}


def test_model_rows_and_drops():
    raw, _, df, (coef, met, _) = fitted()
    n = len(df)
    assert int(val(met, "E1", "fit", "", "n")) + int(val(met, "E1", "fit", "", "dropped")) == n
    assert int(val(met, "E1", "fit", "", "dropped")) == 0  # a null channel is 'missing', not a drop
    assert int(val(met, "E5x", "fit", "", "excluded")) == int((df["Q_NQ_IND"] != "N").sum())
    assert int(val(met, "E7", "fit", "", "excluded")) == int((df["DEATH_90"] == 1).sum())
    assert int(val(met, "E8", "fit", "", "excluded")) == int((df["NM2_MATCH_LEVEL"] == 3).sum())
    assert int(val(met, "E10", "fit", "", "excluded")) == int(df["NM2_BAND_LEVEL"].isna().sum()), "E10 keeps the rows with a band level"
    assert int(val(met, "E10", "fit", "", "dropped")) == 0
    assert any(r[0] == "E10" and r[1] == "NG2_BAND" for r in coef) and not any(r[0] == "E10" and r[1] in ("NG2", "NG") for r in coef)
    assert any(r[0] == "E8" and r[1] == "NG2" for r in coef) and not any(r[0] in ("E8", "E9") and r[1] == "NG2_BAND" for r in coef)
    assert {r[1] for r in coef if r[0] == "E1" and r[1].startswith("CHANNEL=")} & {"CHANNEL=missing", "CHANNEL=D1", "CHANNEL=D2"}
    assert not [r for r in coef if r[0] == "E5x" and r[1].startswith("Q_NQ_IND")]  # one level: no dummy


def test_disclosure():
    _, _, _, (coef, _, cal) = fitted()
    small = [r for r in coef if r[0] == "E1" and r[1] == "CMP_SHORT_NAME=C3"]
    assert [(r[3], r[4]) for r in small] == [("n", "5")], small
    big = [r for r in coef if r[0] == "E1" and r[1] in ("CMP_SHORT_NAME=C1", "CMP_SHORT_NAME=C2")]  # one of them is the reference
    assert {r[3] for r in big} == {"n", "estimate", "se", "z", "p", "ci_low", "ci_high", "se_cohort", "z_cohort", "p_cohort"}
    cell = [r for r in cal if r[0] == "E1" and r[1] == "15.00" and r[2] == "RG"]
    assert [(r[3], r[4]) for r in cell] == [("n", "3")], cell
    full = [r for r in cal if r[0] == "E1" and r[2] == "RG" and r[1] == "2.50"]
    assert {r[3] for r in full} == {"n", "mean_predicted", "actual_rate"}
    assert {r[0] for r in cal} == {"E1", "E8", "E9", "E10"}
    assert {r[2] for r in cal if r[0] == "E1"} == {"RG", "NG2"} and {r[2] for r in cal if r[0] == "E10"} == {"RG", "NG2", "NG2_BAND"}
    t = fit_e.term10_rows(7, 2)
    assert t == [("TERM10", "population", "SURRENDER_CHARGE_PERIOD", "n", "7")]
    assert fit_e.term10_rows(50, 5)[1][4] == "0.1000"


def sim_nested(n=20000, seed=9):
    """Each product has one term and one company; P5 is all-qualified. True term slope of RG: -0.4, +0.15 more in term 5."""
    rng = np.random.default_rng(seed)
    raw, _ = sim(n, seed)
    where = {"P1": (3, "C1"), "P2": (3, "C2"), "P3": (5, "C1"), "P4": (5, "C2"), "P5": (5, "C1")}
    raw["PROD_DESC_SHORT"] = rng.choice(list(where), n)
    raw["SURRENDER_CHARGE_PERIOD"] = [where[p][0] for p in raw["PROD_DESC_SHORT"]]
    raw["CMP_SHORT_NAME"] = [where[p][1] for p in raw["PROD_DESC_SHORT"]]
    raw["Q_NQ_IND"] = np.where(raw["PROD_DESC_SHORT"] == "P5", "Q", rng.choice(["Q", "N"], n))
    eta = (-4.5 + 0.5 * raw["IG_EFF"] - 0.4 * raw["RG"] + 0.15 * raw["RG"] * (raw["SURRENDER_CHARGE_PERIOD"] == 5)
           + 0.3 * np.log1p(raw["OUT_OF_SURRENDER_ACCOUNT_VALUE"]) + raw["PROD_DESC_SHORT"].map(PROD | {"P5": 0.1}) + raw["OOS_QUARTER"].map(QTR))
    raw["LAPSE_90"] = (rng.random(n) < 1 / (1 + np.exp(-eta))).astype(float)
    return raw


def test_nested_controls_are_absorbed():
    df = fit_e.prepare(sim_nested())
    coef, met, _ = fit_e.fit_all(df, {"E1": fit_e.E1, "E3": fit_e.MODELS["E3"], "E5x": fit_e.MODELS["E5x"]})
    assert {val(met, m, "fit", "", "status") for m in ("E1", "E3", "E5x")} == {"ok"}
    for m in ("E1", "E3"):
        for col in ("TERM", "CMP_SHORT_NAME"):
            rows = [r for r in coef if r[0] == m and r[1].startswith(col + "=")]
            assert rows and {r[3] for r in rows} == {"n", "status"} and {r[4] for r in rows if r[3] == "status"} == {"absorbed"}, (m, col, rows)
        assert val(met, m, "fit", "", "absorbed_columns") == "2"
    assert not [r for r in coef if r[0] == "E1" and r[1].startswith("Q_NQ_IND") and r[3] == "status"]  # not nested: estimated
    assert val(met, "E5x", "fit", "", "absorbed_columns") == "2"
    for k, t in (("IG_EFF", 0.5), ("RG", -0.4)):
        assert abs(float(val(coef, "E1", k, k, "estimate")) - t) < 0.1, k
    assert abs(float(val(met, "E1", "ame_x100", "RG", "estimate"))) > 0  # AME on the reduced design
    (inter,) = {r[1] for r in coef if r[0] == "E3" and r[1].startswith("RG:TERM=")}
    t = 0.15 if inter.endswith("=5") else -0.15
    assert abs(float(val(coef, "E3", inter, "RG|SURRENDER_CHARGE_PERIOD", "estimate")) - t) < 0.1, inter


def test_independent_columns_match_rank():
    raw = sim_nested(6000, seed=4)
    d = fit_e.prepare(raw)
    X, names, _ = fit_e.design(d, fit_e.E1)
    keep, dropped = fit_e.independent_columns(X, names, fit_e.E1)
    assert len(keep) == np.linalg.matrix_rank(X[:, keep]) == np.linalg.matrix_rank(X) and len(keep) + len(dropped) == len(names)
    assert {k.split("=")[0] for k in dropped} == {"TERM", "CMP_SHORT_NAME"}
    assert all(not k.startswith(("PRODUCT=", "OOS_QUARTER=")) and k not in ("const", "IG_EFF", "RG") for k in dropped)


def test_rate_variable_in_span_is_flagged():
    raw = sim_nested(3000, seed=6)
    raw["RG"] = 2 * raw["IG_EFF"]  # RG comes after IG_EFF: it is the one lost
    coef, met, _ = fit_e.fit_all(fit_e.prepare(raw), {"E1": fit_e.E1, "E2": fit_e.MODELS["E2"]})
    assert val(met, "E1", "fit", "", "status") == "rate_absorbed" and "RG" in val(met, "E1", "fit", "", "error")
    assert not [r for r in coef if r[0] in ("E1", "E2")] and val(met, "E2", "fit", "", "status") == "rate_absorbed"


def test_separation_is_recorded():
    raw, _ = sim(3000, seed=5)
    raw["LAPSE_90"] = (raw["IG_EFF"] > raw["IG_EFF"].median()).astype(float)  # a perfect predictor
    _, met, _ = fit_e.fit_all(fit_e.prepare(raw), {"E1": fit_e.E1})
    assert val(met, "E1", "fit", "", "status") in ("separation", "not_converged", "error", "singular"), met
    assert val(met, "E1", "fit", "", "status") != "ok"


def test_prepare_pools_and_converts():
    n = 300
    raw = pd.DataFrame({c: [Decimal("1.5")] * n for c in fit_e.NUMERIC})
    raw["SURRENDER_CHARGE_PERIOD"] = [Decimal(5)] * 150 + [Decimal(7)] * 150
    raw["AGEBAND"], raw["INITIAL_ROW_NULL_CODE"] = ["6_80_plus"] * n, [Decimal(0)] * n
    raw["COHORT"] = ["c1"] * 250 + [None] * 50
    raw["OUT_OF_SURRENDER_ACCOUNT_VALUE"] = [Decimal(0)] * 100 + [Decimal(24999)] * 50 + [Decimal(50000)] * 50 + [Decimal(1000000)] * 50 + [None] * 50
    raw["DIST_CH"] = ["A"] * 150 + ["B"] * 99 + [None] * 51  # null -> missing (51 < 100 -> other); B has 99 -> other
    raw["PROD_DESC_SHORT"] = ["X"] * 150 + ["Y"] * 99 + ["Z"] * 51  # per term: X 150 in term 5; Y, Z in term 7: 99 and 51
    raw["LAPSE_90"] = 0.0
    df = fit_e.prepare(raw)
    assert df["IG_EFF"].dtype == float and df["TERM"].iloc[0] == "5"
    assert set(df["CHANNEL"]) == {"A", "other"}
    assert df["PRODUCT"].tolist()[:150] == ["X"] * 150 and set(df["PRODUCT"].iloc[150:]) == {"other_term7"}
    assert df["AVBAND"].iloc[0] == "1_lt_25k" and df["AVBAND"].iloc[100] == "1_lt_25k" and df["AVBAND"].iloc[150] == "3_50k_to_100k"
    assert df["AVBAND"].iloc[200] == "6_1m_plus" and pd.isna(df["AVBAND"].iloc[250])
    assert df["LOG_AV"].iloc[0] == 0 and np.isnan(df["LOG_AV"].iloc[250])
    assert set(df["COHORT"]) == {"c1", "missing"} and df["AGEBAND"].iloc[0] == "6_80_plus"


def test_zip_files_and_no_row_values():
    raw, _, _, _ = fitted()
    with tempfile.TemporaryDirectory() as tmp:
        path = fit_e.run(raw, (4, 1), out_dir=tmp, models={"E1": fit_e.E1, "E2": fit_e.MODELS["E2"]})
        assert os.path.isabs(path) and os.path.basename(path).startswith("fit_e_") and path.endswith(".zip")
        with zipfile.ZipFile(path) as z:
            assert sorted(z.namelist()) == ["calibration.csv", "coefficients.csv", "manifest.csv", "metrics.csv"]
            tables = {n: list(csv.reader(io.StringIO(z.read(n).decode("utf-8")))) for n in z.namelist()}
    for name, rows in tables.items():
        assert rows[0] == fit_e.LAYOUT and all(len(r) == 5 for r in rows), name
        assert len(rows) < 800  # a long file of aggregates, nowhere near the rows
    values = {r[4] for rows in tables.values() for r in rows[1:]}
    row_level = {f"{v:.6g}" for c in ("RG", "IG_EFF", "OUT_OF_SURRENDER_ACCOUNT_VALUE") for v in raw[c].iloc[:200]}
    assert not values & row_level
    mf = {(r[1], r[3]): r[4] for r in tables["manifest.csv"][1:]}
    assert mf[("package", "statsmodels")] not in ("", "not installed") and ("run", "time") in mf and ("script_version", "git_short_hash") in mf
    t10 = [r for r in tables["metrics.csv"][1:] if r[0] == "TERM10"]
    assert [(r[3], r[4]) for r in t10] == [("n", "4")]  # under the minimum: n only


def test_sql_in_duckdb():
    import duckdb
    con = duckdb.connect()
    con.execute("""CREATE TABLE t5 (IN_FORCE_AT_OOS INT, OOS_BEFORE_2021 INT, SURRENDER_CHARGE_PERIOD INT, OWNER_DATE_OF_BIRTH DATE,
        POLICY_OUT_OF_SURRENDER_DATE DATE, IG_EFF DOUBLE, RG DOUBLE, NG2 DOUBLE, NG2_BAND DOUBLE, OUT_OF_SURRENDER_ACCOUNT_VALUE DOUBLE,
        CMP_SHORT_NAME VARCHAR, Q_NQ_IND VARCHAR, INITIAL_ROW_NULL_CODE INT, DIST_CH VARCHAR, PROD_DESC_SHORT VARCHAR, NM2_MATCH_LEVEL INT,
        NM2_BAND_LEVEL INT, LAPSE_90 INT, EXCHANGE_90 INT, CASH_90 INT, DEATH_90 INT, ANNUIT_90 INT, cohort_test VARCHAR)""")
    rows = [(1, 0, 5, "1940-06-15", "2022-03-01"), (1, 0, 5, "1942-03-02", "2022-03-01"), (1, 0, 5, None, "2022-08-09"),
            (1, 0, 10, "1950-01-01", "2022-03-01"), (0, 0, 5, "1950-01-01", "2022-03-01"), (1, 1, 5, "1950-01-01", "2020-03-01"),
            (1, 0, None, "1950-01-01", "2022-03-01"), (1, 0, 10, "1950-01-01", "2023-01-05")]
    for r in rows:
        con.execute("INSERT INTO t5 VALUES (?, ?, ?, ?, ?, 1, 2, 3, 3.5, 4, 'c', 'Q', 0, 'd', 'p', 1, 1, 1, 0, 1, 0, 0, 'coh')", list(r))
    # exact ages on the OOS date 2022-03-01 (IG_EFF carries the age): the band edges 60, 65, 70, 75, 80
    ages = {59: "1_lt_60", 60: "2_60_to_64", 64: "2_60_to_64", 65: "3_65_to_69", 69: "3_65_to_69", 70: "4_70_to_74", 74: "4_70_to_74",
            75: "5_75_to_79", 79: "5_75_to_79", 80: "6_80_plus", 95: "6_80_plus"}
    for a in ages:
        con.execute("INSERT INTO t5 VALUES (1, 0, 5, ?, '2022-03-01', ?, 2, 3, 3.5, 4, 'c', 'Q', 0, 'd', 'p', 1, 1, 1, 0, 1, 0, 0, 'coh')", [f"{2022 - a}-03-01", float(a)])
    con.execute("INSERT INTO t5 VALUES (1, 0, 5, '1950-03-02', '2022-03-01', 71.0, 2, 3, 3.5, 4, 'c', 'Q', 0, 'd', 'p', 1, 1, 1, 0, 1, 0, 0, 'coh')")  # birthday tomorrow: 71
    swap = lambda s: s.replace("SSDB_PROD.LR_STRATEGY.nl_scratch_v5", "t5")
    got = con.execute(swap(fit_e.SQL_DATA)).fetchdf()
    assert len(got) == 3 + len(ages) + 1  # in force, OOS from 2021, term not 10 and not null
    assert sorted(got["AGEBAND"][got["IG_EFF"] == 1]) == ["5_75_to_79", "6_80_plus", "missing"], "dates of birth 1940-06-15 (81), 1942-03-02 (79), none"
    assert dict(zip(got["IG_EFF"][got["IG_EFF"] > 1], got["AGEBAND"][got["IG_EFF"] > 1])) == {**{float(a): b for a, b in ages.items()}, 71.0: "4_70_to_74"}
    assert set(got["OOS_QUARTER"]) == {"2022Q1", "2022Q3"} and set(got["OOS_MONTH"]) == {"202203", "202208"} and set(got["COHORT"]) == {"coh"}
    assert {"NG2", "NG2_BAND", "NM2_MATCH_LEVEL", "NM2_BAND_LEVEL"} <= set(got.columns) and "AGE_Y" not in got.columns
    assert not any("KEY" in c.upper() or "POLICY_NUMBER" in c.upper() or c == "AGE80" for c in got.columns)
    assert con.execute(swap(fit_e.SQL_TERM10)).fetchone() == (2, 2)


def test_cluster_cov_equals_statsmodels_cluster_fit():
    import statsmodels.api as sm
    rng = np.random.default_rng(3)
    n = 3000
    X = np.column_stack([np.ones(n), rng.normal(size=n), rng.normal(size=n)])
    y = (rng.random(n) < 1 / (1 + np.exp(-(X @ [-1, 0.5, -0.3])))).astype(float)
    for g in (rng.integers(0, 24, n), rng.integers(0, 300, n)):
        res = sm.GLM(y, X, family=sm.families.Binomial()).fit(maxiter=100, cov_type="cluster", cov_kwds={"groups": g})
        assert np.allclose(fit_e.cluster_cov(X, y, res.params, g), res.cov_params(), rtol=1e-6, atol=1e-12)
    try:
        fit_e.cluster_cov(X, y, res.params, np.zeros(n, dtype=int))
        raise AssertionError("one cluster must raise")
    except ValueError:
        pass


def test_cohort_clustered_columns_and_cluster_counts():
    raw, _, df, (coef, met, _) = fitted()
    d = df.dropna(subset=["LAPSE_90", "OOS_MONTH", "COHORT"])
    assert val(met, "E1", "fit", "", "clusters_oos_month") == str(d["OOS_MONTH"].nunique()) == "12"
    assert val(met, "E1", "fit", "", "clusters_cohort") == str(d["COHORT"].nunique()) == "151", "150 cohorts and the null one ('missing')"
    for k in ("IG_EFF", "RG", "LOG_AV", "const"):
        item = k
        col = fit_e.SRC.get(k, "(intercept)" if k == "const" else k)
        est, se, sec = (float(val(coef, "E1", item, col, m)) for m in ("estimate", "se", "se_cohort"))
        z, p = float(val(coef, "E1", item, col, "z_cohort")), float(val(coef, "E1", item, col, "p_cohort"))
        assert sec > 0 and abs(z - est / sec) < 1e-3 * max(1, abs(z)) and 0 <= p <= 1, k
        assert abs(sec - se) < 5 * se, "same order of size as the OOS-month clustered se"
    ame = {r[3]: float(r[4]) for r in met if r[0] == "E1" and r[1] == "ame_x100" and r[2] == "RG"}
    assert set(ame) == {"estimate", "se", "se_cohort"} and ame["se_cohort"] > 0
    assert all(val(met, m, "fit", "", "status") == "ok" for m in fit_e.MODELS)
    assert not [r for r in met if r[3] == "cohort_se_error"]


def test_cohort_columns_follow_the_disclosure_rule():
    _, _, _, (coef, _, _) = fitted()
    small = [r for r in coef if r[0] == "E1" and r[1] == "CMP_SHORT_NAME=C3"]
    assert [r[3] for r in small] == ["n"], "a level under 10 units: n only, no se_cohort either"
    prod = {r[1] for r in coef if r[0] == "E1" and r[1].startswith("PRODUCT=")}
    assert prod and all({r[3] for r in coef if r[0] == "E1" and r[1] == k} >= {"se", "se_cohort", "z_cohort", "p_cohort"} for k in prod)


def test_one_cohort_records_the_failure_and_keeps_the_primary_results():
    raw, _ = sim(3000, seed=2)
    raw["COHORT"] = "same"
    coef, met, _ = fit_e.fit_all(fit_e.prepare(raw), {"E1": fit_e.E1})
    assert val(met, "E1", "fit", "", "status") == "ok" and "fewer than two clusters" in val(met, "E1", "fit", "", "cohort_se_error")
    assert not [r for r in coef if r[3] in ("se_cohort", "z_cohort", "p_cohort")] and val(coef, "E1", "RG", "RG", "se")
    assert val(met, "E1", "fit", "", "clusters_cohort") == "1" and not [r for r in met if r[3] == "se_cohort"]


def test_ageband_reference_is_70_to_74_and_missing_is_a_level():
    _, _, _, (coef, _, _) = fitted()
    lv = {r[1] for r in coef if r[0] == "E1" and r[1].startswith("AGEBAND=")}
    assert lv == {f"AGEBAND={a}" for a in AGEBANDS if a != "4_70_to_74"}, lv
    assert {r[2] for r in coef if r[0] == "E1" and r[1].startswith("AGEBAND=")} == {"OWNER_DATE_OF_BIRTH|POLICY_OUT_OF_SURRENDER_DATE"}


def test_null_rows_are_dropped_per_model():
    raw, _ = sim(3000, seed=11)
    raw.loc[:49, "OUT_OF_SURRENDER_ACCOUNT_VALUE"] = np.nan
    raw.loc[40:59, "PROD_DESC_SHORT"] = None
    _, met, _ = fit_e.fit_all(fit_e.prepare(raw), {"E1": fit_e.E1, "E2": fit_e.MODELS["E2"]})
    assert val(met, "E1", "fit", "", "dropped") == "60" and val(met, "E1", "fit", "", "n") == "2940"  # rows 0-59 have a null in E1
    assert val(met, "E2", "fit", "", "dropped") == "20"  # E2 has no LOG_AV: only the PRODUCT nulls


def test_one_oos_month_is_an_error_row_not_a_crash():
    raw, _ = sim(3000, seed=3)
    raw["OOS_MONTH"] = "202201"
    coef, met, _ = fit_e.fit_all(fit_e.prepare(raw), {"E1": fit_e.E1, "E2": fit_e.MODELS["E2"]})
    assert val(met, "E1", "fit", "", "status") == "error" and val(met, "E1", "fit", "", "error") == "fewer than 2 clusters"
    assert val(met, "E2", "fit", "", "status") == "error" and not coef
