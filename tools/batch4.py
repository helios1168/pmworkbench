"""Batch 4 on SSDB_PROD.LR_STRATEGY.nl_scratch_v5: rate features, adjusted slopes, contrasts and +25 / +35 / +50 bp scenarios, one zip of aggregates.

    .\\.venv\\Scripts\\python.exe tools\\batch4.py

One data pull (batch3's columns plus TSY_AT_TERM_AT_RATE_EFF, read straight from v5; same population and login as batch3.py / fit_e.py: IN_FORCE_AT_OOS = 1,
OOS_BEFORE_2021 = 0, term 10 out and counted separately, no key column), then tools\\b4_features.py and tools\\b4_models.py on the same prepared frame.
Writes data/safe/batch4_<yyyymmdd_HHMM>.zip and prints its absolute path. A file that already has that name is never overwritten (the run stops); the zip is
written under a temporary name and renamed only when complete. All tables use the long layout SECTION, ITEM, COLUMN_NAME, METRIC, VALUE (text):
  features.csv support.csv observed.csv                                       tools\\b4_features.py (dictionary, observed 90-day rates by bin, support)
  models.csv terms.csv coefficients.csv covariance.csv effects.csv
  scenarios.csv curves.csv diagnostics.csv                                    tools\\b4_models.py (specifications, fits, joint inference, scenarios)
  manifest.csv                                                                MANIFEST rows (fit_e.manifest_rows: git hash, time, versions, min_n, rows pulled)
                                                                              plus run, input and status rows, and RUN_CHECK rows (below)
Producer's own records: support.csv gets SECTION TERM10 (fit_e.term10_rows: the term-10 count and lapse rate, never part of any fit); manifest.csv gets
  MANIFEST,run,,status,<ok | incomplete | fatal>      ok = every required result is present; incomplete = a required fit / slope / scenario failed (zip complete,
                                                      the failures named); fatal = a data problem stopped the run (the zip then holds manifest.csv only)
  MANIFEST,run,,synthetic,<1 | 0>                     1 = a simulated export (tests/test_batch4.py --export), never a real run
  MANIFEST,run,,version | models_version | het_min | units | term10_units | n_<class>; MANIFEST,input,,version,nl_scratch_v5
  RUN_CHECK, <class>, <check>|<subject>, result | n | detail, <value>   class is one of
    fatal_data   a pull that cannot be used: missing / non-numeric column, empty population, term-10 leaked in, rate algebra or orientation off, null mismatch,
                 pulled 90-day flags unlike the window definition on closed windows (batch3's rule), a rate with no values, a table that disagrees with the frame,
                 a shared transform that differs between the two modules
    failed_core  a required (planned, non-subgroup) fit that is not ok, or its slope, scenario rows, post-fit tables or same-sample rule broken
    unsupported  valid sparse outcomes: skipped / failed subgroup refits, suppressed scenario tables, curves without support, sparse or all-null derived features
    warning      fit warnings, weak-support groups
    exploratory  an exploratory fit that is not ok (never changes the status)
Exit code 0 only for status ok. Aggregates only: no row, no record key, no cohort label.
"""
from __future__ import annotations

import os
import sys
import time

import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import b4_features as bf  # noqa: E402
import b4_models as b4  # noqa: E402
import batch3  # noqa: E402
import fit_e  # noqa: E402

VERSION = "batch4 v1"
INPUT_VERSION = "nl_scratch_v5"
OUT_DIR = fit_e.OUT_DIR
TSY = "TSY_AT_TERM_AT_RATE_EFF"
SQL_DATA = batch3.SQL_DATA.replace("NM2_ISSUE_N\n", f"NM2_ISSUE_N, {TSY}\n", 1)
assert SQL_DATA != batch3.SQL_DATA  # the one extra column, nothing else
FILES = ("features.csv", "observed.csv", "support.csv", "models.csv", "terms.csv", "coefficients.csv", "covariance.csv", "effects.csv", "scenarios.csv",
         "curves.csv", "diagnostics.csv", "manifest.csv")
RAW_REQUIRED = sorted(set(fit_e.NUMERIC) | set(batch3.EXTRA_NUM) | {TSY, batch3.TC, batch3.DC, "TRANSACTION_FEED_DATE", "POLICY_OUT_OF_SURRENDER_DATE", "AGEBAND",
                                                                     "COHORT", "DIST_CH", "PROD_DESC_SHORT", "CMP_SHORT_NAME", "Q_NQ_IND", "OOS_QUARTER", "OOS_MONTH"})
