"""Batch 5: out-of-time backtest of two logistic fits of the 90-day lapse on the historical risk set, one zip of aggregates.

    .\\.venv\\Scripts\\python.exe tools\\batch5.py

One pull (f5_inputs.SQL_DATA, imported inside pull() only, no key column) plus the term-10 count (fit_e.SQL_TERM10). Writes data/safe/batch5_<yyyymmdd_HHMM>.zip
(never overwritten, written under a temporary name) with exactly five members in fit_e's long layout SECTION, ITEM, COLUMN_NAME, METRIC, VALUE (text):
  manifest.csv      fit_e.manifest_rows, MANIFEST rows (status ok | incomplete | fatal, synthetic 0 | 1, version, counts) and RUN_CHECK rows (batch4's classes)
  metrics.csv       (TRAIN | TEST, model, "", metric, value): n actual_rate predicted_rate auc brier log_loss actual_av predicted_av n_av; then sections
                    COVERAGE (rows kept and dropped per split and reason), FIT (status, n, events, clusters, llf, pseudo_r2, aic), FORMULA, REFERENCE, TERM10
  coefficients.csv  per fit: estimate, se, z, p (OOS-month clustered); WALD: F2's NB_TK = YC
  monthly.csv       (TRAIN | TEST, model, YYYY-MM, metric, value): n actual_rate predicted_rate actual_av predicted_av
  calibration.csv   (TRAIN | TEST, model, decile 0..9 of the predicted probability, metric, value): n actual_rate predicted_rate
Models: F1 (IG_EFF, RG, T1, TREND, LOG_AV, NB-T1, plus the categorical controls incl. AVBAND), F2 (same but NB-TK and YC = TK-T1 instead), TERM_BASE (training lapse rate by term), TERM_4Q (same, last four
training quarters, TERM_BASE where a term has under MIN_POOL rows there). TRAIN = OOS date through 2025-09-30, GAP (dropped) to 2026-01-31, TEST from 2026-02-01,
mature 90-day outcomes only. Every level, pooling and reference is derived from the TRAIN rows; no test value is used to fit, pool or select.
The pricing cutoff of a row is the 14th of the calendar month before its out-of-surrender month; DECISION_DATE is that same pricing date (fatal if null or different).
Exit code 0 only for status ok. Aggregates only: no row, no key, no cohort label, no exception text.
"""
from __future__ import annotations

import os
import sys
import time
import warnings

import numpy as np
import pandas as pd
import statsmodels.api as sm
from scipy.stats import chi2, norm, rankdata
from statsmodels.tools.sm_exceptions import PerfectSeparationWarning

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import batch3  # noqa: E402
import batch4  # noqa: E402
import fit_e  # noqa: E402
from batch4 import CORE, FATAL, WARN, Checks  # noqa: E402

VERSION = "batch5 v1"
OUT_DIR = fit_e.OUT_DIR
MIN_N, MIN_POOL = fit_e.MIN_N, fit_e.MIN_POOL
FILES = ("manifest.csv", "metrics.csv", "coefficients.csv", "monthly.csv", "calibration.csv")
COLS = ["POLICY_OUT_OF_SURRENDER_DATE", "DECISION_DATE", "TRANSACTION_FEED_DATE", "LAPSE_90", "SURRENDER_CHARGE_PERIOD", "POLICY_RENEWAL_CREDITING_RATE",
        "IG_EFF", "CMP_SHORT_NAME", "Q_NQ_IND", "INITIAL_ROW_NULL_CODE", "DIST_CH", "PROD_DESC_SHORT", "AGEBAND", "COHORT", "AV_ASOF", "AV_DATE",
        "OUT_OF_SURRENDER_ACCOUNT_VALUE", "T1", "TK", "TSY_DATE", "NB", "MATCH_LEVEL", "N_ISSUE", "LAST_ISSUE_DATE", "LAST_PROCESS_DATE"]
