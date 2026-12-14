"""
test_batch7.py -- `tools/batch7.py` end to end on test_batch5's made-up frame, no database.

Checked: parity with batch6's expanded population, six common scored samples, the per-month shift (target, identity, ranking, boundary and invalid inputs),
no label / gap / evaluation-AV / cross-month feedback, safe outputs and loud failures.
Run: `uv run --no-project --python <venv python> --with duckdb --with statsmodels --with scipy python tests/run_all.py -k test_batch7`
"""
from __future__ import annotations

import os
import sys
import tempfile

import numpy as np
from scipy.stats import rankdata

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "tools"))
sys.path.insert(0, HERE)
import batch4  # noqa: E402
import batch5  # noqa: E402
import batch6  # noqa: E402
import batch7  # noqa: E402
import test_batch5 as tb5  # noqa: E402
import test_batch6 as tb6  # noqa: E402
from batch5 import FitError  # noqa: E402

_cache = {}
MODELS = ("TERM_BASE", "TERM_4Q", "NNM", "NNM_HYBRID", "TREND", "TREND_HYBRID")


def run_to(raw, tmp, **kw):
    log = []
    path, status = batch7.run(raw, out_dir=tmp, log=log.append, **kw)
    return path, status, tb5.read_zip(path), log


def ok_run():
    if "ok" not in _cache:
        with tempfile.TemporaryDirectory() as tmp:
            path, status, z, _ = run_to(tb5.synth(), tmp, synthetic=True)
            _cache["ok"] = (os.path.basename(path), status, z)
    return _cache["ok"]


def get(z, section, item, col, metric):
    return tb5.get(z, "metrics.csv", section, item, col, metric)


def monthly(z, item, split="TEST"):
    out = {}
    for r in z["monthly.csv"]:
        if r[0] == split and r[1] == item:
            out.setdefault(r[2], {})[r[3]] = r[4]
    return out


def test_zip_shape_and_six_common_samples():
    name, status, z = ok_run()
    assert status == "ok" and name.startswith("batch7_synthetic_") and "_INCOMPLETE" not in name and list(z) == list(batch7.FILES)
    assert tb5.get(z, "manifest.csv", "MANIFEST", "run", "", "version") == batch7.VERSION
    for s in ("TRAIN", "TEST"):
        ns = {m: get(z, s, f"EXPANDED_{m}", "", "n") for m in MODELS}
        assert len(set(ns.values())) == 1 and int(ns["TERM_4Q"]) > 0, ns
        assert int(ns["TERM_4Q"]) == int(get(z, "COVERAGE_EXPANDED", s, "", "scored"))
    terms = {r[1]: r[4] for r in z["metrics.csv"] if r[0] == "FORMULA"}
    assert "TREND" not in terms["EXPANDED_NNM"] and "TREND" in terms["EXPANDED_TREND"]
    assert all(k not in t for t in terms.values() for k in ("NB_T1", "NB_TK", "YC")) and all("LOG_AV" in t and "C(AVBAND)" in t for t in terms.values())
    assert not any(r[0] == "HYBRID" and r[3] not in ("status", "months", "boundary_months", "max_abs_mean_error") for r in z["metrics.csv"])


def test_parity_with_batch6_expanded():
    _, _, z = ok_run()
    with tempfile.TemporaryDirectory() as tmp:
        z6 = tb6.run_to(tb5.synth(), tmp)[2]
    for s in ("TRAIN", "TEST"):
        for m in ("NNM", "TERM_BASE", "TERM_4Q"):
            for k in ("n", "actual_rate", "predicted_rate", "auc", "brier", "log_loss", "actual_av", "predicted_av"):
                assert get(z, s, f"EXPANDED_{m}", "", k) == get(z6, s, f"EXPANDED_{m}", "", k), (s, m, k)
            assert monthly(z, f"EXPANDED_{m}", s) == monthly(z6, f"EXPANDED_{m}", s)
        assert get(z, "COVERAGE_EXPANDED", s, "", "scored") == get(z6, "COVERAGE_EXPANDED", s, "", "scored")
    for k in ("n", "events", "log_likelihood", "aic"):
        assert get(z, "FIT", "EXPANDED_NNM", "", k) == get(z6, "FIT", "EXPANDED_NNM", "", k)
    for sec in ("REFERENCE_EXPANDED", "FORMULA"):
        a = [r for r in z["metrics.csv"] if r[0] == sec and r[1] in ("TERM_BASE", "TERM_4Q", "EXPANDED_NNM")]
        assert a and a == [r for r in z6["metrics.csv"] if r[0] == sec and r[1] in ("TERM_BASE", "TERM_4Q", "EXPANDED_NNM")]