FATAL, CORE, UNSUP, WARN, EXPL = "fatal_data", "failed_core", "unsupported", "warning", "exploratory"
CLASSES = (FATAL, CORE, UNSUP, WARN, EXPL)


class Checks:
    """RUN_CHECK rows. fail(cls, check, subject, detail) is a finding of that class; ok() records a passed fatal_data / failed_core check so the zip shows it ran."""

    def __init__(self):
        self.rows, self.n, self.lines = [], {c: 0 for c in CLASSES}, []

    def ok(self, cls, check, subject=""):
        self.rows.append(("RUN_CHECK", cls, f"{check}|{subject}", "result", "pass"))

    def note(self, cls, check, subject, detail=""):
        self.n[cls] += 1
        self.rows += [("RUN_CHECK", cls, f"{check}|{subject}", "result", "fail" if cls in (FATAL, CORE) else "noted")]
        if detail:
            self.rows.append(("RUN_CHECK", cls, f"{check}|{subject}", "detail", str(detail)[:200]))
        if cls in (FATAL, CORE):
            self.lines.append(f"  {cls}: {check} {subject}" + (f": {str(detail)[:200]}" if detail else ""))

    def test(self, cls, check, subject, bad, detail=""):
        (self.note(cls, check, subject, detail) if bad else self.ok(cls, check, subject))
        return bool(bad)

    @property
    def status(self):
        return "fatal" if self.n[FATAL] else "incomplete" if self.n[CORE] else "ok"


def first(rows, section, item, col, metric):
    for r in rows:
        if r[0] == section and r[1] == item and r[2] == col and r[3] == metric:
            return r[4]
    return None


# ---- the frame ----------------------------------------------------------------------------------------------------------------------------
def prepare(raw, ck):
    """batch3.prepare(raw) with the numeric TSY_AT_TERM_AT_RATE_EFF, or None after a fatal_data finding. raw is not changed."""
    missing = [c for c in RAW_REQUIRED if c not in raw.columns]
    if ck.test(FATAL, "pull_columns", "all", missing, "missing: " + ", ".join(missing)):
        return None
    if ck.test(FATAL, "pull_rows", "all", len(raw) == 0, "no rows pulled"):
        return None
    try:
        df = batch3.prepare(raw)
        df[TSY] = pd.to_numeric(raw[TSY])
    except (ValueError, TypeError, KeyError) as e:
        ck.note(FATAL, "prepare", "all", type(e).__name__)  # class only: a message can carry a raw input
        return None
    ck.ok(FATAL, "prepare", "all")
    ck.test(FATAL, "tsy_values", TSY, df[TSY].notna().sum() == 0, "no non-null value")
    ck.rows.append(("RUN_CHECK", FATAL, f"tsy_values|{TSY}", "n", str(int(df[TSY].notna().sum()))))
    ck.test(FATAL, "term10_out", "TERM", int((df["TERM"] == "10").sum()), "term 10 units in the fitted population")
    ok = batch3.window_flags(df, 90)[3]
    ck.test(FATAL, "window_90_closed_units", "all", int(ok.sum()) == 0, "no unit with a closed 90-day window")
    for pulled, mine in (("LAPSE_90", "W_LAPSE_90"), ("EXCHANGE_90", "W_EXCH_90"), ("CASH_90", "W_CASH_90")):  # batch3's check: closed windows, a null counts as different
        n = int((df[mine][ok] != df[pulled][ok]).sum())
        ck.test(FATAL, "window_90_vs_pulled", pulled, n, f"{n} units differ from the window definition")
        ck.rows.append(("RUN_CHECK", FATAL, f"window_90_vs_pulled|{pulled}", "units_differing", str(n)))
    return df


