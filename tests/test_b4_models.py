"""
test_b4_models.py -- `tools/b4_models.py` on simulated data, no database.

The frame is test_batch3.sim3 with consistent rate algebra (TI = I - IG_EFF, TR = R - RG = TSY_1Y_AT_OOS, N = R - NG2, NB = R - NG2_BAND, non-constant TI and TR) and
an outcome with a known slope that depends on size, put through batch3.prepare as the pull is. Checked: derived terms and their guards, the exact derivative against
fit_e's AME (linear design) and against parametric draws from the fit's covariance (joint covariance, not a sum of standard errors), a known joint slope, direct
tests of slope differences (term, band, continuous size) with and without heterogeneity, a nonlinear design rebuilt by hand for a +s shift (square, indicator, product),
scenario identities (counts, published sums, rounding, break-even rules), the contributor gate, sample equality of the planned fits, unsupported / skipped fits recorded
while the run goes on, curves and their support rule, the term / reference / absorbed tables, the optional focus extension of fit_e.is_rate, and the five text columns.
Run: `uv run --no-project --python <venv python> --with duckdb --with statsmodels --with scipy python tests/run_all.py -k test_b4_models`.
"""
from __future__ import annotations

import os
import sys
import tempfile
import zipfile

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "tools"))
sys.path.insert(0, HERE)
import b4_features as bf  # noqa: E402
import b4_models as b4  # noqa: E402
import batch3  # noqa: E402
import fit_e  # noqa: E402
import test_batch3 as tb3  # noqa: E402
import test_fit_e as tf  # noqa: E402

BR, BN, CS = -0.4, -0.2, -0.2  # truth: RG, NG2_BAND, and the slope's change per unit of log size (both gaps together)
_cache = {}


def sim4(n=16000, seed=4, cs=CS):
    """sim3's frame with consistent rates and a lapse outcome with known coefficients; returns (raw, true probability)."""
    raw = tb3.sim3(n, seed)
    rng = np.random.default_rng(seed + 100)
    ig, rg = raw["IG_EFF"].to_numpy(float), raw["RG"].to_numpy(float)
    ti, tr = 2 + 0.3 * rng.normal(size=n), 2.2 + 0.4 * rng.normal(size=n)
    ngb = np.where(np.isnan(raw["NG2_BAND"].to_numpy(float)), np.nan, -1 + 0.3 * (rg - rg.mean()) + 1.2 * rng.normal(size=n))
    ng2 = np.where(np.isnan(raw["NG2"].to_numpy(float)), np.nan, ngb + 0.3 * rng.normal(size=n))
    r = rg + tr
    raw["POLICY_INITIAL_CREDITING_RATE"], raw["POLICY_RENEWAL_CREDITING_RATE"], raw["TSY_1Y_AT_OOS"] = ig + ti, r, tr
    raw["NG2_BAND"], raw["NG2"] = ngb, ng2
    raw["NM2_BAND_RATE"], raw["NM2_RATE"] = r - ngb, r - ng2
    av = raw["OUT_OF_SURRENDER_ACCOUNT_VALUE"].to_numpy(float)
    la = np.log1p(av)
    eta = (-4.5 + 0.5 * ig + BR * rg + BN * np.nan_to_num(ngb) + 0.3 * la + cs * (rg + np.nan_to_num(ngb)) * (la - 10.5)
           + np.array([tf.PROD[p] for p in raw["PROD_DESC_SHORT"]]) + np.array([tf.QTR[q] for q in raw["OOS_QUARTER"].str.replace("2023", "2022")]))
    p = 1 / (1 + np.exp(-eta))
    lapse = (rng.random(n) < p).astype(float)
    exch = lapse * (rng.random(n) < 0.4)
    death = ((rng.random(n) < 0.02) & (lapse == 0)).astype(float)
    raw["LAPSE_90"], raw["EXCHANGE_90"], raw["CASH_90"], raw["DEATH_90"] = lapse, exch, lapse - exch, death
    tc = np.where(lapse == 1, "S", None).astype(object)
    tc[death == 1] = "D"
    raw["FIRST_TERMINATION_ON_OR_AFTER_OOS_TRAN_CODE"] = tc
    raw["FIRST_TERMINATION_ON_OR_AFTER_OOS_DIST_CODE"] = np.where(exch == 1, "6", np.where(lapse == 1, "1", None))
    raw["DAYS_TO_FIRST_TERM_AFTER_OOS"] = np.where(lapse == 1, rng.integers(0, 91, n), np.where(death == 1, 10, np.nan))
    return raw, p


def frame(cs=CS):
    if ("df", cs) not in _cache:
        raw, p = sim4(cs=cs)
        _cache[("df", cs)] = (batch3.prepare(raw), p)
    return _cache[("df", cs)]


def built():
    if "built" not in _cache:
        _cache["built"] = b4.build(frame()[0])
    return _cache["built"]


def val(rows, section, item, col, metric):
    got = [r[4] for r in rows if r[0] == section and r[1] == item and r[2] == col and r[3] == metric]
    assert len(got) == 1, (section, item, col, metric, got)
    return got[0]


def mval(model, key, kind="spec"):
    got = [r[4] for r in built()["models.csv"] if r[0] == model and r[1] == kind and r[3] == key]
    assert len(got) == 1, (model, key, got)
    return got[0]


