"""
test_retention_checks.py -- `sql/04_retention_checks.sql` on made-up tables in DuckDB.

Same method as test_master_checks.py (real names swapped for made-up ones by M.to_fake, statement by statement, the last
result checked against values worked by hand from the small tables below; the shims are described there). Extra stub
here: LIFE_PROD.INFORMATION_SCHEMA.COLUMNS (R4) is rewritten to a view over DuckDB's information_schema for the made-up
catalog that holds the policy table. Run: `uv run --no-project --python <python> --with duckdb python tests/run_all.py`.

Made-up units (8-character keys unless said):
  A0000001..A0000012  policy-table keys (A0000004 on two rows, A0000010 without an issue date, A0000011 issued after the
                      pull year, A0000012 before the first year); LONGKEY0001 (11 characters) is in the policy table only.
  B0000001..B0000007  transaction-table keys that are NOT in the policy table (the removed ones): B0000001 is a lapser
                      whose termination row is in the transactions and whose key is absent from the policy table.
  M0000001..M0000010, M0000012, M0000013  master keys (M0000011 repeats M0000001's key on a second master row); they are
                      in the transaction table (termination rows) and not in the policy table.
  CHILD00001X         an 11-character key with issue and termination rows: outside the 8-character universe.

What DuckDB cannot prove about the work database: that Snowflake resolves the same names, types and implicit casts (the
policy table's issue date may be a date or a timestamp there; its status and close-date columns are unknown); that
QUARTER, YEAR, DATEDIFF('day', ...), QUALIFY ... ORDER BY ... NULLS FIRST, LIKE against a column of patterns and
INFORMATION_SCHEMA.COLUMNS on the policy database behave as here (and that the account may read that view); the real
spread of values (how many surrender charge periods, hence the real row count of the result); how Snowflake orders an
unparsed date in the issue-row rule (written out as NULLS FIRST here and there, but only DuckDB ran it); that the
real policy table has no key stored in another form (trailing blanks, case) that would make a present key look absent.
"""
from __future__ import annotations

import os
import re
import sys
from datetime import date, datetime

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.join(ROOT, "tools"))
sys.path.insert(0, os.path.join(ROOT, "tests"))
import test_master_checks as M  # noqa: E402  (module import: its test_* functions are not re-run from here)

SQL_FILE = os.path.join(ROOT, "sql", "04_retention_checks.sql")
D = date

FAKE = dict(M.FAKE)
FAKE.update({"LIFE_PROD": "FDB_B"})

