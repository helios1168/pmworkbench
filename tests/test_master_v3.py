"""
test_master_v3.py -- `sql/11_master_v3.sql` on made-up tables in DuckDB (and the shared harness of test_v3_checks.py / test_eda.py).

Same method as test_master_build.py (real names swapped for fake ones, the file run statement by statement; shims: TRY_TO_DATE,
TRY_TO_NUMBER, DATEADD(YEAR / 'day'), ASOF JOIN ... MATCH_CONDITION; USE statements dropped). The made-up data are the second
build's (test_master_build.py) plus the units below; the second build's file (sql/10_master_build.sql) is run on the same tables
so the two tables can be compared. Extra swaps: `DSPER_PROJ_CODE IS DISTINCT FROM 'C'`, the Treasury table and its columns.
Run: `uv run --no-project --python <venv python> --with duckdb python tests/run_all.py`.

Extra units (OOS date of the plans with a 1 year hold: issue + 1 year; the plan with a hold of k years: issue + k years):
  PM  a coded row (code B2, start 2017) and a NULL-code row with a LATER start (it would win v2's ordering if allowed): the coded row stays
  PN  a NULL-code row only (with a follow-on chain): the fallback
  PQ  a coded row whose band minimum is above the deposit, and a NULL-code row: the fallback
  PO  follow-on rows only: no initial rate, not in either table
  PR  a NULL-code row whose window is not the rate date's: not linked
  PT2 PT3 PT4 PT5 PT6 PT7 PT10  plans with a hold of k years, one unit each, issued so that the OOS date is 2022-06-01
  XN  plan PT3, issued 2009-06-01: the issue date is before the first Treasury date
  O1..O13  plan PA, issued 2019-06-01 (OOS 2020-06-01): terminations at 0, 5, 10, 20, 30, 90, 91 days, before OOS, undated; tran / dist codes
  B1 B2  plan PA, OOS 2020-12-31 and 2021-01-01
Treasury (percent): a row on 31 May of each year 2012-2022 (1y = yy + 0.1, 3y = yy + 0.3, 5y = yy + 0.5, 7y = yy + 0.7, 10y = yy + 1.0, yy = the
two digit year), a second row on 2020-05-31 (1y 20.2, 3y 20.0: the larger value per maturity is kept), and a row on 2022-06-01 with no 7y and
10y (the previous values are carried).
What DuckDB cannot prove about the work database: the type of TIME_INDEX (a date here), DATEDIFF / QUARTER / window behaviour on Snowflake,
that the Treasury table has the five maturity columns as named, and the role's right to create the table.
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
import test_master_build as B  # noqa: E402

SQL_10 = os.path.join(ROOT, "sql", "10_master_build.sql")
SQL_11 = os.path.join(ROOT, "sql", "11_master_v3.sql")
SQL_12 = os.path.join(ROOT, "sql", "12_v3_checks.sql")
SQL_13 = os.path.join(ROOT, "sql", "13_eda.sql")
D = date

FAKE = dict(B.FAKE)
FAKE.update({
    "SSDB_PROD.LR_STRATEGY.nl_scratch_v3": "FDB_C.FSCH_C.T_V3", "SSDB_PROD.LR_STRATEGY.TSR_YIELD_CURVE_DAILY": "FDB_C.FSCH_C.T_TSY",
    "TIME_INDEX": "ts_d", "MATURITY_1Y": "ts_1", "MATURITY_3Y": "ts_3", "MATURITY_5Y": "ts_5", "MATURITY_7Y": "ts_7", "MATURITY_10Y": "ts_10",
    "INITIAL_ROW_NULL_CODE": "m_nullcode", "OOS_BEFORE_2021": "m_pre21", "DAYS_TO_FIRST_TERM_AFTER_OOS": "m_days",
    "LAPSE_90": "m_l90", "EXCHANGE_90": "m_x90", "CASH_90": "m_c90", "DEATH_90": "m_d90", "ANNUIT_90": "m_a90",
    "TSY_1Y_AT_OOS": "m_t1o", "TSY_3Y_AT_OOS": "m_t3o", "TSY_5Y_AT_OOS": "m_t5o", "TSY_7Y_AT_OOS": "m_t7o", "TSY_10Y_AT_OOS": "m_t10o",
    "TSY_1Y_AT_ISSUE": "m_t1i", "TSY_3Y_AT_ISSUE": "m_t3i", "TSY_5Y_AT_ISSUE": "m_t5i", "TSY_7Y_AT_ISSUE": "m_t7i", "TSY_10Y_AT_ISSUE": "m_t10i",
    "TSY_AT_TERM_AT_OOS": "m_ttermo", "TSY_AT_TERM_INTERPOLATED": "m_tinterp",
})
VALUES3 = M.VALUES + [(r"(DSPER_PROJ_CODE\s+IS\s+DISTINCT\s+FROM\s+)'C'", r"\1'FO'")]
FEED = D(2026, 11, 24)


def fk(real):
    return FAKE[real]


def to_fake3(sql):
    sql = re.sub(r"SSDB_PROD\.LR_STRATEGY\.(tmp\w*)", r"\1", sql)  # temporary tables: the schema path is dropped
    for pat, rep in VALUES3:
        sql = re.sub(pat, rep, sql)
    names = "|".join(re.escape(n) for n in sorted(FAKE, key=len, reverse=True))
    return re.sub(rf"(?<!\w)(?:{names})(?!\w)", lambda m: FAKE[m.group(0)], sql)


def prepare(path, min_n=None):
    text = open(path, encoding="utf-8").read()
    if min_n is not None:
        assert text.count("10 AS MIN_N") == 1, path
        text = text.replace("10 AS MIN_N", f"{min_n} AS MIN_N")
    sql = to_fake3(text)
    sql = re.sub(r"DATEADD\(\s*YEAR\s*,", "ADD_YEARS(", sql)  # shim
    sql = re.sub(r"DATEADD\(\s*'day'\s*,", "ADD_DAYS(", sql)  # shim
    sql = sql.replace("ASOF JOIN", "ASOF LEFT JOIN")  # shim
    sql = re.sub(r"MATCH_CONDITION\s*\(([^()\n]*)\)\s*ON\s+([^\n]+)", r"ON \2 AND \1", sql)  # shim
    return [s for s in M.split(sql) if not s.upper().startswith("USE ")]  # shim: USE dropped


def connect():
    import duckdb

    duck = duckdb.connect()
    M.shim(duck)
    duck.execute("CREATE MACRO ADD_DAYS(n, d) AS CAST(d + to_days(CAST(n AS INTEGER)) AS DATE)")
    duck.execute("CREATE MACRO TRY_TO_NUMBER(x) AS TRY_CAST(x AS BIGINT)")
    return duck


def run_file(duck, path, min_n=None):
    """(names, rows) of the file's last statement; the statements before it are executed."""
    stmts = prepare(path, min_n)
    for s in stmts[:-1]:
        duck.execute(s)
    cur = duck.execute(stmts[-1])
    return [c[0] for c in cur.description], cur.fetchall()


