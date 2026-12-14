"""Batch 4 features: the feature / control dictionary, observed outcomes by rate bins, and the support of the rate variation. No I/O, no database.

    b4_features.build(df) -> {"features.csv": rows, "observed.csv": rows, "support.csv": rows}

df = a fresh batch3.prepare(raw) frame that also has the numeric column TSY_AT_TERM_AT_RATE_EFF (term Treasury at the initial rate-effective date).
df is never changed. Every row is a 5-tuple of strings in fit_e.LAYOUT (SECTION, ITEM, COLUMN_NAME, METRIC, VALUE), no header; the producer writes them.
A required structural column that is missing is a ValueError (missing_inputs); a missing rate column is NOT an error here: the feature is listed with
status unavailable_missing_column, its dependents unavailable_dependency, and support.csv has CHECK / input_missing rows. The producer decides.

RATES, in percent points. Six raw ids (column): R POLICY_RENEWAL_CREDITING_RATE, I POLICY_INITIAL_CREDITING_RATE, NB NM2_BAND_RATE, N NM2_RATE,
TR TSY_1Y_AT_OOS, TI TSY_AT_TERM_AT_RATE_EFF. DIFFERENCES: all 15 pairs, first minus second in the order R, I, NB, N, TR, TI. Six keep their existing
name (the column of the frame is used when present and checked against the algebra): DROP = R-I, NG2_BAND = R-NB, NG2 = R-N, RG = R-TR,
IG_EFF = I-TI, NMS_BAND = NB-TR. The other nine are D_<first>_<second> (D_R_TI, D_I_NB, D_I_N, D_I_TR, D_NB_N, D_NB_TI, D_N_TR, D_N_TI, D_TR_TI).
DG = RG - IG_EFF. Transforms (NGB = NG2_BAND): ABS_NGB, POS_NGB (max(NGB,0)), NEG_NGB (min(NGB,0)), REL_DROP = DROP / I and R_OVER_NB = R / NB
(null where the denominator < REL_FLOOR = 0.5 pp), BELOW_NB (1 if NGB < 0), NGB_SQ, NGB_HINGE = max(NGB - KNOT, 0) with KNOT = -1 pp,
IG_X_NGB, DROP_X_NGB, R_X_NB (pp x pp).

features.csv   SECTION FEATURE | CONTROL | OUTCOME: ITEM = id, COLUMN_NAME = database column(s) joined by '|' (as fit_e.SRC), METRIC one of kind, alias,
               pair, formula, units, dependencies, date_anchor, eligibility, missing_rule, reference_rule, pooling_rule, rationale, limitation,
               status (ok | sparse | unsupported_all_null | unavailable_missing_column | unavailable_dependency), n_total, n_nonnull, coverage,
               n_guarded (ratios), graph (1 / 0), and for categorical controls n_levels, n_missing_level, n_pooled_other, n_levels_thin,
               reference_all_units (the level fit_e.design would use on all units; a fit's own sample can differ). Outcomes: formula, population, n_denominator, n_events.
               SECTION BIN: ITEM = '<feature>|<bin label>', COLUMN_NAME = source, METRIC ord (0.., low to high), bin_lo, bin_hi (absent on an open
               side), n. Labels: a closed bin is its lower edge '%.2f'; '<x' = open low tail below x; '>=y' = open high tail; 'all' = one pooled bin;
               a two-level feature is labelled by its values. The null bin has no BIN row: it is the label 'null' in observed.csv.
               Bins are fixed edges per feature (BINS below); an end bin with fewer than POOL_BIN (100) units overall is merged inward, the same bins in
               every split.
observed.csv   SECTION OBS_<split> (split ALL, AVBAND, TERM, OOS_YEAR): ITEM '<feature>|<level>|<bin label or null>' (level 'all' for ALL),
               COLUMN_NAME = outcome id LAPSE_90 (all units) | EXCH_90_NQ | CASH_90_NQ (EXCHANGE_90 / CASH_90 on Q_NQ_IND = N), METRIC n (units
               with a value of the outcome = the denominator), events, rate = events / n. A cell with 0 < n < MIN_N (10) has n and
               status suppressed_small_cell only; an empty cell is absent.
               SECTION HEAT (I:R, R:NB, IG_EFF:NG2_BAND, DROP:NG2_BAND): ITEM '<x>:<y>|<x bin>|<y bin>' (both values non-null), same columns / metrics.
support.csv    SECTION DIST: ITEM '<feature>|all' or '|<OOS_YEAR>', COLUMN_NAME = feature, METRIC n_total, n_null, n (non-null), coverage, mean, sd,
               p5 .. p95 (quantiles need n >= QMIN = 100, else status quantiles_skipped; n < MIN_N: n only). No minimum or maximum anywhere.
               SECTION SUPPORT_LEVEL (period-free): ITEM = ALL | PRODUCT=<p> | TERM=<t> | OOS_YEAR=<y> | OOS_QUARTER=<q> | TERM=<t>|OOS_YEAR=<y> |
               TERM=<t>|PRODUCT=<p>; COLUMN_NAME '' with n, n_cohort_labels, n_cohort_rate_pairs (distinct cohort label x R value, labels never written;
               NOT independent decisions); per variable (R I N NB TR TI RG NG2 NG2_BAND DROP IG_EFF NMS_BAND): n (valid), cov, distinct (values at 4
               places), sd.
               SECTION SUPPORT_QUARTER / SUPPORT_MONTH: same items; cells = PRODUCT x TERM x period. COLUMN_NAME '' with n_cells, n_cells_supported,
               units_in_thin_cells; per variable within_sd (pooled within-cell sd), within_share (within SS / total SS: what product x term x period
               effects leave), const_unit_share (share of valid units in cells with one distinct value), period_mean_sd + n_periods (sd of the period
               means, periods with n >= MIN_N: benchmark / rate movement across periods); COLUMN_NAME 'R|TR', 'R|NB', 'TR|NB': corr_within.
               SECTION CELL_QUARTER: ITEM 'TERM=<t>|OOS_QUARTER=<q>|PRODUCT=<p>' (split on the first two '|'), COLUMN_NAME '': n, n_cohort_labels,
               n_cohort_rate_pairs, weak_support (1 if fewer than 2 cohort labels or fewer than 2 distinct R), and per variable R TR NB N I TI:
               n (finite values of that variable in the cell, <= the cell n; metrics only when n >= MIN_N), distinct, sd.
               SECTION CHECK: units, units_all_six_rates, term_3_units, identity_<id> (units_differing / units_compared against the algebra of
               the six rates), input_missing (status), outcome nulls.
"""
from __future__ import annotations

