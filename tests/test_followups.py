"""
test_followups.py -- `sql/03_followups.sql` on made-up tables in DuckDB.

Same method as test_master_checks.py (fake names map through tools/run_sql.py's fill, statement by statement, the last
result checked against values worked by hand from the small tables below; the shims and stubs are described there, plus
DATEADD('day', n, d) -> ADD_DAYS(n, d), a macro). Run: `uvx --with duckdb python tests/run_all.py`.

Keys Q01..Q19 (the made-up population). Each unit's story is in the PEOPLE table below; the expected numbers in the
tests are worked from it by hand (the feed section's from the rows by independent Python date arithmetic).

What DuckDB cannot prove about the work database: that Snowflake resolves the same names, types and implicit casts
(rate-table consolidated item is text there: the SQL normalises it once with TRY_TO_NUMBER, which the test maps to
TRY_CAST AS BIGINT, and DAYOFWEEKISO maps to isodow); that DATEADD('day', ...), PERCENTILE_CONT ...
WITHIN GROUP, QUALIFY ... RANK, NULLS LAST and the unrolled joins behave as here on real volumes and duplicates; the real
spread of values (how many distinct codes, how many rows per key), hence the real row count of the result; the
columns' real meaning (the withdrawal-amount, balance-after and function columns are picked by evidence, not by a document).

The shared fixture runs with the disclosure minimum lowered to 1 (so its small groups show their numbers); the tests
named *_disclosure_* / *_budget_* run the file as written (minimum 10) on bigger made-up data added by extra_* functions.
"""
from __future__ import annotations

import csv
import os
import re
import sys
import tempfile
from datetime import date, datetime, timedelta

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.join(ROOT, "tools"))
sys.path.insert(0, os.path.join(ROOT, "tests"))
import run_sql  # noqa: E402
import test_master_checks as M  # noqa: E402  (module import: its test_* functions are not re-run from here)

SQL_FILE = os.path.join(ROOT, "sql", "03_followups.sql")
SQL_02 = os.path.join(ROOT, "sql", "02_master_checks.sql")
D = date

FAKE = dict(M.FAKE)
FAKE.update({
    "C075": "tx_tran", "C076": "tx_dist", "C077": "tx_st1", "C078": "tx_st2", "C079": "tx_cls", "C080": "tx_f1099",
    "C081": "tx_comp", "C082": "tx_old", "C083": "tx_surr", "C084": "tx_wdl",
    "C085": "rt_consl_d", "C086": "rt_guar_d", "C087": "rt_pband", "C088": "tx_proc", "C089": "tx_bal",
})

# ---- made-up source data ------------------------------------------------------------------------------------------
KEYS = [f"Q{i:07d}" for i in range(1, 20)]
POP_A = [(k, "PC1", "PL1", "SRC", "WOK", D(2017, 6, 1)) for k in KEYS]
POP_B = [("PC1", "PL1", "FX", "PLAIN", "SH1")]
# key: (plan, issue eff, rate eff or 0, issue rate, deposit)
ISSUE = {
    1: ("PLAN1", 20170115, 20170501, 0.04, 30000),  # OOS 2020-01-15
    2: ("PLAN2", 20180301, 0, 0.05, 60000),  # 2019-03-01
    3: ("PLAN1", 20190601, 20190601, 480.0, 250),  # 2022-06-01
    4: ("PLAN1", 20170101, 20170101, 0.03, 50),  # 2020-01-01
    5: ("PLAN1", 20180601, 20180601, 0.045, 150),  # 2021-06-01
    6: ("PLAN1", 20170101, 20170101, 0.04, 150),  # 2020-01-01
    7: ("PLAN2", 20180101, 0, 0.05, 1000),  # 2019-01-01
    8: ("PLAN2", 20170601, 20170601, 0.05, 1000),  # 2018-06-01
    9: ("PLAN2", 20170601, 20170601, 0.05, 1000),  # 2018-06-01
    10: ("PLAN1", 20170301, 20170301, 0.03, 50),  # 2020-03-01
    11: ("PLAN1", 20180615, 20180615, 0.048, 250),  # 2021-06-15
    14: ("PLAN1", 20171340, 0, 0.04, 100),  # effective date does not parse
    15: ("PLAN5", 20170101, 20170101, 0.08, 100),  # window, deposit below the band minimum
    16: ("PLAN6", 20170101, 20170101, 0.04, 100),  # no rate rows for the plan
    17: ("PLAN1", 20170301, 20170415, 0.04, 1000),  # 2020-03-01
    18: ("PLAN7", 20180101, 20180101, 0.06, 1000),  # 2019-01-01
    19: ("PLAN8", 20180101, 20180101, 0.06, 1000),  # 2019-01-01
}
PLANS = {"PLAN1": 3, "PLAN2": 1, "PLAN5": 2, "PLAN6": 1, "PLAN7": 1, "PLAN8": 1}  # hold years
TXCOLS = [("tx_key", "VARCHAR"), ("tx_kind", "VARCHAR"), ("tx_eff", "BIGINT"), ("tx_rate_eff", "BIGINT"),
          ("tx_rate", "DOUBLE"), ("tx_dep", "DOUBLE"), ("tx_item", "INTEGER"), ("tx_tran", "VARCHAR"),
          ("tx_dist", "VARCHAR"), ("tx_st1", "VARCHAR"), ("tx_st2", "VARCHAR"), ("tx_cls", "VARCHAR"),
          ("tx_f1099", "VARCHAR"), ("tx_comp", "VARCHAR"), ("tx_old", "VARCHAR"), ("tx_surr", "DOUBLE"),
          ("tx_wdl", "DOUBLE"), ("tx_proc", "BIGINT"), ("tx_bal", "DOUBLE")]


def ymd(d):
    return d.year * 10000 + d.month * 100 + d.day


def tx(key, kind, eff, item=1, rate=None, dep=None, rate_eff=0, tran=None, dist=None, st1=None, st2=None, cls=None,
       f=None, comp=None, old=None, surr=None, wdl=None, proc="eff", bal=None):
    return (key, kind, eff, rate_eff, rate, dep, item, tran, dist, st1, st2, cls, f, comp, old, surr, wdl,
            eff if proc == "eff" else proc, bal)


def k(i):
    return f"Q{i:07d}"