# ---- made-up source data ------------------------------------------------------------------------------------------
# policy table: key, product cd, plan cd, source, writer, issue date, status, close date
POP_A = [
    ("A0000001", "PC1", "PL1", "SRC", "WOK", D(2012, 3, 1), None, None),  # before the population's issue-date cut
    ("A0000002", "PC1", "PL1", "SRC", "WOK", D(2017, 6, 1), None, None),
    ("A0000003", "PC1", "PL1", "SRC", "WOK", D(2017, 9, 1), None, None),
    ("A0000004", "PC1", "PL1", "SRC", "WOK", D(2018, 5, 5), None, None),
    ("A0000004", "PC1", "PL1", "SRC", "WOK", D(2019, 1, 1), None, None),  # second row: the earliest issue date counts
    ("A0000005", "PC1", "PL1", "SRC", "WOK", D(2015, 12, 31), None, None),  # day before the cut
    ("A0000006", "PC1", "PL1", "SRC", "WRX", D(2020, 2, 2), None, None),  # excluded writer
    ("A0000007", "PC1", "PL1", "SRC", "WOK", D(2018, 1, 1), None, None),  # no transaction rows
    ("A0000008", "PC1", "PL1", "SRC", "WOK", D(2018, 1, 1), None, None),  # no transaction rows
    ("A0000009", "PC1", "PL1", "SRC", "WOK", D(2021, 2, 2), None, None),  # a row, not an issue row
    ("A0000010", "PC1", "PL1", "SRC", "WOK", None, None, None),  # no issue date
    ("A0000011", "PC1", "PL1", "SRC", "WOK", D(2030, 1, 1), None, None),  # issued after the pull year, no rows
    ("A0000012", "PC1", "PL1", "SRC", "WOK", D(2008, 5, 5), None, None),  # before the first year
    ("LONGKEY0001", "PC1", "PL1", "OTH", "WOK", D(2010, 1, 1), None, None),  # 11 characters, other source
]
POP_B = [("PC1", "PL1", "FX", "PLAIN", "SH1")]
# transaction table: key, function, effective date, item
TXN = [
    ("A0000001", "K_ISS", 20120301, 1), ("A0000002", "K_ISS", 20160101, 1), ("A0000002", "K_ISS", 20170601, 2),
    ("A0000003", "K_ISS", 20170901, 1), ("A0000004", "K_ISS", 20180505, 1), ("A0000005", "K_ISS", 20151231, 1),
    ("A0000006", "K_ISS", 20200202, 1), ("B0000001", "K_ISS", 20130101, 1), ("B0000002", "K_ISS", 20090909, 1),
    ("B0000003", "K_ISS", 20131340, 1), ("B0000006", "K_ISS", 20110101, 1), ("CHILD00001X", "K_ISS", 20100101, 1),
    ("A0000001", "K_TRM", 20140601, 2), ("A0000002", "K_TRM", 20230301, 2), ("A0000002", "K_TRM", 20230101, 3),
    ("A0000003", "K_TRM", 20181201, 2), ("A0000003", "K_TRM", 20250101, 3), ("A0000005", "K_TRM", 20200505, 2),
    ("A0000006", "K_TRM", 20231340, 2), ("B0000001", "K_TRM", 20160101, 2), ("B0000002", "K_TRM", 20150505, 2),
    ("B0000003", "K_TRM", 20150606, 2), ("B0000004", "K_TRM", 20190101, 2), ("B0000005", "K_TRM", 20281231, 2),
    ("B0000006", "K_TRM", 20150707, 2), ("B0000007", "K_TRM", 20091212, 2), ("CHILD00001X", "K_TRM", 20150101, 2),
    ("A0000001", "K_OTH", 20120401, 5), ("A0000009", "K_OTH", 20210202, 1), ("A0000002", "K_OTH", 20170701, 3),
    # termination rows of the master keys
    ("M0000001", "K_TRM", 20200301, 2), ("M0000002", "K_TRM", 20200101, 2), ("M0000004", "K_TRM", 20200401, 2),
    ("M0000005", "K_TRM", 20200730, 2), ("M0000005", "K_TRM", 20201201, 3), ("M0000006", "K_TRM", 20200831, 2),
    ("M0000007", "K_TRM", 20210640, 2), ("M0000010", "K_TRM", 20191201, 2),
]
# master rows: key, release date, issue date, charge period, renewal rate (tie-break column)
PEOPLE = [
    ("M0000001", D(2020, 1, 15), D(2017, 1, 15), 3, 1.0),  # Q1 2020; first termination day +46: in force, ends in 0-90
    ("M0000002", D(2020, 2, 10), D(2017, 2, 10), 3, 1.0),  # termination before release: not in force
    ("M0000003", D(2020, 3, 31), D(2017, 3, 31), 3, 1.0),  # no termination: in force
    ("M0000004", D(2020, 4, 1), D(2017, 4, 1), 3, 1.0),  # termination on the release date (day 0)
    ("M0000005", D(2020, 5, 1), D(2017, 5, 1), 3, 1.0),  # first termination day +90, a second one later
    ("M0000006", D(2020, 6, 1), D(2017, 6, 1), 3, 1.0),  # day +91: in force, not in the window
    ("M0000007", D(2021, 7, 1), D(2018, 7, 1), 5, 1.0),  # termination row with a date that does not parse
    ("M0000008", None, D(2018, 8, 1), 5, 1.0),  # no release date
    ("M0000009", D(2021, 9, 30), D(2018, 9, 30), None, 1.0),  # no charge period
    ("M0000010", D(2019, 12, 15), D(2016, 12, 15), 3, 1.0),  # termination before release
    ("M0000012", D(2005, 1, 1), D(2002, 1, 1), 3, 1.0),  # before the first year
    ("M0000013", D(2030, 1, 1), D(2027, 1, 1), 5, 1.0),  # after the pull year
    ("M0000001", D(2020, 12, 1), D(2017, 1, 15), 7, 9.0),  # same key again, later release date: the first row is read
]
MASTER_ROWS = [dict(key_a=k, m_release=r, m_issue=i, hold_yrs=h, m_rate1=rt) for k, r, i, h, rt in PEOPLE]