import os
import sys

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import fit_e  # noqa: E402

MIN_N = fit_e.MIN_N
POOL_BIN, QMIN, QS = 100, 100, (5, 10, 25, 50, 75, 90, 95)
REL_FLOOR, KNOT = 0.5, -1.0  # pp
REQUIRED = ["LAPSE_90", "EXCHANGE_90", "CASH_90", "Q_NQ_IND", "AVBAND", "TERM", "OOS_YEAR", "OOS_QUARTER", "OOS_MONTH", "PRODUCT", "COHORT"]
OUTCOMES = {"LAPSE_90": ("LAPSE_90", False), "EXCH_90_NQ": ("EXCHANGE_90", True), "CASH_90_NQ": ("CASH_90", True)}  # id: (column, N only)
HEAT = [("I", "R"), ("R", "NB"), ("IG_EFF", "NG2_BAND"), ("DROP", "NG2_BAND")]
SUP_VARS = ["R", "I", "N", "NB", "TR", "TI", "RG", "NG2", "NG2_BAND", "DROP", "IG_EFF", "NMS_BAND"]
CELL_VARS = ["R", "TR", "NB", "N", "I", "TI"]
CORR = [("R", "TR"), ("R", "NB"), ("TR", "NB")]

# ---- the declarative feature definitions: one table drives the values, the dictionary and the chart coverage ---------------------------------
ORDER = ["R", "I", "NB", "N", "TR", "TI"]
RAW = {
    "R": ("POLICY_RENEWAL_CREDITING_RATE", "renewal crediting rate of the unit as pulled", "as pulled", "non-null"),
    "I": ("POLICY_INITIAL_CREDITING_RATE", "initial crediting rate of the unit", "rate-effective date of the initial rate (sql/14 anchors IG_EFF there)", "non-null"),
    "NB": ("NM2_BAND_RATE", "median issue rate, own plan (else sister plans), issues in the same initial-premium band as the unit's account value",
           "OOS date +/- 30 days (median over issues dated in the window)", "NM2_BAND_LEVEL not null"),
    "N": ("NM2_RATE", "median issue rate of the unit's own plan (else sister plans) over issues dated near the OOS date",
          "OOS date +/- 30 days (median over issues dated in the window)", "NM2_MATCH_LEVEL 1 or 2"),
    "TR": ("TSY_1Y_AT_OOS", "1-year Treasury yield", "OOS date", "non-null"),
    "TI": ("TSY_AT_TERM_AT_RATE_EFF", "Treasury yield matched to the surrender-charge term", "initial rate-effective date (not the OOS date)", "non-null"),
}
PROXY = ("issue-rate proxy for new money: issues of the same company / plan (level 2: sister plans pooled), a median over NM2_ISSUE_N issues in a "
         "+/-30-day window around the OOS date; not a quoted or competitor rate, and not the initial date; thin where NM2_ISSUE_N is small")
EXISTING = {("R", "I"): "DROP", ("R", "NB"): "NG2_BAND", ("R", "N"): "NG2", ("R", "TR"): "RG", ("I", "TI"): "IG_EFF", ("NB", "TR"): "NMS_BAND"}
WIDE, NARROW = ("range", -4.0, 4.0, 0.5), ("range", -2.0, 2.0, 0.25)  # (kind, lo, hi, step)
PRODUCT_BINS = {"IG_X_NGB": ("range", -16.0, 16.0, 2.0), "DROP_X_NGB": ("range", -16.0, 16.0, 2.0), "R_X_NB": ("range", 0.0, 36.0, 3.0)}  # pp^2