TXN = [tx(k(i), "K_ISS", e, 1, r, dp, re_) for i, (_, e, re_, r, dp) in ISSUE.items()]
TXN.append(tx(k(13), "K_OTH", 20170101))  # rows, no issue function
# termination rows: (tran, dist, st1, st2, cls, f1099, comp, old, surr, wdl)
TXN += [
    tx(k(1), "K_TRM", 20200301, 2, 0.042, None, 0, "T1", "D1", "S1", "X1", "K1", "F1", None, None, None, 0, bal=0),
    tx(k(3), "K_TRM", 20220601, 2, None, None, 0, "T2", "D2", "S1", "X1", "K2", "F1", None, None, 50, 500, bal=100),
    tx(k(3), "K_TRM", 20230101, 3, None, None, 0, "T3", "D2", "S1", "X1", "K2", "F1", None, None, 0, 0, bal=-5),
    tx(k(4), "K_TRM", 20191215, 2, 0.041, None, 0, "T1", "D1", "S2", "X1", "K1", "F1", "CMP1", None, 30, 0),
    tx(k(5), "K_TRM", 20211201, 2, 0.055, None, 0, "T1", "D1", "S1", "X1", "K1", "F1", None, None, 0, 0, bal=0),
    tx(k(6), "K_TRM", 20200301, 2, 0.044, None, 0, "T2", "D2", "S1", "X2", "K2", "F2", "CMP1", "OLD1", 10, 20, bal=50),
    tx(k(7), "K_TRM", 20190601, 2, None, None, 0, "T1", "D1", "S1", "X1", "K1", "F1", None, None, 0, 0, bal=10),
    tx(k(8), "K_TRM", 20180715, 2, None, None, 0, "T3", "D1", "S1", "X1", "K1", "F1", None, None, 0, 0, bal=0),
    tx(k(14), "K_TRM", 20180101, 2, 0.04, None, 0, "T9", "D9", "S9", "X9", "K9", "F9", "CMP9", "OLD9", 99, 99, bal=7),  # not master
]
# other transactions: before the release date, in the window (days 0..90), after it, and for a unit that ended earlier
TXN += [
    tx(k(1), "K_FEE", 20200105, 4, wdl=0),  # -10: before
    tx(k(2), "K_WDL", 20190401, 4, wdl=100),  # +31
    tx(k(2), "K_FEE", 20190501, 5, wdl=0),  # +61
    tx(k(2), "K_WDL", 20190801, 6, wdl=999),  # +153: after the window
    tx(k(4), "K_WDL", 20200111, 3, wdl=50),  # unit ended before the release date: not in force
    tx(k(5), "K_WDL", 20210710, 3, wdl=400),  # +39 (share exactly 10%)
    tx(k(7), "K_WDL", 20190201, 3, wdl=600),  # +31
    tx(k(8), "K_WDL", 20180701, 3, wdl=950),  # +30
    tx(k(9), "K_WDL", 20180801, 3, wdl=100),  # +61, no account value
    tx(k(10), "K_FEE", 20200301, 3, wdl=None),  # day 0
    tx(k(11), "K_FEE", ymd(D(2021, 6, 15) + timedelta(days=90)), 3, wdl=0),  # day 90
    tx(k(11), "K_FEE", ymd(D(2021, 6, 15) + timedelta(days=91)), 4, wdl=0),  # day 91
]
# feed rows of other keys (section A): the pull date is 2026-12-11, a Friday; its week starts 2026-12-07
# (effective date, function, process date): lags 0, 7, 15, 50, 3, -1 (process before effective), 187, and two unparsed
FEED = [(20261207, "K_TRM", 20261207), (20261208, "K_OTH", 20261215), (20261211, "K_OTH", 20261211),
        (20261212, "K_TRM", 20261212), (20261215, "K_TRM", 20261215), (20261130, "K_TRM", 20261207),
        (20261130, "K_TRM", 20261130), (20261124, "K_TRM", 20261209), (20261125, "K_OTH", 20261125),
        (20261019, "K_TRM", 20261208), (20260921, "K_OTH", 20260921), (20260920, "K_TRM", 20260923),
        (20261340, "K_TRM", 20261209), (20261201, "K_OTH", 20260230), (20261201, "K_TRM", 20261130),
        (20260601, "K_TRM", 20261205), (20261204, "K_OTH", 20261204)]
TXN += [tx(f"Z{i:07d}", kind, eff, 1, proc=proc) for i, (eff, kind, proc) in enumerate(FEED)]

DET = [(k(i), "CO1", ISSUE[i][0]) for i in ISSUE if i != 13]
PLAN = [("CO1", p, [5] * (h) + [0] * (17 - h)) for p, h in PLANS.items()]
# eff, end, company, code, band code, current, item, consolidated item, consolidation date, guarantee date, projected band
RATE = [
    (20160101, 20171231, "CO1", "PLAN1", "ZZ", 3.0, 1, 101, 20180101, 20171231, "PB1"),
    (20160101, 20171231, "CO1", "PLAN1", "B1", 4.0, 2, 102, 20180101, 20171231, "PB2"),
    (20180101, 20991231, "CO1", "PLAN1", "ZZ", 4.5, 3, 103, 20210615, 20210101, "PB1"),
    (20180101, 20991231, "CO1", "PLAN1", "B2", 4.8, 4, 104, None, None, "PB2"),
    (20170101, 20991231, "CO1", "PLAN2", "ZZ", 5.0, 5, 105, 20190301, 20190101, "PB1"),
    (20150101, 20991231, "CO1", "PLAN5", "B3", 8.0, 8, "", None, None, "PB3"),  # blank link
    (20170101, 20170331, "CO1", "PLAN1", "B2", 3.0, 9, "n/a", None, None, None),  # second band for rate 3.0; link not a number
    (20170101, 20991231, "CO1", "PLAN7", "ZZ", 6.0, 10, 501, None, None, "PB1"),
    (20170101, 20991231, "CO1", "PLAN8", "ZZ", 6.0, 11, 502, None, None, "PB1"),
    # follow-on rows: chain 101 -> 201 -> 301; item 102 twice (rates differ, one without a start date); 103 open end
    (20180101, 20991231, "CO1", "PLAN1", "FO", 4.1, 101, 201, None, None, None),
    (20180101, 20991231, "CO1", "PLAN1", "FO", 4.2, 102, " ", None, None, None),  # blank link
    (None, 20991231, "CO1", "PLAN1", "FO", 4.3, 102, None, None, None, None),
    (20180101, None, "CO1", "PLAN1", "FO", 5.5, 103, "x9", None, None, None),  # link that is not a number
    (20200101, 20991231, "CO1", "PLAN1", "FO", 4.6, 201, 301, None, None, None),
    (20230101, 20991231, "CO1", "PLAN1", "FO", 4.7, 301, None, None, None, None),
    (20170101, 20171231, "CO1", "PLAN7", "FO", 6.1, 501, None, None, None, None),  # ends before the release date
    (20300101, 20991231, "CO1", "PLAN8", "FO", 6.2, 502, None, None, None, None),  # starts after it
]
# master rows: key, release date, birth date, issue age, plan, follow-on rate, account value
PEOPLE = [
    (1, D(2020, 1, 15), D(1950, 5, 5), 66, "PLAN1", 4.2, 1000.0),
    (2, D(2019, 3, 1), D(1945, 1, 1), 72, "PLAN2", 7.7, 2000.0),  # a rate, no candidate row
    (3, D(2022, 6, 1), D(1940, 2, 2), 79, "PLAN1", None, 3000.0),
    (4, D(2020, 1, 1), None, 50, "PLAN1", 4.1, 500.0),
    (5, D(2021, 6, 1), D(1960, 1, 1), 58, "PLAN1", 5.5, 4000.0),
    (6, D(2020, 1, 1), D(1975, 3, 3), 42, "PLAN1", 4.3, 1500.0),
    (7, D(2019, 1, 1), D(1985, 6, 6), 32, "PLAN2", None, 1000.0),
    (8, D(2018, 6, 1), D(1950, 1, 1), 67, "PLAN2", None, 1000.0),
    (9, D(2018, 6, 1), D(1955, 1, 1), 62, "PLAN2", None, None),
    (10, D(2020, 3, 1), D(2000, 1, 1), 17, "PLAN1", 9.8, 700.0),  # candidates, none with this rate
    (11, D(2021, 6, 15), D(1962, 1, 1), 55, "PLAN1", None, 2500.0),
    (17, D(2020, 3, 1), D(1970, 1, 1), 47, "PLAN1", 4.2, 800.0),
    (18, D(2019, 1, 1), D(1970, 1, 1), 48, "PLAN7", 6.1, 100.0),
    (19, D(2019, 1, 1), D(1970, 1, 1), 48, "PLAN8", 6.2, 100.0),
]
MASTER = [dict(key_a=k(i), m_release=r, m_dob=b, m_age=a, plcd=p, m_rate1=fr, m_bal=av) for i, r, b, a, p, fr, av in PEOPLE]
MASTER.append(dict(MASTER[0]))  # key on two rows: read once