DATES = ["POLICY_OUT_OF_SURRENDER_DATE", "DECISION_DATE", "TRANSACTION_FEED_DATE", "AV_DATE", "TSY_DATE", "LAST_ISSUE_DATE", "LAST_PROCESS_DATE"]
NUMS = ["LAPSE_90", "SURRENDER_CHARGE_PERIOD", "POLICY_RENEWAL_CREDITING_RATE", "IG_EFF", "INITIAL_ROW_NULL_CODE", "AV_ASOF", "OUT_OF_SURRENDER_ACCOUNT_VALUE",
        "T1", "TK", "NB", "MATCH_LEVEL", "N_ISSUE"]
AV = "OUT_OF_SURRENDER_ACCOUNT_VALUE"
TRAIN_END, TEST_START, Q4_START = pd.Timestamp("2025-09-30"), pd.Timestamp("2026-02-01"), pd.Timestamp("2024-10-01")
FITS = {"F1": ["NB_T1"], "F2": ["NB_TK", "YC"]}
BASE_LIN = ["IG_EFF", "RG", "T1", "TREND", "LOG_AV"]
CATS = ["TERM", "CMP_SHORT_NAME", "Q_NQ_IND", "AGEBAND", "INITIAL_ROW_NULL_CODE", "CHANNEL", "PRODUCT", "AVBAND"]
MODELS = ("F1", "F2", "TERM_BASE", "TERM_4Q")
NEEDED = ["LAPSE_90", "IG_EFF", "POLICY_RENEWAL_CREDITING_RATE", "T1", "TK", "NB", "LOG_AV", "SURRENDER_CHARGE_PERIOD", "CMP_SHORT_NAME", "Q_NQ_IND",
          "INITIAL_ROW_NULL_CODE", "PROD_DESC_SHORT", "AVBAND"]


# ---- the frame ----------------------------------------------------------------------------------------------------------------------------
def _text(s):
    """A column as plain strings with None for a null (an integer-valued float becomes '5', not '5.0')."""
    return s.astype("string").astype(object).where(s.notna(), None)


