"""
test_followups.py -- `sql/03_followups.sql` on made-up tables in DuckDB.

Same method as test_master_checks.py (fake names map through tools/run_sql.py's fill, statement by statement, the last
result checked against values worked by hand from the small tables below; the shims and stubs are described there, plus
DATEADD('day', n, d) -> ADD_DAYS(n, d), a macro). Run: `uvx --with duckdb python tests/run_all.py`.

Keys Q01..Q19 (the made-up population). Each unit's story is in the PEOPLE table below; the expected numbers in the
tests are worked from it by hand (the feed section's from the rows by independent Python date arithmetic).

What DuckDB cannot prove about the work database: that Snowflake resolves the same names, types and implicit casts
(rate-table consolidated item is text there, the item is a number: the join relies on an implicit cast); that
DATE_TRUNC('week') starts on Monday under the session's WEEK_START setting; that DATEADD('day', ...), PERCENTILE_CONT ...
WITHIN GROUP, QUALIFY ... NULLS LAST and the unrolled joins behave as here on real volumes and duplicates; the real
spread of values (how many distinct codes, how many rows per key), hence the real row count of the result; the
columns' real meaning (the withdrawal-amount and function columns are picked by evidence, not by a document).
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
    "C085": "rt_consl_d", "C086": "rt_guar_d", "C087": "rt_pband",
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
          ("tx_wdl", "DOUBLE")]


def ymd(d):
    return d.year * 10000 + d.month * 100 + d.day


def tx(key, kind, eff, item=1, rate=None, dep=None, rate_eff=0, tran=None, dist=None, st1=None, st2=None, cls=None,
       f=None, comp=None, old=None, surr=None, wdl=None):
    return (key, kind, eff, rate_eff, rate, dep, item, tran, dist, st1, st2, cls, f, comp, old, surr, wdl)


def k(i):
    return f"Q{i:07d}"


TXN = [tx(k(i), "K_ISS", e, 1, r, dp, re_) for i, (_, e, re_, r, dp) in ISSUE.items()]
TXN.append(tx(k(13), "K_OTH", 20170101))  # rows, no issue function
# termination rows: (tran, dist, st1, st2, cls, f1099, comp, old, surr, wdl)
TXN += [
    tx(k(1), "K_TRM", 20200301, 2, 0.042, None, 0, "T1", "D1", "S1", "X1", "K1", "F1", None, None, None, 0),
    tx(k(3), "K_TRM", 20220601, 2, None, None, 0, "T2", "D2", "S1", "X1", "K2", "F1", None, None, 50, 500),
    tx(k(3), "K_TRM", 20230101, 3, None, None, 0, "T3", "D2", "S1", "X1", "K2", "F1", None, None, 0, 0),
    tx(k(4), "K_TRM", 20191215, 2, 0.041, None, 0, "T1", "D1", "S2", "X1", "K1", "F1", "CMP1", None, 30, 0),
    tx(k(5), "K_TRM", 20211201, 2, 0.055, None, 0, "T1", "D1", "S1", "X1", "K1", "F1", None, None, 0, 0),
    tx(k(6), "K_TRM", 20200301, 2, 0.044, None, 0, "T2", "D2", "S1", "X2", "K2", "F2", "CMP1", "OLD1", 10, 20),
    tx(k(7), "K_TRM", 20190601, 2, None, None, 0, "T1", "D1", "S1", "X1", "K1", "F1", None, None, 0, 0),
    tx(k(8), "K_TRM", 20180715, 2, None, None, 0, "T3", "D1", "S1", "X1", "K1", "F1", None, None, 0, 0),
    tx(k(14), "K_TRM", 20180101, 2, 0.04, None, 0, "T9", "D9", "S9", "X9", "K9", "F9", "CMP9", "OLD9", 99, 99),  # not master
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
FEED = [(20261207, "K_TRM"), (20261208, "K_OTH"), (20261211, "K_OTH"), (20261212, "K_TRM"), (20261215, "K_TRM"),
        (20261130, "K_TRM"), (20261130, "K_TRM"), (20261124, "K_TRM"), (20261125, "K_OTH"), (20261019, "K_TRM"),
        (20260921, "K_OTH"), (20260920, "K_TRM"), (20261340, "K_TRM")]
TXN += [tx(f"Z{i:07d}", kind, eff, 1) for i, (eff, kind) in enumerate(FEED)]

DET = [(k(i), "CO1", ISSUE[i][0]) for i in ISSUE if i != 13]
PLAN = [("CO1", p, [5] * (h) + [0] * (17 - h)) for p, h in PLANS.items()]
# eff, end, company, code, band code, current, item, consolidated item, consolidation date, guarantee date, projected band
RATE = [
    (20160101, 20171231, "CO1", "PLAN1", "ZZ", 3.0, 1, 101, 20180101, 20171231, "PB1"),
    (20160101, 20171231, "CO1", "PLAN1", "B1", 4.0, 2, 102, 20180101, 20171231, "PB2"),
    (20180101, 20991231, "CO1", "PLAN1", "ZZ", 4.5, 3, 103, 20210615, 20210101, "PB1"),
    (20180101, 20991231, "CO1", "PLAN1", "B2", 4.8, 4, 104, None, None, "PB2"),
    (20170101, 20991231, "CO1", "PLAN2", "ZZ", 5.0, 5, 105, 20190301, 20190101, "PB1"),
    (20150101, 20991231, "CO1", "PLAN5", "B3", 8.0, 8, None, None, None, "PB3"),
    (20170101, 20170331, "CO1", "PLAN1", "B2", 3.0, 9, None, None, None, None),  # second band for rate 3.0
    (20170101, 20991231, "CO1", "PLAN7", "ZZ", 6.0, 10, 501, None, None, "PB1"),
    (20170101, 20991231, "CO1", "PLAN8", "ZZ", 6.0, 11, 502, None, None, "PB1"),
    # follow-on rows: chain 101 -> 201 -> 301; item 102 twice (rates differ, one without a start date); 103 open end
    (20180101, 20991231, "CO1", "PLAN1", "FO", 4.1, 101, 201, None, None, None),
    (20180101, 20991231, "CO1", "PLAN1", "FO", 4.2, 102, None, None, None, None),
    (None, 20991231, "CO1", "PLAN1", "FO", 4.3, 102, None, None, None, None),
    (20180101, None, "CO1", "PLAN1", "FO", 5.5, 103, None, None, None, None),
    (20200101, 20991231, "CO1", "PLAN1", "FO", 4.6, 201, 301, None, None, None),
    (20230101, 20991231, "CO1", "PLAN1", "FO", 4.7, 301, None, None, None, None),
    (20170101, 20171231, "CO1", "PLAN7", "FO", 6.1, 501, None, None, None, None),  # ends before the release date
    (20300101, 20991231, "CO1", "PLAN8", "FO", 6.2, 502, None, None, None, None),  # starts after it
]
# master rows: key, release date, birth date, issue age, plan, follow-on rate, account value
PEOPLE = [
    (1, D(2020, 1, 15), D(1950, 5, 5), 66, "PLAN1", 4.2, 1000.0),
    (2, D(2019, 3, 1), D(1945, 1, 1), 72, "PLAN2", None, 2000.0),
    (3, D(2022, 6, 1), D(1940, 2, 2), 79, "PLAN1", None, 3000.0),
    (4, D(2020, 1, 1), None, 50, "PLAN1", 4.1, 500.0),
    (5, D(2021, 6, 1), D(1960, 1, 1), 58, "PLAN1", 5.5, 4000.0),
    (6, D(2020, 1, 1), D(1975, 3, 3), 42, "PLAN1", 4.3, 1500.0),
    (7, D(2019, 1, 1), D(1985, 6, 6), 32, "PLAN2", None, 1000.0),
    (8, D(2018, 6, 1), D(1950, 1, 1), 67, "PLAN2", None, 1000.0),
    (9, D(2018, 6, 1), D(1955, 1, 1), 62, "PLAN2", None, None),
    (10, D(2020, 3, 1), D(2000, 1, 1), 17, "PLAN1", 4.1, 700.0),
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
                                 ("rt_consld", "INTEGER"), ("rt_consl_d", "BIGINT"), ("rt_guar_d", "BIGINT"),
                                 ("rt_pband", "VARCHAR")], RATE)
    make("FDB_C.FSCH_C.T_MASTER", [(c, M.MASTER_TYPES[c]) for c in M.MASTER_COLS],
         [tuple(r.get(c) for c in M.MASTER_COLS) for r in MASTER])


def run(sql_text, names_map):
    """(names, types, rows) of the file's last statement; the tokens are filled from names_map."""
    import duckdb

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
    build(duck)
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


