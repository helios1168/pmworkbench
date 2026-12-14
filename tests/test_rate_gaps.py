"""
test_rate_gaps.py -- `sql/14_rate_gaps.sql` on made-up tables in DuckDB.

Method as test_eda.py: made-up names (test_master_v3.FAKE), the file run statement by statement, the result checked against values
worked by hand. The file builds its own Treasury table from the made-up yield-curve table FDB_C.FSCH_C.T_TSY:
  2022-01-03  1y 1.0  3y 2.02  5y 3.0  7y 4.0  10y 5.0   (plus a second row of the same date with 5y 2.0: the larger value is kept)
  2022-02-01  1y 1.5  3y 2.5   5y 3.5  7y none  10y 5.5  (7y carried from the row before: 4.0)
  2022-03-01  1y 2.0  3y 3.0   5y 4.0  7y 5.0   10y 6.0  (the last row: no next date)
The made-up table FDB_C.FSCH_C.T_V3, 26 units in the population and 3 outside it (T_S = the 7 single units u1 .. u7):
  u1 term 3, initial 4.27, renewal 4.9, effective = issue date; u2 term 4 (middle of 3y and 5y), u3 term 6 (middle of 5y and 7y),
  u4 term 7 (effective date on a series date, 7y carried), u5 no effective date, u6 term 2 (no maturity), u7 effective date before
  the first series date; T_A = 10 identical units (term 3); T_B = 9 identical units (term 5, OOS 2023).
Run: `uv run --no-project --python <venv python> --with duckdb --with pandas python tests/run_all.py`.
Snowflake things DuckDB does not settle: PERCENTILE_CONT / PERCENTILE_DISC ... WITHIN GROUP, the DATEDIFF('day', ...) sign, the
lateral use of `Q.*` / `V.*` in subselects, `SELECT * EXCLUDE` over a UNION subquery, the VALUES alias list M(a, b, c).
"""
from __future__ import annotations

import os
import re
import sys
from datetime import date

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.join(ROOT, "tools"))
sys.path.insert(0, os.path.join(ROOT, "tests"))
import test_master_checks as M  # noqa: E402
import test_followups as F  # noqa: E402
import test_master_v3 as V  # noqa: E402
import test_full_paths as FP  # noqa: E402

SQL_14 = os.path.join(ROOT, "sql", "14_rate_gaps.sql")
D = date
S, I, X = "VARCHAR", "INTEGER", "DOUBLE"
COLS = [("key_a", S), ("m_inforce", I), ("m_pre21", I), ("m_l90", I), ("m_x90", I), ("m_c90", I), ("m_d90", I), ("m_rate1", X), ("m_rate0", X),
        ("m_t1o", X), ("hold_yrs", I), ("m_bal", X), ("m_issue", "DATE"), ("m_rate_eff", "DATE"), ("m_release", "DATE"), ("pshort", S), ("m_co", S),
        ("m_tag", S), ("m_t3i", X), ("m_t5i", X), ("m_t7i", X), ("m_t10i", X)]
TSY = [(D(2022, 1, 3), 1.0, 2.02, 3.0, 4.0, 5.0), (D(2022, 1, 3), None, None, 2.0, None, None), (D(2022, 2, 1), 1.5, 2.5, 3.5, None, 5.5),
       (D(2022, 3, 1), 2.0, 3.0, 4.0, 5.0, 6.0)]
_n = [0]


def unit(**kw):
    _n[0] += 1
    row = dict(key_a=f"K{_n[0]:07d}", m_inforce=1, m_pre21=0, m_l90=0, m_x90=0, m_c90=0, m_d90=0, m_rate1=4.0, m_rate0=4.0, m_t1o=1.0, hold_yrs=3,
               m_bal=100000.0, m_issue=D(2022, 1, 10), m_rate_eff=D(2022, 1, 10), m_release=D(2022, 6, 1), pshort="P1", m_co="C1", m_tag="T_S",
               m_t3i=None, m_t5i=None, m_t7i=None, m_t10i=None)
    row.update(kw)
    return row


