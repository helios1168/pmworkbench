"""
test_batch5.py -- `tools/batch5.py` end to end on a made-up frame with the exact column list, no database and no f5_inputs.

Checked: the five-member zip and its layout, the split / gap / maturity rules, train-only pooling and levels (changing test rows changes no fitted number), unseen levels and
missing data counted and unscored, F1 nested in F2 with the gap identity and the Wald test against statsmodels, term references, rank AUC with ties, small-cell
and dollar-rounding gates, as-of leaks and failed fits (never a silent partial zip, no exception text), and nothing row-level or cohort-like in any member.
Run: `uv run --no-project --python <venv python> --with duckdb --with statsmodels --with scipy python tests/run_all.py -k test_batch5`
Fixture (a deterministic synthetic zip, nothing real): `... python tests/test_batch5.py --export <directory outside the repo>`.
"""
from __future__ import annotations

import os
import sys
import tempfile
import time

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "tools"))
sys.path.insert(0, HERE)
import batch3  # noqa: E402
import batch5  # noqa: E402
import fit_e  # noqa: E402
import test_batch3 as tb3  # noqa: E402

T10 = (1234, 123)  # made-up term-10 count and lapses
_cache = {}


def synth(seed=5, per_month=70, av_scale=1.0):
    """One row per made-up policy, OOS 2022-01 .. 2026-05, every column of batch5.COLS. The decision date is the pricing cutoff (14th of the month before the OOS month);
    snapshots, Treasury, matched-issue effective dates (in the cutoff month) and process dates (by the cutoff) are consistent by construction.
    av_scale multiplies only the evaluation-only opening value (chart QA: dollar cells that survive the $10M rounding)."""
    rng = np.random.default_rng(seed)
    months = pd.period_range("2022-01", "2026-05", freq="M")
    oos = pd.to_datetime([m.start_time + pd.Timedelta(days=int(k)) for m in months for k in rng.integers(0, 27, per_month)])
    n = len(oos)
    cutoff = (oos.to_period("M") - 1).to_timestamp() + pd.Timedelta(days=13)
    term = rng.choice([3, 5, 7], n, p=[.3, .5, .2])
    t1 = rng.uniform(3, 5, n)
    tk = t1 + rng.uniform(-.3, .8, n)
    nb = tk + rng.normal(0, .4, n)
    rg = rng.normal(0, .5, n)
    ig = rng.uniform(2, 4, n)
    av = np.exp(rng.normal(11, 1, n))
    lin = -1.2 + .5 * rg + .6 * (nb - tk) + .3 * (tk - t1) - .1 * ig + .1 * (term == 3)
    y = (rng.random(n) < 1 / (1 + np.exp(-lin))).astype(int)
    match = rng.choice([0, 1, 2], n, p=[.06, .8, .14])
    issue = cutoff - pd.to_timedelta(rng.integers(0, 14, n), unit="D")  # day 1 .. 14 of the cutoff month
    proc = pd.DatetimeIndex(np.minimum((issue + pd.to_timedelta(rng.integers(0, 3, n), unit="D")).values, cutoff.values))  # processed by the cutoff
    f = pd.DataFrame({
        "POLICY_OUT_OF_SURRENDER_DATE": oos, "DECISION_DATE": cutoff, "TRANSACTION_FEED_DATE": oos + pd.Timedelta(days=100),
        "LAPSE_90": y, "SURRENDER_CHARGE_PERIOD": term, "POLICY_RENEWAL_CREDITING_RATE": t1 + rg, "IG_EFF": ig,
        "CMP_SHORT_NAME": rng.choice(["CA", "CB"], n), "Q_NQ_IND": rng.choice(["Q", "N"], n, p=[.3, .7]), "INITIAL_ROW_NULL_CODE": rng.choice([0, 1], n, p=[.9, .1]),
        "DIST_CH": rng.choice(["C1", "C2", "C3", None], n, p=[.5, .3, .19, .01]), "PROD_DESC_SHORT": rng.choice(["P1", "P2", "P3", "RARE"], n, p=[.45, .35, .19, .01]),
        "AGEBAND": rng.choice(["3_65_to_69", "4_70_to_74", "5_75_to_79", "missing"], n), "COHORT": rng.choice(["COH_A", "COH_B"], n),
        "AV_ASOF": av, "AV_DATE": cutoff - pd.to_timedelta(rng.integers(0, 30, n), unit="D"), "OUT_OF_SURRENDER_ACCOUNT_VALUE": av * 1.01 * av_scale,
        "T1": t1, "TK": tk, "TSY_DATE": cutoff - pd.to_timedelta(rng.integers(0, 3, n), unit="D"), "NB": np.where(match > 0, nb, np.nan), "MATCH_LEVEL": match,
        "N_ISSUE": np.where(match > 0, rng.integers(1, 9, n), 0), "LAST_ISSUE_DATE": issue, "LAST_PROCESS_DATE": proc})
    f.loc[match == 0, ["LAST_ISSUE_DATE", "LAST_PROCESS_DATE"]] = pd.NaT
    return f[batch5.COLS]