# ---- the tests ----------------------------------------------------------------------------------------------------
def test_the_result_is_five_text_columns_sections_a_to_h_and_no_sort_key():
    names, types, rows = results()
    assert names == ["SECTION", "ITEM", "COLUMN_NAME", "METRIC", "VALUE"], names
    assert all("VARCHAR" in str(t) for t in types), types
    assert [r[0] for r in rows] == sorted(r[0] for r in rows), "ordered by section"
    assert {r[0][0] for r in rows} == set("ABCDEFGH"), "a section is missing"
    assert len(rows) < 600, len(rows)
    assert len({r[:4] for r in rows}) == len(rows), "two rows share SECTION, ITEM, COLUMN_NAME, METRIC"


def test_the_key_values_never_come_back():
    cells = {c for r in results()[2] for c in r}
    keys = set(KEYS) | {r[0] for r in TXN} | {r["key_a"] for r in MASTER}
    assert not (cells & keys), cells & keys


def test_a_feed_recency_by_independent_date_arithmetic():
    pull = D(2026, 12, 11)
    wk0 = pull - timedelta(days=pull.weekday())  # Monday of the pull week
    assert wk0 == D(2026, 12, 7)
    rows = []
    for r in TXN:
        try:
            rows.append((datetime.strptime(str(r[2]), "%Y%m%d").date(), r[1] == "K_TRM"))
        except ValueError:
            rows.append((None, r[1] == "K_TRM"))
    for kk in range(12):
        ws = wk0 - timedelta(days=7 * kk)
        inweek = [t for d, t in rows if d and ws <= d <= min(ws + timedelta(days=6), pull)]
        check("A_FEED", "rows_all", {f"week_{ws}": len(inweek)}, "tx_eff")
        check("A_FEED", "rows_termination", {f"week_{ws}": sum(inweek)}, "tx_eff")
    assert get("A_FEED", "week_2026-12-07", "tx_eff", "rows_all") == "3"  # 12-07, 12-08, 12-11
    assert get("A_FEED", "week_2026-11-30", "tx_eff", "rows_termination") == "2"
    assert get("A_FEED", "week_2026-09-21", "tx_eff", "rows_all") == "1"  # the earliest week; 09-20 is outside
    assert get("A_FEED", "week_2026-10-26", "tx_eff", "rows_all") == "0", "an empty week shows as 0"
    after = [t for d, t in rows if d and d > pull]
    check("A_FEED", "rows_all", {"after_pull_date": len(after)}, "tx_eff")
    check("A_FEED", "rows_termination", {"after_pull_date": sum(after)}, "tx_eff")
    bad = [t for d, t in rows if d is None]
    check("A_FEED", "rows_all", {"date_unparsed": len(bad)}, "tx_eff")  # includes the unit whose issue date is bad
    check("A_FEED", "rows_termination", {"date_unparsed": sum(bad)}, "tx_eff")
    assert len([r for r in results()[2] if r[0] == "A_FEED" and r[1].startswith("week_")]) == 24


