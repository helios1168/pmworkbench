"""Batch 3 on SSDB_PROD.LR_STRATEGY.nl_scratch_v5: robustness fits, outcome splits, follow-up windows, heterogeneity and a rate-shift translation, one zip.
OOS = out of surrender (POLICY_OUT_OF_SURRENDER_DATE).

    .\\.venv\\Scripts\\python.exe tools\\batch3.py

One data pull (same population and login as fit_e.py: IN_FORCE_AT_OOS = 1, OOS_BEFORE_2021 = 0, term 10 out; no key column), then everything
here, reusing fit_e's functions (prepare, fit_one with its controls, absorbed-column check, AME, month and cohort clustered SE). Writes
data/safe/batch3_<yyyymmdd_HHMM>.zip and prints its absolute path:
  coefficients.csv  fit_e's layout, for every fit below (R4: the rate coefficients and the constant)
  metrics.csv       fit_e's metrics per fit, the D1 Wald test, R4 counts, a window-90 check against the pulled LAPSE_90
  tables.csv        B_WINDOWS, C9, TRANSLATION, HET_<variable> (E10 refit per level: n, status, AME x100 and both SEs)
  manifest.csv      script version, run time, package versions
All use the long layout SECTION, ITEM, COLUMN_NAME, METRIC, VALUE (text).
Fits (logit, controls as fit_e's E1 unless stated): E1, E10, E1_cs (E1 on the E10 rows), D1 (IG_EFF, RG, NMS_BAND = NM2_BAND_RATE -
TSY_1Y_AT_OOS) and its Wald test of coef(RG) = -coef(NMS_BAND), D2 (IG_EFF, DROP = renewal - initial rate, NG2_BAND), R1 (E10 + AVBAND fixed
effects), R2 (E10, NM2_BAND_LEVEL = 1), R3 (E10, NM2_ISSUE_N >= 10), X1 / X2 / X2n (E10 on EXCHANGE_90 for Q_NQ_IND = N, CASH_90 all, CASH_90
for N), X3 / X4 (LAPSE_90 on Q / on N), Y1 / Y2 (E1's spec on EXCHANGE_90 / CASH_90 for N), E1w / E10w (variance weights AV / mean(AV), AV >= 0),
E1_180 / E10_180 (LAPSE_180 on units with OOS <= TRANSACTION_FEED_DATE - 180 days). Every E10-based fit D1 .. X4, E10w, E10_180 also has
its E1 twin (named <fit>_E1cs; E1_cs for E10) on exactly the same rows: the rows complete for the union of both specs' variables, frozen before
either is fitted, the row indices asserted equal, the common n written (metric n_common_twin). R4 is a weighted least squares on
cohort_test x OOS-month cells with n >= MIN_N (cells of the E10 rows, cohort not null), weights n, product and OOS-quarter fixed effects,
SE clustered by OOS month (exact: a cell is in one month).
Windows: LAPSE_d = first termination with tran code S or R, 0 .. d days after OOS, EXCHANGE_d = S with distribution code 6, CASH_d = lapse with a
distribution code that is null or not 6 (sql/11_master_v3.sql's EXCHANGE_90 / CASH_90, a code is compared as pulled, no trimming), d = 30, 90, 180, 365.
Heterogeneity: E10 refit on each level of TERM, CHANNEL3 (EDJ / FI / missing / other), CMP_SHORT_NAME, AGEBAND, AVBAND, OOS_YEAR; a level
with fewer than HET_MIN (2,000) units among E10's complete-case estimation rows is skipped; the n reported is that count. Translation: E1 and E10 predictions with RG and NG2_BAND both
shifted by +25, +35, +50 bp (the rates are in percent points), minus the fitted baseline, 95% intervals from 1,000 draws of the
coefficient vector from N(b, V) with V clustered by OOS month, seed fixed.
DISCLOSURE RULE (aggregates only: never the key or a row). A published table is one section; if any of its cells has 0 < n < MIN_N (10), the
whole table returns n only plus the row (gate, suppressed_small_cell). No minimum or maximum is written anywhere; quantiles are. Sums of account
value (windows' AV totals, lapsed AV totals, translation AV totals, expected retained AV, extra crediting cost) are written for cells with
n >= MIN_N in tables that pass the gate, every one through av_sum() at output time: (a) published only if the units whose account value is summed
(all eligible units for a total, the lapsed units for a lapsed total, every unit of the cell for an expected retained value or a cost) number at least
MIN_N, else the metric is omitted, as the n-only convention omits values; (b) rounded to the nearest 10,000,000 (a fixed absolute unit), so the
difference of two published totals bounds one unit's value only to within +/- 10,000,000. Every AV-weighted rate (windows' av_weighted_lapse_rate,
the translation's predicted_lapse_av_weighted and delta_lapse_av_weighted) is computed only from two published rounded sums (rounded numerator /
rounded denominator, via av_rate), never from unit values, and is omitted if either sum is suppressed; the windows' rate also needs at least MIN_N
non-lapsed units; C9 publishes no AV-weighted rate (it has no AV sums); the translation's AV-weighted change has no interval. Model outputs as in fit_e: a categorical level with fewer than
MIN_N units returns its n only. C9 is the exception to one-gate-per-table: its buckets of one OOS_YEAR partition that year's units and years are
disjoint, so it is gated per OOS_YEAR (a year with a bucket of 0 < n < MIN_N returns n only, gate row '<year>|gate'; other years publish);
no all-years total is published in C9. NG2_BAND is clipped into open end buckets '<=-4.00' and '>=0.00' first; a null NG2_BAND is the bucket 'null' (the buckets
partition the year's units and are gated with it). A failed model is a status row (see fit_e) and the run goes on.
"""
from __future__ import annotations