def prepare(raw, ck):
    """The typed frame with derived columns and as-of / identity checks, or None after a fatal finding. raw is not changed."""
    missing, extra = [c for c in COLS if c not in raw.columns], [c for c in raw.columns if c not in COLS]
    if ck.test(FATAL, "pull_columns", "all", missing or extra, f"{len(missing)} missing ({', '.join(missing)}), {len(extra)} unexpected"):
        return None
    if ck.test(FATAL, "pull_rows", "all", len(raw) == 0, "no rows pulled"):
        return None
    raw = raw.reset_index(drop=True)
    try:
        d = pd.DataFrame({c: pd.to_datetime(raw[c]) for c in DATES})
        for c in NUMS:
            d[c] = pd.to_numeric(raw[c]).astype(float).replace([np.inf, -np.inf], np.nan)
        for c in ("CMP_SHORT_NAME", "Q_NQ_IND", "DIST_CH", "PROD_DESC_SHORT", "AGEBAND"):
            d[c] = _text(raw[c])
    except (ValueError, TypeError) as e:
        ck.note(FATAL, "prepare", "all", type(e).__name__)  # class only: a message can carry a raw input
        return None
    oos = d["POLICY_OUT_OF_SURRENDER_DATE"]
    if ck.test(FATAL, "oos_date", "all", oos.isna().any(), "a null out-of-surrender date"):
        return None
    ck.ok(FATAL, "prepare", "all")
    d["CUTOFF"] = (oos.dt.to_period("M") - 1).dt.to_timestamp() + pd.Timedelta(days=13)  # the 14th of the preceding calendar month
    d["MONTH"] = oos.dt.strftime("%Y-%m")
    d["TREND"] = ((oos.dt.year - 2021) * 12 + oos.dt.month - 1) / 12  # years since 2021-01, one linear term (no period fixed effects)
    d["SPLIT"] = np.where(oos <= TRAIN_END, "TRAIN", np.where(oos >= TEST_START, "TEST", "GAP"))
    d["MATURE"] = ((d["TRANSACTION_FEED_DATE"] - oos).dt.days >= 90).to_numpy()  # a null feed date: not mature
    d["RG"], d["NB_T1"], d["NB_TK"], d["YC"] = d["POLICY_RENEWAL_CREDITING_RATE"] - d["T1"], d["NB"] - d["T1"], d["NB"] - d["TK"], d["TK"] - d["T1"]
    with np.errstate(invalid="ignore", divide="ignore"):
        d["LOG_AV"] = np.log1p(d["AV_ASOF"]).replace([np.inf, -np.inf], np.nan)  # below -1 is nan: counted as missing
    d["AVBAND"] = fit_e.av_band(d["AV_ASOF"])
    d["TERM"] = _text(d["SURRENDER_CHARGE_PERIOD"].astype("Int64"))
    d["INITIAL_ROW_NULL_CODE"] = _text(d["INITIAL_ROW_NULL_CODE"].astype("Int64"))
    d["AGEBAND"] = d["AGEBAND"].fillna("missing")  # no date of birth is a level
    for c in ("AV_DATE", "TSY_DATE", "LAST_ISSUE_DATE", "LAST_PROCESS_DATE"):  # no input dated after the pricing cutoff
        n = int((d[c] > d["CUTOFF"]).sum())
        ck.test(FATAL, "asof_leak", c, n, f"{n} rows dated after the cutoff")
    ml, un = d["MATCH_LEVEL"], d["MATCH_LEVEL"] == 0
    bad = int((~ml.isin([0, 1, 2])).sum() + (un & (d["NB"].notna() | (d["N_ISSUE"] != 0))).sum() + (ml.isin([1, 2]) & (d["NB"].isna() | ~(d["N_ISSUE"] > 0))).sum())
    ck.test(FATAL, "match_consistency", "all", bad, f"{bad} rows where match level, NB and N_ISSUE disagree")
    both = d[["NB_T1", "NB_TK", "YC"]].notna().all(axis=1)
    gap = float((d["NB_T1"] - d["NB_TK"] - d["YC"])[both].abs().max()) if both.any() else 0.0
    ck.test(FATAL, "gap_identity", "NB-T1=(NB-TK)+(TK-T1)", gap > 1e-9, "the two gap definitions disagree")
    n = int((d["DECISION_DATE"].isna() | (d["DECISION_DATE"] != d["CUTOFF"])).sum())
    ck.test(FATAL, "decision_is_cutoff", "DECISION_DATE", n, f"{n} rows with a null decision date or one different from the pricing cutoff")
    n = int((d["LAST_ISSUE_DATE"] < d["CUTOFF"].dt.to_period("M").dt.to_timestamp()).sum())  # matched issues are effective in the cutoff month
    ck.test(FATAL, "issue_month", "LAST_ISSUE_DATE", n, f"{n} rows with a matched issue effective before the cutoff month")
    for val, dt in (("AV_ASOF", "AV_DATE"), ("T1", "TSY_DATE"), ("TK", "TSY_DATE"), ("NB", "LAST_ISSUE_DATE"), ("NB", "LAST_PROCESS_DATE")):  # no value without its timestamp
        n = int((d[val].notna() & d[dt].isna()).sum())
        ck.test(FATAL, "missing_timestamp", f"{val}/{dt}", n, f"{n} rows with {val} but no {dt}")
    return d


def pool(d, tr_idx):
    """CHANNEL and PRODUCT with levels pooled by the TRAIN rows only (fit_e's rule): a train level under MIN_POOL, and any level unseen in train, is 'other'
    (PRODUCT: 'other_term<term>'). UNSEEN_* flag rows whose level never occurs in train."""
    ch = d["DIST_CH"].fillna("missing")
    ch_vc = ch[tr_idx].value_counts()
    pr_vc = d[tr_idx].groupby(["TERM", "PROD_DESC_SHORT"]).size()
    pr_keep, pr_seen = set(pr_vc[pr_vc >= MIN_POOL].index), set(pr_vc.index)
    d["CHANNEL"] = ch.where(ch.isin(set(ch_vc[ch_vc >= MIN_POOL].index)), "other")
    pairs = list(zip(d["TERM"], d["PROD_DESC_SHORT"]))
    d["PRODUCT"] = np.where([p in pr_keep for p in pairs], d["PROD_DESC_SHORT"], "other_term" + d["TERM"].fillna("").astype(str))
    d["UNSEEN_CH"] = ~ch.isin(set(ch_vc.index))
    d["UNSEEN_PROD"] = [p not in pr_seen for p in pairs]
    return d