def test_b_trm_rate_against_the_follow_on_rate():
    # first termination row on or after the release date: Q01 equal, Q05 equal, Q06 other, Q03 / Q07 / Q08 null
    # (Q04 ended before the release date: excluded)
    check("B_TREATMENT", "unit_count", {"trm_rate_equal": 2, "trm_rate_other": 1, "trm_rate_null": 3}, "tx_rate")


def test_b_window_hops_candidates_and_dates():
    t = "B_TREATMENT"
    check(t, "unit_count", {"window_inside": 5, "window_before": 1, "window_after": 1, "window_null": 7})
    check(t, "unit_count", {"hops_0": 6, "hops_1": 6, "hops_2": 0, "hops_3plus": 2, "chain_not_rebuilt": 0})
    check(t, "unit_count", {"cand_rows_0": 6, "cand_rows_1": 5, "cand_rows_2plus": 3, "cand_2plus_rates_differ": 3,
                            "cand_2plus_rates_same": 0})
    check(t, "unit_count", {"le_m31": 5, "m30_m1": 0, "0_30": 2, "31_90": 1, "91_180": 0, "181_365": 2, "366_plus": 0,
                            "date_null": 4}, "rt_consl_d")
    check(t, "unit_count", {"le_m31": 7, "m30_m1": 0, "0_30": 1, "31_90": 0, "91_180": 0, "181_365": 2, "366_plus": 0,
                            "date_null": 4}, "rt_guar_d")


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


def test_c_code_by_age_and_by_charge():
    c = "C_OUTCOME"
    check(c, "rows_age_lt60", {"T1": 1, "T2": 1}, "tx_tran")
    check(c, "rows_age_60_69", {"T1": 2, "T3": 1}, "tx_tran")
    check(c, "rows_age_80_plus", {"T2": 1, "T3": 1}, "tx_tran")
    check(c, "rows_age_null", {"T1": 1}, "tx_tran")
    absent(c, "T2", "tx_tran", "rows_age_70_79")
    check(c, "rows_surr_gt_0", {"T1": 1, "T2": 2}, "tx_tran")
    check(c, "rows_surr_eq_0", {"T1": 2, "T3": 2}, "tx_tran")
    check(c, "rows_surr_null", {"T1": 1}, "tx_tran")


