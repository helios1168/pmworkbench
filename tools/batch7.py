"""Batch 7: hybrid (relative policy risk + recent term experience) and trend comparison on batch 6's expanded sample, one zip of aggregates.

    .\\.venv\\Scripts\\python.exe tools\\batch7.py

Same pull, outcome, pricing cutoff, 90-day maturity, TRAIN / GAP / TEST dates, TRAIN-only pooling, schema, term references (incl. fallback flags) and EXPANDED
eligibility as batch5 / batch6 (their helpers are imported, not copied). Writes data/safe/batch7_<yyyymmdd_HHMM>.zip with three members in fit_e's long layout
SECTION, ITEM, COLUMN_NAME, METRIC, VALUE (text): manifest.csv, metrics.csv, monthly.csv. ITEM is EXPANDED_<model>; every model scores the same records.
Models, all with LOG_AV and the batch5 categorical controls (explicit lists in SPECS): TERM_BASE, TERM_4Q (the references), NNM (IG_EFF, RG, T1, LOG_AV),
TREND (NNM plus TREND), and NNM_HYBRID / TREND_HYBRID.
Hybrid: within each scored split/month alone, one common log-odds shift (scipy brentq on the actual logits, no term subdivision) is added to the raw fit's logits
so their mean probability equals the mean of the frozen TRAIN-derived TERM_4Q predictions for that month's term mix. Inputs: that month's features and frozen
TRAIN quantities only; never a label, a gap row, another month, or the evaluation AV. The shift keeps the ranking within the month. Internal small groups are
not suppressed (the shift needs them); only outputs are (batch5.cell), and no shift is exported.
Reading the result: the monthly predicted rate of a hybrid equals TERM_4Q's by construction (a tie, not evidence); a hybrid's ranks are within a month only, so
its pooled AUC mixes months; the roster is conditional on the complete, supported, mature records; the holdout was examined before, so this is not fresh validation.
Probability scores (AUC / Brier / log loss) and AV cells are compared as they are, nothing is tuned on the holdout. Exit code 0 only for status ok.
Aggregates only: no row, no key, no exception text.
"""
from __future__ import annotations

import os
import sys
import time

import numpy as np
from scipy.optimize import brentq
from scipy.special import expit, logit

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import batch3  # noqa: E402
import batch4  # noqa: E402
import batch5  # noqa: E402
import batch6  # noqa: E402
import fit_e  # noqa: E402
from batch4 import CORE, FATAL, WARN, Checks  # noqa: E402
from batch5 import AV, FitError, MIN_N, cell, design, fit_model, pool, predict, prepare, references, rows, schema  # noqa: E402

VERSION = "batch7 v1"
OUT_DIR = batch5.OUT_DIR
FILES = ("manifest.csv", "metrics.csv", "monthly.csv")
POP = "EXPANDED"
MASK = batch6.MASKS[POP]
TOL = 1e-9  # the month's mean probability equals its target within this
SPECS = {"NNM": ["IG_EFF", "RG", "T1", "LOG_AV"], "TREND": ["IG_EFF", "RG", "T1", "TREND", "LOG_AV"]}


def hybrid(eta, target):
    """(probabilities, boundary flag) for one month: expit(eta + s) with the one shift s that makes their mean equal target. A target of 0 or 1 cannot be reached by
    a finite shift: constant 0 / 1, flagged. FitError (fixed code) on an invalid input, a solver failure, or a missed identity."""
    eta = np.asarray(eta, float)
    if not (len(eta) and np.isfinite(eta).all()):
        raise FitError("hybrid_eta")
    if not (np.isfinite(target) and 0 <= target <= 1):
        raise FitError("hybrid_target")
    if target in (0, 1):
        p, flag = np.full(len(eta), float(target)), True
    else:
        z, flag = float(logit(target)), False
        try:  # expit(eta + lo) < target < expit(eta + hi) for every row, so the sign changes
            s = brentq(lambda s: float(expit(eta + s).mean() - target), z - eta.max() - 1, z - eta.min() + 1, xtol=1e-13)
        except (ValueError, RuntimeError):
            raise FitError("hybrid_solver") from None
        p = expit(eta + s)
    if not (np.isfinite(p).all() and abs(p.mean() - target) <= TOL):
        raise FitError("hybrid_identity")
    return p, flag