def _feats():
    F = {}

    def add(fid, kind, formula, deps, fn=None, src="", bins=None, **m):
        F[fid] = dict(kind=kind, formula=formula, deps=deps, fn=fn, src=src, bins=bins, units=m.pop("units", "pp"), **m)

    for k in ORDER:
        c, what, anchor, elig = RAW[k]
        add(k, "raw_rate", c, [], src=c, bins=("range", 0.0, 6.0, 0.5), date_anchor=anchor, eligibility=elig, rationale=what,
            limitation=PROXY if k in ("N", "NB") else "")
    for i, a in enumerate(ORDER):
        for b in ORDER[i + 1:]:
            fid = EXISTING.get((a, b), f"D_{a}_{b}")
            add(fid, "difference", f"{a} - {b}", [a, b], lambda V, a=a, b=b: V[a] - V[b], src="|".join(RAW[x][0] for x in (a, b)),
                bins=WIDE if a in ("R", "I") else NARROW, alias=f"D_{a}_{b}", pair=f"{a}-{b}",
                rationale="oriented difference, first minus second in the order R, I, NB, N, TR, TI; all 15 pairs so none is picked by hand",
                limitation=PROXY if "N" in (a, b) or "NB" in (a, b) else "")
    add("DG", "gap_change", "RG - IG_EFF", ["RG", "IG_EFF"], lambda V: V["RG"] - V["IG_EFF"], src=F["RG"]["src"] + "|" + F["IG_EFF"]["src"], bins=WIDE,
        rationale="change from the initial gap to its Treasury to the renewal gap; = D_R_TR - D_I_TI")
    s = lambda *ids: "|".join(F[i]["src"] for i in ids)
    ratio = lambda num, den: (lambda V: V[num].where(V[den] >= REL_FLOOR) / V[den].where(V[den] >= REL_FLOOR))
    add("ABS_NGB", "transform", "abs(NG2_BAND)", ["NG2_BAND"], lambda V: V["NG2_BAND"].abs(), s("NG2_BAND"), ("range", 0.0, 4.0, 0.5),
        rationale="size of the gap to the benchmark, either sign")
    add("POS_NGB", "transform", "max(NG2_BAND, 0)", ["NG2_BAND"], lambda V: V["NG2_BAND"].clip(lower=0), s("NG2_BAND"), ("range", 0.0, 4.0, 0.5),
        rationale="positive part: renewal rate above the benchmark")
    add("NEG_NGB", "transform", "min(NG2_BAND, 0)", ["NG2_BAND"], lambda V: V["NG2_BAND"].clip(upper=0), s("NG2_BAND"), ("range", -4.0, 0.0, 0.5),
        rationale="negative part: renewal rate below the benchmark")
    add("REL_DROP", "transform", f"DROP / I where I >= {REL_FLOOR}", ["DROP", "I"], ratio("DROP", "I"), s("DROP", "I"), ("range", -1.0, 1.0, 0.25), units="ratio",
        guard=f"null where I < {REL_FLOOR} pp (safe relative)", rationale="change in rate relative to the initial rate")
    add("R_OVER_NB", "transform", f"R / NB where NB >= {REL_FLOOR}", ["R", "NB"], ratio("R", "NB"), s("R", "NB"), ("range", 0.0, 3.0, 0.25), units="ratio",
        guard=f"null where NB < {REL_FLOOR} pp (safe ratio)", rationale="renewal rate as a multiple of the benchmark", limitation=PROXY)
    add("BELOW_NB", "transform", "1 if NG2_BAND < 0 else 0", ["NG2_BAND"], lambda V: (V["NG2_BAND"] < 0).astype(float).where(V["NG2_BAND"].notna()),
        s("NG2_BAND"), ("levels",), units="flag", rationale="threshold at zero: renewal below the benchmark")
    add("NGB_SQ", "transform", "NG2_BAND ^ 2", ["NG2_BAND"], lambda V: V["NG2_BAND"] ** 2, s("NG2_BAND"), ("range", 0.0, 16.0, 2.0), units="pp^2",
        rationale="quadratic term")
    add("NGB_HINGE", "transform", f"max(NG2_BAND - ({KNOT}), 0)", ["NG2_BAND"], lambda V: (V["NG2_BAND"] - KNOT).clip(lower=0), s("NG2_BAND"),
        ("range", 0.0, 4.0, 0.5), rationale=f"linear spline, knot at {KNOT} pp (slope change above the knot)")
    for fid, x, y in (("IG_X_NGB", "IG_EFF", "NG2_BAND"), ("DROP_X_NGB", "DROP", "NG2_BAND"), ("R_X_NB", "R", "NB")):
        add(fid, "interaction", f"{x} * {y}", [x, y], lambda V, x=x, y=y: V[x] * V[y], s(x, y), PRODUCT_BINS[fid], units="pp^2",
            rationale="two-rate product (heatmaps of its two factors cover the selected pairs)", limitation=PROXY if y == "NB" else "")
    return F


FEATS = _feats()
for _f in FEATS.values():
    _f["graph"] = _f["bins"] is not None
