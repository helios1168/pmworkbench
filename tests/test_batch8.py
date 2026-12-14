"""
test_batch8.py -- `tools/batch8.py` end to end on test_batch4's made-up pull, no database.

Checked: every exported level (all three axes, zero and nonzero, the two-gap rebuild) and the baseline against scoring each row independently on a frame whose
spread columns are rewritten and whose design is rebuilt by fit_e.design (probabilities, balance weighting, delta-method intervals by finite differences,
support share, rounding), the 50 bp bins, the disclosure rules and the failure controls (fatal data, failed fit, changed fitted rows, no supported level).
Run: `uv run --no-project --python <venv python> --with duckdb --with statsmodels --with scipy python tests/run_all.py -k test_batch8`
"""
from __future__ import annotations

import os
import sys
import tempfile
import zipfile

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "tools"))
sys.path.insert(0, HERE)
import batch3  # noqa: E402
import batch4  # noqa: E402
import batch8  # noqa: E402
import fit_e  # noqa: E402
import test_batch3 as tb3  # noqa: E402
import test_batch4 as tb4  # noqa: E402

AV = batch3.AV
_cache = {}


def raw8():
    """test_batch4's pull moved onto the grid's absolute levels (all identities kept): IG_EFF and the initial rate -2.5, the 1Y Treasury +5 so RG and
    RG - NG2_BAND move by -5."""
    raw = tb4.synth_raw()
    raw["IG_EFF"] = raw["IG_EFF"] - 2.5
    raw["POLICY_INITIAL_CREDITING_RATE"] = raw["POLICY_INITIAL_CREDITING_RATE"] - 2.5
    raw["RG"] = raw["RG"] - 5
    raw["TSY_1Y_AT_OOS"] = raw["TSY_1Y_AT_OOS"] + 5
    return raw


def run_to(raw, tmp, **kw):
    log = []
    path, status = batch8.run(raw, out_dir=tmp, log=log.append, **kw)
    return path, status, tb3.read_zip(path), log


def ok_run():
    if "ok" not in _cache:
        with tempfile.TemporaryDirectory() as tmp:
            path, status, z, _ = run_to(raw8(), tmp, synthetic=True)
            _cache["ok"] = (os.path.basename(path), status, z)
    return _cache["ok"]


def fitted():
    if "st" not in _cache:
        ck = batch4.Checks()
        d = batch8.build_frame(raw8(), ck)
        st = batch8.fit_r1(d, ck)
        assert st is not None and ck.status == "ok"
        _cache["st"] = st
    return _cache["st"]


def table(z, f):
    return {(r[0], r[1], r[2], r[3]): r[4] for r in z[f]}


def indep(st, axis, bp):
    """Mean p, its se (finite-difference gradient in the coefficients, full covariance), AV-weighted sum and its se, support share, by rewriting the spread
    columns of a copy of the fit rows and rebuilding the whole design."""
    f, b, cov, keep, spec = st["d"].copy(), st["b"], st["cov"], st["keep"], st["spec"]
    v = bp / 100
    M = f["RG"] - f["NG2_BAND"]
    lo_n, hi_n = f["NG2_BAND"].quantile(0.01), f["NG2_BAND"].quantile(0.99)
    if axis == "IG_EFF":
        lo, hi = f["IG_EFF"].quantile(0.01), f["IG_EFF"].quantile(0.99)
        f["IG_EFF"], inside = v, np.full(len(f), lo <= v <= hi)
    elif axis == "RG":
        lo, hi = f["RG"].quantile(0.01), f["RG"].quantile(0.99)
        f["RG"], f["NG2_BAND"] = v, v - M
        inside = (lo <= v <= hi) & (f["NG2_BAND"] >= lo_n).to_numpy() & (f["NG2_BAND"] <= hi_n).to_numpy()
    else:
        lo, hi = M.quantile(0.01), M.quantile(0.99)
        f["NG2_BAND"] = f["RG"] - v
        inside = (lo <= v <= hi) & (f["NG2_BAND"] >= lo_n).to_numpy() & (f["NG2_BAND"] <= hi_n).to_numpy()
    X = fit_e.design(f, spec)[0][:, keep]
    av, n = f[AV].to_numpy(float), len(f)
    out = {"share": float(np.mean(inside))}
    for tag, w in (("p", np.full(n, 1 / n)), ("av", av)):
        h, g = 1e-5, np.empty(len(b))
        for j in range(len(b)):
            e = np.zeros(len(b))
            e[j] = h
            g[j] = (w @ (1 / (1 + np.exp(-(X @ (b + e))))) - w @ (1 / (1 + np.exp(-(X @ (b - e)))))) / (2 * h)
        out[tag] = float(w @ (1 / (1 + np.exp(-(X @ b))))), float(np.sqrt(g @ cov @ g))
    return out