def rows():
    out = [
        unit(hold_yrs=3, m_rate0=4.27, m_rate1=4.9, m_t3i=2.2, m_l90=1, m_c90=1),
        unit(hold_yrs=4, m_rate0=3.0, m_rate1=3.3, m_t3i=2.0, m_t5i=4.0, m_rate_eff=D(2022, 2, 15), m_issue=D(2022, 2, 20), m_l90=1, m_x90=1),
        unit(hold_yrs=6, m_rate0=4.0, m_rate1=2.0, m_t5i=3.0, m_t7i=4.0, m_rate_eff=D(2022, 3, 5), m_issue=D(2022, 2, 20), m_release=D(2023, 6, 1), m_d90=1),
        unit(hold_yrs=7, m_rate0=5.0, m_rate1=None, m_t7i=4.5, m_rate_eff=D(2022, 2, 1), m_issue=D(2022, 4, 13)),
        unit(hold_yrs=10, m_rate0=5.5, m_rate1=5.0, m_t10i=5.0, m_rate_eff=None, m_issue=D(2021, 12, 15), m_l90=1, m_c90=1, m_bal=30000.0),
        unit(hold_yrs=2, m_rate0=3.0, m_rate1=3.0, m_rate_eff=D(2021, 12, 1), m_issue=D(2022, 3, 1), m_bal=50000.0),
        unit(hold_yrs=5, m_rate0=3.5, m_rate1=3.5, m_rate_eff=D(2021, 11, 1), m_issue=D(2022, 2, 1), m_bal=None),
    ]
    for i in range(10):
        out.append(unit(m_tag="T_A", m_t3i=2.0, m_l90=1 if i < 4 else 0, m_x90=1 if i == 0 else 0, m_c90=1 if 0 < i < 4 else 0))
    for i in range(9):
        out.append(unit(m_tag="T_B", hold_yrs=5, m_rate0=6.0, m_rate1=5.0, m_t5i=3.0, m_release=D(2023, 6, 1)))
    out.append(unit(m_inforce=0, m_rate0=9.0, m_l90=1))
    out.append(unit(m_pre21=1, m_rate0=9.0, m_l90=1, m_release=D(2020, 6, 1)))
    out.append(unit(m_inforce=None, m_rate0=9.0, m_l90=1))
    return out


DATA = rows()
_CACHE = {}


def make(duck):
    duck.execute("ATTACH ':memory:' AS FDB_C")
    duck.execute("CREATE SCHEMA FDB_C.FSCH_C")
    duck.execute(f"CREATE TABLE FDB_C.FSCH_C.T_V3 ({', '.join(f'{c} {t}' for c, t in COLS)})")
    for r in DATA:
        duck.execute(f"INSERT INTO FDB_C.FSCH_C.T_V3 VALUES ({', '.join('?' * len(COLS))})", [r[c] for c, _ in COLS])
    duck.execute("CREATE TABLE FDB_C.FSCH_C.T_TSY (ts_d DATE, ts_1 DOUBLE, ts_3 DOUBLE, ts_5 DOUBLE, ts_7 DOUBLE, ts_10 DOUBLE)")
    for r in TSY:
        duck.execute("INSERT INTO FDB_C.FSCH_C.T_TSY VALUES (?, ?, ?, ?, ?, ?)", list(r))


def result(min_n=None):
    if min_n not in _CACHE:
        duck = V.connect()
        make(duck)
        names, rows_ = V.run_file(duck, SQL_14, min_n)
        _CACHE[min_n] = (names, [(r[0], r[1], r[2] or "", *r[3:]) for r in rows_])
    return _CACHE[min_n]


def block(section, item, min_n=None):
    return {r[3]: r[4] for r in result(min_n)[1] if r[0] == section and r[1] == item}


def ns(section, min_n=None):
    """{item: n} in the order the result lists them."""
    return {r[1]: r[4] for r in result(min_n)[1] if r[0] == section and r[3] == "n"}


FULL = lambda n, cnt, lapse, ex, cash, death, avw: dict(n=str(n), lapse_90_count=str(cnt), lapse_90_rate=lapse, exchange_90_rate=ex, cash_90_rate=cash,
                                                         death_90_rate=death, lapse_90_rate_av_weighted=avw)