import os
import sys
import time

import numpy as np
import pandas as pd
import statsmodels.api as sm
from scipy.stats import chi2

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import fit_e  # noqa: E402

OUT_DIR, MIN_N, LAYOUT = fit_e.OUT_DIR, fit_e.MIN_N, fit_e.LAYOUT
HET_MIN = 2000  # fewer E10 units in a level: skipped
WINDOWS = (30, 90, 180, 365)
SHIFTS = (0.25, 0.35, 0.50)  # percent points
NDRAW, SEED = 1000, 20261213
HET_VARS = ["TERM", "CHANNEL3", "CMP_SHORT_NAME", "AGEBAND", "AVBAND", "OOS_YEAR"]
AV = "OUT_OF_SURRENDER_ACCOUNT_VALUE"
TC, DC = "FIRST_TERMINATION_ON_OR_AFTER_OOS_TRAN_CODE", "FIRST_TERMINATION_ON_OR_AFTER_OOS_DIST_CODE"
EXTRA_NUM = ["DAYS_TO_FIRST_TERM_AFTER_OOS", "POLICY_INITIAL_CREDITING_RATE", "POLICY_RENEWAL_CREDITING_RATE", "TSY_1Y_AT_OOS", "NM2_RATE",
             "NM2_BAND_RATE", "NM2_ISSUE_N"]
SQL_DATA = f"""SELECT
    {fit_e.SQL_COLS}
    , DAYS_TO_FIRST_TERM_AFTER_OOS, {TC}, {DC}, TRANSACTION_FEED_DATE, POLICY_OUT_OF_SURRENDER_DATE
    , POLICY_INITIAL_CREDITING_RATE, POLICY_RENEWAL_CREDITING_RATE, TSY_1Y_AT_OOS, NM2_RATE, NM2_BAND_RATE, NM2_ISSUE_N
{fit_e.SQL_TAIL}"""


def window_flags(df, d):
    """(lapse, exchange, cash, eligible) as numpy arrays for window d days: the three are 1 / 0 on eligible units (OOS <= feed date - d), nan else.
    Same definitions as sql/11_master_v3.sql's LAPSE_90 / EXCHANGE_90 / CASH_90: R with code 6 is a lapse, neither exchange nor cash."""
    days = pd.to_numeric(df["DAYS_TO_FIRST_TERM_AFTER_OOS"]).to_numpy(float)
    tc = df[TC].fillna("").astype(str).to_numpy()
    dist = df[DC].fillna("").astype(str).to_numpy()  # null -> "": not 6, as sql/11 treats a null code as cash
    room = (pd.to_datetime(df["TRANSACTION_FEED_DATE"]) - pd.to_datetime(df["POLICY_OUT_OF_SURRENDER_DATE"])).dt.days.to_numpy(float)
    ok = room >= d  # nan room: False
    hit = (days >= 0) & (days <= d)
    lap = np.isin(tc, ["S", "R"]) & hit
    exch = (tc == "S") & (dist == "6") & hit
    f = lambda a: np.where(ok, a.astype(float), np.nan)
    cash = lap & (dist != "6")  # sql/11: S or R with a distribution code that is null or not 6
    return f(lap), f(exch), f(cash), ok


