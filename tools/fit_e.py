"""Fit the E1 .. E10 logistic models on SSDB_PROD.LR_STRATEGY.nl_scratch_v5 and write one zip of aggregates.
OOS = out of surrender (POLICY_OUT_OF_SURRENDER_DATE), the date the surrender charge period ends.

    .\\.venv\\Scripts\\python.exe tools\\fit_e.py

Login is run_sql.py's (the credentials JSON named in data/safe/credentials_path.txt, else [default]). One data pull (no key
column), then every model is fitted here with statsmodels GLM Binomial (logit link). The primary standard errors are clustered by OOS
month; as a check the covariance is also computed clustered by cohort_test (sql/11_master_v3.sql; a null cohort_test is one cluster,
'missing'): the same estimates, the sandwich computed directly with statsmodels' small-sample factor G/(G-1) * (n-1)/(n-k).
E8 and E9 use NG2 (sql/17_master_v5.sql, issue-rate new money) on the units with NM2_MATCH_LEVEL 1 or 2; E10 is E9 with NG2_BAND on the
units with an NM2_BAND_LEVEL. AGEBAND (age at the OOS date: 1_lt_60, 2_60_to_64, 3_65_to_69, 4_70_to_74 = reference, 5_75_to_79,
6_80_plus, missing = no date of birth) replaces the 80-plus flag. Writes data/safe/fit_e_<yyyymmdd_HHMM>.zip and prints its absolute path:
  coefficients.csv  every coefficient, fixed-effect levels included: estimate, se, z, p, ci_low, ci_high, n, and se_cohort, z_cohort, p_cohort
  metrics.csv       per model: status, n, events, dropped, excluded, clusters_oos_month, clusters_cohort, llf, null llf, McFadden R2, AIC,
                    AME x 100 and its SE (se: OOS-month clustering, se_cohort: cohort clustering)
  calibration.csv   E1, E8, E9, E10: mean predicted vs actual by 0.50 bucket of RG and of NG2 (E10 also of NG2_BAND)
  manifest.csv      script version, run time, package versions
All four use the long layout SECTION, ITEM, COLUMN_NAME, METRIC, VALUE (text). DISCLOSURE RULE: a categorical level or a
calibration cell with fewer than MIN_N (10) units returns its n only. No row-level value is written.
A column that is a linear combination of earlier ones (a term or company dummy inside the product fixed effect) is dropped before the
fit: its coefficients.csv row is n and status 'absorbed', and metrics.csv counts them (absorbed_columns). Column order for the check:
constant, rate variables, product and quarter dummies, then the rest in spec order. A dropped rate variable is status rate_absorbed.
A model that is separated, does not converge or errors is recorded in metrics.csv (status, error) and the run goes on.
"""
from __future__ import annotations

import csv
import importlib.metadata
import io
import os
import subprocess
import sys
import time
import warnings
import zipfile

import numpy as np
import pandas as pd
import statsmodels.api as sm
from scipy.linalg import solve_triangular
from scipy.stats import norm
from statsmodels.tools.sm_exceptions import PerfectSeparationError, PerfectSeparationWarning

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.normpath(os.path.join(HERE, ".."))
OUT_DIR = os.path.join(ROOT, "data", "safe")
MIN_N = 10  # disclosure minimum
MIN_POOL = 100  # channel and product levels below this are pooled
LAYOUT = ["SECTION", "ITEM", "COLUMN_NAME", "METRIC", "VALUE"]

AGE_EXPR = """DATEDIFF('year', OWNER_DATE_OF_BIRTH, POLICY_OUT_OF_SURRENDER_DATE)
            - CASE WHEN MONTH(POLICY_OUT_OF_SURRENDER_DATE) * 100 + DAY(POLICY_OUT_OF_SURRENDER_DATE) < MONTH(OWNER_DATE_OF_BIRTH) * 100 + DAY(OWNER_DATE_OF_BIRTH) THEN 1 ELSE 0 END"""
