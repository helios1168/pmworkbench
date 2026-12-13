"""
test_null_band_rows.py -- `sql/06_null_band_rows.sql` on made-up tables in DuckDB.

Same method as test_master_v2_checks.py (real names swapped for fake ones, the file run statement by statement, the last
result checked against values worked by hand from the story below; shims: TRY_TO_DATE, TRY_TO_NUMBER, DATEADD(YEAR / 'day');
USE statements dropped; the band-minimum amounts are not swapped). Extra swap: `DSPER_PROJ_CODE IS DISTINCT FROM 'C'`.
Run: `uv run --no-project --python <venv python> --with duckdb python tests/run_all.py`.

Plan by plan (company CO1, hold period 1 year unless noted; codes: B1 = D, B3 = O, B4 = E, FO = follow-on, ZZ = other,
None = NULL code; every window runs 2017-01-01 to 2099-12-31 unless noted; cut = feed 2026-11-24 minus 90 days = 2026-08-26):
  PA  O 100000 (cur 5.0), E 250000 (cur 6.0), NULL code (cur 4.0, band NULL)
  PB  O (cur 5.0), NULL code (cur 3.0, band '0')
  PC  O (cur 5.0); NULL (cur 4.0, band '0'); NULL (cur 9.0, band NULL); D (cur 1.0); A (cur 4.0, band '0'); I (cur 3.0, band NULL); '0' (cur 2.0)
  PD  ZZ from 2017 (cur 5.0), NULL code from 2018 (cur 4.0, band NULL): the NULL row wins the pick
  PE  ZZ from 2018 (cur 5.0), NULL code from 2017: ZZ keeps the pick
  PF  ZZ and NULL code identical on every build key: the code tie-break keeps ZZ
  PG  O; NULL code with a 2010 window (not the rate date's)
  PH  NULL code only (cur 7.0, band '0'): no rate rows for the plan under the build's rows
  PI  follow-on row, NULL code (cur 4.0)
  PJ  follow-on rows only
  PK  NULL code with a 2010 window only
  PL  NULL code only (cur 4.0, band 'Y'), the product has no hold period
What DuckDB cannot prove about the work database: that `IS DISTINCT FROM`, `::VARCHAR` on the band column, QUALIFY, the VALUES
alias lists, TRY_TO_NUMBER and the string-or-number type of DSPER_PROJ_PREM_BAND behave the same on real volumes and types;
that the real rate table's NULL-code rows are the ones this file expects; the role's right to read the v2 table.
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
import test_master_v2_checks as V  # noqa: E402

SQL_FILE = os.path.join(ROOT, "sql", "06_null_band_rows.sql")
SQL_05 = os.path.join(ROOT, "sql", "05_master_v2_checks.sql")
SQL_10 = os.path.join(ROOT, "sql", "10_master_build.sql")
D = date
FAKE = B.FAKE
fk = lambda real: FAKE[real]
N1, N2, N3, N4 = "N1_NULL_CODE_ROWS", "N2_NEWLY_LINKED", "N3_NEWLY_LINKED_RATE", "N4_ALREADY_LINKED_PICK"
VALUES6 = V.VALUES5 + [(r"(DSPER_PROJ_CODE\s+IS\s+DISTINCT\s+FROM\s+)'C'", r"\1'FO'")]
FEED = D(2026, 11, 24)


def U(i):
    return f"Q{i:07d}"


# unit -> (plan, issue date, issue rate, deposit, in the population)
UNITS = {
    1: ("PA", 20190601, 0.04, 50000.0), 2: ("PA", 20190601, 0.05, 60000.0), 3: ("PA", 20190601, 0.04, -5.0),
    4: ("PA", 20250915, 0.04, 50000.0), 5: ("PA", 20190601, 0.04, None), 6: ("PB", 20190601, 0.05, 120000.0),
    7: ("PD", 20190601, 0.05, 1000.0), 8: ("PD", 20190601, 0.04, 1000.0), 9: ("PD", 20190601, None, 1000.0),
    10: ("PE", 20190601, 0.05, 1000.0), 11: ("PF", 20190601, 0.05, 1000.0),
    13: ("PC", 20190601, 0.04, -5.0), 14: ("PC", 20190601, 0.09, -5.0), 15: ("PG", 20190601, 0.04, 50000.0),
    16: ("PH", 20190601, 0.04, 50000.0), 17: ("PI", 20190601, 0.04, 50000.0), 18: ("PJ", 20190601, 0.04, 1000.0),
    19: ("PK", 20190601, 0.04, 1000.0), 20: ("PL", 20190601, 0.04, 1000.0),
    21: ("PA", 20190601, 0.04, 50000.0),  # not in the population
}
NOT_IN_POP = [21]
PLANS = ["PA", "PB", "PC", "PD", "PE", "PF", "PG", "PH", "PI", "PJ", "PK", "PL"]
R_ALL = (20170101, 20991231)
R_OLD = (20100101, 20101231)
#       eff, end, company, plan, code, current rate, item, link (text), consolidation date, guarantee date, band column
RT = lambda w, plan, code, cur, item, band=None, link=None: (*w, "CO1", plan, code, cur, item, link, None, None, band)
RATE = [
    RT(R_ALL, "PA", "B3", 5.0, 1, "X"), RT(R_ALL, "PA", "B4", 6.0, 2, "X"), RT(R_ALL, "PA", None, 4.0, 3),
    RT(R_ALL, "PB", "B3", 5.0, 1, "X"), RT(R_ALL, "PB", None, 3.0, 2, "0"),
    RT(R_ALL, "PC", "B3", 5.0, 1, "X"), RT(R_ALL, "PC", None, 4.0, 2, "0"), RT(R_ALL, "PC", None, 9.0, 3),
    RT(R_ALL, "PC", "B1", 1.0, 4, "X"), RT(R_ALL, "PC", "A", 4.0, 5, "0"), RT(R_ALL, "PC", "I", 3.0, 6), RT(R_ALL, "PC", "0", 2.0, 7, "X"),
    RT((20170101, 20991231), "PD", "ZZ", 5.0, 1, "X"), RT((20180101, 20991231), "PD", None, 4.0, 2),
    RT((20180101, 20991231), "PE", "ZZ", 5.0, 1, "X"), RT((20170101, 20991231), "PE", None, 4.0, 2),
    RT(R_ALL, "PF", "ZZ", 5.0, 1, "X"), RT(R_ALL, "PF", None, 4.0, 1),
    RT(R_ALL, "PG", "B3", 5.0, 1, "X"), RT(R_OLD, "PG", None, 4.0, 2),
    RT(R_ALL, "PH", None, 7.0, 1, "0"),
    RT(R_ALL, "PI", "FO", 3.0, 1), RT(R_ALL, "PI", None, 4.0, 2),
    RT(R_ALL, "PJ", "FO", 3.0, 1), RT(R_ALL, "PJ", "FO", 3.5, 2),
    RT(R_OLD, "PK", None, 4.0, 1),
    RT(R_ALL, "PL", None, 4.0, 1, "Y"),
]
RATE_COLS = [("rt_eff", "BIGINT"), ("rt_end", "BIGINT"), ("rt_co", "VARCHAR"), ("rt_code", "VARCHAR"), ("rt_pcode", "VARCHAR"),
             ("rt_cur", "DOUBLE"), ("rt_item", "INTEGER"), ("rt_consld", "VARCHAR"), ("rt_consl_d", "BIGINT"), ("rt_guar_d", "BIGINT"),
             ("rt_pband", "VARCHAR")]


def to_fake6(sql, values=None):
    sql = re.sub(r"SSDB_PROD\.LR_STRATEGY\.(tmp\w*)", r"\1", sql)
    for pat, rep in values or VALUES6:
        sql = re.sub(pat, rep, sql)
    names = "|".join(re.escape(n) for n in sorted(FAKE, key=len, reverse=True))
    return re.sub(rf"(?<!\w)(?:{names})(?!\w)", lambda m: FAKE[m.group(0)], sql)


def build(duck, units=UNITS, rates=RATE):
    for db in ("FDB_A", "FDB_B", "FDB_C"):
        duck.execute(f"ATTACH ':memory:' AS {db}")
        duck.execute(f"CREATE SCHEMA {db}.FSCH_{db[-1]}")

    def make(table, cols, rows):
        duck.execute(f"CREATE TABLE {table} ({', '.join(f'{c} {t}' for c, t in cols)})")
        for r in rows:
            duck.execute(f"INSERT INTO {table} VALUES ({', '.join('?' * len(cols))})", list(r))

    s = "VARCHAR"
    make("FDB_B.FSCH_B.T_POP_A", [("key_a", s), ("pcd", s), ("plcd", s), ("src", s), ("writer", s), ("pissue", "DATE")],
         [(U(i), "PC1", "PL1", "SRC", "WOK", D(2017, 6, 1)) for i in units if i not in NOT_IN_POP])
    make("FDB_B.FSCH_B.T_POP_B", [("pcd", s), ("plcd", s), ("line", s), ("pdesc", s), ("pshort", s)], [("PC1", "PL1", "FX", "PLAIN", "SH1")])
    make("FDB_A.FSCH_A.T_TXN", F.TXCOLS, [F.tx(U(i), "K_ISS", e, 1, r, dp, 0) for i, (_, e, r, dp) in units.items()])
    make("FDB_A.FSCH_A.T_DET", [("dt_key", s), ("dt_co", s), ("dt_plan", s)], [(U(i), "CO1", v[0]) for i, v in units.items()])
    make("FDB_A.FSCH_A.T_PLAN", [("pl_co", s), ("pl_plan", s)] + [(f"pl_c{i}", "INTEGER") for i in range(1, 18)],
         [("CO1", p, *([9] * 17 if p == "PL" else [5] + [0] * 16)) for p in PLANS])
    make("FDB_A.FSCH_A.T_RATE", RATE_COLS, rates)
    make("FDB_C.FSCH_C.T_V2", [("key_a", s), ("m_feed", "DATE")], [("Z0000001", FEED)])


def prepare(text, min_n=None, values=None):
    if min_n is not None:
        assert text.count("10 AS MIN_N") == 1
        text = text.replace("10 AS MIN_N", f"{min_n} AS MIN_N")
    sql = to_fake6(text, values)
    sql = re.sub(r"DATEADD\(\s*YEAR\s*,", "ADD_YEARS(", sql)
    sql = re.sub(r"DATEADD\(\s*'day'\s*,", "ADD_DAYS(", sql)
    return [s for s in M.split(sql) if not s.upper().startswith("USE ")]


def connect():
    import duckdb

    duck = duckdb.connect()
    M.shim(duck)
    duck.execute("CREATE MACRO ADD_DAYS(n, d) AS CAST(d + to_days(CAST(n AS INTEGER)) AS DATE)")
    duck.execute("CREATE MACRO TRY_TO_NUMBER(x) AS TRY_CAST(x AS BIGINT)")
    return duck


def run(units=UNITS, rates=RATE, min_n=1, duck=None):
    """(names, types, rows) of the file's last statement on the made-up tables (min_n 1 shows every split)."""
    duck = duck or connect()
    if duck is not None and not duck.execute("SELECT count(*) FROM information_schema.schemata WHERE catalog_name = 'FDB_A'").fetchone()[0]:
        build(duck, units, rates)
    stmts = prepare(open(SQL_FILE, encoding="utf-8").read(), min_n)
    for s in stmts[:-1]:
        duck.execute(s)
    cur = duck.execute(stmts[-1])
    return [c[0] for c in cur.description], [c[1] for c in cur.description], [(r[0], r[1], r[2] or "", *r[3:]) for r in cur.fetchall()]