def schema(tr):
    """{variable: (reference level, [other levels], {level: n})} from the TRAIN rows (fit_e's reference rule: its REF level when present, else most frequent)."""
    out = {}
    for v in CATS:
        vc = fit_e.levels(tr[v])
        ref = fit_e.REF.get(v) if fit_e.REF.get(v) in vc.index else vc.index[0]
        out[v] = (ref, [lv for lv in vc.index if lv != ref], {lv: int(vc[lv]) for lv in vc.index})
    return out


def design(d, lin, sch):
    cols, names = [np.ones(len(d))], ["const"]
    for v in lin:
        cols.append(d[v].to_numpy(float)), names.append(v)
    for v, (_, lvs, _) in sch.items():
        for lv in lvs:
            cols.append((d[v] == lv).to_numpy(float)), names.append(f"{v}={lv}")
    return np.column_stack(cols), names


# ---- one fit ------------------------------------------------------------------------------------------------------------------------------
class FitError(Exception):
    """str(e) is a fixed status code, never a message from a library."""


def fit_model(tr, lin, sch):
    """Logistic fit on the TRAIN rows, OOS-month clustered. Returns dict(b, cov, res, names (kept), keep, absorbed, X, clusters, warnings); raises FitError."""
    y = tr["LAPSE_90"].to_numpy(float)
    if y.min() == y.max():
        raise FitError("single_class")
    X, names = design(tr, lin, sch)
    keep, absorbed = fit_e.independent_columns(X, names, {"lin": lin, "bucket": [], "focus": lin})
    if any(k in lin for k in absorbed):  # a rate term in the span of earlier columns is a failure, never a silent drop
        raise FitError("rate_absorbed")
    X, names = X[:, keep], [names[i] for i in keep]
    groups = pd.factorize(tr["MONTH"])[0]
    if groups.max() < 1:
        raise FitError("one_cluster")
    try:
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            res = sm.GLM(y, X, family=sm.families.Binomial()).fit(maxiter=100, cov_type="cluster", cov_kwds={"groups": groups})
    except np.linalg.LinAlgError:
        raise FitError("singular") from None
    except Exception:
        raise FitError("error") from None
    if any(issubclass(w.category, PerfectSeparationWarning) for w in caught):
        raise FitError("separation")
    if not res.converged:
        raise FitError("not_converged")
    cov = np.asarray(res.cov_params())
    if not (np.isfinite(res.params).all() and np.isfinite(cov).all()):
        raise FitError("not_finite")
    return dict(b=np.asarray(res.params), cov=cov, res=res, names=names, keep=keep, absorbed=absorbed, X=X, clusters=int(groups.max()) + 1,
                warnings=sorted({w.category.__name__ for w in caught}))


def predict(d, lin, sch, f):
    return 1 / (1 + np.exp(-(design(d, lin, sch)[0][:, f["keep"]] @ f["b"])))


def wald_equal(f, a, b):
    """Wald test of coefficient a = coefficient b with the full month-clustered covariance: (difference, se, chi2, p)."""
    c = np.zeros(len(f["b"]))
    c[f["names"].index(a)], c[f["names"].index(b)] = 1.0, -1.0
    est, var = float(c @ f["b"]), float(c @ f["cov"] @ c)
    if not var > 0:
        raise FitError("variance")
    return est, var ** 0.5, est ** 2 / var, float(chi2.sf(est ** 2 / var, 1))


# ---- scoring and disclosure ---------------------------------------------------------------------------------------------------------------
def auc(y, p):
    """Rank AUC with ties (midranks); None with one class."""
    n1 = int(y.sum())
    n0 = len(y) - n1
    return None if n1 == 0 or n0 == 0 else float((rankdata(p)[y == 1].sum() - n1 * (n1 + 1) / 2) / (n1 * n0))