WHERE = "WHERE IN_FORCE_AT_OOS = 1 AND OOS_BEFORE_2021 = 0"
SQL_COLS = """IG_EFF, RG, NG2, NG2_BAND, OUT_OF_SURRENDER_ACCOUNT_VALUE, SURRENDER_CHARGE_PERIOD, CMP_SHORT_NAME, Q_NQ_IND, INITIAL_ROW_NULL_CODE
    , DIST_CH, PROD_DESC_SHORT, NM2_MATCH_LEVEL, NM2_BAND_LEVEL, LAPSE_90, EXCHANGE_90, CASH_90, DEATH_90, ANNUIT_90"""
SQL_TAIL = f"""    , CASE WHEN AGE_Y IS NULL THEN 'missing' WHEN AGE_Y < 60 THEN '1_lt_60' WHEN AGE_Y < 65 THEN '2_60_to_64' WHEN AGE_Y < 70 THEN '3_65_to_69'
        WHEN AGE_Y < 75 THEN '4_70_to_74' WHEN AGE_Y < 80 THEN '5_75_to_79' ELSE '6_80_plus' END AS AGEBAND
    , CAST(YEAR(POLICY_OUT_OF_SURRENDER_DATE) AS VARCHAR) || 'Q' || CAST(QUARTER(POLICY_OUT_OF_SURRENDER_DATE) AS VARCHAR) AS OOS_QUARTER
    , CAST(YEAR(POLICY_OUT_OF_SURRENDER_DATE) * 100 + MONTH(POLICY_OUT_OF_SURRENDER_DATE) AS VARCHAR) AS OOS_MONTH
    , cohort_test AS COHORT
FROM (
    SELECT *, CASE WHEN OWNER_DATE_OF_BIRTH IS NULL THEN NULL ELSE {AGE_EXPR} END AS AGE_Y
    FROM SSDB_PROD.LR_STRATEGY.nl_scratch_v5
    {WHERE} AND SURRENDER_CHARGE_PERIOD <> 10
) T"""
SQL_DATA = f"SELECT\n    {SQL_COLS}\n{SQL_TAIL}"
SQL_TERM10 = f"""SELECT COUNT(*) AS N, SUM(LAPSE_90) AS NL
FROM SSDB_PROD.LR_STRATEGY.nl_scratch_v5
{WHERE} AND SURRENDER_CHARGE_PERIOD = 10"""

# frame column -> the database column(s) it comes from, for the COLUMN_NAME of the output
SRC = {"LOG_AV": "OUT_OF_SURRENDER_ACCOUNT_VALUE", "AVBAND": "OUT_OF_SURRENDER_ACCOUNT_VALUE", "TERM": "SURRENDER_CHARGE_PERIOD",
       "CHANNEL": "DIST_CH", "PRODUCT": "PROD_DESC_SHORT", "OOS_QUARTER": "POLICY_OUT_OF_SURRENDER_DATE",
       "AGEBAND": "OWNER_DATE_OF_BIRTH|POLICY_OUT_OF_SURRENDER_DATE",
       "NMS_BAND": "NM2_BAND_RATE|TSY_1Y_AT_OOS", "DROP": "POLICY_RENEWAL_CREDITING_RATE|POLICY_INITIAL_CREDITING_RATE"}
RATES = ("IG_EFF", "RG", "NG2", "NG2_BAND", "NMS_BAND", "DROP")  # the rate variables: their dummies / linear terms must survive the absorbed-column check
REF = {"AGEBAND": "4_70_to_74", "INITIAL_ROW_NULL_CODE": "0"}  # reference level when present; else the most frequent level
NUMERIC = ["IG_EFF", "RG", "NG2", "NG2_BAND", "OUT_OF_SURRENDER_ACCOUNT_VALUE", "SURRENDER_CHARGE_PERIOD", "NM2_MATCH_LEVEL", "NM2_BAND_LEVEL",
           "LAPSE_90", "EXCHANGE_90", "CASH_90", "DEATH_90", "ANNUIT_90", "INITIAL_ROW_NULL_CODE"]