def read_zip(path):
    """{member: body rows}: every member starts with fit_e.LAYOUT, which is checked and dropped."""
    z = tb3.read_zip(path)
    assert all(rows[0] == fit_e.LAYOUT for rows in z.values())
    return {k: rows[1:] for k, rows in z.items()}


def run_to(raw, tmp, **kw):
    log = []
    path, status = batch5.run(raw, T10, out_dir=tmp, log=log.append, **kw)
    return path, status, read_zip(path), log


def ok_run():
    if "ok" not in _cache:
        with tempfile.TemporaryDirectory() as tmp:
            path, status, z, _ = run_to(synth(), tmp, synthetic=True)
            _cache["ok"] = (os.path.basename(path), status, z)
    return _cache["ok"]


def get(z, f, section, item, col, metric):
    return tb3.val(z[f], section, item, col, metric)


def test_zip_shape_and_manifest():
    name, status, z = ok_run()
    assert status == "ok" and name.startswith("batch5_synthetic_") and not name.endswith(("_FATAL.zip", "_INCOMPLETE.zip"))
    assert list(z) == list(batch5.FILES)
    assert all(rows or f != "manifest.csv" for f, rows in z.items())
    assert get(z, "manifest.csv", "MANIFEST", "run", "", "status") == "ok" and get(z, "manifest.csv", "MANIFEST", "run", "", "synthetic") == "1"
    assert get(z, "manifest.csv", "MANIFEST", "run", "", "version") == "batch5 v1"
    for rows in z.values():
        assert all(len(r) == 5 for r in rows)
    with tempfile.TemporaryDirectory() as tmp:
        zz = run_to(synth(), tmp)[2]  # a real (non synthetic) name and flag
        assert get(zz, "manifest.csv", "MANIFEST", "run", "", "synthetic") == "0"


def test_scores_for_every_split_and_model():
    _, _, z = ok_run()
    m = z["metrics.csv"]
    for s in ("TRAIN", "TEST"):
        for mod in batch5.MODELS:
            for k in ("n", "actual_rate", "predicted_rate", "auc", "brier", "log_loss", "actual_av", "predicted_av"):
                v = float(get(z, "metrics.csv", s, mod, "", k))
                assert np.isfinite(v)
            assert 0 <= float(get(z, "metrics.csv", s, mod, "", "auc")) <= 1
            assert int(get(z, "metrics.csv", s, mod, "", "actual_av")) % batch3.AV_UNIT == 0 and int(get(z, "metrics.csv", s, mod, "", "predicted_av")) % batch3.AV_UNIT == 0
        assert len({get(z, "metrics.csv", s, mod, "", "n") for mod in batch5.MODELS}) == 1  # identical rows
    assert ("FIT", "F2", "", "status", "ok") in [tuple(r) for r in m] and get(z, "metrics.csv", "TERM10", "population", "SURRENDER_CHARGE_PERIOD", "n") == "1234"
    assert float(get(z, "metrics.csv", "FIT", "F1", "", "pseudo_r2_mcfadden")) > 0
    assert get(z, "coefficients.csv", "WALD", "F2", "NB_TK=YC", "df") == "1"
    assert {r[0] for r in z["coefficients.csv"]} == {"F1", "F2", "WALD"}
    assert any(r[1] == "NB_T1" for r in z["coefficients.csv"] if r[0] == "F1") and not any(r[1] in ("NB_TK", "YC") for r in z["coefficients.csv"] if r[0] == "F1")
    assert not any(r[1] == "NB_T1" for r in z["coefficients.csv"] if r[0] == "F2")


