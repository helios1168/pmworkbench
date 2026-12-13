"""
test_master_build.py -- `sql/10_master_build.sql` on made-up tables in DuckDB.

Same method as test_followups.py (fake names map through tools/run_sql.py's fill, the file run statement by statement;
shims: TRY_TO_DATE, DATEADD(YEAR / 'day'), TRY_TO_NUMBER, as there). Extra shims for this file:
  - USE ROLE / WAREHOUSE / DATABASE: SHIM, the statements are dropped (DuckDB has no such statements).
  - ASOF JOIN ... MATCH_CONDITION (x) ON k: SHIM, rewritten to DuckDB's ASOF LEFT JOIN ... ON k AND x.
Run: `uv run --no-project --python <venv python> --with duckdb python tests/run_all.py`.

What DuckDB cannot prove about the work database: Snowflake's ASOF JOIN (a null-side row when no snapshot matches, the
tie rule of two snapshots on one date), WITH RECURSIVE inside CREATE TABLE AS with the column list and the INTEGER hop
type, NULLS FIRST / LAST defaults (every ordering key that can be null names its null side here; the issue step's date
ordering keeps the first build's text), alias-versus-column resolution in the last (last, tag) column, the role's right to
create the new table, and the real number of rows per key in the rate table (the chain walk fans out if one item holds
several rows; the depth cap of 10 bounds it).
"""
from __future__ import annotations

import csv
import os
import re
import sys
import tempfile
from datetime import date

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.join(ROOT, "tools"))
sys.path.insert(0, os.path.join(ROOT, "tests"))
import run_sql  # noqa: E402
import test_master_checks as M  # noqa: E402
import test_followups as F  # noqa: E402  (module import: its test_* functions are not re-run from here)

SQL_FILE = os.path.join(ROOT, "sql", "10_master_build.sql")
D = date

FAKE = dict(F.FAKE)
FAKE.update({
    "D02": "FDB_C", "T09": "FDB_C.FSCH_C.T_V2", "T10": "FDB_C.FSCH_C.T_ASSET",
    "V21": "%GI%", "V22": "%GL%", "V23": "GY", "V24": "GN", "V25": "ROLE_X", "V26": "WH_X",
    "C090": "gmwb", "C091": "glwb_d", "C092": "as_snap", "C093": "as_cash", "C094": "dt_sys", "C095": "dt_age",
    "C096": "dt_state", "C097": "dt_dob", "C098": "pl_title", "C099": "m_rate_fh", "C100": "m_hops",
    "C101": "m_hop_used", "C102": "m_noflag", "C103": "m_feed", "C104": "m_t_date", "C105": "m_t_tran",
    "C106": "m_t_dist", "C107": "m_t_bal", "C108": "m_inforce",
})
# band minimums of the fake map (V11 -> 0 in the file, V14 = 300, V16 = 400); the first build's U minimum was V12 = 200
assert FAKE["V11"] == "B2" and FAKE["V14"] == "300" and FAKE["V16"] == "400" and FAKE["V12"] == "200"