CAT = ["TERM", "CMP_SHORT_NAME", "Q_NQ_IND", "AGEBAND", "INITIAL_ROW_NULL_CODE", "CHANNEL", "PRODUCT", "OOS_QUARTER"]


def _spec(**kw):
    return dict(dict(y="LAPSE_90", lin=["IG_EFF", "RG", "LOG_AV"], cat=CAT, inter=[], bucket=[], rows=None, calib=False), **kw)


E1 = _spec(calib=True)
MODELS = {
    "E1": E1,
    "E2": _spec(lin=["IG_EFF", "RG"]),
    "E3": _spec(inter=[("RG", "TERM")]),
    "E4": _spec(cat=CAT + ["AVBAND"], inter=[("RG", "AVBAND")]),
    "E5x": _spec(y="EXCHANGE_90", rows=lambda d: d["Q_NQ_IND"] == "N"),
    "E5c": _spec(y="CASH_90"),
    "E6": _spec(lin=["LOG_AV"], bucket=["IG_EFF", "RG"]),
    "E7": _spec(rows=lambda d: ~((d["DEATH_90"] == 1) | (d["ANNUIT_90"] == 1))),
    "E8": _spec(lin=["IG_EFF", "NG2", "LOG_AV"], rows=lambda d: d["NM2_MATCH_LEVEL"].isin([1, 2]), calib=True),
    "E9": _spec(lin=["IG_EFF", "RG", "NG2", "LOG_AV"], rows=lambda d: d["NM2_MATCH_LEVEL"].isin([1, 2]), calib=True),
    "E10": _spec(lin=["IG_EFF", "RG", "NG2_BAND", "LOG_AV"], rows=lambda d: d["NM2_BAND_LEVEL"].notna(), calib=True),
}


def fmt(x):
    return f"{x:.6g}"


def av_band(av):
    """The account-value bands of sql/13_eda.sql (a null value stays null)."""
    edges, labels = [25000, 50000, 100000, 250000, 1000000], ["1_lt_25k", "2_25k_to_50k", "3_50k_to_100k", "4_100k_to_250k", "5_250k_to_1m", "6_1m_plus"]
    out = pd.Series(np.array(labels, dtype=object)[np.searchsorted(edges, av.to_numpy(float), side="right")], index=av.index)
    return out.where(av.notna())


def prepare(raw):
    """The pulled frame as the models use it: numbers as floats, derived columns, pooled levels (units counted over this population)."""
    df = raw.copy()
    for c in NUMERIC:
        df[c] = pd.to_numeric(df[c])  # Decimal and None from the connector
    df["INITIAL_ROW_NULL_CODE"] = df["INITIAL_ROW_NULL_CODE"].astype("Int64").astype("string")
    df["AGEBAND"] = df["AGEBAND"].astype("string")
    df["COHORT"] = df["COHORT"].astype("string").fillna("missing")  # cluster labels for the check; never written
    with np.errstate(invalid="ignore", divide="ignore"):
        df["LOG_AV"] = np.log1p(df["OUT_OF_SURRENDER_ACCOUNT_VALUE"])  # below -1 is nan: counted as null
    df.loc[~np.isfinite(df["LOG_AV"]), "LOG_AV"] = np.nan
    df["AVBAND"] = av_band(df["OUT_OF_SURRENDER_ACCOUNT_VALUE"])
    term = df["SURRENDER_CHARGE_PERIOD"].astype("Int64").astype("string")
    df["TERM"] = term
    ch = df["DIST_CH"].astype("string").fillna("missing")
    df["CHANNEL"] = ch.where(ch.map(ch.value_counts()) >= MIN_POOL, "other")
    prod = df["PROD_DESC_SHORT"].astype("string")
    n_prod = df.groupby([term, prod], dropna=True)["LAPSE_90"].transform("size")  # units per (term, product)
    df["PRODUCT"] = prod.where(n_prod >= MIN_POOL, "other_term" + term).where(prod.notna())
    return df