def feature_checks(df, feats, ck):
    s = feats["support.csv"]
    n = first(s, "CHECK", "units", "", "n")
    ck.test(FATAL, "units_features_vs_frame", "all", n != str(len(df)), f"features saw {n} units, frame has {len(df)}")
    ck.test(FATAL, "units_all_six_rates", "all", first(s, "CHECK", "units_all_six_rates", "", "n") in (None, "0"), "no unit has all six rates")
    for r in s:
        if r[0] == "CHECK" and r[1] == "input_missing":
            ck.note(FATAL, "input_missing", r[2], r[4])
    for fid in bf.EXISTING.values():  # orientation / definition of the six existing gaps against the six rates
        got = {m: first(s, "CHECK", f"identity_{fid}", f"{a}-{b}", m) for (a, b), f2 in bf.EXISTING.items() if f2 == fid for m in ("units_compared", "units_differing", "units_null_mismatch")}
        if ck.test(FATAL, "identity_checked", fid, None in got.values(), "identity rows missing"):
            continue
        for m in ("units_differing", "units_null_mismatch"):
            ck.test(FATAL, f"identity_{m}", fid, got[m] != "0", f"{got[m]} of {got['units_compared']} compared units")
    f = feats["features.csv"]
    for r in f:
        if r[0] == "FEATURE" and r[3] == "status":
            if first(f, "FEATURE", r[1], r[2], "kind") == "raw_rate" and r[4] not in ("ok",) and not r[4].startswith("sparse"):
                ck.note(FATAL, "rate_unusable", r[1], r[4])
            elif r[4] != "ok":
                ck.note(UNSUP, "feature_status", r[1], r[4])
    V, _ = bf.evaluate(df)
    d = b4.derive(df.copy())
    for k in b4.SHARED:  # one definition in two modules: the values must agree, nulls included
        a, b = V[k].to_numpy(float), d[k].to_numpy(float)
        bad = int((((a != b) & ~(pd.isna(a) & pd.isna(b)))).sum())
        ck.test(FATAL, "shared_transform_drift", k, bad, f"{bad} units differ between b4_features and b4_models")


# ---- the models ---------------------------------------------------------------------------------------------------------------------------
FREE_TEXT = ("error", "cohort_se_error")  # fit_e's exception messages (fit_e.clean keeps raw strings); the status row already carries the safe code


def scrub_models(rows):
    """models.csv with fit_e's free-form exception text replaced by "redacted": nothing from an exception message leaves the machine."""
    return [(a, b, c, d, "redacted") if b == "fit" and d in FREE_TEXT else (a, b, c, d, e) for a, b, c, d, e in rows]


def model_checks(t, ck):
    m = t["models.csv"]
    spec, status, notes = {}, {}, {}
    for sec, item, col, metric, v in m:
        if item == "spec":
            spec.setdefault(sec, {})[metric] = v
        elif item == "fit" and col == "":
            if metric == "status":
                status[sec] = v
            elif metric in ("sample_mismatch", "postfit_error", "terms_error", "warnings"):
                notes.setdefault(sec, []).append((metric, v))
    sc = t["scenarios.csv"]
    for name, sp in spec.items():
        st = status.get(name, "missing")
        required = sp.get("role") == "planned" and sp.get("group") != "subgroup"
        bad_cls = CORE if required else UNSUP if sp.get("group") == "subgroup" and sp.get("role") == "planned" else EXPL
        if st != "ok":
            if st.startswith("skipped_"):
                ck.note(UNSUP, "fit_skipped", name, st)
            else:
                ck.note(bad_cls, "fit_status", name, st)
            continue
        if required:
            ck.ok(CORE, "fit_status", name)
        for metric, v in notes.get(name, ()):
            if metric == "warnings":
                ck.note(WARN, "fit_warnings", name, v)
            else:
                ck.note(CORE if required else EXPL, metric, name, v)
        if sp.get("same_sample_group") == "1":
            if ck.test(CORE, "same_sample", name, sp.get("sample_vs_baseline") != "equal" or first(m, name, "fit", "", "n") != sp.get("n_baseline_rows"),
                       f"n {first(m, name, 'fit', '', 'n')} vs baseline {sp.get('n_baseline_rows')}, {sp.get('sample_vs_baseline')}"):
                continue
        if required:
            s = first(t["effects.csv"], "SLOPE", name, "R_alone|ALL", "status")
            ck.test(CORE, "slope_status", name, s not in ("ok", "nonsmooth_see_scenarios"), f"R_alone|ALL status {s}")
        if sp.get("scenarios") == "1":
            gated = first(sc, "SCENARIOS", f"{name}|gate", "", "suppressed_small_cell") == "1"
            has = first(sc, "SCENARIOS", f"{name}|ALL", "baseline", "n") is not None
            if gated:
                ck.note(UNSUP, "scenario_suppressed", name, "small-cell gate")
            elif required:
                ck.test(CORE, "scenario_rows", name, not has, "no scenario rows")
        if sp.get("curves") == "1":
            n_un = sum(1 for r in t["curves.csv"] if r[1] == name and r[3] == "status" and r[4] == "unsupported_extrapolation")
            if n_un:
                ck.note(UNSUP, "curve_unsupported_points", name, f"{n_un} shifts without support")
    ck.test(CORE, "models_present", "E10", "E10" not in spec, "baseline spec missing")
    n_e10 = first(m, "E10", "fit", "", "n")
    n_sup = first(t["diagnostics.csv"], "SUPPORT", "ALL", "", "n")
    ck.test(CORE, "support_n_vs_baseline", "ALL", n_e10 is None or n_sup != n_e10, f"support n {n_sup} vs E10 n {n_e10}")
    for r in t["diagnostics.csv"]:
        if r[0] == "SUPPORT" and r[3] == "weak_support" and r[4] == "1":
            ck.note(WARN, "weak_support", r[1], first(t["diagnostics.csv"], "SUPPORT", r[1], "", "weak_reason") or "")