KEYS = [f"V{i:07d}" for i in range(1, 13)]
K = dict(zip(["U1", "U2", "U3", "U4", "O1", "E1", "N1", "D1", "T1", "C1", "C2", "C3"], KEYS))
# key, plan, issue date, deposit, benefit text, benefit date
UNITS = [
    ("U1", "PA", 20190601, 100, "XGI", None),  # OOS 2020-06-01, chain hop 3 holds it
    ("U2", "PA", 20180301, 50, "X", None),  # OOS 2019-03-01, deposit below the first build's U minimum (200), hop 2
    ("U3", "PA", 20170601, 100, "X", None),  # OOS 2018-06-01, hop 1
    ("U4", "PA", 20210601, 100, "X", None),  # OOS 2022-06-01, no chain row holds it
    ("O1", "PA", 20190601, 350, "X", D(2020, 1, 1)),  # band B3 (min 300)
    ("E1", "PA", 20190601, 500, "X", None),  # band B4 (min 400)
    ("N1", "PC", 20190601, 100, "X", None),  # initial row without a link
    ("D1", "PD", 20190601, 100, "X", None),  # only a follow-on row covers it: never an initial rate
    ("T1", "PE", 20190601, 100, "X", None),  # two initial rows tied on band and dates
    ("C1", "PA", 20250826, 100, "X", None),  # OOS 2026-08-26 = feed end minus 90 days
    ("C2", "PA", 20250827, 100, "X", None),  # one day later
    ("C3", "PA", 20250902, 100, "X", None),  # 2026-09-02
]
PLAN_TITLES = ["PA", "PC", "PD", "PE"]
RT = lambda eff, end, plan, band, cur, item, link, cd=None: (eff, end, "CO1", plan, band, cur, item, link, cd, None, f"PB{item}")
RATE = [
    RT(20170101, 20991231, "PA", "B2", 5.0, 1, "101", 20190101),
    RT(20170101, 20991231, "PA", "B3", 6.0, 2, "102", 20190102),
    RT(20170101, 20991231, "PA", "B4", 7.0, 3, "103", 20190103),
    RT(20180101, 20181231, "PA", "FO", 3.0, 101, "201"),
    RT(20190101, 20191231, "PA", "FO", 3.5, 201, "301"),
    RT(20200101, 20201231, "PA", "FO", 4.0, 301, None),
    RT(20180101, 20991231, "PA", "FO", 6.5, 102, None),
    RT(20180101, 20991231, "PA", "FO", 9.0, 103, None),
    RT(20170101, 20991231, "PC", "B2", 5.0, 11, None),
    RT(20170101, 20991231, "PD", "FO", 1.0, 41, None),
    RT(20170101, 20991231, "PE", "B2", 5.0, 31, "131"),
    RT(20170101, 20991231, "PE", "B2", 5.0, 32, "132"),
    RT(20170101, 20991231, "PE", "FO", 1.0, 131, None),
    RT(20170101, 20991231, "PE", "FO", 2.0, 132, None),
]
tx = F.tx
TXN = [tx(K[u], "K_ISS", iss, 1, 0.05, dep, iss) for u, _, iss, dep, _, _ in UNITS]
TXN += [
    tx(K["U1"], "K_TRM", 20200101, 1, tran="T0", dist="D0", bal=5),  # before OOS
    tx(K["U1"], "K_TRM", 20200901, 5, tran="T5", dist="D5", bal=50),  # same date, higher item
    tx(K["U1"], "K_TRM", 20200901, 3, tran="T3", dist="D3", bal=30),  # same date, lowest item: the pick
    tx(K["U2"], "K_TRM", 20190401, 2, tran="TB", dist="DB", bal=9),  # same date and item: lower tran code wins
    tx(K["U2"], "K_TRM", 20190401, 2, tran="TA", dist="DA", bal=8),
    tx(K["U4"], "K_TRM", 20220601, 1, tran="T4", dist="D4", bal=4),  # on the OOS date
    tx(K["O1"], "K_TRM", 20201340, 1, tran="TX", dist="DX", bal=1),  # date does not parse
    tx("Z0000001", "K_TRM", 20261124, 1),  # feed end, a unit outside the population
]
ASSET = [(K["U1"], D(2020, 5, 1), 10.0), (K["U1"], D(2020, 6, 1), 5.0), (K["U1"], D(2020, 6, 1), 7.0),
         (K["U1"], D(2020, 7, 1), 99.0)]
SALES = [(K["U1"], "W", "BR1"), (K["U1"], "W", "BR2"), (K["U2"], "X", "BR1")]
_CACHE = {}