def hybrid_scores(sc, eta, target):
    """Per scored split/month (nothing else): hybrid probabilities for all rows of sc and the count of boundary months. target = frozen TERM_4Q prediction per row."""
    p, nb = np.empty(len(sc)), 0
    for idx in sc.groupby(["SPLIT", "MONTH"]).indices.values():
        p[idx], flag = hybrid(eta[idx], float(target[idx].mean()))
        nb += flag
    return p, nb


def population(d0, ck, T):
    """The expanded population end to end. Fills T; findings go to ck."""
    d, pop = d0.copy(), POP
    d["COMPLETE"] = d[MASK].notna().all(axis=1)
    tr_idx = (d["SPLIT"] == "TRAIN") & d["OUTCOME_OK"] & d["COMPLETE"]
    if ck.test(FATAL, "train_rows", pop, not tr_idx.any(), "no complete mature training rows"):
        return
    d = pool(d, tr_idx)
    sch = schema(d[tr_idx])
    d["SUPPORTED"] = np.logical_and.reduce([d[v].isin(sch[v][2]) for v in batch5.CATS])
    d["SCORED"] = d["SPLIT"].isin(["TRAIN", "TEST"]) & d["OUTCOME_OK"] & d["COMPLETE"] & d["SUPPORTED"]
    ck.test(CORE, "test_rows", pop, not (d["SCORED"] & (d["SPLIT"] == "TEST")).any(), "no scored test rows")
    M = T["metrics.csv"]
    M += [(f"COVERAGE_{pop}",) + r[1:] for r in batch5.coverage(d)]
    tr, sc = d[tr_idx], d[d["SCORED"]].copy()
    base, q4, fell = references(tr)
    M += [(f"REFERENCE_{pop}", "TERM_BASE", t, "train_rate", f"{r:.4f}") for t, r in sorted(base.items()) if (tr["TERM"] == t).sum() >= MIN_N]
    M += [(f"REFERENCE_{pop}", "TERM_4Q", t, "fallback_to_term_base", str(int(t in fell))) for t in sorted(q4)]
    sc["P_TERM_BASE"], sc["P_TERM_4Q"] = sc["TERM"].map(base), sc["TERM"].map(q4)
    ids = ["TERM_BASE", "TERM_4Q"]
    target = sc["P_TERM_4Q"].to_numpy(float)
    for name, lin in SPECS.items():
        item = f"{pop}_{name}"
        M.append(("FORMULA", item, "", "terms", " + ".join(["LAPSE_90 ~ 1"] + lin + [f"C({v})" for v in batch5.CATS])))
        try:
            f = fit_model(tr, lin, sch)
        except FitError as e:
            ck.note(CORE, "fit_status", item, str(e))
            M.append(("FIT", item, "", "status", str(e)))
            continue
        ck.ok(CORE, "fit_status", item)
        res = f["res"]
        M += [("FIT", item, "", k, str(v)) for k, v in (
            ("status", "ok"), ("n", len(tr)), ("events", int(tr["LAPSE_90"].sum())), ("clusters_oos_month", f["clusters"]), ("absorbed_columns", len(f["absorbed"])),
            ("log_likelihood", fit_e.fmt(res.llf)), ("null_log_likelihood", fit_e.fmt(res.llnull)), ("pseudo_r2_mcfadden", fit_e.fmt(1 - res.llf / res.llnull)),
            ("aic", fit_e.fmt(2 * len(f["b"]) - 2 * res.llf)), ("warnings", ";".join(f["warnings"]) or "none"))]
        if f["warnings"]:
            ck.note(WARN, "fit_warnings", item, ";".join(f["warnings"]))
        sc[f"P_{name}"] = predict(sc, lin, sch, f)
        ids.append(name)
        hyb = f"{pop}_{name}_HYBRID"
        try:
            sc[f"P_{name}_HYBRID"], nb = hybrid_scores(sc, design(sc, lin, sch)[0][:, f["keep"]] @ f["b"], target)
        except FitError as e:
            ck.note(CORE, "hybrid_status", hyb, str(e))
            M.append(("HYBRID", hyb, "", "status", str(e)))
            continue
        ck.ok(CORE, "hybrid_status", hyb)
        ids.append(f"{name}_HYBRID")
        err = max(abs(h["P_" + name + "_HYBRID"].mean() - h["P_TERM_4Q"].mean()) for _, h in sc.groupby(["SPLIT", "MONTH"]))
        M += [("HYBRID", hyb, "", k, v) for k, v in (
            ("status", "ok"), ("months", str(sc.groupby(["SPLIT", "MONTH"]).ngroups)), ("boundary_months", str(nb)), ("max_abs_mean_error", f"{err:.2e}"))]
    for s in ("TRAIN", "TEST"):
        g = sc[sc["SPLIT"] == s]
        y, av = g["LAPSE_90"].to_numpy(float), g[AV].to_numpy(float)
        for m in ids:
            M += rows(s, f"{pop}_{m}", "", cell(y, g[f"P_{m}"].to_numpy(float), av))
            for mo, h in g.groupby("MONTH"):
                T["monthly.csv"] += rows(s, f"{pop}_{m}", mo, cell(h["LAPSE_90"].to_numpy(float), h[f"P_{m}"].to_numpy(float), h[AV].to_numpy(float), full=False))


