"""
test_v3_checks.py -- `sql/12_v3_checks.sql` on made-up tables in DuckDB.

The tables are the ones test_master_v3.py builds: the second build's file and the third build's file run on the same made-up data
(33 units in the second table; 35 in the third: the 33 and the two null-code fallback units). The result is checked against values
worked by hand from the units described there. A second, changed copy of the tables checks that the checks do see a difference.
Run: `uv run --no-project --python <venv python> --with duckdb python tests/run_all.py`.
"""
from __future__ import annotations

import os
import re
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.join(ROOT, "tools"))
sys.path.insert(0, os.path.join(ROOT, "tests"))
import test_master_checks as M  # noqa: E402
import test_followups as F  # noqa: E402
import test_master_v3 as V  # noqa: E402

fk = V.fk
_CACHE = {}


def result(min_n=None, duck=None):
    key = ("r", min_n) if duck is None else None
    if key and key in _CACHE:
        return _CACHE[key]
    names, rows = V.run_file(duck or V.pipeline()[0], V.SQL_12, min_n)
    out = (names, [(r[0], r[1], r[2] or "", *r[3:]) for r in rows])
    if key:
        _CACHE[key] = out
    return out


def one(rows, section, item, col, metric):
    got = [r for r in rows if r[:4] == (section, item, col, metric)]
    assert len(got) == 1, f"{(section, item, col, metric)}: {len(got)} rows"
    return got[0][4]


def metrics(rows, section, item, col, prefix=""):
    return {r[3][len(prefix):]: r[4] for r in rows if r[:3] == (section, item, col) and r[3].startswith(prefix)}


# ---- shape ----------------------------------------------------------------------------------------------------------------
def test_the_result_is_five_text_columns_ordered_by_section_with_no_duplicates():
    names, rows = result(1)
    assert names == ["SECTION", "ITEM", "COLUMN_NAME", "METRIC", "VALUE"], names
    assert all(isinstance(c, str) for r in rows for c in r), "all text"
    assert [r[0] for r in rows] == sorted(r[0] for r in rows)
    assert {r[0] for r in rows} == {"W1_RECONCILE", "W2_PICKS", "W3_NEW_COLUMNS", "W4_TREASURY", "W5_OUTCOME_BY_YEAR"}
    assert len({r[:4] for r in rows}) == len(rows)
    assert 150 < len(rows) < 300, len(rows)


def test_the_key_values_never_come_back():
    cells = {c for r in result(1)[1] for c in r}
    assert not (cells & set(V.v3()) | cells & set(V.v2())), "no key value in the result"


def test_the_file_only_reads_and_ends_in_one_result():
    body = F.body_of(V.SQL_12)
    stmts = M.split(body)
    assert all(re.match(r"(USE|CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD\.LR_STRATEGY\.tmp12_\w+ AS|SELECT)\b", s) for s in stmts)
    assert not re.search(r"\b(INSERT|UPDATE|DELETE|DROP|ALTER|TRUNCATE|MERGE|GRANT)\b", body, re.I)
    assert not any(s.startswith("SELECT") for s in stmts[:-1]) and stmts[-1].startswith("SELECT")
    assert "KEY_ID" not in stmts[-1] and "POLICY_NUM" not in stmts[-1], "the key is not in the result query"


# ---- W1 / W2 ----------------------------------------------------------------------------------------------------------------
def test_w1_reconciliation_by_key():
    rows = result(1)[1]
    s = "W1_RECONCILE"
    assert one(rows, s, "v2", fk("POLICY_NUM"), "unit_count") == "33"
    assert one(rows, s, "v3", fk("POLICY_NUM"), "unit_count") == "35"
    assert one(rows, s, "v2", fk("POLICY_NUM"), "unit_count_on_2plus_rows") == "0"
    assert one(rows, s, "in_both", fk("POLICY_NUM"), "unit_count") == "33"
    assert one(rows, s, "only_v3", fk("POLICY_NUM"), "unit_count") == "2"
    assert one(rows, s, "only_v3", fk("INITIAL_ROW_NULL_CODE"), "unit_count_null_code_fallback") == "2"
    assert one(rows, s, "only_v3", fk("INITIAL_ROW_NULL_CODE"), "unit_count_other") == "0"
    assert one(rows, s, "only_v2", fk("POLICY_NUM"), "unit_count") == "0"


