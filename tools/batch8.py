"""Batch 8: the batch 4 R1 fit scored at absolute spread levels, one zip of aggregates.

    .\\.venv\\Scripts\\python.exe tools\\batch8.py

Same pull, preparation and R1 fit as batch4 (batch4.pull / prepare, b4_models.make_specs R1 on E10's complete index, month-clustered covariance), fitted once.
Writes data/safe/batch8_<yyyymmdd_HHMM>.zip (an existing name is never overwritten) with three members in fit_e's long layout SECTION, ITEM, COLUMN_NAME,
METRIC, VALUE (text): manifest.csv, levels.csv, bins.csv.
levels.csv   SECTION BASELINE, ITEM R1: n, events, clusters_oos_month, predicted_lapse (mean of the unaltered fitted probabilities) with se / ci, total_av,
             observed_lapsed_av, expected_lapsed_av (sum of opening AV x fitted probability; every dollar amount rounded to batch3.AV_UNIT by batch3.av_sum).
             SECTION SCENARIO, ITEM IG_EFF | RG | NMS_BAND, COLUMN_NAME '<bp>bp': every policy of the fit population is set to that absolute spread (bp / 100
             percentage points), the others held at their own values, all controls fixed. Spreads per policy: I = IG_EFF, R = RG, M = RG - NG2_BAND.
             R sets RG and rebuilds NG2_BAND = R - M; M sets NG2_BAND = R - M; I sets IG_EFF. Zero is parity with the benchmark, not an unchanged baseline.
             Grid 25 bp: IG_EFF -100..200, RG -400..100, NMS_BAND -200..200. Metrics: n, support_share, status (ok | unsupported_extrapolation), and for ok
             points predicted_lapse, se, ci_low, ci_high (delta method, full month-clustered covariance), at_risk_av, at_risk_av_ci_low / _high (independently
             rounded). support_share = rows whose set spread (and any gap rebuilt from it) lie inside R1's 1st-99th percentiles; below SUPPORT_SHARE no estimate.
             No row is dropped at any level. Scenarios are whole-book alternatives: never add one to another.
bins.csv     SECTION BIN_<axis>, ITEM '<lower edge in percentage points %.2f | <x | >=y>': observed 50 bp bins of the actual spread on the same fit
             population: n, then (n >= MIN_N) actual_lapse, predicted_lapse, total_av, observed_lapsed_av, expected_lapsed_av. A cell with 0 < n < MIN_N has n and status
             suppressed_small_cell only; an AV sum is shown only with at least MIN_N contributing units. Bins of one axis are additive groups.
manifest.csv MANIFEST rows (fit_e.manifest_rows plus run rows: status ok | incomplete | fatal) and RUN_CHECK rows (batch4's classes).
Exit code 0 only for status ok. Aggregates only: no row, no key, no exception text.
"""
from __future__ import annotations

import os
import sys
import time

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import b4_models as b4  # noqa: E402
import batch3  # noqa: E402
import batch4  # noqa: E402
import fit_e  # noqa: E402
from batch4 import CORE, FATAL, Checks  # noqa: E402

VERSION = "batch8 v1"
OUT_DIR = fit_e.OUT_DIR
FILES = ("manifest.csv", "levels.csv", "bins.csv")
AV, MIN_N, Z95, lg, fmt = batch3.AV, fit_e.MIN_N, b4.Z95, b4.lg, fit_e.fmt
SUPPORT_SHARE = b4.SUPPORT_SHARE
STEP = 25  # bp
GRID = {"IG_EFF": (-100, 200), "RG": (-400, 100), "NMS_BAND": (-200, 200)}  # absolute spreads, bp, inclusive
BIN_BP = 50
NAME = "R1"


def spreads(d):
    """(I, R, M) of the frame's rows as float arrays: M = RG - NG2_BAND."""
    return d["IG_EFF"].to_numpy(float), d["RG"].to_numpy(float), d["RG"].to_numpy(float) - d["NG2_BAND"].to_numpy(float)


# ---- the frame and the one fit --------------------------------------------------------------------------------------------------------------
def build_frame(raw, ck):
    """batch4.prepare plus the derived columns b4_models.build adds, or None after a fatal finding."""
    df = batch4.prepare(raw, ck)
    if df is None:
        return None
    miss = [c for c in b4.REQUIRED if c not in df.columns]
    if ck.test(FATAL, "model_columns", "all", miss, "missing: " + ", ".join(miss)):
        return None
    av = df[AV].to_numpy(float)
    if ck.test(FATAL, "opening_av", "all", bool((~np.isfinite(av) & ~np.isnan(av)).any() or (av < 0).any()), "negative or infinite opening AV"):
        return None
    d = df.copy()
    d["PROD_QTR"] = d["PRODUCT"].astype("string") + "|" + d["OOS_QUARTER"].astype("string")
    return b4.derive(d)