def analyze(raw, ck, T):
    d = prepare(raw, ck)
    if d is None or ck.n[FATAL]:
        return
    d["OUTCOME_OK"] = d["MATURE"] & d["LAPSE_90"].isin([0, 1])
    population(d, ck, T)


def manifest(ck, n_pulled, synthetic):
    ex = [("run", "status", ck.status), ("run", "synthetic", int(synthetic)), ("run", "version", VERSION), ("run", "train_end", batch5.TRAIN_END.date()),
          ("run", "test_start", batch5.TEST_START.date()), ("run", "av_round_unit", batch3.AV_UNIT),
          ("run", "hybrid", "per split/month one log-odds shift so the mean probability equals the mean frozen TERM_4Q prediction of that month's term mix"),
          ("run", "rate_tie", "a hybrid's monthly predicted rate equals TERM_4Q's by construction"),
          ("run", "ranking", "hybrid ranks are within a month only; pooled AUC mixes months"),
          ("run", "roster", "conditional on complete, supported, mature records"),
          ("run", "limitation", "diagnostic on a previously examined holdout, not a fresh validation; nothing tuned on the holdout")]
    ex += [("run", f"n_{c}", ck.n[c]) for c in batch4.CLASSES]
    return fit_e.manifest_rows(n_pulled) + [("MANIFEST", a, "", b, str(c)) for a, b, c in ex] + ck.rows


def run(raw, out_dir=OUT_DIR, synthetic=False, log=print):
    """Everything after the pull. Returns (absolute zip path, status). A fatal problem writes all members with empty tables, named ..._FATAL.zip; an incomplete run
    (a failed fit or hybrid, no test rows) is named ..._INCOMPLETE.zip."""
    ck, T = Checks(), {f: [] for f in FILES}
    try:
        analyze(raw, ck, T)
        if not ck.n[FATAL]:
            batch4.contract_check(T, ck)
    except Exception as e:  # a crash is a finding, never silence and never its message
        ck.note(FATAL, "analysis_error", "batch7", type(e).__name__)
    if ck.n[FATAL]:
        T = {f: [] for f in FILES}
    T["manifest.csv"] = manifest(ck, len(raw), synthetic)
    suffix = "_FATAL" if ck.n[FATAL] else "_INCOMPLETE" if ck.n[CORE] else ""
    path = batch4.write(os.path.join(out_dir, f"batch7{'_synthetic' if synthetic else ''}_{time.strftime('%Y%m%d_%H%M')}{suffix}.zip"), T)
    for line in ck.lines:
        log(line)
    return path, ck.status


def main():
    raw, _ = batch5.pull()  # the term-10 count is batch5's, not needed here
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
