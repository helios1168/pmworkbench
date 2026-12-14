"""Batch 4 estimates: executable model specifications, joint inference, nonlinear / interaction examples and +25 / +35 / +50 bp scenarios.
No database, no file I/O. Caller: a fresh batch3.prepare(raw) frame (its columns are used as named; nothing is changed in place).

    tables = b4_models.build(df, het_min=batch3.HET_MIN, log=None)    # dict[str filename incl .csv -> list of 5-tuples, no header]

Every table has fit_e.LAYOUT's five text columns SECTION, ITEM, COLUMN_NAME, METRIC, VALUE. Fits are fit_e.fit_one's (logit, controls of E1 / E10,
OOS-month clustered covariance primary, cohort clustered covariance as a check); a model that is separated, absorbed, skipped or errors is a row, never a crash.
Rates are in percent points. A slope is in percentage points of 90-day lapse probability per +1 percent point (fit_e's ame_x100). R alone = the renewal rate
moves and nothing else: the columns that contain it (POLICY_RENEWAL_CREDITING_RATE, RG, NG2, NG2_BAND, DROP) are shifted together, every derived term
(squares, hinges, indicator, ratios, products) is rebuilt from the shifted columns and the design is rebuilt; RG_only / NGB_only shift one gap column.
Slopes use the exact derivative of the design (central difference of the rebuilt design, step 0.01 pp) with the delta method on the fit's own full
covariance, so a combination of coefficients or of groups uses the joint covariance (never a sum of standard errors).

Tables (all rows 5 text columns; layout below is exact):
  models.csv       SECTION = model. (model, "fit", col, metric): fit_e's metric rows (status, n, events, dropped, excluded, absorbed_columns, clusters_*, llf, aic,
                   warnings, error, and ("ame_x100", variable, estimate|se|se_cohort)). (model, "spec", "", key): role (planned | exploratory), group, outcome, window_days,
                   family, formula, rate_terms, controls, interactions, fixed_effects, reference_levels, filters, filter_text, weights, cluster_primary, cluster_check,
                   same_sample_group, sample_vs_baseline (equal | subset | different), n_baseline_rows, scenarios, curves, smooth, factor, absorbed_terms, note, version, and,
                   for a skipped model, ("fit","","status","skipped_...") with its n. (model, "fit", "", "postfit_error") if a post-fit step failed.
  terms.csv        (model, term, source_column, metric): role (intercept | rate_term | rate_interaction | fixed_effect | control | control_level), kind, level_n, status (kept | absorbed),
                   reference (the factor's reference level), formula (derived terms), pooling.
  coefficients.csv fit_e's coefficient rows (model, term, column, estimate | se | z | p | ci_low | ci_high | se_cohort | z_cohort | p_cohort | n | status absorbed).
  covariance.csv   (model, term_i, term_j, "cov" | "cov_cohort", value) for the rate terms and their interactions only.
  effects.csv      SLOPE   (model, "<var>|ALL" or "<var>|<factor>=<level>" or "<var>|LOG_AV=p25|p75", n, estimate (x100), se, ci_low, ci_high, z, p, se_cohort, p_cohort, status)
                   DIFF    (model, "<var>|<factor>=<a>|vs|<factor>=<ref>" or "<var>|LOG_AV=p75|vs|LOG_AV=p25": same metrics; the difference of two predicted-probability slopes with the joint gradient)
                   OMNIBUS (model, "<var>|<factor>|slope_equality" or "<factor>|coef_interactions" or "LOG_AV|coef_interactions": chi2, df, p, chi2_cohort, p_cohort, status)
                   var = R_alone | RG_only | NGB_only. A group below het_min units or MIN_EVENTS events / non-events is n + status skipped_*; a model with a threshold indicator has
                   status nonsmooth_see_scenarios; a variable not in the model has status not_in_model.
  scenarios.csv    SECTION "SCENARIOS", ITEM "<model>|ALL" or "<model>|<AVBAND level>", COLUMN_NAME "baseline" or "shift_25bp" | "shift_35bp" | "shift_50bp"; metrics: n; baseline:
                   predicted_lapse, retained_av; shift: delta_lapse (+ _se, _ci_low, _ci_high, _ci_excludes_zero), delta_lapse_count (+ _ci_low, _ci_high), retained_av,
                   incremental_retained_av (the difference of the two published sums; + _ci_low, _ci_high, each rounded on its own from the unrounded delta-method interval,
                   so a rounded bound can sit on either side of the published difference; _ci_excludes_zero is from the unrounded interval), extra_annual_cost (shift x retained value after), break_even_value_per_retained_dollar, break_even_status.
                   Every AV sum goes through batch3.av_sum (>= MIN_N units, nearest 10,000,000); the increment and the break-even are computed from the published rounded
                   sums only; the break-even is omitted unless the published increment and the published cost each reach one rounding unit (status nonpositive_increment | rounding_indeterminate |
                   suppressed | ok). A model's table is gated as one (batch3.table: one cell with 0 < n < MIN_N gives n only plus (model|gate, suppressed_small_cell)).
                   Scenario models (the rows of the baseline fit): E1_cs, E10, R1, I_AV, X_QUAD, X_HINGE, X_NEGPOS, X_BELOW. The expected change is of the 90-day lapse; the cost is
                   one year of the added crediting on the retained opening value: neither is a realised gain.
  curves.csv       SECTION "CURVE", ITEM model, COLUMN_NAME "<group>|shift_<bp>bp" (-100 .. 100 step 25), metrics: n, predicted_lapse (adjusted mean prediction, R alone shifted),
                   se, ci_low, ci_high, support_share (rows whose shifted RG and NG2_BAND stay within the baseline sample's 1st to 99th percentiles), status ok | unsupported_extrapolation
                   (below 0.8 share: no estimate). Models: E10, R1, I_AV (per AV band), X_QUAD, X_HINGE, X_NEGPOS, X_BELOW.
  diagnostics.csv  FIT: (model, "fit", "", cond_scaled, n_params, events_per_param, max_abs_corr_rate_terms, cohort_se_ratio_max).
                   SUPPORT (baseline rows): ITEM "ALL" | "OOS_YEAR=y" | "TERM=t" | "PRODUCT=p" | "AVBAND=b" | "OOS_YEAR=y|PRODUCT=p"; n, events, nonevents, clusters_oos_month, n_cohorts,
                   n_cohort_rate_offers (distinct cohort x renewal rate; independent_decisions = not_established), distinct_R, distinct_NB, sd_{R,NB,RG,NGB},
                   within_cell_sd_{R,NB,RG,NGB} (after product x OOS-quarter cell means), corr_within_R_NB, weak_support, weak_reason. A group under MIN_N is n only.
DIFF compares predicted-probability slopes, which differ between groups even at one log-odds coefficient (the slope is p (1 - p) times it); OMNIBUS coef_interactions is the log-odds-scale test.
Specs are data: formula, filters (name and text), roles, references and absorbed terms are written from the same dict that is fitted.
A fit that is not ok (separated, rate_absorbed, skipped, error) has its status row in models.csv, ("SLOPE", model, "R_alone|ALL", "status", "unsupported_fit_<status>") in effects.csv and, for
a scenario model, ("SCENARIOS", model, "", "status", "unsupported_fit_<status>") in scenarios.csv; nothing is estimated from it. A term of a rate variable that fit_e's absorbed-column check
would drop makes the fit rate_absorbed (spec["focus"], a narrow extension of fit_e.is_rate), so no linear dependency is reported as a fitted estimate.
Planned: E1_cs / E10 / R1 / I_AV / I_TERM / I_SIZE and the robustness fits R_* are fitted on E10's complete rows (spec["same_sample"]); the S_AVBAND= / S_TERM= subgroup refits
are E10 on one level (skipped under het_min units or 50 events / non-events). Exploratory: the nonlinear X_* fits, the rate by period / channel / age / qualification fits,
S_OOS_YEAR= / S_PRODUCT= refits. Subgroup refits are separate fits (no joint covariance between them): differences are tested only inside the pooled interaction fits.
"""
from __future__ import annotations

