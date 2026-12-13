"""
test_master_v2_checks.py -- `sql/05_master_v2_checks.sql` on made-up tables in DuckDB.

Same method as test_followups.py / test_master_build.py (real names swapped for fake ones, the file run statement by
statement, the last result checked against values worked by hand from the story table below; shims: TRY_TO_DATE,
DATEADD(YEAR / 'day'); USE statements dropped). One difference: the band-minimum amounts are NOT swapped for small ones
(M.VALUES minus its THEN patterns), so the deposit buckets (2k, 10k, 25k, 50k, 100k) can be reached below a real band
minimum. Run: `uv run --no-project --python <venv python> --with duckdb python tests/run_all.py`.

Keys W0000001 .. W0000025 (the V1 / V2 / V3 story, read from the tables below) and N0000001 .. N0000012 (V4 / V5).

What DuckDB cannot prove about the work database: that Snowflake resolves the same names and types (the key and
code columns are text, the amounts numbers); that FULL OUTER JOIN, QUALIFY, the VALUES(...) alias lists, NULLS LAST and
SUM over mixed signs behave the same on real volumes; that the build's as-of join to the monthly snapshots keeps a key
with no snapshot (the file takes that from 02's lag_null bucket, so it has no snapshot step); the real number of distinct
code pairs (the cross-tab cap of 200 is tested on made-up data only); the real hold-period and band values; the role's
right to read the v2 table and to create the temporary tables.
"""
from __future__ import annotations

import os
import re
import sys
from datetime import date, timedelta

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.join(ROOT, "tools"))
sys.path.insert(0, os.path.join(ROOT, "tests"))
import test_master_checks as M  # noqa: E402
import test_followups as F  # noqa: E402  (module import: its test_* functions are not re-run from here)
import test_master_build as B  # noqa: E402

SQL_FILE = os.path.join(ROOT, "sql", "05_master_v2_checks.sql")
SQL_02 = os.path.join(ROOT, "sql", "02_master_checks.sql")
SQL_10 = os.path.join(ROOT, "sql", "10_master_build.sql")
D = date
FAKE = B.FAKE
VALUES5 = [(p, r) for p, r in M.VALUES if not p.startswith("THEN")]  # the band-code letters and the filters, not the amounts
fk = lambda real: FAKE[real]  # a real column name's made-up one (COLUMN_NAME comes back made up)


def to_fake5(sql):
    sql = re.sub(r"SSDB_PROD\.LR_STRATEGY\.(tmp\w*)", r"\1", sql)
    for pat, rep in VALUES5:
        sql = re.sub(pat, rep, sql)
    names = "|".join(re.escape(n) for n in sorted(FAKE, key=len, reverse=True))
    return re.sub(rf"(?<!\w)(?:{names})(?!\w)", lambda m: FAKE[m.group(0)], sql)


def W(i):
    return f"W{i:07d}"


def N(i):
    return f"N{i:07d}"


def ymd(d):
    return d.year * 10000 + d.month * 100 + d.day


ISSUE = D(2019, 6, 1)
# ---- the story: key id -> (plan, issue date, rate date (0 = the issue date), issue deposit) --------------------------------
STORY = {
    1: ("PA", 20190601, 0, 30000),  # below the first build's U minimum (50,000): linked under v2, only in the v2 table
    2: ("PA", 20190601, 0, 60000),  # in both tables (twice in the v1 table, twice in the population)
    3: ("PA", 20190601, 0, 70000),  # in both tables
    4: ("PA", 20250830, 0, 80000),  # OOS 2026-08-30: past the v2 cut (2026-08-26), not the v1 cut -> only v1
    5: ("PA", 20190601, 0, 90000),  # only v1, every step passes under v2
    6: ("PA", 20190601, 0, 95000),  # only v2, every step passes under v1
    7: ("PK", 20190601, 0, 99000),  # only v1; the product has no hold period
    8: None,  # in the population, no issue transaction: only v1
    9: ("PF", 20190601, 0, 1000),  # no rate rows for the plan: only v1
    10: ("PG", 20190601, 0, 1000),  # rate rows, none holds the date: only v1
    11: ("PH", 20190601, 0, None),  # window, no deposit: only v1
    12: ("PB", 20190601, 0, 50000),  # only O / E rows: below every minimum; only v1
    13: "no_pop",  # only in the v2 table, not in the population
    14: ("PJ", 20190601, 0, 5000),  # only follow-on rows: no rate rows (neither table)
    15: ("PB", 20190601, 0, 0),  # + 150,000 at day 30
    16: ("PB", 20190601, 0, 1500),  # + 500,000 at day 91 (outside)
    17: ("PB", 20190601, 0, 5000),  # + 50,000 at day 90 (inside, inclusive)
    18: ("PB", 20190640, 20190601, 15000),  # issue date does not parse, rate date does: no 90-day total
    19: ("PB", 20190601, 0, 30000),  # - 10,000 at day 9
    20: ("PB", 20190601, 0, 70000),  # + 40,000 at day 10
    21: ("PC", 20190601, 0, 120000),  # only an E row
    22: ("PD", 20190601, 0, -5),  # U and O rows: below U's zero minimum
    23: ("PE", 20190601, 0, -1),  # E row and another code
    24: ("PI", 20190601, 0, 50000),  # an E row inside the window, a U row outside it
    25: ("PA", 20250915, 0, 90000),  # OOS 2026-09-15: past both cuts; only v2
}
IN_V1 = [2, 3, 4, 5, 7, 8, 9, 10, 11, 12]
IN_V2 = [1, 2, 3, 6, 13, 25]
EXTRA_TX = [  # (key, kind, effective date, item, deposit)
    (2, "K_DEP", 20190701, 2, 1000.0),
    (5, "K_WDL", 20190611, 2, -500.0),
    (15, "K_DEP", 20190701, 2, 150000.0),
    (16, "K_DEP", ymd(ISSUE + timedelta(days=91)), 2, 500000.0),
    (17, "K_DEP", ymd(ISSUE + timedelta(days=90)), 2, 50000.0),
    (19, "K_WDL", 20190610, 2, -10000.0),
    (20, "K_DEP", 20190611, 2, 40000.0),
]
PLANS = ["PA", "PB", "PC", "PD", "PE", "PF", "PG", "PH", "PI", "PJ", "PK"]
#       eff, end, plan, code (B2 = U, B3 = O, B4 = E, FO = follow-on), item
R_ALL = (20170101, 20991231)
R_OLD = (20100101, 20101231)
RATE = [
    (*R_ALL, "PA", "B2", 1),
    (*R_ALL, "PB", "B3", 2), (*R_ALL, "PB", "B4", 3), (*R_ALL, "PB", "FO", 13),
    (*R_ALL, "PC", "B4", 4),
    (*R_ALL, "PD", "B2", 5), (*R_ALL, "PD", "B3", 6),
    (*R_ALL, "PE", "B4", 7), (*R_ALL, "PE", "ZZ", 8),
    (*R_OLD, "PG", "B2", 9),
    (*R_ALL, "PH", "B2", 10),
    (*R_ALL, "PI", "B4", 11), (*R_OLD, "PI", "B2", 12),
    (*R_ALL, "PJ", "FO", 14),
    (*R_ALL, "PK", "B2", 15),
]
V2_COLS = [("key_a", "VARCHAR"), ("m_release", "DATE"), ("m_band", "VARCHAR"), ("m_rate0", "DOUBLE"), ("m_rate1", "DOUBLE"),
           ("m_rate_fh", "DOUBLE"), ("m_dep", "DOUBLE"), ("m_hop_used", "INTEGER"), ("m_noflag", "INTEGER"), ("m_feed", "DATE"),
           ("m_t_date", "DATE"), ("m_t_tran", "VARCHAR"), ("m_t_dist", "VARCHAR"), ("m_inforce", "INTEGER")]