KIND_DEFAULT = dict(missing_rule="null stays null; no imputation; a model drops the unit", eligibility="every dependency non-null")

# controls: id -> (kind, source, formula, units, reference_rule, pooling_rule, missing_rule, rationale)
STD_MISS = "a null stays null (dropped from a model)"
CONTROLS = {
    "LOG_AV": ("continuous", "log(1 + OUT_OF_SURRENDER_ACCOUNT_VALUE)", "log dollars", "", "", "null where account value is null or < -1", "size control"),
    "AVBAND": ("categorical", "account-value bands of sql/13_eda.sql (edges 25k, 50k, 100k, 250k, 1m)", "band label", "most frequent level when used as fixed effect", "none",
               "null with a null account value", "size band: splits and the R1 fixed effect"),
    "TERM": ("categorical", "SURRENDER_CHARGE_PERIOD as text (term 10 is not in the pull)", "years", "most frequent level", "none", STD_MISS, "term fixed effect"),
    "CMP_SHORT_NAME": ("categorical", "as pulled", "label", "most frequent level", "none (fit_e drops absorbed company levels)", STD_MISS, "company fixed effect"),
    "Q_NQ_IND": ("categorical", "as pulled", "Q / N", "most frequent level", "none", STD_MISS, "tax-status control; exchange and cash outcomes use N only"),
    "AGEBAND": ("categorical", "age at the OOS date from the date of birth", "band label", "4_70_to_74", "none", "level 'missing' = no date of birth", "age control"),
    "INITIAL_ROW_NULL_CODE": ("categorical", "as pulled", "0 / 1", "0", "none", STD_MISS, "data-quality flag of the initial row"),
    "CHANNEL": ("categorical", "DIST_CH", "label", "most frequent level", f"levels under {fit_e.MIN_POOL} units become 'other'", "level 'missing'", "distribution channel fixed effect"),
    "CHANNEL3": ("categorical", "DIST_CH: EDJ / FI / other / missing", "label", "none (heterogeneity split)", "all but EDJ and FI become 'other'", "level 'missing'", "coarse channel split"),
    "PRODUCT": ("categorical", "PROD_DESC_SHORT", "label", "most frequent level", f"(term, product) under {fit_e.MIN_POOL} units become 'other_term<t>'", STD_MISS, "product fixed effect"),
    "OOS_YEAR": ("categorical", "year of the OOS date", "year", "none (split)", "none", STD_MISS, "period split"),
    "OOS_QUARTER": ("categorical", "year and quarter of the OOS date", "YYYYQn", "most frequent level", "none", STD_MISS, "period fixed effect"),
    "OOS_MONTH": ("cluster", "year and month of the OOS date", "YYYYMM", "", "none", STD_MISS, "primary cluster"),
    "COHORT": ("cluster", "cohort_test", "label (never written)", "", "none", "null = one cluster 'missing'", "secondary cluster; a label count is not a count of decisions"),
    "NM2_MATCH_LEVEL": ("categorical", "as pulled: 1 own plan, 2 sister plans, 0 none", "level", "", "none", STD_MISS, "match quality of N"),
    "NM2_BAND_LEVEL": ("categorical", "as pulled: 1 own plan, 2 sister plans, null none", "level", "", "none", "null = no band match", "match quality of NB"),
    "NM2_ISSUE_N": ("count", "as pulled", "issues", "", "", STD_MISS, "number of issues behind N (precision of the proxy)"),
    "DEATH_90": ("flag", "as pulled", "0 / 1", "", "", STD_MISS, "competing-outcome flag"),
    "ANNUIT_90": ("flag", "as pulled", "0 / 1", "", "", STD_MISS, "competing-outcome flag"),
    "NM2_PLAN_CANDIDATES": ("count", "candidate, not pulled by default: sister plans with an issue in the window", "plans", "", "", STD_MISS, "candidate support measure"),
    "NEW_MONEY_RATE_AT_OOS": ("continuous", "candidate, not pulled by default: rate-table initial rate at the OOS date", "pp", "", "", STD_MISS, "candidate alternative benchmark"),
}
SRC_OF = {"AVBAND": "OUT_OF_SURRENDER_ACCOUNT_VALUE", "AGEBAND": "OWNER_DATE_OF_BIRTH|POLICY_OUT_OF_SURRENDER_DATE", "CHANNEL3": "DIST_CH", "OOS_YEAR": "POLICY_OUT_OF_SURRENDER_DATE",
          "OOS_MONTH": "POLICY_OUT_OF_SURRENDER_DATE", "COHORT": "cohort_test", **fit_e.SRC}


# ---- values -------------------------------------------------------------------------------------------------------------------------------
def missing_inputs(df):
    """Required structural columns not in df (build raises on them)."""
    return [c for c in REQUIRED if c not in df]


