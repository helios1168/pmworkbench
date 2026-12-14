"""
test_master_v4.py -- `sql/15_master_v4.sql` on made-up tables in DuckDB (and the shared harness of test_new_money_eda.py).

Method as test_master_v3.py: real names swapped for made-up ones (test_master_v3.FAKE plus the table of this file, kept local: the shared
dict is not changed), the file run statement by statement, the result checked against values worked by hand. Shims: TRY_TO_DATE,
TRY_TO_NUMBER, USE dropped.
Made-up tables: FDB_C.FSCH_C.T_V3 (the units, only the columns the file reads plus two extra ones), FDB_A.FSCH_A.T_RATE (rate rows:
band codes B2 = minimum 0, B3 = 300, B4 = 400, FO = follow-on, none = NULL code), FDB_C.FSCH_C.T_TSY (as test_rate_gaps.py):
  2022-01-03  1y 1.0  3y 2.02  5y 3.0 (a second row of the day has 5y 2.0: the larger is kept)  7y 4.0  10y 5.0
  2022-02-01  1y 1.5  3y 2.5   5y 3.5  7y none (carried 4.0)  10y 5.5
  2022-03-01  1y 2.0  3y 3.0   5y 4.0  7y 5.0   10y 6.0
Unit groups (OOS 2022-06-01 unless noted; rates in percent points; a plan with a unit in T_V3 is known to the file, one without is not):
  ALPHA  company CO1, term 3: plan PA (B2 4.0, B3 4.2, B4 4.4, and an older B4 row), PM (coded B2 5.0 and a later NULL-code row 9.0), PN (NULL code only)
  BRAVO  CO1, term 3: own plan S1X (no row); candidates S1A (5.0), S1B (6.0, same start as S1A), S1C (7.0, older start), S1J (B4 only, 9.6, newest);
         left out: S1D (term 5), S1E (other first word), S1F (MVA flag), S1G (other company), S1H (window ended), S1N (no unit in T_V3)
  DELTA  company CO2, term 3: own plan S2X; S2A (3.0), S2B (3.5 and, in band B3, 3.7; newer start)
  ECHO   CO1, term 4: S3A coded 2.0 (older), S3B NULL code 8.0 (newer);  FOXTROT CO1, term 6: S4A NULL code 1.5 only
  GOLF   CO1, term 7: S5A needs band B4 (min 400), S5B follow-on only
  XRAY   company CA, plan ZA (B2 4.0), the arithmetic units g*: Treasury at the rate effective date for each term
Run: `uv run --no-project --python <venv python> --with duckdb --with pandas python tests/run_all.py`.
What DuckDB cannot prove about the work database: SPLIT_PART / QUALIFY with a join / MAX(...) OVER inside a subselect on Snowflake,
COUNT(DISTINCT) inside GROUP BY there, the type of the added columns (DuckDB's), `SELECT V.*, ...` column order in CREATE TABLE AS, the
ordering of NULLS (every nullable key names its side), and the role's right to create the table.
"""
from __future__ import annotations

import os
import re
import sys
from collections import Counter
from datetime import date

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.join(ROOT, "tools"))
sys.path.insert(0, os.path.join(ROOT, "tests"))
import test_master_checks as M  # noqa: E402
import test_followups as F  # noqa: E402
import test_master_v3 as V  # noqa: E402
import test_full_paths as FP  # noqa: E402

SQL_15 = os.path.join(ROOT, "sql", "15_master_v4.sql")
D = date
FAKE4 = dict(V.FAKE)
FAKE4["SSDB_PROD.LR_STRATEGY.nl_scratch_v4"] = "FDB_C.FSCH_C.T_V4"
S, I, X = "VARCHAR", "INTEGER", "DOUBLE"
V3COLS = [("key_a", S), ("m_issuer", S), ("plcd", S), ("hold_yrs", I), ("pshort", S), ("m_bal", X), ("m_release", "DATE"), ("m_rate_eff", "DATE"),
          ("m_rate0", X), ("m_rate1", X), ("m_t1o", X), ("m_inforce", I), ("m_tag", S)]