def close(a, b, tol=2e-5):
    return abs(float(a) - float(b)) <= tol * max(1.0, abs(float(b)))


def test_zip_shape_and_status():
    name, status, z = ok_run()
    assert status == "ok" and name.startswith("batch8_synthetic_") and name.endswith(".zip") and "FATAL" not in name and "INCOMPLETE" not in name
    assert list(z) == list(batch8.FILES)
    for rows in z.values():
        assert rows[0] == fit_e.LAYOUT and all(len(r) == 5 for r in rows)
    assert not any(r[3].lower() in ("min", "max") for rows in z.values() for r in rows[1:])
    mf = {(r[1], r[3]): r[4] for r in z["manifest.csv"] if r[0] == "MANIFEST"}
    assert mf[("run", "status")] == "ok" and mf[("run", "synthetic")] == "1"


def test_baseline_and_fit_identity():
    st = fitted()
    z = ok_run()[2]
    t = table(z, "levels.csv")
    d, X, b = st["d"], st["X"], st["b"]
    y, av, n = d["LAPSE_90"].to_numpy(float), d[AV].to_numpy(float), len(d)
    p0 = np.array([1 / (1 + np.exp(-(X[i] @ b))) for i in range(n)])  # row by row
    assert t[("BASELINE", "R1", "", "n")] == str(n) and t[("BASELINE", "R1", "", "events")] == str(int(y.sum()))
    assert t[("BASELINE", "R1", "", "clusters_oos_month")] == str(d["OOS_MONTH"].nunique())
    assert close(t[("BASELINE", "R1", "", "predicted_lapse")], p0.mean())
    for k, x, c in (("total_av", av.sum(), n), ("observed_lapsed_av", (av * y).sum(), int(y.sum())), ("expected_lapsed_av", (av * p0).sum(), n)):
        assert t[("BASELINE", "R1", "", k)] == batch3.av_sum(x, c), k
    full = batch8.build_frame(raw8(), batch4.Checks())
    assert d.index.is_unique and d.index.sort_values().equals(fit_e.complete_index(full, batch3.E10).sort_values())  # the fit rows are E10's complete rows
    assert (av >= 0).all() and np.isfinite(p0).all()


def test_levels_match_independent_row_scoring():
    st, z = fitted(), ok_run()[2]
    t = table(z, "levels.csv")
    n, seen = len(st["d"]), {"ok": 0, "unsupported": 0}
    for axis, (lo, hi) in batch8.GRID.items():
        pts = list(range(lo, hi + 1, 25))
        assert 0 in pts
        for bp in pts:
            col, ref = f"{bp}bp", indep(st, axis, bp)
            k = lambda m: t.get(("SCENARIO", axis, col, m))
            assert k("n") == str(n) and k("support_share") == f"{ref['share']:.4f}", (axis, bp)
            if ref["share"] < batch8.SUPPORT_SHARE:
                assert k("status") == "unsupported_extrapolation" and k("predicted_lapse") is None and k("at_risk_av") is None
                seen["unsupported"] += 1
                continue
            seen["ok"] += 1
            (p, sp), (a, sa) = ref["p"], ref["av"]
            z95 = batch8.Z95
            assert k("status") == "ok" and close(k("predicted_lapse"), p) and close(k("se"), sp, 1e-3), (axis, bp)
            assert close(k("ci_low"), p - z95 * sp, 1e-3) and close(k("ci_high"), p + z95 * sp, 1e-3)
            assert k("at_risk_av") == batch3.av_sum(a, n), (axis, bp)
            # an interval end sits within one rounding unit and 0.1% of the delta-method value
            for m, x in (("at_risk_av_ci_low", a - z95 * sa), ("at_risk_av_ci_high", a + z95 * sa)):
                assert abs(int(k(m)) - x) <= batch3.AV_UNIT / 2 + 1e-3 * abs(sa) + 1e-6 * abs(x), (axis, bp, m)
    assert seen["ok"] >= 3 and seen["unsupported"] >= 1, seen  # the synthetic grid has both kinds of point