_CACHE = {}


def story(min_n=1):
    if min_n not in _CACHE:
        _CACHE[min_n] = run(min_n=min_n)
    return _CACHE[min_n]


def metrics(rows, section, item, col="", prefix=""):
    return {r[3][len(prefix):]: int(r[4]) for r in rows if r[:3] == (section, item, col) and r[3].startswith(prefix)}


def one(rows, section, item, col, metric):
    got = [r for r in rows if r[:4] == (section, item, col, metric)]
    assert len(got) == 1, f"{(section, item, col, metric)}: {len(got)} rows"
    return got[0][4]


# ---- result shape ---------------------------------------------------------------------------------------------------------
def test_the_result_is_five_text_columns_ordered_by_section_with_no_duplicates():
    names, types, rows = story(min_n=0)
    assert names == ["SECTION", "ITEM", "COLUMN_NAME", "METRIC", "VALUE"], names
    assert all("VARCHAR" in str(t) for t in types), types
    assert [r[0] for r in rows] == sorted(r[0] for r in rows), "ordered by section"
    assert {r[0] for r in rows} == {N1, N2, N3, N4}
    assert len({r[:4] for r in rows}) == len(rows), "no two rows with the same (section, item, column, metric)"
    assert len(rows) < 150, len(rows)
    # MIN_N 0 keeps every row: the full shape
    assert {sec: sum(1 for r in rows if r[0] == sec) for sec in (N1, N2, N3, N4)} == {N1: 41, N2: 22, N3: 30, N4: 21}
    # MIN_N 1 drops the splits of an empty group (the agreeing rows of code D, I and '0', which agree for no unit)
    assert {sec: sum(1 for r in story()[2] if r[0] == sec) for sec in (N1, N2, N3, N4)} == {N1: 32, N2: 22, N3: 30, N4: 21}