def one_fit(name, df=None, specs=None):
    """(spec, store entry) of one spec fitted as build() fits it."""
    df = frame()[0] if df is None else df
    d = b4.derive(df.assign(PROD_QTR=df["PRODUCT"].astype("string") + "|" + df["OOS_QUARTER"].astype("string")))
    base = d.loc[fit_e.complete_index(d, batch3.E10)]
    sp, _ = b4.make_specs(d, base, batch3.HET_MIN)
    store = {}
    spec = {**sp[name], "common": base.index} if sp[name]["same_sample"] else sp[name]
    c, m, _ = fit_e.fit_one(d, name, spec, store)
    assert name in store, (name, [r for r in m if r[3] in ("status", "error")])
    return spec, store[name]


def test_sim_rate_algebra_is_consistent():
    df, _ = frame()
    assert np.allclose(df["POLICY_RENEWAL_CREDITING_RATE"] - df["RG"], df["TSY_1Y_AT_OOS"])
    assert np.allclose((df["POLICY_RENEWAL_CREDITING_RATE"] - df["NG2_BAND"]).dropna(), df["NM2_BAND_RATE"].dropna())
    assert df["TSY_1Y_AT_OOS"].std() > 0.1 and (df["POLICY_INITIAL_CREDITING_RATE"] - df["IG_EFF"]).std() > 0.1


def test_derive_values_guards_and_shift_rebuild():
    d = pd.DataFrame({"NG2_BAND": [-2.0, -1.0, 0.0, 1.5, np.nan], "IG_EFF": 1.0, "DROP": [0.5, 1.0, -1.0, 2.0, 1.0], "POLICY_INITIAL_CREDITING_RATE": [4.0, 0.0, -1.0, 2.0, 0.5],
                      "POLICY_RENEWAL_CREDITING_RATE": [3.0, 3.0, 3.0, 3.0, 3.0], "NM2_BAND_RATE": [2.0, 0.0, -2.0, 1.0, 0.5], "RG": 1.0, "LOG_AV": 10.0})
    b4.derive(d)
    assert d["ABS_NGB"].tolist()[:4] == [2, 1, 0, 1.5] and d["POS_NGB"].tolist()[:4] == [0, 0, 0, 1.5] and d["NEG_NGB"].tolist()[:4] == [-2, -1, 0, 0]  # signed: min(NG2_BAND, 0)
    assert (d["POS_NGB"] + d["NEG_NGB"]).tolist()[:4] == d["NG2_BAND"].tolist()[:4] and d["NGB_SQ"].tolist()[:4] == [4, 1, 0, 2.25]  # the two parts sum to NG2_BAND
    assert d["NGB_HINGE"].tolist()[:4] == [0, 0, 1, 2.5] and d["BELOW_NB"].tolist()[:4] == [1, 1, 0, 0] and np.isnan(d["BELOW_NB"][4])
    assert d["IG_X_NGB"].tolist()[:4] == [-2, -1, 0, 1.5] and d["R_X_NB"].tolist() == [6, 0, -6, 3, 1.5] and d["RG_X_LOGAV"].tolist() == [10] * 5
    # safe ratios: null below the 0.5 pp floor (zero, negative), kept at the floor
    assert d["REL_DROP"][0] == 0.125 and np.isnan(d["REL_DROP"][1]) and np.isnan(d["REL_DROP"][2]) and d["REL_DROP"][3] == 1 and d["REL_DROP"][4] == 2
    assert d["R_OVER_NB"][0] == 1.5 and np.isnan(d["R_OVER_NB"][1]) and np.isnan(d["R_OVER_NB"][2]) and d["R_OVER_NB"][3] == 3 and d["R_OVER_NB"][4] == 6
    spec = b4.mk("planned", "t", ["IG_EFF", "RG", "NG2_BAND", "NGB_SQ", "NGB_HINGE", "DROP_X_NGB", "LOG_AV"], cat=["TERM"])
    d["TERM"] = ["3", "5", "3", "5", "3"]
    X0, X1 = b4.xdesign(d, spec, list(range(8)), None), b4.xdesign(d, spec, list(range(8)), b4.shift_of("R_alone", 1.0))
    # shifting R alone moves NG2_BAND, RG and DROP by 1 and rebuilds the derived columns from the shifted ones
    names = ["const", "IG_EFF", "RG", "NG2_BAND", "NGB_SQ", "NGB_HINGE", "DROP_X_NGB", "LOG_AV"]
    assert fit_e.design(d, spec)[1][:8] == names
    n = d["NG2_BAND"].to_numpy()
    assert np.allclose(X1[:4, 3], n[:4] + 1) and np.allclose(X1[:4, 4], (n[:4] + 1) ** 2) and np.allclose(X1[:4, 5], np.maximum(n[:4] + 2, 0))
    assert np.allclose(X1[:4, 6], (d["DROP"].to_numpy()[:4] + 1) * (n[:4] + 1)) and np.allclose(X1[:4, 1], X0[:4, 1])  # IG_EFF does not move
    assert np.allclose(X0, fit_e.design(d, spec)[0][:, :8], equal_nan=True)  # no shift: the stored design


