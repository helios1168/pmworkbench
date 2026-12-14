"""
test_b4_features.py -- `tools/b4_features.py` on simulated data (test_batch3.sim3 with consistent rate algebra), no database.

Checked: the dictionary (six rates, all 15 oriented differences with their existing names, every listed transform, controls, outcomes, 5-tuples of
strings), the identities (the six existing names against the rates; a perturbed column is counted), safe ratios and the hinge, fixed bins and tail
pooling, observed counts (bins sum to the units, splits sum to ALL, rates equal pandas, exchange / cash denominators = non-qualified units with a value,
the small-cell rule), heatmap counts, missing / all-null / tiny / empty inputs (recorded, not crashed), support (cohort counts, cells, within-cell share,
constant-in-cell variables, term 3), no minimum / maximum / cohort label / record key in any row, the frame is not changed, the output is repeatable.
Run: `uv run --no-project --python <venv python> --with duckdb --with statsmodels --with scipy python tests/run_all.py -k test_b4_features`.
"""
from __future__ import annotations

import os
import re
import sys

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "tools"))
sys.path.insert(0, HERE)
import b4_features as bf  # noqa: E402
import batch3  # noqa: E402
import test_batch3 as tb  # noqa: E402

_cache = {}


def fixture(n=4000, seed=5):
    """A fresh batch3.prepare frame with consistent rate algebra: TI = I - IG_EFF, TR = R - RG, N = R - NG2, NB = R - NG2_BAND (non-constant TI, TR)."""
    raw = tb.sim3(n, seed)
    rng = np.random.default_rng(seed)
    ti, tr = 2 + rng.normal(0, 0.4, n), 2.5 + rng.normal(0, 0.4, n)
    raw["TSY_AT_TERM_AT_RATE_EFF"] = ti
    raw["POLICY_INITIAL_CREDITING_RATE"] = raw["IG_EFF"] + ti
    raw["TSY_1Y_AT_OOS"] = tr
    raw["POLICY_RENEWAL_CREDITING_RATE"] = raw["RG"] + tr
    raw["NM2_RATE"] = raw["POLICY_RENEWAL_CREDITING_RATE"] - raw["NG2"]
    raw["NM2_BAND_RATE"] = raw["POLICY_RENEWAL_CREDITING_RATE"] - raw["NG2_BAND"]
    df = batch3.prepare(raw)
    df["TSY_AT_TERM_AT_RATE_EFF"] = pd.to_numeric(df["TSY_AT_TERM_AT_RATE_EFF"])
    return df


def built():
    if "b" not in _cache:
        df = fixture()
        before = df.copy()
        _cache["b"] = (df, bf.build(df))
        assert df.equals(before) and list(df.columns) == list(before.columns)  # not changed
    return _cache["b"]


def idx(rows):
    out = {}
    for r in rows:
        assert len(r) == 5 and all(isinstance(c, str) for c in r), r
        assert r[:4] not in out, r
        out[r[:4]] = r[4]
    return out


def mini(**over):
    """The smallest valid frame: 2 products x 2 quarters, 3 cohorts, term 3 and 5; rates consistent."""
    n = 80
    rng = np.random.default_rng(1)
    d = pd.DataFrame({
        "PRODUCT": np.where(np.arange(n) % 2 == 0, "pA", "pB"), "TERM": np.where(np.arange(n) % 4 < 2, "3", "5"),
        "OOS_QUARTER": np.where(np.arange(n) % 8 < 4, "2022Q1", "2022Q2"), "OOS_YEAR": "2022", "OOS_MONTH": "202201",
        "COHORT": np.array(["c0", "c1", "c2"])[np.arange(n) % 3], "Q_NQ_IND": np.where(np.arange(n) % 3 == 0, "N", "Q"),
        "AVBAND": "1_lt_25k", "LAPSE_90": (rng.random(n) < 0.3).astype(float), "EXCHANGE_90": 0.0, "CASH_90": 0.0,
        "POLICY_RENEWAL_CREDITING_RATE": 3 + rng.normal(0, 0.3, n), "POLICY_INITIAL_CREDITING_RATE": 4.0, "TSY_1Y_AT_OOS": np.where(np.arange(n) % 8 < 4, 1.0, 2.0),
        "TSY_AT_TERM_AT_RATE_EFF": 1.5, "NM2_RATE": 2.9, "NM2_BAND_RATE": 2.8})
    for k, v in over.items():
        d[k] = v
    return d