def test_split_gap_and_maturity():
    _, _, z = ok_run()
    assert {(r[0], r[2][:7] <= "2025-09") for r in z["monthly.csv"] if r[0] in ("TRAIN", "TEST")} == {("TRAIN", True), ("TEST", False)}
    months = {r[2] for r in z["monthly.csv"]}
    assert not months & {"2025-10", "2025-11", "2025-12", "2026-01"} and "2025-09" in months and "2026-02" in months and max(months) == "2026-05"
    f = synth()
    gap = int(((f["POLICY_OUT_OF_SURRENDER_DATE"] > "2025-09-30") & (f["POLICY_OUT_OF_SURRENDER_DATE"] < "2026-02-01")).sum())
    assert int(get(z, "metrics.csv", "COVERAGE", "GAP", "", "rows")) == gap and gap > 0
    # immature outcomes are dropped from the scored rows and counted
    f.loc[f["POLICY_OUT_OF_SURRENDER_DATE"] >= "2026-05-01", "TRANSACTION_FEED_DATE"] = f["POLICY_OUT_OF_SURRENDER_DATE"] + pd.Timedelta(days=89)
    with tempfile.TemporaryDirectory() as tmp:
        zz = run_to(f, tmp)[2]
    n_imm = int((f["POLICY_OUT_OF_SURRENDER_DATE"] >= "2026-05-01").sum())
    assert int(get(zz, "metrics.csv", "COVERAGE", "TEST", "", "immature")) == n_imm and "2026-05" not in {r[2] for r in zz["monthly.csv"]}


def test_nothing_from_test_enters_fit():
    """Altering every test outcome, adding an unseen company, channel and product to the test rows, changes no coefficient, no TRAIN metric, no reference."""
    f = synth()
    test = f["POLICY_OUT_OF_SURRENDER_DATE"] >= "2026-02-01"
    g = f.copy()
    g.loc[test, "LAPSE_90"] = 1 - g.loc[test, "LAPSE_90"]
    g.loc[test, "CMP_SHORT_NAME"] = "CZ"
    g.loc[test, "DIST_CH"] = "NEWCH"
    g.loc[test, "PROD_DESC_SHORT"] = "NEWPROD"
    with tempfile.TemporaryDirectory() as t1, tempfile.TemporaryDirectory() as t2:
        a, b = run_to(f, t1)[2], run_to(g, t2)[2]
    assert a["coefficients.csv"] == b["coefficients.csv"]
    assert [r for r in a["metrics.csv"] if r[0] in ("TRAIN", "FIT", "FORMULA", "REFERENCE")] == [r for r in b["metrics.csv"] if r[0] in ("TRAIN", "FIT", "FORMULA", "REFERENCE")]
    assert [r for r in a["monthly.csv"] if r[0] == "TRAIN"] == [r for r in b["monthly.csv"] if r[0] == "TRAIN"]
    assert int(get(b, "metrics.csv", "COVERAGE", "TEST", "", "scored")) == 0  # an unseen company is unsupported: unscored, counted, never encoded
    assert int(get(b, "metrics.csv", "COVERAGE", "TEST", "", "unsupported_level")) > 0 and int(get(b, "metrics.csv", "COVERAGE", "TEST", "", "unseen_product")) > 0
    assert get(b, "manifest.csv", "MANIFEST", "run", "", "status") == "incomplete"  # no scored test rows: never a silent partial success


def test_pooling_unseen_channel_and_product_use_other():
    f = synth()
    test = f["POLICY_OUT_OF_SURRENDER_DATE"] >= "2026-02-01"
    f.loc[test & (f.index % 7 == 0), "DIST_CH"] = "NEWCH"
    f.loc[test & (f.index % 5 == 0), "PROD_DESC_SHORT"] = "NEWPROD"
    with tempfile.TemporaryDirectory() as tmp:
        path, status, z, _ = run_to(f, tmp)
    assert status == "ok" and int(get(z, "metrics.csv", "COVERAGE", "TEST", "", "unseen_channel")) > 0 and int(get(z, "metrics.csv", "COVERAGE", "TEST", "", "unseen_product")) > 0
    assert not any("NEWPROD" in r[1] or "NEWCH" in r[1] for r in z["coefficients.csv"])  # a level never seen in train has no term


