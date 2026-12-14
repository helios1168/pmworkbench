"""
test_issue_nm_eda.py -- `sql/18_issue_nm_eda.sql` on made-up tables in DuckDB.

Method as test_new_money_eda.py (made-up names from test_master_v4.py / test_master_v5.py, the file run statement by statement, the result checked
against values worked by hand). The made-up table FDB_C.FSCH_C.T_V5 holds the columns the file reads (the added columns under their real names);
its 25 units, 22 in the population (in force, OOS 2021 or later) and 3 outside it:
  I_A  10 units: level 1, term 3, OOS 2022, NM2 rate 4.4 (one unit 4.40000001), NM2_ISSUE_N 10 10 49 12 12 9 5 5 5 4, NG2 0.6, 1y yield 3.9, v4 rate 4.4,
       band level 1 with band rate 4.2; 4 lapses (1 exchange, 3 cash), AV 100000
  I_B  9 units: level 2, term 5, OOS 2023, NM2 rate 5.3, NM2_ISSUE_N 1 1 1 50 50 50 2 2 2, NG2 -0.3, 1y yield 4.8, v4 rate 5.0, band level 2, band rate 5.5
  I_C  2 units: level 0 (no rates, no NG2), term 3, OOS 2022, NM2_ISSUE_N 0, no band level
  I_D  1 unit: level 1, term 7, OOS 2023, NM2 rate 2.6, NM2_ISSUE_N 3, NG2 2.0, 1y yield 2.0, v4 rate 2.6, no band
  3 units outside the population (not in force, OOS before 2021, in force unknown).
Run: `uv run --no-project --python <venv python> --with duckdb --with pandas python tests/run_all.py`.
Snowflake things DuckDB does not settle: PERCENTILE_CONT ... WITHIN GROUP, SUM(COUNT(*)) OVER (PARTITION BY ...) over a GROUP BY, `SELECT * EXCLUDE` over a
UNION subquery, the VALUES alias list M(a, b), ROUND(x, 4) = ROUND(y, 4) on FLOAT.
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
import test_master_v5 as V5  # noqa: E402
import test_full_paths as FP  # noqa: E402

SQL_18 = os.path.join(ROOT, "sql", "18_issue_nm_eda.sql")
D = date
S, I, X = "VARCHAR", "INTEGER", "DOUBLE"
COLS = [("key_a", S), ("m_inforce", I), ("m_pre21", I), ("m_l90", I), ("m_x90", I), ("m_c90", I), ("m_d90", I), ("m_bal", X), ("hold_yrs", I),
        ("m_release", "DATE"), ("m_t1o", X), ("NEW_MONEY_RATE_AT_OOS", X), ("NM2_RATE", X), ("NM2_ISSUE_N", I), ("NM2_MATCH_LEVEL", I),
        ("NM2_BAND_RATE", X), ("NM2_BAND_LEVEL", I), ("NG2", X)]
_n = [0]


def unit(**kw):
    _n[0] += 1
    row = dict(key_a=f"K{_n[0]:07d}", m_inforce=1, m_pre21=0, m_l90=0, m_x90=0, m_c90=0, m_d90=0, m_bal=100000.0, hold_yrs=3, m_release=D(2022, 6, 1),
               m_t1o=3.9, NEW_MONEY_RATE_AT_OOS=4.4, NM2_RATE=4.4, NM2_ISSUE_N=12, NM2_MATCH_LEVEL=1, NM2_BAND_RATE=4.2, NM2_BAND_LEVEL=1, NG2=0.6)
    row.update(kw)
    return row


def rows():
    out = []
    for i, n in enumerate([10, 10, 49, 12, 12, 9, 5, 5, 5, 4]):
        out.append(unit(NM2_ISSUE_N=n, m_l90=1 if i < 4 else 0, m_x90=1 if i == 0 else 0, m_c90=1 if 0 < i < 4 else 0,
                        **({"NM2_RATE": 4.40000001} if i == 9 else {})))
    for n in [1, 1, 1, 50, 50, 50, 2, 2, 2]:
        out.append(unit(hold_yrs=5, m_release=D(2023, 6, 1), m_t1o=4.8, NEW_MONEY_RATE_AT_OOS=5.0, NM2_RATE=5.3, NM2_ISSUE_N=n, NM2_MATCH_LEVEL=2,
                        NM2_BAND_RATE=5.5, NM2_BAND_LEVEL=2, NG2=-0.3))
    for _ in range(2):
        out.append(unit(NEW_MONEY_RATE_AT_OOS=4.0, NM2_RATE=None, NM2_ISSUE_N=0, NM2_MATCH_LEVEL=0, NM2_BAND_RATE=None, NM2_BAND_LEVEL=None, NG2=None))
    out.append(unit(hold_yrs=7, m_release=D(2023, 6, 1), m_t1o=2.0, NEW_MONEY_RATE_AT_OOS=2.6, NM2_RATE=2.6, NM2_ISSUE_N=3, NM2_BAND_RATE=None,
                    NM2_BAND_LEVEL=None, NG2=2.0))
    out.append(unit(m_inforce=0, NG2=9.0, m_l90=1))
    out.append(unit(m_pre21=1, NG2=9.0, m_l90=1, m_release=D(2020, 6, 1)))
    out.append(unit(m_inforce=None, NG2=9.0, m_l90=1))
    return out


DATA = rows()
_CACHE = {}


def result(min_n=None, data=None, tag=None):
    data = DATA if data is None else data
    if (min_n, tag) not in _CACHE:
        duck = V.connect()
        for db in ("FDB_A", "FDB_B", "FDB_C"):
            duck.execute(f"ATTACH ':memory:' AS {db}")
            duck.execute(f"CREATE SCHEMA {db}.FSCH_{db[-1]}")
        duck.execute(f"CREATE TABLE FDB_C.FSCH_C.T_V5 ({', '.join(f'{c} {t}' for c, t in COLS)})")
        for r in data:
            duck.execute(f"INSERT INTO FDB_C.FSCH_C.T_V5 VALUES ({', '.join('?' * len(COLS))})", [r[c] for c, _ in COLS])
        text = open(SQL_18, encoding="utf-8").read()
        if min_n is not None:
            assert text.count("10 AS MIN_N") == 1
            text = text.replace("10 AS MIN_N", f"{min_n} AS MIN_N")
        sql = V5.to_fake5(text)
        stmts = [s for s in M.split(sql) if not s.upper().startswith("USE ")]
        for s in stmts[:-1]:
            duck.execute(s)
        cur = duck.execute(stmts[-1])
        _CACHE[(min_n, tag)] = ([c[0] for c in cur.description], cur.fetchall())
    return _CACHE[(min_n, tag)]


def block(section, item, min_n=None, data=None, tag=None):
    return {r[3]: r[4] for r in result(min_n, data, tag)[1] if r[0] == section and r[1] == item}


def ns(section, min_n=None):
    return {r[1]: r[4] for r in result(min_n)[1] if r[0] == section and r[3] == "n"}


def test_the_result_is_five_text_columns_with_the_sections_in_order_and_no_duplicates():
    names, rows_ = result()
    assert names == ["SECTION", "ITEM", "COLUMN_NAME", "METRIC", "VALUE"], names
    secs = [r[0] for r in rows_]
    assert secs == sorted(secs)
    assert set(secs) == {"I0A_LEVEL", "I0B_LEVEL_BY_OOS_YEAR", "I0C_LEVEL_BY_TERM", "I0D_ISSUE_N", "I0E_BAND_LEVEL", "I1_NG2", "I2_NG2_BY_OOS_YEAR",
                         "I5_PCTL", "I6_EQUAL_TO_V4"}, set(secs)
    assert len({r[:4] for r in rows_}) == len(rows_)
    assert all(c is None or isinstance(c, str) for r in rows_ for c in r)
    assert not ({c for r in rows_ for c in r} & {r["key_a"] for r in DATA}), "no key value in the result"


def test_coverage_by_level_year_term_issue_n_and_band_level():
    assert ns("I0A_LEVEL") == {"0": "2", "1": "11", "2": "9"}
    assert block("I0A_LEVEL", "1") == {"n": "11", "share": "0.5000"} and block("I0A_LEVEL", "2") == {"n": "9"}, "under 10 units: n only"
    assert block("I0A_LEVEL", "2", 1)["share"] == "0.4091"
    assert ns("I0B_LEVEL_BY_OOS_YEAR") == {"0|2022": "2", "1|2022": "10", "1|2023": "1", "2|2023": "9"}
    assert block("I0B_LEVEL_BY_OOS_YEAR", "1|2022") == {"n": "10", "share": "0.8333"}, "share of the year's 12 units"
    assert ns("I0C_LEVEL_BY_TERM") == {"0|3": "2", "1|3": "10", "1|7": "1", "2|5": "9"}
    assert block("I0C_LEVEL_BY_TERM", "2|5", 1)["share"] == "1.0000"
    # NM2_ISSUE_N buckets 1, 2-4, 5-9, 10-49, 50+ (10 and 49 are in 10-49, 50 in 50+, 9 and 5 in 5-9, 4 in 2-4); level 0 is not listed
    assert ns("I0D_ISSUE_N") == {"1|2-4": "2", "1|5-9": "4", "1|10-49": "5", "2|1": "3", "2|2-4": "3", "2|50+": "3"}
    assert block("I0D_ISSUE_N", "1|10-49", 1)["share"] == "0.4545" and block("I0D_ISSUE_N", "2|50+", 1)["share"] == "0.3333"
    assert ns("I0E_BAND_LEVEL") == {"1": "10", "2": "9", "null": "3"} and block("I0E_BAND_LEVEL", "1") == {"n": "10", "share": "0.4545"}


def test_ng2_one_way_and_by_oos_year_buckets_order_and_metrics():
    assert ns("I1_NG2", 1) == {"-0.50": "9", "0.50": "10", "2.00": "1", "null": "2"}  # ordered, null last
    full = dict(n="10", lapse_90_count="4", lapse_90_rate="0.4000", exchange_90_rate="0.1000", cash_90_rate="0.3000", death_90_rate="0.0000",
                lapse_90_rate_av_weighted="0.4000")
    assert block("I1_NG2", "0.50") == full
    assert block("I1_NG2", "-0.50") == {"n": "9"}, "9 units: n only"
    assert ns("I2_NG2_BY_OOS_YEAR", 1) == {"-0.50|2023": "9", "0.50|2022": "10", "2.00|2023": "1", "null|2022": "2"}
    assert block("I2_NG2_BY_OOS_YEAR", "0.50|2022", 1) == full
    assert block("I2_NG2_BY_OOS_YEAR", "0.50|2022") == {"n": "10"}, "a group of 10 but I2 has a group under 10: n only for the whole breakdown"
    for sec in ("I1_NG2", "I2_NG2_BY_OOS_YEAR"):
        assert sum(int(v) for v in ns(sec).values()) == 22, sec  # the population once


def test_a_cell_under_ten_units_returns_n_only_and_the_minimum_is_a_parameter_set_once():
    assert open(SQL_18, encoding="utf-8").read().count("10 AS MIN_N") == 1
    for r in result()[1]:
        if r[0] in ("I1_NG2", "I2_NG2_BY_OOS_YEAR") and r[3] != "n":
            assert int(block(r[0], r[1])["n"]) >= 10, r
    assert block("I1_NG2", "-0.50", 9)["lapse_90_count"] == "0", "with MIN_N 9 the group of 9 is listed"


def test_i5_quantiles_of_the_differences_by_oos_year():
    b = block("I5_PCTL", "NM2_MINUS_TSY_1Y|oos_year|2022")  # ten values of 0.5, the two level-0 units have none
    assert b == {"n": "10", "min": "0.5000", "p10": "0.5000", "p25": "0.5000", "p50": "0.5000", "p75": "0.5000", "p90": "0.5000", "max": "0.5000"}, b
    c = block("I5_PCTL", "NM2_MINUS_TSY_1Y|oos_year|2023")  # nine of 0.5 and 0.6
    assert (c["n"], c["min"], c["p50"], c["p90"], c["max"]) == ("10", "0.5000", "0.5000", "0.5100", "0.6000"), c
    d = block("I5_PCTL", "NM2_MINUS_V4|oos_year|2023")  # 0 (D) and nine of 0.3 (B): p10 is 0.9 of the way from 0 to 0.3
    assert (d["n"], d["min"], d["p10"], d["p25"], d["p90"], d["max"]) == ("10", "0.0000", "0.2700", "0.3000", "0.3000", "0.3000"), d
    e = block("I5_PCTL", "NM2_MINUS_V4|oos_year|2022")  # nine of 0 and one of 1e-8: all 0.0000 at 4 places
    assert (e["n"], e["min"], e["max"]) == ("10", "0.0000", "0.0000"), e
    f = block("I5_PCTL", "NM2_BAND_MINUS_V4|oos_year|2022")
    assert (f["n"], f["min"], f["p50"], f["max"]) == ("10", "-0.2000", "-0.2000", "-0.2000"), f
    assert block("I5_PCTL", "NM2_BAND_MINUS_V4|oos_year|2023") == {"n": "9"}, "nine values: n only"
    g = block("I5_PCTL", "NM2_BAND_MINUS_V4|oos_year|2023", 1)
    assert (g["n"], g["min"], g["max"]) == ("9", "0.5000", "0.5000"), g
    assert block("I5_PCTL", "NM2_BAND_MINUS_TSY_1Y|oos_year|2022")["p50"] == "0.3000"
    items = [r[1] for r in result()[1] if r[0] == "I5_PCTL" and r[3] == "n"]
    assert items == [f"{m}|oos_year|{y}" for m in ("NM2_MINUS_TSY_1Y", "NM2_BAND_MINUS_TSY_1Y", "NM2_MINUS_V4", "NM2_BAND_MINUS_V4") for y in (2022, 2023)], items


def test_i6_share_of_units_where_the_two_new_money_rates_are_equal():
    assert block("I6_EQUAL_TO_V4", "all") == {"n": "20"}, "the level breakdown has a group of 9: the total is n only"
    assert block("I6_EQUAL_TO_V4", "all", 1) == {"n": "20", "equal_count": "11", "share_equal": "0.5500"}  # 10 + 1 of 20 units with both rates
    assert block("I6_EQUAL_TO_V4", "oos_year|2022") == {"n": "10", "equal_count": "10", "share_equal": "1.0000"}, "4.40000001 equals 4.4 at 4 places"
    assert block("I6_EQUAL_TO_V4", "oos_year|2023") == {"n": "10", "equal_count": "1", "share_equal": "0.1000"}
    assert block("I6_EQUAL_TO_V4", "level|1") == {"n": "11"}, "11 units but level 2 has 9: n only for both levels"
    assert block("I6_EQUAL_TO_V4", "level|1", 1) == {"n": "11", "equal_count": "11", "share_equal": "1.0000"}
    assert block("I6_EQUAL_TO_V4", "level|2") == {"n": "9"}, "under 10 units: n only"
    assert block("I6_EQUAL_TO_V4", "level|2", 1) == {"n": "9", "equal_count": "0", "share_equal": "0.0000"}


def split_data(**second):
    """11 units in one NG2 bucket with both rates: 10 as unit() builds them (4 lapses, equal rates) and 1 with `second` (a lapse, unequal rates)."""
    kw = dict(m_l90=1, NM2_RATE=5.0)
    kw.update(second)
    return [unit(m_l90=1 if i < 4 else 0) for i in range(10)] + [unit(**kw)]


def only_n(data, tag, section, items):
    for it in items:
        assert block(section, it, None, data, tag).keys() == {"n"}, (section, it, block(section, it, None, data, tag))


def test_singleton_by_oos_year_cannot_be_recovered_from_i1_and_i2():  # 10 + 1 split of an 11-unit NG2 bucket
    data = split_data(m_release=D(2023, 6, 1))
    one = block("I1_NG2", "0.50", None, data, "year_split")
    assert one["n"] == "11" and one["lapse_90_count"] == "5", "the 11-unit bucket is published (overall lapse count 5)"
    # the 10-group's count (4) is not published: with 5 it would give the singleton's outcome
    only_n(data, "year_split", "I2_NG2_BY_OOS_YEAR", ["0.50|2022", "0.50|2023"])
    assert {r[3] for r in result(None, data, "year_split")[1] if r[0] == "I2_NG2_BY_OOS_YEAR"} == {"n"}


def test_singleton_by_oos_year_cannot_be_recovered_from_the_i6_total():  # 10 + 1 split of 11 units with both rates
    data = split_data(m_release=D(2023, 6, 1))
    only_n(data, "year_split", "I6_EQUAL_TO_V4", ["oos_year|2022", "oos_year|2023", "all"])  # all: 10 equal of 11, the 10-group: 10 equal
    assert block("I6_EQUAL_TO_V4", "all", None, data, "year_split") == {"n": "11"}
    assert block("I6_EQUAL_TO_V4", "level|1", None, data, "year_split")["equal_count"] == "10", "one group of 11 in its breakdown: published"


def test_singleton_by_level_cannot_be_recovered_from_the_i6_total_or_the_level_counts():
    data = split_data(NM2_MATCH_LEVEL=2)
    only_n(data, "level_split", "I6_EQUAL_TO_V4", ["level|1", "level|2", "all"])
    assert block("I6_EQUAL_TO_V4", "oos_year|2022", None, data, "level_split") == {"n": "11", "equal_count": "10", "share_equal": "0.9091"}, \
        "the year breakdown has one group of 11: published"
    # the same split with MIN_N 1: nothing is small, everything is published
    assert block("I6_EQUAL_TO_V4", "all", 1, data, "level_split")["equal_count"] == "10"


def test_the_file_only_reads_has_full_paths_and_ends_in_one_result():
    body = F.body_of(SQL_18)
    stmts = M.split(body)
    assert all(re.match(r"(USE|CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD\.LR_STRATEGY\.tmp18_\w+ AS|SELECT)\b", s) for s in stmts)
    assert not re.search(r"\b(INSERT|UPDATE|DELETE|DROP|ALTER|TRUNCATE|MERGE|GRANT)\b", body, re.I)
    assert not any(s.startswith("SELECT") for s in stmts[:-1]) and stmts[-1].startswith("SELECT")
    assert "POLICY_NUM" not in body, "the key column is never read"
    assert not re.search(r"tmp1[1567]_", re.sub(r"--[^\n]*", "", body))
    for s in FP.statements(open(SQL_18, encoding="utf-8").read()):
        assert not FP.bad_targets(s), (FP.bad_targets(s), s[:60])
    assert "IN_FORCE_AT_OOS = 1" in body and "OOS_BEFORE_2021 = 0" in body and "nl_scratch_v5" in body