def test_the_result_is_five_text_columns_with_the_sections_in_order_and_no_duplicates():
    names, rows_ = result()
    assert names == ["SECTION", "ITEM", "COLUMN_NAME", "METRIC", "VALUE"], names
    secs = [r[0] for r in rows_]
    assert secs == sorted(secs)
    assert set(secs) == {"COHORT", "G0_DATES", "G1_IG_EFF", "G1B_IG_ISS", "G2_RG", "G3_IG_BY_RG", "G4_DG", "G5A_RG_BY_OOS_YEAR", "G5B_RG_BY_TERM",
                         "G5C_IG_BY_OOS_YEAR", "G6_RG_BY_AV", "G7_PCTL"}, set(secs)
    assert len({r[:4] for r in rows_}) == len(rows_)
    assert all(c is None or isinstance(c, str) for r in rows_ for c in r)
    assert not ({c for r in rows_ for c in r} & {r["key_a"] for r in DATA}), "no key value in the result"


def test_only_the_population_is_used():
    assert block("G0_DATES", "population") == {"n": "26"}
    for sec in ("G1_IG_EFF", "G1B_IG_ISS", "G2_RG", "G3_IG_BY_RG", "G4_DG", "G5A_RG_BY_OOS_YEAR", "G5B_RG_BY_TERM", "G5C_IG_BY_OOS_YEAR", "G6_RG_BY_AV"):
        assert sum(int(v) for v in ns(sec).values()) == 26, sec  # every dimension covers the population once


def test_ig_eff_buckets_with_the_term_matched_yield_at_the_rate_effective_date_and_a_null_bucket():
    # u3 (term 6): 4.0 - (4.0 + 5.0) / 2 = -0.5; u2 (term 4): 3.0 - (2.5 + 3.5) / 2 = 0; u4 (term 7, 7y carried 4.0): 1.0;
    # u1: 4.27 - 2.02 is 2.2499999999999996 in floating point and stays in the 2.25 bucket; the 10 units of T_A: 4.0 - 2.02 = 1.98
    sec = "G1_IG_EFF"
    assert ns(sec, 1) == {"-0.50": "1", "0.00": "1", "1.00": "1", "1.75": "10", "2.25": "1", "3.00": "9", "null": "3"}  # ordered, null last
    assert block(sec, "0.00", 1) == FULL(1, 1, "1.0000", "1.0000", "0.0000", "0.0000", "1.0000"), "u2: a lapse by exchange"
    assert block(sec, "-0.50", 1)["death_90_rate"] == "1.0000", "u3 is the one in the -0.50 bucket"
    assert block(sec, "1.00", 1)["lapse_90_count"] == "0", "u4: the effective date is a series date and the 7y yield is carried"
    assert block(sec, "2.25", 1)["cash_90_rate"] == "1.0000"
    # the null bucket: u5 (no effective date), u6 (term 2), u7 (effective date before the first series date); 30000 / 80000
    assert block(sec, "null", 1) == FULL(3, 1, "0.3333", "0.0000", "0.3333", "0.0000", "0.3750")


def test_ig_iss_buckets_use_the_issue_date_yields_and_the_same_midpoint_rule():
    # u1 4.27 - 2.2 = 2.07; u2 3.0 - (2.0 + 4.0) / 2 = 0; u3 4.0 - (3.0 + 4.0) / 2 = 0.5; u4 5.0 - 4.5; u5 5.5 - 5.0; T_A 4.0 - 2.0; T_B 6.0 - 3.0
    assert ns("G1B_IG_ISS") == {"0.00": "1", "0.50": "3", "2.00": "11", "3.00": "9", "null": "2"}


def test_rg_and_dg_buckets():
    assert ns("G2_RG") == {"1.00": "1", "2.00": "1", "2.25": "1", "2.50": "1", "3.00": "10", "3.75": "1", "4.00": "10", "null": "1"}
    # DG = RG - IG_EFF: u1 3.9 - 2.25, u3 1.0 + 0.5, u2 2.3, T_A 3.0 - 1.98, T_B 4.0 - 3.0; null when either term is null (u4 .. u7)
    assert ns("G4_DG") == {"1.00": "19", "1.50": "2", "2.25": "1", "null": "4"}