import os
import sys

import numpy as np
import pandas as pd
from scipy.stats import chi2, norm

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import batch3  # noqa: E402
import fit_e  # noqa: E402

VERSION = "b4_models v1"
MIN_N, HET_MIN, AV, AV_UNIT = fit_e.MIN_N, batch3.HET_MIN, batch3.AV, batch3.AV_UNIT
MIN_EVENTS = 50  # a subgroup / group with fewer events or non-events is not estimated or reported
H = 0.01  # percent points, central difference of the design
SHIFTS = batch3.SHIFTS  # 0.25, 0.35, 0.50 percent points
CURVE_BP = tuple(range(-100, 101, 25))
SUPPORT_SHARE = 0.8
WEAK_DISTINCT = 5
Z95 = float(norm.ppf(0.975))
BASE_LIN = ["IG_EFF", "RG", "NG2_BAND", "LOG_AV"]
RENEW = ("POLICY_RENEWAL_CREDITING_RATE", "RG", "NG2", "NG2_BAND", "DROP")  # the columns that contain the renewal rate
SHIFT_VARS = {"R_alone": RENEW, "RG_only": ("RG",), "NGB_only": ("NG2_BAND",)}
FE_VARS = ("PRODUCT", "OOS_QUARTER", "OOS_MONTH", "PROD_QTR", "AVBAND")
REQUIRED = sorted({"IG_EFF", "RG", "NG2", "NG2_BAND", "NMS_BAND", "DROP", "POLICY_INITIAL_CREDITING_RATE", "POLICY_RENEWAL_CREDITING_RATE", "NM2_BAND_RATE",
                   "NM2_BAND_LEVEL", "NM2_ISSUE_N", "OOS_YEAR", "LOG_AV", AV, "LAPSE_90", "COHORT", "OOS_MONTH", "AVBAND"} | set(fit_e.CAT))
DERIVED = {  # name: (formula, unit); recomputed by derive() after every shift
    "ABS_NGB": ("abs(NG2_BAND)", "pp"), "POS_NGB": ("max(NG2_BAND, 0)", "pp"), "NEG_NGB": ("max(-NG2_BAND, 0)", "pp"),
    "NGB_SQ": ("NG2_BAND^2", "pp^2"), "NGB_HINGE": ("max(NG2_BAND + 1, 0), knot at -1 pp", "pp"), "BELOW_NB": ("1 if NG2_BAND < 0 else 0", "indicator"),
    "IG_X_NGB": ("IG_EFF * NG2_BAND", "pp^2"), "DROP_X_NGB": ("DROP * NG2_BAND", "pp^2"),
    "R_X_NB": ("POLICY_RENEWAL_CREDITING_RATE * NM2_BAND_RATE", "pp^2"),
    "REL_DROP": ("DROP / POLICY_INITIAL_CREDITING_RATE, null where the initial rate <= 0", "ratio"),
    "R_OVER_NB": ("POLICY_RENEWAL_CREDITING_RATE / NM2_BAND_RATE, null where the benchmark rate <= 0", "ratio"),
    "RG_X_LOGAV": ("RG * LOG_AV", "pp x log"), "NGB_X_LOGAV": ("NG2_BAND * LOG_AV", "pp x log")}
BASE_COLS = set(RENEW) | {"IG_EFF", "POLICY_INITIAL_CREDITING_RATE", "NM2_BAND_RATE", "LOG_AV"}
lg = lambda z: 1 / (1 + np.exp(-z))
fmt = fit_e.fmt