def test_hierarchy_and_missing_columns_fail_loudly():
    for bad in (lambda: b4.mk("planned", "t", ["RG"], inter=[("RG", "AVBAND")]), lambda: b4.mk("planned", "t", ["IG_EFF"], cat=["TERM"], inter=[("RG", "TERM")])):
        try:
            bad()
        except ValueError as e:
            assert "hierarchy" in str(e)
        else:
            raise AssertionError("an interaction without its main terms was accepted")
    df, _ = frame()
    try:
        b4.build(df.drop(columns=["NM2_BAND_RATE"]))
    except ValueError as e:
        assert "NM2_BAND_RATE" in str(e)
    else:
        raise AssertionError("a missing column was not an error")


def test_slope_equals_fit_e_ame_and_draws():
    spec, st = one_fit("E10")
    d, X, keep, b = st["d"], st["X"], st["keep"], st["b"]
    Z = fit_e.design(d, spec, {"RG": 1.0, "NG2_BAND": 1.0})[0][:, keep] - X  # exact for a linear design
    est, se = fit_e.ame(b, st["cov"], X, Z)
    rows = b4.effects("E10", spec, st, batch3.HET_MIN)
    assert abs(float(val(rows, "SLOPE", "E10", "R_alone|ALL", "estimate")) - 100 * est) < 1e-4 * abs(100 * est)
    assert abs(float(val(rows, "SLOPE", "E10", "R_alone|ALL", "se")) - 100 * se) < 1e-3 * 100 * se
    # the joint covariance matters: independent standard errors of the two gaps do not give the combined one
    se_r, se_g, se_n = (float(val(rows, "SLOPE", "E10", f"{v}|ALL", "se")) for v in ("R_alone", "RG_only", "NGB_only"))
    assert abs(se_r - np.hypot(se_g, se_n)) > 0.02 * se_r, (se_r, se_g, se_n)
    # parametric draws from N(b, V): the sd of the slope is the delta-method se
    B = np.random.default_rng(1).multivariate_normal(b, st["cov"], size=3000)
    ones = np.ones(len(d)) / len(d)
    sl = [b4.slope(bb, X, Z, ones)[0] for bb in B[:600]]
    assert abs(np.std(sl) * 100 / se_r - 1) < 0.12
    assert float(val(rows, "SLOPE", "E10", "R_alone|ALL", "ci_low")) < float(val(rows, "SLOPE", "E10", "R_alone|ALL", "estimate")) < float(val(rows, "SLOPE", "E10", "R_alone|ALL", "ci_high"))
    assert float(val(rows, "SLOPE", "E10", "R_alone|ALL", "se_cohort")) > 0


def test_known_joint_slope_recovered():
    df, p = frame()
    t = built()["effects.csv"]
    est, se = float(val(t, "SLOPE", "E10", "R_alone|ALL", "estimate")), float(val(t, "SLOPE", "E10", "R_alone|ALL", "se"))
    sub = df["NM2_BAND_LEVEL"].notna().to_numpy()
    truth = 100 * np.mean((p * (1 - p))[sub] * (BR + BN))  # the size interaction averages out around the centre
    assert abs(est - truth) < max(4 * se, 0.35), (est, se, truth)
    assert est < 0 and float(val(t, "SLOPE", "E10", "R_alone|ALL", "ci_high")) < 0
    assert val(t, "SLOPE", "E1_cs", "NGB_only|ALL", "status") == "not_in_model"


def test_term_and_band_differences_are_tested_directly():
    t = built()["effects.csv"]
    diff = [r for r in t if r[0] == "DIFF" and r[1] == "I_AV" and r[2].startswith("R_alone|")]
    assert diff and all(r[2].endswith("|vs|AVBAND=1_lt_25k") for r in diff)
    s = lambda lab, m: float(val(t, "SLOPE", "I_AV", f"R_alone|AVBAND={lab}", m))
    labs = sorted({r[2].split("AVBAND=")[1].split("|")[0] for r in diff})
    for lab in labs:
        d = float(val(t, "DIFF", "I_AV", f"R_alone|AVBAND={lab}|vs|AVBAND=1_lt_25k", "estimate"))
        assert abs(d - (s(lab, "estimate") - s("1_lt_25k", "estimate"))) < 1e-3 * (1 + abs(d))
        assert float(val(t, "DIFF", "I_AV", f"R_alone|AVBAND={lab}|vs|AVBAND=1_lt_25k", "se")) > 0
    assert float(val(t, "DIFF", "I_AV", f"R_alone|AVBAND={labs[-1]}|vs|AVBAND=1_lt_25k", "estimate")) < 0  # truth: larger accounts react more
    assert float(val(t, "OMNIBUS", "I_AV", "R_alone|AVBAND|slope_equality", "p")) < 0.05
    kept = [r for r in built()["terms.csv"] if r[0] == "I_AV" and r[1].startswith(("RG:AVBAND=", "NG2_BAND:AVBAND=")) and r[3] == "status" and r[4] == "kept"]
    assert int(val(t, "OMNIBUS", "I_AV", "AVBAND|coef_interactions", "df")) == len(kept) >= 2 * len(labs)  # both gaps x every non-reference band, tested ones and thin ones
    # term: the levels and the test are there for the term-3 question as for any level
    assert {r[2] for r in t if r[0] == "SLOPE" and r[1] == "I_TERM" and r[2].startswith("R_alone|TERM=")} == {"R_alone|TERM=3", "R_alone|TERM=5"}
    assert val(t, "DIFF", "I_TERM", "R_alone|TERM=5|vs|TERM=3", "status") == "ok" and 0 <= float(val(t, "OMNIBUS", "I_TERM", "R_alone|TERM|slope_equality", "p")) <= 1
    assert val(t, "OMNIBUS", "I_TERM", "TERM|coef_interactions", "df") == "2"  # both gaps x the one non-reference term level
    # parametric draws check the difference's se (joint gradient, shared covariance)
    spec, st = one_fit("I_AV")
    rows = b4.effects("I_AV", spec, st, batch3.HET_MIN)
    se = float(val(rows, "DIFF", "I_AV", f"R_alone|AVBAND={labs[0]}|vs|AVBAND=1_lt_25k", "se"))
    d, X, keep, b = st["d"], st["X"], st["keep"], st["b"]
    Z = b4.zmat(d, spec, keep, "R_alone")
    ma, m0 = (d["AVBAND"] == labs[0]).to_numpy(float), (d["AVBAND"] == "1_lt_25k").to_numpy(float)
    B = np.random.default_rng(2).multivariate_normal(b, st["cov"], size=500)
    dd = [b4.slope(bb, X, Z, ma / ma.sum())[0] - b4.slope(bb, X, Z, m0 / m0.sum())[0] for bb in B]
    assert abs(np.std(dd) * 100 / se - 1) < 0.15