def test_missing_data_is_counted_not_filled():
    f = synth()
    f.loc[f.index % 11 == 0, "AV_ASOF"] = np.nan
    f.loc[f.index % 13 == 0, "T1"] = np.nan
    with tempfile.TemporaryDirectory() as tmp:
        status, z = run_to(f, tmp)[1:3]
    assert status == "ok"
    tr = f[f["POLICY_OUT_OF_SURRENDER_DATE"] <= "2025-09-30"]
    assert int(get(z, "metrics.csv", "COVERAGE", "TRAIN", "", "missing_AV_ASOF")) == int(tr["AV_ASOF"].isna().sum())
    assert int(get(z, "metrics.csv", "COVERAGE", "TRAIN", "", "missing_T1")) == int(tr["T1"].isna().sum())
    assert int(get(z, "metrics.csv", "COVERAGE", "TRAIN", "", "unmatched")) == int((tr["MATCH_LEVEL"] == 0).sum())
    cc = (tr["AV_ASOF"].notna() & tr["T1"].notna() & tr["NB"].notna())
    assert int(get(z, "metrics.csv", "COVERAGE", "TRAIN", "", "scored")) == int(cc.sum()) == int(get(z, "metrics.csv", "FIT", "F1", "", "n")) == int(get(z, "metrics.csv", "FIT", "F2", "", "n"))


def test_f1_nested_in_f2_and_wald_matches_statsmodels():
    f = synth()
    d = batch5.prepare(f, batch5.Checks())
    assert np.allclose(d["NB_T1"].dropna(), (d["NB_TK"] + d["YC"]).dropna(), atol=1e-12)
    d["OUTCOME_OK"], d["COMPLETE"] = d["MATURE"] & d["LAPSE_90"].isin([0, 1]), d[batch5.NEEDED].notna().all(axis=1)
    idx = (d["SPLIT"] == "TRAIN") & d["OUTCOME_OK"] & d["COMPLETE"]
    d = batch5.pool(d, idx)
    sch = batch5.schema(d[idx])
    tr = d[idx]
    f1, f2 = (batch5.fit_model(tr, batch5.BASE_LIN + e, sch) for e in (["NB_T1"], ["NB_TK", "YC"]))
    assert f2["res"].llf >= f1["res"].llf - 1e-8 and abs(f1["res"].llf - f2["res"].llf) > 1e-9  # nested, and the extra term is a real one
    for m in (f1, f2):  # the continuous log account value is a fitted coefficient row, next to the AVBAND dummies
        assert "LOG_AV" in m["names"] and "LOG_AV" not in m["absorbed"] and any(k.startswith("AVBAND=") for k in m["names"])
    est, se, stat, p = batch5.wald_equal(f2, "NB_TK", "YC")
    c = np.zeros((1, len(f2["b"])))
    c[0, f2["names"].index("NB_TK")], c[0, f2["names"].index("YC")] = 1, -1
    w = f2["res"].wald_test(c, use_f=False, scalar=True)
    assert np.isclose(stat, float(w.statistic)) and np.isclose(p, float(w.pvalue)) and np.isclose(est, (c @ f2["b"])[0])
    # restricting F2 to equal coefficients is F1: same log likelihood on the same rows
    assert np.isclose(f1["res"].llf, batch5.fit_model(tr.assign(NB_T1=tr["NB_T1"]), batch5.BASE_LIN + ["NB_T1"], sch)["res"].llf)
    # clustering is by OOS month on the training rows: G clusters, the covariance differs from the plain one
    assert f1["clusters"] == tr["MONTH"].nunique() and not np.allclose(f1["cov"], np.asarray(f1["res"].model.fit(maxiter=100).cov_params()))


def test_redundant_rate_term_is_a_failure():
    f = synth()
    f["TK"] = f["T1"]  # YC = 0 everywhere: F2's YC is absorbed (a rate term), F1 fine
    with tempfile.TemporaryDirectory() as tmp:
        path, status, z, _ = run_to(f, tmp)
    assert status == "incomplete" and path.endswith("_INCOMPLETE.zip") and get(z, "metrics.csv", "FIT", "F2", "", "status") == "rate_absorbed"
    assert not any(r[0] in ("TRAIN", "TEST") and r[1] == "F2" for r in z["metrics.csv"]) and any(r[0] == "TRAIN" and r[1] == "F1" for r in z["metrics.csv"])