NEW = ["TSY_AT_TERM_AT_RATE_EFF", "IG_EFF", "RG", "NEW_MONEY_RATE_AT_OOS", "NM_MATCH_LEVEL", "NM_PLAN_CANDIDATES", "NM_ROW_NULL_CODE", "NG"]
TSY = [(D(2022, 1, 3), 1.0, 2.02, 3.0, 4.0, 5.0), (D(2022, 1, 3), None, None, 2.0, None, None), (D(2022, 2, 1), 1.5, 2.5, 3.5, None, 5.5),
       (D(2022, 3, 1), 2.0, 3.0, 4.0, 5.0, 6.0)]
OOS = D(2022, 6, 1)
END = 20241231
_item = [100]
_n = [0]


def to_fake4(sql):
    sql = re.sub(r"SSDB_PROD\.LR_STRATEGY\.(tmp\w*)", r"\1", sql)
    for pat, rep in V.VALUES3:
        sql = re.sub(pat, rep, sql)
    names = "|".join(re.escape(n) for n in sorted(FAKE4, key=len, reverse=True))
    return re.sub(rf"(?<!\w)(?:{names})(?!\w)", lambda m: FAKE4[m.group(0)], sql)


def prepare(path, min_n=None):
    text = open(path, encoding="utf-8").read()
    if min_n is not None:
        assert text.count("10 AS MIN_N") == 1, path
        text = text.replace("10 AS MIN_N", f"{min_n} AS MIN_N")
    sql = to_fake4(text)
    sql = re.sub(r"DATEADD\(\s*YEAR\s*,", "ADD_YEARS(", sql)  # shim
    sql = re.sub(r"DATEADD\(\s*'day'\s*,", "ADD_DAYS(", sql)  # shim
    return [s for s in M.split(sql) if not s.upper().startswith("USE ")]  # shim: USE dropped


def run_file(duck, path, min_n=None):
    """(names, rows) of the file's last statement; the statements before it are executed."""
    stmts = prepare(path, min_n)
    for s in stmts[:-1]:
        duck.execute(s)
    cur = duck.execute(stmts[-1])
    return [c[0] for c in cur.description], cur.fetchall()


def rate(co, plan, band, cur, eff=20220101, end=END):
    _item[0] += 1
    return (eff, end, co, plan, band, cur, _item[0], None, None, None, f"PB{_item[0]}")


def unit(plan, hold, short, av=50000.0, co="CO1", oos=OOS, r0=None, r1=None, t1=None, eff=None, tag="U"):
    _n[0] += 1
    return dict(key_a=f"K{_n[0]:07d}", m_issuer=co, plcd=plan, hold_yrs=hold, pshort=short, m_bal=av, m_release=oos, m_rate_eff=eff, m_rate0=r0, m_rate1=r1,
                m_t1o=t1, m_inforce=1, m_tag=tag)


def supply(co, plan, hold, short):
    """A unit that only makes the plan known to the file (OOS before every rate row)."""
    return unit(plan, hold, short, co=co, oos=D(2010, 1, 1), tag="SUP")