def levels(s):
    """Level labels of a categorical column, most frequent first, with their unit counts."""
    vc = s.value_counts()
    vc = vc.iloc[np.lexsort((vc.index.astype(str), -vc.to_numpy()))]  # count desc, label asc
    return vc


def design(d, spec, shift=None):
    """The design matrix of spec on frame d: (X array, column names, meta); meta[name] = (COLUMN_NAME, n or None for a continuous term).
    shift = {variable: amount} adds amount to that linear variable (also inside its interactions)."""
    shift = shift or {}
    cols, meta = {"const": np.ones(len(d))}, {"const": ("(intercept)", None)}
    lin = lambda v: d[v].to_numpy(float) + shift.get(v, 0.0)
    for v in spec["lin"]:
        cols[v], meta[v] = lin(v), (SRC.get(v, v), None)
    catcols = spec["cat"] + [v + "_B" for v in spec["bucket"]]
    dummies = {}
    for v in catcols:
        vc = levels(d[v])
        ref = REF.get(v) if REF.get(v) in vc.index else vc.index[0]
        for lv in vc.index:
            if lv != ref:
                dummies[(v, lv)] = (d[v] == lv).to_numpy(float)
                name = f"{v}={lv}"
                cols[name], meta[name] = dummies[(v, lv)], (SRC.get(v, v[:-2] if v.endswith("_B") else v), int(vc[lv]))
    for x, c in spec["inter"]:
        for (v, lv), dum in dummies.items():
            if v == c:
                name = f"{x}:{c}={lv}"
                cols[name], meta[name] = lin(x) * dum, (SRC.get(x, x) + "|" + SRC.get(c, c), meta[f"{c}={lv}"][1])
    names = list(cols)
    return np.column_stack([cols[k] for k in names]), names, meta


def is_rate(k, spec):
    """A rate variable of the model: IG_EFF, RG, NG2 or NG2_BAND as a linear term, or a dummy of the bucketed one; also (spec["focus"], optional) a
    term of a listed variable, a linear term or an interaction 'variable:factor=level'."""
    return k in spec["lin"] and k in RATES or k.split("=")[0] in [v + "_B" for v in spec["bucket"]] or k.split(":")[0] in spec.get("focus", ())


def independent_columns(X, names, spec, tol=1e-8):
    """(indices of the kept columns in X order, names of the dropped ones). Columns are taken in the order: constant, rate variables
    (linear and bucket dummies), PRODUCT and OOS_QUARTER dummies, the rest in spec order; one is kept only if it is not a linear
    combination of the kept ones before it (residual below tol of its squared norm, on unit-scaled columns: sequential Cholesky
    of the Gram matrix, no pivoting), so the earliest columns win."""
    rank = lambda k: 0 if k == "const" else 1 if is_rate(k, spec) else 2 if k.startswith(("PRODUCT=", "OOS_QUARTER=")) else 3
    order = sorted(range(len(names)), key=lambda i: (rank(names[i]), i))
    G = X.T @ X
    s = np.sqrt(np.diag(G))
    L, kept = np.zeros((len(order), len(order))), []
    for i in order:
        if s[i] == 0:
            continue
        k = len(kept)
        w = solve_triangular(L[:k, :k], G[kept, i] / (s[kept] * s[i]), lower=True) if k else np.empty(0)
        r = 1 - w @ w
        if r > tol:
            L[k, :k], L[k, k] = w, np.sqrt(r)
            kept.append(i)
    keep = sorted(kept)
    return keep, [names[i] for i in range(len(names)) if i not in set(keep)]