_CACHE = {}


def build(duck):
    for db in ("FDB_A", "FDB_B", "FDB_C"):
        duck.execute(f"ATTACH ':memory:' AS {db}")
        duck.execute(f"CREATE SCHEMA {db}.FSCH_{db[-1]}")

    def make(table, cols, rows):
        duck.execute(f"CREATE TABLE {table} ({', '.join(f'{c} {t}' for c, t in cols)})")
        for r in rows:
            duck.execute(f"INSERT INTO {table} VALUES ({', '.join('?' * len(cols))})", list(r))

    make("FDB_B.FSCH_B.T_POP_A", [("key_a", "VARCHAR"), ("pcd", "VARCHAR"), ("plcd", "VARCHAR"), ("src", "VARCHAR"),
                                  ("writer", "VARCHAR"), ("pissue", "DATE")], POP_A)
    make("FDB_B.FSCH_B.T_POP_B", [("pcd", "VARCHAR"), ("plcd", "VARCHAR"), ("line", "VARCHAR"), ("pdesc", "VARCHAR"),
                                  ("pshort", "VARCHAR")], POP_B)
    make("FDB_A.FSCH_A.T_TXN", TXCOLS, TXN)
    make("FDB_A.FSCH_A.T_DET", [("dt_key", "VARCHAR"), ("dt_co", "VARCHAR"), ("dt_plan", "VARCHAR")], DET)
    make("FDB_A.FSCH_A.T_PLAN", [("pl_co", "VARCHAR"), ("pl_plan", "VARCHAR")] + [(f"pl_c{i}", "INTEGER") for i in range(1, 18)],
         [(c, p, *s) for c, p, s in PLAN])
    make("FDB_A.FSCH_A.T_RATE", [("rt_eff", "BIGINT"), ("rt_end", "BIGINT"), ("rt_co", "VARCHAR"), ("rt_code", "VARCHAR"),
                                 ("rt_pcode", "VARCHAR"), ("rt_cur", "DOUBLE"), ("rt_item", "INTEGER"),
                                 ("rt_consld", "VARCHAR"), ("rt_consl_d", "BIGINT"), ("rt_guar_d", "BIGINT"),
                                 ("rt_pband", "VARCHAR")], RATE)
    make("FDB_C.FSCH_C.T_MASTER", [(c, M.MASTER_TYPES[c]) for c in M.MASTER_COLS],
         [tuple(r.get(c) for c in M.MASTER_COLS) for r in MASTER])


def run(sql_text, names_map, extra=None, min_n=1, pull=None):
    """(names, types, rows) of the file's last statement; the tokens are filled from names_map. extra(duck) adds made-up
    rows after the shared fixture; min_n replaces the disclosure minimum (the file says 10); pull the pull date."""
    import duckdb

    assert sql_text.count("10 AS MIN_N") == 1
    sql_text = sql_text.replace("10 AS MIN_N", f"{min_n} AS MIN_N")
    if pull:
        sql_text = sql_text.replace("'2026-12-11'", f"'{pull}'")
    with tempfile.TemporaryDirectory() as d:
        names = os.path.join(d, "names.csv")
        with open(names, "w", newline="") as f:
            w = csv.writer(f)
            w.writerow(["token", "real"])
            w.writerows(names_map.items())
        sql, err = run_sql.fill(sql_text, names)
    assert err is None, err
    sql = re.sub(r"DATEADD\(\s*'day'\s*,", "ADD_DAYS(", sql)  # shim
    duck = duckdb.connect()
    M.shim(duck)
    duck.execute("CREATE MACRO ADD_DAYS(n, d) AS CAST(d + to_days(CAST(n AS INTEGER)) AS DATE)")
    duck.execute("CREATE MACRO TRY_TO_NUMBER(x) AS TRY_CAST(x AS BIGINT)")  # shim, as TRY_TO_DATE is in M.shim
    duck.execute("CREATE MACRO DAYOFWEEKISO(d) AS isodow(d)")
    build(duck)
    if extra:
        extra(duck)
    stmts = M.split(sql)
    for s in stmts[:-1]:
        duck.execute(s)
    cur = duck.execute(stmts[-1])
    return [c[0] for c in cur.description], [c[1] for c in cur.description], [(r[0], r[1], r[2] or "", *r[3:]) for r in cur.fetchall()]


def results():
    if "r" not in _CACHE:
        _CACHE["r"] = run(open(SQL_FILE, encoding="utf-8").read(), FAKE)
    return _CACHE["r"]


def get(section, item, col, metric):
    rows = [r for r in results()[2] if r[:4] == (section, item, col, metric)]
    assert len(rows) == 1, f"{(section, item, col, metric)}: {len(rows)} rows"
    return rows[0][4]


def check(section, metric, expected, col=""):
    """expected: {item: value}; values compare as numbers when they are numbers."""
    for item, want in expected.items():
        got = get(section, item, col, metric)
        ok = abs(float(got) - want) < 1e-3 if isinstance(want, (int, float)) else got == want
        assert ok, f"{section} {item} {col} {metric}: got {got!r}, want {want!r}"


def absent(section, item, col, metric):
    assert not [r for r in results()[2] if r[:4] == (section, item, col, metric)], (section, item, col, metric)


def pcont(xs, q):
    """Linear-interpolated percentile (PERCENTILE_CONT), worked in Python."""
    xs = sorted(xs)
    pos = q * (len(xs) - 1)
    lo = int(pos)
    hi = min(lo + 1, len(xs) - 1)
    return xs[lo] + (xs[hi] - xs[lo]) * (pos - lo)


# ---- extra made-up data for the tests that need more than the shared fixture ---------------------------------------
T_TXN, T_DET, T_PLAN, T_RATE = ("FDB_A.FSCH_A.T_TXN", "FDB_A.FSCH_A.T_DET", "FDB_A.FSCH_A.T_PLAN", "FDB_A.FSCH_A.T_RATE")


def ins(duck, table, row):
    duck.execute(f"INSERT INTO {table} VALUES ({', '.join('?' * len(row))})", list(row))


def add_plan(duck, plan, hold=1):
    ins(duck, T_PLAN, ("CO1", plan, *([5] * hold + [0] * (17 - hold))))


def add_rate(duck, *rows):  # eff, end, company, plan, band code, current, item, consolidated item, dates ..., pband
    for r in rows:
        ins(duck, T_RATE, r)


def add_master(duck, key, plan="PLANT", release=D(2019, 1, 1), dob=None, age=40, follow=None, bal=1000.0):
    r = dict(key_a=key, m_release=release, m_dob=dob, m_age=age, plcd=plan, m_rate1=follow, m_bal=bal)
    ins(duck, "FDB_C.FSCH_C.T_MASTER", [r.get(c) for c in M.MASTER_COLS])