def derive(d):
    """Add (or recompute, in place) the derived rate terms of DERIVED on frame d. Guards: ratios are null where the denominator is not positive."""
    n, i, r, nb = d["NG2_BAND"], d["POLICY_INITIAL_CREDITING_RATE"], d["POLICY_RENEWAL_CREDITING_RATE"], d["NM2_BAND_RATE"]
    d["ABS_NGB"], d["POS_NGB"], d["NEG_NGB"] = n.abs(), n.clip(lower=0), (-n).clip(lower=0)
    d["NGB_SQ"], d["NGB_HINGE"] = n ** 2, (n + 1).clip(lower=0)
    d["BELOW_NB"] = (n < 0).astype(float).where(n.notna())
    d["IG_X_NGB"], d["DROP_X_NGB"], d["R_X_NB"] = d["IG_EFF"] * n, d["DROP"] * n, r * nb
    d["REL_DROP"], d["R_OVER_NB"] = (d["DROP"] / i).where(i > 0), (r / nb).where(nb > 0)
    d["RG_X_LOGAV"], d["NGB_X_LOGAV"] = d["RG"] * d["LOG_AV"], n * d["LOG_AV"]
    return d


# ---- specs --------------------------------------------------------------------------------------------------------------------------------
def mk(role, group, lin, cat=None, inter=(), filters=("e10_rows",), y="LAPSE_90", **kw):
    """One executable spec (fit_e's keys plus role / group / filters / focus). Hierarchy: an interaction needs its variable and its factor as main terms."""
    cat = list(fit_e.CAT if cat is None else cat)
    for x, c in inter:
        if x not in lin or c not in cat:
            raise ValueError(f"interaction {x}:{c} without both main terms (hierarchy)")
    focus = tuple(dict.fromkeys([v for v in lin if v != "LOG_AV"] + [x for x, _ in inter]))
    return {**dict(y=y, lin=list(lin), cat=cat, inter=[tuple(i) for i in inter], bucket=[], rows=None, calib=False, role=role, group=group,
                   filters=tuple(filters), focus=focus, same_sample=False, scenario=False, curve=False, smooth=True, factor=None, size=False, wald=(), note=""), **kw}


def minus(*drop, add=()):
    return [c for c in fit_e.CAT if c not in drop] + list(add)


def two(c):
    return [("RG", c), ("NG2_BAND", c)]


def make_specs(d, base, het_min):
    """name -> spec, and the filter registry name -> (text, function). base = the baseline frame (E10's complete rows)."""
    flt = {"e10_rows": ("NM2_BAND_LEVEL is not null", lambda x: x["NM2_BAND_LEVEL"].notna()),
           "level1": ("NM2_BAND_LEVEL = 1", lambda x: x["NM2_BAND_LEVEL"] == 1),
           "issue_n10": ("NM2_ISSUE_N >= 10", lambda x: x["NM2_ISSUE_N"] >= 10),
           "no_term3": ("SURRENDER_CHARGE_PERIOD <> 3", lambda x: x["TERM"] != "3"),
           "has_NMS_BAND": ("NMS_BAND is not null", lambda x: x["NMS_BAND"].notna()), "has_DROP": ("DROP is not null", lambda x: x["DROP"].notna())}
    lo = {c: base[c].quantile([0.01, 0.99]).to_numpy() for c in ("RG", "NG2_BAND")}
    flt["trim"] = ("RG and NG2_BAND within the baseline sample's 1st to 99th percentile",
                   lambda x: x["RG"].between(*lo["RG"]) & x["NG2_BAND"].between(*lo["NG2_BAND"]))
    P, X = "planned", "exploratory"
    S = {}
    S["E1_cs"] = mk(P, "baseline", ["IG_EFF", "RG", "LOG_AV"], same_sample=True, scenario=True, note="E1 variables on E10's rows; R alone moves RG only")
    S["E10"] = mk(P, "baseline", BASE_LIN, same_sample=True, scenario=True, curve=True, note="batch 3 E10")
    S["R1"] = mk(P, "baseline", BASE_LIN, cat=fit_e.CAT + ["AVBAND"], same_sample=True, scenario=True, curve=True, note="E10 + account-value band fixed effects (size adjusted)")
    S["I_AV"] = mk(P, "interaction", BASE_LIN, cat=fit_e.CAT + ["AVBAND"], inter=two("AVBAND"), factor="AVBAND", same_sample=True, scenario=True, curve=True,
                   note="both renewal gaps x account-value band, pooled")
    S["I_TERM"] = mk(P, "interaction", BASE_LIN, inter=two("TERM"), factor="TERM", same_sample=True, note="both renewal gaps x term, pooled; term 3 is a level of the factor")
    S["I_SIZE"] = mk(P, "interaction", BASE_LIN + ["RG_X_LOGAV", "NGB_X_LOGAV"], same_sample=True, size=True, wald=("RG_X_LOGAV", "NGB_X_LOGAV"),
                     note="both renewal gaps x continuous log account value; slopes at the 25th and 75th percentile of LOG_AV")
    S["R_NOPERIOD"] = mk(P, "robustness", BASE_LIN, cat=minus("OOS_QUARTER"), same_sample=True, note="no period fixed effect")
    S["R_NOPROD"] = mk(P, "robustness", BASE_LIN, cat=minus("PRODUCT"), same_sample=True, note="no product fixed effect")
    S["R_MONTHFE"] = mk(P, "robustness", BASE_LIN, cat=minus("OOS_QUARTER", add=["OOS_MONTH"]), same_sample=True, note="OOS-month fixed effects instead of quarter")
    S["R_PRODQTR"] = mk(P, "robustness", BASE_LIN, cat=minus("PRODUCT", "OOS_QUARTER", add=["PROD_QTR"]), same_sample=True, note="product x OOS-quarter cell fixed effects")
    S["R_LEVEL1"] = mk(P, "robustness", BASE_LIN, filters=("e10_rows", "level1"), note="benchmark matched at level 1 only (batch 3 R2)")
    S["R_ISSUEN10"] = mk(P, "robustness", BASE_LIN, filters=("e10_rows", "issue_n10"), note="benchmark issue count >= 10 (batch 3 R3)")
    S["R_NO_T3"] = mk(P, "robustness", BASE_LIN, filters=("e10_rows", "no_term3"), note="term 3 excluded")
    S["R_TRIM"] = mk(P, "robustness", BASE_LIN, filters=("e10_rows", "trim"), note="extreme RG / NG2_BAND tails excluded")
    S["R_NMS"] = mk(P, "robustness", ["IG_EFF", "RG", "NMS_BAND", "LOG_AV"], filters=("e10_rows", "has_NMS_BAND"), twin=True,
                    note="Treasury-based benchmark gap (batch 3 D1); R alone moves RG only")
    S["R_DROP"] = mk(P, "robustness", ["IG_EFF", "DROP", "NG2_BAND", "LOG_AV"], filters=("e10_rows", "has_DROP"), twin=True, note="renewal minus initial rate (batch 3 D2)")
    for var, role in (("AVBAND", P), ("TERM", P), ("OOS_YEAR", X), ("PRODUCT", X)):
        for lv in sorted(base[var].dropna().unique()):
            key = f"{var}={lv}"
            flt[f"sub_{key}"] = (key, lambda x, v=var, l=lv: (x[v] == l).fillna(False))
            S[f"S_{key}"] = mk(role, "subgroup", BASE_LIN, filters=("e10_rows", f"sub_{key}"), subgroup=key, note="E10 refit on one level")
    nl = lambda name, lin, **kw: S.__setitem__(name, mk(X, "nonlinear", lin, **kw))
    nl("X_NEGPOS", ["IG_EFF", "RG", "POS_NGB", "NEG_NGB", "LOG_AV"], scenario=True, curve=True, note="NG2_BAND split into its positive and negative part (no NG2_BAND term: they sum to it)")
    nl("X_QUAD", BASE_LIN + ["NGB_SQ"], scenario=True, curve=True, note="quadratic in NG2_BAND")
    nl("X_HINGE", BASE_LIN + ["NGB_HINGE"], scenario=True, curve=True, note="piecewise linear in NG2_BAND, knot at -1 pp")
    nl("X_BELOW", BASE_LIN + ["BELOW_NB"], scenario=True, curve=True, smooth=False, note="indicator: renewal rate below the benchmark; no local slope (jump), contrasts only")
    nl("X_REL", BASE_LIN + ["REL_DROP"], note="relative drop from the initial rate")
    nl("X_RATIO", ["IG_EFF", "RG", "R_OVER_NB", "LOG_AV"], note="ratio of the renewal rate to the benchmark instead of the gap")
    nl("X_IGxNGB", BASE_LIN + ["IG_X_NGB"], note="initial gap x benchmark gap")
    nl("X_DROPxNGB", ["IG_EFF", "DROP", "NG2_BAND", "DROP_X_NGB", "LOG_AV"], filters=("e10_rows", "has_DROP"), note="drop x benchmark gap")
    nl("X_RxNB", ["IG_EFF", "POLICY_RENEWAL_CREDITING_RATE", "NM2_BAND_RATE", "R_X_NB", "LOG_AV"], note="renewal rate x benchmark rate with both main terms")
    for name, c in (("X_RxPERIOD", "OOS_YEAR"), ("X_RxCHANNEL", "CHANNEL"), ("X_RxAGE", "AGEBAND"), ("X_RxQ", "Q_NQ_IND")):
        S[name] = mk(X, "interaction", BASE_LIN, cat=fit_e.CAT + ([c] if c not in fit_e.CAT else []), inter=two(c), factor=c, note=f"both renewal gaps x {c}")
    for s in S.values():
        s["rows"] = (lambda x, fs=s["filters"]: np.logical_and.reduce([flt[f][1](x) for f in fs]))
    return S, flt