def prepare(raw):
    """fit_e.prepare plus the batch's columns: NMS_BAND, DROP, CHANNEL3, OOS_YEAR, W_LAPSE_d / W_EXCH_d / W_CASH_d (nan if not eligible), LAPSE_180."""
    df = fit_e.prepare(raw)
    for c in EXTRA_NUM:
        df[c] = pd.to_numeric(df[c])
    df["NMS_BAND"] = df["NM2_BAND_RATE"] - df["TSY_1Y_AT_OOS"]
    df["DROP"] = df["POLICY_RENEWAL_CREDITING_RATE"] - df["POLICY_INITIAL_CREDITING_RATE"]
    ch = df["DIST_CH"].astype("string").str.strip().str.upper()
    df["CHANNEL3"] = ch.where(ch.isin(["EDJ", "FI"]), "other").where(ch.notna(), "missing")
    df["OOS_YEAR"] = df["OOS_QUARTER"].astype("string").str[:4]
    for d in WINDOWS:
        df[f"W_LAPSE_{d}"], df[f"W_EXCH_{d}"], df[f"W_CASH_{d}"], _ = window_flags(df, d)
    df["LAPSE_180"] = df["W_LAPSE_180"]
    return df


# ---- disclosure ---------------------------------------------------------------------------------------------------------------------------
def table(section, cells):
    """Rows of one published table. cells = [(item, column, n, {metric: value})]. Joint gate: one cell with 0 < n < MIN_N returns every cell's n only.
    A metric whose value is None (a suppressed av_sum) is omitted."""
    gated = any(0 < n < MIN_N for _, _, n, _ in cells)
    rows = []
    for item, col, n, metrics in cells:
        rows.append((section, item, col, "n", str(n)))
        if not gated:
            rows += [(section, item, col, k, str(v)) for k, v in metrics.items() if v is not None]
    if gated:
        rows.append((section, "gate", "", "suppressed_small_cell", "1"))
    return rows


AV_UNIT = 10_000_000


def av_sum(x, contributors):
    """Every published sum of account value (and the crediting cost), as text: None (suppressed) unless the units summed number at least MIN_N,
    else rounded to the nearest AV_UNIT."""
    if contributors < MIN_N:
        return None
    return str(int(np.floor(float(x) / AV_UNIT + 0.5)) * AV_UNIT)


def av_rate(num, den):
    """An AV-weighted rate, only ever from two published (rounded, text) sums: num / den, None if either is suppressed or den is 0."""
    if num is None or den is None or int(den) == 0:
        return None
    return f"{int(num) / int(den):.4f}"


def rates(g, lap, exch, cash, sums=False):
    """Rates of a group frame g (columns lap, exch, cash; AV where known) as a metrics dict. With sums=True also the two published AV sums and
    av_weighted_lapse_rate = rounded lapsed / rounded total, omitted if either is suppressed or the non-lapsed units number under MIN_N.
    Without sums no AV-weighted rate (its two sums would not be published)."""
    a = g[g[AV].notna()]
    out = {"lapse_rate": f"{g[lap].mean():.4f}", "exchange_rate": f"{g[exch].mean():.4f}", "cash_rate": f"{g[cash].mean():.4f}"}
    if sums:
        k = int((a[lap] == 1).sum())
        tot, lapsed = av_sum(a[AV].sum(), len(a)), av_sum((a[AV] * a[lap]).sum(), k)
        out["av_weighted_lapse_rate"] = av_rate(lapsed, tot) if len(a) - k >= MIN_N else None
        out["av_total"], out["lapsed_av_total"] = tot, lapsed
    return out