V1_COLS = [("key_a", "VARCHAR"), ("m_release", "DATE"), ("m_band", "VARCHAR"), ("m_rate0", "DOUBLE"), ("m_rate1", "DOUBLE"), ("m_dep", "DOUBLE")]
FEED = D(2026, 11, 24)


def v2row(key, release=D(2020, 6, 1), band="B2", r0=5.0, r1=4.0, fh=4.0, dep=1000.0, hop=1, noflag=0, inforce=1, tdate=None, tran=None, dist=None):
    return (key, release, band, r0, r1, fh, dep, hop, noflag, FEED, tdate, tran, dist, inforce)


V1_STORY = [  # W2 twice (the lower renewal rate is the one kept)
    (W(2), D(2020, 6, 1), "B2", 5.0, 5.0, 60000.0), (W(2), D(2020, 6, 1), "B2", 5.0, 4.0, 60000.0),
    (W(3), D(2020, 6, 1), "B2", None, None, None),
] + [(W(i), D(2020, 6, 1), "B2", 5.0, 4.0, 1000.0) for i in IN_V1 if i not in (2, 3)]
V2_STORY = [
    v2row(W(1)), v2row(W(2), fh=3.0, dep=60000.0), v2row(W(3), release=D(2020, 6, 2), band=None, r0=None, r1=4.5, fh=None, dep=70000.0),
    v2row(W(6)), v2row(W(13)), v2row(W(25)),
]


def build(duck, v1_rows, v2_rows, extra_txn=()):
    for db in ("FDB_A", "FDB_B", "FDB_C"):
        duck.execute(f"ATTACH ':memory:' AS {db}")
        duck.execute(f"CREATE SCHEMA {db}.FSCH_{db[-1]}")

    def make(table, cols, rows):
        duck.execute(f"CREATE TABLE {table} ({', '.join(f'{c} {t}' for c, t in cols)})")
        for r in rows:
            duck.execute(f"INSERT INTO {table} VALUES ({', '.join('?' * len(cols))})", list(r))

    S = "VARCHAR"
    in_pop = [i for i, v in STORY.items() if v != "no_pop"]
    pop = [(W(i), "PC1", "PL1", "SRC", "WOK", D(2017, 6, 1)) for i in in_pop] + [(W(2), "PC1", "PL1", "SRC", "WOK", D(2017, 6, 1))]
    make("FDB_B.FSCH_B.T_POP_A", [("key_a", S), ("pcd", S), ("plcd", S), ("src", S), ("writer", S), ("pissue", "DATE")], pop)
    make("FDB_B.FSCH_B.T_POP_B", [("pcd", S), ("plcd", S), ("line", S), ("pdesc", S), ("pshort", S)], [("PC1", "PL1", "FX", "PLAIN", "SH1")])
    txn = [F.tx(W(i), "K_ISS", e, 1, 0.05, dp, re_) for i, v in STORY.items() if isinstance(v, tuple) for _, e, re_, dp in [v]]
    txn += [F.tx(W(i), k, e, it, dep=dp) for i, k, e, it, dp in EXTRA_TX]
    txn.append(F.tx("Z0000001", "K_TRM", ymd(FEED), 1))  # the feed end: a unit outside the population
    txn += list(extra_txn)
    make("FDB_A.FSCH_A.T_TXN", F.TXCOLS, txn)
    make("FDB_A.FSCH_A.T_DET", [("dt_key", S), ("dt_co", S), ("dt_plan", S)],
         [(W(i), "CO1", v[0]) for i, v in STORY.items() if isinstance(v, tuple)])
    make("FDB_A.FSCH_A.T_PLAN", [("pl_co", S), ("pl_plan", S)] + [(f"pl_c{i}", "INTEGER") for i in range(1, 18)],
         [("CO1", p, *([9] * 17 if p == "PK" else [5] + [0] * 16)) for p in PLANS])  # hold 1 year; PK has none
    make("FDB_A.FSCH_A.T_RATE", [("rt_eff", "BIGINT"), ("rt_end", "BIGINT"), ("rt_co", S), ("rt_code", S), ("rt_pcode", S), ("rt_item", "INTEGER")],
         [(e, n, "CO1", p, c, it) for e, n, p, c, it in RATE])
    make("FDB_C.FSCH_C.T_MASTER", V1_COLS, v1_rows)
    make("FDB_C.FSCH_C.T_V2", V2_COLS, v2_rows)