def test_two_way_cells_label_by_both_lower_bounds_and_sort_by_the_first_then_the_second():
    got = ns("G3_IG_BY_RG", 1)
    assert list(got) == ["-0.50|1.00", "0.00|2.00", "1.00|null", "1.50|3.00", "2.00|3.50", "3.00|4.00", "null|2.00", "null|2.50", "null|4.00"], list(got)
    assert got["1.50|3.00"] == "10" and got["3.00|4.00"] == "9"
    assert ns("G5A_RG_BY_OOS_YEAR")["3.00|2022"] == "10" and ns("G5A_RG_BY_OOS_YEAR")["4.00|2023"] == "9" and ns("G5A_RG_BY_OOS_YEAR")["1.00|2023"] == "1"
    assert ns("G5B_RG_BY_TERM")["3.00|3"] == "10" and ns("G5B_RG_BY_TERM")["4.00|5"] == "9" and ns("G5B_RG_BY_TERM")["2.00|2"] == "1"
    assert ns("G5C_IG_BY_OOS_YEAR")["1.75|2022"] == "10" and ns("G5C_IG_BY_OOS_YEAR")["null|2022"] == "3" and ns("G5C_IG_BY_OOS_YEAR")["3.00|2023"] == "9"
    g6 = ns("G6_RG_BY_AV")
    assert g6["3.00|4_100k_to_250k"] == "10" and g6["2.50|7_null"] == "1" and g6["4.00|2_25k_to_50k"] == "1" and g6["2.00|3_50k_to_100k"] == "1"


def test_a_cell_under_ten_units_returns_n_only_and_a_cell_of_ten_returns_every_metric():
    sec = "G1_IG_EFF"
    assert block(sec, "1.75") == FULL(10, 4, "0.4000", "0.1000", "0.3000", "0.0000", "0.4000"), "exactly 10 units: listed"
    assert block(sec, "3.00") == {"n": "9"}, "9 units: n only"
    assert block(sec, "null") == {"n": "3"}
    rows_ = result()[1]
    for r in rows_:
        if r[0] not in ("G0_DATES", "G7_PCTL", "COHORT") and r[3] != "n":
            assert int(block(r[0], r[1])["n"]) >= 10, r
    assert block("G3_IG_BY_RG", "1.50|3.00")["lapse_90_rate"] == "0.4000" and block("G3_IG_BY_RG", "3.00|4.00") == {"n": "9"}


def test_the_minimum_is_a_parameter_set_once():
    text = open(SQL_14, encoding="utf-8").read()
    assert text.count("10 AS MIN_N") == 1
    assert block("G1_IG_EFF", "3.00", 9)["lapse_90_count"] == "0", "with MIN_N 9 the group of 9 is listed"
    assert block("G1_IG_EFF", "null", 1)["lapse_90_count"] == "1"


def test_g0_dates_counts_shares_and_day_quantiles():
    # days = issue - effective date: u1 0, u2 5, u3 -13, u4 71, u6 90, u7 92, the 19 identical units 0; u5 has no effective date
    g = block("G0_DATES", "days_issue_minus_rate_eff")
    assert g == {"n": "25", "min": "-13", "p10": "0", "p50": "0", "p90": "71", "max": "92", "share_lt_0": "0.0400", "share_gt_30": "0.1200",
                 "share_gt_90": "0.0400"}, g
    assert block("G0_DATES", "rate_eff_equals_issue") == {"n": "20", "share": "0.7692"}
    assert block("G0_DATES", "rate_eff_null") == {"n": "1"}, "one unit: n only"
    assert block("G0_DATES", "rate_eff_null", 1) == {"n": "1", "share": "0.0385"}
    assert [r[1] for r in result()[1] if r[0] == "G0_DATES" and r[3] == "n"] == ["population", "rate_eff_equals_issue", "rate_eff_null", "days_issue_minus_rate_eff"]