def add_issue_unit(duck, key, plan, dep, rate=0.06, eff=20180101):
    ins(duck, "FDB_B.FSCH_B.T_POP_A", (key, "PC1", "PL1", "SRC", "WOK", D(2017, 6, 1)))
    ins(duck, T_TXN, tx(key, "K_ISS", eff, 1, rate, dep, eff))
    ins(duck, T_DET, (key, "CO1", plan))


def extra_ties(duck):
    """Four more units, all with release date 2019-01-01 and issue rate 6.0 (x100). PLAN9: two initial rows tied on the
    build's ordering, different successors. PLAN10: tied, the same successor. PLAN12: tied, no successor, current rates
    6.0 and 7.0. PLAN13: one initial row whose successor has no rate (master rate 5.0)."""
    for p in ("PLAN9", "PLAN10", "PLAN12", "PLAN13"):
        add_plan(duck, p)
    w = (20170101, 20991231, "CO1")
    add_rate(duck, w + ("PLAN9", "ZZ", 6.0, 12, "601", None, None, "PB1"), w + ("PLAN9", "ZZ", 6.0, 13, "602", None, None, "PB1"),
             w + ("PLAN9", "FO", 6.1, 601, None, None, None, None), w + ("PLAN9", "FO", 6.3, 602, None, None, None, None),
             w + ("PLAN10", "ZZ", 6.0, 14, "603", None, None, "PB1"), w + ("PLAN10", "ZZ", 6.0, 15, "603", None, None, "PB1"),
             w + ("PLAN10", "FO", 6.5, 603, None, None, None, None),
             w + ("PLAN12", "ZZ", 6.0, 16, None, None, None, "PB1"), w + ("PLAN12", "ZZ", 7.0, 17, None, None, None, "PB1"),
             w + ("PLAN13", "ZZ", 6.0, 18, "605", None, None, "PB1"), w + ("PLAN13", "FO", None, 605, None, None, None, None))
    for i, (plan, follow) in enumerate([("PLAN9", 6.1), ("PLAN10", 6.5), ("PLAN12", None), ("PLAN13", 5.0)]):
        add_issue_unit(duck, k(101 + i), plan, 1000.0)
        add_master(duck, k(101 + i), plan, follow=follow)


def extra_undated(duck):
    """An undated termination row for Q11 (in force otherwise) and for Q04 (dated termination before its release)."""
    ins(duck, T_TXN, tx(k(11), "K_TRM", 20210640, 9))
    ins(duck, T_TXN, tx(k(4), "K_TRM", 20190230, 9))


BUCKET_DAYS = [-60, -10, 10, 60, 120, 300, 500, None]  # one per timing bucket; None = a date that does not parse
BUCKET_NAMES = ["le_m31", "m30_m1", "0_30", "31_90", "91_180", "181_365", "366_plus", "date_null"]
N_FIELD_VALUES = 29


def extra_bulk(duck):
    """Band-code groups of 9 (ZA), 10 (ZB) and 10 with one deposit missing (ZC) units; 17 in-force units with a
    withdrawal in the window (9 at 5% of the account value, 8 at 20%); 29 units with 3 termination rows each, every
    value of every reason field different per unit, each unit in 3 of the 8 timing buckets."""
    for plan, code, item, n, dep in (("PLANX", "ZB", 30, 10, lambda i: 100.0 + i), ("PLANY", "ZA", 31, 9, lambda i: 500.0 + i),
                                     ("PLANZ", "ZC", 32, 10, lambda i: None if i == 0 else 700.0 + i)):
        add_plan(duck, plan)
        add_rate(duck, (20170101, 20991231, "CO1", plan, code, 6.0, item, None, None, None, None))
        for i in range(n):
            add_issue_unit(duck, k(1000 * item + i), plan, dep(i))
    for i in range(17):
        key = k(7000 + i)
        add_master(duck, key, "PLANW")
        ins(duck, T_TXN, tx(key, "K_WDL", 20190201, 3, wdl=50 if i < 9 else 200))
    for i in range(N_FIELD_VALUES):
        key = k(5000 + i)
        add_master(duck, key)
        for j in range(3):
            off = BUCKET_DAYS[(i + j) % 8]
            eff = 20190230 if off is None else ymd(D(2019, 1, 1) + timedelta(days=off))
            ins(duck, T_TXN, tx(key, "K_TRM", eff, 10 + j, None, None, 0, f"V{i:02d}", f"W{i:02d}", f"S{i:02d}", f"X{i:02d}",
                                f"K{i:02d}", f"F{i:02d}", "CMP", None, 5, 0, bal=[0, 10, -1][j]))


def run_with(extra=None, min_n=1, pull=None):
    return run(open(SQL_FILE, encoding="utf-8").read(), FAKE, extra, min_n, pull)[2]


def val(rows, section, item, col, metric):
    got = [r[4] for r in rows if r[:4] == (section, item, col, metric)]
    assert len(got) <= 1, (section, item, col, metric)
    return got[0] if got else None


# ---- the tests ----------------------------------------------------------------------------------------------------
def test_the_result_is_five_text_columns_sections_a_to_h_and_no_sort_key():
    names, types, rows = results()
    assert names == ["SECTION", "ITEM", "COLUMN_NAME", "METRIC", "VALUE"], names
    assert all("VARCHAR" in str(t) for t in types), types
    assert [r[0] for r in rows] == sorted(r[0] for r in rows), "ordered by section"
    assert {r[0][0] for r in rows} == set("ABCDEFGH"), "a section is missing"
    assert len({r[:4] for r in rows}) == len(rows), "two rows share SECTION, ITEM, COLUMN_NAME, METRIC"


def test_the_key_values_never_come_back():
    cells = {c for r in results()[2] for c in r}
    keys = set(KEYS) | {r[0] for r in TXN} | {r["key_a"] for r in MASTER}
    assert not (cells & keys), cells & keys


def parse(v):
    try:
        return datetime.strptime(str(v), "%Y%m%d").date()
    except ValueError:
        return None