def build(duck, reverse=False):
    for db in ("FDB_A", "FDB_B", "FDB_C"):
        duck.execute(f"ATTACH ':memory:' AS {db}")
        duck.execute(f"CREATE SCHEMA {db}.FSCH_{db[-1]}")
    order = (lambda rows: list(reversed(rows))) if reverse else list

    def make(table, cols, rows):
        duck.execute(f"CREATE TABLE {table} ({', '.join(f'{c} {t}' for c, t in cols)})")
        for r in order(rows):
            duck.execute(f"INSERT INTO {table} VALUES ({', '.join('?' * len(cols))})", list(r))

    S = "VARCHAR"
    make("FDB_B.FSCH_B.T_POP_A", [("key_a", S), ("pcd", S), ("plcd", S), ("src", S), ("writer", S), ("pissue", "DATE"),
                                  ("m_co", S), ("m_q", S), ("m_repl", S), ("gmwb", S), ("glwb_d", "DATE")],
         [(K[u], "PC1", "PL1", "SRC", "WOK", D(2017, 6, 1), "CMP", "Q", "N", g, gd) for u, _, _, _, g, gd in UNITS])
    make("FDB_B.FSCH_B.T_POP_B", [("pcd", S), ("plcd", S), ("line", S), ("pdesc", S), ("pshort", S)],
         [("PC1", "PL1", "FX", "PLAIN", "SH1")])
    make("FDB_A.FSCH_A.T_TXN", F.TXCOLS, TXN)
    make("FDB_A.FSCH_A.T_DET", [("dt_key", S), ("dt_co", S), ("dt_plan", S), ("dt_sys", S), ("dt_age", "INTEGER"),
                                ("dt_state", S), ("dt_dob", "BIGINT")],
         [(K[u], "CO1", p, "SYS", 60, "ST", 19600101) for u, p, _, _, _, _ in UNITS])
    make("FDB_A.FSCH_A.T_PLAN", [("pl_co", S), ("pl_plan", S), ("pl_title", S)] + [(f"pl_c{i}", "INTEGER") for i in range(1, 18)],
         [("CO1", p, "T_" + p, *([5] + [0] * 16)) for p in PLAN_TITLES])  # hold period 1 year
    make("FDB_A.FSCH_A.T_RATE", [("rt_eff", "BIGINT"), ("rt_end", "BIGINT"), ("rt_co", S), ("rt_code", S), ("rt_pcode", S),
                                 ("rt_cur", "DOUBLE"), ("rt_item", "INTEGER"), ("rt_consld", S), ("rt_consl_d", "BIGINT"),
                                 ("rt_guar_d", "BIGINT"), ("rt_pband", S)], RATE)
    make("FDB_C.FSCH_C.T_SALES", [("sl_key", S), ("ch", S), ("broker", S)], SALES)
    make("FDB_C.FSCH_C.T_ASSET", [("key_a", S), ("as_snap", "DATE"), ("as_cash", "DOUBLE")], ASSET)
    # the first build's table: must come out of a run unchanged
    make("FDB_C.FSCH_C.T_MASTER", [("key_a", S), ("m_bal", "DOUBLE")], [("SENTINEL", 1.0)])


def fill(sql_text):
    with tempfile.TemporaryDirectory() as d:
        names = os.path.join(d, "names.csv")
        with open(names, "w", newline="") as f:
            w = csv.writer(f)
            w.writerow(["token", "real"])
            w.writerows(FAKE.items())
        sql, err = run_sql.fill(sql_text, names)
    assert err is None, err
    return sql


def run(extra=None, reverse=False):
    """(duck, final result rows, v2 table rows as dicts) after the file ran on the made-up tables."""
    import duckdb

    sql = fill(open(SQL_FILE, encoding="utf-8").read())
    sql = re.sub(r"DATEADD\(\s*YEAR\s*,", "ADD_YEARS(", sql)  # shim
    sql = re.sub(r"DATEADD\(\s*'day'\s*,", "ADD_DAYS(", sql)  # shim
    sql = sql.replace("ASOF JOIN", "ASOF LEFT JOIN")  # shim
    sql = re.sub(r"MATCH_CONDITION\s*\(([^()\n]*)\)\s*ON\s+([^\n]+)", r"ON \2 AND \1", sql)  # shim
    duck = duckdb.connect()
    M.shim(duck)
    duck.execute("CREATE MACRO ADD_DAYS(n, d) AS CAST(d + to_days(CAST(n AS INTEGER)) AS DATE)")
    duck.execute("CREATE MACRO TRY_TO_NUMBER(x) AS TRY_CAST(x AS BIGINT)")
    build(duck, reverse)
    if extra:
        extra(duck)
    stmts = [s for s in M.split(sql) if not s.upper().startswith("USE ")]  # shim: USE dropped
    for s in stmts[:-1]:
        duck.execute(s)
    cur = duck.execute(stmts[-1])
    final = ([c[0] for c in cur.description], cur.fetchall())
    cur = duck.execute("SELECT * FROM FDB_C.FSCH_C.T_V2")
    cols = [c[0] for c in cur.description]
    return duck, final, {r[cols.index("key_a")]: dict(zip(cols, r)) for r in cur.fetchall()}