def test_hybrid_rate_ties_term_4q_each_month():
    _, _, z = ok_run()
    for s in ("TRAIN", "TEST"):
        ref = monthly(z, "EXPANDED_TERM_4Q", s)
        for m in ("NNM_HYBRID", "TREND_HYBRID"):
            got = monthly(z, f"EXPANDED_{m}", s)
            assert got.keys() == ref.keys() and len(ref) >= 4
            assert all(got[k].get("predicted_rate") == ref[k].get("predicted_rate") for k in ref), (s, m)
            assert all(got[k]["n"] == ref[k]["n"] and got[k].get("actual_rate") == ref[k].get("actual_rate") for k in ref)
    for m in ("NNM_HYBRID", "TREND_HYBRID"):
        assert get(z, "HYBRID", f"EXPANDED_{m}", "", "status") == "ok" and float(get(z, "HYBRID", f"EXPANDED_{m}", "", "max_abs_mean_error")) <= 1e-9
        assert get(z, "HYBRID", f"EXPANDED_{m}", "", "boundary_months") == "0"


def test_hybrid_function_target_ranking_and_edges():
    rng = np.random.default_rng(7)
    for scale in (0.1, 1, 4):
        eta = rng.normal(-1, scale, 200)
        for t in (1e-6, 0.05, 0.3, 0.9, 1 - 1e-6):
            p, flag = batch7.hybrid(eta, t)
            assert abs(p.mean() - t) < 1e-9 and not flag and (p > 0).all() and (p < 1).all()
            assert (rankdata(p) == rankdata(eta)).all()
            if 0.01 < t < 0.99:
                assert np.ptp(np.log(p / (1 - p)) - eta) < 1e-6  # one common shift
    p, flag = batch7.hybrid(np.array([-3., 0, 2]), 0.0)
    assert flag and (p == 0).all()
    p, flag = batch7.hybrid(np.array([-3., 0, 2]), 1.0)
    assert flag and (p == 1).all()
    p, flag = batch7.hybrid(np.array([0.3]), 0.2)  # a single row: its own target, no suppression inside
    assert abs(p[0] - 0.2) < 1e-9
    assert abs(batch7.hybrid(np.array([2., 2, 2]), 0.4)[0] - 0.4).max() < 1e-9  # identical logits
    for eta, t in ((np.array([np.nan, 1.]), .3), (np.array([np.inf, 1.]), .3), (np.array([]), .3), (np.array([0., 1.]), np.nan), (np.array([0., 1.]), 1.5), (np.array([0., 1.]), -.1)):
        try:
            batch7.hybrid(eta, t)
        except FitError as e:
            assert str(e).startswith("hybrid_"), str(e)
        else:
            raise AssertionError((eta, t))


def test_no_label_gap_evaluation_or_cross_month_feedback():
    f = tb5.synth()
    oos = f["POLICY_OUT_OF_SURRENDER_DATE"]
    pick = lambda z: {m: monthly(z, f"EXPANDED_{m}") for m in MODELS}
    with tempfile.TemporaryDirectory() as t0:
        base = pick(run_to(f, t0)[2])
    g = f.copy()  # gap rows and test labels and evaluation AV changed: no probability moves
    late = (oos > "2025-09-30")
    g.loc[late, "LAPSE_90"] = 1 - g.loc[late, "LAPSE_90"]
    g.loc[late, batch5.AV] = g.loc[late, batch5.AV] * 3 + 1000
    with tempfile.TemporaryDirectory() as t1:
        chg = pick(run_to(g, t1)[2])
    for m in MODELS:
        for mo in base[m]:
            assert base[m][mo].get("predicted_rate") == chg[m][mo].get("predicted_rate"), (m, mo)
    # one test month's features moved: the other months' hybrid predictions do not
    h = f.copy()
    mar = (oos >= "2026-03-01") & (oos < "2026-04-01")
    h.loc[mar, "IG_EFF"] = h.loc[mar, "IG_EFF"] + 0.5
    with tempfile.TemporaryDirectory() as t2:
        mv = pick(run_to(h, t2)[2])
    for m in MODELS:
        for mo in base[m]:
            if mo != "2026-03":
                assert base[m][mo] == mv[m][mo], (m, mo)
    assert base["NNM"]["2026-03"] != mv["NNM"]["2026-03"] and base["NNM_HYBRID"]["2026-03"].get("predicted_rate") == mv["NNM_HYBRID"]["2026-03"].get("predicted_rate")  # a hybrid re-ties its own month