def fit_r1(d, ck):
    """The batch 4 R1 fit on E10's complete index, once: the fit's store dict, or None after a CORE finding (nothing from a fit message is kept)."""
    base_idx = fit_e.complete_index(d, batch3.E10)
    if ck.test(CORE, "baseline_rows", "all", len(base_idx) == 0, "no complete baseline rows"):
        return None
    base = d.loc[base_idx]
    spec = {**b4.make_specs(d, base, batch3.HET_MIN)[0][NAME], "common": base_idx}
    store = {}
    _, m, _ = fit_e.fit_one(d, NAME, spec, store)
    status = next((r[4] for r in m if r[3] == "status"), "unknown")
    if ck.test(CORE, "fit_status", NAME, status != "ok" or NAME not in store, f"status {status}"):
        return None
    st = store[NAME]
    get = lambda col, metric: next((r[4] for r in m if r[1] == "fit" and r[2] == col and r[3] == metric), None)
    y = st["d"][spec["y"]].to_numpy(float)
    st["recorded"] = {"n": get("", "n"), "events": get(spec["y"], "events"), "clusters": get("", "clusters_oos_month")}
    same = st["d"].index.is_unique and len(st["d"]) == len(base_idx) and st["d"].index.sort_values().equals(base_idx.sort_values())
    ck.test(CORE, "sample_parity", NAME, not same, "fitted rows are not E10's complete rows")
    ck.test(CORE, "fit_counts", NAME, (st["recorded"]["n"], st["recorded"]["events"]) != (str(len(y)), str(int(y.sum()))), "recorded counts differ from the fitted rows")
    ck.test(CORE, "fit_clusters", NAME, st["recorded"]["clusters"] != str(st["d"]["OOS_MONTH"].nunique()), "recorded month clusters differ from the fitted rows")
    return st


def columns(st, ck):
    """(index of IG_EFF, RG, NG2_BAND in the design) or None after a CORE finding. The design is checked to hold those variables unchanged and nothing that
    depends on them (R1 has main effects only)."""
    names, d, X = st["names"], st["d"], st["X"]
    miss = [c for c in ("IG_EFF", "RG", "NG2_BAND") if c not in names]
    if ck.test(CORE, "design_columns", NAME, miss or any(":" in k for k in names), "a spread column is missing or interacted"):
        return None
    idx = [names.index(c) for c in ("IG_EFF", "RG", "NG2_BAND")]
    bad = [c for c, i in zip(("IG_EFF", "RG", "NG2_BAND"), idx) if not np.array_equal(X[:, i], d[c].to_numpy(float))]
    if ck.test(CORE, "design_matches_frame", NAME, bad, "design column differs from the frame"):
        return None
    return idx


def input_checks(st, ck):
    """Finite design / covariance / probabilities, binary outcome, nonnegative opening AV, enough rows. True when the estimates may be computed."""
    d, X, b, cov = st["d"], st["X"], st["b"], st["cov"]
    y, av, p0 = d["LAPSE_90"].to_numpy(float), d[AV].to_numpy(float), lg(X @ b)
    bad = [k for k, v in (("design", X), ("coefficients", b), ("covariance", cov), ("opening_av", av), ("outcome", y), ("baseline_probability", p0)) if not np.isfinite(v).all()]
    bad += ["outcome_not_binary"] * bool(~np.isin(y, (0.0, 1.0)).all()) + ["negative_av"] * bool((av < 0).any()) + ["cov_shape"] * (cov.shape != (len(b), len(b)))
    bad += ["too_few_rows"] * (len(d) < MIN_N) + ["zero_total_av"] * (not av.sum() > 0)
    return not ck.test(CORE, "inputs", NAME, bad, ", ".join(bad))


# ---- the estimates --------------------------------------------------------------------------------------------------------------------------
def mean_est(Xs, b, cov, w):
    """sum(w * p) and its delta-method se: gradient Xs' (p (1 - p) w), full covariance."""
    p = lg(Xs @ b)
    g = Xs.T @ (p * (1 - p) * w)
    return float(w @ p), float(np.sqrt(max(g @ cov @ g, 0.0)))


