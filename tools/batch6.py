"""Batch 6: three diagnostic follow-ups to batch 5 on the same historical pull, one zip of aggregates.

    .\\.venv\\Scripts\\python.exe tools\\batch6.py

Same pull, outcome, pricing cutoff and TRAIN / GAP / TEST dates as batch5 (its helpers are imported, not copied). Writes data/safe/batch6_<yyyymmdd_HHMM>.zip with
three members in fit_e's long layout SECTION, ITEM, COLUMN_NAME, METRIC, VALUE (text): manifest.csv, metrics.csv, monthly.csv. ITEM is <POPULATION>_<model>.
MATCHED = batch5's common sample (every input of batch5.NEEDED). EXPANDED = the same rows' rule without NB and TK (complete rows independent of the matched issue).
Each population has its own pooling, levels, references and fits, all from its own TRAIN rows; no test or gap value is used to fit, pool or calibrate.
Models, all with LOG_AV and the batch5 categorical controls (explicit lists in SPECS):
  MATCHED:  F1 (batch5's), F1_NO_TREND, F1_NO_NB (NB_T1 dropped, TREND kept), F1_CAL (F1 plus one frozen log-odds offset), NNM (no TREND, no NB_T1)
  EXPANDED: NNM; each population also gets its own TERM_BASE and TERM_4Q references.
The offset is solved once (scipy brentq) so the mean predicted probability of F1 equals the actual rate on the TRAIN rows with OOS 2025-07 .. 2025-09, then frozen
for every row. It moves the level, not the ranking. Scores are per population, so rates and metrics are not comparable across populations.
Diagnostic on a previously examined holdout, not a fresh validation. Exit code 0 only for status ok. Aggregates only: no row, no key, no exception text.
"""
from __future__ import annotations

import os
import sys
import time

import numpy as np
from scipy.optimize import brentq
from scipy.special import expit

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import batch3  # noqa: E402
import batch4  # noqa: E402
import batch5  # noqa: E402
import fit_e  # noqa: E402
from batch4 import CORE, FATAL, WARN, Checks  # noqa: E402
from batch5 import AV, FitError, MIN_N, NEEDED, cell, design, fit_model, pool, predict, prepare, references, rows, schema  # noqa: E402

VERSION = "batch6 v1"
OUT_DIR = batch5.OUT_DIR
FILES = ("manifest.csv", "metrics.csv", "monthly.csv")
WINDOW = ("2025-07", "2025-08", "2025-09")  # OOS months of the TRAIN rows the offset is solved on
LIM = 30.0  # offset search bracket (log-odds)
LIN = ["IG_EFF", "RG", "T1", "TREND", "LOG_AV", "NB_T1"]
SPECS = {  # explicit linear terms per population and model
    "MATCHED": {"F1": LIN, "F1_NO_TREND": ["IG_EFF", "RG", "T1", "LOG_AV", "NB_T1"], "F1_NO_NB": ["IG_EFF", "RG", "T1", "TREND", "LOG_AV"],
                "NNM": ["IG_EFF", "RG", "T1", "LOG_AV"]},
    "EXPANDED": {"NNM": ["IG_EFF", "RG", "T1", "LOG_AV"]}}
MASKS = {"MATCHED": NEEDED, "EXPANDED": [c for c in NEEDED if c not in ("NB", "TK")]}


def offset(eta, y):
    """Log-odds shift s with mean(expit(eta + s)) = mean(y) over the given rows. FitError (fixed code) when the rows are too few or all one outcome."""
    if len(y) < MIN_N:
        raise FitError("window_small")
    f = lambda s: float(expit(eta + s).mean() - y.mean())
    if not f(-LIM) < 0 < f(LIM):
        raise FitError("window_degenerate")
    try:
        return float(brentq(f, -LIM, LIM, xtol=1e-12))
    except (ValueError, RuntimeError):
        raise FitError("solver") from None


def population(d0, ck, T, pop):
    """One population end to end: complete rows, TRAIN-only pooling and levels, fits, offset, scores. Fills T; findings go to ck."""
    d = d0.copy()
    d["COMPLETE"] = d[MASKS[pop]].notna().all(axis=1)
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
    for name, lin in SPECS[pop].items():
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
        if name == "F1":  # the frozen correction: TRAIN window only, then applied to every scored row
            eta = design(sc, lin, sch)[0][:, f["keep"]] @ f["b"]
            w = ((sc["SPLIT"] == "TRAIN") & sc["MONTH"].isin(WINDOW)).to_numpy()
            y = sc["LAPSE_90"].to_numpy(float)[w]
            cal = f"{pop}_F1_CAL"
            try:
                s = offset(eta[w], y)
            except FitError as e:
                ck.note(CORE, "offset_status", cal, str(e))
                M.append(("CALIBRATION", cal, "", "status", str(e)))
                continue
            ck.ok(CORE, "offset_status", cal)
            sc["P_F1_CAL"] = expit(eta + s)
            ids.append("F1_CAL")
            M += [("CALIBRATION", cal, "", k, v) for k, v in (
                ("status", "ok"), ("offset_log_odds", fit_e.fmt(s)), ("window", f"{WINDOW[0]} .. {WINDOW[-1]}"), ("window_n", str(len(y))),
                ("window_actual_rate", f"{y.mean():.6f}"), ("window_predicted_rate", f"{expit(eta[w] + s).mean():.6f}"))]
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
    for pop in SPECS:
        population(d, ck, T, pop)


def manifest(ck, n_pulled, synthetic):
    ex = [("run", "status", ck.status), ("run", "synthetic", int(synthetic)), ("run", "version", VERSION), ("run", "train_end", batch5.TRAIN_END.date()),
          ("run", "test_start", batch5.TEST_START.date()), ("run", "av_round_unit", batch3.AV_UNIT), ("run", "offset_window", f"{WINDOW[0]} .. {WINDOW[-1]}"),
          ("run", "limitation", "diagnostic follow-up on a previously examined holdout, not a fresh validation; populations are not comparable with each other")]
    ex += [("run", f"n_{c}", ck.n[c]) for c in batch4.CLASSES]
    return fit_e.manifest_rows(n_pulled) + [("MANIFEST", a, "", b, str(c)) for a, b, c in ex] + ck.rows


def run(raw, out_dir=OUT_DIR, synthetic=False, log=print):
    """Everything after the pull. Returns (absolute zip path, status). A fatal problem writes all members with empty tables, named ..._FATAL.zip; an incomplete run
    (a failed fit or offset, no test rows) is named ..._INCOMPLETE.zip."""
    ck, T = Checks(), {f: [] for f in FILES}
    try:
        analyze(raw, ck, T)
        if not ck.n[FATAL]:
            batch4.contract_check(T, ck)
    except Exception as e:  # a crash is a finding, never silence and never its message
        ck.note(FATAL, "analysis_error", "batch6", type(e).__name__)
    if ck.n[FATAL]:
        T = {f: [] for f in FILES}
    T["manifest.csv"] = manifest(ck, len(raw), synthetic)
    suffix = "_FATAL" if ck.n[FATAL] else "_INCOMPLETE" if ck.n[CORE] else ""
    path = batch4.write(os.path.join(out_dir, f"batch6{'_synthetic' if synthetic else ''}_{time.strftime('%Y%m%d_%H%M')}{suffix}.zip"), T)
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