def ymd(d):
    return d.year * 10000 + d.month * 100 + d.day


# ---- made-up extra data -------------------------------------------------------------------------------------------------
def add_plan(duck, plan, hold=1):
    duck.execute("INSERT INTO FDB_A.FSCH_A.T_PLAN VALUES ('CO1', ?, ?, " + ", ".join(["?"] * 17) + ")", [plan, "T_" + plan, *([5] * hold + [0] * (17 - hold))])


def add_rates(duck, rows):
    for r in rows:
        duck.execute("INSERT INTO FDB_A.FSCH_A.T_RATE VALUES (" + ", ".join(["?"] * 11) + ")", list(r))


def add_unit(duck, key, plan, issue, dep=100, terms=()):
    """A population unit with an issue transaction (rate date = issue date), details, and termination rows (eff, item, tran, dist)."""
    duck.execute("INSERT INTO FDB_B.FSCH_B.T_POP_A VALUES (?, 'PC1', 'PL1', 'SRC', 'WOK', '2017-06-01', 'CMP', 'Q', 'N', 'X', NULL)", [key])
    duck.execute("INSERT INTO FDB_A.FSCH_A.T_TXN VALUES (" + ", ".join(["?"] * 19) + ")", list(F.tx(key, "K_ISS", issue, 1, 0.05, dep, issue)))
    duck.execute("INSERT INTO FDB_A.FSCH_A.T_DET VALUES (?, 'CO1', ?, 'SYS', 60, 'ST', 19600101)", [key, plan])
    for eff, item, tran, dist in terms:
        duck.execute("INSERT INTO FDB_A.FSCH_A.T_TXN VALUES (" + ", ".join(["?"] * 19) + ")", list(F.tx(key, "K_TRM", eff, item, tran=tran, dist=dist)))