def ame(b, cov, X, Z, wt=None):
    """Average marginal effect of a linear variable and its delta-method SE: Z = X(variable + 1) - X. wt = weights of the average (None: equal)."""
    p = 1 / (1 + np.exp(-(X @ b)))
    w, zb = p * (1 - p), Z @ b
    g = np.average((w * (1 - 2 * p) * zb)[:, None] * X + w[:, None] * Z, axis=0, weights=wt)
    return float(np.average(w * zb, weights=wt)), float(np.sqrt(g @ cov @ g))


def bucket(x):
    """Label = lower bound of the 0.50 bucket of the value rounded to 4 places (as sql/13_eda.sql buckets)."""
    return (np.floor(np.round(x, 4) / 0.5) * 0.5).map(lambda v: f"{v:.2f}")


def cluster_cov(X, y, b, groups, wt=None):
    """Cluster-robust covariance of the logit estimates b: (X'WX)^-1 (sum over clusters of s_g s_g') (X'WX)^-1, s_g = sum of x_i (y_i - p_i)
    over the cluster, times statsmodels' factor G/(G-1) * (n-1)/(n-k); equals GLM.fit(cov_type='cluster') for the same groups.
    wt = variance weights (GLM var_weights): they multiply each unit's information and score."""
    n, k = X.shape
    G = int(groups.max()) + 1
    if G < 2:
        raise ValueError("fewer than two clusters")
    p = 1 / (1 + np.exp(-(X @ b)))
    wt = np.ones(n) if wt is None else wt
    A = np.linalg.inv(X.T @ (X * (wt * p * (1 - p))[:, None]))
    sg = pd.DataFrame(X * (wt * (y - p))[:, None]).groupby(groups).sum().to_numpy()
    return A @ (sg.T @ sg) @ A * (G / (G - 1)) * ((n - 1) / (n - k))


def clean(e):
    return " ".join(str(e).split())[:300]


def complete_index(df, spec):
    """Index of the rows fit_one estimates spec on: spec["rows"] applied, then rows with no null in the outcome, cluster columns or model variables."""
    d = df if spec["rows"] is None else df[spec["rows"](df)]
    need = [spec["y"], "OOS_MONTH", "COHORT"] + spec["lin"] + spec["cat"] + spec["bucket"] + [v for p in spec["inter"] for v in p]
    return d.dropna(subset=need).index