def test_a_feed_recency_by_independent_date_arithmetic():
    pull = D(2026, 12, 11)
    wk0 = pull - timedelta(days=pull.weekday())  # Monday of the pull week
    assert wk0 == D(2026, 12, 7)
    rows = [(parse(r[2]), parse(r[17]), r[1] == "K_TRM") for r in TXN]  # effective, process, termination
    for dim, col in ((0, "tx_eff"), (1, "tx_proc")):
        for kk in range(12):
            ws = wk0 - timedelta(days=7 * kk)
            inweek = [r[2] for r in rows if r[dim] and ws <= r[dim] <= min(ws + timedelta(days=6), pull)]
            check("A_FEED", "rows_all", {f"week_{ws}": len(inweek)}, col)
            check("A_FEED", "rows_termination", {f"week_{ws}": sum(inweek)}, col)
        after = [r[2] for r in rows if r[dim] and r[dim] > pull]
        check("A_FEED", "rows_all", {"after_pull_date": len(after)}, col)
        check("A_FEED", "rows_termination", {"after_pull_date": sum(after)}, col)
        bad = [r[2] for r in rows if r[dim] is None]
        check("A_FEED", "rows_all", {"date_unparsed": len(bad)}, col)
        check("A_FEED", "rows_termination", {"date_unparsed": sum(bad)}, col)
    # worked by hand from FEED: week of 12-07 by effective date 12-07, 12-08, 12-11; by process date 12-07 x2, 12-08,
    # 12-09 x2, 12-11 (12-15 and 12-12 are after the pull date); the 11-30 effective week holds 11-30 x2, 12-01 x2, 12-04
    assert get("A_FEED", "week_2026-12-07", "tx_eff", "rows_all") == "3"
    assert get("A_FEED", "week_2026-11-30", "tx_eff", "rows_all") == "5"
    assert get("A_FEED", "week_2026-11-30", "tx_eff", "rows_termination") == "3"
    assert get("A_FEED", "week_2026-12-07", "tx_proc", "rows_all") == "6"
    assert get("A_FEED", "week_2026-12-07", "tx_proc", "rows_termination") == "5"
    assert get("A_FEED", "week_2026-10-26", "tx_eff", "rows_all") == "0", "an empty week shows as 0"
    assert len([r for r in results()[2] if r[0] == "A_FEED" and r[1].startswith("week_")]) == 48
    # lag buckets, by independent arithmetic
    lag = {"lag_lt_0": [], "lag_0": [], "lag_1_7": [], "lag_8_30": [], "lag_31_90": [], "lag_91_plus": [], "lag_unparsed": []}
    for e, p, t in rows:
        if e is None or p is None:
            b = "lag_unparsed"
        else:
            n = (p - e).days
            b = ("lag_lt_0" if n < 0 else "lag_0" if n == 0 else "lag_1_7" if n <= 7 else "lag_8_30" if n <= 30
                 else "lag_31_90" if n <= 90 else "lag_91_plus")
        lag[b].append(t)
    for b, ts in lag.items():
        check("A_FEED", "rows_all", {b: len(ts)}, "tx_proc-tx_eff")
        check("A_FEED", "rows_termination", {b: sum(ts)}, "tx_proc-tx_eff")
    assert [len(v) for v in lag.values()][1:6] != [0] * 5 and all(lag[b] for b in lag), "every lag bucket is populated"


def test_a_week_starts_on_monday_whatever_day_the_pull_date_is():
    for pull in ("2026-12-13", "2026-12-14", "2026-12-07", "2026-12-10"):  # Sunday, Monday, Monday, Thursday
        p = D.fromisoformat(pull)
        rows = run_with(pull=pull)
        weeks = sorted({r[1] for r in rows if r[0] == "A_FEED" and r[1].startswith("week_")})
        assert len(weeks) == 12, weeks
        assert all(D.fromisoformat(w[5:]).weekday() == 0 for w in weeks), weeks
        assert weeks[-1] == f"week_{p - timedelta(days=p.weekday())}", (pull, weeks[-1])
    assert "DATE_TRUNC('week'" not in open(SQL_FILE, encoding="utf-8").read(), "session-dependent week start"


def test_b_trm_rate_against_the_follow_on_rate():
    # first termination row on or after the release date: Q01 equal, Q05 equal, Q06 other, Q03 / Q07 / Q08 null
    # (Q04 ended before the release date: excluded)
    check("B_TREATMENT", "unit_count", {"trm_rate_equal": 2, "trm_rate_other": 1, "trm_rate_null": 3}, "tx_rate")


def test_b_windows_are_classified_per_candidate_and_rate_agreement_is_separate():
    t = "B_TREATMENT"
    # 11 candidate rows: 5 keys with one candidate (3 inside, 1 before, 1 after) and 3 keys with two (inside + no start date)
    check(t, "candidate_count", {"cand_window_inside": 6, "cand_window_before": 1, "cand_window_after": 1,
                                 "cand_window_null": 3})
    check(t, "unit_count", {"key_window_inside": 3, "key_window_before": 1, "key_window_after": 1, "key_window_null": 0,
                            "key_window_mixed": 3, "key_window_none": 6})
    # master rate: 8 keys have one; Q02 has no candidate, Q10's candidate has another rate, the others agree
    check(t, "unit_count", {"rate_agrees": 7, "rate_differs": 1, "master_rate_null": 5, "candidate_rate_null": 0,
                            "no_candidate": 1})
    # window of the agreeing candidates: 4 inside (Q10 no longer agrees), 1 before, 1 after, 1 with no start date
    check(t, "unit_count", {"agrees_window_inside": 4, "agrees_window_before": 1, "agrees_window_after": 1,
                            "agrees_window_null": 1, "agrees_window_mixed": 0})


def test_b_hops_candidates_and_dates():
    t = "B_TREATMENT"
    check(t, "unit_count", {"hops_0": 6, "hops_1": 6, "hops_2": 0, "hops_3plus": 2, "chain_not_rebuilt": 0})
    check(t, "unit_count", {"init_row_unique": 14, "init_rows_tied": 0, "init_tied_successors_differ": 0,
                            "init_tied_successors_same": 0})
    check(t, "unit_count", {"cand_rows_0": 6, "cand_rows_1": 5, "cand_rows_2plus": 3, "cand_2plus_rates_differ": 3,
                            "cand_2plus_rates_same": 0})
    check(t, "unit_count", {"le_m31": 5, "m30_m1": 0, "0_30": 2, "31_90": 1, "91_180": 0, "181_365": 2, "366_plus": 0,
                            "date_null": 4}, "rt_consl_d")
    check(t, "unit_count", {"le_m31": 7, "m30_m1": 0, "0_30": 1, "31_90": 0, "91_180": 0, "181_365": 2, "366_plus": 0,
                            "date_null": 4}, "rt_guar_d")


def test_b_the_consolidated_item_link_is_text_and_malformed_ones_are_counted():
    t = "B_TREATMENT"
    # 9 initial rows: 7 numbers, 1 blank, 1 'n/a'; 8 follow-on rows: 2 numbers, 1 blank, 1 'x9', 4 null
    check(t, "init_rows", {"link_ok": 7, "link_blank": 1, "link_nonnumeric": 1, "link_null": 0}, "rt_consld")
    check(t, "follow_rows", {"link_ok": 2, "link_blank": 1, "link_nonnumeric": 1, "link_null": 4}, "rt_consld")
    body = open(SQL_FILE, encoding="utf-8").read()
    assert "TRY_TO_NUMBER({{C048}}" in body and body.count("{{C048}}") == 3, "the link is normalised once"


def test_b_tied_initial_rows_are_kept_and_reported_apart_from_follow_on_duplicates():
    base, rows = results()[2], run_with(extra_ties)
    t = "B_TREATMENT"

    def v(r, item, col=""):
        return int(val(r, t, item, col, "unit_count"))

    assert v(rows, "init_rows_tied") == 3 and v(rows, "init_tied_successors_differ") == 1
    assert v(rows, "init_tied_successors_same") == 2  # PLAN10: the same link twice; PLAN12: no link on either row
    assert v(rows, "init_row_unique") == v(base, "init_row_unique") + 1  # PLAN13
    assert v(rows, "chain_not_rebuilt") == 0
    # tied keys leave the chain checks; PLAN13's key joins them, with a candidate without a rate
    assert v(rows, "hops_1") == v(base, "hops_1") + 1
    assert v(rows, "key_window_inside") == v(base, "key_window_inside") + 1
    assert v(rows, "candidate_rate_null") == 1 and v(rows, "rate_agrees") == v(base, "rate_agrees")
    # E: PLAN12's tied rows disagree on the current rate (6.0 equals the issue rate x100, 7.0 does not)
    e = "E_SELECTION"
    assert int(val(rows, e, "agree_nodep_tied_differ", "", "unit_count")) == 1
    assert int(val(rows, e, "agree_nodep_equal_x100", "", "unit_count")) == int(val(base, e, "agree_nodep_equal_x100", "", "unit_count")) + 3