def point(st, cols, axis, bp):
    """Design of every fit row with the axis spread set to bp / 100, and the share of rows inside R1's 1st-99th percentiles."""
    d, X = st["d"], st["X"].copy()
    iI, iR, iN = cols
    I, R, M = spreads(d)
    v = bp / 100
    lo_n, hi_n = d["NG2_BAND"].quantile([0.01, 0.99])
    inr = lambda x, lh: (x >= lh[0]) & (x <= lh[1])
    if axis == "IG_EFF":
        X[:, iI] = v
        inside = np.full(len(d), bool(inr(v, d["IG_EFF"].quantile([0.01, 0.99]).to_numpy())))
    elif axis == "RG":
        X[:, iR], X[:, iN] = v, v - M
        inside = inr(v, d["RG"].quantile([0.01, 0.99]).to_numpy()) & (v - M >= lo_n) & (v - M <= hi_n)
    else:
        X[:, iN] = R - v
        inside = inr(v, pd.Series(M).quantile([0.01, 0.99]).to_numpy()) & (R - v >= lo_n) & (R - v <= hi_n)
    return X, float(np.mean(inside))


def estimate_rows(section, item, col, X, st, share=None):
    """Rows of one whole-book point: n, optional support_share and status, then estimates (None share: always estimated)."""
    d, b, cov = st["d"], st["b"], st["cov"]
    av, n = d[AV].to_numpy(float), len(d)
    rows = [(section, item, col, "n", str(n))]
    if share is not None:
        ok = share >= SUPPORT_SHARE
        rows += [(section, item, col, "support_share", f"{share:.4f}"), (section, item, col, "status", "ok" if ok else "unsupported_extrapolation")]
        if not ok:
            return rows
    pm, sm = mean_est(X, b, cov, np.full(n, 1 / n))
    pa, sa = mean_est(X, b, cov, av)
    est = [("predicted_lapse", fmt(pm)), ("se", fmt(sm)), ("ci_low", fmt(pm - Z95 * sm)), ("ci_high", fmt(pm + Z95 * sm)), ("at_risk_av", batch3.av_sum(pa, n)),
           ("at_risk_av_ci_low", batch3.av_sum(pa - Z95 * sa, n)), ("at_risk_av_ci_high", batch3.av_sum(pa + Z95 * sa, n))]
    return rows + [(section, item, col, k, v) for k, v in est if v is not None]


def baseline_rows(st):
    d, X, b = st["d"], st["X"], st["b"]
    y, av, n = d["LAPSE_90"].to_numpy(float), d[AV].to_numpy(float), len(d)
    p0 = lg(X @ b)
    rows = [("BASELINE", NAME, "", "n", str(n)), ("BASELINE", NAME, "", "events", str(int(y.sum()))), ("BASELINE", NAME, "", "clusters_oos_month", str(d["OOS_MONTH"].nunique()))]
    rows += estimate_rows("BASELINE", NAME, "", X, st)[1:]
    sums = [("total_av", av.sum(), n), ("observed_lapsed_av", (av * y).sum(), int(y.sum())), ("expected_lapsed_av", (av * p0).sum(), n)]
    return rows + [("BASELINE", NAME, "", k, v) for k, x, c in sums if (v := batch3.av_sum(x, c)) is not None]


def level_rows(st, cols, ck):
    rows = []
    for axis, (lo, hi) in GRID.items():
        n_ok = 0
        for bp in range(lo, hi + 1, STEP):
            X, share = point(st, cols, axis, bp)
            r = estimate_rows("SCENARIO", axis, f"{bp}bp", X, st, share)
            n_ok += r[2][4] == "ok"
            rows += r
        ck.test(CORE, "axis_supported", axis, n_ok == 0, "no level with enough support")
    return rows