# ---- design, slopes, inference ------------------------------------------------------------------------------------------------------------
def xdesign(d, spec, keep, shift=None, set_=None):
    """The fit's design matrix (kept columns) on frame d with columns set to values (set_) and columns shifted by amounts (shift); derived terms rebuilt."""
    need = set(spec["lin"]) | set(spec["cat"]) | {v for p in spec["inter"] for v in p} | BASE_COLS
    f = d[[c for c in d.columns if c in need]].copy()
    for k, v in (set_ or {}).items():
        f[k] = v
    for k, s in (shift or {}).items():
        if k in f:  # build() has checked that the frame has every renewal column
            f[k] = f[k] + s
    derive(f)
    return fit_e.design(f, spec)[0][:, keep]


def shift_of(var, s):
    return {c: s for c in SHIFT_VARS[var]}


def zmat(d, spec, keep, var, set_=None):
    """d design / d (shift of var), central difference."""
    return (xdesign(d, spec, keep, shift_of(var, H), set_) - xdesign(d, spec, keep, shift_of(var, -H), set_)) / (2 * H)


def slope(b, X, Z, wt):
    """Average (weights wt, summing to one) derivative of the lapse probability along Z = dX/ds and its gradient in b."""
    p = lg(X @ b)
    w, zb = p * (1 - p), Z @ b
    return float(wt @ (w * zb)), (w * (1 - 2 * p) * zb * wt) @ X + (w * wt) @ Z


def contrast(b, X0, X1, wvec):
    """sum(wvec * (p1 - p0)) and its gradient in b."""
    p0, p1 = lg(X0 @ b), lg(X1 @ b)
    return float(wvec @ (p1 - p0)), (wvec * p1 * (1 - p1)) @ X1 - (wvec * p0 * (1 - p0)) @ X0


def se_of(g, V):
    return None if V is None else float(np.sqrt(max(g @ V @ g, 0.0)))