def test_no_heterogeneity_gives_no_difference():
    # constant log-odds coefficients: the interaction coefficients are not significant. (The probability-scale slopes still differ by size, because
    # p(1 - p) does: that is what DIFF measures, and why OMNIBUS coef_interactions is the log-odds-scale test.)
    df = batch3.prepare(sim4(seed=6, cs=0.0)[0])
    spec, st = one_fit("I_AV", df=df)
    rows = b4.effects("I_AV", spec, st, batch3.HET_MIN)
    assert float(val(rows, "OMNIBUS", "I_AV", "AVBAND|coef_interactions", "p")) > 0.01
    assert float(val(rows, "OMNIBUS", "I_AV", "AVBAND|coef_interactions", "p_cohort")) > 0.001
    spec, st = one_fit("I_SIZE", df=df)
    assert float(val(b4.effects("I_SIZE", spec, st, batch3.HET_MIN), "OMNIBUS", "I_SIZE", "LOG_AV|coef_interactions", "p")) > 0.01


def test_continuous_size_difference():
    t = built()["effects.csv"]
    lo, hi = (float(val(t, "SLOPE", "I_SIZE", f"R_alone|LOG_AV={k}", "estimate")) for k in ("p25", "p75"))
    d = float(val(t, "DIFF", "I_SIZE", "R_alone|LOG_AV=p75|vs|LOG_AV=p25", "estimate"))
    assert abs(d - (hi - lo)) < 1e-3 * (1 + abs(d)) and d < 0 and float(val(t, "DIFF", "I_SIZE", "R_alone|LOG_AV=p75|vs|LOG_AV=p25", "p")) < 0.05
    assert float(val(t, "OMNIBUS", "I_SIZE", "LOG_AV|coef_interactions", "p")) < 0.05


def manual_shift_delta(spec, st, s, build_eta1):
    d, X, b = st["d"], st["X"], st["b"]
    names = st["names"]
    col = lambda k: b[names.index(k)]
    eta0 = X @ b
    return float(np.mean(1 / (1 + np.exp(-build_eta1(d, eta0, col, s))) - 1 / (1 + np.exp(-eta0))))


def scen_delta(name, spec, st, s):
    cells = b4.scenarios(name, spec, st)
    return float(val(cells, "SCENARIOS", f"{name}|ALL", f"shift_{round(s * 100)}bp", "delta_lapse"))


def test_nonlinear_design_is_rebuilt_for_scenarios():
    s = 0.35
    # square: the added term is a function of the shifted NG2_BAND
    spec, st = one_fit("X_QUAD")
    lin_only = lambda d, e, c, s: e + (c("RG") + c("NG2_BAND")) * s
    quad = lambda d, e, c, s: lin_only(d, e, c, s) + c("NGB_SQ") * ((d["NG2_BAND"].to_numpy() + s) ** 2 - d["NG2_BAND"].to_numpy() ** 2)
    got = scen_delta("X_QUAD", spec, st, s)
    assert abs(got - manual_shift_delta(spec, st, s, quad)) < 2e-6 and abs(st["b"][st["names"].index("NGB_SQ")]) > 0
    assert abs(got - manual_shift_delta(spec, st, s, lin_only)) > 1e-7  # ignoring the rebuild would give another number
    # indicator: rows that cross the benchmark switch
    spec, st = one_fit("X_BELOW")
    ind = lambda d, e, c, s: e + (c("RG") + c("NG2_BAND")) * s + c("BELOW_NB") * (((d["NG2_BAND"].to_numpy() + s) < 0).astype(float) - (d["NG2_BAND"].to_numpy() < 0))
    assert abs(scen_delta("X_BELOW", spec, st, s) - manual_shift_delta(spec, st, s, ind)) < 2e-6
    # product with a column that also moves: (DROP + s) * (NG2_BAND + s)
    spec, st = one_fit("X_DROPxNGB")
    prod = lambda d, e, c, s: e + (c("DROP") + c("NG2_BAND")) * s + c("DROP_X_NGB") * ((d["DROP"].to_numpy() + s) * (d["NG2_BAND"].to_numpy() + s) - d["DROP"].to_numpy() * d["NG2_BAND"].to_numpy())
    assert abs(scen_delta("X_DROPxNGB", spec, st, s) - manual_shift_delta(spec, st, s, prod)) < 2e-6
    # the non-smooth model has no local slope rows
    t = built()["effects.csv"]
    assert val(t, "SLOPE", "X_BELOW", "R_alone|ALL", "status") == "nonsmooth_see_scenarios"