_CACHE = {}


def build(duck):
    for db in ("FDB_A", "FDB_B", "FDB_C"):
        duck.execute(f"ATTACH ':memory:' AS {db}")
        duck.execute(f"CREATE SCHEMA {db}.FSCH_{db[-1]}")
    # STUB for LIFE_PROD.INFORMATION_SCHEMA.COLUMNS (see the module note).
    duck.execute("CREATE VIEW stub_cols_b AS SELECT table_catalog, table_schema, table_name, column_name, data_type, "
                 "ordinal_position FROM information_schema.columns WHERE table_catalog = 'FDB_B'")

    def make(table, cols, rows):
        duck.execute(f"CREATE TABLE {table} ({', '.join(f'{c} {t}' for c, t in cols)})")
        for r in rows:
            duck.execute(f"INSERT INTO {table} VALUES ({', '.join('?' * len(cols))})", list(r))

    make("FDB_B.FSCH_B.T_POP_A", [("key_a", "VARCHAR"), ("pcd", "VARCHAR"), ("plcd", "VARCHAR"), ("src", "VARCHAR"),
                                  ("writer", "VARCHAR"), ("pissue", "DATE"), ("p_status", "VARCHAR"), ("p_close", "DATE")], POP_A)
    make("FDB_B.FSCH_B.T_POP_B", [("pcd", "VARCHAR"), ("plcd", "VARCHAR"), ("line", "VARCHAR"), ("pdesc", "VARCHAR"),
                                  ("pshort", "VARCHAR")], POP_B)
    make("FDB_A.FSCH_A.T_TXN", [("tx_key", "VARCHAR"), ("tx_kind", "VARCHAR"), ("tx_eff", "BIGINT"), ("tx_item", "INTEGER")], TXN)
    make("FDB_C.FSCH_C.T_MASTER", [(c, M.MASTER_TYPES[c]) for c in M.MASTER_COLS],
         [tuple(r.get(c) for c in M.MASTER_COLS) for r in MASTER_ROWS])


def run(pull=None):
    """(names, types, rows) of the file's last statement on the made-up tables; pull replaces the pull date."""
    import duckdb

    text = open(SQL_FILE, encoding="utf-8").read()
    assert text.count("'2026-12-11'") == 1
    if pull:
        text = text.replace("'2026-12-11'", f"'{pull}'")
    sql = M.to_fake(text, FAKE)
    sql = re.sub(r"FDB_B\.INFORMATION_SCHEMA\.COLUMNS", "stub_cols_b", sql)  # stub
    duck = duckdb.connect()
    M.shim(duck)
    build(duck)
    stmts = M.split(sql)
    for s in stmts[:-1]:
        duck.execute(s)
    cur = duck.execute(stmts[-1])
    return [c[0] for c in cur.description], [c[1] for c in cur.description], [(r[0], r[1], r[2] or "", *r[3:]) for r in cur.fetchall()]


def results():
    if "r" not in _CACHE:
        _CACHE["r"] = run()
    return _CACHE["r"]


def get(section, item, col, metric, rows=None):
    rows = [r for r in (rows or results()[2]) if r[:4] == (section, item, col, metric)]
    assert len(rows) == 1, f"{(section, item, col, metric)}: {len(rows)} rows"
    return rows[0][4]


def check(section, metric, expected, col="", prefix="", rows=None):
    """expected: {item suffix: number}; the item is prefix + suffix."""
    for item, want in expected.items():
        got = get(section, prefix + str(item), col, metric, rows)
        assert abs(float(got) - want) < 1e-9, f"{section} {prefix}{item} {col} {metric}: got {got!r}, want {want!r}"


def absent(section, item, col, metric, rows=None):
    assert not [r for r in (rows or results()[2]) if r[:4] == (section, item, col, metric)], (section, item, col, metric)


YEARS = [str(y) for y in range(2010, 2027)]
CORE = ["before_2010"] + YEARS


