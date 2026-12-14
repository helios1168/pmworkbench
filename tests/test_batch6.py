"""
test_batch6.py -- `tools/batch6.py` end to end on test_batch5's made-up frame, no database.

Checked: shared rows with batch5's F1, expanded eligibility (rows without NB / TK), nothing from the gap or test rows in fits or the offset, the offset identity and its
degenerate failures, fit controls (a failed fit is incomplete, no exception text), per-population term references, and a valid, aggregate-only zip.
Run: `uv run --no-project --python <venv python> --with duckdb --with statsmodels --with scipy python tests/run_all.py -k test_batch6`
"""
from __future__ import annotations

import os
import sys
import tempfile

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "tools"))
sys.path.insert(0, HERE)
import batch4  # noqa: E402
import batch5  # noqa: E402
import batch6  # noqa: E402
import test_batch5 as tb5  # noqa: E402
from batch5 import FitError  # noqa: E402

_cache = {}


def run_to(raw, tmp, **kw):
    log = []
    path, status = batch6.run(raw, out_dir=tmp, log=log.append, **kw)
    return path, status, tb5.read_zip(path), log


def ok_run():
    if "ok" not in _cache:
        with tempfile.TemporaryDirectory() as tmp:
            path, status, z, _ = run_to(tb5.synth(), tmp, synthetic=True)
            _cache["ok"] = (os.path.basename(path), status, z)
    return _cache["ok"]


def get(z, section, item, col, metric):
    return tb5.get(z, "metrics.csv", section, item, col, metric)


def test_zip_shape_and_models():
    name, status, z = ok_run()
    assert status == "ok" and name.startswith("batch6_synthetic_") and name.endswith(".zip") and "_INCOMPLETE" not in name
    assert list(z) == list(batch6.FILES)
    assert tb5.get(z, "manifest.csv", "MANIFEST", "run", "", "version") == batch6.VERSION and tb5.get(z, "manifest.csv", "MANIFEST", "run", "", "status") == "ok"
    for s in ("TRAIN", "TEST"):
        for m in ("F1", "F1_NO_TREND", "F1_NO_NB", "F1_CAL", "NNM", "TERM_BASE", "TERM_4Q"):
            assert int(get(z, s, f"MATCHED_{m}", "", "n")) > 0, (s, m)
        for m in ("NNM", "TERM_BASE", "TERM_4Q"):
            assert int(get(z, s, f"EXPANDED_{m}", "", "n")) > 0, (s, m)
        assert not any(r[0] == s and r[1] in ("EXPANDED_F1", "EXPANDED_F1_CAL") for r in z["metrics.csv"])
    terms = {r[1]: r[4] for r in z["metrics.csv"] if r[0] == "FORMULA"}
    assert "TREND" in terms["MATCHED_F1"] and "NB_T1" in terms["MATCHED_F1"] and "LOG_AV" in terms["MATCHED_F1"]
    assert "TREND" not in terms["MATCHED_F1_NO_TREND"] and "NB_T1" in terms["MATCHED_F1_NO_TREND"]
    assert "TREND" in terms["MATCHED_F1_NO_NB"] and "NB_T1" not in terms["MATCHED_F1_NO_NB"]
    assert all(k not in terms["EXPANDED_NNM"] for k in ("TREND", "NB_T1", "NB_TK", "YC")) and "LOG_AV" in terms["EXPANDED_NNM"]