def base():
    if "b" not in _CACHE:
        _CACHE["b"] = run()
    return _CACHE["b"]


def row(u, rows=None):
    return (rows or base()[2])[K[u]]


def near(a, b):
    return (a is None and b is None) or (a is not None and b is not None and abs(a - b) < 1e-9)


# ---- 1. bands ---------------------------------------------------------------------------------------------------------
def test_band_fix_keeps_a_small_deposit_unit_and_picks_the_highest_band():
    u2 = row("U2")  # deposit 50 < 200, the first build's U minimum: it would have lost this unit
    assert u2["m_band"] == "B2" and u2["min_amt"] == 0
    assert row("U1")["m_band"] == "B2" and row("O1")["m_band"] == "B3" and row("O1")["min_amt"] == 300
    assert row("E1")["m_band"] == "B4" and row("E1")["min_amt"] == 400  # qualifies for all three, highest kept
    text = open(SQL_FILE, encoding="utf-8").read()
    assert "{{V09}}" not in text and "{{V10}}" not in text and "{{V12}}" not in text, "removed / old minimums are gone"


def test_follow_on_rows_never_join_as_initial_rates():
    assert K["D1"] not in base()[2], "a unit with only a follow-on row in range must not get an initial rate"
    assert not [r for r in base()[2].values() if r["m_band"] == "FO"]


def test_the_chosen_initial_row_carries_the_consolidation_date_and_band_column():
    u1 = row("U1")
    assert u1["rt_consl_d"] == D(2019, 1, 1) and u1["rt_pband"] == "PB1"
    assert row("O1")["rt_consl_d"] == D(2019, 1, 2) and row("O1")["rt_pband"] == "PB2"


# ---- 2. the chain -----------------------------------------------------------------------------------------------------
def test_chain_walk_picks_the_hop_holding_the_oos_date():
    u1, u2, u3 = row("U1"), row("U2"), row("U3")
    assert near(u1["m_rate1"], 4.0) and u1["m_hop_used"] == 3 and u1["m_hops"] == 3 and u1["m_noflag"] == 0
    assert near(u1["m_rate_fh"], 3.0), "the first hop stays in its own column"
    assert near(u2["m_rate1"], 3.5) and u2["m_hop_used"] == 2 and u2["m_hops"] == 3 and u2["m_noflag"] == 0
    assert near(u3["m_rate1"], 3.0) and u3["m_hop_used"] == 1 and u3["m_noflag"] == 0
    assert near(row("O1")["m_rate1"], 6.5) and row("O1")["m_hops"] == 1


def test_chain_with_no_row_holding_the_date_falls_back_to_the_first_hop_and_is_flagged():
    u4 = row("U4")
    assert u4["m_noflag"] == 1 and u4["m_hop_used"] is None and u4["m_hops"] == 3
    assert near(u4["m_rate1"], 3.0) and near(u4["m_rate_fh"], 3.0)
    n1 = row("N1")  # no link at all: no chain, flagged, no rate
    assert n1["m_noflag"] == 1 and n1["m_hops"] == 0 and n1["m_rate1"] is None and n1["m_rate_fh"] is None