def test_scenario_identities_rounding_and_breakeven():
    t = built()["scenarios.csv"]
    assert {r[1].split("|")[0] for r in t} >= {"E1_cs", "E10", "R1", "I_AV", "X_QUAD", "X_HINGE", "X_NEGPOS", "X_BELOW"}
    assert not [r for r in t if r[1].split("|")[0] in ("X_REL", "S_TERM=3", "R_NO_T3")]
    items = sorted({r[1] for r in t if r[1].startswith("E10|")})
    bands = [i for i in items if i != "E10|ALL"]
    assert len(bands) >= 3 and sum(int(val(t, "SCENARIOS", i, "baseline", "n")) for i in bands) == int(val(t, "SCENARIOS", "E10|ALL", "baseline", "n"))
    prev = 0.0
    for s in (0.25, 0.35, 0.5):
        k = f"shift_{round(s * 100)}bp"
        for it in items:
            g = lambda m: val(t, "SCENARIOS", it, k, m)
            n, est = int(g("n")), float(g("delta_lapse"))
            assert abs(float(g("delta_lapse_count")) - n * est) < 1e-4 * max(1, abs(n * est)) and float(g("delta_lapse_ci_low")) <= est <= float(g("delta_lapse_ci_high"))
            for m in ("retained_av", "incremental_retained_av", "extra_annual_cost", "incremental_retained_av_ci_low", "incremental_retained_av_ci_high"):
                assert int(g(m)) % b4.AV_UNIT == 0, (it, m)
            ret0, ret = int(val(t, "SCENARIOS", it, "baseline", "retained_av")), int(g("retained_av"))
            assert int(g("incremental_retained_av")) == ret - ret0  # from the two published rounded sums
            assert abs(int(g("extra_annual_cost")) - s / 100 * ret) <= b4.AV_UNIT / 2 + s / 100 * b4.AV_UNIT / 2 + 1
            incr, status = int(g("incremental_retained_av")), g("break_even_status")
            got = [r for r in t if r[1] == it and r[2] == k and r[3] == "break_even_value_per_retained_dollar"]
            assert status == b4.break_even(g("extra_annual_cost"), g("incremental_retained_av"))[1] and bool(got) == (status == "ok")
            if got:
                assert abs(float(got[0][4]) - int(g("extra_annual_cost")) / incr) < 1e-3 and incr > b4.AV_UNIT
        a = float(val(t, "SCENARIOS", "E10|ALL", k, "delta_lapse"))
        assert a < prev and a < 0  # the RG and NG2_BAND coefficients are negative: more lapse avoided as the shift grows
        prev = a
    assert float(val(t, "SCENARIOS", "E10|ALL", "baseline", "predicted_lapse")) == float(val(built()["curves.csv"], "CURVE", "E10", "ALL|shift_0bp", "predicted_lapse"))


def test_break_even_rules():
    U = b4.AV_UNIT
    assert b4.break_even("500000000", None) == (None, "suppressed") and b4.break_even(None, "50000000") == (None, "suppressed")
    assert b4.break_even("500000000", "0") == (None, "rounding_indeterminate") and b4.break_even("500000000", str(U)) == (None, "rounding_indeterminate")
    assert b4.break_even("500000000", str(-U)) == (None, "rounding_indeterminate")
    assert b4.break_even("500000000", str(-2 * U)) == (None, "nonpositive_increment")
    assert b4.break_even("500000000", str(5 * U)) == ("10.0000", "ok") and b4.break_even("0", str(2 * U)) == (None, "rounding_indeterminate") and b4.break_even(str(U), str(2 * U)) == ("0.5000", "ok")


def test_contributor_gate_and_table_gate():
    df, _ = frame()
    spec, st = one_fit("E10", df=df)
    d = st["d"].copy()
    d.loc[d.index[:5], "AVBAND"] = "6_1m_plus"  # a band of 5 units
    st2 = {**st, "d": d}
    t = b4.scenarios("E10", spec, st2)
    assert [r for r in t if r[1] == "E10|gate" and r[3] == "suppressed_small_cell"]
    assert {r[3] for r in t} == {"n", "suppressed_small_cell"}  # n only, no AV sum, no rate, no model value
    assert val(t, "SCENARIOS", "E10|6_1m_plus", "shift_25bp", "n") == "5"
    d2 = st["d"].copy()
    d2["AVBAND"] = "4_100k_to_250k"  # one band: av_sum needs >= MIN_N contributors, which it has
    ok = b4.scenarios("E10", spec, {**st, "d": d2})
    assert not [r for r in ok if r[3] == "suppressed_small_cell"] and val(ok, "SCENARIOS", "E10|ALL", "shift_25bp", "retained_av") == val(ok, "SCENARIOS", "E10|4_100k_to_250k", "shift_25bp", "retained_av")
    assert b4.batch3.av_sum(5e8, 9) is None and b4.batch3.av_sum(5e8, 10) == "500000000"