def infer(section, name, col, n, est, g, st, scale=1.0):
    """Rows of one estimate: delta-method se (month clustered) and the cohort clustered check from the fit's full covariances."""
    rows = [(section, name, col, "n", str(n))]
    se = se_of(g, st["cov"])
    if se is None or not np.isfinite(est) or not np.isfinite(se) or se <= 0:
        return rows + [(section, name, col, "status", "no_valid_se")]
    z = est / se
    rows += [(section, name, col, k, fmt(v)) for k, v in (("estimate", scale * est), ("se", scale * se), ("ci_low", scale * (est - Z95 * se)),
                                                          ("ci_high", scale * (est + Z95 * se)), ("z", z), ("p", 2 * norm.sf(abs(z))))]
    sc = se_of(g, st["cov_c"])
    if sc and np.isfinite(sc):
        rows += [(section, name, col, "se_cohort", fmt(scale * sc)), (section, name, col, "p_cohort", fmt(2 * norm.sf(abs(est / sc))))]
    return rows + [(section, name, col, "status", "ok")]


def wald(section, name, col, dvec, G, st):
    """chi2 test dvec = 0 where the quantities have gradient rows G: dvec' (G V G')^-1 dvec, month and cohort covariances."""
    rows = []
    for tag, V in (("", st["cov"]), ("_cohort", st["cov_c"])):
        if V is None:
            continue
        try:
            q = float(dvec @ np.linalg.solve(G @ V @ G.T, dvec))
            rows += [(section, name, col, "chi2" + tag, fmt(q)), (section, name, col, "p" + tag, fmt(chi2.sf(q, len(dvec))))]
        except np.linalg.LinAlgError:
            rows.append((section, name, col, "status" + tag, "singular_covariance"))
    return rows + [(section, name, col, "df", str(len(dvec)))] if rows else rows


def group_list(d, y, factor, het_min):
    """[(level, mask, n, status or None)] for a factor: estimated only with >= het_min units and MIN_EVENTS events and non-events."""
    out = []
    for lv in sorted(d[factor].dropna().unique()):
        m = (d[factor] == lv).to_numpy(bool)
        n, ev = int(m.sum()), int(y[m].sum())
        why = f"skipped_lt_{max(het_min, MIN_N)}" if n < max(het_min, MIN_N) else "skipped_few_events" if min(ev, n - ev) < MIN_EVENTS else None
        out.append((lv, m.astype(float), n, why))
    return out


def is_inter(k, spec):
    return ":" in k and k.split(":")[0] in spec["focus"]


def inter_factor(k):
    return k.split(":", 1)[1].split("=")[0]


def effects(name, spec, st, het_min):
    d, X, keep, b = st["d"], st["X"], st["keep"], st["b"]
    y, rows, ones = d[spec["y"]].to_numpy(float), [], np.ones(len(d))
    if not spec["smooth"]:
        return [("SLOPE", name, f"{v}|ALL", "status", "nonsmooth_see_scenarios") for v in SHIFT_VARS]
    gl = group_list(d, y, spec["factor"], het_min) if spec["factor"] else []
    ok = [g for g in gl if g[3] is None]
    for var in SHIFT_VARS:
        Z = zmat(d, spec, keep, var)
        if not Z.any():
            rows.append(("SLOPE", name, f"{var}|ALL", "status", "not_in_model"))
            continue
        res = {}
        for lab, m, n, why in [("ALL", ones, len(d), None)] + gl:
            col = f"{var}|ALL" if lab == "ALL" else f"{var}|{spec['factor']}={lab}"
            if why:
                rows += [("SLOPE", name, col, "n", str(n)), ("SLOPE", name, col, "status", why)]
                continue
            est, g = slope(b, X, Z, m / n)
            res[lab] = (est, g, n)
            rows += infer("SLOPE", name, col, n, est, g, st, 100)
        if len(ok) >= 2:
            ref = ok[0][0]
            for lab, *_ in ok[1:]:
                (e1, g1, n1), (e0, g0, n0) = res[lab], res[ref]
                rows += infer("DIFF", name, f"{var}|{spec['factor']}={lab}|vs|{spec['factor']}={ref}", f"{n1}|{n0}", e1 - e0, g1 - g0, st, 100)
            D = np.array([res[lab][1] - res[ref][1] for lab, *_ in ok[1:]])
            rows += wald("OMNIBUS", name, f"{var}|{spec['factor']}|slope_equality", np.array([res[lab][0] - res[ref][0] for lab, *_ in ok[1:]]), D, st)
        elif spec["factor"]:
            rows.append(("OMNIBUS", name, f"{var}|{spec['factor']}|slope_equality", "status", "fewer_than_2_groups"))
        if spec["size"]:
            lv = {k: float(d["LOG_AV"].quantile(q)) for k, q in (("p25", 0.25), ("p75", 0.75))}
            r2 = {}
            for k, v in lv.items():
                est, g = slope(b, xdesign(d, spec, keep, set_={"LOG_AV": v}), zmat(d, spec, keep, var, {"LOG_AV": v}), ones / len(d))
                r2[k] = (est, g)
                rows += infer("SLOPE", name, f"{var}|LOG_AV={k}", len(d), est, g, st, 100)
            rows += infer("DIFF", name, f"{var}|LOG_AV=p75|vs|LOG_AV=p25", len(d), r2["p75"][0] - r2["p25"][0], r2["p75"][1] - r2["p25"][1], st, 100)
    terms = [i for i, k in enumerate(st["names"]) if k in spec["wald"] or (spec["factor"] and is_inter(k, spec) and inter_factor(k) == spec["factor"])]
    lab = "LOG_AV" if spec["size"] else spec["factor"]
    if terms:
        E = np.eye(len(b))[terms]
        rows += wald("OMNIBUS", name, f"{lab}|coef_interactions", b[terms], E, st)
    elif spec["factor"] or spec["size"]:
        rows.append(("OMNIBUS", name, f"{lab}|coef_interactions", "status", "no_interaction_terms_kept"))
    return rows