def test_the_key_values_never_come_back():
    cells = {c for r in story()[2] for c in r}
    assert not (cells & {U(i) for i in UNITS} | cells & {"Z0000001"}), cells


# ---- N1 -------------------------------------------------------------------------------------------------------------------
def test_n1_failing_units_are_the_deposit_below_minimum_units_of_the_population():
    # u1 u2 u3 u4 (PA), u13 u14 (PC), u15 (PG); u5 has no deposit, u21 is not in the population
    assert one(story()[2], N1, "failing_units", "", "unit_count") == "7"


def test_n1_null_code_rows_in_the_window_split_by_band_and_agreement():
    rows = story()[2]
    m = lambda grp, col, pre: metrics(rows, N1, f"code_{grp}", col, pre)
    assert one(rows, N1, "code_null", fk("DSPER_PROJ_CODE"), "unit_count_with_row") == "6"  # u1 u2 u3 u4 u13 u14; u15's row has the wrong window
    assert m("null", fk("DSPER_PROJ_PREM_BAND"), "unit_count_with_row_band_") == {"null": 6, "0": 2, "other": 0}  # u13, u14 have both bands
    assert one(rows, N1, "code_null", fk("DSHIR_INT_RATE") + "*100|" + fk("DSPER_PROJ_CURRENT"), "unit_count_with_agreeing_row") == "5"  # u1 u3 u4 u13 u14
    assert m("null", fk("DSPER_PROJ_PREM_BAND"), "unit_count_with_agreeing_row_band_") == {"null": 4, "0": 1, "other": 0}


