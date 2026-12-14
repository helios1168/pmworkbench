"""
test_master_v5.py -- `sql/17_master_v5.sql` on made-up tables in DuckDB (harness of test_master_v4.py).

Real names swapped for made-up ones (test_master_v4.FAKE4 plus the v5 table, kept local), the file run statement by statement, the result
checked against values worked by hand. Shims as test_master_v4.py (TRY_TO_DATE, DATEADD(YEAR / 'day'), USE dropped).
Made-up tables: FDB_C.FSCH_C.T_V4 (the units: the columns the file reads plus two extra ones), the issue transactions (T_TXN), details (T_DET),
hold schedules (T_PLAN, every plan holds 3 years but PD: 5), POLICY_INFO / PRODUCT_INFO (T_POP_A / T_POP_B). Not read by the file: the rate table.
All plans are of company CO1 but PE (CO2). Window of a unit with OOS 2022-06-01: 2022-05-02 to 2022-07-01, ends included. Premium bands: the
test swap changes only the THEN values of the band CASE, so the band of a premium is 0 (below 100000), 300 (100000 up to 250000) or 400.
Issues (date, rate in percent, premium; plan, description):
  PA "ALPHA 1":   05-02 4.0 / 50 (A, written twice: one row per policy), 06-15 5.0 / 150000 (B), 07-01 7.0 / 50 (C); out of the window: 05-01 99.0,
                  07-02 99.0; an issue with no rate in the window (never counted)
  PB "ALPHA 2":   06-01 8.0 / 300000          PC "ALPHA 3 MVA": 06-02 3.0 / 50        PD "ALPHA 4" (hold 5): 06-01 2.0 / 50
  PE (CO2) "ALPHA 5": 06-01 1.0 / 50          PF "BETA 1": 06-01 40.0 / 50           PG "ALPHA 7": 06-10 9.0 / 50
  Repeated metadata: the PA 05-02 issue has its details row twice, plan PG has its product (hold schedule) row twice; 2 issues with several rows, and every
  hand-worked median / count below is as if there were one row each (a join with no pick would give PA 4, 4, 5, 7 and PG 9, 9)
  PH (a policy outside the population, no description): 06-01 30.0 / 50
  PX two policies, "ALPHA 8" 06-01 10.0 / 50 and "GAMMA 8" 06-01 20.0 / 50   PZ one policy with two descriptions ("ALPHA 9", "ALPHA 9B"), 2022-01-01
Run: `uv run --no-project --python <venv python> --with duckdb python tests/run_all.py`.
What DuckDB cannot prove about the work database: MEDIAN (its interpolation for an even count is the mean of the two middle values in both),
COUNT(DISTINCT) beside MEDIAN in one GROUP BY, DATEADD('day', ...) on a DATE, QUALIFY over a CTE with an alias that has the column's name (the ISS step
is v3's text), `SELECT V.*` column order in CREATE TABLE AS, and the role's right to create the table.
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
import test_master_v4 as V4  # noqa: E402
import test_full_paths as FP  # noqa: E402

SQL_17 = os.path.join(ROOT, "sql", "17_master_v5.sql")
D = date
FAKE5 = dict(V4.FAKE4)
FAKE5["SSDB_PROD.LR_STRATEGY.nl_scratch_v5"] = "FDB_C.FSCH_C.T_V5"
S, I, X = "VARCHAR", "INTEGER", "DOUBLE"
V4COLS = [("key_a", S), ("m_issuer", S), ("plcd", S), ("hold_yrs", I), ("pshort", S), ("m_bal", X), ("m_release", "DATE"), ("m_rate1", X),
          ("m_tag", S), ("NEW_MONEY_RATE_AT_OOS", X), ("NG", X)]
NEW = ["NM2_RATE", "NM2_ISSUE_N", "NM2_MATCH_LEVEL", "NM2_PLAN_CANDIDATES", "NM2_BAND_RATE", "NM2_BAND_LEVEL", "NG2", "NG2_BAND"]
OOS = D(2022, 6, 1)
_n = [0]


def to_fake5(sql):
    sql = re.sub(r"SSDB_PROD\.LR_STRATEGY\.(tmp\w*)", r"\1", sql)
    for pat, rep in V.VALUES3:
        sql = re.sub(pat, rep, sql)
    names = "|".join(re.escape(n) for n in sorted(FAKE5, key=len, reverse=True))
    return re.sub(rf"(?<!\w)(?:{names})(?!\w)", lambda m: FAKE5[m.group(0)], sql)


def prepare(path):
    sql = to_fake5(open(path, encoding="utf-8").read())
    sql = re.sub(r"DATEADD\(\s*YEAR\s*,", "ADD_YEARS(", sql)  # shim
    sql = re.sub(r"DATEADD\(\s*'day'\s*,", "ADD_DAYS(", sql)  # shim
    return [s for s in M.split(sql) if not s.upper().startswith("USE ")]  # shim: USE dropped


def key():
    _n[0] += 1
    return f"K{_n[0]:07d}"


def unit(plan, short, hold=3, av=50.0, co="CO1", oos=OOS, ren=6.0):
    return dict(key_a=key(), m_issuer=co, plcd=plan, hold_yrs=hold, pshort=short, m_bal=av, m_release=oos, m_rate1=ren, m_tag="TAG",
                NEW_MONEY_RATE_AT_OOS=1.5, NG=0.25)


# issues: (plan, company, date, rate as the transaction table holds it (decimal), premium, description code of the policy or None = outside the population)
ISSUES = []
PCODES = {}  # description code -> (plan, short)


DUPDET = set()  # issue keys whose details row is repeated
DUPPLAN = {"PG"}  # plans whose product row is repeated


def issue(plan, d, rate_pct, prem, pc, co="CO1", dup=False, ddet=False):
    k = key()
    ISSUES.append((k, plan, co, d, None if rate_pct is None else rate_pct / 100, prem, pc, dup))
    if ddet:
        DUPDET.add(k)
    return k


def desc(pc, plan, short):
    PCODES.setdefault((pc, plan), []).append(short)


for p, short in (("PA", "ALPHA 1"), ("PB", "ALPHA 2"), ("PC", "ALPHA 3 MVA"), ("PD", "ALPHA 4"), ("PE", "ALPHA 5"), ("PF", "BETA 1"), ("PG", "ALPHA 7")):
    desc("C" + p, p, short)
desc("CX1", "PX", "ALPHA 8"), desc("CX2", "PX", "GAMMA 8"), desc("CZ", "PZ", "ALPHA 9B"), desc("CZ", "PZ", "ALPHA 9")
issue("PA", D(2022, 5, 2), 4.0, 50.0, "CPA", dup=True, ddet=True)
issue("PA", D(2022, 6, 15), 5.0, 150000.0, "CPA")
issue("PA", D(2022, 7, 1), 7.0, 50.0, "CPA")
issue("PA", D(2022, 5, 1), 99.0, 50.0, "CPA")
issue("PA", D(2022, 7, 2), 99.0, 50.0, "CPA")
issue("PA", D(2022, 6, 1), None, 50.0, "CPA")
issue("PB", D(2022, 6, 1), 8.0, 300000.0, "CPB")
issue("PC", D(2022, 6, 2), 3.0, 50.0, "CPC")
issue("PD", D(2022, 6, 1), 2.0, 50.0, "CPD")
issue("PE", D(2022, 6, 1), 1.0, 50.0, "CPE", co="CO2")
issue("PF", D(2022, 6, 1), 40.0, 50.0, "CPF")
issue("PG", D(2022, 6, 10), 9.0, 50.0, "CPG")
issue("PH", D(2022, 6, 1), 30.0, 50.0, None)
issue("PX", D(2022, 6, 1), 10.0, 50.0, "CX1")
issue("PX", D(2022, 6, 1), 20.0, 50.0, "CX2")
issue("PZ", D(2022, 1, 1), 5.5, 50.0, "CZ")

# (unit, level, rate, n, candidates, band rate, band level)
CASES = {}


def case(name, u, lvl, rt, n, cand, brt, bl):
    CASES[name] = (u, lvl, rt, n, cand, brt, bl)
    return u


UNITS = [
    case("U1", unit("PA", "ALPHA 1", av=50.0), 1, 5.0, 3, None, 5.5, 1),  # own plan: 4, 5, 7; band 0: 4 and 7
    case("U2", unit("PA", "ALPHA 1", av=150000.0), 1, 5.0, 3, None, 5.0, 1),  # band 300: the issue of 5.0
    case("U3", unit("PA", "ALPHA 1", av=300000.0), 1, 5.0, 3, None, 8.0, 2),  # band 400: none in the plan; sister plan PB (and PG, PX at band 0 only)
    case("U4", unit("PA", "ALPHA 1", av=None), 1, 5.0, 3, None, None, None),  # no account value: no band
    case("U5", unit("PB", "ALPHA 2", av=300000.0), 1, 8.0, 1, None, 8.0, 1),
    case("U6", unit("PQ", "ALPHA 6", av=50.0), 2, 7.5, 6, 4, 8.0, 2),  # pool 4 5 7 8 9 10 over PA PB PG PX; band 0: 4 7 9 10
    case("U7", unit("PU", "ZETA 1"), 0, None, 0, 0, None, None),  # no sister word
    case("U8", unit("PU", None), 0, None, 0, 0, None, None),  # no description: no sister
    case("U9", unit("PEU", "ALPHA 6", co="CO2"), 2, 1.0, 1, 1, 1.0, 2),  # the other company's plans only
    case("U10", unit("PA", "ALPHA 1", oos=D(2022, 4, 1)), 1, 99.0, 1, None, 99.0, 1),  # window 03-02 to 05-01: the upper end is in
    case("U11", unit("PA", "ALPHA 1", oos=D(2022, 8, 1)), 1, 99.0, 1, None, 99.0, 1),  # window 07-02 to 08-31: the lower end is in
    case("U12", unit("PD", "ALPHA 4", hold=5), 1, 2.0, 1, None, 2.0, 1),
    case("U13", unit("PC", "ALPHA 3 MVA"), 1, 3.0, 1, None, 3.0, 1),
    case("U14", unit("PQ", "ALPHA 6 MVA", av=50.0), 2, 3.0, 1, 1, 3.0, 2),  # the MVA flag: only PC
    case("U15", unit("PQ", "ALPHA 6", hold=5, av=50.0), 2, 2.0, 1, 1, 2.0, 2),  # term 5: only PD
]
COUNTS = dict(plans=10, no_unit=6, ambiguous=2, no_desc=1, several=1)
_CACHE = {}


def make(duck):
    for db in ("FDB_A", "FDB_B", "FDB_C"):
        duck.execute(f"ATTACH ':memory:' AS {db}")
        duck.execute(f"CREATE SCHEMA {db}.FSCH_{db[-1]}")
    duck.execute(f"CREATE TABLE FDB_C.FSCH_C.T_V4 ({', '.join(f'{c} {t}' for c, t in V4COLS)})")
    for r in [u for u, *_ in CASES.values()]:
        duck.execute(f"INSERT INTO FDB_C.FSCH_C.T_V4 VALUES ({', '.join('?' * len(V4COLS))})", [r[c] for c, _ in V4COLS])
    duck.execute(f"CREATE TABLE FDB_A.FSCH_A.T_TXN ({', '.join(f'{c} {t}' for c, t in F.TXCOLS)})")
    duck.execute("CREATE TABLE FDB_A.FSCH_A.T_DET (dt_key VARCHAR, dt_co VARCHAR, dt_plan VARCHAR)")
    duck.execute("CREATE TABLE FDB_B.FSCH_B.T_POP_A (key_a VARCHAR, pcd VARCHAR, plcd VARCHAR, src VARCHAR, writer VARCHAR, pissue DATE)")
    duck.execute("CREATE TABLE FDB_B.FSCH_B.T_POP_B (pcd VARCHAR, plcd VARCHAR, line VARCHAR, pdesc VARCHAR, pshort VARCHAR)")
    duck.execute("CREATE TABLE FDB_A.FSCH_A.T_PLAN (pl_co VARCHAR, pl_plan VARCHAR, " + ", ".join(f"pl_c{i} INTEGER" for i in range(1, 18)) + ")")
    for k, plan, co, d, rate, prem, pc, dup in ISSUES:
        rows = [F.tx(k, "K_ISS", V.ymd(d), 1, rate, prem)] + ([F.tx(k, "K_ISS", V.ymd(d), 2, rate, prem)] if dup else [])
        for r in rows:
            duck.execute(f"INSERT INTO FDB_A.FSCH_A.T_TXN VALUES ({', '.join('?' * len(F.TXCOLS))})", list(r))
        for _ in range(2 if k in DUPDET else 1):
            duck.execute("INSERT INTO FDB_A.FSCH_A.T_DET VALUES (?, ?, ?)", [k, co, plan])
        if pc:
            duck.execute("INSERT INTO FDB_B.FSCH_B.T_POP_A VALUES (?, ?, ?, 'SRC', 'WOK', '2017-06-01')", [k, pc, plan])
    for (pc, plan), shorts in PCODES.items():
        for s in shorts:
            duck.execute("INSERT INTO FDB_B.FSCH_B.T_POP_B VALUES (?, ?, 'FX', 'PLAIN', ?)", [pc, plan, s])
    for plan in {i[1] for i in ISSUES}:
        co = "CO2" if plan == "PE" else "CO1"
        hold = 5 if plan == "PD" else 3
        for _ in range(2 if plan in DUPPLAN else 1):
            duck.execute("INSERT INTO FDB_A.FSCH_A.T_PLAN VALUES (?, ?, " + ", ".join(["?"] * 17) + ")", [co, plan, *([5] * hold + [0] * (17 - hold))])


def build():
    if "b" not in _CACHE:
        duck = V.connect()
        make(duck)
        stmts = prepare(SQL_17)
        for s in stmts[:-1]:
            duck.execute(s)
        cur = duck.execute(stmts[-1])
        _CACHE["b"] = (duck, [c[0] for c in cur.description], cur.fetchall())
    return _CACHE["b"]


def v5():
    cur = build()[0].execute("SELECT * FROM FDB_C.FSCH_C.T_V5")
    cols = [c[0] for c in cur.description]
    return cols, {r[cols.index("key_a")]: dict(zip(cols, r)) for r in cur.fetchall()}


near = V4.near


def test_every_case_matches_its_hand_worked_row():
    t = v5()[1]
    for name, (u, lvl, rt, n, cand, brt, bl) in CASES.items():
        r = t[u["key_a"]]
        assert (r["NM2_MATCH_LEVEL"], r["NM2_ISSUE_N"], r["NM2_PLAN_CANDIDATES"], r["NM2_BAND_LEVEL"]) == (lvl, n, cand, bl), (name, r)
        assert near(r["NM2_RATE"], rt) and near(r["NM2_BAND_RATE"], brt), (name, r)
        assert near(r["NG2"], None if rt is None else u["m_rate1"] - rt), name
        assert near(r["NG2_BAND"], None if brt is None else u["m_rate1"] - brt), name


def test_a_repeated_details_or_product_row_does_not_change_the_median_the_count_or_the_band_rate():
    t = v5()[1]
    assert DUPDET and DUPPLAN, "the data repeats a details row and a product row"
    u1, u6 = t[CASES["U1"][0]["key_a"]], t[CASES["U6"][0]["key_a"]]
    # U1 own plan: 4 (details row twice), 5, 7: median 5 over 3 issues; band 0: 4 and 7 -> 5.5
    assert near(u1["NM2_RATE"], 5.0) and u1["NM2_ISSUE_N"] == 3 and near(u1["NM2_BAND_RATE"], 5.5), u1
    # U6 pool 4 5 7 8 9 10 over 4 plans (PG product row twice): median 7.5 over 6 issues, band 0: 4 7 9 10 -> 8
    assert near(u6["NM2_RATE"], 7.5) and u6["NM2_ISSUE_N"] == 6 and near(u6["NM2_BAND_RATE"], 8.0), u6
    duck = build()[0]
    assert duck.execute("SELECT COUNT(*), COUNT(DISTINCT ISS_NUM) FROM tmp17_iss").fetchone() == (len(ISSUES), len(ISSUES)), "one row per issue"


def test_the_window_has_both_ends_and_an_issue_with_no_rate_is_not_counted():
    t = v5()[1]
    u = {k: CASES[k][0]["key_a"] for k in ("U1", "U10", "U11")}
    assert t[u["U1"]]["NM2_ISSUE_N"] == 3, "05-02 and 07-01 are in, 05-01 and 07-02 are out, a duplicate issue row and a null rate are not counted"
    assert near(t[u["U10"]]["NM2_RATE"], 99.0) and near(t[u["U11"]]["NM2_RATE"], 99.0)


def test_level_2_is_the_same_company_term_first_word_and_mva_flag_only():
    t = v5()[1]
    assert near(t[CASES["U6"][0]["key_a"]]["NM2_RATE"], 7.5), "PC (MVA), PD (term 5), PE (company), PF (word), PH (no description), the GAMMA issue are out"
    assert t[CASES["U6"][0]["key_a"]]["NM2_PLAN_CANDIDATES"] == 4


def test_the_v4_columns_are_preserved_in_order_and_the_new_ones_follow():
    cols, t = v5()
    assert cols == [c for c, _ in V4COLS] + NEW, cols
    assert len(t) == len(CASES)
    duck = build()[0]
    v4 = {r[0]: r for r in duck.execute(f"SELECT {', '.join(c for c, _ in V4COLS)} FROM FDB_C.FSCH_C.T_V4").fetchall()}
    for k, row in t.items():
        assert tuple(row[c] for c, _ in V4COLS) == v4[k], k


def test_the_result_is_five_text_columns_with_counts_only():
    _, names, rows = build()
    assert names == ["SECTION", "ITEM", "COLUMN_NAME", "METRIC", "VALUE"], names
    got = {(r[0], r[2], r[3]): r[4] for r in rows}
    n = len(CASES)
    assert got[("V5_TABLE", None, "row_count")] == str(n) and got[("V5_TABLE", None, "v4_row_count")] == str(n)
    assert got[("V5_TABLE", "key_a", "distinct_count")] == str(n)
    lv, bl = Counter(c[1] for c in CASES.values()), Counter(c[6] for c in CASES.values())
    for k, c in lv.items():
        assert got[("V5_TABLE", "NM2_MATCH_LEVEL", f"unit_count_{k}")] == str(c), k
    for k, c in bl.items():
        assert got[("V5_TABLE", "NM2_BAND_LEVEL", f"unit_count_{'null' if k is None else k}")] == str(c), k
    assert got[("V5_ISSUE_SET", None, "issue_count")] == str(len(ISSUES))
    assert got[("V5_ISSUE_SET", "plcd", "plan_count")] == str(COUNTS["plans"])
    assert got[("V5_ISSUE_SET", "plcd", "plans_without_v4_unit")] == str(COUNTS["no_unit"])
    assert got[("V5_ISSUE_SET", "plcd", "plans_without_v4_unit_ambiguous_desc")] == str(COUNTS["ambiguous"])
    assert got[("V5_ISSUE_SET", "plcd", "plans_without_v4_unit_no_desc")] == str(COUNTS["no_desc"])
    assert got[("V5_ISSUE_SET", "key_a", "policies_with_several_descs")] == str(COUNTS["several"])
    assert got[("V5_ISSUE_SET", "key_a", "issues_with_several_metadata_rows")] == str(len(DUPDET) + sum(1 for i in ISSUES if i[1] in DUPPLAN))
    assert len({r[:4] for r in rows}) == len(rows)
    assert all(c is None or isinstance(c, str) for r in rows for c in r)
    keys = {u["key_a"] for u, *_ in CASES.values()} | {i[0] for i in ISSUES}
    assert not ({c for r in rows for c in r} & keys), "no key value comes back"


def test_the_file_writes_one_new_table_reads_the_rest_and_uses_full_paths():
    text = open(SQL_17, encoding="utf-8").read()
    body = F.body_of(SQL_17)
    stmts = M.split(body)
    assert all(re.match(r"(USE|CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD\.LR_STRATEGY\.tmp17_\w+ AS|CREATE OR REPLACE TABLE SSDB_PROD\.LR_STRATEGY\.nl_scratch_v5 AS|SELECT)\b", s)
               for s in stmts)
    assert not any(s.startswith("SELECT") for s in stmts[:-1]) and stmts[-1].startswith("SELECT")
    assert not re.search(r"\b(INSERT|UPDATE|DELETE|DROP|ALTER|TRUNCATE|MERGE|GRANT)\b", body, re.I)
    assert not re.search(r"nl_scratch(_v[23])?\b", re.sub(r"--.*", "", text)), "only v4 is read"
    assert "DATASPER" not in body and "tmp11_" not in body and "tmp15_" not in body, "no rate table"
    assert "POLICY_OUT_OF_SURRENDER_DATE <=" not in body, "no OOS cut on the issues"
    assert "'ISS'" in body and "DSHIR_INT_RATE * 100" in body and "MEDIAN" in body
    for s in FP.statements(text):
        assert not FP.bad_targets(s), (FP.bad_targets(s), s[:60])


def test_the_batch_file_runs_file_17_then_file_18():
    text = open(os.path.join(ROOT, "batches", "2026-12-13_issue_nm.txt"), encoding="utf-8").read()
    assert text.split() == ["sql/17_master_v5.sql", "sql/18_issue_nm_eda.sql"]