def windows_cells(df):
    cells = []
    for d in WINDOWS:
        e = df[df[f"W_LAPSE_{d}"].notna()]
        for yr, g in e.groupby("OOS_YEAR"):
            cells.append((str(yr), f"window_{d}", len(g), rates(g, f"W_LAPSE_{d}", f"W_EXCH_{d}", f"W_CASH_{d}", sums=True)))
    return cells


def c9_cells(df):
    """OOS_YEAR x NG2_BAND cells; NG2_BAND is clipped into open end buckets '<=-4.00' (below -4.0) and '>=0.00' (0.0 and above); a null is 'null'."""
    p = df
    v = p["NG2_BAND"].round(4)
    b = fit_e.bucket(v.clip(-4.0, 0.0)).where(v >= -4.0, "<=-4.00").where(v < 0.0, ">=0.00").where(v.notna(), "null")
    return [(f"{yr}|{k}", "NG2_BAND", len(g), rates(g, "LAPSE_90", "EXCHANGE_90", "CASH_90"))
            for (yr, k), g in p.groupby([p["OOS_YEAR"], b])]


def c9_table(df):
    """C9 rows, gated per OOS_YEAR (its buckets partition that year's units); a gated year's gate row is '<year>|gate'."""
    cells, rows = c9_cells(df), []
    for yr in sorted({c[0].split("|")[0] for c in cells}):
        r = table("C9", [c for c in cells if c[0].split("|")[0] == yr])
        rows += [(a, f"{yr}|gate" if b == "gate" else b, c, d, e) for a, b, c, d, e in r]
    return rows


# ---- models -------------------------------------------------------------------------------------------------------------------------------
E1, E10 = fit_e.E1, fit_e.MODELS["E10"]


def sub(spec, y=None, cond=None, **kw):
    """spec with a new outcome / extra row condition / other keys; calibration off."""
    s = {**spec, "calib": False, **kw}
    if y:
        s["y"] = y
    if cond:
        base = spec["rows"]
        s["rows"] = (lambda d: base(d) & cond(d)) if base else cond
    return s


def twin(spec):
    """The same fit with E1's rate variables (IG_EFF, RG, LOG_AV): same rows, outcome and controls."""
    return {**spec, "lin": E1["lin"]}


def all_models():
    N, Q = (lambda d: d["Q_NQ_IND"] == "N"), (lambda d: d["Q_NQ_IND"] == "Q")
    w = lambda d: d[AV] >= 0
    has = lambda c: (lambda d: d[c].notna())
    e10 = {
        "E10": sub(E10),
        "D1": sub(E10, cond=has("NMS_BAND"), lin=["IG_EFF", "RG", "NMS_BAND", "LOG_AV"]),
        "D2": sub(E10, cond=has("DROP"), lin=["IG_EFF", "DROP", "NG2_BAND", "LOG_AV"]),
        "R1": sub(E10, cat=E10["cat"] + ["AVBAND"]),
        "R2": sub(E10, cond=lambda d: d["NM2_BAND_LEVEL"] == 1),
        "R3": sub(E10, cond=lambda d: d["NM2_ISSUE_N"] >= 10),
        "X1": sub(E10, y="EXCHANGE_90", cond=N), "X2": sub(E10, y="CASH_90"), "X2n": sub(E10, y="CASH_90", cond=N),
        "X3": sub(E10, cond=Q), "X4": sub(E10, cond=N),
        "E10w": sub(E10, cond=w, weighted=True),
        "E10_180": sub(E10, y="LAPSE_180", cond=has("LAPSE_180")),
    }
    m = {"E1": sub(E1), "E1_cs": twin(e10["E10"])}
    for k, s in e10.items():
        m[k] = s
        if k != "E10":
            m[k + "_E1cs"] = twin(s)
    m.update({"E1w": sub(E1, cond=w, weighted=True), "E1_180": sub(E1, y="LAPSE_180", cond=has("LAPSE_180")),
              "Y1": sub(E1, y="EXCHANGE_90", cond=N), "Y2": sub(E1, y="CASH_90", cond=N)})
    return m