def zero_but(nonzero, labels=CORE):
    d = {lab: 0 for lab in labels}
    d.update(nonzero)
    return d


# ---- tests --------------------------------------------------------------------------------------------------------
def test_the_result_is_five_text_columns_and_no_sort_key():
    names, types, rows = results()
    assert names == ["SECTION", "ITEM", "COLUMN_NAME", "METRIC", "VALUE"], names
    assert all("VARCHAR" in str(t) for t in types), types
    assert [r[0] for r in rows] == sorted(r[0] for r in rows), "ordered by section"
    assert {r[0] for r in rows} == {"R1_TXN_VOLUME", "R2_COVERAGE", "R3_KEY_TEST", "R4_POLICY_COLUMNS",
                                    "R5_BIAS_OOS_QUARTER", "R5_BIAS_ISSUE_SCP", "R6_NO_TXN_ROWS"}
    assert all(r[4] != "" for r in rows), "every row has a value"
    assert len(rows) == len({r[:4] for r in rows}), "no two rows with the same section, item, column and metric"


def test_the_result_stays_under_the_row_budget():
    assert len(results()[2]) < 400, len(results()[2])


def test_r1_rows_per_year_match_an_independent_count():
    def bucket(eff):
        try:
            d = datetime.strptime(str(eff), "%Y%m%d").date()
        except ValueError:
            return "date_missing"
        return "before_2010" if d.year < 2010 else "after_pull_year" if d.year > 2026 else str(d.year)

    want = {"rows_issue_function": {}, "rows_termination_function": {}, "rows_all": {}}
    for _, kind, eff, _ in TXN:
        b = bucket(eff)
        for metric, hit in (("rows_issue_function", kind == "K_ISS"), ("rows_termination_function", kind == "K_TRM"), ("rows_all", True)):
            want[metric][b] = want[metric].get(b, 0) + (1 if hit else 0)
    for metric, counts in want.items():
        # core buckets are always listed (zero included); the others only when they hold rows
        expected = {k: counts.get(k, 0) for k in CORE}
        expected.update({k: v for k, v in counts.items() if k in ("after_pull_year", "date_missing")})
        check("R1_TXN_VOLUME", metric, expected, "tx_eff", "year_")
    assert want["rows_termination_function"]["2015"] == 4 and want["rows_all"]["2012"] == 2  # hand check of the lists above
    got_items = {r[1] for r in results()[2] if r[0] == "R1_TXN_VOLUME" and r[1].startswith("year_")}
    assert got_items == {"year_" + k for k in CORE} | {"year_after_pull_year", "year_date_missing"}, got_items


def test_r1_overall_min_and_max_date():
    rows = results()[2]
    assert get("R1_TXN_VOLUME", "all_rows", "tx_eff", "min_date", rows) == "2009-09-09"
    assert get("R1_TXN_VOLUME", "all_rows", "tx_eff", "max_date", rows) == "2028-12-31"
    assert get("R1_TXN_VOLUME", "issue_function", "tx_eff", "min_date", rows) == "2009-09-09"
    assert get("R1_TXN_VOLUME", "issue_function", "tx_eff", "max_date", rows) == "2020-02-02"
    assert get("R1_TXN_VOLUME", "termination_function", "tx_eff", "min_date", rows) == "2009-12-12"
    assert get("R1_TXN_VOLUME", "termination_function", "tx_eff", "max_date", rows) == "2028-12-31"