def test_chain_depth_is_capped_at_10_hops_and_a_loop_stops():
    def extra(duck):  # item 700 -> 701 -> ... -> 712 (13 hops; only 710+ hold OOS, past the cap), and 800 -> 800 (a loop)
        for i in range(700, 713):
            duck.execute("INSERT INTO FDB_A.FSCH_A.T_RATE VALUES (20170101, ?, 'CO1', 'PG', 'FO', ?, ?, ?, NULL, NULL, NULL)",
                         [20181231 if i < 710 else 20991231, float(i), i, str(i + 1) if i < 712 else None])
        duck.execute("INSERT INTO FDB_A.FSCH_A.T_RATE VALUES (20170101, 20991231, 'CO1', 'PG', 'B2', 5.0, 90, '700', NULL, NULL, NULL)")
        duck.execute("INSERT INTO FDB_A.FSCH_A.T_RATE VALUES (20170101, 20991231, 'CO1', 'PH', 'B2', 5.0, 91, '800', NULL, NULL, NULL)")
        duck.execute("INSERT INTO FDB_A.FSCH_A.T_RATE VALUES (20170101, 20991231, 'CO1', 'PH', 'FO', 8.0, 800, '800', NULL, NULL, NULL)")
        for plan, key in (("PG", "V0000091"), ("PH", "V0000092")):
            duck.execute("INSERT INTO FDB_A.FSCH_A.T_PLAN VALUES ('CO1', ?, 'T', 5, 0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0)", [plan])
            duck.execute("INSERT INTO FDB_B.FSCH_B.T_POP_A VALUES (?, 'PC1', 'PL1', 'SRC', 'WOK', '2017-06-01', 'CMP', 'Q', 'N', 'X', NULL)", [key])
            duck.execute("INSERT INTO FDB_A.FSCH_A.T_TXN VALUES (?, 'K_ISS', 20190601, 20190601, 0.05, 100, 1, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, 20190601, NULL)", [key])
            duck.execute("INSERT INTO FDB_A.FSCH_A.T_DET VALUES (?, 'CO1', ?, 'SYS', 60, 'ST', 19600101)", [key, plan])

    rows = run(extra)[2]
    long = rows["V0000091"]
    assert long["m_hops"] == 10 and long["m_noflag"] == 1 and near(long["m_rate1"], 700.0), "rows past hop 10 are not read"
    loop = rows["V0000092"]
    assert loop["m_hops"] == 10 and loop["m_noflag"] == 0 and loop["m_hop_used"] == 1 and near(loop["m_rate1"], 8.0)


def _add_unit(duck, plan, key):
    duck.execute("INSERT INTO FDB_A.FSCH_A.T_PLAN VALUES ('CO1', ?, 'T', 5, 0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0)", [plan])
    duck.execute("INSERT INTO FDB_B.FSCH_B.T_POP_A VALUES (?, 'PC1', 'PL1', 'SRC', 'WOK', '2017-06-01', 'CMP', 'Q', 'N', 'X', NULL)", [key])
    duck.execute("INSERT INTO FDB_A.FSCH_A.T_TXN VALUES (?, 'K_ISS', 20190601, 20190601, 0.05, 100, 1, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, 20190601, NULL)", [key])
    duck.execute("INSERT INTO FDB_A.FSCH_A.T_DET VALUES (?, 'CO1', ?, 'SYS', 60, 'ST', 19600101)", [key, plan])


def _add_rates(duck, rows):
    for r in rows:
        duck.execute("INSERT INTO FDB_A.FSCH_A.T_RATE VALUES (?, ?, 'CO1', ?, ?, ?, ?, ?, NULL, NULL, NULL)", list(r))


def test_a_holding_row_with_a_null_rate_stays_null_not_the_first_hop_rate():
    def extra(duck):  # hop 1 (rate 3.0) ends before OOS 2020-06-01; hop 2 holds it and has no rate
        _add_unit(duck, "PK", "V0000093")
        _add_rates(duck, [(20170101, 20991231, "PK", "B2", 5.0, 95, "950"), (20170101, 20181231, "PK", "FO", 3.0, 950, "951"),
                          (20170101, 20991231, "PK", "FO", None, 951, None)])

    r = run(extra)[2]["V0000093"]
    assert r["m_rate1"] is None and r["m_hop_used"] == 2 and r["m_noflag"] == 0 and near(r["m_rate_fh"], 3.0), r