def wald(st, name="D1", a="RG", b="NMS_BAND"):
    """Wald test of coef(a) = -coef(b): (coef a + coef b)^2 / var, with the OOS-month and the cohort clustered covariance."""
    n = st["names"]
    if a not in n or b not in n:
        return [(name, "wald", f"{a}+{b}", "status", "not_run")]
    i, j = n.index(a), n.index(b)
    s = st["b"][i] + st["b"][j]
    rows = [(name, "wald", f"{a}+{b}", "sum_coef", fmt(s))]
    for tag, V in (("", st["cov"]), ("_cohort", st["cov_c"])):
        if V is not None:
            se = np.sqrt(V[i, i] + V[j, j] + 2 * V[i, j])
            rows += [(name, "wald", f"{a}+{b}", k + tag, fmt(v)) for k, v in (("se", se), ("chi2", (s / se) ** 2), ("p", chi2.sf((s / se) ** 2, 1)))]
    return rows


def fmt(x):
    return fit_e.fmt(x)


# ---- R4: cohort level ---------------------------------------------------------------------------------------------------------------------
def r4(df, name="R4"):
    """(coefficient rows, metric rows): WLS of the lapse rate of cohort_test x OOS-month cells with n >= MIN_N on the mean IG_EFF, RG, NG2_BAND;
    product and OOS-quarter fixed effects, SE clustered by OOS month."""
    coef, m = [], []
    add = lambda item, col, metric, v: m.append((name, item, col, metric, str(v)))
    pop = df[df["NM2_BAND_LEVEL"].notna() & (df["COHORT"] != "missing")].dropna(
        subset=["LAPSE_90", "IG_EFF", "RG", "NG2_BAND", "PRODUCT", "OOS_QUARTER", "OOS_MONTH"])
    key = ["COHORT", "OOS_MONTH"]
    cells = pop.groupby(key).agg(n=("LAPSE_90", "size"), Y=("LAPSE_90", "mean"), IG_EFF=("IG_EFF", "mean"), RG=("RG", "mean"),
                                 NG2_BAND=("NG2_BAND", "mean"), PRODUCT=("PRODUCT", "first"), OOS_QUARTER=("OOS_QUARTER", "first")).reset_index()
    cells = cells[cells["n"] >= MIN_N]
    if len(cells) == 0:
        add("fit", "", "status", "error"), add("fit", "", "error", "no cell with n >= MIN_N")
        return coef, m
    kept = pop.merge(cells[key], on=key)
    offers = kept[["COHORT", "POLICY_RENEWAL_CREDITING_RATE"]].dropna().drop_duplicates()
    add("fit", "", "n_cells", len(cells)), add("fit", "", "n_units", int(cells["n"].sum()))
    add("fit", "", "n_cohorts", cells["COHORT"].nunique()), add("fit", "", "n_cohort_renewal_rate_offers", len(offers))
    spec = dict(lin=["IG_EFF", "RG", "NG2_BAND"], cat=["PRODUCT", "OOS_QUARTER"], inter=[], bucket=[])
    try:
        X, names, meta = fit_e.design(cells, spec)
        keep, absorbed = fit_e.independent_columns(X, names, spec)
        add("fit", "", "absorbed_columns", len(absorbed))
        lost = [k for k in absorbed if fit_e.is_rate(k, spec)]
        if lost:
            raise ValueError("rate variable(s) in the span of earlier columns: " + ", ".join(lost))
        g = pd.factorize(cells["OOS_MONTH"])[0]
        if g.max() < 1:
            raise ValueError("fewer than two clusters")
        if len(cells) <= len(keep):
            raise ValueError(f"{len(cells)} cells do not exceed the {len(keep)} design columns")
        res = sm.WLS(cells["Y"].to_numpy(float), X[:, keep], weights=cells["n"].to_numpy(float)).fit(cov_type="cluster", cov_kwds={"groups": g})
    except (ValueError, ZeroDivisionError, np.linalg.LinAlgError) as e:  # ZeroDivisionError: cluster covariance with no residual df
        add("fit", "", "status", "error"), add("fit", "", "error", fit_e.clean(e) or type(e).__name__)
        return coef, m
    add("fit", "", "clusters_oos_month", int(g.max()) + 1), add("fit", "", "r2", fmt(res.rsquared)), add("fit", "", "status", "ok")
    ci = res.conf_int()
    for i, k in enumerate(names[j] for j in keep):
        if k == "const" or k in spec["lin"]:
            col = meta[k][0]
            coef.append((name, k, col, "n", str(len(cells))))
            for metric, v in (("estimate", res.params[i]), ("se", res.bse[i]), ("z", res.tvalues[i]), ("p", res.pvalues[i]), ("ci_low", ci[i, 0]), ("ci_high", ci[i, 1])):
                coef.append((name, k, col, metric, fmt(v)))
    return coef, m