def prepare(text, min_n=None):
    if min_n is not None:
        assert text.count("10 AS MIN_N") == 1
        text = text.replace("10 AS MIN_N", f"{min_n} AS MIN_N")
    sql = to_fake5(text)
    sql = re.sub(r"DATEADD\(\s*YEAR\s*,", "ADD_YEARS(", sql)  # shim
    sql = re.sub(r"DATEADD\(\s*'day'\s*,", "ADD_DAYS(", sql)  # shim
    return [s for s in M.split(sql) if not s.upper().startswith("USE ")]  # shim: USE dropped


def connect():
    import duckdb

    duck = duckdb.connect()
    M.shim(duck)
    duck.execute("CREATE MACRO ADD_DAYS(n, d) AS CAST(d + to_days(CAST(n AS INTEGER)) AS DATE)")
    return duck


def run(v1_rows=None, v2_rows=None, extra_txn=(), min_n=None, text=None, hook=None):
    """(names, types, rows) of the file's last statement; the made-up tables hold the story plus what the arguments add
    (hook(duck) runs after the tables are built)."""
    duck = connect()
    build(duck, V1_STORY if v1_rows is None else v1_rows, V2_STORY if v2_rows is None else v2_rows, extra_txn)
    if hook:
        hook(duck)
    stmts = prepare(text or open(SQL_FILE, encoding="utf-8").read(), min_n)
    for s in stmts[:-1]:
        duck.execute(s)
    cur = duck.execute(stmts[-1])
    return [c[0] for c in cur.description], [c[1] for c in cur.description], [(r[0], r[1], r[2] or "", *r[3:]) for r in cur.fetchall()]


_CACHE = {}


def story():
    if "s" not in _CACHE:
        _CACHE["s"] = run()
    return _CACHE["s"]


def get_in(rows, section, item, col, metric):
    got = [r for r in rows if r[:4] == (section, item, col, metric)]
    assert len(got) == 1, f"{(section, item, col, metric)}: {len(got)} rows"
    return got[0][4]


def get(section, item, col, metric):
    return get_in(story()[2], section, item, col, metric)


def metrics(rows, section, item, col, prefix):
    """{label: int} of the rows <prefix><label> under (section, item, col)."""
    return {r[3][len(prefix):]: int(r[4]) for r in rows if r[:3] == (section, item, col) and r[3].startswith(prefix)}


def story_metrics(section, item, col, prefix):
    return metrics(story()[2], section, item, col, prefix)


# ---- result shape ---------------------------------------------------------------------------------------------------------
def test_the_result_is_five_text_columns_ordered_by_section_with_no_sort_key():
    names, types, rows = story()
    assert names == ["SECTION", "ITEM", "COLUMN_NAME", "METRIC", "VALUE"], names
    assert all("VARCHAR" in str(t) for t in types), types
    assert [r[0] for r in rows] == sorted(r[0] for r in rows), "ordered by section"
    assert {r[0] for r in rows} == {"V1_RECONCILE", "V2_SELECTION", "V3_FAILING_DEPOSIT", "V4_V2_FIELDS", "V5_TERMINATION_RATE"}
    assert len({r[:4] for r in rows}) == len(rows), "no two rows with the same (section, item, column, metric)"
    assert len(rows) < 500, len(rows)


def test_the_key_values_never_come_back():
    cells = {c for r in story()[2] for c in r}
    keys = {W(i) for i in STORY} | {N(i) for i in range(1, 13)} | {"Z0000001"}
    assert not (cells & keys), cells & keys


# ---- V1 -----------------------------------------------------------------------------------------------------------------
def test_v1_table_sizes_and_key_overlap():
    v1, v2 = "V1_RECONCILE", "V1_RECONCILE"
    assert get(v1, "v1_table", "", "row_count") == "11" and get(v1, "v1_table", fk("POLICY_NUM"), "distinct_count") == "10"
    assert get(v2, "v2_table", "", "row_count") == "6" and get(v2, "v2_table", fk("POLICY_NUM"), "distinct_count") == "6"
    assert [get(v1, i, "", "unit_count") for i in ("in_both", "only_v1", "only_v2")] == ["2", "8", "4"]
    assert len(IN_V1) == 10 and len(IN_V2) == 6, "story lists agree"


def test_v1_only_v1_keys_are_split_by_the_first_step_they_fail_under_the_v2_rules():
    got = story_metrics("V1_RECONCILE", "only_v1", "", "unit_count_")
    want = dict.fromkeys(["not_in_population", "no_issue_txn", "no_details", "no_product", "no_rate_rows_for_plan", "no_date_window",
                          "deposit_missing", "deposit_below_minimum", "hold_period_missing", "oos_after_cut", "passes_recompute"], 0)
    want.update(no_issue_txn=1, no_rate_rows_for_plan=1, no_date_window=1, deposit_missing=1, deposit_below_minimum=1,
                hold_period_missing=1, oos_after_cut=1, passes_recompute=1)
    assert got == want and sum(got.values()) == 8, got