def evaluate(df):
    """({id: float Series}, {id: status or None}) of every feature; a column of df with an existing name is used as pulled."""
    V, st = {}, {}
    nan = pd.Series(np.nan, index=df.index)
    for fid, f in FEATS.items():
        if f["kind"] == "raw_rate":
            ok = f["src"] in df
            V[fid], st[fid] = (pd.to_numeric(df[f["src"]]).astype("float64") if ok else nan), (None if ok else "unavailable_missing_column")
        elif fid in df:
            V[fid], st[fid] = pd.to_numeric(df[fid]).astype("float64"), None
        elif any(st[d] for d in f["deps"]):
            V[fid], st[fid] = nan, "unavailable_dependency"
        else:
            with np.errstate(invalid="ignore", divide="ignore"):
                V[fid], st[fid] = f["fn"](V).astype("float64"), None
    return V, st


def make_bins(x, spec, pool=POOL_BIN):
    """(codes int array, -1 = null; bins [{label, lo, hi}] low to high). Fixed edges, an end bin under `pool` units is merged inward."""
    v = np.asarray(x, float)
    ok = np.isfinite(v)
    codes = np.full(len(v), -1)
    if spec[0] == "levels":
        lv = np.unique(v[ok])
        codes[ok] = np.searchsorted(lv, v[ok])
        return codes, [dict(label=f"{u:g}", lo=None, hi=None) for u in lv]
    _, lo, hi, step = spec
    K = int(round((hi - lo) / step))
    idx = np.clip(np.floor((np.round(v[ok], 4) - lo) / step + 1e-9), -1, K).astype(int) + 1  # 0 = below lo, 1..K closed, K+1 = hi and above
    c = np.bincount(idx, minlength=K + 2).astype(float)
    L, U = 0, K + 1
    while L < K + 1 and c[L] < pool:
        c[L + 1] += c[L]
        L += 1
    while U > L and c[U] < pool:
        c[U - 1] += c[U]
        U -= 1
    codes[ok] = np.clip(idx, L, U) - L
    if L == U:
        return codes, [dict(label="all", lo=None, hi=None)]
    bins = []
    for j in range(L, U + 1):
        if j == L:
            bins.append(dict(label=f"<{lo + j * step:.2f}", lo=None, hi=lo + j * step))
        elif j == U:
            bins.append(dict(label=f">={lo + (j - 1) * step:.2f}", lo=lo + (j - 1) * step, hi=None))
        else:
            bins.append(dict(label=f"{lo + (j - 1) * step:.2f}", lo=lo + (j - 1) * step, hi=lo + j * step))
    return codes, bins


def _status(x, st):
    n = int(x.notna().sum())
    return st or ("unsupported_all_null" if n == 0 else "sparse" if n < POOL_BIN else "ok")


def _emit(rows, sec, item, col, n, metrics):
    """n always; the metrics only when MIN_N <= n; 0 < n < MIN_N: status suppressed_small_cell; n = 0: status no_values."""
    rows.append((sec, item, col, "n", str(n)))
    if n == 0:
        rows.append((sec, item, col, "status", "no_values"))
    elif n < MIN_N:
        rows.append((sec, item, col, "status", "suppressed_small_cell"))
    else:
        rows += [(sec, item, col, k, fit_e.fmt(float(v))) for k, v in metrics.items() if v is not None and np.isfinite(float(v))]


# ---- features.csv -------------------------------------------------------------------------------------------------------------------------
def dictionary(df, V, st, B):
    rows = []
    add = lambda sec, item, col, m, v: rows.append((sec, item, col, m, str(v)))
    for fid, f in FEATS.items():
        x = V[fid]
        n = int(x.notna().sum())
        for m, v in (("kind", f["kind"]), ("alias", f.get("alias", fid)), ("pair", f.get("pair", "")), ("formula", f["formula"]), ("units", f["units"]),
                     ("dependencies", ",".join(f["deps"])), ("date_anchor", f.get("date_anchor", "")), ("eligibility", f.get("eligibility", KIND_DEFAULT["eligibility"])),
                     ("missing_rule", f.get("guard", KIND_DEFAULT["missing_rule"])), ("rationale", f["rationale"]), ("limitation", f.get("limitation", "")),
                     ("status", _status(x, st[fid])), ("n_total", len(x)), ("n_nonnull", n), ("coverage", fit_e.fmt(n / len(x)) if len(x) else ""),
                     ("graph", int(f["graph"]))):
            add("FEATURE", fid, f["src"], m, v)
        if "guard" in f and f["deps"] and st[fid] is None:
            den = V[f["deps"][-1]]
            add("FEATURE", fid, f["src"], "n_guarded", int((den.notna() & (den < REL_FLOOR)).sum()))
        for j, b in enumerate(B[fid][1] if fid in B and n else []):
            nb = int((B[fid][0] == j).sum())
            for m, v in (("ord", j), ("bin_lo", b["lo"]), ("bin_hi", b["hi"]), ("n", nb)):
                if v is not None:
                    add("BIN", f"{fid}|{b['label']}", f["src"], m, fit_e.fmt(v) if isinstance(v, float) else v)
    for cid, (kind, formula, units, ref, pool, miss, why) in CONTROLS.items():
        have = cid in df
        s = df[cid] if have else None
        status = "unavailable_missing_column" if not have else "unsupported_all_null" if s.notna().sum() == 0 else "ok"
        for m, v in (("kind", kind), ("formula", formula), ("units", units), ("reference_rule", ref), ("pooling_rule", pool), ("missing_rule", miss), ("rationale", why),
                     ("status", status), ("n_total", len(df)), ("n_nonnull", int(s.notna().sum()) if have else 0)):
            add("CONTROL", cid, SRC_OF.get(cid, cid), m, v)
        if have and kind in ("categorical", "cluster") and status == "ok":
            vc = fit_e.levels(s.astype("string").dropna())
            more = [("n_levels", len(vc)), ("n_missing_level", int((s.astype("string") == "missing").sum())),
                    ("n_pooled_other", int(vc[[str(i).startswith("other") for i in vc.index]].sum())), ("n_levels_thin", int((vc < MIN_N).sum()))]
            if cid in fit_e.CAT or cid == "AVBAND":
                more.append(("reference_all_units", fit_e.REF.get(cid) if fit_e.REF.get(cid) in vc.index else vc.index[0]))
            for m, v in more:
                add("CONTROL", cid, SRC_OF.get(cid, cid), m, v)
    for oid, (col, nq) in OUTCOMES.items():
        y = pd.to_numeric(df[col]).astype(float).where(df["Q_NQ_IND"] == "N") if nq else pd.to_numeric(df[col]).astype(float)
        for m, v in (("formula", f"{col} = 1 within 90 days of the OOS date"), ("population", "Q_NQ_IND = N" if nq else "all units"),
                     ("n_denominator", int(y.notna().sum())), ("n_events", int(y.sum()))):
            add("OUTCOME", oid, col, m, v)
    return rows