# ---- heterogeneity ------------------------------------------------------------------------------------------------------------------------
def heterogeneity(df, het_min=HET_MIN):
    pop = df.loc[fit_e.complete_index(df, sub(E10))]  # E10's estimation rows: the threshold and the n are counted on these
    out = []
    for var in HET_VARS:
        for lv in sorted(pop[var].dropna().unique()):
            n = int((pop[var] == lv).fillna(False).sum())
            sec = f"HET_{var}"
            out.append((sec, f"{var}={lv}", "", "n", str(n)))
            if n < het_min:
                out.append((sec, f"{var}={lv}", "", "status", f"skipped_lt_{het_min}"))
                continue
            _, m, _ = fit_e.fit_one(df[(df[var] == lv).fillna(False).to_numpy(bool)], "E10", sub(E10))
            for _, item, col, metric, v in m:
                if (item, metric) == ("fit", "status") or item == "ame_x100":
                    out.append((sec, f"{var}={lv}", col, metric if item == "fit" else f"ame_x100_{metric}", v))
    return out


# ---- translation --------------------------------------------------------------------------------------------------------------------------
def translate(st, name, shifts=SHIFTS, ndraw=NDRAW, seed=SEED):
    """Table cells: baseline and, per shift (percent points, applied to RG and NG2_BAND), the change in mean predicted LAPSE_90 (count and AV
    weighted, 95% interval from ndraw draws of b ~ N(b, V_month); no interval on the AV-weighted change), expected retained AV and the extra annual
    crediting cost = shift * retained AV. The AV-weighted predicted lapse and its change come only from the published rounded sums (see av_rate)."""
    d, spec, X, keep, b, V = st["d"], st["spec"], st["X"], st["keep"], st["b"], st["cov"]
    lg = lambda z: 1 / (1 + np.exp(-z))
    grp = ["ALL"] + sorted(d["OOS_YEAR"].dropna().unique())
    M = np.column_stack([np.ones(len(d), bool)] + [(d["OOS_YEAR"] == y).fillna(False).to_numpy(bool) for y in grp[1:]]).astype(float)
    av = d[AV].to_numpy(float)
    Wc, Wa, MA = M / M.sum(0), M * av[:, None] / (M * av[:, None]).sum(0), M * av[:, None]
    Xs = {s: fit_e.design(d, spec, {"RG": s, "NG2_BAND": s})[0][:, keep] for s in shifts}
    p0, ps = lg(X @ b), {s: lg(Xs[s] @ b) for s in shifts}
    B = np.random.default_rng(seed).multivariate_normal(b, V, size=ndraw, check_valid="ignore")
    dc, da = {s: np.empty((len(grp), ndraw)) for s in shifts}, {s: np.empty((len(grp), ndraw)) for s in shifts}
    for i in range(0, ndraw, 50):
        Bc = B[i:i + 50].T
        P0 = lg(X @ Bc)
        for s in shifts:
            D = lg(Xs[s] @ Bc) - P0
            dc[s][:, i:i + 50], da[s][:, i:i + 50] = Wc.T @ D, Wa.T @ D
    cells = []
    for j, g in enumerate(grp):
        n = int(M[:, j].sum())
        tot, ret0 = av_sum(MA[:, j].sum(), n), av_sum(MA[:, j] @ (1 - p0), n)
        lost = lambda r: None if tot is None or r is None else str(int(tot) - int(r))  # expected lapsed AV from the two published sums
        cells.append((f"{name}|{g}", "baseline", n, {"av_total": tot, "predicted_lapse": fmt(Wc[:, j] @ p0),
                                                    "predicted_lapse_av_weighted": av_rate(lost(ret0), tot), "retained_av": ret0}))
        for s in shifts:
            m = {}
            lo, hi = np.quantile(dc[s][j], [0.025, 0.975])
            m["delta_lapse"], m["delta_lapse_ci_low"], m["delta_lapse_ci_high"] = fmt(Wc[:, j] @ (ps[s] - p0)), fmt(lo), fmt(hi)
            ret = MA[:, j] @ (1 - ps[s])
            m["retained_av"], m["extra_annual_cost"] = av_sum(ret, n), av_sum(s / 100 * ret, n)
            m["delta_lapse_av_weighted"] = av_rate(None if ret0 is None or m["retained_av"] is None else str(int(ret0) - int(m["retained_av"])), tot)
            cells.append((f"{name}|{g}", f"shift_{round(s * 100)}bp", n, m))
    return cells