RATES = [
    # ALPHA
    *[rate("CO1", "PA", b, c) for b, c in (("B2", 4.0), ("B3", 4.2), ("B4", 4.4))], rate("CO1", "PA", "B4", 9.9, 20200101, 20211231),
    rate("CO1", "PM", "B2", 5.0), rate("CO1", "PM", None, 9.0, 20220301), rate("CO1", "PN", None, 3.5),
    # BRAVO
    rate("CO1", "S1A", "B2", 5.0, 20220501), rate("CO1", "S1B", "B2", 6.0, 20220501), rate("CO1", "S1C", "B2", 7.0, 20220301),
    rate("CO1", "S1J", "B4", 9.6, 20220601), rate("CO1", "S1D", "B2", 9.0, 20220601), rate("CO1", "S1E", "B2", 9.1, 20220601),
    rate("CO1", "S1F", "B2", 9.2, 20220601), rate("CO2", "S1G", "B2", 9.3, 20220601), rate("CO1", "S1H", "B2", 9.4, 20180101, 20211231),
    rate("CO1", "S1N", "B2", 9.5, 20220601),
    # DELTA
    rate("CO2", "S2A", "B2", 3.0), rate("CO2", "S2B", "B2", 3.5, 20220401), rate("CO2", "S2B", "B3", 3.7, 20220401),
    # ECHO, FOXTROT, GOLF
    rate("CO1", "S3A", "B2", 2.0), rate("CO1", "S3B", None, 8.0, 20220601), rate("CO1", "S4A", None, 1.5),
    rate("CO1", "S5A", "B4", 6.0), rate("CO1", "S5B", "FO", 1.0),
    # XRAY
    rate("CA", "ZA", "B2", 4.0),
]
# (unit, expected level, rate, plan candidates, null-code flag): worked by hand from the groups above
CASES = {}


def case(name, u, lvl, rt, n, nc):
    CASES[name] = (u, lvl, rt, n, nc)
    return u


UNITS = [
    case("A1", unit("PA", 3, "ALPHA 1"), 1, 4.4, None, 0),  # highest band for an account value of 50000
    case("A2", unit("PA", 3, "ALPHA 1", av=350.0), 1, 4.2, None, 0),  # 350 reaches band B3 (300) only
    case("A3", unit("PA", 3, "ALPHA 1", av=100.0), 1, 4.0, None, 0),  # 100 reaches band B2 only
    case("A4", unit("PA", 3, "ALPHA 1", av=None), 0, None, 0, None),  # no account value: no row qualifies
    case("M1", unit("PM", 3, "ALPHA 2"), 1, 5.0, None, 0),  # the coded row beats a NULL-code row with a later start
    case("N1", unit("PN", 3, "ALPHA 3"), 1, 3.5, None, 1),  # NULL-code row only: used, flagged
    case("B1", unit("S1X", 3, "BRAVO X", av=100.0), 2, 5.0, 3, 0),  # S1A / S1B tie on start: lowest plan code; S1C older; S1J needs 400
    case("B2", unit("S1X", 3, "BRAVO X"), 2, 9.6, 4, 0),  # S1J qualifies at 50000 and is the newest
    case("D1", unit("S2X", 3, "DELTA X", co="CO2"), 2, 3.7, 2, 0),  # newest plan S2B, highest qualifying band inside it
    case("D2", unit("S2X", 3, "DELTA X", av=100.0, co="CO2"), 2, 3.5, 2, 0),
    case("E1", unit("S3X", 4, "ECHO X"), 2, 2.0, 2, 0),  # coded plan beats a newer NULL-code plan
    case("F1", unit("S4X", 6, "FOXTROT X"), 2, 1.5, 1, 1),  # level 2 with a NULL-code row only
    case("Z1", unit("S5X", 7, "GOLF X", av=100.0), 0, None, 0, None),  # the only candidate needs 400
    case("Z2", unit("S5B", 7, "GOLF B", av=100.0), 0, None, 0, None),  # own plan has a follow-on row only
    case("Z3", unit("S6X", None, "HOTEL X"), 0, None, 0, None),  # no term: no candidate
]
SUPPLY = [supply("CO1", "PM", 3, "ALPHA 2"), supply("CO1", "PN", 3, "ALPHA 3"),
          *[supply("CO1", p, 3, f"BRAVO {p[-1]}") for p in ("S1A", "S1B", "S1C", "S1J", "S1H")], supply("CO1", "S1D", 5, "BRAVO D"),
          supply("CO1", "S1E", 3, "CHARLIE E"), supply("CO1", "S1F", 3, "BRAVO MVA"), supply("CO2", "S1G", 3, "BRAVO G"),
          supply("CO2", "S2A", 3, "DELTA A"), supply("CO2", "S2B", 3, "DELTA B"), supply("CO1", "S3A", 4, "ECHO A"), supply("CO1", "S3B", 4, "ECHO B"),
          supply("CO1", "S4A", 6, "FOXTROT A"), supply("CO1", "S5A", 7, "GOLF A")]