# ---- scenarios, curves ----------------------------------------------------------------------------------------------------------------------
def break_even(cost, incr):
    """(value text or None, status) from two published (rounded text or None) sums: cost = added crediting, incr = incremental retained value."""
    if cost is None or incr is None:
        return None, "suppressed"
    c, i = int(cost), int(incr)
    if i < -AV_UNIT:
        return None, "nonpositive_increment"
    if i <= AV_UNIT or c < AV_UNIT:  # a difference of two rounded sums is exact to +/- one unit; a cost under one unit may be rounded to 0
        return None, "rounding_indeterminate"
    return f"{c / i:.4f}", "ok"


def scenarios(name, spec, st):
    d, X, keep, b = st["d"], st["X"], st["keep"], st["b"]
    av, labs = d[AV].to_numpy(float), ["ALL"] + sorted(d["AVBAND"].dropna().unique())
    masks = [np.ones(len(d))] + [(d["AVBAND"] == lab).to_numpy(float) for lab in labs[1:]]
    ns = [int(m.sum()) for m in masks]
    p0 = lg(X @ b)
    ret0 = [batch3.av_sum((av * m) @ (1 - p0), n) for m, n in zip(masks, ns)]
    cells = [(f"{name}|{lab}", "baseline", n, {"predicted_lapse": fmt(m @ p0 / n), "retained_av": r}) for lab, m, n, r in zip(labs, masks, ns, ret0) if n]
    for s in SHIFTS:
        Xs = xdesign(d, spec, keep, shift_of("R_alone", s))
        ps = lg(Xs @ b)
        for lab, m, n, r0 in zip(labs, masks, ns, ret0):
            if not n:
                continue
            est, g = contrast(b, X, Xs, m / n)
            se = se_of(g, st["cov"])
            ret = batch3.av_sum((av * m) @ (1 - ps), n)
            ie, ig = contrast(b, X, Xs, -av * m)  # incremental retained value = sum av * (p0 - ps)
            ise = se_of(ig, st["cov"])
            incr = None if ret is None or r0 is None else str(int(ret) - int(r0))
            cost = batch3.av_sum(s / 100 * (av * m) @ (1 - ps), n)
            be, status = break_even(cost, incr)
            sums = lambda x: batch3.av_sum(x, n)
            met = {"delta_lapse": fmt(est), "delta_lapse_se": fmt(se), "delta_lapse_ci_low": fmt(est - Z95 * se), "delta_lapse_ci_high": fmt(est + Z95 * se),
                   "delta_lapse_ci_excludes_zero": str(int(abs(est) > Z95 * se)), "delta_lapse_count": fmt(n * est),
                   "delta_lapse_count_ci_low": fmt(n * (est - Z95 * se)), "delta_lapse_count_ci_high": fmt(n * (est + Z95 * se)), "retained_av": ret,
                   "incremental_retained_av": incr, "incremental_retained_av_ci_low": sums(ie - Z95 * ise), "incremental_retained_av_ci_high": sums(ie + Z95 * ise),
                   "incremental_retained_av_ci_excludes_zero": str(int(abs(ie) > Z95 * ise)),
                   "extra_annual_cost": cost, "break_even_value_per_retained_dollar": be, "break_even_status": status}
            cells.append((f"{name}|{lab}", f"shift_{round(s * 100)}bp", n, met))
    rows = batch3.table("SCENARIOS", cells)
    return [(a, f"{name}|gate" if b_ == "gate" else b_, c, e, f) for a, b_, c, e, f in rows]


def curves(name, spec, st, sup, het_min):
    d, keep, b = st["d"], st["keep"], st["b"]
    y = d[spec["y"]].to_numpy(float)
    gl = [("ALL", np.ones(len(d)), len(d), None)] + (group_list(d, y, spec["factor"], het_min) if spec["factor"] else [])
    rg, ngb, rows = d["RG"].to_numpy(float), d["NG2_BAND"].to_numpy(float), []
    for bp in CURVE_BP:
        s = bp / 100
        Xs = xdesign(d, spec, keep, shift_of("R_alone", s))
        ps = lg(Xs @ b)
        inside = ((rg + s >= sup["RG"][0]) & (rg + s <= sup["RG"][1]) & (ngb + s >= sup["NG2_BAND"][0]) & (ngb + s <= sup["NG2_BAND"][1])).astype(float)
        for lab, m, n, why in gl:
            col = f"{lab if lab == 'ALL' else spec['factor'] + '=' + lab}|shift_{bp}bp"
            if why:
                rows += [("CURVE", name, col, "n", str(n)), ("CURVE", name, col, "status", why)]
                continue
            share = float(m @ inside / n)
            rows += [("CURVE", name, col, "n", str(n)), ("CURVE", name, col, "support_share", f"{share:.4f}")]
            if share < SUPPORT_SHARE:
                rows.append(("CURVE", name, col, "status", "unsupported_extrapolation"))
                continue
            g = (m / n * ps * (1 - ps)) @ Xs
            est, se = float(m @ ps / n), se_of(g, st["cov"])
            rows += [("CURVE", name, col, k, fmt(v)) for k, v in (("predicted_lapse", est), ("se", se), ("ci_low", est - Z95 * se), ("ci_high", est + Z95 * se))]
            rows.append(("CURVE", name, col, "status", "ok"))
    return rows


# ---- diagnostics, terms, covariance -----------------------------------------------------------------------------------------------------------
def fit_diagnostics(name, spec, st):
    X, names, b = st["X"], st["names"], st["b"]
    G = X.T @ X
    s = np.sqrt(np.diag(G))
    ev = np.linalg.eigvalsh(G / np.outer(s, s))
    cond = float(np.sqrt(ev[-1] / ev[0])) if ev[0] > 0 else float("inf")
    foc = [i for i, k in enumerate(names) if fit_e.is_rate(k, spec) and X[:, i].std() > 0]
    corr = 0.0
    if len(foc) >= 2:
        c = np.corrcoef(X[:, foc], rowvar=False)
        corr = float(np.abs(c[~np.eye(len(foc), dtype=bool)]).max())
    ratio = 0.0
    if st["cov_c"] is not None and foc:
        ratio = float(np.max(np.sqrt(np.diag(st["cov_c"])[foc]) / np.sqrt(np.diag(st["cov"])[foc])))
    ev_n = int(st["d"][spec["y"]].sum())
    return [("FIT", name, "", k, v) for k, v in (("cond_scaled", f"{cond:.6g}"), ("n_params", str(X.shape[1])), ("events_per_param", f"{ev_n / X.shape[1]:.2f}"),
                                                ("max_abs_corr_rate_terms", f"{corr:.4f}"), ("cohort_se_ratio_max", f"{ratio:.4f}"))]