def test_matched_reproduces_batch5_f1():
    """The matched sample and F1 are batch5's: same counts, same fit, same scores."""
    _, _, z = ok_run()
    with tempfile.TemporaryDirectory() as tmp:
        _, _, z5, _ = tb5.run_to(tb5.synth(), tmp)
    for s in ("TRAIN", "TEST"):
        for k in ("n", "actual_rate", "predicted_rate", "auc", "brier", "log_loss"):
            assert get(z, s, "MATCHED_F1", "", k) == tb5.get(z5, "metrics.csv", s, "F1", "", k), (s, k)
    for k in ("n", "events", "log_likelihood", "aic"):
        assert get(z, "FIT", "MATCHED_F1", "", k) == tb5.get(z5, "metrics.csv", "FIT", "F1", "", k)
    for s in ("TRAIN", "TEST"):
        assert get(z, "COVERAGE_MATCHED", s, "", "scored") == tb5.get(z5, "metrics.csv", "COVERAGE", s, "", "scored")
    # the corrected and uncorrected F1 score the identical records
    for s in ("TRAIN", "TEST"):
        assert get(z, s, "MATCHED_F1_CAL", "", "n") == get(z, s, "MATCHED_F1", "", "n")
        assert get(z, s, "MATCHED_F1_CAL", "", "auc") == get(z, s, "MATCHED_F1", "", "auc")  # a level shift keeps the ranking


def test_expanded_eligibility_is_independent_of_nb_and_tk():
    f = tb5.synth()
    f.loc[f.index % 9 == 0, "TK"] = np.nan  # TK missing: out of matched, kept in expanded
    tr = f[f["POLICY_OUT_OF_SURRENDER_DATE"] <= "2025-09-30"]
    with tempfile.TemporaryDirectory() as tmp:
        z = run_to(f, tmp)[2]
    m = int((tr["NB"].notna() & tr["TK"].notna()).sum())
    e = int(len(tr))  # synth has no other gaps; every mature train row is complete once NB and TK are not needed
    assert int(get(z, "COVERAGE_MATCHED", "TRAIN", "", "scored")) == int(get(z, "FIT", "MATCHED_F1", "", "n")) == m
    assert int(get(z, "COVERAGE_EXPANDED", "TRAIN", "", "scored")) == int(get(z, "FIT", "EXPANDED_NNM", "", "n")) == e > m
    # NNM on the matched rows is fitted on the matched count, on the expanded rows on the larger one
    assert int(get(z, "FIT", "MATCHED_NNM", "", "n")) == m
    with tempfile.TemporaryDirectory() as tmp:  # no matched issue anywhere: the matched sample is empty, which is loud, never a silent success
        g = f.copy()
        g["NB"] = np.nan
        g["MATCH_LEVEL"], g["N_ISSUE"], g["LAST_ISSUE_DATE"], g["LAST_PROCESS_DATE"] = 0, 0, pd.NaT, pd.NaT
        status = run_to(g, tmp)[1]
    assert status == "fatal"


def test_nothing_from_gap_or_test_enters_fit_or_offset():
    f = tb5.synth()
    oos = f["POLICY_OUT_OF_SURRENDER_DATE"]
    late = oos > "2025-09-30"
    g = f.copy()
    g.loc[late, "LAPSE_90"] = 1 - g.loc[late, "LAPSE_90"]
    g.loc[late, "IG_EFF"] = g.loc[late, "IG_EFF"] + 1.0
    g.loc[late, "DIST_CH"] = "NEWCH"
    with tempfile.TemporaryDirectory() as t1, tempfile.TemporaryDirectory() as t2:
        a, b = run_to(f, t1)[2], run_to(g, t2)[2]
    keep = ("TRAIN", "FIT", "FORMULA", "CALIBRATION") + tuple(f"{x}_{p}" for x in ("COVERAGE", "REFERENCE") for p in ("MATCHED", "EXPANDED"))
    pick = lambda z, f_: [r for r in z[f_] if r[0] in keep and not (r[0].startswith("COVERAGE") and r[1] != "TRAIN")]
    assert pick(a, "metrics.csv") == pick(b, "metrics.csv") and len(pick(a, "metrics.csv")) > 50
    assert [r for r in a["monthly.csv"] if r[0] == "TRAIN"] == [r for r in b["monthly.csv"] if r[0] == "TRAIN"]
    assert get(a, "CALIBRATION", "MATCHED_F1_CAL", "", "offset_log_odds") == get(b, "CALIBRATION", "MATCHED_F1_CAL", "", "offset_log_odds")
    assert [r for r in a["metrics.csv"] if r[0] == "TEST"] != [r for r in b["metrics.csv"] if r[0] == "TEST"]  # the test cells did change


