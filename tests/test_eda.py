"""
test_eda.py -- `sql/13_eda.sql` on a made-up third-build table in DuckDB.

The table (FDB_C.FSCH_C.T_V3, made-up column names via test_master_v3.FAKE) is built row by row below; the result is checked against
values worked by hand. Method as test_master_v3.py (names swapped, the file run statement by statement). The file is also run on the
table the third build's file produces from the made-up source data (a smoke test of the column names it reads).
Run: `uv run --no-project --python <venv python> --with duckdb python tests/run_all.py`.

The made-up table, 32 units in the population (in force at OOS, OOS from 2021) and 3 outside it:
  COH_A  12 units: product P1, company C1, term 5, initial rate 3.0, renewal rate 4.10 (8 units) / 4.30 (4), 1 year yield 4.0 (10) / 3.0 (2),
         lapses 6 (exchange 2, cash 3, one lapse that is neither), a death 1; account values 100000 50000 20000 20000 10000 100000
         100000 and 5 x 20000 (the lapsers hold 300000 of 500000); OOS March 2022; owner age 60 (birthday on the OOS date), 59, then 65
  COH_B  9 units (a small cohort): product P1, company C2, 2 cash lapses, account value 100000 each, owner age 92
  COH_C  10 units (the smallest listed): product P2, company C2, term 3, initial rate 4.10, renewal rate 4.35 (5) / 4.45 (5: a tie, the
         lowest wins), 1 lapse by exchange, 2 by cash; account value 100000 (9) and none (1: in neither sum); no birth date, channel or plan name
  one unit without a cohort tag (a cohort of 1): product P3, no renewal rate, account value exactly 1000000
  outside: one not in force, one with OOS before 2021, one in force unknown (all with extreme values and the tag COH_A)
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

fk = V.fk
D = date
S, I, X = "VARCHAR", "INTEGER", "DOUBLE"
COLS = [("key_a", S), ("m_inforce", I), ("m_pre21", I), ("m_l90", I), ("m_x90", I), ("m_c90", I), ("m_d90", I), ("m_rate1", X), ("m_rate0", X),
        ("m_t1o", X), ("m_ttermo", X), ("hold_yrs", I), ("m_band", S), ("m_bal", X), ("m_dob", "DATE"), ("m_release", "DATE"), ("pshort", S),
        ("m_co", S), ("ch", S), ("m_q", S), ("m_plan_name", S), ("m_nullcode", I), ("m_tag", S)]
_n = [0]


def unit(**kw):
    _n[0] += 1
    row = dict(key_a=f"K{_n[0]:07d}", m_inforce=1, m_pre21=0, m_l90=0, m_x90=0, m_c90=0, m_d90=0, m_rate1=4.1, m_rate0=3.0, m_t1o=4.0, m_ttermo=4.0,
               hold_yrs=5, m_band="B2", m_bal=100000.0, m_dob=D(1957, 1, 1), m_release=D(2022, 3, 20), pshort="P1", m_co="C1", ch="W", m_q="Q",
               m_plan_name="Fixed mva 5", m_nullcode=0, m_tag="COH_A")
    row.update(kw)
    return row


def rows():
    out = []
    A_AV = [100000, 50000, 20000, 20000, 10000, 100000, 100000, 20000, 20000, 20000, 20000, 20000]
    A_OUT = [(1, 1, 0, 0)] * 2 + [(1, 0, 1, 0)] * 3 + [(1, 0, 0, 0), (0, 0, 0, 1)] + [(0, 0, 0, 0)] * 5
    for i in range(12):
        l, x, c, d = A_OUT[i]
        out.append(unit(m_l90=l, m_x90=x, m_c90=c, m_d90=d, m_bal=float(A_AV[i]), m_rate1=4.1 if i < 8 else 4.3, m_t1o=4.0 if i < 10 else 3.0,
                        m_dob=D(1962, 3, 15) if i == 0 else D(1962, 3, 16) if i == 1 else D(1957, 1, 1),
                        m_release=D(2022, 3, 15) if i < 2 else D(2022, 3, 5) if i == 11 else D(2022, 3, 20)))
    for i in range(9):
        out.append(unit(m_tag="COH_B", m_co="C2", m_l90=1 if i < 2 else 0, m_c90=1 if i < 2 else 0, m_dob=D(1930, 1, 1), m_release=D(2022, 3, 10),
                        m_plan_name="Plan B", **(dict(m_rate1=4.02, m_rate0=3.77) if i == 8 else {})))
    C_OUT = [(1, 1, 0)] + [(1, 0, 1)] * 2 + [(0, 0, 0)] * 7
    for i in range(10):
        l, x, c = C_OUT[i]
        out.append(unit(m_tag="COH_C", pshort="P2", m_co="C2", hold_yrs=3, m_rate0=4.1, m_rate1=4.35 if i < 5 else 4.45, m_ttermo=None, m_l90=l, m_x90=x, m_c90=c,
                        m_bal=None if i == 9 else 100000.0, m_dob=None, ch=None, m_q="N", m_plan_name=None, m_nullcode=1, m_band="B3",
                        m_release=D(2023, 7, 1) if i == 0 else D(2023, 7, 10)))
    out.append(unit(m_tag=None, pshort="P3", m_co="C3", hold_yrs=7, m_rate0=2.0, m_rate1=None, m_bal=1000000.0, m_dob=D(1950, 6, 1), m_release=D(2024, 1, 1),
                    ch="X", m_plan_name="PLAN A"))
    out.append(unit(m_inforce=0, m_l90=None, m_x90=None, m_c90=None, m_d90=None, m_bal=5000000.0))
    out.append(unit(m_pre21=1, m_l90=1, m_bal=7000000.0, m_release=D(2020, 6, 1)))
    out.append(unit(m_inforce=None, m_l90=None, m_x90=None, m_c90=None, m_d90=None, m_bal=9000000.0))
    return out


DATA = rows()
_CACHE = {}


def make(duck, data=DATA):
    for db in ("FDB_C",):
        duck.execute(f"ATTACH ':memory:' AS {db}")
        duck.execute(f"CREATE SCHEMA {db}.FSCH_C")
    duck.execute(f"CREATE TABLE FDB_C.FSCH_C.T_V3 ({', '.join(f'{c} {t}' for c, t in COLS)})")
    for r in data:
        duck.execute(f"INSERT INTO FDB_C.FSCH_C.T_V3 VALUES ({', '.join('?' * len(COLS))})", [r[c] for c, _ in COLS])


def result(min_n=None, data=DATA):
    k = (min_n, id(data))
    if k not in _CACHE:
        duck = V.connect()
        make(duck, data)
        names, rows_ = V.run_file(duck, V.SQL_13, min_n)
        _CACHE[k] = (names, [(r[0], r[1], r[2] or "", *r[3:]) for r in rows_])
    return _CACHE[k]


def block(section, item=None, rows_=None):
    rows_ = rows_ if rows_ is not None else result()[1]
    return {(r[1], r[3]) if item is None else r[3]: r[4] for r in rows_ if r[0] == section and (item is None or r[1] == item)}


def group(section, item):
    return block(section, item)


FULL = lambda n, lapse, ex, cash, death, avw, cnt=None: dict(
    n=str(n), **({"lapse_90_count": str(cnt)} if cnt is not None else {}), lapse_90_rate=lapse, exchange_90_rate=ex, cash_90_rate=cash, death_90_rate=death,
    lapse_90_rate_av_weighted=avw)


def test_the_result_is_five_text_columns_ordered_by_section_with_no_duplicates():
    names, rows_ = result()
    assert names == ["SECTION", "ITEM", "COLUMN_NAME", "METRIC", "VALUE"], names
    secs = [r[0] for r in rows_]
    assert secs == sorted(secs)
    assert {s for s in secs} == {"A_POPULATION", "COHORT"} | {s for s in secs if re.match(r"D\d\d_", s)}
    assert len({s for s in secs if re.match(r"D\d\d_", s)}) == 16
    assert len({r[:4] for r in rows_}) == len(rows_)
    assert all(c is None or isinstance(c, str) for r in rows_ for c in r)


def test_only_the_population_is_used_and_no_key_value_comes_back():
    rows_ = result()[1]
    assert [r for r in rows_ if r[0] == "A_POPULATION"] == [("A_POPULATION", "population", fk("IN_FORCE_AT_OOS") + "|" + fk("OOS_BEFORE_2021"), "n", "32")]
    cells = {c for r in rows_ for c in r}
    assert not (cells & {r["key_a"] for r in DATA}), "no key value in the result"
    for sec in {r[0] for r in rows_ if r[0].startswith("D")}:
        assert sum(int(r[4]) for r in rows_ if r[0] == sec and r[3] == "n") == 32, sec  # every dimension covers the population once


def test_renewal_rate_buckets_are_quarter_points_by_lower_bound_with_a_null_group():
    sec = "D01_RENEWAL_RATE"
    items = [r[1] for r in result()[1] if r[0] == sec and r[3] == "n"]
    assert items == ["4.00", "4.25", "null"], items  # ordered by the bound, null last
    assert group(sec, "4.00") == FULL(17, "0.4706", "0.1176", "0.2941", "0.0588", "0.3788", cnt=8)
    assert group(sec, "4.25") == FULL(14, "0.2143", "0.0714", "0.1429", "0.0000", "0.3061", cnt=3)
    assert group(sec, "null") == {"n": "1"}, "a group under 10 units returns its count only"


def test_difference_buckets_round_before_bucketing_so_a_value_on_the_boundary_stays_in_its_bucket():
    # 4.02 - 3.77 is 0.24999999999999956 in floating point (the last unit of COH_B): it belongs to the 0.25 bucket
    sec = "D02_RENEWAL_MINUS_INITIAL"
    assert [r[1] for r in result()[1] if r[0] == sec and r[3] == "n"] == ["0.25", "1.00", "1.25", "null"]
    assert group(sec, "1.25")["n"] == "4" and group(sec, "null") == {"n": "1"}
    assert group(sec, "0.25") == FULL(11, "0.2727", "0.0909", "0.1818", "0.0000", "0.3000", cnt=3)  # COH_C and the boundary unit; 300000 / 1000000
    assert group(sec, "1.00") == FULL(16, "0.5000", "0.1250", "0.3125", "0.0625", "0.4098", cnt=8)  # the 17 units of renewal rate 4.00 without the boundary unit; 500000 / 1220000
    assert block("D03_RENEWAL_MINUS_TSY_1Y", "0.00")["n"] == "17" and block("D03_RENEWAL_MINUS_TSY_1Y", "0.25")["n"] == "12"
    assert block("D03_RENEWAL_MINUS_TSY_1Y", "1.25")["n"] == "2" and block("D03_RENEWAL_MINUS_TSY_1Y", "null") == {"n": "1"}
    d4 = {r[1]: r[4] for r in result()[1] if r[0] == "D04_RENEWAL_MINUS_TSY_TERM" and r[3] == "n"}
    assert d4 == {"0.00": "17", "0.25": "4", "null": "11"}, d4  # no yield at the term for the 10 + 1 units


def test_the_account_value_weighted_rate_is_a_ratio_and_leaves_out_a_unit_without_an_account_value():
    sec = "D07_ACCOUNT_VALUE"
    assert group(sec, "4_100k_to_250k") == FULL(21, "0.3333", "0.0952", "0.1905", "0.0476", "0.3333", cnt=7)  # 700000 / 2100000
    assert group(sec, "1_lt_25k") == {"n": "8"} and group(sec, "3_50k_to_100k") == {"n": "1"}
    assert group(sec, "6_1m_plus") == {"n": "1"}, "exactly 1000000 is in the top bucket"
    assert group(sec, "7_null") == {"n": "1"}
    assert group("D09_PRODUCT", "P2") == FULL(10, "0.3000", "0.1000", "0.2000", "0.0000", "0.3333", cnt=3)  # 300000 / 900000: the unit without a value is in neither
    assert group("D09_PRODUCT", "P1") == FULL(21, "0.3810", "0.0952", "0.2381", "0.0476", "0.3571", cnt=8)  # 500000 / 1400000
    assert group("D09_PRODUCT", "P3") == {"n": "1"}
    assert {r[3] for r in result()[1] if r[0].startswith("D")} == {"n", "lapse_90_count", "lapse_90_rate", "exchange_90_rate", "cash_90_rate", "death_90_rate",
                                                                   "lapse_90_rate_av_weighted"}, "no sum of an account value is a metric"


def test_owner_age_at_oos_counts_a_birthday_on_the_oos_date():
    sec = "D08_OWNER_AGE_AT_OOS"
    got = {r[1]: r[4] for r in result()[1] if r[0] == sec and r[3] == "n"}
    assert got == {"1_lt_60": "1", "2_60_to_64": "1", "3_65_to_69": "10", "4_70_to_74": "1", "6_80_plus": "9", "7_null": "10"}, got
    assert group(sec, "3_65_to_69") == FULL(10, "0.4000", "0.0000", "0.3000", "0.1000", "0.4286", cnt=4)  # 150000 / 350000
    assert group(sec, "7_null") == FULL(10, "0.3000", "0.1000", "0.2000", "0.0000", "0.3333", cnt=3)
    assert group(sec, "6_80_plus") == {"n": "9"}


def test_the_other_dimensions_label_and_split_the_population():
    n = lambda sec: {r[1]: r[4] for r in result()[1] if r[0] == sec and r[3] == "n"}
    assert n("D05_SURRENDER_CHARGE_PERIOD") == {"3": "10", "5": "21", "7": "1"}
    assert n("D06_PREMIUM_BAND_CD") == {"B2": "22", "B3": "10"}
    assert n("D10_COMPANY") == {"C1": "12", "C2": "19", "C3": "1"}
    assert n("D11_CHANNEL") == {"W": "21", "X": "1", "null": "10"}
    assert n("D12_QUALIFIED") == {"N": "10", "Q": "22"}
    assert n("D13_MVA") == {"mva": "12", "no_mva": "10", "null": "10"}  # 'Fixed mva 5' in lower case counts
    assert group("D13_MVA", "no_mva") == FULL(10, "0.2000", "0.0000", "0.2000", "0.0000", "0.1053", cnt=2)  # 200000 / 1900000
    assert n("D14_OOS_QUARTER") == {"2022Q1": "21", "2023Q3": "10", "2024Q1": "1"}
    assert n("D15_OOS_YEAR_BY_RENEWAL_MINUS_TSY_1Y") == {"2022|0.00": "17", "2022|0.25": "2", "2022|1.25": "2", "2023|0.25": "10", "2024|null": "1"}
    assert n("D16_INITIAL_ROW_NULL_CODE") == {"0": "22", "1": "10"}
    assert group("D16_INITIAL_ROW_NULL_CODE", "1")["lapse_90_count"] == "3"


def test_cohort_blocks_for_cohorts_of_10_or_more_and_one_line_for_the_small_ones():
    rows_ = result()[1]
    items = [r[1] for r in rows_ if r[0] == "COHORT"]
    assert set(items) == {"COH_A", "COH_C", "small_cohorts", "listed_cohorts"}, set(items)
    assert "COH_B" not in {c for r in rows_ for c in r}, "a cohort of 9 is not listed"
    assert block("COHORT", "small_cohorts") == {"cohort_count": "2"}  # COH_B and the unit without a tag
    assert block("COHORT", "listed_cohorts") == {"cohort_count": "2"}
    a = block("COHORT", "COH_A")
    assert a == {"oos_month_min": "2022-03", "product": "P1", "company": "C1", "term": "5", "initial_rate": "3.0000", "renewal_rate_mode": "4.1000",
                 "tsy_1y_at_oos_mean": "3.8333", "n": "12", "lapse_90_rate": "0.5000", "exchange_90_rate": "0.1667", "cash_90_rate": "0.2500",
                 "death_90_rate": "0.0833", "lapse_90_rate_av_weighted": "0.6000"}, a
    c = block("COHORT", "COH_C")
    assert c == {"oos_month_min": "2023-07", "product": "P2", "company": "C2", "term": "3", "initial_rate": "4.1000", "renewal_rate_mode": "4.3500",
                 "tsy_1y_at_oos_mean": "4.0000", "n": "10", "lapse_90_rate": "0.3000", "exchange_90_rate": "0.1000", "cash_90_rate": "0.2000",
                 "death_90_rate": "0.0000", "lapse_90_rate_av_weighted": "0.3333"}, c  # the renewal rate tie: the lower value
    order = [r[1] for r in rows_ if r[0] == "COHORT" and r[3] == "n"]
    assert order == ["COH_A", "COH_C"], "by the first OOS month"


def test_the_cohort_minimum_is_a_parameter_set_once():
    text = open(V.SQL_13, encoding="utf-8").read()
    assert text.count("10 AS MIN_N") == 1 and "MIN_N" in text
    rows_ = result(min_n=9)[1]  # the cohort of 9 is listed, one lapse-count row more per group of 9
    assert {r[1] for r in rows_ if r[0] == "COHORT"} == {"COH_A", "COH_B", "COH_C", "small_cohorts", "listed_cohorts"}
    assert block("COHORT", "small_cohorts", rows_) == {"cohort_count": "1"}
    assert block("D08_OWNER_AGE_AT_OOS", "6_80_plus", rows_)["lapse_90_count"] == "2"
    low = result(min_n=1)[1]
    assert block("D01_RENEWAL_RATE", "null", low)["lapse_90_rate"] == "0.0000"


def test_the_file_only_reads_and_ends_in_one_result():
    body = F.body_of(V.SQL_13)
    stmts = M.split(body)
    assert all(re.match(r"(USE|CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD\.LR_STRATEGY\.tmp13_\w+ AS|SELECT)\b", s) for s in stmts)
    assert not re.search(r"\b(INSERT|UPDATE|DELETE|DROP|ALTER|TRUNCATE|MERGE|GRANT)\b", body, re.I)
    assert not any(s.startswith("SELECT") for s in stmts[:-1]) and stmts[-1].startswith("SELECT")
    base = [s for s in stmts if s.startswith("CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp13_base")][0]
    assert "POLICY_NUM" not in body, "the key column is never read"
    assert "IN_FORCE_AT_OOS = 1" in base and "OOS_BEFORE_2021 = 0" in base


def test_it_runs_on_the_table_the_third_build_makes_from_the_made_up_source_data():
    duck = V.pipeline(fresh=True)[0]
    names, rows_ = V.run_file(duck, V.SQL_13, 1)
    assert names == ["SECTION", "ITEM", "COLUMN_NAME", "METRIC", "VALUE"]
    pop = [r for r in rows_ if r[0] == "A_POPULATION"][0][4]
    t = V.table(duck, "FDB_C.FSCH_C.T_V3")
    assert pop == str(sum(1 for r in t.values() if r["m_inforce"] == 1 and r["m_pre21"] == 0)), pop
    cells = {c for r in rows_ for c in r}
    assert not (cells & set(t)), "no key value in the result"