def test_baselines_reproduce_batch3():
    df, _ = frame()
    ms, c = batch3.all_models(), built()["coefficients.csv"]
    ms, _ = batch3.freeze_pairs(df, ms)
    for mine, theirs in (("E10", "E10"), ("E1_cs", "E1_cs")):
        cb, mb, _ = fit_e.fit_one(df, theirs, ms[theirs])
        assert int(mval(mine, "n", "fit")) == int(val(mb, theirs, "fit", "", "n"))
        for r in [r for r in cb if r[3] in ("estimate", "se", "se_cohort") and not r[1].startswith(("PRODUCT=", "OOS_QUARTER="))]:
            assert val(c, mine, r[1], r[2], r[3]) == r[4], (mine, r)
        for v in ("RG", "IG_EFF"):
            assert val(built()["models.csv"], mine, "ame_x100", v, "estimate") == val(mb, theirs, "ame_x100", v, "estimate")


def test_planned_fits_share_one_sample():
    n = {k: mval(k, "n", "fit") for k in ("E1_cs", "E10", "R1", "I_AV", "I_TERM", "I_SIZE", "R_NOPERIOD", "R_NOPROD", "R_MONTHFE", "R_PRODQTR")}
    assert len(set(n.values())) == 1 and int(n["E10"]) == len(fit_e.complete_index(b4.derive(frame()[0].copy()), batch3.E10))
    for k in n:
        assert mval(k, "sample_vs_baseline") == "equal" and mval(k, "role") == "planned"
    assert not [r for r in built()["models.csv"] if r[3] == "sample_mismatch"]
    assert mval("R_NMS", "n", "fit") == mval("R_NMS_E10cs", "n", "fit") and mval("R_DROP", "n", "fit") == mval("R_DROP_E10cs", "n", "fit")
    for k in ("R_LEVEL1", "R_ISSUEN10", "R_NO_T3", "R_TRIM"):
        assert mval(k, "sample_vs_baseline") == "subset" and int(mval(k, "n", "fit")) < int(n["E10"]), k
    assert mval("E10", "n", "fit") == mval("E10", "n_baseline_rows")


def test_models_are_written_from_their_specs():
    m = built()["models.csv"]
    assert mval("E10", "formula") == "LAPSE_90 ~ IG_EFF + RG + NG2_BAND + LOG_AV + " + " + ".join(f"C({c})" for c in fit_e.CAT)
    assert mval("E10", "fixed_effects") == "PRODUCT|OOS_QUARTER" and mval("E10", "weights") == "none" and mval("E10", "cluster_primary") == "OOS_MONTH" and mval("E10", "cluster_check") == "COHORT"
    assert mval("E10", "window_days") == "90" and mval("E10", "rate_terms") == "IG_EFF|RG|NG2_BAND" and mval("E10", "filter_text") == "NM2_BAND_LEVEL is not null"
    assert mval("I_AV", "interactions") == "RG:AVBAND|NG2_BAND:AVBAND" and mval("R_NO_T3", "filter_text") == "NM2_BAND_LEVEL is not null|SURRENDER_CHARGE_PERIOD <> 3"
    assert mval("R_MONTHFE", "fixed_effects") == "PRODUCT|OOS_MONTH" and "PROD_QTR" in mval("R_PRODQTR", "fixed_effects") and mval("S_TERM=3", "role") == "planned"
    assert mval("X_QUAD", "role") == "exploratory" and mval("X_QUAD", "group") == "nonlinear"
    assert {r[0] for r in m if r[3] == "status"} == {r[0] for r in m if r[1] == "spec"}  # one status per model, fitted or not
    assert all(mval(k, "version") == b4.VERSION for k in ("E10", "X_QUAD"))
    t = built()["terms.csv"]
    tv = lambda model, term, metric: val(t, model, term, [r[2] for r in t if r[0] == model and r[1] == term][0], metric)
    assert tv("X_QUAD", "NGB_SQ", "formula") == bf.FEATS["NGB_SQ"]["formula"] and tv("X_QUAD", "NGB_SQ", "role") == "rate_term" and tv("E10", "RG", "status") == "kept"
    assert tv("E10", "PRODUCT=" + next(r[1].split("=")[1] for r in t if r[0] == "E10" and r[1].startswith("PRODUCT=")), "role") == "fixed_effect"
    assert tv("I_AV", "RG:AVBAND=2_25k_to_50k", "role") == "rate_interaction" and tv("I_AV", "RG:AVBAND=2_25k_to_50k", "reference") == "1_lt_25k"
    term = next(r[1] for r in t if r[0] == "E10" and r[1].startswith("TERM="))
    assert tv("E10", "AGEBAND=1_lt_60", "reference") == "4_70_to_74" and tv("E10", term, "role") == "control_level"
    assert tv("X_RxPERIOD", "OOS_YEAR=2023", "status") == "absorbed"  # spanned by the quarter fixed effects; the interactions stay
    assert tv("X_RxPERIOD", "RG:OOS_YEAR=2023", "status") == "kept"