# ---- observed.csv -------------------------------------------------------------------------------------------------------------------------
def observed(df, V, st, B):
    rows = []
    nq = (df["Q_NQ_IND"] == "N").to_numpy()
    Y = pd.DataFrame({o: np.where(nq | (not q), pd.to_numeric(df[c]).astype(float).to_numpy(), np.nan) for o, (c, q) in OUTCOMES.items()})
    lv = {"ALL": np.full(len(df), "all", dtype=object)}
    for k in ("AVBAND", "TERM", "OOS_YEAR"):
        lv[k] = df[k].astype("string").fillna("null").to_numpy(dtype=object)
    lab = lambda codes, bins: np.array([b["label"] for b in bins] + ["null"], dtype=object)[codes]  # code -1 -> "null"

    for fid, f in FEATS.items():
        if not f["graph"] or st[fid] or V[fid].notna().sum() == 0:
            continue
        codes, bins = B[fid]
        l = lab(codes, bins)
        for sp, levels in lv.items():
            g = Y.groupby([levels, l], sort=True).agg(["count", "sum"])
            for (level, b), r in g.iterrows():
                for o in OUTCOMES:
                    n = int(r[(o, "count")])
                    if n:
                        _emit(rows, f"OBS_{sp}", f"{fid}|{level}|{b}", o, n, {"events": int(r[(o, "sum")]), "rate": r[(o, "sum")] / n})
    for x, y in HEAT:
        if x not in B or y not in B or st[x] or st[y]:
            continue
        (cx, bx), (cy, by) = B[x], B[y]
        both = (cx >= 0) & (cy >= 0)
        if not both.any():
            continue
        lx, ly = lab(cx, bx)[both], lab(cy, by)[both]
        g = Y[both].groupby([lx, ly], sort=True).agg(["count", "sum"])
        for (a, b), r in g.iterrows():
            for o in OUTCOMES:
                n = int(r[(o, "count")])
                if n:
                    _emit(rows, "HEAT", f"{x}:{y}|{a}|{b}", o, n, {"events": int(r[(o, "sum")]), "rate": r[(o, "sum")] / n})
    return rows


# ---- support.csv --------------------------------------------------------------------------------------------------------------------------
def _distinct(g, v, G):
    """Distinct non-null values of v (4 places) per group code g."""
    ok = np.isfinite(v)
    return np.bincount(pd.DataFrame({"g": g[ok], "v": np.round(v[ok], 4)}).drop_duplicates()["g"].to_numpy(), minlength=G)


def _div(a, b):
    with np.errstate(invalid="ignore", divide="ignore"):
        return np.where(b > 0, a / np.where(b > 0, b, 1), np.nan)


def _moments(g, x, G):
    ok = np.isfinite(x)
    x0 = np.where(ok, x, 0.0)
    return ok, x0, np.bincount(g, weights=ok, minlength=G), np.bincount(g, weights=x0, minlength=G)


def dist_rows(df, V, st):
    rows = []
    yr = df["OOS_YEAR"].astype("string").fillna("null")
    for fid, f in FEATS.items():
        if not f["graph"] or st[fid]:
            continue
        x = V[fid]
        for level, s in [("all", x)] + [(k, g) for k, g in x.groupby(yr.to_numpy(), sort=True)]:
            nn = int(s.notna().sum())
            item = f"{fid}|{level}"
            rows += [("DIST", item, fid, "n_total", str(len(s))), ("DIST", item, fid, "n_null", str(len(s) - nn))]
            m = {"coverage": nn / len(s) if len(s) else None}
            if nn >= QMIN:
                m.update(mean=s.mean(), sd=s.std(), **{f"p{q}": s.quantile(q / 100) for q in QS})
            elif nn >= MIN_N:
                rows.append(("DIST", item, fid, "status", "quantiles_skipped"))
            _emit(rows, "DIST", item, fid, nn, m)
    return rows