def fit_one(df, name, spec, store=None):
    """(coefficient rows, metric rows, calibration rows) of one model; a failed fit is a status row, never an exception.
    spec["weighted"] = True: variance weights AV / mean(AV). spec["common"] (an index): only those rows are used. store (a dict), if given, gets store[name] = the fit's arrays (in memory only)."""
    m, coef, calib = [], [], []
    add = lambda item, col, metric, value: m.append((name, item, col, metric, str(value)))
    d = df if spec["rows"] is None else df[spec["rows"](df)]
    excluded = len(df) - len(d)
    d = df.loc[complete_index(df, spec)]
    if spec.get("common") is not None:
        d = d[d.index.isin(spec["common"])]
    d = d.copy()
    add("fit", "", "n", len(d)), add("fit", "", "dropped", len(df) - excluded - len(d)), add("fit", "", "excluded", excluded)
    y = d[spec["y"]].to_numpy(float)
    av = d["OUT_OF_SURRENDER_ACCOUNT_VALUE"]
    wt = (av / av.mean()).to_numpy(float) if spec.get("weighted") else None
    add("fit", spec["y"], "events", int(y.sum()))
    for v in spec["bucket"]:
        d[v + "_B"] = bucket(d[v])
    try:
        if len(d) == 0:
            raise ValueError("no rows")
        X, names, meta = design(d, spec)
        keep, absorbed = independent_columns(X, names, spec)
        add("fit", "", "absorbed_columns", len(absorbed))
        lost = [k for k in absorbed if is_rate(k, spec)]
        if lost:
            add("fit", "", "status", "rate_absorbed"), add("fit", "", "error", "rate variable(s) in the span of earlier columns: " + ", ".join(lost))
            return coef, m, calib
        X, names = X[:, keep], [names[i] for i in keep]
        groups, groups_coh = pd.factorize(d["OOS_MONTH"])[0], pd.factorize(d["COHORT"])[0]
        if groups.max() < 1:  # statsmodels divides by G - 1
            raise ValueError("fewer than 2 clusters")
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            res = sm.GLM(y, X, family=sm.families.Binomial(), var_weights=wt).fit(maxiter=100, cov_type="cluster", cov_kwds={"groups": groups})  # IRLS: same estimates as Logit, converges where Newton stalled
        if any(issubclass(w.category, PerfectSeparationWarning) for w in caught):  # GLM warns where Logit raises
            raise PerfectSeparationError("perfect separation detected: estimates are not finite")
        if not res.converged:
            add("fit", "", "status", "not_converged"), add("fit", "", "error", clean("; ".join(sorted({str(w.message) for w in caught}))))
            return coef, m, calib
    except PerfectSeparationError as e:
        add("fit", "", "status", "separation"), add("fit", "", "error", clean(e))
        return coef, m, calib
    except np.linalg.LinAlgError as e:
        add("fit", "", "status", "singular"), add("fit", "", "error", clean(e))
        return coef, m, calib
    except ValueError as e:  # no rows, one cluster, a column with no variation in the outcome
        add("fit", "", "status", "error"), add("fit", "", "error", clean(e))
        return coef, m, calib
    b, cov = res.params, res.cov_params()
    ci = res.conf_int()
    try:
        cov_c = cluster_cov(X, y, b, groups_coh, wt)
        se_c = np.sqrt(np.diag(cov_c))
        z_c = b / se_c
        p_c = 2 * norm.sf(np.abs(z_c))
    except (ValueError, np.linalg.LinAlgError) as e:  # the check is lost, the primary results stay
        cov_c = None
        add("fit", "", "cohort_se_error", clean(e))
    add("fit", "", "clusters_oos_month", int(groups.max()) + 1), add("fit", "", "clusters_cohort", int(groups_coh.max()) + 1)
    for k in absorbed:
        col, n = meta[k]
        coef.append((name, k, col, "n", str(len(d) if n is None else n))), coef.append((name, k, col, "status", "absorbed"))
    for i, k in enumerate(names):
        col, n = meta[k]
        c = lambda metric, value: coef.append((name, k, col, metric, str(value)))
        c("n", len(d) if n is None else n)
        if n is None or n >= MIN_N:
            for metric, v in (("estimate", b[i]), ("se", res.bse[i]), ("z", res.tvalues[i]), ("p", res.pvalues[i]), ("ci_low", ci[i, 0]), ("ci_high", ci[i, 1])):
                c(metric, fmt(v))
            if cov_c is not None:
                for metric, v in (("se_cohort", se_c[i]), ("z_cohort", z_c[i]), ("p_cohort", p_c[i])):
                    c(metric, fmt(v))
    add("fit", "", "status", "ok")
    if store is not None:
        store[name] = dict(b=np.asarray(b), cov=np.asarray(cov), cov_c=cov_c, X=X, names=names, keep=keep, d=d, spec=spec)
    llnull = res.llnull
    add("fit", "", "log_likelihood", fmt(res.llf)), add("fit", "", "null_log_likelihood", fmt(llnull))
    add("fit", "", "pseudo_r2_mcfadden", fmt(1 - res.llf / llnull)), add("fit", "", "aic", fmt(2 * X.shape[1] - 2 * res.llf))
    if caught:
        add("fit", "", "warnings", clean("; ".join(sorted({w.category.__name__ for w in caught}))))
    for v in spec["lin"]:
        if v in RATES:
            Z = design(d, spec, {v: 1.0})[0][:, keep] - X
            est, se = ame(b, cov, X, Z, wt)
            add("ame_x100", v, "estimate", fmt(100 * est)), add("ame_x100", v, "se", fmt(100 * se))
            if cov_c is not None:
                add("ame_x100", v, "se_cohort", fmt(100 * ame(b, cov_c, X, Z, wt)[1]))
    if spec["calib"]:
        d["_p"] = res.predict(X)
        for v in ("RG", "NG2") + (("NG2_BAND",) if "NG2_BAND" in spec["lin"] else ()):
            s = d[d[v].notna()]
            if len(s):
                for lab, g in s.groupby(bucket(s[v])):
                    cell = lambda metric, value: calib.append((name, lab, v, metric, str(value)))
                    cell("n", len(g))
                    if len(g) >= MIN_N:
                        cell("mean_predicted", f"{g['_p'].mean():.4f}"), cell("actual_rate", f"{g[spec['y']].mean():.4f}")
    return coef, m, calib