def test_c_only_the_top_30_values_get_their_own_row():
    """36 code values: the top 30 come back by name, the rest as 'other' (checked on a bigger fake table)."""
    import duckdb

    sql = open(SQL_FILE, encoding="utf-8").read()
    with tempfile.TemporaryDirectory() as d:
        names = os.path.join(d, "names.csv")
        with open(names, "w", newline="") as f:
            w = csv.writer(f)
            w.writerow(["token", "real"])
            w.writerows(FAKE.items())
        sql, err = run_sql.fill(sql, names)
    assert err is None, err
    sql = re.sub(r"DATEADD\(\s*'day'\s*,", "ADD_DAYS(", sql)
    duck = duckdb.connect()
    M.shim(duck)
    duck.execute("CREATE MACRO ADD_DAYS(n, d) AS CAST(d + to_days(CAST(n AS INTEGER)) AS DATE)")
    build(duck)
    for i in range(33):  # 33 more termination rows of master key Q02, each with its own code, 2020-ish dates
        duck.execute("INSERT INTO FDB_A.FSCH_A.T_TXN (tx_key, tx_kind, tx_eff, tx_rate_eff, tx_item, tx_tran) "
                     "VALUES (?, 'K_TRM', 20190401, 0, 50, ?)", [k(2), f"V{i:02d}"])
    stmts = M.split(sql)
    for s in stmts[:-1]:
        duck.execute(s)
    rows = duck.execute(stmts[-1]).fetchall()
    codes = {r[1] for r in rows if r[0] == "C_OUTCOME" and r[2] == "tx_tran"}
    assert "other" in codes
    named = {c for c in codes if c != "other"}
    assert len(named) == 30, len(named)
    n_other = sum(int(r[4]) for r in rows if r[0] == "C_OUTCOME" and r[1] == "other" and r[2] == "tx_tran"
                  and re.match(r"rows_(le_m31|m30_m1|0_30|31_90|91_180|181_365|366_plus|date_null)$", r[3]))
    assert n_other == 6, n_other  # codes: T1 x4, T2 x2, T3 x2, V00..V32 x1 each; ranks 31+ are V27..V32 (ties by value)


def test_d_partial_withdrawals():
    d = "D_PARTIAL_WD"
    check(d, "unit_count", {"in_force_at_release": 13, "units_with_txn": 7})
    check(d, "unit_count", {"units_with_withdrawal": 5}, "tx_wdl")
    check(d, "row_count", {"K_WDL": 5, "K_FEE": 3}, "tx_kind")
    check(d, "unit_count", {"K_WDL": 5, "K_FEE": 3}, "tx_kind")
    for grp, want in {"wd_none": (8, 3, 0), "wd_share_0_10": (1, 0, 0), "wd_share_10_50": (1, 0, 1),
                      "wd_share_50_90": (1, 0, 1), "wd_share_90_plus": (1, 1, 0), "wd_av_null_or_0": (1, 0, 0)}.items():
        for metric, n in zip(("unit_count", "terminated_0_90", "terminated_after_90"), want):
            check(d, metric, {grp: n})


def test_e_selection_and_issue_join_losses():
    e = "E_SELECTION"
    check(e, "unit_count", {"base_units": 17, "linked": 14, "deposit_below_minimum": 1, "no_date_window": 1,
                            "no_rate_rows_for_plan": 1})
    check(e, "unit_count", {"agree_nodep_equal": 0, "agree_nodep_equal_x100": 12, "agree_nodep_equal_div100": 1,
                            "agree_nodep_other": 2, "agree_nodep_null_rate": 0, "agree_nodep_no_link": 2})
    check(e, "unit_count", {"lost_issue_join_total": 2, "lost_no_txn_rows": 1, "lost_rows_none_issue_function": 1,
                            "lost_issue_rows_present": 0})
    check(e, "unit_count", {"issue_eff_date_unparsed": 1}, "tx_eff")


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
    check(g, "cell_count", {"cells": 9, "cells_rates_0": 4, "cells_rates_1": 3, "cells_rates_2": 1, "cells_rates_3plus": 1})
    check(g, "p50", {"units_per_cell": 1})
    check(g, "max", {"units_per_cell": 3})


def test_h_age_under_18():
    check("H_AGE", "unit_count", {"issue_age_lt_18": 1}, "m_age")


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
    assert new == {f"C{i:03d}" for i in range(75, 88)}, sorted(new)
    assert not (toks - set(FAKE)), toks - set(FAKE)