# the arithmetic units: (name, hold, initial, renewal, 1y yield at OOS, rate effective date, expected term yield)
ARITH = [("g3", 3, 4.27, 4.9, 1.0, D(2022, 1, 10), 2.02), ("g4", 4, 3.0, 3.3, 1.5, D(2022, 2, 15), 3.0), ("g5", 5, 6.0, 5.0, 2.0, D(2022, 1, 10), 3.0),
         ("g6", 6, 4.0, 2.0, None, D(2022, 3, 5), 4.5), ("g7", 7, 5.0, 4.5, 1.0, D(2022, 2, 1), 4.0), ("g10", 10, 5.5, 5.0, 1.0, D(2022, 3, 1), 6.0),
         ("g2", 2, 3.0, 3.0, 1.0, D(2022, 3, 1), None), ("gN", 3, 3.0, 3.0, 1.0, None, None), ("gE", 3, 3.0, 3.0, 1.0, D(2021, 12, 1), None)]
AU = {}
for name, hold, r0, r1, t1, eff, _ in ARITH:
    AU[name] = unit("ZA", hold, "XRAY ZA", co="CA", r0=r0, r1=r1, t1=t1, eff=eff, tag="G")
DATA = UNITS + SUPPLY + list(AU.values())
KEY = {name: c[0]["key_a"] for name, c in CASES.items()}
_CACHE = {}


def make(duck):
    for db in ("FDB_A", "FDB_B", "FDB_C"):
        duck.execute(f"ATTACH ':memory:' AS {db}")
        duck.execute(f"CREATE SCHEMA {db}.FSCH_{db[-1]}")
    duck.execute(f"CREATE TABLE FDB_C.FSCH_C.T_V3 ({', '.join(f'{c} {t}' for c, t in V3COLS)})")
    for r in DATA:
        duck.execute(f"INSERT INTO FDB_C.FSCH_C.T_V3 VALUES ({', '.join('?' * len(V3COLS))})", [r[c] for c, _ in V3COLS])
    duck.execute("CREATE TABLE FDB_A.FSCH_A.T_RATE (rt_eff BIGINT, rt_end BIGINT, rt_co VARCHAR, rt_code VARCHAR, rt_pcode VARCHAR, rt_cur DOUBLE, "
                 "rt_item INTEGER, rt_consld VARCHAR, rt_consl_d BIGINT, rt_guar_d BIGINT, rt_pband VARCHAR)")
    for r in RATES:
        duck.execute("INSERT INTO FDB_A.FSCH_A.T_RATE VALUES (" + ", ".join(["?"] * 11) + ")", list(r))
    duck.execute("CREATE TABLE FDB_C.FSCH_C.T_TSY (ts_d DATE, ts_1 DOUBLE, ts_3 DOUBLE, ts_5 DOUBLE, ts_7 DOUBLE, ts_10 DOUBLE)")
    for r in TSY:
        duck.execute("INSERT INTO FDB_C.FSCH_C.T_TSY VALUES (?, ?, ?, ?, ?, ?)", list(r))


def build():
    """(duck, names, rows) of file 15 on the made-up tables."""
    if "b" not in _CACHE:
        duck = V.connect()
        make(duck)
        names, rows = run_file(duck, SQL_15)
        _CACHE["b"] = (duck, names, rows)
    return _CACHE["b"]