def test_duplicate_initial_items_with_different_links_pick_the_same_rate_in_either_row_order():
    rows = [(20170101, 20991231, "PL", "B2", 5.0, 96, "961"), (20170101, 20991231, "PL", "B2", 5.0, 96, "962"),
            (20170101, 20991231, "PL", "FO", 1.0, 961, None), (20170101, 20991231, "PL", "FO", 2.0, 962, None)]

    def extra(rev):  # same item, band and dates; successors 961 (1.0) and 962 (2.0); inserted in either order
        def f(duck):
            _add_unit(duck, "PL", "V0000094")
            _add_rates(duck, rows[::-1] if rev else rows)
        return f

    got = [run(extra(rev), reverse=rev)[2]["V0000094"]["m_rate1"] for rev in (False, True)]
    assert near(got[0], 2.0) and near(got[1], 2.0), got


# ---- 3. the cut -------------------------------------------------------------------------------------------------------
def test_cut_follows_the_feed_date_minus_90_days():
    rows = base()[2]
    assert row("U1")["m_feed"] == D(2026, 11, 24) and all(r["m_feed"] == D(2026, 11, 24) for r in rows.values())
    assert D(2026, 11, 24).toordinal() - D(2026, 8, 26).toordinal() == 90
    assert K["C1"] in rows and K["C2"] not in rows and K["C3"] not in rows, "OOS 2026-08-26 in, 2026-08-27 out"
    assert row("C1")["m_release"] == D(2026, 8, 26)

    def later(duck):  # the feed end moves to 2026-12-01: the cut moves to 2026-09-02
        duck.execute("INSERT INTO FDB_A.FSCH_A.T_TXN VALUES ('Z0000002', 'K_TRM', 20261201, 0, NULL, NULL, 1, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, 20261201, NULL)")

    moved = run(later)[2]
    assert K["C2"] in moved and K["C3"] in moved and moved[K["C3"]]["m_feed"] == D(2026, 12, 1)
    assert not [r for r in moved.values() if r["m_release"] > D(2026, 9, 2)]


def test_a_non_termination_row_does_not_move_the_feed_date():
    def other(duck):
        duck.execute("INSERT INTO FDB_A.FSCH_A.T_TXN VALUES ('Z0000003', 'K_OTH', 20270101, 0, NULL, NULL, 1, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, 20270101, NULL)")

    assert run(other)[2][K["U1"]]["m_feed"] == D(2026, 11, 24)


# ---- 4. outcome -------------------------------------------------------------------------------------------------------
def test_first_termination_is_the_earliest_date_then_the_lowest_item():
    u1 = row("U1")
    assert u1["m_end"] == D(2020, 1, 1), "the original end-date column holds the first termination date (any)"
    assert u1["m_inforce"] == 0, "a termination before OOS"
    assert u1["m_t_date"] == D(2020, 9, 1) and u1["m_t_tran"] == "T3" and u1["m_t_dist"] == "D3" and u1["m_t_bal"] == 30
    u4 = row("U4")  # a termination exactly on the OOS date counts as on/after, and is not before
    assert u4["m_end"] == D(2022, 6, 1) and u4["m_t_date"] == D(2022, 6, 1) and u4["m_inforce"] == 1 and u4["m_t_bal"] == 4
    u3 = row("U3")
    assert u3["m_end"] is None and u3["m_t_date"] is None and u3["m_t_tran"] is None and u3["m_inforce"] == 1


def test_ties_on_date_and_item_are_broken_by_the_code_fields_in_either_input_order():
    u2 = row("U2")
    assert u2["m_t_tran"] == "TA" and u2["m_t_dist"] == "DA" and u2["m_t_bal"] == 8 and u2["m_inforce"] == 1
    rev = run(reverse=True)[2]
    key = lambda r: sorted((k, tuple(str(v) for _, v in sorted(d.items()))) for k, d in r.items())
    assert key(rev) == key(base()[2]), "reversed insert order gives the same table"
    assert near(row("T1", rev)["m_rate1"], 2.0), "tied initial rows: the higher item wins, whatever the row order"
    assert near(row("T1")["m_rate1"], 2.0) and row("T1")["rt_pband"] == "PB32"