def test_n1_other_codes_are_counted_the_same_way():
    rows = story()[2]
    for grp, row_n, bands, agr_n, agr_bands in [
        ("D", 2, {"null": 0, "0": 0, "other": 2}, 0, {"null": 0, "0": 0, "other": 0}),
        ("A", 2, {"null": 0, "0": 2, "other": 0}, 1, {"null": 0, "0": 1, "other": 0}),
        ("I", 2, {"null": 2, "0": 0, "other": 0}, 0, {"null": 0, "0": 0, "other": 0}),
        ("0", 2, {"null": 0, "0": 0, "other": 2}, 0, {"null": 0, "0": 0, "other": 0}),
    ]:
        item = f"code_{grp}"
        assert one(rows, N1, item, fk("DSPER_PROJ_CODE"), "unit_count_with_row") == str(row_n), grp
        assert metrics(rows, N1, item, fk("DSPER_PROJ_PREM_BAND"), "unit_count_with_row_band_") == bands, grp
        assert one(rows, N1, item, fk("DSHIR_INT_RATE") + "*100|" + fk("DSPER_PROJ_CURRENT"), "unit_count_with_agreeing_row") == str(agr_n), grp
        assert metrics(rows, N1, item, fk("DSPER_PROJ_PREM_BAND"), "unit_count_with_agreeing_row_band_") == (agr_bands if agr_n else {}), grp  # no agreeing unit: no split