def test_r2_coverage_by_issue_year_by_hand():
    c = "pissue"
    check("R2_COVERAGE", "policy_keys_all", zero_but({"before_2010": 1, "2010": 1, "2012": 1, "2015": 1, "2017": 2, "2018": 3,
                                                       "2020": 1, "2021": 1}), c, "issue_year_")
    check("R2_COVERAGE", "policy_keys_all", {"after_pull_year": 1, "date_missing": 1}, c, "issue_year_")
    # population: the 2016 cut, the excluded writer and the key on two rows (counted once, under its earliest date)
    check("R2_COVERAGE", "policy_keys_population", zero_but({"2017": 2, "2018": 3, "2021": 1}), c, "issue_year_")
    check("R2_COVERAGE", "policy_keys_population", {"after_pull_year": 1}, c, "issue_year_")
    absent("R2_COVERAGE", "issue_year_date_missing", c, "policy_keys_population")
    # issue rows: latest effective date per key (A0000002: 2017, not 2016); the 11-character key is out
    t = "tx_eff"
    check("R2_COVERAGE", "txn_issue_keys", zero_but({"before_2010": 1, "2011": 1, "2012": 1, "2013": 1, "2015": 1, "2017": 2,
                                                      "2018": 1, "2020": 1}), t, "issue_year_")
    check("R2_COVERAGE", "txn_issue_keys", {"date_missing": 1}, t, "issue_year_")
    check("R2_COVERAGE", "keys_in_both", zero_but({"2012": 1, "2015": 1, "2017": 2, "2018": 1, "2020": 1}), t, "issue_year_")
    absent("R2_COVERAGE", "issue_year_after_pull_year", t, "txn_issue_keys")


def test_r3_a_removed_lapser_is_counted_absent_in_its_termination_year():
    t = "tx_eff"
    # B0000001: termination 2016-01-01, no policy-table row -> absent in 2016, and under its issue year 2013
    check("R3_KEY_TEST", "keys_absent_from_policy_table", zero_but({"2015": 3, "2016": 1, "2019": 2, "2020": 5, "before_2010": 1}),
          t, "termination_year_")
    check("R3_KEY_TEST", "keys_absent_from_policy_table", {"after_pull_year": 1, "date_missing": 1}, t, "termination_year_")
    check("R3_KEY_TEST", "keys_in_policy_table", zero_but({"2014": 1, "2018": 1, "2020": 1, "2023": 1}), t, "termination_year_")
    check("R3_KEY_TEST", "keys_in_policy_table", {"date_missing": 1}, t, "termination_year_")
    check("R3_KEY_TEST", "keys_absent_from_policy_table", zero_but({"2011": 1, "2013": 1, "before_2010": 1, "no_issue_txn": 10}, CORE + ["no_issue_txn"]),
          t, "issue_year_")
    check("R3_KEY_TEST", "keys_absent_from_policy_table", {"date_missing": 1}, t, "issue_year_")
    check("R3_KEY_TEST", "keys_in_policy_table", zero_but({"2012": 1, "2015": 1, "2017": 2, "2020": 1}, CORE + ["no_issue_txn"]),
          t, "issue_year_")
    check("R3_KEY_TEST", "keys_absent_from_policy_table", {"all_termination_keys": 14})
    check("R3_KEY_TEST", "keys_in_policy_table", {"all_termination_keys": 5})
    # the first termination date counts: A0000003 has rows in 2018 and 2025, A0000002 in 2023 twice; the 11-character key is out
    assert get("R3_KEY_TEST", "termination_year_2025", t, "keys_in_policy_table") == "0"
    totals = sum(int(r[4]) for r in results()[2] if r[0] == "R3_KEY_TEST" and r[1].startswith("termination_year_"))
    assert totals == 19, totals


def test_r4_lists_the_policy_table_columns_that_look_like_a_status_or_close_date():
    rows = [r for r in results()[2] if r[0] == "R4_POLICY_COLUMNS"]
    assert get("R4_POLICY_COLUMNS", "POLICY_INFO", "", "column_count", rows) == "8"
    listed = {r[2]: r[4] for r in rows if r[3] == "data_type"}
    assert set(listed) == {"p_status", "p_close"}, listed
    assert listed["p_status"] == "VARCHAR" and listed["p_close"] == "DATE"