def test_w2_the_pick_of_the_units_in_both_tables_is_unchanged():
    rows = result(1)[1]
    s = "W2_PICKS"
    fields = ["POLICY_INITIAL_CREDITING_RATE", "POLICY_RENEWAL_CREDITING_RATE", "POLICY_RENEWAL_CREDITING_RATE_FIRST_HOP", "PREMIUM_BAND_CD",
              "MINIMUM_PREMIUM_AMT", "POLICY_INITIAL_PREMIUM_AMT", "POLICY_OUT_OF_SURRENDER_DATE", "OUT_OF_SURRENDER_ACCOUNT_VALUE", "IN_FORCE_AT_OOS",
              "FIRST_TERMINATION_ON_OR_AFTER_OOS_DATE"]
    for f in fields:
        m = metrics(rows, s, fk(f), fk(f), "unit_count_")
        assert set(m) == {"equal", "different", "both_null", "a_null_only", "b_null_only"}, f
        assert m["different"] == m["a_null_only"] == m["b_null_only"] == "0", (f, m)
        assert int(m["equal"]) + int(m["both_null"]) == 33, (f, m)
    r = lambda f: metrics(rows, s, fk(f), fk(f), "unit_count_")
    assert r("POLICY_RENEWAL_CREDITING_RATE")["both_null"] == "9" and r("POLICY_RENEWAL_CREDITING_RATE")["equal"] == "24"  # N1 and the 8 Treasury units: no chain
    assert r("PREMIUM_BAND_CD")["equal"] == "33"
    assert r("OUT_OF_SURRENDER_ACCOUNT_VALUE")["equal"] == "1" and r("IN_FORCE_AT_OOS")["both_null"] == "2"
    assert one(rows, s, "in_both_null_code_pick", fk("INITIAL_ROW_NULL_CODE"), "unit_count") == "0"


def test_w2_and_w1_see_a_changed_pick_a_missing_unit_and_a_duplicated_unit():
    duck = V.pipeline(fresh=True)[0]
    duck.execute("UPDATE FDB_C.FSCH_C.T_V3 SET m_band = 'ZZ', m_rate0 = m_rate0 + 1, m_nullcode = 1 WHERE key_a = 'X0000004'")
    duck.execute("UPDATE FDB_C.FSCH_C.T_V3 SET m_rate1 = NULL WHERE key_a = 'N0000002'")  # a rate in the second table, none in the third
    duck.execute("DELETE FROM FDB_C.FSCH_C.T_V3 WHERE key_a = 'X0000006'")
    duck.execute("INSERT INTO FDB_C.FSCH_C.T_V3 SELECT * FROM FDB_C.FSCH_C.T_V3 WHERE key_a = 'X0000007'")
    rows = result(1, duck)[1]
    s = "W2_PICKS"
    band = metrics(rows, s, fk("PREMIUM_BAND_CD"), fk("PREMIUM_BAND_CD"), "unit_count_")
    assert band["different"] == "1" and band["equal"] == "31", band  # 32 units in both: X0000006 is gone
    assert metrics(rows, s, fk("POLICY_INITIAL_CREDITING_RATE"), fk("POLICY_INITIAL_CREDITING_RATE"), "unit_count_")["different"] == "1"
    ren = metrics(rows, s, fk("POLICY_RENEWAL_CREDITING_RATE"), fk("POLICY_RENEWAL_CREDITING_RATE"), "unit_count_")
    assert ren["b_null_only"] == "1", ren
    assert one(rows, s, "in_both_null_code_pick", fk("INITIAL_ROW_NULL_CODE"), "unit_count") == "1"
    assert one(rows, "W1_RECONCILE", "in_both", fk("POLICY_NUM"), "unit_count") == "32"
    assert one(rows, "W1_RECONCILE", "only_v2", fk("POLICY_NUM"), "unit_count") == "1"
    assert one(rows, "W1_RECONCILE", "v3", fk("POLICY_NUM"), "unit_count_on_2plus_rows") == "1"
    assert one(rows, "W1_RECONCILE", "v3", fk("POLICY_NUM"), "unit_count") == "34"  # 35 minus the deleted unit; the duplicated unit counts once