def covariance_rows(name, spec, st):
    idx = [i for i, k in enumerate(st["names"]) if fit_e.is_rate(k, spec)]
    rows = []
    for tag, V in (("cov", st["cov"]), ("cov_cohort", st["cov_c"])):
        if V is not None:
            rows += [(name, st["names"][i], st["names"][j], tag, fmt(V[i, j])) for i in idx for j in idx if j >= i]
    return rows


def ref_of(vc, v):
    return fit_e.REF.get(v) if fit_e.REF.get(v) in vc.index else vc.index[0]


def terms_rows(name, spec, fd):
    X, names, meta = fit_e.design(fd, spec)
    keep, absorbed = fit_e.independent_columns(X, names, spec)
    gone, rows, refs = set(absorbed), [], {v: ref_of(fit_e.levels(fd[v]), v) for v in spec["cat"]}
    for k in names:
        col, n = meta[k]
        add = lambda m, v: rows.append((name, k, col, m, str(v)))
        base, fac = k.split(":")[0], inter_factor(k) if is_inter(k, spec) else None
        var = k.split("=")[0]
        if k == "const":
            role, kind = "intercept", "constant"
        elif fac:
            role, kind = "rate_interaction", "interaction"
        elif base in spec["focus"]:
            role, kind = "rate_term", "continuous"
        elif "=" in k:
            role, kind = ("fixed_effect" if var in FE_VARS else "control_level"), "level"
        else:
            role, kind = "control", "continuous"
        add("role", role), add("kind", kind), add("status", "absorbed" if k in gone else "kept")
        if n is not None:
            add("level_n", n)
        if "=" in k and fac is None:
            add("reference", refs.get(var, ""))
            if var in ("CHANNEL", "PRODUCT"):
                add("pooling", f"levels under {fit_e.MIN_POOL} units pooled to other")
        if fac:
            add("reference", refs.get(fac, ""))
        if base in DERIVED:
            add("formula", DERIVED[base][0])
    return rows, sorted(gone)


# ---- support (baseline rows) ---------------------------------------------------------------------------------------------------------------
def support_rows(base, het_min):
    v = {"R": "POLICY_RENEWAL_CREDITING_RATE", "NB": "NM2_BAND_RATE", "RG": "RG", "NGB": "NG2_BAND"}
    cell = base.groupby(["PRODUCT", "OOS_QUARTER"])[list(v.values())].transform("mean")
    res = {k: base[c] - cell[c] for k, c in v.items()}
    groups = [("ALL", pd.Series(True, index=base.index))]
    for f in ("OOS_YEAR", "TERM", "PRODUCT", "AVBAND"):
        groups += [(f"{f}={lv}", base[f] == lv) for lv in sorted(base[f].dropna().unique())]
    groups += [(f"OOS_YEAR={y}|PRODUCT={p}", (base["OOS_YEAR"] == y) & (base["PRODUCT"] == p)) for y, p in sorted(set(zip(base["OOS_YEAR"], base["PRODUCT"])))]
    rows = []
    for item, m in groups:
        g, m = base[m.fillna(False)], m.fillna(False)
        n, ev = len(g), int(g["LAPSE_90"].sum())
        add = lambda k, x: rows.append(("SUPPORT", item, "", k, str(x)))
        add("n", n)
        if n < MIN_N:
            continue
        coh = g[g["COHORT"] != "missing"]
        r = {k: x[m] for k, x in res.items()}
        add("events", ev), add("nonevents", n - ev), add("clusters_oos_month", g["OOS_MONTH"].nunique()), add("n_cohorts", coh["COHORT"].nunique())
        add("n_cohort_rate_offers", len(coh[["COHORT", "POLICY_RENEWAL_CREDITING_RATE"]].dropna().drop_duplicates())), add("independent_decisions", "not_established")
        add("distinct_R", g[v["R"]].nunique()), add("distinct_NB", g[v["NB"]].nunique())
        for k, c in v.items():
            add(f"sd_{k}", fmt(g[c].std())), add(f"within_cell_sd_{k}", fmt(float(np.sqrt((r[k] ** 2).mean()))))
        add("corr_within_R_NB", fmt(r["R"].corr(r["NB"])))
        why = [t for t, c in ((f"n_lt_{het_min}", n < het_min), ("few_events", min(ev, n - ev) < MIN_EVENTS), ("few_distinct_R", g[v["R"]].nunique() < WEAK_DISTINCT),
                              ("no_within_cell_R_variation", float((r["R"] ** 2).mean()) == 0)) if c]
        add("weak_support", int(bool(why))), add("weak_reason", "|".join(why))
    return rows