OUTCOME = {  # unit: terminations (eff, item, tran, dist)
    "O1": [(20200830, 1, "S", "7")],  # day 90
    "O2": [(20200831, 1, "S", "7")],  # day 91
    "O3": [(20200601, 1, "S", "6")],  # day 0, exchange
    "O4": [(20200611, 1, "R", "7")],
    "O5": [(20200611, 1, "R", "6")],  # R with distribution code 6
    "O6": [(20200606, 1, "S", None)],  # no distribution code
    "O7": [(20200701, 1, "D", "4")],
    "O8": [(20200701, 1, "A", "7")],
    "O9": [],
    "O10": [(20200101, 1, "S", "7")],  # before OOS
    "O11": [(20201340, 1, "S", "7")],  # date does not parse
    "O12": [(20200606, 1, "W", "7"), (20200621, 2, "S", "7")],  # the first termination is not a lapse
    "O13": [(20200831, 1, "S", "6")],  # exchange on day 91
}
KEY = {}


def extras(duck):
    duck.execute("CREATE TABLE FDB_C.FSCH_C.T_TSY (ts_d DATE, ts_1 DOUBLE, ts_3 DOUBLE, ts_5 DOUBLE, ts_7 DOUBLE, ts_10 DOUBLE)")
    rows = [(D(y, 5, 31), y - 2000 + 0.1, y - 2000 + 0.3, y - 2000 + 0.5, y - 2000 + 0.7, y - 2000 + 1.0) for y in range(2012, 2023)]
    rows += [(D(2020, 5, 31), 20.2, 20.0, 20.5, 20.7, 21.0), (D(2022, 6, 1), 99.1, 99.3, 99.5, None, None)]
    for r in rows:
        duck.execute("INSERT INTO FDB_C.FSCH_C.T_TSY VALUES (?, ?, ?, ?, ?, ?)", list(r))
    RT = B.RT
    for plan in ("PM", "PN", "PQ", "PO", "PR"):
        add_plan(duck, plan)
    add_rates(duck, [
        RT(20170101, 20991231, "PM", "B2", 5.0, 71, "711"), RT(20180101, 20991231, "PM", None, 9.0, 72, "712"),
        RT(20170101, 20991231, "PM", "FO", 2.0, 711, None), RT(20170101, 20991231, "PM", "FO", 6.0, 712, None),
        RT(20170101, 20991231, "PN", None, 4.0, 61, "611"), RT(20190101, 20201231, "PN", "FO", 3.5, 611, None),
        RT(20170101, 20991231, "PQ", "B3", 5.0, 81, "811"), RT(20170101, 20991231, "PQ", None, 4.0, 82, "821"),
        RT(20170101, 20991231, "PQ", "FO", 1.0, 811, None), RT(20170101, 20991231, "PQ", "FO", 3.0, 821, None),
        RT(20170101, 20991231, "PO", "FO", 1.0, 91, None),
        RT(20100101, 20101231, "PR", None, 4.0, 95, None),
    ])
    for key, plan in (("N0000001", "PN"), ("N0000002", "PM"), ("N0000003", "PQ"), ("N0000004", "PO"), ("N0000005", "PR")):
        add_unit(duck, key, plan, 20190601)
    for k in (2, 3, 4, 5, 6, 7, 10):
        plan = f"PT{k}"
        add_plan(duck, plan, k)
        add_rates(duck, [RT(20000101, 20991231, plan, "B2", 5.0, 900 + k, None)])
        add_unit(duck, f"X{k:07d}", plan, ymd(D(2022 - k, 6, 1)))
    add_unit(duck, "XN000000", "PT3", 20090601)
    for i, (u, terms) in enumerate(OUTCOME.items(), 1):
        add_unit(duck, f"O{i:07d}", "PA", 20190601, terms=terms)
        KEY[u] = f"O{i:07d}"
    add_unit(duck, "B0000001", "PA", 20191231)
    add_unit(duck, "B0000002", "PA", 20200101)