def test_g7_quantiles_by_oos_year_and_by_issue_year_with_n_only_under_the_minimum():
    a = block("G7_PCTL", "IG_EFF|oos_year|2022")  # 0, 1.0, ten of 1.98, 2.25
    assert a == {"n": "13", "min": "0.0000", "p10": "1.1960", "p25": "1.9800", "p50": "1.9800", "p75": "1.9800", "p90": "1.9800", "max": "2.2500"}, a
    b = block("G7_PCTL", "IG_EFF|oos_year|2023")  # -0.5 and nine of 3.0: exactly 10 values
    assert b["n"] == "10" and b["min"] == "-0.5000" and b["p10"] == "2.6500" and b["max"] == "3.0000", b
    c = block("G7_PCTL", "IG_EFF|issue_year|2022")  # -0.5, 0, 1.0, ten of 1.98, 2.25, nine of 3.0
    assert c == {"n": "23", "min": "-0.5000", "p10": "1.1960", "p25": "1.9800", "p50": "1.9800", "p75": "3.0000", "p90": "3.0000", "max": "3.0000"}, c
    assert block("G7_PCTL", "IG_EFF|issue_year|2021") == {"n": "0"}, "u5 has no IG_EFF"
    assert block("G7_PCTL", "RG|issue_year|2021") == {"n": "1"}
    assert {r[1].split("|")[0] for r in result()[1] if r[0] == "G7_PCTL"} == {"IG_EFF", "IG_ISS", "RG", "DG"}
    items = [r[1] for r in result()[1] if r[0] == "G7_PCTL" and r[3] == "n"]
    assert items[:4] == ["IG_EFF|oos_year|2022", "IG_EFF|oos_year|2023", "IG_EFF|issue_year|2021", "IG_EFF|issue_year|2022"], items[:4]
    assert block("G7_PCTL", "RG|oos_year|2022")["n"] == "15"


def test_cohort_block_has_the_three_added_means_and_small_cohorts_are_only_counted():
    rows_ = result()[1]
    assert {r[1] for r in rows_ if r[0] == "COHORT"} == {"T_A", "small_cohorts", "listed_cohorts"}
    assert block("COHORT", "small_cohorts") == {"cohort_count": "2"} and block("COHORT", "listed_cohorts") == {"cohort_count": "1"}
    a = block("COHORT", "T_A")
    assert a == {"oos_month_min": "2022-06", "product": "P1", "company": "C1", "term": "3", "initial_rate": "4.0000", "renewal_rate_mode": "4.0000",
                 "tsy_1y_at_oos_mean": "1.0000", "n": "10", "lapse_90_rate": "0.4000", "exchange_90_rate": "0.1000", "cash_90_rate": "0.3000",
                 "death_90_rate": "0.0000", "lapse_90_rate_av_weighted": "0.4000", "ig_eff_mean": "1.9800", "rg_mean": "3.0000",
                 "tsy_term_at_eff_mean": "2.0200"}, a
    s = block("COHORT", "T_S", 1)  # means over the units that have a value
    assert (s["ig_eff_mean"], s["rg_mean"], s["tsy_term_at_eff_mean"]) == ("0.6875", "2.6167", "3.3800"), s


def test_the_file_only_reads_has_full_paths_and_ends_in_one_result():
    body = F.body_of(SQL_14)
    stmts = M.split(body)
    assert all(re.match(r"(USE|CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD\.LR_STRATEGY\.tmp14_\w+ AS|SELECT)\b", s) for s in stmts)
    assert not re.search(r"\b(INSERT|UPDATE|DELETE|DROP|ALTER|TRUNCATE|MERGE|GRANT)\b", body, re.I)
    assert not any(s.startswith("SELECT") for s in stmts[:-1]) and stmts[-1].startswith("SELECT")
    assert "POLICY_NUM" not in body, "the key column is never read"
    assert "tmp11_" not in re.sub(r"--[^\n]*", "", body), "no table of the third build's session is read"
    for s in FP.statements(open(SQL_14, encoding="utf-8").read()):
        assert not FP.bad_targets(s), (FP.bad_targets(s), s[:60])
    assert "IN_FORCE_AT_OOS = 1" in body and "OOS_BEFORE_2021 = 0" in body


def test_the_batch_file_lists_the_file():
    assert open(os.path.join(ROOT, "batches", "2026-12-13_rate_gaps.txt"), encoding="utf-8").read().split() == ["sql/14_rate_gaps.sql"]