def test_term_references():
    _, _, z = ok_run()
    f = synth()
    tr = f[f["POLICY_OUT_OF_SURRENDER_DATE"] <= "2025-09-30"]
    cc = tr[tr["NB"].notna()]
    assert abs(float(get(z, "metrics.csv", "TRAIN", "TERM_BASE", "", "predicted_rate")) - cc["LAPSE_90"].mean()) < 1e-4  # a by-term mean has the overall mean
    rate = {t: g["LAPSE_90"].mean() for t, g in cc.groupby("SURRENDER_CHARGE_PERIOD")}
    assert all(abs(float(get(z, "metrics.csv", "REFERENCE", "TERM_BASE", str(t), "train_rate")) - r) < 1e-4 for t, r in rate.items())
    assert all(get(z, "metrics.csv", "REFERENCE", "TERM_4Q", str(t), "fallback_to_term_base") == "0" for t in rate)
    # a term with too few rows in the last four quarters falls back, and says so
    g = f.copy()
    g.loc[(g["SURRENDER_CHARGE_PERIOD"] == 7) & (g["POLICY_OUT_OF_SURRENDER_DATE"] >= "2024-10-01") & (g["POLICY_OUT_OF_SURRENDER_DATE"] <= "2025-09-30"), "SURRENDER_CHARGE_PERIOD"] = 5
    with tempfile.TemporaryDirectory() as tmp:
        zz = run_to(g, tmp)[2]
    assert get(zz, "metrics.csv", "REFERENCE", "TERM_4Q", "7", "fallback_to_term_base") == "1"
    assert get(zz, "metrics.csv", "REFERENCE", "TERM_4Q", "5", "fallback_to_term_base") == "0"


def test_auc_ties_and_cells():
    y = np.array([1, 0, 1, 0, 0, 1.0])
    assert batch5.auc(np.array([1, 0.]), np.array([.5, .5])) == .5 and batch5.auc(np.array([1, 1.]), np.array([.3, .4])) is None
    assert batch5.auc(np.array([1, 0, 1, 0.]), np.array([.9, .1, .8, .2])) == 1.0 and batch5.auc(np.array([0, 1, 0, 1.]), np.array([.9, .1, .8, .2])) == 0.0
    assert abs(batch5.auc(y, np.array([.9, .1, .5, .5, .2, .3])) - 7.5 / 9) < 1e-12  # 9 pairs: .9 beats all 3; .5 beats .1 and .2, ties .5; .3 beats .1 and .2
    # cells: nothing for zero rows, n only under MIN_N, no AV sum under 10 lapsers, dollars rounded to 10M
    assert batch5.cell(np.array([]), np.array([]), np.array([])) == {}
    assert batch5.cell(np.zeros(9), np.full(9, .1), np.full(9, 1e6)) == {"n": "9"}
    rng = np.random.default_rng(1)
    yy, pp, aa = (rng.random(40) < .5).astype(float), rng.random(40), np.full(40, 3e6)
    c = batch5.cell(yy, pp, aa)
    assert int(c["actual_av"]) % batch3.AV_UNIT == 0 and int(c["predicted_av"]) % batch3.AV_UNIT == 0
    c0 = batch5.cell(np.zeros(40), pp, aa)
    assert "actual_av" not in c0 and "predicted_av" in c0 and "auc" not in c0  # zero lapsers: no zero-denominator metric, no one-class AUC
    c5 = batch5.cell((np.arange(40) < 5).astype(float), pp, aa)
    assert "actual_av" not in c5 and "predicted_av" in c5  # under ten lapsers: actual lapsed AV suppressed
    assert "predicted_av" not in batch5.cell(yy, pp, np.where(np.arange(40) < 35, np.nan, 1e6))  # under ten records with an opening AV


def test_small_cells_return_n_only():
    f = synth(per_month=70)
    keep = ~((f["POLICY_OUT_OF_SURRENDER_DATE"] >= "2026-03-01") & (f["POLICY_OUT_OF_SURRENDER_DATE"] < "2026-04-01") & (f.index % 70 >= 6))  # six rows in 2026-03
    with tempfile.TemporaryDirectory() as tmp:
        z = run_to(f[keep], tmp)[2]
    got = [r for r in z["monthly.csv"] if r[0] == "TEST" and r[1] == "F1" and r[2] == "2026-03"]
    assert 0 < len(got) and all(r[3] == "n" for r in got) and int(got[0][4]) < 10
    n_of = {tuple(r[:3]): int(r[4]) for r in z["calibration.csv"] if r[3] == "n"}
    assert all(r[3] == "n" for r in z["calibration.csv"] if n_of[tuple(r[:3])] < 10)
    assert {r[3] for r in z["monthly.csv"]} <= {"n", "actual_rate", "predicted_rate", "actual_av", "predicted_av"}
    assert {r[3] for r in z["calibration.csv"]} <= {"n", "actual_rate", "predicted_rate"} and {r[2] for r in z["calibration.csv"]} <= {str(k) for k in range(10)}