def test_dictionary():
    _, out = built()
    assert set(out) == {"features.csv", "observed.csv", "support.csv"}
    for rows in out.values():
        assert rows and all(len(r) == 5 and all(isinstance(c, str) for c in r) for r in rows)
    f = idx(out["features.csv"])
    feats = {r[1] for r in out["features.csv"] if r[0] == "FEATURE"}
    for k, c in (("R", "POLICY_RENEWAL_CREDITING_RATE"), ("I", "POLICY_INITIAL_CREDITING_RATE"), ("NB", "NM2_BAND_RATE"), ("N", "NM2_RATE"), ("TR", "TSY_1Y_AT_OOS"),
                 ("TI", "TSY_AT_TERM_AT_RATE_EFF")):
        assert f[("FEATURE", k, c, "kind")] == "raw_rate"
    diffs = [r[1] for r in out["features.csv"] if r[0] == "FEATURE" and r[3] == "kind" and r[4] == "difference"]
    assert len(diffs) == 15 == len(set(diffs))
    pairs = {f[("FEATURE", d, next(c for (s, i, c, m) in f if s == "FEATURE" and i == d and m == "kind"), "pair")] for d in diffs}
    assert len(pairs) == 15 and all(bf.ORDER.index(p.split("-")[0]) < bf.ORDER.index(p.split("-")[1]) for p in pairs)  # first minus second, no pair twice
    assert {"DROP", "NG2_BAND", "NG2", "RG", "IG_EFF", "NMS_BAND", "D_R_TI", "D_TR_TI", "DG"} <= feats
    assert {"ABS_NGB", "POS_NGB", "NEG_NGB", "REL_DROP", "R_OVER_NB", "BELOW_NB", "NGB_SQ", "NGB_HINGE", "IG_X_NGB", "DROP_X_NGB", "R_X_NB"} <= feats
    assert len(feats) == 6 + 15 + 1 + 11
    ctl = {r[1] for r in out["features.csv"] if r[0] == "CONTROL"}
    assert {"LOG_AV", "AVBAND", "AGEBAND", "TERM", "PRODUCT", "CHANNEL", "COHORT", "OOS_MONTH", "NM2_MATCH_LEVEL", "NM2_ISSUE_N", "DEATH_90", "NM2_PLAN_CANDIDATES"} <= ctl
    assert {r[1] for r in out["features.csv"] if r[0] == "OUTCOME"} == set(bf.OUTCOMES)
    cn = [r for r in out["features.csv"] if r[0] == "FEATURE" and r[1] == "N" and r[3] == "limitation"]
    assert cn and "proxy" in cn[0][4] and "30" in cn[0][4]  # the new-money proxy limits stay visible
    assert f[("CONTROL", "AGEBAND", "OWNER_DATE_OF_BIRTH|POLICY_OUT_OF_SURRENDER_DATE", "reference_all_units")] == "4_70_to_74"
    assert f[("CONTROL", "NM2_PLAN_CANDIDATES", "NM2_PLAN_CANDIDATES", "status")] == "unavailable_missing_column"  # a candidate, not pulled