def test_a_termination_without_a_usable_date_is_unknown_not_in_force():
    o1 = row("O1")
    assert o1["m_end"] is None and o1["m_t_date"] is None and o1["m_inforce"] is None


# ---- 5. the rest of the build, the new table, the result ----------------------------------------------------------------
def test_unchanged_columns_still_come_out():
    u1 = row("U1")
    assert u1["m_issue"] == D(2019, 6, 1) and u1["m_release"] == D(2020, 6, 1) and u1["hold_yrs"] == 1
    assert u1["m_glb"] == "GY" and row("U3")["m_glb"] == "GN" and row("O1")["m_glb"] == "GY"
    assert u1["m_age"] == 60 and u1["m_state"] == "ST" and u1["m_sys"] == "SYS" and u1["m_dob"] == D(1960, 1, 1)
    assert u1["m_plan_name"] == "T_PA" and u1["plcd"] == "PA" and u1["m_dep"] == 100
    assert near(u1["m_rate0"], 5.0) and u1["m_rs"] == D(2017, 1, 1) and u1["m_re"] == D(2099, 12, 31)
    assert u1["m_snap"] == D(2020, 6, 1) and u1["m_bal"] == 12.0, "latest snapshot on or before OOS, rows summed"
    assert row("U2")["m_snap"] is None and row("U2")["m_bal"] is None
    assert u1["ch"] == "W" and u1["broker"] == "BR1" and row("U3")["ch"] is None
    assert len(base()[2]) == len(set(base()[2])), "one row per key"


def test_v2_never_touches_the_first_builds_table():
    duck = base()[0]
    assert duck.execute("SELECT key_a, m_bal FROM FDB_C.FSCH_C.T_MASTER").fetchall() == [("SENTINEL", 1.0)]
    text = open(SQL_FILE, encoding="utf-8").read()
    assert "{{T07}}" not in text, "the file never names the first build's table"
    body = F.body_of(SQL_FILE)
    stmts = M.split(body)
    perm = [s for s in stmts if re.match(r"CREATE OR REPLACE TABLE", s)]
    assert len(perm) == 1 and perm[0].startswith("CREATE OR REPLACE TABLE {{T09}} AS"), perm[0][:80]
    assert not re.search(r"\b(INSERT|UPDATE|DELETE|DROP|ALTER|TRUNCATE|MERGE|GRANT)\b", body, re.I)
    assert all(re.match(r"(USE|CREATE OR REPLACE TEMPORARY TABLE tmp10_\w+ AS|CREATE OR REPLACE TABLE|SELECT)\b", s) for s in stmts)
    assert FAKE["T09"] != FAKE["T07"]


def test_the_result_is_five_text_columns_with_counts_and_dates_only():
    names, rows = base()[1]
    assert names == ["SECTION", "ITEM", "COLUMN_NAME", "METRIC", "VALUE"], names
    got = {(r[2], r[3]): r[4] for r in rows}
    assert got[(None, "row_count")] == str(len(base()[2])) == "9", got  # U1-U4, O1, E1, N1, T1, C1
    assert got[("key_a", "distinct_count")] == "9"
    assert got[("m_feed", "max_date")] == "2026-11-24" and got[("m_release", "max_date")] == "2026-08-26"
    cells = {c for r in rows for c in r}
    assert not (cells & set(KEYS)), "no key value comes back"
    assert len(rows) == 4


def test_every_token_has_the_token_shape_and_is_in_the_fake_map():
    toks = set(run_sql.FIND.findall(open(SQL_FILE, encoding="utf-8").read()))
    assert all(run_sql.KIND.match(t) for t in toks)
    assert not (toks - set(FAKE)), toks - set(FAKE)
    new = {t for t in toks if t not in F.FAKE}
    assert new == ({f"C{i:03d}" for i in range(90, 109)} | {"T09", "T10", "D02"} | {f"V{i}" for i in range(21, 27)}), sorted(new)