def test_offset_identity_and_window():
    _, _, z = ok_run()
    n, act, pred = (get(z, "CALIBRATION", "MATCHED_F1_CAL", "", k) for k in ("window_n", "window_actual_rate", "window_predicted_rate"))
    assert get(z, "CALIBRATION", "MATCHED_F1_CAL", "", "status") == "ok" and int(n) >= 10 and act == pred
    assert get(z, "CALIBRATION", "MATCHED_F1_CAL", "", "window") == "2025-07 .. 2025-09"
    assert not any(r[0] == "CALIBRATION" and "EXPANDED" in r[1] for r in z["metrics.csv"])
    # unit: the solved offset equates the mean probability to the actual rate on random linear predictors; the window is the TRAIN months July..September 2025 only
    rng = np.random.default_rng(3)
    eta, y = rng.normal(-1, 1.5, 400), (rng.random(400) < .3).astype(float)
    s = batch6.offset(eta, y)
    assert abs((1 / (1 + np.exp(-(eta + s)))).mean() - y.mean()) < 1e-9
    assert batch6.WINDOW == ("2025-07", "2025-08", "2025-09")
    # the same offset on a shifted copy of the linear predictor moves by the shift
    assert abs(batch6.offset(eta + 0.7, y) - (s - 0.7)) < 1e-8


def test_offset_degenerate_windows_fail_with_a_code():
    eta = np.linspace(-2, 2, 50)
    for y, code in ((np.zeros(50), "window_degenerate"), (np.ones(50), "window_degenerate"), (np.array([0, 1.] * 3), "window_small"), (np.array([]), "window_small")):
        try:
            batch6.offset(eta[:len(y)], y)
        except FitError as e:
            assert str(e) == code, (code, str(e))
        else:
            raise AssertionError(code)
    # a window with no actual lapses: the run is incomplete, F1_CAL is absent, nothing else is lost
    f = tb5.synth()
    oos = f["POLICY_OUT_OF_SURRENDER_DATE"]
    f.loc[(oos >= "2025-07-01") & (oos <= "2025-09-30"), "LAPSE_90"] = 0
    with tempfile.TemporaryDirectory() as tmp:
        path, status, z, log = run_to(f, tmp)
    assert status == "incomplete" and path.endswith("_INCOMPLETE.zip") and get(z, "CALIBRATION", "MATCHED_F1_CAL", "", "status") == "window_degenerate"
    assert not any(r[1] == "MATCHED_F1_CAL" and r[0] in ("TRAIN", "TEST") for r in z["metrics.csv"]) and int(get(z, "TEST", "MATCHED_F1", "", "n")) > 0
    assert any("offset_status" in x for x in log)


def test_failed_fit_is_incomplete_and_leaks_no_text():
    f = tb5.synth()
    f.loc[f["POLICY_OUT_OF_SURRENDER_DATE"] <= "2025-09-30", "LAPSE_90"] = 0  # one class in train: every fit fails
    with tempfile.TemporaryDirectory() as tmp:
        path, status, z, log = run_to(f, tmp)
    assert status == "incomplete" and path.endswith("_INCOMPLETE.zip")
    assert get(z, "FIT", "MATCHED_F1", "", "status") == "single_class" and get(z, "FIT", "EXPANDED_NNM", "", "status") == "single_class"
    assert not any(r[0] in ("TRAIN", "TEST") and "F1" in r[1] for r in z["metrics.csv"]) and any(r[0] == "TRAIN" and r[1].endswith("TERM_BASE") for r in z["metrics.csv"])
    blob = str(z) + "".join(log)
    assert "Traceback" not in blob and "Error" not in blob.replace("analysis_error", "")
    # a redundant rate term (NB_T1 identically zero) is a failure code, not a dropped column
    g = tb5.synth()
    g["NB"] = g["T1"].where(g["NB"].notna())
    with tempfile.TemporaryDirectory() as tmp:
        status, z = run_to(g, tmp)[1:3]
    assert status == "incomplete" and get(z, "FIT", "MATCHED_F1", "", "status") == "rate_absorbed" and get(z, "FIT", "MATCHED_F1_NO_NB", "", "status") == "ok"