def test_identities_and_transforms():
    df, out = built()
    V, st = bf.evaluate(df)
    assert not any(st.values())
    for (a, b), fid in bf.EXISTING.items():
        assert np.allclose(V[a] - V[b], df[fid], equal_nan=True), fid
    assert np.allclose(V["D_R_TI"], V["R"] - V["TI"]) and np.allclose(V["DG"], V["RG"] - V["IG_EFF"], equal_nan=True)
    s = idx(out["support.csv"])
    for fid in bf.EXISTING.values():
        assert s[("CHECK", f"identity_{fid}", next(k[2] for k in s if k[1] == f"identity_{fid}"), "units_differing")] == "0"
    bad = df.copy()
    bad.loc[bad.index[:7], "RG"] += 1
    s2 = idx(bf.build(bad)["support.csv"])
    assert s2[("CHECK", "identity_RG", "R-TR", "units_differing")] == "7"
    ng = V["NG2_BAND"]
    assert np.allclose(V["ABS_NGB"], ng.abs(), equal_nan=True) and np.allclose(V["POS_NGB"] + V["NEG_NGB"], ng, equal_nan=True)
    assert np.allclose(V["NGB_HINGE"], np.maximum(ng + 1, 0), equal_nan=True) and np.allclose(V["NGB_SQ"], ng ** 2, equal_nan=True)
    assert ((V["BELOW_NB"] == 1) == (ng < 0))[ng.notna()].all() and V["BELOW_NB"][ng.isna()].isna().all()
    assert np.allclose(V["IG_X_NGB"], V["IG_EFF"] * ng, equal_nan=True) and np.allclose(V["R_X_NB"], V["R"] * V["NB"], equal_nan=True)
    d = mini()
    d.loc[0, "POLICY_INITIAL_CREDITING_RATE"] = 0.3  # under REL_FLOOR: ratio null, guarded
    d.loc[1, "NM2_BAND_RATE"] = 0.0
    V2, _ = bf.evaluate(d)
    assert np.isnan(V2["REL_DROP"][0]) and np.isnan(V2["R_OVER_NB"][1]) and np.isfinite(V2["REL_DROP"][2]) and np.isfinite(V2["R_OVER_NB"][2])
    assert np.isclose(V2["R_OVER_NB"][2], d["POLICY_RENEWAL_CREDITING_RATE"][2] / 2.8)
    assert idx(bf.build(d)["features.csv"])[("FEATURE", "REL_DROP", bf.FEATS["REL_DROP"]["src"], "n_guarded")] == "1"


def test_bins_fixed_and_pooled():
    spec = ("range", 0.0, 6.0, 0.5)
    x = np.concatenate([np.full(300, 2.2), np.full(300, 3.7), np.full(150, 0.5), np.full(40, 9.0), np.full(30, 6.0), np.full(20, -3.0), np.full(5, np.nan)])
    codes, bins = bf.make_bins(x, spec)
    # thin tails (< 100) merge inward: below-range + 0.5 -> '<1.00' (150 + 20 + empty bin), 9.0 / 6.0 -> '>=3.50' with the 3.7s
    assert [b["label"] for b in bins] == ["<1.00", "1.00", "1.50", "2.00", "2.50", "3.00", ">=3.50"]
    assert (codes == -1).sum() == 5 and len(codes) == len(x)
    assert np.bincount(codes[codes >= 0]).tolist() == [170, 0, 0, 300, 0, 0, 370]
    assert bins[0]["lo"] is None and bins[0]["hi"] == 1.0 and bins[-1]["hi"] is None and bins[-1]["lo"] == 3.5 and bins[3]["lo"] == 2.0 and bins[3]["hi"] == 2.5
    # 0.5 is in the closed bin whose lower edge is 0.50, never below it
    c2, b2 = bf.make_bins(np.array([0.5] * 120 + [0.49] * 120), spec)
    assert [b["label"] for b in b2] == ["<0.50", ">=0.50"] and set(c2[:120]) == {1} and set(c2[120:]) == {0}
    one, ob = bf.make_bins(np.array([1.0, 2.0, 3.0]), spec)  # too thin everywhere: one pooled bin
    assert [b["label"] for b in ob] == ["all"] and (one == 0).all()
    e, eb = bf.make_bins(np.array([np.nan, np.nan]), spec)
    assert (e == -1).all() and len(eb) == 1
    lv, lb = bf.make_bins(np.array([0.0, 1.0, 1.0, np.nan]), ("levels",))
    assert [b["label"] for b in lb] == ["0", "1"] and lv.tolist() == [0, 1, 1, -1]