def test_calibration_deciles_partition_scored_rows():
    _, _, z = ok_run()
    for s in ("TRAIN", "TEST"):
        for m in ("F1", "TERM_BASE"):
            tot = int(get(z, "metrics.csv", s, m, "", "n"))
            parts = [int(r[4]) for r in z["calibration.csv"] if r[:2] == [s, m] and r[3] == "n"]
            assert sum(parts) == tot
    mon = [int(r[4]) for r in z["monthly.csv"] if r[:2] == ["TEST", "F2"] and r[3] == "n"]
    assert sum(mon) == int(get(z, "metrics.csv", "TEST", "F2", "", "n"))


def test_asof_leak_missing_column_and_key_are_fatal():
    f = synth()
    for col in ("AV_DATE", "TSY_DATE", "LAST_ISSUE_DATE", "LAST_PROCESS_DATE"):
        g = f.copy()
        g.loc[g["NB"].notna() & (g.index % 50 == 0), col] = g["POLICY_OUT_OF_SURRENDER_DATE"]  # after the cutoff of its month
        with tempfile.TemporaryDirectory() as tmp:
            path, status, z, log = run_to(g, tmp)
        assert status == "fatal" and path.endswith("_FATAL.zip") and list(z) == list(batch5.FILES) and not z["metrics.csv"] and any("asof_leak" in x for x in log)
    for bad in (f.drop(columns=["NB"]), f.assign(POLICY_NUM="K1"), f.iloc[:0]):
        with tempfile.TemporaryDirectory() as tmp:
            path, status, z, _ = run_to(bad, tmp)
        assert status == "fatal" and not z["metrics.csv"] and "K1" not in str(z)
    g = f.assign(MATCH_LEVEL=f["MATCH_LEVEL"].where(f.index % 99 != 0, 0))  # level 0 with a rate: disagree
    with tempfile.TemporaryDirectory() as tmp:
        assert run_to(g, tmp)[1] == "fatal"


def test_cutoff_is_the_14th_of_the_previous_month_across_years():
    f = synth().iloc[:3].copy()
    f["POLICY_OUT_OF_SURRENDER_DATE"] = pd.to_datetime(["2026-01-01", "2026-01-31", "2026-03-15"])
    f["TRANSACTION_FEED_DATE"] = f["POLICY_OUT_OF_SURRENDER_DATE"] + pd.Timedelta(days=100)
    cut = pd.to_datetime(["2025-12-14", "2025-12-14", "2026-02-14"])
    g = f.assign(DECISION_DATE=cut, AV_DATE=cut, TSY_DATE=cut, MATCH_LEVEL=1, NB=4.0, N_ISSUE=1, LAST_ISSUE_DATE=cut - pd.Timedelta(days=1), LAST_PROCESS_DATE=cut)

    def fatal(frame):
        ck = batch5.Checks()
        d = batch5.prepare(frame, ck)
        return ck.n[batch5.FATAL], d, ck

    n, d, ck = fatal(g)
    assert d["CUTOFF"].dt.strftime("%Y-%m-%d").tolist() == ["2025-12-14", "2025-12-14", "2026-02-14"]
    assert n == 0 and not ck.n[batch5.CORE]  # on the cutoff day is allowed; no warnings are raised for the decision date
    assert fatal(g.assign(AV_DATE=pd.to_datetime(["2025-12-15", "2025-12-14", "2026-02-14"])))[0] == 1  # the next day is not
    # the decision date is the cutoff: a day later, a day earlier, the OOS date, or null is fatal, one row each
    for bad in (cut + pd.Timedelta(days=1), cut - pd.Timedelta(days=1), f["POLICY_OUT_OF_SURRENDER_DATE"], pd.to_datetime([None, "2025-12-14", "2026-02-14"])):
        n, _, ck = fatal(g.assign(DECISION_DATE=bad))
        assert n == 1 and any("decision_is_cutoff" in x for x in ck.lines)
    # a matched issue effective before the cutoff month; a value without its timestamp
    n, _, ck = fatal(g.assign(LAST_ISSUE_DATE=pd.to_datetime(["2025-11-30", "2025-12-01", "2026-02-01"])))
    assert n == 1 and any("issue_month" in x for x in ck.lines)  # the 1st of the cutoff month is in it
    for col in ("AV_DATE", "TSY_DATE", "LAST_ISSUE_DATE", "LAST_PROCESS_DATE"):
        n, _, ck = fatal(g.assign(**{col: pd.to_datetime([None, g[col].iloc[1], g[col].iloc[2]])}))
        assert n >= 1 and any("missing_timestamp" in x for x in ck.lines), col  # TSY_DATE serves both T1 and TK
    # a cutoff change: the same OOS dates one month later move the cutoff, and the old decision date is then fatal
    h = g.assign(POLICY_OUT_OF_SURRENDER_DATE=f["POLICY_OUT_OF_SURRENDER_DATE"] + pd.DateOffset(months=1))
    assert fatal(h)[0] >= 1