# ---- W3 ---------------------------------------------------------------------------------------------------------------------
def test_w3_counts_of_every_new_column_and_flag():
    rows = result(1)[1]
    s = "W3_NEW_COLUMNS"
    flags = lambda f: metrics(rows, s, fk(f), fk(f), "unit_count_")
    assert flags("INITIAL_ROW_NULL_CODE") == {"1": "2", "0": "33", "null": "0"}
    assert flags("IN_FORCE_AT_OOS") == {"1": "31", "0": "2", "null": "2"}  # not in force: U1 and O10; unknown: the undated unit of the second build's data and O11
    pre = flags("OOS_BEFORE_2021")
    assert pre["1"] == "25" and pre["0"] == "10" and pre["null"] == "0"  # OOS from 2022 on: U4, X units (7), B2, C1
    assert flags("TSY_AT_TERM_INTERPOLATED") == {"1": "2", "0": "5", "null": "28"}  # terms 4, 6 / 3 (twice), 5, 7, 10 / the rest
    assert flags("LAPSE_90") == {"1": "5", "0": "26", "null": "4"}  # O1 O3 O4 O5 O6
    assert flags("EXCHANGE_90") == {"1": "1", "0": "30", "null": "4"}  # O3
    assert flags("CASH_90") == {"1": "3", "0": "28", "null": "4"}  # O1 O4 O6
    assert flags("DEATH_90") == {"1": "1", "0": "30", "null": "4"}
    assert flags("ANNUIT_90") == {"1": "1", "0": "30", "null": "4"}
    days = flags("DAYS_TO_FIRST_TERM_AFTER_OOS")
    assert days == {"null": "23", "negative": "0", "0_to_90": "10", "91_plus": "2"}  # day 91: O2, O13
    c = lambda m: one(rows, s, "consistency", [r[2] for r in rows if r[:2] == (s, "consistency") and r[3] == m][0], m)
    assert c("unit_count_lapse_not_exchange_or_cash") == "1"  # O5: R with distribution code 6
    assert c("unit_count_exchange_and_cash") == "0" and c("unit_count_outcome_set_not_in_force") == "0"
    assert c("unit_count_outcome_null_in_force") == "0" and c("unit_count_days_negative") == "0"


def test_w3_the_consistency_counts_see_a_broken_row():
    duck = V.pipeline(fresh=True)[0]
    duck.execute("UPDATE FDB_C.FSCH_C.T_V3 SET m_l90 = 1, m_x90 = 1, m_c90 = 1 WHERE key_a = 'O0000010'")  # not in force, flags set, exchange and cash
    duck.execute("UPDATE FDB_C.FSCH_C.T_V3 SET m_d90 = NULL WHERE key_a = 'O0000009'")  # in force, a flag null
    duck.execute("UPDATE FDB_C.FSCH_C.T_V3 SET m_days = -3 WHERE key_a = 'O0000001'")
    rows = result(1, duck)[1]
    c = lambda m: [r[4] for r in rows if r[:2] == ("W3_NEW_COLUMNS", "consistency") and r[3] == m]
    assert c("unit_count_exchange_and_cash") == ["1"] and c("unit_count_outcome_set_not_in_force") == ["1"]
    assert c("unit_count_outcome_null_in_force") == ["1"] and c("unit_count_days_negative") == ["1"]