def test_unsupported_and_skipped_fits_are_recorded_and_the_run_goes_on():
    df, _ = frame()
    t = b4.build(df.assign(NG2_BAND=0.5, NG2=0.5))  # the gap is a multiple of the constant: absorbed, so every model with it is unsupported
    st = lambda k: val(t["models.csv"], k, "fit", "", "status")
    assert st("E10") == "rate_absorbed" and st("E1_cs") == "ok" and st("I_AV") == "rate_absorbed"
    assert val(t["effects.csv"], "SLOPE", "E10", "R_alone|ALL", "status") == "unsupported_fit_rate_absorbed"
    assert val(t["terms.csv"], "E10", "NG2_BAND", "NG2_BAND", "status") == "absorbed"  # the term table says why
    assert val(t["scenarios.csv"], "SCENARIOS", "E10", "", "status") == "unsupported_fit_rate_absorbed"
    assert val(t["effects.csv"], "SLOPE", "E1_cs", "R_alone|ALL", "n") and not [r for r in t["effects.csv"] if r[1] == "E10" and r[3] == "estimate"]
    assert not [r for r in t["models.csv"] if r[3] == "postfit_error"], [r for r in t["models.csv"] if r[3] == "postfit_error"]
    for spec_row in [r for r in t["models.csv"] if r[1] == "spec" and r[3] == "role"]:
        assert any(r[0] == spec_row[0] and r[3] == "status" for r in t["models.csv"]), spec_row
    # skipped subgroups: recorded with their n, no estimate, and the pooled tests say fewer than 2 groups
    s = b4.build(df, het_min=10**9)
    assert val(s["models.csv"], "S_TERM=3", "fit", "", "status") == "skipped_lt_1000000000" and not [r for r in s["effects.csv"] if r[1] == "S_TERM=3"]
    assert val(s["effects.csv"], "SLOPE", "I_AV", "R_alone|AVBAND=1_lt_25k", "status") == "skipped_lt_1000000000"
    assert val(s["effects.csv"], "OMNIBUS", "I_AV", "R_alone|AVBAND|slope_equality", "status") == "fewer_than_2_groups"
    assert {r[4] for r in s["diagnostics.csv"] if r[3] == "weak_support"} == {"1"}
    # a subgroup with too few events is skipped too, never fitted
    ev = df.copy()
    ev["LAPSE_90"] = np.where(ev["SURRENDER_CHARGE_PERIOD"] == 3, 0.0, ev["LAPSE_90"])
    e = b4.build(ev)
    assert val(e["models.csv"], "S_TERM=3", "fit", "", "status") == "skipped_few_events"


def test_curves_and_support_rule():
    t = built()["curves.csv"]
    assert {r[1] for r in t} == {"E10", "R1", "I_AV", "X_QUAD", "X_HINGE", "X_NEGPOS", "X_BELOW"}
    assert {r[2].split("|")[0] for r in t if r[1] == "I_AV"} >= {"ALL", "AVBAND=1_lt_25k"}
    for bp in b4.CURVE_BP:
        col = f"ALL|shift_{bp}bp"
        assert val(t, "CURVE", "E10", col, "status") in ("ok", "unsupported_extrapolation")
    share = {bp: float(val(t, "CURVE", "E10", f"ALL|shift_{bp}bp", "support_share")) for bp in b4.CURVE_BP}
    assert share[0] >= 0.9 and share[0] >= max(share[-100], share[100]) and share[-100] < share[0]
    assert float(val(t, "CURVE", "E10", "ALL|shift_0bp", "ci_low")) < float(val(t, "CURVE", "E10", "ALL|shift_0bp", "predicted_lapse")) < float(val(t, "CURVE", "E10", "ALL|shift_0bp", "ci_high"))
    pred = [float(r[4]) for bp in b4.CURVE_BP for r in t if r[1] == "E10" and r[2] == f"ALL|shift_{bp}bp" and r[3] == "predicted_lapse"]
    assert len(pred) >= 3 and pred == sorted(pred, reverse=True)  # supported points only; the gap coefficients are negative
    spec, st = one_fit("E10")
    tight = {"RG": (st["d"]["RG"].median() - 0.01, st["d"]["RG"].median() + 0.01), "NG2_BAND": (-9.0, 9.0)}
    c = b4.curves("E10", spec, st, tight, batch3.HET_MIN)
    assert val(c, "CURVE", "E10", "ALL|shift_0bp", "status") == "unsupported_extrapolation" and not [r for r in c if r[2] == "ALL|shift_0bp" and r[3] == "predicted_lapse"]


def test_support_and_diagnostics_tables():
    t = built()["diagnostics.csv"]
    sup = [r for r in t if r[0] == "SUPPORT"]
    items = {r[1] for r in sup}
    assert "ALL" in items and {"OOS_YEAR=2022", "OOS_YEAR=2023", "TERM=3", "TERM=5"} <= items and any(i.startswith("PRODUCT=") for i in items) and any(i.startswith("OOS_YEAR=2022|PRODUCT=") for i in items)
    g = lambda item, m: val(sup, "SUPPORT", item, "", m)
    assert int(g("ALL", "n")) == int(mval("E10", "n", "fit")) and g("ALL", "independent_decisions") == "not_established" and int(g("ALL", "n_cohorts")) <= 40
    assert int(g("ALL", "n_cohort_rate_offers")) >= int(g("ALL", "n_cohorts")) and int(g("ALL", "distinct_R")) > 100
    assert float(g("ALL", "within_cell_sd_R")) > 0 and float(g("ALL", "within_cell_sd_NB")) > 0 and abs(float(g("ALL", "corr_within_R_NB"))) <= 1
    assert float(g("ALL", "within_cell_sd_R")) <= float(g("ALL", "sd_R")) + 1e-9
    assert g("ALL", "weak_support") == "0" and g("ALL", "weak_reason") == ""
    weak = [i for i in items if i.startswith("AVBAND=") and g(i, "weak_support") == "1"]
    assert weak and "n_lt_2000" in g(weak[0], "weak_reason")  # the top band of the simulation is under 2,000 units
    fit = [r for r in t if r[0] == "FIT" and r[1] == "E10"]
    assert {r[3] for r in fit} == {"cond_scaled", "n_params", "events_per_param", "max_abs_corr_rate_terms", "cohort_se_ratio_max"} and float(val(fit, "FIT", "E10", "", "cond_scaled")) > 1
    cov = [r for r in built()["covariance.csv"] if r[0] == "E10" and r[3] == "cov"]
    assert {r[1] for r in cov} == {"IG_EFF", "RG", "NG2_BAND"} and any(r[1] == "RG" and r[2] == "NG2_BAND" for r in cov)