def test_zero_is_parity_not_baseline():
    """A zero level sets the spread to zero for every row: not the baseline unless the spread is already zero."""
    st, t = fitted(), table(ok_run()[2], "levels.csv")
    base = float(t[("BASELINE", "R1", "", "predicted_lapse")])
    for axis in batch8.GRID:
        if t.get(("SCENARIO", axis, "0bp", "predicted_lapse")) is not None:
            assert not close(t[("SCENARIO", axis, "0bp", "predicted_lapse")], base, 1e-6), axis


def test_axes_rebuild_gap_consistently():
    """Design columns after a level: R moves RG and NG2_BAND = R - M together (M fixed); M moves NG2_BAND only; I moves IG_EFF only."""
    st = fitted()
    cols = batch8.columns(st, batch4.Checks())
    iI, iR, iN = cols
    I, R, M = batch8.spreads(st["d"])
    X, _ = batch8.point(st, cols, "RG", -75)
    assert np.allclose(X[:, iR], -0.75) and np.allclose(X[:, iN], -0.75 - M) and np.array_equal(X[:, iI], st["X"][:, iI])
    X, _ = batch8.point(st, cols, "NMS_BAND", 50)
    assert np.allclose(X[:, iN], R - 0.5) and np.array_equal(X[:, iR], st["X"][:, iR])
    X, _ = batch8.point(st, cols, "IG_EFF", 125)
    assert np.allclose(X[:, iI], 1.25) and np.array_equal(X[:, iN], st["X"][:, iN]) and np.array_equal(X[:, iR], st["X"][:, iR])
    assert not np.shares_memory(X, st["X"]) and np.array_equal(st["X"][:, iI], st["d"]["IG_EFF"].to_numpy(float))  # the stored design is not changed


def test_bins_match_independent_grouping():
    st, z = fitted(), ok_run()[2]
    t = table(z, "bins.csv")
    d = st["d"]
    y, av, n = d["LAPSE_90"].to_numpy(float), d[AV].to_numpy(float), len(d)
    p0 = 1 / (1 + np.exp(-(st["X"] @ st["b"])))
    I, R, M = batch8.spreads(d)
    for axis, x in (("IG_EFF", I), ("RG", R), ("NMS_BAND", M)):
        lo, hi = batch8.GRID[axis][0] / 100, batch8.GRID[axis][1] / 100
        edges = [lo + 0.5 * j for j in range(int(round((hi - lo) / 0.5)))]
        cells = {f"<{lo:.2f}": np.round(x, 4) < lo, f">={hi:.2f}": np.round(x, 4) >= hi}
        cells.update({f"{e:.2f}": (np.round(x, 4) >= e) & (np.round(x, 4) < e + 0.5) for e in edges})
        tot = 0
        for lab, m in cells.items():
            c = m.sum()
            tot += c
            sec = f"BIN_{axis}"
            if c == 0:
                assert (sec, lab, "", "n") not in t
                continue
            assert t[(sec, lab, "", "n")] == str(c), (axis, lab)
            if c < 10:
                assert t[(sec, lab, "", "status")] == "suppressed_small_cell" and (sec, lab, "", "total_av") not in t
                continue
            ev = int(y[m].sum())
            assert close(t[(sec, lab, "", "actual_lapse")], ev / c) and close(t[(sec, lab, "", "predicted_lapse")], p0[m].mean())
            assert t[(sec, lab, "", "total_av")] == batch3.av_sum(av[m].sum(), c)
            assert t[(sec, lab, "", "expected_lapsed_av")] == batch3.av_sum((av * p0)[m].sum(), c)
            assert t.get((sec, lab, "", "observed_lapsed_av")) == batch3.av_sum((av * y)[m].sum(), ev)
        assert tot == n  # additive groups: every fit row in exactly one bin
        assert sum(int(v) for (s, i, c_, m_), v in t.items() if s == f"BIN_{axis}" and m_ == "n") == n