def test_observed_counts():
    df, out = built()
    o = idx(out["observed.csv"])
    V, _ = bf.evaluate(df)
    codes, bins = bf.make_bins(V["R"].to_numpy(float), bf.FEATS["R"]["bins"])
    lab = np.array([b["label"] for b in bins] + ["null"], dtype=object)[codes]
    y = df["LAPSE_90"].astype(float)
    nq = df["Q_NQ_IND"] == "N"
    tot_n = tot_e = 0
    for b in set(lab):
        m = lab == b
        n = int(y[m].notna().sum())
        key = ("OBS_ALL", f"R|all|{b}", "LAPSE_90")
        assert int(o[key + ("n",)]) == n
        tot_n += n
        tot_e += int(o[key + ("events",)]) if n >= 10 else 0
        if n >= 10:
            assert abs(float(o[key + ("rate",)]) - y[m].mean()) < 1e-5
        else:
            assert (key + ("rate",)) not in o and o[key + ("status",)] == "suppressed_small_cell"
        for oc, c in (("EXCH_90_NQ", "EXCHANGE_90"), ("CASH_90_NQ", "CASH_90")):  # denominator = non-qualified units with a value
            k2 = ("OBS_ALL", f"R|all|{b}", oc, "n")
            assert int(o.get(k2, 0)) == int((m & nq & df[c].notna()).sum())
    assert tot_n == int(y.notna().sum())
    for sp in ("AVBAND", "TERM", "OOS_YEAR"):  # a split partitions ALL: n sums
        for b in set(lab):
            s = sum(int(v) for (sec, item, c, mt), v in o.items() if sec == f"OBS_{sp}" and item.startswith("R|") and item.endswith(f"|{b}") and c == "LAPSE_90" and mt == "n")
            assert s == int(o[("OBS_ALL", f"R|all|{b}", "LAPSE_90", "n")]), (sp, b)
    assert ("OBS_ALL", "BELOW_NB|all|1", "LAPSE_90", "n") in o and any(k[0] == "OBS_TERM" and k[1].startswith("RG|3|") for k in o)
    assert any(k[0] == "OBS_AVBAND" and k[1].startswith("D_R_TI|6_1m_plus|") for k in o) or any(k[0] == "OBS_AVBAND" and k[1].startswith("D_R_TI|") for k in o)


def test_heat_counts():
    df, out = built()
    o = idx(out["observed.csv"])
    V, _ = bf.evaluate(df)
    for x, y in bf.HEAT:
        m = V[x].notna() & V[y].notna() & df["LAPSE_90"].notna()
        got = sum(int(v) for (sec, item, c, mt), v in o.items() if sec == "HEAT" and item.startswith(f"{x}:{y}|") and c == "LAPSE_90" and mt == "n")
        assert got == int(m.sum()), (x, y)
    assert len({k[1] for k in o if k[0] == "HEAT"}) > 20


def test_small_cell_rule():
    _, out = built()
    o = idx(out["observed.csv"])
    thin = [k for k, v in o.items() if k[3] == "n" and 0 < int(v) < 10]
    assert thin  # the simulation has thin cells in the splits
    for sec, item, col, _ in thin:
        assert o[(sec, item, col, "status")] == "suppressed_small_cell" and (sec, item, col, "events") not in o and (sec, item, col, "rate") not in o
    big = [k for k, v in o.items() if k[3] == "n" and int(v) >= 10]
    assert all((k[:3] + ("rate",)) in o for k in big)


def test_missing_inputs_degenerate_frames():
    df, _ = built()
    no_ti = df.drop(columns=["TSY_AT_TERM_AT_RATE_EFF"])
    out = bf.build(no_ti)
    f, s = idx(out["features.csv"]), idx(out["support.csv"])
    assert f[("FEATURE", "TI", "TSY_AT_TERM_AT_RATE_EFF", "status")] == "unavailable_missing_column"
    assert f[("FEATURE", "D_R_TI", bf.FEATS["D_R_TI"]["src"], "status")] == "unavailable_dependency"
    assert f[("FEATURE", "IG_EFF", bf.FEATS["IG_EFF"]["src"], "status")] == "ok"  # the pulled column exists
    assert s[("CHECK", "input_missing", "TSY_AT_TERM_AT_RATE_EFF", "status")] == "unavailable_missing_column"
    assert not any(r[1].startswith("TI|") or r[1].startswith("D_R_TI|") for r in out["observed.csv"])
    allnull = df.assign(POLICY_RENEWAL_CREDITING_RATE=np.nan)
    f2 = idx(bf.build(allnull)["features.csv"])
    assert f2[("FEATURE", "R", "POLICY_RENEWAL_CREDITING_RATE", "status")] == "unsupported_all_null" and f2[("FEATURE", "R", "POLICY_RENEWAL_CREDITING_RATE", "n_nonnull")] == "0"
    for frame in (df.iloc[:3], df.iloc[:0], mini().iloc[:9]):
        o = bf.build(frame)
        assert all(len(r) == 5 for rows in o.values() for r in rows) and o["features.csv"]
    assert idx(bf.build(df.iloc[:0])["support.csv"])[("CHECK", "units", "", "n")] == "0"
    try:
        bf.build(df.drop(columns=["COHORT"]))
        raise AssertionError("a missing structural column must raise")
    except ValueError as e:
        assert "COHORT" in str(e)