def contract_check(tables, ck):
    bad = [k for k, rows in tables.items() if not all(isinstance(r, tuple) and len(r) == 5 and all(isinstance(c, str) for c in r) and r[0] for r in rows)]
    bad += [k for k, rows in tables.items() if any(r[3].lower() in ("min", "max", "minimum", "maximum") for r in rows)]
    ck.test(FATAL, "table_contract", "all", bad, "tables: " + ", ".join(bad))


# ---- run ----------------------------------------------------------------------------------------------------------------------------------
def manifest(ck, n_pulled, n_units, t10, synthetic, het_min):
    ex = [("run", "status", ck.status), ("run", "synthetic", int(synthetic)), ("run", "version", VERSION), ("run", "models_version", b4.VERSION), ("run", "het_min", het_min),
          ("run", "units", n_units), ("run", "term10_units", t10[0]), ("input", "version", INPUT_VERSION), ("run", "av_round_unit", batch3.AV_UNIT)]
    ex += [("run", f"n_{c}", ck.n[c]) for c in CLASSES]
    return fit_e.manifest_rows(n_pulled) + [("MANIFEST", a, "", b, str(c)) for a, b, c in ex] + ck.rows


def write(path, tables):
    """Complete zip or nothing: a temporary name, renamed when finished; an existing file is an error."""
    if os.path.exists(path):
        raise FileExistsError(f"{os.path.abspath(path)} already exists; it is not overwritten (wait a minute or move it)")
    part = path + ".part"
    try:
        fit_e.write_zip(part, tables)
        os.replace(part, path)
    finally:
        if os.path.exists(part):
            os.remove(part)
    return os.path.abspath(path)


def run(raw, t10, out_dir=OUT_DIR, synthetic=False, het_min=batch3.HET_MIN, log=print):
    """Everything after the pull: raw = SQL_DATA's frame, t10 = (n, lapse count) of term 10. Returns (absolute zip path, status). A fatal data problem writes a
    zip with manifest.csv only, named ..._FATAL.zip; an incomplete run is complete but named ..._INCOMPLETE.zip."""
    ck, tables = Checks(), {}
    df = prepare(raw, ck)
    if df is not None:
        try:
            log("features ...")
            feats = bf.build(df)
            feature_checks(df, feats, ck)
            tables.update(feats)
        except Exception as e:  # a crash is a finding, never silence
            ck.note(FATAL, "build_error", "b4_features", type(e).__name__)
    if df is not None and not ck.n[FATAL]:
        try:
            log("models ...")
            tables.update(b4.build(df, het_min=het_min, log=log))
            tables["models.csv"] = scrub_models(tables["models.csv"])
            model_checks(tables, ck)
        except Exception as e:
            ck.note(FATAL, "build_error", "b4_models", type(e).__name__)
    if not ck.n[FATAL]:
        tables["support.csv"] = tables["support.csv"] + fit_e.term10_rows(*t10)
        contract_check(tables, ck)
    n_units = len(df) if df is not None else 0
    tag = "_synthetic" if synthetic else ""
    stamp = time.strftime("%Y%m%d_%H%M")
    if ck.n[FATAL]:
        tables, suffix = {}, "_FATAL"
    else:
        suffix = "_INCOMPLETE" if ck.n[CORE] else ""
    tables["manifest.csv"] = manifest(ck, len(raw), n_units, t10, synthetic, het_min)
    path = write(os.path.join(out_dir, f"batch4{tag}_{stamp}{suffix}.zip"), tables)
    for line in ck.lines + [f"  {c}: {ck.n[c]} (named in manifest.csv)" for c in (UNSUP, WARN, EXPL) if ck.n[c]]:
        log(line)
    return path, ck.status


def pull():
    from run_sql import login  # the one place that knows the credentials
    with login() as conn:
        cur = conn.cursor()
        cur.execute(SQL_DATA)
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
    print(f"STATUS {status.upper()}: see the RUN_CHECK rows in manifest.csv. " + ("Upload this one file anyway; the failures are named in it."
          if status == "incomplete" else "Nothing was fitted; upload the file or describe the lines above."))
    return 1


if __name__ == "__main__":
    sys.exit(main())