# ---- N2 -------------------------------------------------------------------------------------------------------------------
def test_n2_a_null_code_only_plan_is_dropped_by_the_build_and_kept_by_is_distinct_from():
    rows = story()[2]
    assert one(rows, N2, "base_units", "", "unit_count") == "19"
    assert one(rows, N2, "linked_old_predicate", "", "unit_count") == "6"  # u6 .. u11
    assert one(rows, N2, "linked_new_predicate", "", "unit_count") == "12"  # + u1 u2 u4 (deposit >= 0) and u16 u17 u20 (NULL-code-only plans)
    assert one(rows, N2, "newly_linked", "", "unit_count") == "6"
    assert one(rows, N2, "no_longer_linked", "", "unit_count") == "0"
    old = {k: int(one(rows, N2, f"level_{k}", "", "unit_count_old_predicate")) for k in ("linked", "no_rate_rows_for_plan", "no_date_window", "deposit_below_minimum", "deposit_missing")}
    new = {k: int(one(rows, N2, f"level_{k}", "", "unit_count_new_predicate")) for k in old}
    assert old == {"linked": 6, "no_rate_rows_for_plan": 5, "no_date_window": 0, "deposit_below_minimum": 7, "deposit_missing": 1}
    assert new == {"linked": 12, "no_rate_rows_for_plan": 1, "no_date_window": 1, "deposit_below_minimum": 4, "deposit_missing": 1}
    assert sum(old.values()) == sum(new.values()) == 19


def test_n2_the_follow_on_code_never_joins_and_a_negative_deposit_does_not_clear_a_zero_minimum():
    rows = story()[2]
    # u18 (follow-on rows only) is still "no rate rows"; u3 (deposit -5) still below the NULL row's minimum 0
    assert one(rows, N2, "level_no_rate_rows_for_plan", "", "unit_count_new_predicate") == "1"
    assert one(rows, N2, "level_deposit_below_minimum", "", "unit_count_new_predicate") == "4"  # u3 u13 u14 u15


def test_n2_newly_linked_by_prior_level_and_by_the_oos_cut():
    rows = story()[2]
    assert metrics(rows, N2, "newly_linked_by_level_under_build_rows", "", "unit_count_") == \
        {"no_rate_rows_for_plan": 3, "no_date_window": 0, "deposit_missing": 0, "deposit_below_minimum": 3}
    assert metrics(rows, N2, "newly_linked_by_oos_cut", "", "unit_count_") == {"passes_cut": 4, "after_cut": 1, "hold_period_missing": 1}


def test_n2_the_cut_date_is_inclusive():
    units = dict(UNITS)
    units[22] = ("PA", 20250826, 0.04, 50000.0)  # OOS 2026-08-26 = the cut: passes
    units[23] = ("PA", 20250827, 0.04, 50000.0)  # one day later: after
    rows = run(units=units)[2]
    assert metrics(rows, N2, "newly_linked_by_oos_cut", "", "unit_count_") == {"passes_cut": 5, "after_cut": 2, "hold_period_missing": 1}