# ---- run ----------------------------------------------------------------------------------------------------------------------------------
def base_of(name):
    """The fit a twin belongs to (E1_cs -> E10, X1_E1cs -> X1), else None."""
    return "E10" if name == "E1_cs" else name[:-5] if name.endswith("_E1cs") else None


def freeze_pairs(df, models):
    """models with spec["common"] set on each fit / twin pair: the rows complete for the union of both specs' variables. Returns (models, {twin: n})."""
    models, ns = dict(models), {}
    for t in models:
        b = base_of(t)
        if b in models:
            common = fit_e.complete_index(df, models[b]).intersection(fit_e.complete_index(df, models[t]))
            models[b], models[t], ns[t] = {**models[b], "common": common}, {**models[t], "common": common}, len(common)
    return models, ns


def run(raw, out_dir=OUT_DIR, models=None, het_min=HET_MIN, ndraw=NDRAW):
    """Everything after the pull. Returns the zip's path."""
    df = prepare(raw)
    coef, met, tabs, store = [], [], [], {}
    models, common_n = freeze_pairs(df, models or all_models())
    for name, spec in models.items():
        c, m, _ = fit_e.fit_one(df, name, spec, store)
        for t, n in common_n.items():
            if name in (t, base_of(t)):
                m.append((name, "fit", "", "n_common_twin", str(n)))
        coef, met = coef + c, met + m
        print(f"{name}: " + ", ".join(f"{r[3]}={r[4]}" for r in m if r[3] in ("status", "n", "dropped")), flush=True)
    for t in common_n:
        if t in store and base_of(t) in store:
            assert store[t]["d"].index.equals(store[base_of(t)]["d"].index), t
    if "D1" in store:
        met += wald(store["D1"])
    c, m = r4(df)
    coef, met = coef + c, met + m
    ok = window_flags(df, 90)[3]
    for pulled, mine in (("LAPSE_90", "W_LAPSE_90"), ("EXCHANGE_90", "W_EXCH_90"), ("CASH_90", "W_CASH_90")):
        met.append(("CHECK", "window_90_vs_pulled", pulled, "units_differing", str(int((df[mine][ok] != df[pulled][ok]).sum()))))
    tabs += table("B_WINDOWS", windows_cells(df)) + c9_table(df) + heterogeneity(df, het_min)
    tabs += table("TRANSLATION", [c for k in ("E1", "E10") if k in store for c in translate(store[k], k, ndraw=ndraw)])
    path = os.path.join(out_dir, f"batch3_{time.strftime('%Y%m%d_%H%M')}.zip")
    fit_e.write_zip(path, {"coefficients.csv": coef, "metrics.csv": met, "tables.csv": tabs, "manifest.csv": fit_e.manifest_rows(len(raw))})
    return os.path.abspath(path)


def pull():
    from run_sql import login  # the one place that knows the credentials
    with login() as conn:
        cur = conn.cursor()
        cur.execute(SQL_DATA)
        return pd.DataFrame(cur.fetchall(), columns=[c[0] for c in cur.description])


def main():
    raw = pull()
    print(f"pulled {len(raw)} rows", flush=True)
    print(run(raw))
    print("Upload this one file.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