# ---- observed bins --------------------------------------------------------------------------------------------------------------------------
def bin_rows(section, x, y, av, p0):
    """Observed 50 bp bins of the actual spread x (percentage points): open tails below / above the axis grid, closed bins labelled by the lower edge."""
    axis = section[4:]
    lo, hi = GRID[axis][0] / 100, GRID[axis][1] / 100
    step = BIN_BP / 100
    k = np.clip(np.floor(np.round(x, 4) / step).astype(int), int(round(lo / step)) - 1, int(round(hi / step)))  # tails: below lo, at or above hi
    labels = {j: f"<{lo:.2f}" if j < round(lo / step) else f">={hi:.2f}" if j >= round(hi / step) else f"{j * step:.2f}" for j in np.unique(k)}
    rows = []
    for j in sorted(labels):
        m = k == j
        n, ev = int(m.sum()), int(y[m].sum())
        item = labels[j]
        rows.append((section, item, "", "n", str(n)))
        if n < MIN_N:
            rows.append((section, item, "", "status", "suppressed_small_cell"))
            continue
        cells = [("actual_lapse", fmt(ev / n)), ("predicted_lapse", fmt(p0[m].mean())), ("total_av", batch3.av_sum(av[m].sum(), n)),
                 ("observed_lapsed_av", batch3.av_sum((av * y)[m].sum(), ev)), ("expected_lapsed_av", batch3.av_sum((av * p0)[m].sum(), n))]
        rows += [(section, item, "", k_, v) for k_, v in cells if v is not None]
    return rows


def bins(st):
    d = st["d"]
    y, av, p0 = d["LAPSE_90"].to_numpy(float), d[AV].to_numpy(float), lg(st["X"] @ st["b"])
    I, R, M = spreads(d)
    return [r for axis, x in (("IG_EFF", I), ("RG", R), ("NMS_BAND", M)) for r in bin_rows(f"BIN_{axis}", x, y, av, p0)]


# ---- run ------------------------------------------------------------------------------------------------------------------------------------
def analyze(raw, ck, T):
    d = build_frame(raw, ck)
    if d is None:
        return
    st = fit_r1(d, ck)
    if st is None or ck.n[CORE]:
        return
    cols = columns(st, ck)
    if cols is None or not input_checks(st, ck):
        return
    T["levels.csv"] += baseline_rows(st) + level_rows(st, cols, ck)
    T["bins.csv"] += bins(st)


def manifest(ck, n_pulled, synthetic):
    ex = [("run", "status", ck.status), ("run", "synthetic", int(synthetic)), ("run", "version", VERSION), ("run", "av_round_unit", batch3.AV_UNIT),
          ("run", "fit", "batch 4 R1, E10 complete rows, month-clustered covariance, fitted once"), ("run", "support_share_min", SUPPORT_SHARE),
          ("run", "grid_bp", f"step {STEP}; " + "; ".join(f"{a} {lo}..{hi}" for a, (lo, hi) in GRID.items())),
          ("run", "levels", "whole-book scenarios: every row set to the level, others held; zero is benchmark parity; not additive across levels"),
          ("run", "bins", f"additive groups of actual levels, {BIN_BP} bp, open tails; sum to the fitted rows"),
          ("run", "interval", "pointwise 95% delta method; not simultaneous")]
    ex += [("run", f"n_{c}", ck.n[c]) for c in batch4.CLASSES]
    return fit_e.manifest_rows(n_pulled) + [("MANIFEST", a, "", b, str(c)) for a, b, c in ex] + ck.rows


def run(raw, out_dir=OUT_DIR, synthetic=False, log=print):
    """Everything after the pull. Returns (absolute zip path, status). Fatal: manifest.csv with empty tables, ..._FATAL.zip; incomplete (failed fit / parity, an axis with no supported level): ..._INCOMPLETE.zip."""
    ck, T = Checks(), {f: [] for f in FILES}
    try:
        analyze(raw, ck, T)
        if not ck.n[FATAL]:
            batch4.contract_check(T, ck)
    except Exception as e:  # a crash is a finding, never silence and never its message
        ck.note(FATAL, "analysis_error", "batch8", type(e).__name__)
    if ck.n[FATAL]:
        T = {f: [] for f in FILES}
    T["manifest.csv"] = manifest(ck, len(raw), synthetic)
    suffix = "_FATAL" if ck.n[FATAL] else "_INCOMPLETE" if ck.n[CORE] else ""
    path = batch4.write(os.path.join(out_dir, f"batch8{'_synthetic' if synthetic else ''}_{time.strftime('%Y%m%d_%H%M')}{suffix}.zip"), T)
    for line in ck.lines:
        log(line)
    return path, ck.status


def main():
    raw, _ = batch4.pull()
    print(f"pulled {len(raw)} rows", flush=True)
    path, status = run(raw)
    print(path)
    if status == "ok":
        print("Upload this one file.")
        return 0
    print(f"STATUS {status.upper()}: see the RUN_CHECK rows in manifest.csv. Upload the file anyway; the failures are named in it.")
    return 1


if __name__ == "__main__":
    sys.exit(main())