_CACHE = {}


def pipeline(fresh=False):
    """(duck, final rows of file 11): the second build's file 10 and the third's file 11 run on the same made-up tables."""
    if not fresh and "p" in _CACHE:
        return _CACHE["p"]
    duck = connect()
    B.build(duck)
    extras(duck)
    run_file(duck, SQL_10)
    names, rows = run_file(duck, SQL_11)
    out = (duck, names, rows)
    if not fresh:
        _CACHE["p"] = out
    return out


def table(duck, name):
    cur = duck.execute(f"SELECT * FROM {name}")
    cols = [c[0] for c in cur.description]
    return {r[cols.index("key_a")]: dict(zip(cols, r)) for r in cur.fetchall()}


def v3():
    return table(pipeline()[0], "FDB_C.FSCH_C.T_V3")


def v2():
    return table(pipeline()[0], "FDB_C.FSCH_C.T_V2")


def near(a, b):
    return (a is None and b is None) or (a is not None and b is not None and abs(a - b) < 1e-9)


# ---- (a) the initial-rate pick --------------------------------------------------------------------------------------------
def test_units_in_the_second_table_get_exactly_its_pick_in_every_column():
    a, b = v2(), v3()
    assert set(a) <= set(b)
    assert len(a) == 33, len(a)
    for key, row in a.items():
        for col, val in row.items():
            assert near(val, b[key][col]) if isinstance(val, float) or isinstance(b[key][col], float) else val == b[key][col], (col, val, b[key][col])
        assert b[key]["m_nullcode"] == 0, "a unit with a coded row never gets the flag"


def test_a_coded_row_beats_a_null_code_row_with_a_later_start():
    pm = v3()["N0000002"]
    assert pm["m_band"] == "B2" and pm["m_nullcode"] == 0 and pm["rt_pband"] == "PB71"
    assert near(pm["m_rate1"], 2.0), "the chain of the coded row (item 711), not the null-code row's (item 712, rate 6.0)"
    assert near(v2()["N0000002"]["m_rate1"], 2.0)


def test_a_unit_with_only_null_code_rows_falls_back_to_one_and_is_flagged():
    pn = v3()["N0000001"]
    assert pn["m_nullcode"] == 1 and pn["m_band"] is None and pn["min_amt"] == 0 and pn["rt_pband"] == "PB61"
    assert near(pn["m_rate1"], 3.5) and pn["m_hops"] == 1 and pn["m_noflag"] == 0, "the chain of a null-code row is walked"
    assert "N0000001" not in v2()


def test_a_unit_whose_coded_row_does_not_qualify_falls_back_to_the_null_code_row():
    pq = v3()["N0000003"]  # deposit 100, the coded row's minimum is 300
    assert pq["m_nullcode"] == 1 and pq["m_band"] is None and near(pq["m_rate1"], 3.0)
    assert "N0000003" not in v2()


def test_follow_on_rows_and_a_null_code_row_outside_the_window_still_link_nothing():
    assert "N0000004" not in v3() and "N0000005" not in v3()
    assert B.K["D1"] not in v3()
    assert len(v3()) == 35 and sum(r["m_nullcode"] for r in v3().values()) == 2


# ---- (b) outcome columns -------------------------------------------------------------------------------------------------
def out(u):
    r = v3()[KEY[u]]
    return {k: r[k] for k in ("m_inforce", "m_days", "m_l90", "m_x90", "m_c90", "m_d90", "m_a90")}


def test_day_arithmetic_of_the_made_up_dates():
    assert (D(2020, 8, 30) - D(2020, 6, 1)).days == 90 and (D(2020, 8, 31) - D(2020, 6, 1)).days == 91