def test_subgroup_refits_and_robustness_run_with_effects():
    m, e = built()["models.csv"], built()["effects.csv"]
    ok = lambda k: mval(k, "status", "fit") == "ok"
    for k in ("S_TERM=3", "S_TERM=5", "S_AVBAND=1_lt_25k", "R_NOPERIOD", "R_NOPROD", "R_MONTHFE", "R_PRODQTR", "R_LEVEL1", "R_ISSUEN10", "R_NO_T3", "R_TRIM", "R_NMS", "R_DROP", "X_NEGPOS",
              "X_QUAD", "X_HINGE", "X_BELOW", "X_REL", "X_RATIO", "X_IGxNGB", "X_DROPxNGB", "X_RxNB", "X_RxPERIOD", "X_RxCHANNEL", "X_RxAGE", "X_RxQ", "I_TERM", "I_SIZE", "I_AV", "R1", "E1_cs"):
        assert ok(k), (k, [r for r in m if r[0] == k and r[3] in ("status", "error")])
        assert val(e, "SLOPE", k, "R_alone|ALL", "status") in ("ok", "nonsmooth_see_scenarios"), k
    assert [r for r in m if r[0] == "S_AVBAND=4_100k_to_250k" and r[3] == "status"][0][4].startswith("skipped_lt_")  # the top band is under het_min units
    assert float(val(e, "SLOPE", "S_TERM=3", "R_alone|ALL", "estimate")) < 0 and float(val(e, "SLOPE", "R_NO_T3", "R_alone|ALL", "estimate")) < 0
    assert mval("S_OOS_YEAR=2022", "role") == "exploratory" and mval("R_NO_T3", "group") == "robustness"
    assert mval("X_NEGPOS", "rate_terms") == "IG_EFF|RG|POS_NGB|NEG_NGB"
    assert not [r for r in m if r[3] == "postfit_error"], [r for r in m if r[3] == "postfit_error"]
    # the categorical interaction fits carry their group slopes and an omnibus test
    for k, c in (("X_RxPERIOD", "OOS_YEAR"), ("X_RxQ", "Q_NQ_IND"), ("X_RxCHANNEL", "CHANNEL"), ("X_RxAGE", "AGEBAND")):
        assert [r for r in e if r[0] == "OMNIBUS" and r[1] == k and r[2] == f"{c}|coef_interactions"], k


def test_focus_extension_of_fit_e_keeps_old_behaviour():
    df, _ = frame()
    d = df.assign(IG2=2 * df["IG_EFF"])
    base = {**batch3.E10, "lin": ["IG_EFF", "RG", "NG2_BAND", "LOG_AV", "IG2"], "rows": None}
    assert fit_e.is_rate("IG2", base) is False and fit_e.is_rate("IG_EFF", base) and fit_e.is_rate("RG:TERM=5", {**base, "focus": ("RG",)}) and not fit_e.is_rate("RG:TERM=5", base)
    _, m, _ = fit_e.fit_one(d, "A", base)
    assert [r[4] for r in m if r[3] == "status"] == ["ok"] and any(r[3] == "absorbed_columns" and r[4] == "1" for r in m)  # silently dropped, as before
    _, m, _ = fit_e.fit_one(d, "B", {**base, "focus": ("IG2",)})
    assert [r[4] for r in m if r[3] == "status"] == ["rate_absorbed"]  # now an unsupported estimate


def test_tables_are_five_text_columns_and_leak_nothing(tmp=None):
    df, _ = frame()
    before = df.copy()
    t = b4.build(df)
    assert df.equals(before) and list(df.columns) == list(before.columns)  # not changed in place
    want = {"models.csv", "terms.csv", "coefficients.csv", "covariance.csv", "effects.csv", "scenarios.csv", "curves.csv", "diagnostics.csv"}
    assert set(t) == want and all(t[k] for k in want)
    for k, rows in t.items():
        assert all(isinstance(r, tuple) and len(r) == 5 and all(isinstance(c, str) for c in r) for r in rows), k
    metrics = {r[3] for rows in t.values() for r in rows}
    assert not {"min", "max", "minimum", "maximum"} & metrics
    flat = " ".join(" ".join(r) for rows in t.values() for r in rows)
    assert "POLICY_NUM" not in flat and "coh" not in flat.replace("cohort", "")  # no cohort label, no key
    with tempfile.TemporaryDirectory() as tmp:
        path = fit_e.write_zip(os.path.join(tmp, "x.zip"), t)
        with zipfile.ZipFile(path) as z:
            assert set(z.namelist()) == want and z.read("effects.csv").decode().startswith(",".join(fit_e.LAYOUT))