# ---- N3 -------------------------------------------------------------------------------------------------------------------
def test_n3_agreement_and_the_chosen_row_of_the_newly_linked_units():
    rows = story()[2]
    rate = fk("DSHIR_INT_RATE") + "*100|" + fk("DSPER_PROJ_CURRENT")
    cross = fk("DSPER_PROJ_CODE") + "|" + rate
    all_ = dict(grp="newly_linked", n=6, agree={"equal_x100": 4, "other": 2, "null_rate": 0}, band={"null": 4, "0": 1, "other": 1})
    cut = dict(grp="newly_linked_pass_cut", n=4, agree={"equal_x100": 2, "other": 2, "null_rate": 0}, band={"null": 3, "0": 1, "other": 0})
    for g in (all_, cut):
        item = g["grp"]
        assert one(rows, N3, item, "", "unit_count") == str(g["n"]), item
        assert metrics(rows, N3, item, rate, "unit_count_") == g["agree"], item
        assert metrics(rows, N3, item, fk("DSPER_PROJ_CODE"), "unit_count_chosen_") == {"null_code": g["n"], "other_code": 0}, item
        crossed = metrics(rows, N3, item, cross, "unit_count_")
        assert crossed == {**{f"null_code_{k}": v for k, v in g["agree"].items()}, **{f"other_code_{k}": 0 for k in g["agree"]}}, item
        assert metrics(rows, N3, item, fk("DSPER_PROJ_PREM_BAND"), "unit_count_chosen_band_") == g["band"], item


def test_n3_a_unit_with_no_issue_rate_is_null_rate_not_other():
    units = dict(UNITS)
    units[22] = ("PA", 20190601, None, 50000.0)  # newly linked, no issue rate
    rows = run(units=units)[2]
    rate = fk("DSHIR_INT_RATE") + "*100|" + fk("DSPER_PROJ_CURRENT")
    assert metrics(rows, N3, "newly_linked", rate, "unit_count_") == {"equal_x100": 4, "other": 2, "null_rate": 1}


# ---- N4 -------------------------------------------------------------------------------------------------------------------
def test_n4_picks_that_change_when_null_code_rows_are_allowed_and_picks_that_do_not():
    rows = story()[2]
    rate = fk("DSHIR_INT_RATE") + "*100|" + fk("DSPER_PROJ_CURRENT")
    assert one(rows, N4, "already_linked", "", "unit_count") == "6"
    # changed: u7 (a later NULL row beats ZZ), u8, u9; not changed: u6 (higher minimum), u10 (earlier start), u11 (code tie-break keeps ZZ)
    assert one(rows, N4, "pick_changed", "", "unit_count") == "3"
    assert metrics(rows, N4, "pick_before", rate, "unit_count_") == {"equal_x100": 4, "other": 1, "null_rate": 1}
    assert metrics(rows, N4, "pick_after", rate, "unit_count_") == {"equal_x100": 4, "other": 1, "null_rate": 1}
    want = dict.fromkeys([f"{a}_to_{b}" for a in ("equal_x100", "other", "null_rate") for b in ("equal_x100", "other", "null_rate")], 0)
    want.update(equal_x100_to_other=1, other_to_equal_x100=1, null_rate_to_null_rate=1)
    assert metrics(rows, N4, "changed_before_to_after", rate, "unit_count_") == want
    assert metrics(rows, N4, "changed_new_row", fk("DSPER_PROJ_PREM_BAND"), "unit_count_band_") == {"null": 3, "0": 0, "other": 0}
    assert one(rows, N4, "changed_new_row", fk("DSPER_PROJ_CODE"), "unit_count_null_code") == "3"


def test_n4_no_null_code_rows_means_no_change_and_the_same_links():
    rates = [r for r in RATE if r[4] is not None]
    rows = run(rates=rates)[2]
    assert one(rows, N4, "pick_changed", "", "unit_count") == "0"
    assert one(rows, N2, "newly_linked", "", "unit_count") == "0"
    assert one(rows, N2, "linked_old_predicate", "", "unit_count") == one(rows, N2, "linked_new_predicate", "", "unit_count")