def test_v1_only_v2_keys_are_split_under_the_v1_rules():
    got = story_metrics("V1_RECONCILE", "only_v2", "", "unit_count_")
    want = dict.fromkeys(["not_in_population", "no_issue_txn", "no_details", "no_product", "no_rate_rows_for_plan", "no_date_window",
                          "deposit_missing", "deposit_below_minimum", "hold_period_missing", "oos_after_cut", "passes_recompute"], 0)
    want.update(deposit_below_minimum=1, passes_recompute=1, not_in_population=1, oos_after_cut=1)  # W1, W6, W13, W25
    assert got == want and sum(got.values()) == 4, got


def test_v1_fields_of_keys_in_both_tables_are_compared_with_a_and_b_null_sides():
    def f(real):
        return story_metrics("V1_RECONCILE", "in_both", fk(real), "unit_count_")

    z = dict.fromkeys(["equal", "different", "both_null", "a_null_only", "b_null_only"], 0)
    assert f("POLICY_OUT_OF_SURRENDER_DATE") == {**z, "equal": 1, "different": 1}
    assert f("PREMIUM_BAND_CD") == {**z, "equal": 1, "b_null_only": 1}
    assert f("POLICY_INITIAL_CREDITING_RATE") == {**z, "equal": 1, "both_null": 1}
    assert f("POLICY_INITIAL_PREMIUM_AMT") == {**z, "equal": 1, "a_null_only": 1}
    assert f("POLICY_RENEWAL_CREDITING_RATE") == {**z, "equal": 1, "a_null_only": 1}  # W2: the lower of its two v1 rows (4.0) is the one read
    assert f("POLICY_RENEWAL_CREDITING_RATE_FIRST_HOP") == {**z, "different": 1, "both_null": 1}


def test_v1_a_key_on_two_rows_of_the_v1_table_counts_once():
    assert get("V1_RECONCILE", "in_both", "", "unit_count") == "2" and get("V1_RECONCILE", "v1_table", "", "row_count") == "11"


# ---- V2 -----------------------------------------------------------------------------------------------------------------
def test_v2_steps_units_and_rows():
    units = {"1_population": 24, "2_issue_txn": 23, "3_details": 23, "4_product": 23, "5_rate_match": 8, "6_hold_period": 7, "7_oos_cut": 5}
    rows = {"1_population": 25, "2_issue_txn": 24, "3_details": 24, "4_product": 24, "5_rate_match": 9, "6_hold_period": 8, "7_oos_cut": 6}  # W2 is in the population twice
    for step, n in units.items():
        assert get("V2_SELECTION", step, "", "unit_count") == str(n), step
        assert get("V2_SELECTION", step, "", "row_count") == str(rows[step]), step
    assert get("V2_SELECTION", "v2_table", "", "row_count") == "6"
    assert get("V2_SELECTION", "v2_table", fk("POLICY_NUM"), "distinct_count") == "6"


def test_v2_rate_join_failures_by_first_failing_predicate_in_build_order():
    v2 = story_metrics("V2_SELECTION", "linked", "", "unit_count_")
    out = {}
    for item in ("linked", "no_rate_rows_for_plan", "no_date_window", "deposit_below_minimum", "deposit_missing"):
        out[item] = story_metrics("V2_SELECTION", item, "", "unit_count_")
    assert v2 == {"v2_minimums": 8, "v1_minimums": 7}
    assert {k: v["v2_minimums"] for k, v in out.items()} == {"linked": 8, "no_rate_rows_for_plan": 2, "no_date_window": 1, "deposit_below_minimum": 11, "deposit_missing": 1}
    assert {k: v["v1_minimums"] for k, v in out.items()} == {"linked": 7, "no_rate_rows_for_plan": 2, "no_date_window": 1, "deposit_below_minimum": 12, "deposit_missing": 1}
    base = story_metrics("V2_SELECTION", "base_units", "", "unit_count_")
    assert base == {"v2_minimums": 23, "v1_minimums": 23}
    # W1 (30,000) moves from below the minimum to linked: the only difference between the two rule sets
    assert sum(v["v2_minimums"] for v in out.values()) == sum(v["v1_minimums"] for v in out.values()) == 23


def test_v2_split_order_a_row_that_gets_further_wins_and_follow_on_rows_do_not_count():
    def hook(duck):
        # W26: plan PB (O and E rows in the window, below both) plus a U row outside the window: below the minimum, not "no date window"
        # W27: plan PM, a U row outside the window and a follow-on row inside it: no date window (the follow-on row is not an attempt)
        duck.execute("INSERT INTO FDB_A.FSCH_A.T_RATE VALUES (20100101, 20101231, 'CO1', 'PB', 'B2', 99)")
        duck.execute("INSERT INTO FDB_A.FSCH_A.T_RATE VALUES (20100101, 20101231, 'CO1', 'PM', 'B2', 98)")
        duck.execute("INSERT INTO FDB_A.FSCH_A.T_RATE VALUES (20170101, 20991231, 'CO1', 'PM', 'FO', 97)")
        duck.execute("INSERT INTO FDB_A.FSCH_A.T_PLAN VALUES ('CO1', 'PM', 5, 0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0)")
        for i, plan in ((26, "PB"), (27, "PM")):
            duck.execute("INSERT INTO FDB_B.FSCH_B.T_POP_A VALUES (?, 'PC1', 'PL1', 'SRC', 'WOK', '2017-06-01')", [W(i)])
            duck.execute("INSERT INTO FDB_A.FSCH_A.T_DET VALUES (?, 'CO1', ?)", [W(i), plan])
            duck.execute("INSERT INTO FDB_A.FSCH_A.T_TXN VALUES (?, 'K_ISS', 20190601, 20190601, 0.05, 40000, 1, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, 20190601, NULL)", [W(i)])

    rows = run(hook=hook)[2]
    u = "unit_count_v2_minimums"
    assert get_in(rows, "V2_SELECTION", "deposit_below_minimum", "", u) == "12", "11 + W26: the window that holds the date decides"
    assert get_in(rows, "V2_SELECTION", "no_date_window", "", u) == "2", "W10 + W27"
    assert get_in(rows, "V2_SELECTION", "no_rate_rows_for_plan", "", u) == "2"
    assert get_in(rows, "V2_SELECTION", "base_units", "", u) == "25"