# ---- W4 ---------------------------------------------------------------------------------------------------------------------
def test_w4_treasury_series_nulls_lag_and_terms():
    rows = result(1)[1]
    s = "W4_TREASURY"
    tcol = fk("TIME_INDEX")
    assert one(rows, s, "series", tcol, "row_count") == "13" and one(rows, s, "series", tcol, "distinct_count") == "12"
    assert one(rows, s, "series", tcol, "min_date") == "2012-05-31" and one(rows, s, "series", tcol, "max_date") == "2022-06-01"
    assert one(rows, s, "series", tcol, "date_count_on_2plus_rows") == "1" and one(rows, s, "series", tcol, "row_count_null") == "0"
    nulls = {m: one(rows, s, "series", fk(f"MATURITY_{m}"), "row_count_null") for m in ("1Y", "3Y", "5Y", "7Y", "10Y")}
    assert nulls == {"1Y": "0", "3Y": "0", "5Y": "0", "7Y": "1", "10Y": "1"}
    for m in ("1Y", "3Y", "5Y", "7Y", "10Y"):
        assert one(rows, s, "nulls", fk(f"TSY_{m}_AT_OOS"), "unit_count_null") == "0"
        assert one(rows, s, "nulls", fk(f"TSY_{m}_AT_ISSUE"), "unit_count_null") == "1", m  # the unit issued before the first series date
    assert one(rows, s, "nulls", fk("TSY_AT_TERM_AT_OOS"), "unit_count_null") == "28"
    lag = lambda which, col: metrics(rows, s, f"lag_{which}", col, "unit_count_days_")
    assert lag("oos_date", fk("POLICY_OUT_OF_SURRENDER_DATE")) == {"0": "8", "1_3": "23", "4_7": "0", "8_plus": "4", "no_series_row": "0"}
    assert lag("issue_date", fk("POLICY_ISSUE_DATE"))["no_series_row"] == "1"
    by = metrics(rows, s, "by_term", fk("SURRENDER_CHARGE_PERIOD"), "unit_count_term_")
    assert by == {"1": "27", "2": "1", "3": "2", "4": "1", "5": "1", "6": "1", "7": "1", "10": "1"}
    nul = metrics(rows, s, "by_term", fk("TSY_AT_TERM_AT_OOS"), "unit_count_term_")
    assert nul == {"1_yield_null": "27", "2_yield_null": "1", "3_yield_null": "0", "4_yield_null": "0", "5_yield_null": "0",
                   "6_yield_null": "0", "7_yield_null": "0", "10_yield_null": "0"}


# ---- W5 + the disclosure rule -------------------------------------------------------------------------------------------------
def test_w5_outcome_counts_by_oos_year():
    rows = result(1)[1]
    s, col = "W5_OUTCOME_BY_YEAR", fk("POLICY_OUT_OF_SURRENDER_DATE")
    y = lambda year: metrics(rows, s, str(year), col)
    assert y(2020) == {"unit_count": "22", "in_force_unit_count": "18", "lapse_90_count": "5", "exchange_90_count": "1", "cash_90_count": "3",
                       "death_90_count": "1", "annuit_90_count": "1"}
    assert y(2022)["unit_count"] == "8" and y(2022)["lapse_90_count"] == "0"
    assert sorted({r[1] for r in rows if r[0] == s}) == ["2012", "2018", "2019", "2020", "2021", "2022", "2026"]


def test_a_year_under_the_minimum_returns_its_counts_only_and_hides_the_table_wide_outcome_counts():
    rows = result()[1]  # MIN_N 10: only 2020 (18 in force) has outcome counts
    s, col = "W5_OUTCOME_BY_YEAR", fk("POLICY_OUT_OF_SURRENDER_DATE")
    assert set(metrics(rows, s, "2020", col)) == {"unit_count", "in_force_unit_count", "lapse_90_count", "exchange_90_count", "cash_90_count", "death_90_count", "annuit_90_count"}
    for year in (2012, 2018, 2019, 2021, 2022, 2026):
        assert set(metrics(rows, s, str(year), col)) == {"unit_count", "in_force_unit_count"}, year
    flags = {r[1] for r in rows if r[0] == "W3_NEW_COLUMNS"}
    assert not (flags & {fk("LAPSE_90"), fk("EXCHANGE_90"), fk("CASH_90"), fk("DEATH_90"), fk("ANNUIT_90")}), "a table-wide outcome count would give the small years back by subtraction"
    assert {fk("INITIAL_ROW_NULL_CODE"), fk("OOS_BEFORE_2021"), fk("IN_FORCE_AT_OOS"), fk("TSY_AT_TERM_INTERPOLATED")} <= flags
    assert one(rows, "W1_RECONCILE", "in_both", fk("POLICY_NUM"), "unit_count") == "33", "counts of units stay"