def cell(y, p, av, full=True):
    """Metrics of one cell as {metric: text}; no rows: nothing; under MIN_N rows: n only. Dollar sums only through batch3.av_sum (>= MIN_N contributors,
    rounded): actual lapsed AV over the records with an opening AV, expected lapsed AV = sum p * AV on the same records. None values are omitted."""
    n = len(y)
    if n == 0:
        return {}
    if n < MIN_N:
        return {"n": str(n)}
    a = ~np.isnan(av) & (av >= 0)
    m = {"n": str(n), "actual_rate": f"{y.mean():.4f}", "predicted_rate": f"{p.mean():.4f}",
         "actual_av": batch3.av_sum((av[a] * y[a]).sum(), int(y[a].sum())), "predicted_av": batch3.av_sum((av[a] * p[a]).sum(), int(a.sum()))}
    if full:
        q, u = np.clip(p, 1e-15, 1 - 1e-15), auc(y, p)
        m.update(auc=None if u is None else f"{u:.4f}", brier=f"{np.mean((p - y) ** 2):.6f}",
                 log_loss=f"{-np.mean(y * np.log(q) + (1 - y) * np.log(1 - q)):.6f}", n_av=str(int(a.sum())))
    return {k: v for k, v in m.items() if v is not None}


def rows(section, item, col, metrics):
    return [(section, item, col, k, v) for k, v in metrics.items()]


def references(tr):
    """({term: rate}, {term: rate}, [terms that fell back]) from the TRAIN scored rows: all of train, and OOS 2024-10-01 .. 2025-09-30 (the term's TERM_BASE
    rate where it has under MIN_POOL rows there)."""
    base = tr.groupby("TERM")["LAPSE_90"].mean().to_dict()
    q = tr[tr["POLICY_OUT_OF_SURRENDER_DATE"] >= Q4_START].groupby("TERM")["LAPSE_90"].agg(["mean", "size"])
    q4, fell = {}, []
    for t, r in base.items():
        if t in q.index and q.loc[t, "size"] >= MIN_POOL:
            q4[t] = float(q.loc[t, "mean"])
        else:
            q4[t] = r
            fell.append(t)
    return base, q4, fell


# ---- the run ------------------------------------------------------------------------------------------------------------------------------
def coverage(d):
    out = []
    for s in ("TRAIN", "TEST", "GAP"):
        g = d[d["SPLIT"] == s]
        c = {"rows": len(g)}
        if s != "GAP":
            m = g[g["OUTCOME_OK"]]
            c.update(immature=int((~g["MATURE"]).sum()), bad_outcome=int((g["MATURE"] & ~g["LAPSE_90"].isin([0, 1])).sum()), mature_rows=len(m),
                     incomplete=int((~m["COMPLETE"]).sum()), unsupported_level=int((m["COMPLETE"] & ~m["SUPPORTED"]).sum()), scored=int(m["SCORED"].sum()),
                     unmatched=int((m["MATCH_LEVEL"] == 0).sum()), match_own=int((m["MATCH_LEVEL"] == 1).sum()), match_sister=int((m["MATCH_LEVEL"] == 2).sum()))
            c.update({f"missing_{v}": int(m[v].isna().sum()) for v in ("NB", "T1", "TK", "POLICY_RENEWAL_CREDITING_RATE", "IG_EFF", "AV_ASOF", AV)})
            if s == "TEST":
                c.update(unseen_channel=int(m["UNSEEN_CH"].sum()), unseen_product=int(m["UNSEEN_PROD"].sum()))
        out += [("COVERAGE", s, "", k, str(v)) for k, v in c.items()]
    return out