def add_unit(duck, key, plan, eff, dep):
    duck.execute("INSERT INTO FDB_B.FSCH_B.T_POP_A VALUES (?, 'PC1', 'PL1', 'SRC', 'WOK', '2017-06-01')", [key])
    duck.execute("INSERT INTO FDB_A.FSCH_A.T_DET VALUES (?, 'CO1', ?)", [key, plan])
    duck.execute("INSERT INTO FDB_A.FSCH_A.T_TXN VALUES (?, 'K_ISS', ?, 0, 0.05, ?, 1, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, 20190601, NULL)", [key, eff, dep])


def test_v2_boundaries_the_cut_date_and_the_band_minimum_are_inclusive():
    def hook(duck):
        add_unit(duck, W(28), "PA", 20250826, 1000.0)  # OOS 2026-08-26 = the v2 cut: kept
        add_unit(duck, W(29), "PB", 20190601, 100000.0)  # exactly the O minimum: linked
        add_unit(duck, W(30), "PB", 20190601, 99999.99)  # one cent below it: not linked
        add_unit(duck, W(31), "PA", 20250901, 60000.0)  # OOS 2026-09-01 = the v1 cut: not after it

    rows = run(hook=hook, v2_rows=V2_STORY + [v2row(W(31))])[2]
    assert get_in(rows, "V2_SELECTION", "7_oos_cut", "", "unit_count") == "7", "5 + W28 + W29"
    assert get_in(rows, "V2_SELECTION", "linked", "", "unit_count_v2_minimums") == "11", "8 + W28, W29, W31"
    assert get_in(rows, "V2_SELECTION", "deposit_below_minimum", "", "unit_count_v2_minimums") == "12", "11 + W30"
    got = metrics(rows, "V1_RECONCILE", "only_v2", "", "unit_count_")
    assert got["passes_recompute"] == 2 and got["oos_after_cut"] == 1, got  # W6 and W31; W25


# ---- V3 -----------------------------------------------------------------------------------------------------------------
FAILING = [12] + list(range(15, 25))
LABELS = ["lt_0", "eq_0", "0_2k", "2k_10k", "10k_25k", "25k_50k", "50k_100k", "100k_plus", "null"]


def test_v3_issue_deposit_buckets():
    got = story_metrics("V3_FAILING_DEPOSIT", "issue_deposit", fk("DSHIR_PRN_DEPOSIT"), "unit_count_")
    assert got == {"lt_0": 2, "eq_0": 1, "0_2k": 1, "2k_10k": 1, "10k_25k": 1, "25k_50k": 1, "50k_100k": 3, "100k_plus": 1, "null": 0}, got
    assert get("V3_FAILING_DEPOSIT", "failing_units", "", "unit_count") == "11" == str(len(FAILING))


def test_v3_ninety_day_total_buckets_and_comparison_with_the_issue_deposit():
    tot = story_metrics("V3_FAILING_DEPOSIT", "total_90_day", fk("DSHIR_PRN_DEPOSIT"), "unit_count_")
    assert tot == {"lt_0": 2, "eq_0": 0, "0_2k": 1, "2k_10k": 0, "10k_25k": 1, "25k_50k": 0, "50k_100k": 3, "100k_plus": 3, "null": 1}, tot
    cmp_ = story_metrics("V3_FAILING_DEPOSIT", "deposit_vs_total_90_day", fk("DSHIR_PRN_DEPOSIT"), "unit_count_")
    # greater: W15 (day 30), W17 (day 90, inclusive), W20; smaller: W19; null: W18 (issue date does not parse); W16's day-91 row is out
    assert cmp_ == {"equal": 6, "total_greater": 3, "total_smaller": 1, "total_null": 1}, cmp_


def test_v3_clearing_the_lowest_band_minimum_on_the_ninety_day_total():
    clr = story_metrics("V3_FAILING_DEPOSIT", "total_90_day_vs_lowest_band_minimum", fk("DSPER_PROJ_CODE"), "unit_count_")
    assert clr == {"clears": 2, "below": 8, "total_null": 1}, clr  # W15 (150,000) and W20 (110,000) clear 100,000
    low = story_metrics("V3_FAILING_DEPOSIT", "lowest_band_minimum", fk("DSPER_PROJ_CODE"), "unit_count_")
    assert low == {"0": 2, "100000": 7, "250000": 2}, low  # U / other code rows give 0; O gives 100,000; an E-only window 250,000


def test_v3_band_codes_in_the_window_class_and_signature():
    cls = story_metrics("V3_FAILING_DEPOSIT", "band_codes_in_window", fk("DSPER_PROJ_CODE"), "unit_count_")
    assert cls == {"only_O_E": 9, "has_U": 1, "has_other": 1}, cls
    sig = story_metrics("V3_FAILING_DEPOSIT", "band_codes_signature", fk("DSPER_PROJ_CODE"), "unit_count_")
    assert sig == {"EO": 7, "E": 2, "OU": 1, "Ex": 1}, sig  # the follow-on row of W12..W20's plan and the window-miss U row of W24 are not counted


def test_v3_linked_baseline_for_comparison():
    assert get("V3_FAILING_DEPOSIT", "linked_baseline_units", "", "unit_count") == "8"
    cmp_ = story_metrics("V3_FAILING_DEPOSIT", "linked_baseline_deposit_vs_total_90_day", fk("DSHIR_PRN_DEPOSIT"), "unit_count_")
    assert cmp_ == {"equal": 6, "total_greater": 1, "total_smaller": 1, "total_null": 0}, cmp_  # W2 +1,000 at day 30; W5 -500