# ---- the disclosure rule --------------------------------------------------------------------------------------------------
def test_a_split_of_a_group_smaller_than_min_n_is_left_out_and_the_group_count_stays():
    rows = story(min_n=10)[2]
    assert one(rows, N2, "newly_linked", "", "unit_count") == "6" and one(rows, N1, "failing_units", "", "unit_count") == "7"
    assert not [r for r in rows if r[1] == "newly_linked_by_oos_cut" or r[1].startswith("pick_") or r[1].startswith("changed_")], "no split of a group of fewer than 10"
    assert not [r for r in rows if r[0] == N3 and r[3] != "unit_count"], "N3: only the counts of the groups"
    assert [r[3] for r in rows if r[0] == N1 and r[1] == "code_null"] == ["unit_count_with_row"], "N1: the NULL-code group (6) returns its count only"


def test_min_n_is_the_threshold_inclusive_and_a_split_follows_its_own_parent():
    rows = story(min_n=6)[2]
    n1 = [r[3] for r in rows if r[0] == N1 and r[1] == "code_null"]
    assert "unit_count_with_row_band_null" in n1 and "unit_count_with_agreeing_row" in n1, "the group has 6 units: 6 >= MIN_N"
    assert "unit_count_with_agreeing_row_band_null" not in n1, "the agreeing group has 5 units: 5 < MIN_N"
    assert "unit_count_equal_x100" in [r[3] for r in rows if r[1] == "pick_before"], "6 already linked units"
    assert not [r for r in rows if r[1] == "changed_before_to_after"], "3 changed picks"
    assert one(rows, N2, "newly_linked_by_oos_cut", "", "unit_count_passes_cut") == "4", "6 newly linked units: 6 >= MIN_N"


# ---- the file itself ------------------------------------------------------------------------------------------------------
def test_the_file_only_reads_and_ends_in_one_query():
    body = F.body_of(SQL_FILE)
    stmts = M.split(body)
    for s in stmts:
        assert re.match(r"(USE (ROLE|WAREHOUSE|DATABASE|SCHEMA)\b|CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD\.LR_STRATEGY\.tmp6_\w+ AS|SELECT)\b", s), s[:80]
    assert not re.search(r"\b(INSERT|UPDATE|DELETE|DROP|ALTER|TRUNCATE|MERGE|GRANT)\b", body, re.I)
    assert stmts[-1].startswith("SELECT") and not any(s.startswith("SELECT") for s in stmts[:-1]), "one result"
    assert not F.run_sql.THEN.search(open(SQL_FILE, encoding="utf-8").read()), "run_sql would read a comment as --then"
    assert [s for s in stmts if s.startswith("USE ")] == [s for s in M.split(F.body_of(SQL_10)) if s.startswith("USE ")], "the same USE lines as 10"
    assert not re.search(r"\bKEY_ID\b", stmts[-1]), "the key never reaches the result"