def test_c_outcome_value_counts_by_timing():
    c = "C_OUTCOME"
    check(c, "rows_0_30", {"all_rows": 1}, "")
    check(c, "rows_31_90", {"all_rows": 3}, "")
    check(c, "rows_m30_m1", {"all_rows": 1}, "")
    check(c, "rows_91_180", {"all_rows": 1}, "")
    check(c, "rows_181_365", {"all_rows": 2}, "")
    absent(c, "all_rows", "", "rows_le_m31")
    absent(c, "all_rows", "", "rows_date_null")
    tran = {("T1", "m30_m1"): 1, ("T1", "31_90"): 1, ("T1", "91_180"): 1, ("T1", "181_365"): 1,
            ("T2", "0_30"): 1, ("T2", "31_90"): 1, ("T3", "31_90"): 1, ("T3", "181_365"): 1}
    for (v, b), n in tran.items():
        check(c, f"rows_{b}", {v: n}, "tx_tran")
    check(c, "rows_31_90", {"D1": 2, "D2": 1}, "tx_dist")
    check(c, "rows_181_365", {"D1": 1, "D2": 1}, "tx_dist")
    check(c, "rows_m30_m1", {"S2": 1}, "tx_st1")
    check(c, "rows_31_90", {"S1": 3}, "tx_st1")
    check(c, "rows_31_90", {"X1": 2, "X2": 1}, "tx_st2")
    check(c, "rows_31_90", {"K1": 2, "K2": 1}, "tx_cls")
    check(c, "rows_31_90", {"F1": 2, "F2": 1}, "tx_f1099")
    assert get(c, "T3", "tx_tran", "rows_181_365") == "1"
    absent(c, "T9", "tx_tran", "rows_le_m31")  # the unit outside the master never shows
    assert not [r for r in results()[2] if r[1] in ("T9", "D9", "S9", "X9", "K9", "F9")]


def test_c_fill_and_amount_shares():
    c = "C_OUTCOME"
    check(c, "rows_m30_m1", {"fill_share": 1.0}, "tx_comp")
    check(c, "rows_31_90", {"fill_share": 1 / 3}, "tx_comp")
    check(c, "rows_0_30", {"fill_share": 0.0}, "tx_comp")
    check(c, "rows_31_90", {"fill_share": 1 / 3}, "tx_old")
    check(c, "rows_m30_m1", {"fill_share": 0.0}, "tx_old")
    check(c, "rows_0_30", {"gt_0_share": 1.0}, "tx_surr")
    check(c, "rows_m30_m1", {"gt_0_share": 1.0}, "tx_surr")
    check(c, "rows_31_90", {"gt_0_share": 1 / 3}, "tx_surr")  # a null amount counts as not > 0
    check(c, "rows_181_365", {"gt_0_share": 0.0}, "tx_surr")
    check(c, "rows_0_30", {"gt_0_share": 1.0}, "tx_wdl")
    check(c, "rows_31_90", {"gt_0_share": 1 / 3}, "tx_wdl")
    check(c, "rows_91_180", {"gt_0_share": 0.0}, "tx_wdl")
    absent(c, "fill_share", "tx_comp", "rows_le_m31")  # no rows there: no share


def test_c_code_by_age_charge_and_balance_after():
    c = "C_OUTCOME"
    check(c, "rows_age_lt60", {"T1": 1, "T2": 1}, "tx_tran")
    check(c, "rows_age_60_69", {"T1": 2, "T3": 1}, "tx_tran")
    check(c, "rows_age_80_plus", {"T2": 1, "T3": 1}, "tx_tran")
    check(c, "rows_age_null", {"T1": 1}, "tx_tran")
    absent(c, "T2", "tx_tran", "rows_age_70_79")
    check(c, "rows_surr_gt_0", {"T1": 1, "T2": 2}, "tx_tran")
    check(c, "rows_surr_eq_0", {"T1": 2, "T3": 2}, "tx_tran")
    check(c, "rows_surr_null", {"T1": 1}, "tx_tran")
    # balance after (Q01 0, Q04 none, Q05 0, Q07 10 for T1; Q03 100, Q06 50 for T2; Q03 -5, Q08 0 for T3)
    check(c, "rows_bal_zero", {"T1": 2, "T3": 1}, "tx_tran")
    check(c, "rows_bal_positive", {"T1": 1, "T2": 2}, "tx_tran")
    check(c, "rows_bal_negative", {"T3": 1}, "tx_tran")
    check(c, "rows_bal_null", {"T1": 1}, "tx_tran")
    absent(c, "T2", "tx_tran", "rows_bal_zero")


def test_c_only_the_top_15_values_get_their_own_row():
    """18 + 3 code values: the top 15 come back by name, the rest as 'other' (checked on a bigger fake table)."""

    def more(duck):
        for i in range(18):  # 18 more termination rows of master key Q02, each with its own code
            duck.execute("INSERT INTO FDB_A.FSCH_A.T_TXN (tx_key, tx_kind, tx_eff, tx_rate_eff, tx_item, tx_tran) "
                         "VALUES (?, 'K_TRM', 20190401, 0, 50, ?)", [k(2), f"V{i:02d}"])

    rows = run_with(more)
    codes = {r[1] for r in rows if r[0] == "C_OUTCOME" and r[2] == "tx_tran"}
    assert "other" in codes
    named = {c for c in codes if c != "other"}
    assert len(named) == 15, len(named)
    n_other = sum(int(r[4]) for r in rows if r[0] == "C_OUTCOME" and r[1] == "other" and r[2] == "tx_tran"
                  and re.match(r"rows_(le_m31|m30_m1|0_30|31_90|91_180|181_365|366_plus|date_null)$", r[3]))
    assert n_other == 6, n_other  # codes: T1 x4, T2 x2, T3 x2, V00..V17 x1 each; ranks 16+ are V12..V17 (ties by value)


def test_d_partial_withdrawals():
    d = "D_PARTIAL_WD"
    check(d, "unit_count", {"in_force_at_release": 13, "units_with_txn": 7})
    check(d, "unit_count", {"termination_date_unparsed_units": 0, "in_force_unknown_undated_termination": 0}, "tx_eff")
    check(d, "unit_count", {"units_with_withdrawal": 5}, "tx_wdl")
    check(d, "row_count", {"K_WDL": 5, "K_FEE": 3}, "tx_kind")
    check(d, "unit_count", {"K_WDL": 5, "K_FEE": 3}, "tx_kind")
    for grp, want in {"wd_none": (8, 3, 0), "wd_share_0_10": (1, 0, 0), "wd_share_10_50": (1, 0, 1),
                      "wd_share_50_90": (1, 0, 1), "wd_share_90_plus": (1, 1, 0), "wd_av_null_or_0": (1, 0, 0)}.items():
        for metric, n in zip(("unit_count", "terminated_0_90", "terminated_after_90"), want):
            check(d, metric, {grp: n})