def test_v3_any_function_counts_not_only_the_issue_function():
    """W15's 150,000 comes from a deposit-function row, W19's -10,000 from a withdrawal-function row: both kinds of row feed the total."""
    cmp_ = story_metrics("V3_FAILING_DEPOSIT", "deposit_vs_total_90_day", fk("DSHIR_PRN_DEPOSIT"), "unit_count_")
    assert cmp_["total_greater"] == 3 and cmp_["total_smaller"] == 1


# ---- V4 / V5: their own v2 table -----------------------------------------------------------------------------------------
OOS = D(2020, 6, 1)
# (key idx, v2 row, termination rows [(date, item, tran, dist, rate)])
V45 = [
    (1, v2row(N(1), r1=4.0, fh=3.0, hop=3, tdate=D(2020, 6, 20), tran="S", dist="7"), [(20200620, 1, "S", "7", 0.04)]),
    (2, v2row(N(2), hop=1, tdate=D(2020, 8, 1), tran="R", dist="6"),
     [(20200501, 1, "S", "7", 0.04), (20200801, 1, "R", "6", 0.045), (20201201, 1, "S", "7", 0.04)]),  # one before OOS and one after the pick: ignored
    (3, v2row(N(3), r1=None, fh=3.0, hop=2, tdate=D(2020, 10, 1), tran="R", dist="6"), [(20201001, 1, "R", "6", 0.04)]),
    (4, v2row(N(4), r1=5.0, fh=None, hop=None, noflag=1, inforce=None, tdate=D(2021, 3, 1), tran="D", dist="4"), [(20210301, 1, "D", "4", None)]),
    (5, v2row(N(5), release=D(2019, 3, 1), r1=None, fh=None, hop=None, noflag=1, inforce=0), [(20190101, 1, "S", "7", 0.04)]),  # no termination on or after OOS
    (6, v2row(N(6), tdate=D(2022, 1, 1), tran="S", dist="7"), [(20220101, 1, "S", "7", 0.04)]),
    (7, v2row(N(7), tdate=D(2020, 6, 1), tran="R", dist="6"), [(20200601, 2, "X", "9", 0.09), (20200601, 1, "R", "6", 0.04)]),  # same date: the lower item
    (8, v2row(N(8), tdate=D(2020, 6, 10), tran="S", dist="7"), [(20200612, 1, "S", "7", 0.04)]),  # the table's date differs from the row's
    (9, v2row(N(9), hop=2, tdate=D(2020, 7, 1), tran="S", dist=None), [(20200701, 1, "S", None, 0.04)]),  # 30 days
    (10, v2row(N(10), tdate=D(2020, 7, 2), tran="S", dist="7"), [(20200702, 1, "S", "7", 0.04)]),  # 31 days
    (11, v2row(N(11), tdate=D(2021, 6, 1), tran="S", dist="7"), [(20210601, 1, "S", "7", 0.04)]),  # 365 days
    (12, v2row(N(12), tdate=D(2021, 6, 2), tran="S", dist="7"), [(20210602, 1, "S", "7", 0.04)]),  # 366 days
]


def run45(min_n=None):
    key = ("v45", min_n)
    if key not in _CACHE:
        txn = [F.tx(N(i), "K_TRM", e, it, rate, tran=t, dist=d) for i, _, rows in V45 for e, it, t, d, rate in rows]
        _CACHE[key] = run(v1_rows=[], v2_rows=[r for _, r, _ in V45], extra_txn=txn, min_n=min_n)[2]
    return _CACHE[key]


def test_day_arithmetic_of_the_made_up_dates():
    assert [(d - OOS).days for d in (D(2020, 6, 20), D(2020, 7, 1), D(2020, 7, 2), D(2020, 8, 1), D(2020, 10, 1), D(2021, 3, 1), D(2021, 6, 1), D(2021, 6, 2))] \
        == [19, 30, 31, 61, 122, 273, 365, 366]


def test_v4_flag_hop_rate_and_in_force_counts():
    rows = run45()
    v = "V4_V2_FIELDS"
    assert metrics(rows, v, "master_v2", fk("RENEWAL_NO_OOS_ROW_FLAG"), "row_count_") == {"1": 2, "0": 10, "null": 0}
    assert metrics(rows, v, "master_v2", fk("RENEWAL_HOP_USED"), "row_count_") == {"1": 7, "2": 2, "3": 1, **{str(h): 0 for h in range(4, 11)}, "null": 2}
    assert metrics(rows, v, "master_v2", fk("POLICY_RENEWAL_CREDITING_RATE_FIRST_HOP") + "|" + fk("POLICY_RENEWAL_CREDITING_RATE"), "row_count_") \
        == {"equal": 8, "different": 1, "both_null": 1, "a_null_only": 1, "b_null_only": 1}
    assert metrics(rows, v, "master_v2", fk("IN_FORCE_AT_OOS"), "row_count_") == {"1": 10, "0": 1, "null": 1}


def test_v4_feed_date_is_one_value_and_oos_extremes_need_min_n_rows():
    rows = run45()
    v, f = "V4_V2_FIELDS", fk("TRANSACTION_FEED_DATE")
    assert get_in(rows, v, "master_v2", f, "distinct_count") == "1"
    assert get_in(rows, v, "master_v2", f, "min_date") == get_in(rows, v, "master_v2", f, "max_date") == "2026-11-24"
    o = fk("POLICY_OUT_OF_SURRENDER_DATE")
    assert get_in(rows, v, "master_v2", o, "min_date") == "2019-03-01" and get_in(rows, v, "master_v2", o, "max_date") == "2020-06-01"  # 12 rows >= 10
    only = lambda rs: [r for r in rs if r[0] == v and r[2] == o]
    assert not only(story()[2]), "the story's v2 table has 6 rows, fewer than MIN_N: no extremes"
    assert only(run45(min_n=13)) == [], "MIN_N is the threshold, inclusive: 12 < 13"
    assert len(only(run45(min_n=12))) == 2