def v4():
    duck = build()[0]
    cur = duck.execute("SELECT * FROM FDB_C.FSCH_C.T_V4")
    cols = [c[0] for c in cur.description]
    return cols, {r[cols.index("key_a")]: dict(zip(cols, r)) for r in cur.fetchall()}


def near(a, b):
    return (a is None and b is None) or (a is not None and b is not None and abs(a - b) < 1e-9)


def test_the_made_up_units_have_distinct_keys():
    assert len({r["key_a"] for r in DATA}) == len(DATA) == 15 + 17 + 9


# ---- the match levels ------------------------------------------------------------------------------------------------------
def test_level_1_uses_the_own_plan_and_the_band_follows_the_account_value():
    t = v4()[1]
    for name in ("A1", "A2", "A3"):
        r = t[KEY[name]]
        assert r["NM_MATCH_LEVEL"] == 1 and near(r["NEW_MONEY_RATE_AT_OOS"], CASES[name][2]) and r["NM_PLAN_CANDIDATES"] is None, (name, r)


def test_level_2_picks_the_newest_plan_then_the_lowest_plan_code_and_counts_the_candidates():
    t = v4()[1]
    for name in ("B1", "B2", "D1", "D2"):
        r = t[KEY[name]]
        assert r["NM_MATCH_LEVEL"] == 2 and near(r["NEW_MONEY_RATE_AT_OOS"], CASES[name][2]) and r["NM_PLAN_CANDIDATES"] == CASES[name][3], (name, r)
    # B1: S1A and S1B start on the same day (the lower code S1A wins, 5.0 not 6.0); S1C is older (7.0 never chosen); the decoys never count
    # B2: S1J's row needs 400 and 50000 reaches it: 4 plans, S1J newest


def test_a_null_code_row_is_used_only_when_no_coded_row_qualifies():
    t = v4()[1]

    def got(name):
        r = t[KEY[name]]
        return r["NEW_MONEY_RATE_AT_OOS"], r["NM_ROW_NULL_CODE"], r["NM_MATCH_LEVEL"], r["NM_PLAN_CANDIDATES"]

    assert near(got("M1")[0], 5.0) and got("M1")[1:] == (0, 1, None)
    assert near(got("N1")[0], 3.5) and got("N1")[1:] == (1, 1, None)
    assert near(got("E1")[0], 2.0) and got("E1")[1:] == (0, 2, 2), "level 2: a coded older plan beats a newer NULL-code plan"
    assert near(got("F1")[0], 1.5) and got("F1")[1:] == (1, 2, 1)


def test_level_0_has_no_rate_no_flag_and_zero_candidates():
    t = v4()[1]
    for name in ("A4", "Z1", "Z2", "Z3"):
        r = t[KEY[name]]
        assert (r["NM_MATCH_LEVEL"], r["NEW_MONEY_RATE_AT_OOS"], r["NM_PLAN_CANDIDATES"], r["NM_ROW_NULL_CODE"], r["NG"]) == (0, None, 0, None, None), (name, r)


def test_every_case_matches_its_hand_worked_row():
    t = v4()[1]
    for name, (u, lvl, rt, n, nc) in CASES.items():
        r = t[u["key_a"]]
        assert (r["NM_MATCH_LEVEL"], r["NM_PLAN_CANDIDATES"], r["NM_ROW_NULL_CODE"]) == (lvl, n, nc), name
        assert near(r["NEW_MONEY_RATE_AT_OOS"], rt), name


def test_the_supply_units_find_nothing_and_the_plans_without_a_unit_are_not_candidates():
    t = v4()[1]
    assert all(t[r["key_a"]]["NM_MATCH_LEVEL"] == 0 for r in SUPPLY)
    assert t[KEY["B2"]]["NEW_MONEY_RATE_AT_OOS"] != 9.5, "S1N has rate rows and no unit"