def test_d_withdrawal_amounts_per_group_and_overall():
    d = "D_PARTIAL_WD"
    # per-key totals: 100 (0-10%), 400 (10-50%), 600 (50-90%), 950 (90%+), 100 (no usable account value)
    check(d, "wd_total_unit_count", {"all_withdrawals": 5, "wd_share_0_10": 1, "wd_share_10_50": 1, "wd_share_50_90": 1,
                                     "wd_share_90_plus": 1, "wd_av_null_or_0": 1}, "tx_wdl")
    check(d, "wd_total_sum", {"all_withdrawals": 2150}, "tx_wdl")  # overall only: group sums would be additive leaks
    check(d, "wd_total_p50", {"all_withdrawals": 400, "wd_share_90_plus": 950}, "tx_wdl")
    absent(d, "wd_none", "tx_wdl", "wd_total_sum")


def test_d_no_group_sum_so_overall_minus_groups_cannot_reveal_a_singleton():
    def extra(duck):  # 10 keys withdrawing 50 (0-10% of 1000), 1 withdrawing 600 (50-90%)
        for i in range(11):
            key = k(8000 + i)
            add_master(duck, key, "PLANV")
            ins(duck, T_TXN, tx(key, "K_WDL", 20190201, 3, wdl=50 if i < 10 else 600))
    rows = run_with(extra, min_n=10)
    d = "D_PARTIAL_WD"
    sums = [r for r in rows if r[0] == d and r[3] == "wd_total_sum"]
    assert [r[1] for r in sums] == ["all_withdrawals"], sums
    # the shared fixture adds one key to each of these groups (100 and 600): 11 and 2
    assert val(rows, d, "wd_share_0_10", "tx_wdl", "wd_total_unit_count") == "11"
    assert val(rows, d, "wd_share_50_90", "tx_wdl", "wd_total_unit_count") == "2"
    assert float(val(rows, d, "all_withdrawals", "tx_wdl", "wd_total_sum")) == 2150 + 10 * 50 + 600


def test_d_undated_terminations_are_unknown_not_in_force():
    rows = run_with(extra_undated)
    d = "D_PARTIAL_WD"
    # Q11 (in force) and Q04 (a dated termination before its release date) each get an undated termination row
    assert val(rows, d, "termination_date_unparsed_units", "tx_eff", "unit_count") == "2"
    assert val(rows, d, "in_force_unknown_undated_termination", "tx_eff", "unit_count") == "1"  # Q11 only
    assert val(rows, d, "in_force_at_release", "", "unit_count") == "12"  # was 13: Q11 leaves the denominator
    assert val(rows, d, "units_with_txn", "", "unit_count") == "6"  # Q11's fee row in the window goes with it
    assert val(rows, "C_OUTCOME", "all_rows", "", "rows_date_null") == "2"


def test_e_selection_and_issue_join_losses():
    e = "E_SELECTION"
    check(e, "unit_count", {"base_units": 17, "linked": 14, "deposit_below_minimum": 1, "deposit_missing": 0,
                            "no_date_window": 1, "no_rate_rows_for_plan": 1})
    check(e, "unit_count", {"agree_nodep_equal": 0, "agree_nodep_equal_x100": 12, "agree_nodep_equal_div100": 1,
                            "agree_nodep_other": 2, "agree_nodep_null_rate": 0, "agree_nodep_no_link": 2,
                            "agree_nodep_tied_differ": 0})
    check(e, "unit_count", {"lost_issue_join_total": 2, "lost_no_txn_rows": 1, "lost_rows_none_issue_function": 1,
                            "lost_issue_rows_present": 0})
    check(e, "unit_count", {"issue_eff_date_unparsed": 1}, "tx_eff")


def test_e_a_missing_deposit_is_not_a_deposit_below_the_minimum():
    def nulldep(duck):
        duck.execute("UPDATE FDB_A.FSCH_A.T_TXN SET tx_dep = NULL WHERE tx_key = ? AND tx_kind = 'K_ISS'", [k(15)])  # window, band min 300

    e = "E_SELECTION"
    rows = run_with(nulldep)
    assert val(rows, e, "deposit_missing", "", "unit_count") == "1"
    assert val(rows, e, "deposit_below_minimum", "", "unit_count") == "0"  # was 1: Q15 moved to the missing class
    assert val(rows, e, "linked", "", "unit_count") == "14"


def test_f_band_decoding():
    f = "F_BANDS"
    check(f, "rate_row_count", {"ZZ": 5, "B1": 1, "B2": 2, "B3": 1, "FO": 8}, "rt_pcode")
    check(f, "rate_row_count", {"PB1": 5, "PB2": 2, "PB3": 1, "(null)": 9}, "rt_pband")
    check(f, "rate_row_count", {"ZZ|PB1": 5, "B1|PB2": 1, "B2|PB2": 1, "B2|(null)": 1, "B3|PB3": 1, "FO|(null)": 8},
          "rt_pcode|rt_pband")
    check(f, "unit_count", {"matched_units": 14, "matched_units_2plus_codes": 2})
    allm = {"B1": [30000, 150, 1000], "ZZ": [60000, 50, 150, 1000, 1000, 1000, 50, 1000, 1000],
            "B2": [50, 50, 250], "B3": [100]}
    uniq = {"B1": [30000, 150, 1000], "ZZ": [60000, 150, 1000, 1000, 1000, 1000, 1000], "B2": [250], "B3": [100]}
    for scope, groups in (("all", allm), ("unique", uniq)):
        for code, xs in groups.items():
            check(f, f"{scope}_unit_count", {code: len(xs)}, "rt_pcode")
            check(f, f"{scope}_deposit_min", {code: min(xs)}, "tx_dep")
            check(f, f"{scope}_deposit_p10", {code: pcont(xs, 0.1)}, "tx_dep")
            check(f, f"{scope}_deposit_p50", {code: pcont(xs, 0.5)}, "tx_dep")
            check(f, f"{scope}_deposit_p90", {code: pcont(xs, 0.9)}, "tx_dep")
            check(f, f"{scope}_deposit_max", {code: max(xs)}, "tx_dep")


def test_g_rate_variation_cells():
    g = "G_VARIATION"
    check(g, "cell_count", {"cells": 9, "cells_rates_0": 3, "cells_rates_1": 4, "cells_rates_2": 1, "cells_rates_3plus": 1})
    check(g, "p50", {"units_per_cell": 1})
    check(g, "max", {"units_per_cell": 3})


def test_h_age_under_18():
    check("H_AGE", "unit_count", {"issue_age_lt_18": 1}, "m_age")


# ---- disclosure: a small group returns its count only ---------------------------------------------------------------
STATS = re.compile(r"_deposit_(min|p10|p50|p90|max)$")


def numeric_summaries(rows):
    """Every row that carries a min / percentile / max / sum / share."""
    return [r for r in rows if STATS.search(r[3]) or r[3] in ("wd_total_sum", "wd_total_p50")
            or r[1] in ("fill_share", "gt_0_share") or (r[1] == "units_per_cell" and r[3] in ("p50", "max"))]


def test_disclosure_small_groups_return_counts_only():
    rows = run_with(min_n=10)
    assert not numeric_summaries(rows), numeric_summaries(rows)[:3]  # the shared fixture has no group of 10
    assert val(rows, "F_BANDS", "ZZ", "rt_pcode", "all_unit_count") == "9"  # the count itself stays
    assert val(rows, "D_PARTIAL_WD", "all_withdrawals", "tx_wdl", "wd_total_unit_count") == "5"
    assert val(rows, "G_VARIATION", "cells", "", "cell_count") == "9"