def test_support_cells_cohorts_term3():
    d = mini()
    s = idx(bf.build(d)["support.csv"])
    cells = d.groupby(["PRODUCT", "TERM", "OOS_QUARTER"])
    assert int(s[("SUPPORT_QUARTER", "ALL", "", "n_cells")]) == cells.ngroups
    assert int(s[("SUPPORT_LEVEL", "ALL", "", "n_cohort_labels")]) == 3
    assert int(s[("SUPPORT_LEVEL", "ALL", "", "n_cohort_rate_pairs")]) == d[["COHORT", "POLICY_RENEWAL_CREDITING_RATE"]].round(4).drop_duplicates().shape[0]
    assert int(s[("SUPPORT_LEVEL", "TERM=3", "", "n")]) == int((d["TERM"] == "3").sum()) and s[("CHECK", "term_3_units", "TERM", "n")] == str(int((d["TERM"] == "3").sum()))
    assert any(k[0] == "CELL_QUARTER" and k[1].startswith("TERM=3|OOS_QUARTER=2022Q1|PRODUCT=") for k in s)
    # TR is one value inside each (product, term, quarter) cell but moves across quarters; R varies inside the cell
    assert float(s[("SUPPORT_QUARTER", "ALL", "TR", "const_unit_share")]) == 1.0 and float(s[("SUPPORT_QUARTER", "ALL", "TR", "within_share")]) == 0.0
    assert float(s[("SUPPORT_QUARTER", "ALL", "TR", "period_mean_sd")]) > 0.5 and float(s[("SUPPORT_MONTH", "ALL", "TR", "within_share")]) > 0.0
    assert 0.9 < float(s[("SUPPORT_QUARTER", "ALL", "R", "within_share")]) <= 1.0 and float(s[("SUPPORT_QUARTER", "ALL", "R", "const_unit_share")]) == 0.0
    assert float(s[("SUPPORT_QUARTER", "ALL", "I", "const_unit_share")]) == 1.0 and ("SUPPORT_QUARTER", "ALL", "I", "within_share") not in s  # constant: no share
    # brute force within-cell sd of R
    r = d["POLICY_RENEWAL_CREDITING_RATE"]
    ss = ((r - r.groupby([d["PRODUCT"], d["TERM"], d["OOS_QUARTER"]]).transform("mean")) ** 2).sum()
    assert abs(float(s[("SUPPORT_QUARTER", "ALL", "R", "within_sd")]) - np.sqrt(ss / (len(d) - cells.ngroups))) < 1e-5
    assert abs(float(s[("SUPPORT_QUARTER", "ALL", "R", "within_share")]) - ss / ((r - r.mean()) ** 2).sum()) < 1e-5
    # a cell with one cohort label is weak
    d2 = d.assign(COHORT="only")
    s2 = idx(bf.build(d2)["support.csv"])
    assert all(v == "1" for k, v in s2.items() if k[0] == "CELL_QUARTER" and k[3] == "weak_support")
    assert int(s2[("SUPPORT_LEVEL", "ALL", "", "n_cohort_labels")]) == 1
    # a thin cell is n only
    d3 = d.copy()
    d3.loc[d3.index[:4], "OOS_QUARTER"] = "2023Q1"
    s3 = idx(bf.build(d3)["support.csv"])
    k = next(k for k in s3 if k[0] == "CELL_QUARTER" and "2023Q1" in k[1] and k[3] == "n")
    assert s3[k[:3] + ("status",)] == "suppressed_small_cell" and not any(x[:2] == k[:2] and x[2] == "R" for x in s3)