def analyze(raw, ck, T):
    """Fills the tables T (five row lists); findings go to ck."""
    d = prepare(raw, ck)
    if d is None or ck.n[FATAL]:
        return
    d["OUTCOME_OK"] = d["MATURE"] & d["LAPSE_90"].isin([0, 1])
    d["COMPLETE"] = d[NEEDED].notna().all(axis=1)  # common rows: every input of every model
    tr_idx = (d["SPLIT"] == "TRAIN") & d["OUTCOME_OK"] & d["COMPLETE"]
    if ck.test(FATAL, "train_rows", "TRAIN", not tr_idx.any(), "no complete mature training rows"):
        return
    d = pool(d, tr_idx)
    sch = schema(d[tr_idx])  # levels and references from TRAIN only; a test level outside it is unsupported and not scored
    d["SUPPORTED"] = np.logical_and.reduce([d[v].isin(sch[v][2]) for v in CATS])
    d["SCORED"] = d["SPLIT"].isin(["TRAIN", "TEST"]) & d["OUTCOME_OK"] & d["COMPLETE"] & d["SUPPORTED"]
    ck.test(CORE, "test_rows", "TEST", not (d["SCORED"] & (d["SPLIT"] == "TEST")).any(), "no scored test rows")
    T["metrics.csv"] += coverage(d)
    tr, sc = d[tr_idx], d[d["SCORED"]].copy()
    base, q4, fell = references(tr)
    T["metrics.csv"] += [("REFERENCE", "TERM_BASE", t, "train_rate", f"{r:.4f}") for t, r in sorted(base.items()) if (tr["TERM"] == t).sum() >= MIN_N]
    T["metrics.csv"] += [("REFERENCE", "TERM_4Q", t, "fallback_to_term_base", str(int(t in fell))) for t in sorted(q4)]
    sc["P_TERM_BASE"], sc["P_TERM_4Q"] = sc["TERM"].map(base), sc["TERM"].map(q4)
    fits = {}
    for name, extra in FITS.items():
        lin = BASE_LIN + extra
        T["metrics.csv"].append(("FORMULA", name, "", "terms", " + ".join(["LAPSE_90 ~ 1"] + lin + [f"C({v})" for v in CATS])))
        try:
            f = fit_model(tr, lin, sch)
        except FitError as e:
            ck.note(CORE, "fit_status", name, str(e))
            T["metrics.csv"].append(("FIT", name, "", "status", str(e)))
            continue
        ck.ok(CORE, "fit_status", name)
        fits[name] = f
        sc[f"P_{name}"] = predict(sc, lin, sch, f)
        res = f["res"]
        T["metrics.csv"] += [("FIT", name, "", k, str(v)) for k, v in (
            ("status", "ok"), ("n", len(tr)), ("events", int(tr["LAPSE_90"].sum())), ("clusters_oos_month", f["clusters"]), ("absorbed_columns", len(f["absorbed"])),
            ("log_likelihood", fit_e.fmt(res.llf)), ("null_log_likelihood", fit_e.fmt(res.llnull)), ("pseudo_r2_mcfadden", fit_e.fmt(1 - res.llf / res.llnull)),
            ("aic", fit_e.fmt(2 * len(f["b"]) - 2 * res.llf)), ("warnings", ";".join(f["warnings"]) or "none"))]
        if f["warnings"]:
            ck.note(WARN, "fit_warnings", name, ";".join(f["warnings"]))
        se = np.sqrt(np.diag(f["cov"]))
        for i, k in enumerate(f["names"]):
            v = k.split("=")[0]
            col = "(intercept)" if k == "const" else v
            n = len(tr) if "=" not in k else sch[v][2][k.split("=", 1)[1]]
            T["coefficients.csv"].append((name, k, col, "n", str(n)))
            if "=" not in k or n >= MIN_N:  # a level of fewer than MIN_N units returns its n only
                z = f["b"][i] / se[i]
                T["coefficients.csv"] += [(name, k, col, m, fit_e.fmt(x)) for m, x in (("estimate", f["b"][i]), ("se", se[i]), ("z", z), ("p", 2 * norm.sf(abs(z))))]
        T["coefficients.csv"] += [(name, k, k.split("=")[0], "status", "absorbed") for k in f["absorbed"]]
    if "F1" in fits and "F2" in fits:
        f1, f2 = fits["F1"], fits["F2"]
        resid = float(np.abs(f1["X"] - f2["X"] @ np.linalg.lstsq(f2["X"], f1["X"], rcond=None)[0]).max())  # F1's columns lie in the span of F2's
        nested = len(f1["X"]) == len(f2["X"]) and resid < 1e-6 and f2["res"].llf >= f1["res"].llf - 1e-6
        ck.test(CORE, "nesting", "F1_in_F2", not nested, "F1 is not nested in F2 on the same rows")
        try:
            est, s, stat, p = wald_equal(f2, "NB_TK", "YC")
            T["coefficients.csv"] += [("WALD", "F2", "NB_TK=YC", k, fit_e.fmt(v)) for k, v in (("estimate_diff", est), ("se", s), ("chi2", stat), ("df", 1), ("p", p))]
            ck.ok(CORE, "wald", "F2")
        except (FitError, ValueError):  # a coefficient absorbed or not in the fit
            ck.note(CORE, "wald", "F2", "not computable")
    ids = [m for m in MODELS if f"P_{m}" in sc]
    for m in sorted(set(MODELS) - set(ids)):
        ck.note(CORE, "model_scores_absent", m, "")
    for s in ("TRAIN", "TEST"):
        g = sc[sc["SPLIT"] == s]
        y, av = g["LAPSE_90"].to_numpy(float), g[AV].to_numpy(float)
        for m in ids:
            p = g[f"P_{m}"].to_numpy(float)
            T["metrics.csv"] += rows(s, m, "", cell(y, p, av))
            for mo, h in g.groupby("MONTH"):
                T["monthly.csv"] += rows(s, m, mo, cell(h["LAPSE_90"].to_numpy(float), h[f"P_{m}"].to_numpy(float), h[AV].to_numpy(float), full=False))
            dec = np.minimum((p * 10).astype(int), 9)  # fixed deciles [0,.1) .. [.9,1]
            for k in range(10):
                c = cell(y[dec == k], p[dec == k], av[dec == k], full=False)
                T["calibration.csv"] += rows(s, m, str(k), {a: c[a] for a in ("n", "actual_rate", "predicted_rate") if a in c})