def test_v4_termination_code_cross_tab():
    rows = run45()
    pair = f"{fk('FIRST_TERMINATION_ON_OR_AFTER_OOS_TRAN_CODE')}|{fk('FIRST_TERMINATION_ON_OR_AFTER_OOS_DIST_CODE')}"
    got = {r[1]: int(r[4]) for r in rows if r[0] == "V4_V2_FIELDS" and r[2] == pair}
    assert got == {"S|7": 6, "R|6": 3, "D|4": 1, "(null)|(null)": 1, "S|(null)": 1}, got
    assert sum(got.values()) == len(V45), "every row of the table is in the cross-tab"


def test_v4_cross_tab_is_capped_at_200_pairs_and_the_rest_is_other():
    many = [v2row(f"M{i:07d}", tran=f"T{i // 20}", dist=f"D{i % 20}", tdate=D(2020, 7, 1)) for i in range(230)]  # 230 distinct pairs
    rows = run(v1_rows=[], v2_rows=many)[2]
    pair = f"{fk('FIRST_TERMINATION_ON_OR_AFTER_OOS_TRAN_CODE')}|{fk('FIRST_TERMINATION_ON_OR_AFTER_OOS_DIST_CODE')}"
    got = {r[1]: int(r[4]) for r in rows if r[0] == "V4_V2_FIELDS" and r[2] == pair}
    assert len(got) == 201 and got["other"] == 30 and sum(got.values()) == 230, (len(got), got.get("other"))


def test_v5_the_pick_is_recomputed_and_compared_with_the_table():
    rows = run45()
    got = metrics(rows, "V5_TERMINATION_RATE", "termination_pick", fk("FIRST_TERMINATION_ON_OR_AFTER_OOS_DATE"), "row_count_")
    assert got == {"date_equal": 10, "date_differs": 1, "no_termination_both": 1}, got


def test_v5_termination_rate_against_the_chosen_renewal_rate_by_timing():
    rows = run45()
    col = f"{fk('DSHIR_INT_RATE')}*100|{fk('POLICY_RENEWAL_CREDITING_RATE')}"
    want = {"0_30": (4, 0, 0), "31_90": (1, 1, 0), "91_180": (0, 0, 1), "181_365": (1, 0, 1), "366_plus": (2, 0, 0)}
    for bkt, (e, o, n) in want.items():
        assert metrics(rows, "V5_TERMINATION_RATE", bkt, col, "rows_") == {"equal": e, "other": o, "null": n}, bkt
    assert metrics(rows, "V5_TERMINATION_RATE", "all", col, "rows_") == {"equal": 8, "other": 1, "null": 2}
    # day 30 is in the first bucket, day 31 in the second, day 365 in the fourth, day 366 in the last (N9..N12 above)


# ---- the file itself ------------------------------------------------------------------------------------------------------
def test_the_file_only_reads_and_ends_in_one_query():
    body = F.body_of(SQL_FILE)
    stmts = M.split(body)
    for s in stmts:
        assert re.match(r"(USE (ROLE|WAREHOUSE|DATABASE|SCHEMA)\b|CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD\.LR_STRATEGY\.tmp5_\w+ AS|SELECT)\b", s), s[:80]
    assert not re.search(r"\b(INSERT|UPDATE|DELETE|DROP|ALTER|TRUNCATE|MERGE|GRANT)\b", body, re.I)
    assert stmts[-1].startswith("SELECT") and not any(s.startswith("SELECT") for s in stmts[:-1]), "one result"
    assert not F.run_sql.THEN.search(open(SQL_FILE, encoding="utf-8").read()), "run_sql would read a comment as --then"
    assert [s for s in stmts if s.startswith("USE ")] == [s for s in M.split(F.body_of(SQL_10)) if s.startswith("USE ")], "the same USE lines as 10"


def test_the_shared_steps_have_the_text_of_02_and_the_v2_rules_the_text_of_10():
    def named(path, prefix):
        return {re.match(rf"CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD\.LR_STRATEGY\.{prefix}_(\w+) AS", s).group(1):
                re.sub(r"\s+", " ", s).replace("tmp5_", "tmp_")
                for s in M.split(F.body_of(path)) if s.startswith("CREATE OR REPLACE TEMPORARY TABLE")}

    a, b = named(SQL_02, "tmp"), named(SQL_FILE, "tmp5")
    for t in ("pop", "details", "prodd", "oa3", "oa4"):
        assert a[t].replace("tmp5_", "tmp_") == b[t].replace("tmp5_", "tmp_") and t in b, t
    norm = lambda p: re.sub(r"\s+", " ", F.body_of(p))
    t05, t10, t02 = norm(SQL_FILE), norm(SQL_10), norm(SQL_02)
    v1_case = "CASE WHEN DSPER_PROJ_CODE = 'D' THEN 25000 WHEN DSPER_PROJ_CODE = 'U' THEN 50000 WHEN DSPER_PROJ_CODE = 'O' THEN 100000 WHEN DSPER_PROJ_CODE = 'E' THEN 250000 ELSE 0 END"
    v2_case = "CASE WHEN DSPER_PROJ_CODE = 'U' THEN 0 WHEN DSPER_PROJ_CODE = 'O' THEN 100000 WHEN DSPER_PROJ_CODE = 'E' THEN 250000 ELSE 0 END"
    assert v1_case in t02 and v1_case + " AS MIN_V1" in t05, "first build's minimums"
    assert v2_case + " AS MINIMUM_PREMIUM_AMT" in t10 and v2_case + " AS MIN_V2" in t05, "second build's minimums"
    order = "ORDER BY DSHIR_EFFECTIVE_DATE DESC, DSHIR_REC_ITEM DESC, DSHIR_INT_RATE DESC NULLS LAST, DSHIR_PRN_DEPOSIT DESC NULLS LAST, DSHIR_RATE_EFF_DATE DESC NULLS LAST"
    assert order in t10 and order in t05, "issue-row tie-break"
    feed = "MAX(TRY_TO_DATE(DSHIR_EFFECTIVE_DATE::VARCHAR, 'YYYYMMDD')) AS FEED_DATE , 90 AS HORIZON_DAYS"
    assert feed in t05 and feed in t10, "feed date and window"
    assert "<= DATEADD('day', -OA.HORIZON_DAYS, OA.TRANSACTION_FEED_DATE)" in t10 and "DATEADD('day', -P.HORIZON_DAYS, P.FEED_DATE) AS V2_CUT" in t05
    assert "RELEASE_DATE <= '2026-09-01'" in t02 and "CAST('2026-09-01' AS DATE) AS V1_CUT" in t05 and t05.count("2026-09-01") == 1, "the first build's cut, written once"
    assert "DSPER_PROJ_CODE <> 'C'" in t10 and "FROM IR_PROD.OASYS.DATASPER WHERE DSPER_PROJ_CODE <> 'C'" in t05