def test_references_per_population():
    _, _, z = ok_run()
    f = tb5.synth()
    tr = f[f["POLICY_OUT_OF_SURRENDER_DATE"] <= "2025-09-30"]
    for pop, rows_ in (("MATCHED", tr[tr["NB"].notna()]), ("EXPANDED", tr)):
        assert abs(float(get(z, "TRAIN", f"{pop}_TERM_BASE", "", "predicted_rate")) - rows_["LAPSE_90"].mean()) < 1e-4
        for t, g in rows_.groupby("SURRENDER_CHARGE_PERIOD"):
            assert abs(float(get(z, f"REFERENCE_{pop}", "TERM_BASE", str(t), "train_rate")) - g["LAPSE_90"].mean()) < 1e-4
            assert get(z, f"REFERENCE_{pop}", "TERM_4Q", str(t), "fallback_to_term_base") in ("0", "1")
    assert get(z, "TRAIN", "MATCHED_TERM_BASE", "", "actual_rate") != get(z, "TRAIN", "EXPANDED_TERM_BASE", "", "actual_rate")  # different samples, labelled apart


def test_output_is_valid_and_aggregate_only():
    _, _, z = ok_run()
    for body in z.values():
        assert body and all(len(r) == 5 for r in body)
    ck = batch4.Checks()
    batch4.contract_check({k: [tuple(r) for r in v] for k, v in z.items()}, ck)
    assert not ck.n[batch4.FATAL]
    assert {r[3] for r in z["monthly.csv"]} <= {"n", "actual_rate", "predicted_rate", "actual_av", "predicted_av"}
    assert {r[0] for r in z["monthly.csv"]} == {"TRAIN", "TEST"} and {r[2] for r in z["monthly.csv"]} >= {"2025-09", "2026-02"}
    assert not {r[2] for r in z["monthly.csv"]} & {"2025-10", "2025-11", "2025-12", "2026-01"}
    assert not any(r[3].lower() in ("min", "max") for r in z["metrics.csv"])
    for r in z["metrics.csv"] + z["monthly.csv"]:  # dollar sums are rounded to the disclosure unit
        if r[3] in ("actual_av", "predicted_av"):
            assert int(r[4]) % batch5.batch3.AV_UNIT == 0
    # small cells: a month with six rows is n only
    f = tb5.synth(per_month=70)
    keep = ~((f["POLICY_OUT_OF_SURRENDER_DATE"] >= "2026-03-01") & (f["POLICY_OUT_OF_SURRENDER_DATE"] < "2026-04-01") & (f.index % 70 >= 6))
    with tempfile.TemporaryDirectory() as tmp:
        zz = run_to(f[keep], tmp)[2]
    got = [r for r in zz["monthly.csv"] if r[0] == "TEST" and r[1] == "MATCHED_F1" and r[2] == "2026-03"]
    assert got and all(r[3] == "n" for r in got) and int(got[0][4]) < 10
    # a fatal input writes every member empty, with no key text
    with tempfile.TemporaryDirectory() as tmp:
        path, status, zf, _ = run_to(f.assign(POLICY_NUM="K1"), tmp)
    assert status == "fatal" and path.endswith("_FATAL.zip") and list(zf) == list(batch6.FILES) and not zf["metrics.csv"] and "K1" not in str(zf)