# ---- arithmetic ----------------------------------------------------------------------------------------------------------
def test_ig_eff_rg_and_ng_arithmetic_and_the_term_matched_yield():
    t = v4()[1]
    for name, hold, r0, r1, t1, eff, ty in ARITH:
        r = t[AU[name]["key_a"]]
        assert near(r["TSY_AT_TERM_AT_RATE_EFF"], ty), (name, r["TSY_AT_TERM_AT_RATE_EFF"])
        assert near(r["IG_EFF"], None if ty is None else r0 - ty), name
        assert near(r["RG"], None if t1 is None else r1 - t1), name
        assert r["NM_MATCH_LEVEL"] == 1 and near(r["NEW_MONEY_RATE_AT_OOS"], 4.0) and near(r["NG"], r1 - 4.0), name
    # g3: the series' 3y yield of 2022-01-03; g5: two series rows on a day, the larger 5y; g7: the 7y value carried; g6 / g4 the middle values
    # g2 has no maturity, gN no rate date, gE a rate date before the first series date: all null
    assert near(t[AU["g6"]["key_a"]]["RG"], None) and near(t[AU["g6"]["key_a"]]["NG"], 2.0 - 4.0)


# ---- the table ---------------------------------------------------------------------------------------------------------
def test_row_count_keys_and_the_v3_columns_are_preserved():
    cols, t = v4()
    assert len(t) == len(DATA), "one row per unit, the rows of v3"
    assert cols == [c for c, _ in V3COLS] + NEW, cols
    duck = build()[0]
    v3 = {r[0]: r for r in duck.execute(f"SELECT {', '.join(c for c, _ in V3COLS)} FROM FDB_C.FSCH_C.T_V3").fetchall()}
    for k, row in t.items():
        assert tuple(row[c] for c, _ in V3COLS) == v3[k], k


def test_the_result_is_five_text_columns_with_counts_only():
    _, names, rows = build()
    assert names == ["SECTION", "ITEM", "COLUMN_NAME", "METRIC", "VALUE"], names
    got = {(r[2], r[3]): r[4] for r in rows}
    n = len(DATA)
    lv = Counter(CASES[k][1] for k in CASES) + Counter({0: len(SUPPLY)}) + Counter({1: len(AU)})
    assert got[(None, "row_count")] == str(n) and got[(None, "v3_row_count")] == str(n) and got[("key_a", "distinct_count")] == str(n)
    assert {k: v for k, v in got.items() if k[1].startswith("unit_count_")} == {("NM_MATCH_LEVEL", f"unit_count_{k}"): str(c) for k, c in lv.items()}
    assert len(rows) == 3 + len(lv) and len({r[:4] for r in rows}) == len(rows)
    assert all(c is None or isinstance(c, str) for r in rows for c in r)
    assert not ({c for r in rows for c in r} & {r["key_a"] for r in DATA}), "no key value comes back"


def test_the_file_writes_one_new_table_reads_the_rest_and_uses_full_paths():
    text = open(SQL_15, encoding="utf-8").read()
    body = F.body_of(SQL_15)
    stmts = M.split(body)
    assert all(re.match(r"(USE|CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD\.LR_STRATEGY\.tmp15_\w+ AS|CREATE OR REPLACE TABLE SSDB_PROD\.LR_STRATEGY\.nl_scratch_v4 AS|SELECT)\b", s)
               for s in stmts)
    assert not re.search(r"\b(INSERT|UPDATE|DELETE|DROP|ALTER|TRUNCATE|MERGE|GRANT)\b", body, re.I)
    assert not re.search(r"nl_scratch(_v2)?\b", re.sub(r"--.*", "", text)), "the earlier tables are never named"
    assert "tmp11_" not in re.sub(r"--[^\n]*", "", body)
    for s in FP.statements(text):
        assert not FP.bad_targets(s), (FP.bad_targets(s), s[:60])
    assert "'C'" in body and "MVA" in body