def test_cell_quarter_per_variable_n_and_gate():
    d = mini()  # 8 cells of 10 units; cell A = units 0, 8, ...; cell B = units 1, 9, ...
    a, b = d.index[d.index % 8 == 0], d.index[d.index % 8 == 1]
    d.loc[a.append(b), "NM2_BAND_RATE"] = np.nan
    d.loc[a[:2], "NM2_BAND_RATE"] = [2.7, 2.9]  # cell A: 2 of 10 valid NB; cell B: none
    s = idx(bf.build(d)["support.csv"])
    cell = lambda u: f"TERM={d.at[u[0], 'TERM']}|OOS_QUARTER={d.at[u[0], 'OOS_QUARTER']}|PRODUCT={d.at[u[0], 'PRODUCT']}"
    for u, nb_n in ((a, "2"), (b, "0")):
        it = cell(u)
        assert s[("CELL_QUARTER", it, "", "n")] == "10" and ("CELL_QUARTER", it, "", "n_cohort_labels") in s  # whole-cell n and stats kept
        assert s[("CELL_QUARTER", it, "NB", "n")] == nb_n  # per-variable n = finite contributors
        assert not any(k[:3] == ("CELL_QUARTER", it, "NB") and k[3] in ("distinct", "sd") for k in s)  # suppressed, not a 10-unit sd
        assert s[("CELL_QUARTER", it, "NB", "status")] == ("suppressed_small_cell" if nb_n == "2" else "no_values")
        assert s[("CELL_QUARTER", it, "R", "n")] == "10" and ("CELL_QUARTER", it, "R", "sd") in s and ("CELL_QUARTER", it, "R", "distinct") in s  # R still reported


def test_support_on_fixture():
    df, out = built()
    s = idx(out["support.csv"])
    assert int(s[("CHECK", "units", "", "n")]) == len(df)
    assert int(s[("SUPPORT_LEVEL", "ALL", "", "n_cohort_labels")]) == df["COHORT"].nunique()
    for lv in ("TERM=3", "TERM=5", "OOS_YEAR=2022", "OOS_YEAR=2023"):
        assert ("SUPPORT_LEVEL", lv, "", "n") in s and ("SUPPORT_MONTH", lv, "", "n_cells") in s
    ws = [float(v) for (sec, i, c, m), v in s.items() if m == "within_share"]
    assert ws and all(0 <= w <= 1 + 1e-9 for w in ws)
    cr = [float(v) for (sec, i, c, m), v in s.items() if m == "corr_within"]
    assert cr and all(-1 - 1e-9 <= v <= 1 + 1e-9 for v in cr)
    assert ("DIST", "R|all", "R", "p50") in s and ("DIST", "R|2022", "R", "mean") in s
    assert int(s[("DIST", "R|all", "R", "n_total")]) == len(df)


def test_no_min_max_label_or_key_and_repeatable():
    df, out = built()
    for rows in out.values():
        for sec, item, col, metric, value in rows:
            assert not re.search(r"(^|_)(min|max|minimum|maximum)(_|$)", metric), metric
            assert not re.search(r"coh\d", item + col + value) and "POLICY_NUM" not in item + col
    assert bf.build(df) == out  # no randomness


def test_derived_terms_have_bins_observed_rows_and_distributions():
    df, out = built()
    f, o, s = idx(out["features.csv"]), idx(out["observed.csv"]), idx(out["support.csv"])
    V, _ = bf.evaluate(df)
    for fid in ("NGB_SQ", "NGB_HINGE", "IG_X_NGB", "DROP_X_NGB", "R_X_NB"):
        src = bf.FEATS[fid]["src"]
        assert f[("FEATURE", fid, src, "graph")] == "1", fid
        bins = [k for k in f if k[0] == "BIN" and k[1].startswith(fid + "|") and k[3] == "n"]
        assert len(bins) >= 2 and sum(int(f[k]) for k in bins) == int(V[fid].notna().sum()), fid  # the bins partition the non-null units
        n = sum(int(v) for k, v in o.items() if k[0] == "OBS_ALL" and k[1].startswith(fid + "|all|") and k[2] == "LAPSE_90" and k[3] == "n")
        assert n == int(df["LAPSE_90"].notna().sum()), fid  # every unit is in a bin or the null label
        assert any(k[0] == "OBS_OOS_YEAR" and k[1].startswith(fid + "|") for k in o) and (("DIST", f"{fid}|all", fid, "p50") in s), fid
    assert not any(k[0] == "BIN" and k[1].startswith("NGB_SQ|") and k[3] == "bin_lo" and float(f[k]) < 0 for k in f)  # a square starts at 0