def manifest(ck, n_pulled, synthetic):
    ex = [("run", "status", ck.status), ("run", "synthetic", int(synthetic)), ("run", "version", VERSION), ("run", "train_end", TRAIN_END.date()),
          ("run", "test_start", TEST_START.date()), ("run", "av_round_unit", batch3.AV_UNIT),
          ("run", "assumption", "pricing cutoff = 14th of the month before the out-of-surrender month; decision timing and static descriptors taken as given"),
          ("run", "limitation", "retrospective out-of-time check on historical snapshots, not a prospective trial")]
    ex += [("run", f"n_{c}", ck.n[c]) for c in batch4.CLASSES]
    return fit_e.manifest_rows(n_pulled) + [("MANIFEST", a, "", b, str(c)) for a, b, c in ex] + ck.rows


def run(raw, t10, out_dir=OUT_DIR, synthetic=False, log=print):
    """Everything after the pull: raw = f5_inputs.SQL_DATA's frame, t10 = (n, lapse count) of term 10. Returns (absolute zip path, status). A fatal data problem
    writes all five members with empty tables (manifest.csv names it), file named ..._FATAL.zip; an incomplete run is named ..._INCOMPLETE.zip."""
    ck, T = Checks(), {f: [] for f in FILES}
    try:
        analyze(raw, ck, T)
        if not ck.n[FATAL]:
            T["metrics.csv"] += fit_e.term10_rows(*t10)
            batch4.contract_check(T, ck)
    except Exception as e:  # a crash is a finding, never silence and never its message
        ck.note(FATAL, "analysis_error", "batch5", type(e).__name__)
    if ck.n[FATAL]:
        T = {f: [] for f in FILES}
    T["manifest.csv"] = manifest(ck, len(raw), synthetic)
    suffix = "_FATAL" if ck.n[FATAL] else "_INCOMPLETE" if ck.n[CORE] else ""
    path = batch4.write(os.path.join(out_dir, f"batch5{'_synthetic' if synthetic else ''}_{time.strftime('%Y%m%d_%H%M')}{suffix}.zip"), T)
    for line in ck.lines:
        log(line)
    return path, ck.status


def pull():
    import f5_inputs  # the SQL module: only the pull needs it
    from run_sql import login
    with login() as conn:
        cur = conn.cursor()
        cur.execute(f5_inputs.SQL_DATA)
        raw = pd.DataFrame(cur.fetchall(), columns=[c[0] for c in cur.description])
        cur.execute(fit_e.SQL_TERM10)
        n, nl = cur.fetchone()
    return raw, (int(n), int(nl or 0))


def main():
    raw, t10 = pull()
    print(f"pulled {len(raw)} rows (term 10: {t10[0]} units, reported separately)", flush=True)
    path, status = run(raw, t10)
    print(path)
    if status == "ok":
        print("Upload this one file.")
        return 0
    print(f"STATUS {status.upper()}: see the RUN_CHECK rows in manifest.csv. Upload the file anyway; the failures are named in it.")
    return 1


if __name__ == "__main__":
    sys.exit(main())