def test_the_shared_steps_have_the_text_of_05_and_the_rate_rows_and_pick_the_text_of_10():
    def named(path, prefix):
        return {re.match(rf"CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD\.LR_STRATEGY\.{prefix}_(\w+) AS", s).group(1): re.sub(r"\s+", " ", s).replace(f"{prefix}_", "tmp_")
                for s in M.split(F.body_of(path)) if s.startswith("CREATE OR REPLACE TEMPORARY TABLE")}

    a, b = named(SQL_05, "tmp5"), named(SQL_FILE, "tmp6")
    for t in ("pop", "iss", "details", "prodd", "oa3", "oa4"):
        assert a[t] == b[t] and t in b, t
    norm = lambda p: re.sub(r"\s+", " ", F.body_of(p))
    t06, t10 = norm(SQL_FILE), norm(SQL_10)
    rr10 = re.search(r"CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD\.LR_STRATEGY\.tmp10_rr AS SELECT (.*?) FROM IR_PROD\.OASYS\.DATASPER;", t10).group(1)
    rr10 = re.sub(r"-- [^,]*? (?=,|\Z)", "", rr10)
    rr06 = re.search(r"CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD\.LR_STRATEGY\.tmp6_rr AS SELECT (.*?) FROM IR_PROD\.OASYS\.DATASPER;", t06).group(1)
    assert rr06.startswith(rr10), "the rate rows have the build's columns first"
    order = ("ORDER BY R.MINIMUM_PREMIUM_AMT DESC, R.DSPER_PROJ_EFF_DATE DESC, R.DSPER_PROJ_END_DATE DESC NULLS LAST, R.DSPER_REC_ITEM DESC NULLS LAST , R.LINK_N DESC NULLS LAST, "
             "R.DSPER_PROJ_CODE DESC NULLS LAST, R.DSPER_PROJ_CONSLD_DATE DESC NULLS LAST, R.DSPER_PROJ_PREM_BAND DESC NULLS LAST")
    assert re.sub(r"\bR\.", "RATES.", order) in t10, "the build's pick order"
    assert t06.count(order) == 2, "the pick order of the build in both picks"
    assert "AND RATES.DSPER_PROJ_CODE <> 'C'" in t10
    assert "WHERE DSPER_PROJ_CODE <> 'C'" in t06 and "WHERE DSPER_PROJ_CODE IS DISTINCT FROM 'C'" in t06
    assert "AND O.DEPOSIT >= R.MINIMUM_PREMIUM_AMT" in t06 and "AND ISS.DSHIR_PRN_DEPOSIT >= RATES.MINIMUM_PREMIUM_AMT" in t10
    assert "DATEADD('day', -P.HORIZON_DAYS, P.FEED_DATE) AS V2_CUT" in t06 and "90 AS HORIZON_DAYS" in t10 and "90 AS HORIZON_DAYS" in t06


def test_the_columns_read_from_the_v2_table_exist_in_what_builds_it():
    t06, t10 = F.body_of(SQL_FILE), F.body_of(SQL_10)
    assert re.search(r"\bTRANSACTION_FEED_DATE\b", t06) and re.search(r"OA\.TRANSACTION_FEED_DATE\b", t10)
    assert "FROM SSDB_PROD.LR_STRATEGY.nl_scratch_v2" in t06


# ---- the whole path: the recompute reproduces the build ---------------------------------------------------------------------
def test_full_path_the_pick_matches_what_10_builds_on_its_own_made_up_tables():
    """Run 10 on its fixture, then 06 on the same connection: its pick under the build's rows is the band the build wrote,
    and (the fixture has no NULL-code rows) nothing is newly linked and no pick changes."""
    duck, final, built = B.run()
    n = len(built)
    assert n == 9
    # 10's fixture has small band minimums (the amounts are swapped for them): the same swap here
    stmts = prepare(open(SQL_FILE, encoding="utf-8").read(), 1, M.VALUES + VALUES6[-1:])
    for s in stmts[:-1]:
        duck.execute(s)
    rows = [(r[0], r[1], r[2] or "", *r[3:]) for r in duck.execute(stmts[-1]).fetchall()]
    assert int(one(rows, N2, "linked_old_predicate", "", "unit_count")) >= n
    assert one(rows, N2, "newly_linked", "", "unit_count") == "0" and one(rows, N2, "no_longer_linked", "", "unit_count") == "0"
    assert one(rows, N4, "pick_changed", "", "unit_count") == "0"
    same, differ = duck.execute("SELECT count(*) FILTER (WHERE P.rt_pcode IS NOT DISTINCT FROM V.m_band), count(*) FILTER (WHERE P.rt_pcode IS DISTINCT FROM V.m_band) "
                                "FROM tmp6_pick_old P JOIN FDB_C.FSCH_C.T_V2 V ON P.KEY_ID = V.key_a").fetchone()
    assert (same, differ) == (n, 0), (same, differ)