def test_bin_disclosure_small_cells():
    x = np.concatenate([np.full(9, 0.1), np.full(12, 0.6), np.full(3, 5.0)])  # 9 and 3 units: small; the open top tail
    y = np.ones(len(x))
    rows = batch8.bin_rows("BIN_IG_EFF", x, y, np.full(len(x), 1e9), np.full(len(x), 0.5))
    got = {(r[1], r[3]): r[4] for r in rows}
    assert got[("0.00", "n")] == "9" and got[("0.00", "status")] == "suppressed_small_cell" and ("0.00", "total_av") not in got
    assert got[(">=2.00", "n")] == "3" and (">=2.00", "observed_lapsed_av") not in got
    assert got[("0.50", "n")] == "12" and got[("0.50", "total_av")] == str(12_000_000_000) and got[("0.50", "actual_lapse")] == "1"
    # fewer than MIN_N lapsed units: no observed lapsed AV even with n >= MIN_N
    rows = batch8.bin_rows("BIN_IG_EFF", np.full(20, 0.6), np.array([1.0] * 5 + [0.0] * 15), np.full(20, 1e9), np.full(20, 0.5))
    assert not any(r[3] == "observed_lapsed_av" for r in rows) and any(r[3] == "total_av" for r in rows)


def test_fatal_data_stops_with_manifest_only():
    with tempfile.TemporaryDirectory() as tmp:
        raw = raw8()
        _, status, z, _ = run_to(raw.drop(columns=["NM2_BAND_RATE"]), tmp)
        assert status == "fatal" and list(z) == list(batch8.FILES) and len(z["levels.csv"]) == 1 and len(z["bins.csv"]) == 1
        raw[AV] = raw[AV].astype(float)
        raw.loc[raw.index[0], AV] = -5.0
    with tempfile.TemporaryDirectory() as tmp:
        path, status, z, _ = run_to(raw, tmp)
        assert status == "fatal" and path.endswith("_FATAL.zip") and len(z["levels.csv"]) == 1
        assert any(r[3] == "result" and r[4] == "fail" and "opening_av" in r[2] for r in z["manifest.csv"])


def test_failed_fit_is_incomplete_without_raw_text():
    real = fit_e.fit_one
    fit_e.fit_one = lambda d, name, spec, store=None: ([], [(name, "fit", "", "status", "singular"), (name, "fit", "", "error", "SECRET_FIT_TEXT")], [])
    try:
        with tempfile.TemporaryDirectory() as tmp:
            path, status, z, log = run_to(raw8(), tmp)
            blob = b"".join(zipfile.ZipFile(path).read(n) for n in zipfile.ZipFile(path).namelist())
    finally:
        fit_e.fit_one = real
    assert status == "incomplete" and path.endswith("_INCOMPLETE.zip") and len(z["levels.csv"]) == 1
    assert b"SECRET_FIT_TEXT" not in blob and "SECRET_FIT_TEXT" not in " ".join(log)


def test_changed_fitted_rows_with_equal_counts_is_incomplete():
    """Identity, not just counts: a fit on a different set of rows (the recorded counts then describe the fitted rows) is refused."""
    real = fit_e.fit_one

    def other_rows(d, name, spec, store=None):
        common = spec["common"]
        swap = d.index.difference(common)[:1]  # one row in, one out, if the frame has a row outside E10's complete rows
        assert len(swap) == 1, "the synthetic frame needs a row outside the baseline sample"
        return real(d, name, {**spec, "common": common[1:].append(swap)}, store)
    fit_e.fit_one = other_rows
    try:
        with tempfile.TemporaryDirectory() as tmp:
            _, status, z, _ = run_to(raw8(), tmp)
    finally:
        fit_e.fit_one = real
    assert status == "incomplete" and any("sample_parity" in r[2] and r[4] == "fail" for r in z["manifest.csv"])
    assert len(z["levels.csv"]) == 1


def test_axis_without_supported_level_is_incomplete():
    old = batch8.SUPPORT_SHARE
    batch8.SUPPORT_SHARE = 1.1
    try:
        with tempfile.TemporaryDirectory() as tmp:
            _, status, z, _ = run_to(raw8(), tmp)
    finally:
        batch8.SUPPORT_SHARE = old
    assert status == "incomplete"
    assert not any(r[3] == "predicted_lapse" and r[0] == "SCENARIO" for r in z["levels.csv"]) and any(r[0] == "BASELINE" for r in z["levels.csv"])
    assert {r[1] for r in z["manifest.csv"] if r[0] == "RUN_CHECK" and r[2].startswith("axis_supported") and r[4] == "fail"} == {"failed_core"}


def test_input_checks_refuse_bad_inputs():
    st = fitted()
    ck = batch4.Checks()
    assert batch8.input_checks(st, ck) and ck.status == "ok"
    for bad in ({**st, "d": st["d"].assign(**{AV: st["d"][AV] * -1})}, {**st, "cov": st["cov"] * np.nan}):
        ck = batch4.Checks()
        assert not batch8.input_checks(bad, ck) and ck.status == "incomplete"