def test_failures_are_loud_and_leak_nothing():
    f = tb5.synth()
    f.loc[f["POLICY_OUT_OF_SURRENDER_DATE"] <= "2025-09-30", "LAPSE_90"] = 0  # one class in train: both fits fail
    with tempfile.TemporaryDirectory() as tmp:
        path, status, z, log = run_to(f, tmp)
    assert status == "incomplete" and path.endswith("_INCOMPLETE.zip")
    assert get(z, "FIT", "EXPANDED_NNM", "", "status") == get(z, "FIT", "EXPANDED_TREND", "", "status") == "single_class"
    assert not any(r[0] in ("TRAIN", "TEST") and ("NNM" in r[1] or "TREND" in r[1]) for r in z["metrics.csv"]) and any(r[1] == "EXPANDED_TERM_4Q" for r in z["metrics.csv"])
    # a hybrid solver failure is incomplete, the raw fit stays
    real = batch7.hybrid
    def boom(eta, target):
        raise FitError("hybrid_solver")
    batch7.hybrid = boom
    try:
        with tempfile.TemporaryDirectory() as tmp:
            path, status, z, log = run_to(tb5.synth(), tmp)
    finally:
        batch7.hybrid = real
    assert status == "incomplete" and path.endswith("_INCOMPLETE.zip") and get(z, "HYBRID", "EXPANDED_NNM_HYBRID", "", "status") == "hybrid_solver"
    assert int(get(z, "TEST", "EXPANDED_NNM", "", "n")) > 0 and not any(r[1].endswith("_HYBRID") and r[0] in ("TRAIN", "TEST") for r in z["metrics.csv"])
    assert any("hybrid_status" in x for x in log)
    blob = str(z) + "".join(log)
    assert "Traceback" not in blob and "Error" not in blob.replace("analysis_error", "")
    with tempfile.TemporaryDirectory() as tmp:  # fatal input: empty members, no key text
        path, status, zf, _ = run_to(tb5.synth().assign(POLICY_NUM="K1"), tmp)
    assert status == "fatal" and path.endswith("_FATAL.zip") and not zf["metrics.csv"] and "K1" not in str(zf)


def test_output_is_valid_and_aggregate_only():
    _, _, z = ok_run()
    ck = batch4.Checks()
    batch4.contract_check({k: [tuple(r) for r in v] for k, v in z.items()}, ck)
    assert not ck.n[batch4.FATAL] and all(len(r) == 5 for b in z.values() for r in b)
    assert {r[3] for r in z["monthly.csv"]} <= {"n", "actual_rate", "predicted_rate", "actual_av", "predicted_av"}
    assert not any("shift" in r[3].lower() or "offset" in r[3].lower() for b in z.values() for r in b)
    for r in z["metrics.csv"] + z["monthly.csv"]:
        if r[3] in ("actual_av", "predicted_av"):
            assert int(r[4]) % batch5.batch3.AV_UNIT == 0
    for k in ("rate_tie", "ranking", "roster", "limitation"):  # the documented reading is in the manifest
        assert tb5.get(z, "manifest.csv", "MANIFEST", "run", "", k)
    # a six-row month is n only, for every model, while its shift is still solved
    f = tb5.synth(per_month=70)
    keep = ~((f["POLICY_OUT_OF_SURRENDER_DATE"] >= "2026-03-01") & (f["POLICY_OUT_OF_SURRENDER_DATE"] < "2026-04-01") & (f.index % 70 >= 6))
    with tempfile.TemporaryDirectory() as tmp:
        path, status, zz, _ = run_to(f[keep], tmp)
    assert status == "ok"
    for m in MODELS:
        got = monthly(zz, f"EXPANDED_{m}")["2026-03"]
        assert list(got) == ["n"] and int(got["n"]) < 10