def test_r5_by_release_quarter_matches_a_hand_built_example():
    c = "m_release"
    # (policies, in force at the release date, ending 0-90 days after it)
    want = {"oos_2020Q1": (3, 2, 1), "oos_2020Q2": (3, 3, 2), "oos_2021Q3": (2, 1, 0), "oos_2019Q4": (1, 0, 0),
            "oos_missing": (1, 0, 0), "oos_before_2010": (1, 1, 0), "oos_after_pull_year": (1, 1, 0)}
    for item, (pol, inf, t90) in want.items():
        check("R5_BIAS_OOS_QUARTER", "policies", {item: pol}, c)
        check("R5_BIAS_OOS_QUARTER", "in_force_at_oos", {item: inf}, c)
        check("R5_BIAS_OOS_QUARTER", "terminated_0_90_days_after_oos", {item: t90}, c)
    assert {r[1] for r in results()[2] if r[0] == "R5_BIAS_OOS_QUARTER"} == set(want) | {"all"}
    check("R5_BIAS_OOS_QUARTER", "policies", {"all": 12})  # 12 keys: the key on two master rows counts once
    check("R5_BIAS_OOS_QUARTER", "undated_termination_keys", {"all": 1})
    assert sum(v[0] for v in want.values()) == 12


def test_r5_by_issue_year_and_charge_period_matches_a_hand_built_example():
    c = "m_issue, hold_yrs"
    want = {"issue_2017_scp_3": (6, 5, 3), "issue_2018_scp_5": (2, 0, 0), "issue_2018_scp_null": (1, 1, 0),
            "issue_2016_scp_3": (1, 0, 0), "issue_before_2010_scp_3": (1, 1, 0), "issue_after_pull_year_scp_5": (1, 1, 0)}
    for item, (pol, inf, t90) in want.items():
        check("R5_BIAS_ISSUE_SCP", "policies", {item: pol}, c)
        check("R5_BIAS_ISSUE_SCP", "in_force_at_oos", {item: inf}, c)
        check("R5_BIAS_ISSUE_SCP", "terminated_0_90_days_after_oos", {item: t90}, c)
    assert {r[1] for r in results()[2] if r[0] == "R5_BIAS_ISSUE_SCP"} == set(want), "cells with no policy are not listed; the repeated key's second row is not read"
    assert sum(v[0] for v in want.values()) == 12


def test_r6_population_keys_without_transaction_rows():
    c = "pissue"
    check("R6_NO_TXN_ROWS", "population_keys", {"2017": 2, "2018": 3, "2021": 1, "after_pull_year": 1}, c, "issue_year_")
    check("R6_NO_TXN_ROWS", "population_keys_no_txn_rows", {"2017": 0, "2018": 2, "2021": 0, "after_pull_year": 1}, c, "issue_year_")
    check("R6_NO_TXN_ROWS", "population_keys", {"all": 7})
    check("R6_NO_TXN_ROWS", "population_keys_no_txn_rows", {"all": 3})


def test_the_pull_date_bounds_the_year_range():
    rows = run(pull="2024-06-30")[2]
    items = {r[1] for r in rows if r[0] == "R2_COVERAGE"}
    assert "issue_year_2024" in items and "issue_year_2025" not in items and "issue_year_2026" not in items
    # termination rows of 2025 and later are now past the pull year
    assert get("R3_KEY_TEST", "termination_year_after_pull_year", "tx_eff", "keys_in_policy_table", rows) == "0"
    assert get("R3_KEY_TEST", "termination_year_after_pull_year", "tx_eff", "keys_absent_from_policy_table", rows) == "1"  # B0000005


def test_the_key_values_never_come_back():
    cells = {c for r in results()[2] for c in r}
    keys = {r[0] for r in POP_A} | {r[0] for r in TXN} | {r["key_a"] for r in MASTER_ROWS}
    assert not (cells & keys), cells & keys
    assert not [c for c in cells if re.fullmatch(r"[A-Z]\d{7}|[A-Z]+\d+[A-Z]*", c)], "no key-shaped cell"


def test_the_file_only_reads_and_ends_in_one_query():
    sql = open(SQL_FILE, encoding="utf-8").read()
    body = "\n".join(l for l in sql.splitlines() if not l.strip().startswith("--"))
    stmts = M.split(body)
    for s in stmts:
        assert re.match(r"(CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD\.LR_STRATEGY\.tmp4_\w+ AS|SELECT)\b", s), s[:80]
    assert not re.search(r"\b(INSERT|UPDATE|DELETE|DROP|ALTER|TRUNCATE|MERGE|GRANT|USE)\b", body, re.I)
    assert stmts[-1].startswith("SELECT"), "one result: the file ends in the one query"
    assert not any(s.startswith("SELECT") for s in stmts[:-1]), "no other statement returns rows"