def test_the_ninety_day_edge_day_90_counts_and_day_91_does_not():
    assert out("O1") == dict(m_inforce=1, m_days=90, m_l90=1, m_x90=0, m_c90=1, m_d90=0, m_a90=0)
    assert out("O2") == dict(m_inforce=1, m_days=91, m_l90=0, m_x90=0, m_c90=0, m_d90=0, m_a90=0)
    assert out("O13") == dict(m_inforce=1, m_days=91, m_l90=0, m_x90=0, m_c90=0, m_d90=0, m_a90=0), "an exchange on day 91 is not an exchange_90"


def test_outcomes_by_tran_code_and_distribution_code():
    assert out("O3") == dict(m_inforce=1, m_days=0, m_l90=1, m_x90=1, m_c90=0, m_d90=0, m_a90=0), "S with 6 on day 0: exchange, not cash"
    assert out("O4") == dict(m_inforce=1, m_days=10, m_l90=1, m_x90=0, m_c90=1, m_d90=0, m_a90=0), "R is a lapse and cash"
    assert out("O5") == dict(m_inforce=1, m_days=10, m_l90=1, m_x90=0, m_c90=0, m_d90=0, m_a90=0), "R with 6: a lapse, neither exchange nor cash"
    assert out("O6") == dict(m_inforce=1, m_days=5, m_l90=1, m_x90=0, m_c90=1, m_d90=0, m_a90=0), "no distribution code: cash"
    assert out("O7") == dict(m_inforce=1, m_days=30, m_l90=0, m_x90=0, m_c90=0, m_d90=1, m_a90=0)
    assert out("O8") == dict(m_inforce=1, m_days=30, m_l90=0, m_x90=0, m_c90=0, m_d90=0, m_a90=1)
    assert out("O9") == dict(m_inforce=1, m_days=None, m_l90=0, m_x90=0, m_c90=0, m_d90=0, m_a90=0), "no termination: days null, flags 0"
    assert out("O12") == dict(m_inforce=1, m_days=5, m_l90=0, m_x90=0, m_c90=0, m_d90=0, m_a90=0), "only the first termination counts"


def test_outcome_columns_are_null_unless_the_unit_is_in_force_at_oos():
    nulls = dict(m_days=None, m_l90=None, m_x90=None, m_c90=None, m_d90=None, m_a90=None)
    assert out("O10") == dict(m_inforce=0, **nulls), "a termination before OOS"
    assert out("O11") == dict(m_inforce=None, **nulls), "a termination row without a usable date"
    assert v3()[KEY["O10"]]["m_t_date"] is None, "the only termination is before OOS"


def test_oos_before_2021_flag_at_the_boundary():
    r = v3()
    assert r["B0000001"]["m_release"] == D(2020, 12, 31) and r["B0000001"]["m_pre21"] == 1
    assert r["B0000002"]["m_release"] == D(2021, 1, 1) and r["B0000002"]["m_pre21"] == 0
    assert r[B.K["U1"]]["m_pre21"] == 1 and r[B.K["U4"]]["m_pre21"] == 0


# ---- (c) Treasury -------------------------------------------------------------------------------------------------------
def tsy(key, which):
    r = v3()[key]
    return tuple(r[f"m_t{m}{which}"] for m in ("1", "3", "5", "7", "10"))


def test_treasury_as_of_the_oos_and_issue_dates_with_a_value_carried_forward():
    u4 = B.K["U4"]  # OOS 2022-06-01 (a series date with no 7y / 10y), issue 2021-06-01
    got = tsy(u4, "o")
    assert all(near(a, b) for a, b in zip(got, (99.1, 99.3, 99.5, 22.7, 23.0))), got
    got = tsy(u4, "i")
    assert all(near(a, b) for a, b in zip(got, (21.1, 21.3, 21.5, 21.7, 22.0))), got
    u1 = B.K["U1"]  # OOS 2020-06-01: as of 2020-05-31, two rows, the larger value per maturity; issue 2019-06-01
    got = tsy(u1, "o")
    assert all(near(a, b) for a, b in zip(got, (20.2, 20.3, 20.5, 20.7, 21.0))), got
    got = tsy(u1, "i")
    assert all(near(a, b) for a, b in zip(got, (19.1, 19.3, 19.5, 19.7, 20.0))), got
    c1 = B.K["C1"]  # after the last series date: the last row
    assert all(near(a, b) for a, b in zip(tsy(c1, "o"), (99.1, 99.3, 99.5, 22.7, 23.0)))