def test_the_columns_read_from_the_two_tables_exist_in_what_builds_them():
    t05, t10, t02 = (F.body_of(p) for p in (SQL_FILE, SQL_10, SQL_02))
    v2_cols = ["POLICY_NUM", "POLICY_OUT_OF_SURRENDER_DATE", "PREMIUM_BAND_CD", "POLICY_INITIAL_CREDITING_RATE", "POLICY_RENEWAL_CREDITING_RATE",
               "POLICY_RENEWAL_CREDITING_RATE_FIRST_HOP", "POLICY_INITIAL_PREMIUM_AMT", "RENEWAL_NO_OOS_ROW_FLAG", "RENEWAL_HOP_USED", "IN_FORCE_AT_OOS",
               "TRANSACTION_FEED_DATE", "FIRST_TERMINATION_ON_OR_AFTER_OOS_DATE", "FIRST_TERMINATION_ON_OR_AFTER_OOS_TRAN_CODE", "FIRST_TERMINATION_ON_OR_AFTER_OOS_DIST_CODE"]
    final = t10[t10.index("-- FINAL") if "-- FINAL" in t10 else t10.index("SELECT\n    PH.POLICY_NUM"):t10.index("FROM POP PH\nINNER JOIN OA_SRC")]
    for c in v2_cols:
        assert re.search(rf"\b(PH|OA)\.{c}\b", final), f"{c} is in the build's final select"
        assert re.search(rf"\b{c}\b", t05), f"{c} is read by 05"
    v1_cols = ["POLICY_NUM", "POLICY_OUT_OF_SURRENDER_DATE", "PREMIUM_BAND_CD", "POLICY_INITIAL_CREDITING_RATE", "POLICY_RENEWAL_CREDITING_RATE", "POLICY_INITIAL_PREMIUM_AMT"]
    for c in v1_cols:
        assert re.search(rf"'{c}'", t02), f"{c} is a column of the first build's table (02's section B lists it)"


# ---- the whole path: the recompute reproduces the build ---------------------------------------------------------------------
def test_full_path_the_recompute_matches_what_10_builds_on_its_own_made_up_tables():
    """Run 10 on its fixture (test_master_build), copy its keys into a v1-shaped table, then run 05 on the same
    connection: every key of the built table passes the recomputed steps and nothing is only in one table."""
    duck, final, built = B.run()
    n = len(built)
    duck.execute("DROP TABLE FDB_C.FSCH_C.T_MASTER")
    duck.execute(f"CREATE TABLE FDB_C.FSCH_C.T_MASTER ({', '.join(f'{c} {t}' for c, t in V1_COLS)})")
    duck.execute("INSERT INTO FDB_C.FSCH_C.T_MASTER SELECT key_a, m_release, m_band, m_rate0, m_rate1, m_dep FROM FDB_C.FSCH_C.T_V2")
    stmts = [s for s in M.split(re.sub(r"DATEADD\(\s*'day'\s*,", "ADD_DAYS(", re.sub(r"DATEADD\(\s*YEAR\s*,", "ADD_YEARS(", M.to_fake(open(SQL_FILE, encoding="utf-8").read(), FAKE))))
             if not s.upper().startswith("USE ")]
    for s in stmts[:-1]:
        duck.execute(s)
    rows = [(r[0], r[1], r[2] or "", *r[3:]) for r in duck.execute(stmts[-1]).fetchall()]
    assert n == 9
    assert get_in(rows, "V2_SELECTION", "7_oos_cut", "", "unit_count") == str(n) == get_in(rows, "V2_SELECTION", "v2_table", "", "row_count")
    assert get_in(rows, "V1_RECONCILE", "in_both", "", "unit_count") == str(n)
    assert get_in(rows, "V1_RECONCILE", "only_v1", "", "unit_count") == get_in(rows, "V1_RECONCILE", "only_v2", "", "unit_count") == "0"
    eq = metrics(rows, "V1_RECONCILE", "in_both", fk("POLICY_OUT_OF_SURRENDER_DATE"), "unit_count_")
    assert eq["equal"] == n
    cross = {r[1]: int(r[4]) for r in rows if r[0] == "V4_V2_FIELDS" and r[2] == f"{fk('FIRST_TERMINATION_ON_OR_AFTER_OOS_TRAN_CODE')}|{fk('FIRST_TERMINATION_ON_OR_AFTER_OOS_DIST_CODE')}"}
    assert sum(cross.values()) == n
    pick = metrics(rows, "V5_TERMINATION_RATE", "termination_pick", fk("FIRST_TERMINATION_ON_OR_AFTER_OOS_DATE"), "row_count_")
    assert pick["date_differs"] == 0 and pick["date_equal"] + pick["no_termination_both"] == n, pick