def test_failed_fit_is_incomplete_and_leaks_no_text():
    f = synth()
    f.loc[f["POLICY_OUT_OF_SURRENDER_DATE"] <= "2025-09-30", "LAPSE_90"] = 0  # one class in train
    with tempfile.TemporaryDirectory() as tmp:
        path, status, z, _ = run_to(f, tmp)
    assert status == "incomplete" and path.endswith("_INCOMPLETE.zip") and list(z) == list(batch5.FILES)
    assert get(z, "metrics.csv", "FIT", "F1", "", "status") == "single_class"
    assert not any(r[0] in ("TRAIN", "TEST") and r[1] in ("F1", "F2") for r in z["metrics.csv"])  # no scores for a failed fit; the references are still there
    assert any(r[0] == "TEST" and r[1] == "TERM_BASE" for r in z["metrics.csv"])
    # a crash inside the analysis is a class-only fatal finding
    import unittest.mock as mock
    with tempfile.TemporaryDirectory() as tmp, mock.patch.object(batch5, "schema", side_effect=ValueError("SECRET-123")):
        path, status, z, log = run_to(synth(), tmp)
    assert status == "fatal" and "SECRET-123" not in str(z) and not any("SECRET" in x for x in log) and get(z, "manifest.csv", "RUN_CHECK", "fatal_data", "analysis_error|batch5", "result") == "fail"


def test_no_row_level_or_cohort_text_and_no_overwrite():
    name, _, z = ok_run()
    text = str({k: v for k, v in z.items() if k != "manifest.csv"})
    assert "COH_A" not in text and "COHORT" not in text and "POLICY_NUM" not in text and not any(len(r[2]) > 7 and r[2][:2] == "20" for v in z.values() for r in v)  # months only
    assert not any(r[3].lower() in ("min", "max") for rows in z.values() for r in rows)
    with tempfile.TemporaryDirectory() as tmp:
        raw = synth()
        a = run_to(raw, tmp)[0]
        if os.path.basename(a)[7:20] == time.strftime("%Y%m%d_%H%M"):  # a second run in the same minute is refused, never overwritten
            try:
                batch5.run(raw, T10, out_dir=tmp, log=lambda s: None)
            except FileExistsError:
                pass
            else:
                raise AssertionError("overwrote an existing zip")
    assert fit_e.LAYOUT == ["SECTION", "ITEM", "COLUMN_NAME", "METRIC", "VALUE"]


def test_run_is_deterministic():
    f = synth()
    with tempfile.TemporaryDirectory() as t1, tempfile.TemporaryDirectory() as t2:
        a, b = run_to(f, t1)[2], run_to(f, t2)[2]
    for k in batch5.FILES[1:]:
        assert a[k] == b[k]


def export(out_dir):
    """The deterministic synthetic frame through the production runner (no database, no f5_inputs): one zip, MANIFEST,run,,synthetic,1.
    Opening values are scaled so that the $10M-rounded dollar cells are nonzero."""
    out_dir = os.path.abspath(out_dir)
    root = os.path.abspath(os.path.join(HERE, ".."))
    if os.path.commonpath([out_dir, root]) == root:
        raise SystemExit(f"--export needs a directory outside the repository, not {out_dir}")
    path, status = batch5.run(synth(av_scale=100.0), T10, out_dir=out_dir, synthetic=True)
    print(path)
    print("status:", status)
    return 0 if status == "ok" else 1


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--export":
        sys.exit(export(sys.argv[2]))
    raise SystemExit("usage: python tests/test_batch5.py --export <directory outside the repo>   (tests: tests/run_all.py -k test_batch5)")