# ---- run ----------------------------------------------------------------------------------------------------------------------------------
def spec_rows(name, spec, flt, fd, absorbed, base_idx, refs):
    eq = "equal" if fd.index.equals(base_idx) else "subset" if fd.index.isin(base_idx).all() else "different"
    inter = [f"{x}:{c}" for x, c in spec["inter"]]
    formula = f"{spec['y']} ~ " + " + ".join(spec["lin"] + [f"C({c})" for c in spec["cat"]] + [f"{x}:C({c})" for x, c in spec["inter"]])
    kv = [("role", spec["role"]), ("group", spec["group"]), ("outcome", spec["y"]), ("window_days", "".join(ch for ch in spec["y"] if ch.isdigit())),
          ("family", "logit (GLM Binomial)"), ("formula", formula), ("rate_terms", "|".join(spec["focus"])),
          ("controls", "|".join([v for v in spec["lin"] if v not in spec["focus"]] + [c for c in spec["cat"] if c not in FE_VARS])),
          ("interactions", "|".join(inter)), ("fixed_effects", "|".join(c for c in spec["cat"] if c in FE_VARS)),
          ("reference_levels", "|".join(f"{v}={r}" for v, r in refs.items())), ("filters", "|".join(spec["filters"])),
          ("filter_text", "|".join(flt[f][0] for f in spec["filters"])), ("weights", "none"), ("cluster_primary", "OOS_MONTH"), ("cluster_check", "COHORT"),
          ("same_sample_group", int(spec["same_sample"])), ("sample_vs_baseline", eq), ("n_baseline_rows", len(base_idx)), ("scenarios", int(spec["scenario"])),
          ("curves", int(spec["curve"])), ("smooth", int(spec["smooth"])), ("factor", spec["factor"] or ""), ("absorbed_terms", "|".join(absorbed)),
          ("note", spec["note"]), ("version", VERSION)]
    return [(name, "spec", "", k, str(v)) for k, v in kv], eq


def build(df, het_min=HET_MIN, log=None):
    """Every table of the module (see the docstring) from a fresh batch3.prepare frame; df is not changed."""
    miss = [c for c in REQUIRED if c not in df.columns]
    if miss:
        raise ValueError("b4_models: missing columns " + ", ".join(miss))
    d = df.copy()
    d["PROD_QTR"] = d["PRODUCT"].astype("string") + "|" + d["OOS_QUARTER"].astype("string")
    d = derive(d)
    base_idx = fit_e.complete_index(d, batch3.E10)
    base = d.loc[base_idx]
    if len(base) == 0:
        raise ValueError("b4_models: no complete baseline rows")
    sup = {c: base[c].quantile([0.01, 0.99]).to_numpy() for c in ("RG", "NG2_BAND")}
    specs, flt = make_specs(d, base, het_min)
    for name in [n for n, s in specs.items() if s.get("twin")]:  # the baseline spec on the twin's rows (batch 3's matched pairs)
        t = {**specs["E10"], "rows": specs[name]["rows"], "filters": specs[name]["filters"], "group": "robustness", "note": f"E10 on {name}'s rows",
             "same_sample": False, "scenario": False, "curve": False}
        common = fit_e.complete_index(d, specs[name]).intersection(fit_e.complete_index(d, t))
        specs[name], specs[name + "_E10cs"] = {**specs[name], "common": common}, {**t, "common": common}
    out = {k: [] for k in ("models.csv", "terms.csv", "coefficients.csv", "covariance.csv", "effects.csv", "scenarios.csv", "curves.csv", "diagnostics.csv")}
    out["diagnostics.csv"] += support_rows(base, het_min)
    for name, spec in list(specs.items()):
        if spec["same_sample"]:
            specs[name] = {**spec, "common": base_idx}
    store = {}
    for name, spec in specs.items():
        fd = d.loc[fit_e.complete_index(d, spec)]
        if spec.get("common") is not None:
            fd = fd[fd.index.isin(spec["common"])]
        add = lambda sec, m, v, c="": out["models.csv"].append((name, sec, c, m, str(v)))
        y = fd[spec["y"]].to_numpy(float) if len(fd) else np.array([])
        why = None
        if spec.get("subgroup"):
            n, ev = len(fd), int(y.sum())
            why = f"skipped_lt_{het_min}" if n < het_min else "skipped_few_events" if min(ev, n - ev) < MIN_EVENTS else None
        refs = {v: ref_of(fit_e.levels(fd[v]), v) for v in spec["cat"]} if len(fd) else {}
        try:
            trows, absorbed = terms_rows(name, spec, fd) if len(fd) else ([], [])
        except (ValueError, np.linalg.LinAlgError) as e:
            trows, absorbed = [], []
            add("fit", "terms_error", fit_e.clean(e))
        sr, eq = spec_rows(name, spec, flt, fd, absorbed, base_idx, refs)
        out["models.csv"] += sr
        out["terms.csv"] += trows
        if why:
            out["models.csv"] += [(name, "fit", "", "status", why), (name, "fit", "", "n", str(len(fd)))]
            continue
        store.clear()
        c, m, _ = fit_e.fit_one(d, name, spec, store)
        out["coefficients.csv"] += c
        out["models.csv"] += m
        status = next((r[4] for r in m if r[3] == "status"), "unknown")
        if spec["same_sample"] and eq != "equal":
            out["models.csv"].append((name, "fit", "", "sample_mismatch", eq))
        if log:
            log(f"{name}: {status}, n={len(fd)}")
        if name in store:
            st = store[name]
            for fn, key in ((lambda: effects(name, spec, st, het_min), "effects.csv"), (lambda: covariance_rows(name, spec, st), "covariance.csv"),
                            (lambda: fit_diagnostics(name, spec, st), "diagnostics.csv"),
                            (lambda: scenarios(name, spec, st) if spec["scenario"] else [], "scenarios.csv"),
                            (lambda: curves(name, spec, st, sup, het_min) if spec["curve"] else [], "curves.csv")):
                try:
                    out[key] += fn()
                except Exception as e:  # recorded, never silent; the run goes on
                    out["models.csv"].append((name, "fit", "", "postfit_error", f"{key}: {fit_e.clean(e) or type(e).__name__}"))
        else:
            out["effects.csv"].append(("SLOPE", name, "R_alone|ALL", "status", f"unsupported_fit_{status}"))
            out["scenarios.csv"] += [("SCENARIOS", name, "", "status", f"unsupported_fit_{status}")] if spec["scenario"] else []
        store.clear()
    return out