def test_treasury_is_null_before_the_first_series_date_and_the_row_count_does_not_grow():
    xn = tsy("XN000000", "i")  # issue 2009-06-01, first series date 2012-05-31
    assert xn == (None,) * 5
    got = tsy("XN000000", "o")  # OOS 2012-06-01: the 2012-05-31 row
    assert all(near(a, b) for a, b in zip(got, (12.1, 12.3, 12.5, 12.7, 13.0))), got
    assert len(v3()) == len(set(v3())) == 35, "the date join adds no rows (two series rows on one date are one)"


def test_treasury_at_the_surrender_charge_period_exact_and_interpolated():
    def term(k):
        r = v3()[f"X{k:07d}"]
        return r["hold_yrs"], r["m_ttermo"], r["m_tinterp"]

    # OOS 2022-06-01: 3y 99.3, 5y 99.5, 7y 22.7 (carried), 10y 23.0 (carried)
    assert term(3)[0] == 3 and near(term(3)[1], 99.3) and term(3)[2] == 0
    assert near(term(5)[1], 99.5) and term(5)[2] == 0
    assert near(term(7)[1], 22.7) and term(7)[2] == 0
    assert near(term(10)[1], 23.0) and term(10)[2] == 0
    assert term(4)[0] == 4 and near(term(4)[1], 99.4) and term(4)[2] == 1, "the middle of the 3 and 5 year yields"
    assert term(6)[0] == 6 and near(term(6)[1], 61.1) and term(6)[2] == 1, "the middle of the 5 and 7 year yields"
    assert term(2)[0] == 2 and term(2)[1] is None and term(2)[2] is None, "no neighbours defined for 2"
    u1 = v3()[B.K["U1"]]  # a 1 year hold: no yield
    assert u1["hold_yrs"] == 1 and u1["m_ttermo"] is None and u1["m_tinterp"] is None


# ---- the file --------------------------------------------------------------------------------------------------------------
def test_v3_writes_one_new_table_and_never_touches_the_earlier_ones():
    duck = pipeline()[0]
    assert duck.execute("SELECT key_a, m_bal FROM FDB_C.FSCH_C.T_MASTER").fetchall() == [("SENTINEL", 1.0)]
    text = open(SQL_11, encoding="utf-8").read()
    assert not re.search(r"nl_scratch(_v2)?\b", re.sub(r"--.*", "", text)), "the file never names the earlier tables"
    body = F.body_of(SQL_11)
    stmts = M.split(body)
    perm = [s for s in stmts if re.match(r"CREATE OR REPLACE TABLE", s)]
    assert len(perm) == 1 and perm[0].startswith("CREATE OR REPLACE TABLE SSDB_PROD.LR_STRATEGY.nl_scratch_v3 AS"), perm[0][:80]
    assert not re.search(r"\b(INSERT|UPDATE|DELETE|DROP|ALTER|TRUNCATE|MERGE|GRANT)\b", body, re.I)
    assert all(re.match(r"(USE|CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD\.LR_STRATEGY\.tmp11_\w+ AS|CREATE OR REPLACE TABLE|SELECT)\b", s) for s in stmts)
    assert text.count("-- v3:") >= 10


def test_the_result_is_five_text_columns_with_counts_and_dates_only():
    _, names, rows = pipeline()
    assert names == ["SECTION", "ITEM", "COLUMN_NAME", "METRIC", "VALUE"], names
    got = {(r[2], r[3]): r[4] for r in rows}
    assert got[(None, "row_count")] == "35" and got[("key_a", "distinct_count")] == "35"
    assert got[("m_feed", "max_date")] == "2026-11-24" and got[(fk("INITIAL_ROW_NULL_CODE"), "unit_count_1")] == "2"
    cells = {c for r in rows for c in r}
    assert not (cells & set(v3())), "no key value comes back"
    assert len(rows) == 5
