"""
test_new_money_eda.py -- `sql/16_new_money_eda.sql` on made-up tables in DuckDB.

Method as test_rate_gaps.py (made-up names from test_master_v4.py, the file run statement by statement, the result checked against
values worked by hand). The made-up table FDB_C.FSCH_C.T_V4 holds the columns the file reads (the added columns under their real
names); its 25 units, 22 in the population (in force, OOS 2021 or later) and 3 outside it:
  T_A  10 units: level 1, term 3, OOS 2022, NG 0.6, RG 1.1, new-money rate 4.4, renewal 5.0, 1y yield 3.9; 4 lapses (1 exchange, 3 cash), AV 100000
  T_B  9 units: level 2, term 5, OOS 2023, NG -0.3, RG 0.2, new-money rate 5.3, renewal 5.0, 1y yield 4.8; candidates 2 (5 units) or 3 (4 units);
       NULL-code row for 2 units
  T_C  2 units: level 0 (no rate, no NG), term 3, OOS 2022, RG 0.5; candidates 0
  T_D  1 unit: level 1, term 7, OOS 2023, NG 2.0, RG 2.6, new-money rate 2.6, 1y yield 2.0
  3 units outside the population (not in force, OOS before 2021, in force unknown), plan PE of company CO2.
Rate table and plan table (N7), plan codes live in 2021 to 2026 (company, code): (CO1, PA), (CO1, PB), (CO1, PC), (CO1, PX), (CO2, PX);
not live: PY (follow-on rows only), PZ (ended 2019), PW (no end date), PU (starts 2027). PRODUCT_INFO codes: PA (two rows, one description),
PB (two descriptions), PX, PQ.
Run: `uv run --no-project --python <venv python> --with duckdb --with pandas python tests/run_all.py`.
Snowflake things DuckDB does not settle: PERCENTILE_CONT ... WITHIN GROUP, SUM(COUNT(*)) OVER (PARTITION BY ...) over a GROUP BY,
`SELECT * EXCLUDE` over a UNION subquery, the VALUES alias list M(a, b), a correlated NOT EXISTS over the new table, the comparison of
PLAN_CD (as text) with the rate table's plan code, TRY_TO_DATE on the rate table's date columns.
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
import test_master_v4 as V4  # noqa: E402
import test_full_paths as FP  # noqa: E402

SQL_16 = os.path.join(ROOT, "sql", "16_new_money_eda.sql")
D = date
S, I, X = "VARCHAR", "INTEGER", "DOUBLE"
COLS = [("key_a", S), ("m_inforce", I), ("m_pre21", I), ("m_l90", I), ("m_x90", I), ("m_c90", I), ("m_d90", I), ("m_rate1", X), ("m_rate0", X),
        ("m_t1o", X), ("hold_yrs", I), ("m_bal", X), ("m_release", "DATE"), ("pshort", S), ("m_co", S), ("m_tag", S), ("m_issuer", S), ("plcd", S),
        ("NG", X), ("RG", X), ("NEW_MONEY_RATE_AT_OOS", X), ("NM_MATCH_LEVEL", I), ("NM_PLAN_CANDIDATES", I), ("NM_ROW_NULL_CODE", I)]
_n = [0]


def unit(**kw):
    _n[0] += 1
    row = dict(key_a=f"K{_n[0]:07d}", m_inforce=1, m_pre21=0, m_l90=0, m_x90=0, m_c90=0, m_d90=0, m_rate1=5.0, m_rate0=4.0, m_t1o=3.9, hold_yrs=3,
               m_bal=100000.0, m_release=D(2022, 6, 1), pshort="P1", m_co="C1", m_tag="T_A", m_issuer="CO1", plcd="PA", NG=0.6, RG=1.1,
               NEW_MONEY_RATE_AT_OOS=4.4, NM_MATCH_LEVEL=1, NM_PLAN_CANDIDATES=None, NM_ROW_NULL_CODE=0)
    row.update(kw)
    return row


def rows():
    out = []
    for i in range(10):
        out.append(unit(m_l90=1 if i < 4 else 0, m_x90=1 if i == 0 else 0, m_c90=1 if 0 < i < 4 else 0))
    for i in range(9):
        out.append(unit(m_tag="T_B", hold_yrs=5, m_release=D(2023, 6, 1), m_t1o=4.8, NG=-0.3, RG=0.2, NEW_MONEY_RATE_AT_OOS=5.3, NM_MATCH_LEVEL=2,
                        NM_PLAN_CANDIDATES=2 if i < 5 else 3, NM_ROW_NULL_CODE=1 if i < 2 else 0, plcd="PB"))
    for _ in range(2):
        out.append(unit(m_tag="T_C", m_rate1=4.0, m_t1o=3.5, NG=None, RG=0.5, NEW_MONEY_RATE_AT_OOS=None, NM_MATCH_LEVEL=0, NM_PLAN_CANDIDATES=0,
                        NM_ROW_NULL_CODE=None, plcd="PC"))
    out.append(unit(m_tag="T_D", hold_yrs=7, m_release=D(2023, 6, 1), m_rate1=4.6, m_t1o=2.0, NG=2.0, RG=2.6, NEW_MONEY_RATE_AT_OOS=2.6, plcd="PD"))
    out.append(unit(m_inforce=0, NG=9.0, m_l90=1, m_issuer="CO2", plcd="PE"))
    out.append(unit(m_pre21=1, NG=9.0, m_l90=1, m_release=D(2020, 6, 1), m_issuer="CO2", plcd="PE"))
    out.append(unit(m_inforce=None, NG=9.0, m_l90=1, m_issuer="CO2", plcd="PE"))
    return out


DATA = rows()
RATE = [  # eff, end, company, plan code, band code
    (20210101, 20241231, "CO1", "PA", "B2"), (20200101, 20211231, "CO1", "PB", "B2"), (20220101, 20221231, "CO1", "PC", "B2"),
    (20250101, 20261231, "CO1", "PX", "B2"), (20250101, 20261231, "CO2", "PX", None), (20210101, 20241231, "CO1", "PY", "FO"),
    (20100101, 20191231, "CO1", "PZ", "B2"), (20210101, None, "CO1", "PW", "B2"), (20270101, 20291231, "CO1", "PU", "B2"),
    (20210101, 20241231, "CO1", "PA", "B3"),
]
PINFO = [("X1", "PA", "FX", "D", "S1"), ("Y1", "PA", "FX", "D", "S1"), ("X1", "PB", "FX", "D", "S1"), ("Y1", "PB", "FX", "D", "S2"),
         ("X1", "PX", "FX", "D", "S3"), ("X1", "PQ", "FX", "D", "S4")]
_CACHE = {}


def make(duck):
    for db in ("FDB_A", "FDB_B", "FDB_C"):
        duck.execute(f"ATTACH ':memory:' AS {db}")
        duck.execute(f"CREATE SCHEMA {db}.FSCH_{db[-1]}")
    duck.execute(f"CREATE TABLE FDB_C.FSCH_C.T_V4 ({', '.join(f'{c} {t}' for c, t in COLS)})")
    for r in DATA:
        duck.execute(f"INSERT INTO FDB_C.FSCH_C.T_V4 VALUES ({', '.join('?' * len(COLS))})", [r[c] for c, _ in COLS])
    duck.execute("CREATE TABLE FDB_A.FSCH_A.T_RATE (rt_eff BIGINT, rt_end BIGINT, rt_co VARCHAR, rt_code VARCHAR, rt_pcode VARCHAR, rt_cur DOUBLE, "
                 "rt_item INTEGER, rt_consld VARCHAR, rt_consl_d BIGINT, rt_guar_d BIGINT, rt_pband VARCHAR)")
    for i, (eff, end, co, plan, band) in enumerate(RATE):
        duck.execute("INSERT INTO FDB_A.FSCH_A.T_RATE VALUES (?, ?, ?, ?, ?, 4.0, ?, NULL, NULL, NULL, NULL)", [eff, end, co, plan, band, i])
    duck.execute("CREATE TABLE FDB_B.FSCH_B.T_POP_B (pcd VARCHAR, plcd VARCHAR, line VARCHAR, pdesc VARCHAR, pshort VARCHAR)")
    for r in PINFO:
        duck.execute("INSERT INTO FDB_B.FSCH_B.T_POP_B VALUES (?, ?, ?, ?, ?)", list(r))


def result(min_n=None):
    if min_n not in _CACHE:
        duck = V4.V.connect()
        make(duck)
        names, rows_ = V4.run_file(duck, SQL_16, min_n)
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
    assert set(secs) == {"COHORT", "N0A_LEVEL", "N0B_LEVEL_BY_OOS_YEAR", "N0C_LEVEL_BY_TERM", "N0D_PLAN_CANDIDATES", "N0E_NULL_CODE_ROW", "N1_NG",
                         "N2_NG_BY_OOS_YEAR", "N3_NG_BY_TERM", "N4_NG_BY_RG", "N5_PCTL", "N6_NG_BY_LEVEL", "N7_PLAN_LINKAGE"}, set(secs)
    assert len({r[:4] for r in rows_}) == len(rows_)
    assert all(c is None or isinstance(c, str) for r in rows_ for c in r)
    assert not ({c for r in rows_ for c in r} & {r["key_a"] for r in DATA}), "no key value in the result"


def test_n0_coverage_counts_and_shares_with_the_small_cell_rule():
    assert ns("N0A_LEVEL") == {"0": "2", "1": "11", "2": "9"}
    assert block("N0A_LEVEL", "1") == {"n": "11", "share": "0.5000"}
    assert block("N0A_LEVEL", "2") == {"n": "9"} and block("N0A_LEVEL", "0") == {"n": "2"}, "under 10 units: n only"
    assert block("N0A_LEVEL", "2", 1) == {"n": "9", "share": "0.4091"} and block("N0A_LEVEL", "0", 1)["share"] == "0.0909"
    assert ns("N0B_LEVEL_BY_OOS_YEAR") == {"0|2022": "2", "1|2022": "10", "1|2023": "1", "2|2023": "9"}
    assert block("N0B_LEVEL_BY_OOS_YEAR", "1|2022") == {"n": "10", "share": "0.8333"}, "share of the year's 12 units"
    assert block("N0B_LEVEL_BY_OOS_YEAR", "2|2023", 1)["share"] == "0.9000", "share of the year's 10 units"
    assert ns("N0C_LEVEL_BY_TERM") == {"0|3": "2", "1|3": "10", "1|7": "1", "2|5": "9"}
    assert block("N0C_LEVEL_BY_TERM", "1|3") == {"n": "10", "share": "0.8333"} and block("N0C_LEVEL_BY_TERM", "2|5", 1)["share"] == "1.0000"
    assert ns("N0D_PLAN_CANDIDATES") == {"0": "2", "2": "5", "3": "4", "null": "11"}
    assert block("N0D_PLAN_CANDIDATES", "null") == {"n": "11", "share": "0.5000"}
    assert ns("N0E_NULL_CODE_ROW") == {"0": "18", "1": "2", "null": "2"} and block("N0E_NULL_CODE_ROW", "0")["share"] == "0.8182"


def test_n1_to_n4_buckets_labels_order_and_outcome_metrics():
    assert ns("N1_NG", 1) == {"-0.50": "9", "0.50": "10", "2.00": "1", "null": "2"}  # ordered, null last
    assert block("N1_NG", "0.50") == FULL(10, 4, "0.4000", "0.1000", "0.3000", "0.0000", "0.4000")
    assert block("N1_NG", "-0.50") == {"n": "9"}, "9 units: n only"
    assert ns("N2_NG_BY_OOS_YEAR", 1) == {"-0.50|2023": "9", "0.50|2022": "10", "2.00|2023": "1", "null|2022": "2"}
    assert ns("N3_NG_BY_TERM", 1) == {"-0.50|5": "9", "0.50|3": "10", "2.00|7": "1", "null|3": "2"}
    assert ns("N4_NG_BY_RG", 1) == {"-0.50|0.00": "9", "0.50|1.00": "10", "2.00|2.50": "1", "null|0.50": "2"}
    assert block("N4_NG_BY_RG", "0.50|1.00")["lapse_90_rate"] == "0.4000"
    assert ns("N6_NG_BY_LEVEL", 1) == {"1|0.50": "10", "1|2.00": "1", "2|-0.50": "9"}, "levels 1 and 2 only"
    assert block("N6_NG_BY_LEVEL", "1|0.50")["n"] == "10"
    for sec in ("N1_NG", "N2_NG_BY_OOS_YEAR", "N3_NG_BY_TERM", "N4_NG_BY_RG"):
        assert sum(int(v) for v in ns(sec).values()) == 22, sec  # every dimension covers the population once


def test_a_cell_under_ten_units_returns_n_only_and_the_minimum_is_a_parameter_set_once():
    assert open(SQL_16, encoding="utf-8").read().count("10 AS MIN_N") == 1
    for r in result()[1]:
        if r[0].startswith("N") and r[0][:2] in ("N1", "N2", "N3", "N4", "N6") and r[3] != "n":
            assert int(block(r[0], r[1])["n"]) >= 10, r
    assert block("N1_NG", "-0.50", 9)["lapse_90_count"] == "0", "with MIN_N 9 the group of 9 is listed"


def test_n5_quantiles_by_oos_year_with_n_only_under_the_minimum():
    a = block("N5_PCTL", "NG|oos_year|2022")  # ten values of 0.6, the two units with no NG are not counted
    assert a == {"n": "10", "min": "0.6000", "p10": "0.6000", "p25": "0.6000", "p50": "0.6000", "p75": "0.6000", "p90": "0.6000", "max": "0.6000"}, a
    b = block("N5_PCTL", "NG|oos_year|2023")  # nine of -0.3 and 2.0
    assert b == {"n": "10", "min": "-0.3000", "p10": "-0.3000", "p25": "-0.3000", "p50": "-0.3000", "p75": "-0.3000", "p90": "-0.0700", "max": "2.0000"}, b
    c = block("N5_PCTL", "NM_MINUS_TSY_1Y|oos_year|2023")  # nine of 0.5 and 0.6
    assert (c["n"], c["min"], c["p90"], c["max"]) == ("10", "0.5000", "0.5100", "0.6000"), c
    assert block("N5_PCTL", "NM_MINUS_TSY_1Y|oos_year|2022")["n"] == "10", "two units have no new-money rate"
    d = block("N5_PCTL", "RG|oos_year|2022")  # two of 0.5, ten of 1.1
    assert (d["n"], d["min"], d["p10"], d["p50"], d["max"]) == ("12", "0.5000", "0.5600", "1.1000", "1.1000"), d
    e = block("N5_PCTL", "RG|oos_year|2023")
    assert (e["n"], e["min"], e["p10"], e["p90"], e["max"]) == ("10", "0.2000", "0.2000", "0.4400", "2.6000"), e
    small = block("N5_PCTL", "NG|oos_year|2022", 11)
    assert small == {"n": "10"}, "10 values with MIN_N 11: n only"
    items = [r[1] for r in result()[1] if r[0] == "N5_PCTL" and r[3] == "n"]
    assert items == ["NG|oos_year|2022", "NG|oos_year|2023", "NM_MINUS_TSY_1Y|oos_year|2022", "NM_MINUS_TSY_1Y|oos_year|2023", "RG|oos_year|2022",
                     "RG|oos_year|2023"], items


def test_n7_plan_linkage_counts():
    got = block("N7_PLAN_LINKAGE", "plan_codes")
    assert got == {"plans_live_codes": "4", "plans_live_pairs": "5", "live_codes_in_product_info": "3", "product_info_codes": "4",
                   "product_info_codes_with_several_short_descs": "1", "live_pairs_without_unit": "2", "live_codes_without_unit": "1"}, got
    assert [r[3] for r in result()[1] if r[0] == "N7_PLAN_LINKAGE"] == ["plans_live_codes", "plans_live_pairs", "live_codes_in_product_info",
                                                                         "product_info_codes", "product_info_codes_with_several_short_descs",
                                                                         "live_pairs_without_unit", "live_codes_without_unit"]


def test_cohort_block_has_the_two_added_means_and_small_cohorts_are_only_counted():
    rows_ = result()[1]
    assert {r[1] for r in rows_ if r[0] == "COHORT"} == {"T_A", "small_cohorts", "listed_cohorts"}
    assert block("COHORT", "small_cohorts") == {"cohort_count": "3"} and block("COHORT", "listed_cohorts") == {"cohort_count": "1"}
    a = block("COHORT", "T_A")
    assert a == {"oos_month_min": "2022-06", "product": "P1", "company": "C1", "term": "3", "initial_rate": "4.0000", "renewal_rate_mode": "5.0000",
                 "tsy_1y_at_oos_mean": "3.9000", "n": "10", "lapse_90_rate": "0.4000", "exchange_90_rate": "0.1000", "cash_90_rate": "0.3000",
                 "death_90_rate": "0.0000", "lapse_90_rate_av_weighted": "0.4000", "ng_mean": "0.6000", "new_money_mean": "4.4000"}, a
    b = block("COHORT", "T_B", 1)  # means over the units that have a value
    assert (b["ng_mean"], b["new_money_mean"]) == ("-0.3000", "5.3000"), b
    c = block("COHORT", "T_C", 1)  # no unit has a value
    assert c["ng_mean"] is None and c["new_money_mean"] is None and c["n"] == "2", c


def test_the_file_only_reads_has_full_paths_and_ends_in_one_result():
    body = F.body_of(SQL_16)
    stmts = M.split(body)
    assert all(re.match(r"(USE|CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD\.LR_STRATEGY\.tmp16_\w+ AS|SELECT)\b", s) for s in stmts)
    assert not re.search(r"\b(INSERT|UPDATE|DELETE|DROP|ALTER|TRUNCATE|MERGE|GRANT)\b", body, re.I)
    assert not any(s.startswith("SELECT") for s in stmts[:-1]) and stmts[-1].startswith("SELECT")
    assert "POLICY_NUM" not in body, "the key column is never read"
    assert "tmp11_" not in re.sub(r"--[^\n]*", "", body) and "tmp15_" not in re.sub(r"--[^\n]*", "", body)
    for s in FP.statements(open(SQL_16, encoding="utf-8").read()):
        assert not FP.bad_targets(s), (FP.bad_targets(s), s[:60])
    assert "IN_FORCE_AT_OOS = 1" in body and "OOS_BEFORE_2021 = 0" in body and "nl_scratch_v4" in body


def test_the_batch_file_runs_file_15_then_file_16():
    text = open(os.path.join(ROOT, "batches", "2026-12-13_new_money.txt"), encoding="utf-8").read()
    assert text.split() == ["sql/15_master_v4.sql", "sql/16_new_money_eda.sql"]