def fit_all(df, models=MODELS):
    coef, met, cal = [], [], []
    for name, spec in models.items():
        c, m, k = fit_one(df, name, spec)
        coef.extend(c), met.extend(m), cal.extend(k)
        print(f"{name}: " + ", ".join(f"{r[3]}={r[4]}" for r in m if r[3] in ("status", "n", "dropped")), flush=True)
    return coef, met, cal


def term10_rows(n, nl):
    rows = [("TERM10", "population", "SURRENDER_CHARGE_PERIOD", "n", str(n))]
    if n and n >= MIN_N:
        rows.append(("TERM10", "population", "LAPSE_90", "lapse_90_rate", f"{nl / n:.4f}"))
    return rows


def manifest_rows(n_pulled):
    def ver(p):
        try:
            return importlib.metadata.version(p)
        except importlib.metadata.PackageNotFoundError:
            return "not installed"
    try:
        git = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, capture_output=True, text=True, check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        git = "unknown"
    rows = [("script_version", "git_short_hash", git), ("run", "time", time.strftime("%Y-%m-%d %H:%M:%S")), ("run", "rows_pulled", n_pulled),
            ("run", "min_n", MIN_N), ("run", "min_pool", MIN_POOL), ("package", "python", sys.version.split()[0])]
    rows += [("package", p, ver(p)) for p in ("pandas", "numpy", "scipy", "statsmodels", "snowflake-connector-python")]
    return [("MANIFEST", a, "", b, str(c)) for a, b, c in rows]


def write_zip(path, tables):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for fname, rows in tables.items():
            buf = io.StringIO(newline="")
            w = csv.writer(buf)
            w.writerow(LAYOUT)
            w.writerows(rows)
            z.writestr(fname, buf.getvalue().encode("utf-8"))
    return path


def run(raw, t10, out_dir=OUT_DIR, models=MODELS):
    """Everything after the pull: raw = the SQL_DATA frame, t10 = (n, lapse count) of term 10. Returns the zip's path."""
    df = prepare(raw)
    coef, met, cal = fit_all(df, models)
    met = term10_rows(*t10) + met
    path = os.path.join(out_dir, f"fit_e_{time.strftime('%Y%m%d_%H%M')}.zip")
    write_zip(path, {"coefficients.csv": coef, "metrics.csv": met, "calibration.csv": cal, "manifest.csv": manifest_rows(len(raw))})
    return os.path.abspath(path)


def pull():
    sys.path.insert(0, HERE)
    from run_sql import login  # the one place that knows the credentials
    with login() as conn:
        cur = conn.cursor()
        cur.execute(SQL_DATA)
        raw = pd.DataFrame(cur.fetchall(), columns=[c[0] for c in cur.description])
        cur.execute(SQL_TERM10)
        n, nl = cur.fetchone()
    return raw, (int(n), int(nl or 0))


def main():
    raw, t10 = pull()
    print(f"pulled {len(raw)} rows (term 10: {t10[0]} units, reported separately)", flush=True)
    print(run(raw, t10))
    print("Upload this one file.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