def support_rows(df, V, st):
    rows, N = [], len(df)
    X = {k: V[k].to_numpy(float) for k in SUP_VARS}
    for fid, f in FEATS.items():
        if f["kind"] == "raw_rate" and st[fid]:
            rows.append(("CHECK", "input_missing", f["src"], "status", st[fid]))
    for (a, b), fid in EXISTING.items():
        if fid in df and not st[a] and not st[b]:
            alg = V[a] - V[b]
            both = alg.notna() & V[fid].notna()
            rows += [("CHECK", f"identity_{fid}", f"{a}-{b}", "units_compared", str(int(both.sum()))),
                     ("CHECK", f"identity_{fid}", f"{a}-{b}", "units_differing", str(int(((alg - V[fid]).abs() > 1e-6)[both].sum()))),
                     ("CHECK", f"identity_{fid}", f"{a}-{b}", "units_null_mismatch", str(int((alg.notna() != V[fid].notna()).sum())))]
    six = np.all([np.isfinite(X[k]) for k in ORDER], axis=0)
    rows += [("CHECK", "units", "", "n", str(N)), ("CHECK", "units_all_six_rates", "", "n", str(int(six.sum()))),
             ("CHECK", "term_3_units", "TERM", "n", str(int((df["TERM"].astype("string") == "3").sum())))]
    for o, (c, q) in OUTCOMES.items():
        y = pd.to_numeric(df[c])
        rows.append(("CHECK", f"outcome_null_{o}", c, "n", str(int(y[df["Q_NQ_IND"] == "N"].isna().sum()) if q else int(y.isna().sum()))))
    rows += dist_rows(df, V, st)
    if N == 0:
        return rows
    S = lambda c: df[c].astype("string").fillna("null")
    lab = lambda c: c + "=" + S(c)
    splits = {"ALL": pd.Series("ALL", index=df.index), "PRODUCT": lab("PRODUCT"), "TERM": lab("TERM"), "OOS_YEAR": lab("OOS_YEAR"), "OOS_QUARTER": lab("OOS_QUARTER"),
              "TERM_YEAR": lab("TERM") + "|" + lab("OOS_YEAR"), "TERM_PRODUCT": lab("TERM") + "|" + lab("PRODUCT")}  # each nests whole cells
    coh = df["COHORT"].astype("string")
    ok = (coh.notna() & (coh != "missing")).to_numpy()
    cc = pd.factorize(coh)[0]
    R4 = np.round(X["R"], 4)
    okr = ok & np.isfinite(R4)
    pairs = lambda g, G, m, *more: np.bincount(pd.DataFrame({"g": g[m], **{str(i): a[m] for i, a in enumerate(more)}}).drop_duplicates()["g"], minlength=G)
    # per period: cells = PRODUCT x TERM x period; within-cell deviations, distinct counts, sd
    PER = {}
    for p, c in (("QUARTER", "OOS_QUARTER"), ("MONTH", "OOS_MONTH")):
        cid = df.groupby(["PRODUCT", "TERM", c], sort=False, dropna=False).ngroup().to_numpy()
        C = int(cid.max()) + 1
        d = dict(cid=cid, C=C, cn=np.bincount(cid, minlength=C), first=np.unique(cid, return_index=True)[1], pc=pd.factorize(S(c))[0], dx={}, dist={}, sd={}, cnt={})
        for k in SUP_VARS:
            valid, x0, cnt, s = _moments(cid, X[k], C)
            dx = np.where(valid, X[k] - _div(s, cnt)[cid], np.nan)
            d["dx"][k], d["dist"][k], d["cnt"][k] = dx, _distinct(cid, X[k], C), cnt  # cnt: finite values per cell
            d["sd"][k] = np.sqrt(_div(np.bincount(cid, weights=np.where(valid, dx, 0.0) ** 2, minlength=C), cnt - 1))
        d["P"] = int(d["pc"].max()) + 1
        PER[p] = d
    for sname, labels in splits.items():
        g, names = pd.factorize(labels, sort=True)
        L = len(names)
        n = np.bincount(g, minlength=L)
        coh_n, coh_r = pairs(g, L, ok, cc), pairs(g, L, okr, cc, R4)
        st_ = {}
        for k in SUP_VARS:
            valid, x0, cnt, s = _moments(g, X[k], L)
            ss = np.maximum(np.bincount(g, weights=x0 ** 2, minlength=L) - np.nan_to_num(_div(s ** 2, cnt)), 0)
            st_[k] = dict(valid=valid, cnt=cnt, ss=ss, sd=np.sqrt(_div(ss, cnt - 1)), distinct=_distinct(g, X[k], L))
        for i, name in enumerate(names):
            _emit(rows, "SUPPORT_LEVEL", name, "", int(n[i]), {"n_cohort_labels": coh_n[i], "n_cohort_rate_pairs": coh_r[i]})
            for k in SUP_VARS if n[i] >= MIN_N else ():
                d = st_[k]
                _emit(rows, "SUPPORT_LEVEL", name, k, int(d["cnt"][i]), {"cov": d["cnt"][i] / n[i], "distinct": d["distinct"][i], "sd": d["sd"][i]})
        for p, d in PER.items():
            cid, C, cn, P = d["cid"], d["C"], d["cn"], d["P"]
            lc_cell = g[d["first"]]
            n_cells, n_ge = np.bincount(lc_cell, minlength=L), np.bincount(lc_cell, weights=cn >= MIN_N, minlength=L)
            thin = np.bincount(g, weights=cn[cid] < MIN_N, minlength=L)
            sec, W, KC, CU, PM = f"SUPPORT_{p}", {}, {}, {}, {}
            for k in SUP_VARS:
                v = st_[k]["valid"]
                W[k] = np.bincount(g, weights=np.where(v, d["dx"][k], 0.0) ** 2, minlength=L)
                cnt_cell = np.bincount(cid, weights=v, minlength=C)
                KC[k] = np.bincount(lc_cell, weights=cnt_cell > 0, minlength=L)
                CU[k] = np.bincount(g, weights=v & (d["dist"][k] <= 1)[cid], minlength=L)
                _, _, cnt, s = _moments(g * P + d["pc"], X[k], L * P)  # period means inside each level
                t = pd.DataFrame({"l": np.arange(L * P) // P, "m": _div(s, cnt)})[cnt >= MIN_N].groupby("l")["m"].agg(["std", "size"]).reindex(range(L))
                PM[k] = (t["std"].to_numpy(float), t["size"].fillna(0).to_numpy(float))
            CR = {}
            for a, b in CORR:
                m = np.isfinite(d["dx"][a]) & np.isfinite(d["dx"][b])
                da, db = np.where(m, d["dx"][a], 0.0), np.where(m, d["dx"][b], 0.0)
                CR[(a, b)] = (np.bincount(g, weights=m, minlength=L), np.bincount(g, weights=da * db, minlength=L),
                              np.bincount(g, weights=da ** 2, minlength=L), np.bincount(g, weights=db ** 2, minlength=L))
            for i, name in enumerate(names):
                _emit(rows, sec, name, "", int(n[i]), {"n_cells": n_cells[i], "n_cells_supported": n_ge[i], "units_in_thin_cells": thin[i]})
                if n[i] < MIN_N:
                    continue
                for k in SUP_VARS:
                    nn, tot = int(st_[k]["cnt"][i]), st_[k]["ss"][i]
                    _emit(rows, sec, name, k, nn, {"within_sd": np.sqrt(_div(W[k][i], nn - KC[k][i])), "within_share": W[k][i] / tot if tot > 0 else None,
                                                   "const_unit_share": CU[k][i] / nn if nn else None, "period_mean_sd": PM[k][0][i], "n_periods": PM[k][1][i]})
                for (a, b), (nb, sab, saa, sbb) in CR.items():
                    _emit(rows, sec, name, f"{a}|{b}", int(nb[i]), {"corr_within": _div(sab[i], np.sqrt(saa[i] * sbb[i]))})
    d, f = PER["QUARTER"], PER["QUARTER"]["first"]
    prod, term, qtr = (S(c).to_numpy()[f] for c in ("PRODUCT", "TERM", "OOS_QUARTER"))
    cid, C = d["cid"], d["C"]
    ccell, ccr = pairs(cid, C, ok, cc), pairs(cid, C, okr, cc, R4)
    for j in range(C):
        item = f"TERM={term[j]}|OOS_QUARTER={qtr[j]}|PRODUCT={prod[j]}"
        _emit(rows, "CELL_QUARTER", item, "", int(d["cn"][j]), {"n_cohort_labels": ccell[j], "n_cohort_rate_pairs": ccr[j],
                                                                 "weak_support": int(ccell[j] < 2 or d["dist"]["R"][j] < 2)})
        for k in CELL_VARS if d["cn"][j] >= MIN_N else ():  # per variable: n and the gate are its finite contributors
            _emit(rows, "CELL_QUARTER", item, k, int(d["cnt"][k][j]), {"distinct": d["dist"][k][j], "sd": d["sd"][k][j]})
    return rows


def build(df):
    """The three tables as lists of 5-tuples of strings. df is not changed."""
    miss = missing_inputs(df)
    if miss:
        raise ValueError("b4_features.build: required column(s) missing: " + ", ".join(miss))
    V, st = evaluate(df)
    B = {f: make_bins(V[f].to_numpy(float), spec["bins"]) for f, spec in FEATS.items() if spec["graph"] and not st[f]}
    return {"features.csv": dictionary(df, V, st, B), "observed.csv": observed(df, V, st, B), "support.csv": support_rows(df, V, st)}