def test_disclosure_the_minimum_is_inclusive_and_needs_non_null_values():
    rows = run_with(extra_bulk, min_n=10)
    f, d = "F_BANDS", "D_PARTIAL_WD"
    # ZB: 10 units, 10 deposits -> summaries; ZA: 9 units; ZC: 10 units but 9 deposits; ZZ: 9 units
    assert val(rows, f, "ZB", "rt_pcode", "all_unit_count") == "10"
    assert [float(val(rows, f, "ZB", "tx_dep", f"all_deposit_{s}")) for s in ("min", "p50", "max")] == [100, 104.5, 109]
    assert float(val(rows, f, "ZB", "tx_dep", "unique_deposit_p10")) == pcont([100 + i for i in range(10)], 0.1)
    for code, n in (("ZA", "9"), ("ZC", "10"), ("ZZ", "9")):
        assert val(rows, f, code, "rt_pcode", "all_unit_count") == n
        assert not [r for r in rows if r[0] == f and r[1] == code and STATS.search(r[3])], code
    # D: 0-10% group = 1 + 9 keys (sum 100 + 9 x 50, median 50); 10-50% = 1 + 8 keys = 9, count only
    assert val(rows, d, "wd_share_0_10", "tx_wdl", "wd_total_unit_count") == "10"
    assert val(rows, d, "wd_share_0_10", "tx_wdl", "wd_total_sum") is None  # no group-level sum, even above MIN_N
    assert float(val(rows, d, "wd_share_0_10", "tx_wdl", "wd_total_p50")) == 50
    assert val(rows, d, "wd_share_10_50", "tx_wdl", "wd_total_unit_count") == "9"
    assert val(rows, d, "wd_share_10_50", "tx_wdl", "wd_total_sum") is None
    assert float(val(rows, d, "all_withdrawals", "tx_wdl", "wd_total_sum")) == 2150 + 9 * 50 + 8 * 200
    # C: a bucket has its shares when 10 or more keys sit in it (each row here is another key): 3 rows per unit in
    # buckets (i + j) mod 8, plus the shared fixture's termination rows; date_null gets 9, le_m31 exactly 10
    n = {b: sum(1 for i in range(N_FIELD_VALUES) for j in range(3) if (i + j) % 8 == x) for x, b in enumerate(BUCKET_NAMES)}
    for r in results()[2]:
        if r[:2] == ("C_OUTCOME", "all_rows"):
            n[r[3][5:]] += int(r[4])
    assert n["date_null"] == 9 and n["le_m31"] == 10, n
    for b in BUCKET_NAMES:
        assert (val(rows, "C_OUTCOME", "fill_share", "tx_comp", f"rows_{b}") is not None) == (n[b] >= 10), (b, n[b])
        assert (val(rows, "C_OUTCOME", "gt_0_share", "tx_wdl", f"rows_{b}") is not None) == (n[b] >= 10), (b, n[b])
    assert val(rows, "G_VARIATION", "units_per_cell", "", "max") == "29"
    # every summary row sits on a group of at least 10
    for r in numeric_summaries(rows):
        if STATS.search(r[3]):
            scope = r[3].split("_")[0]
            assert int(val(rows, f, r[1], "rt_pcode", f"{scope}_unit_count")) >= 10, r
        elif r[3] in ("wd_total_sum", "wd_total_p50"):
            assert int(val(rows, d, r[1], "tx_wdl", "wd_total_unit_count")) >= 10, r
        elif r[1] in ("fill_share", "gt_0_share"):
            assert int(val(rows, "C_OUTCOME", "all_rows", "", r[3])) >= 10, r


def test_budget_the_result_stays_under_1000_rows_with_every_bucket_and_20_plus_values_per_field():
    """Dense case: all 8 buckets, 29 values per field each in 3 buckets (691 rows today). The worst case is in the SQL
    header: about 1,400 rows (C alone 6 fields x 16 labels x 8 buckets = 768, plus its cross-tabs)."""
    cols = ["tx_tran", "tx_dist", "tx_st1", "tx_st2", "tx_cls", "tx_f1099"]
    assert N_FIELD_VALUES >= 20 and len(BUCKET_NAMES) == 8
    rows = run_with(extra_bulk, min_n=10)
    for b in BUCKET_NAMES:
        assert int(val(rows, "C_OUTCOME", "all_rows", "", f"rows_{b}")) > 0, b
    for col in cols:
        named = {r[1] for r in rows if r[0] == "C_OUTCOME" and r[2] == col}
        assert "other" in named and len(named - {"other"}) == 15, (col, len(named))
    assert len({r[:4] for r in rows}) == len(rows)
    assert len(rows) < 1000, len(rows)


# ---- the file itself ------------------------------------------------------------------------------------------------
def body_of(path):
    return "\n".join(l for l in open(path, encoding="utf-8").read().splitlines() if not l.strip().startswith("--"))


def test_the_file_only_reads():
    body = body_of(SQL_FILE)
    stmts = M.split(body)
    for s in stmts:
        assert re.match(r"(CREATE OR REPLACE TEMPORARY TABLE tmp3?_\w+ AS|SELECT)\b", s), s[:80]
    assert not re.search(r"\b(INSERT|UPDATE|DELETE|DROP|ALTER|TRUNCATE|MERGE|GRANT|USE)\b", body, re.I)
    assert stmts[-1].startswith("SELECT"), "one result: the file ends in the one query"
    assert not any(s.startswith("SELECT") for s in stmts[:-1]), "no other statement returns rows"
    assert not run_sql.THEN.search(open(SQL_FILE, encoding="utf-8").read()), "run_sql would read a comment as --then"


def test_the_shared_steps_have_the_text_of_02():
    def named(path):
        return {re.match(r"CREATE OR REPLACE TEMPORARY TABLE (\w+) AS", s).group(1): re.sub(r"\s+", " ", s)
                for s in M.split(body_of(path)) if s.startswith("CREATE OR REPLACE TEMPORARY TABLE")}

    a, b = named(SQL_02), named(SQL_FILE)
    for t in ("tmp_pop", "tmp_iss", "tmp_details", "tmp_prodd", "tmp_oa3", "tmp_oa4"):
        assert a[t] == b[t], t


def test_the_pull_date_is_one_literal_at_the_top():
    body = body_of(SQL_FILE)
    assert body.count("2026-12-11") == 1, "the pull date is written once"
    assert M.split(body)[0].startswith("CREATE OR REPLACE TEMPORARY TABLE tmp3_param AS")
    assert "CAST('2026-12-11' AS DATE) AS PULL_DATE" in M.split(body)[0]


def test_every_token_in_sql_files_has_the_token_shape():
    for f in sorted(os.listdir(os.path.join(ROOT, "sql"))):
        for t in run_sql.FIND.findall(open(os.path.join(ROOT, "sql", f), encoding="utf-8").read()):
            assert run_sql.KIND.match(t), (f, t)


def test_new_tokens_continue_the_series_and_are_all_in_the_fake_map():
    toks = set(run_sql.FIND.findall(open(SQL_FILE, encoding="utf-8").read()))
    new = {t for t in toks if t not in M.FAKE}
    assert new == {f"C{i:03d}" for i in range(75, 90)}, sorted(new)
    assert not (toks - set(FAKE)), toks - set(FAKE)
