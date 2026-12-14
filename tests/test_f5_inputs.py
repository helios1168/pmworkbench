"""
test_f5_inputs.py -- `tools/f5_inputs.SQL_DATA` in DuckDB on made-up tables (real column names, made-up table names, as test_batch4.py does).

The one SELECT is run on: the v5 table (t5, the eligible and the excluded units), issue transactions, details, hold schedules, POLICY_INFO / PRODUCT_INFO,
asset snapshots and the Treasury series. Units are named by their COHORT value. Shims: TRY_TO_DATE, DATEADD('day' / 'month').
Plans (company CO1, term 3 unless noted): PA "ALPHA 1" (the issues below), PB "ALPHA 2" (issues, plan row repeated), PC "ALPHA 3 MVA", PD "ALPHA 4" (term 5),
PE "BETA 1", PW "ALPHA 9" (policies of the excluded writer), PH (issues of policies outside the population); CO2: PX "ALPHA 5". PN, PQ, PU, ... have units, no issues.
Decision month December 2025 (units with OOS in January 2026, decision 2025-12-14); issues, rate in percent (eff / processed):
  PA tier 0:      i1 4.0 (12-02 / 12-13, repeated details row), i2 6.0 (12-14 / 12-12), i7 8.0 (12-08 / 12-09; its second row, eff 12-20, is dropped by the date
                  filter BEFORE the one-per-policy pick); not counted: 11-30, eff 12-15, eff 12-16 processed 12-10, eff 12-10 processed 12-15, no process date, no rate, a TRM row
  PA tier 100000: i6 5.0 (150000, 12-05 / 12-14 = the cutoff day), i12 7.0 (exactly 100000);  PA tier 250000: i14 1.0 (exactly 250000)
  PB tier 0:      9 20.0 and 21.0 (repeated plan row), so a pooled median (8.0 over PA and PB) differs from the median of medians
  PM "DELTA 2": one issue key in two months, 0.30 (12-03 / 12-04) and 0.31 (01-06 / 01-07): each month keeps its own row
  PC / PD / PE / PX / PH / PW: other MVA flag / term / first word / company / no description / excluded writer: never in a sister pool
  January 2026: PA 7.7 (01-05 / 01-06)
Treasury: 2025-12-12 and 2025-12-14 (two rows, a 3y value missing so carried; the larger 1y is kept), 2025-12-15 (future), 2026-01-02; first date 2025-12-12.
Run: `uv run --no-project --python <venv python> --with duckdb --with statsmodels --with scipy python tests/run_all.py -k test_f5_inputs`.
What DuckDB cannot prove about the work database: MEDIAN / QUALIFY / CTE alias handling on Snowflake, DATEADD / DATE_TRUNC result types, the table contents.
"""
from __future__ import annotations

import os
import re
import sys
from datetime import date

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "tools"))
sys.path.insert(0, HERE)
import batch5  # noqa: E402
import f5_inputs  # noqa: E402
import fit_e  # noqa: E402
import test_master_checks as M  # noqa: E402

D = date
COLUMNS = ["POLICY_OUT_OF_SURRENDER_DATE", "DECISION_DATE", "TRANSACTION_FEED_DATE", "LAPSE_90", "SURRENDER_CHARGE_PERIOD", "POLICY_RENEWAL_CREDITING_RATE",
           "IG_EFF", "CMP_SHORT_NAME", "Q_NQ_IND", "INITIAL_ROW_NULL_CODE", "DIST_CH", "PROD_DESC_SHORT", "AGEBAND", "COHORT", "AV_ASOF", "AV_DATE",
           "OUT_OF_SURRENDER_ACCOUNT_VALUE", "T1", "TK", "TSY_DATE", "NB", "MATCH_LEVEL", "N_ISSUE", "LAST_ISSUE_DATE", "LAST_PROCESS_DATE"]
TABLES = {"SSDB_PROD.LR_STRATEGY.nl_scratch_v5": "t5", "IR_PROD.OASYS.DATASHIR": "t_shir", "IR_PROD.OASYS.DATASMAR": "t_smar",
          "IR_PROD.OASYS.DATASPLR": "t_splr", "LIFE_PROD.LIF_MURKYLAKE.POLICY_INFO": "t_pi", "LIFE_PROD.LIF_MURKYLAKE.PRODUCT_INFO": "t_pr",
          "LIFE_PROD.LIF_MURKYLAKE.ASSET_INFO": "t_ai", "SSDB_PROD.LR_STRATEGY.TSR_YIELD_CURVE_DAILY": "t_tsy"}
OOS = D(2026, 1, 20)
FEED = D(2026, 11, 24)
_CACHE = {}


def to_duck(sql):
    for real, fake in TABLES.items():
        sql = sql.replace(real, fake)
    assert not re.search(r"SSDB_PROD|IR_PROD|LIFE_PROD", sql)  # every table was swapped
    sql = re.sub(r"DATEADD\(\s*'day'\s*,", "ADD_DAYS(", sql)  # shim
    return re.sub(r"DATEADD\(\s*'month'\s*,", "ADD_MONTHS(", sql)  # shim


def excluded_writer():
    """The writer of the description-population exclusion, taken from the checked-in SQL (never written in Python)."""
    return re.search(r"NOT IN \('([^']+)'\)", f5_inputs.WRITER_PREDICATE).group(1)


def key(name):
    return f"{name:_<8}"  # the made-up record key of a unit: eight characters, never a value of any output column


def ymd(d):
    return d.year * 10000 + d.month * 100 + d.day if d else None


def build():
    import duckdb

    duck = duckdb.connect()
    M.shim(duck)
    duck.execute("CREATE MACRO ADD_DAYS(n, d) AS CAST(d + to_days(CAST(n AS INTEGER)) AS DATE)")
    duck.execute("CREATE MACRO ADD_MONTHS(n, d) AS CAST(d + to_months(CAST(n AS INTEGER)) AS DATE)")
    S, X = "VARCHAR", "DOUBLE"
    duck.execute("CREATE TABLE t5 (POLICY_NUM VARCHAR, POLICY_OUT_OF_SURRENDER_DATE DATE, TRANSACTION_FEED_DATE DATE, LAPSE_90 INTEGER, SURRENDER_CHARGE_PERIOD INTEGER, "
                 "POLICY_RENEWAL_CREDITING_RATE DOUBLE, IG_EFF DOUBLE, CMP_SHORT_NAME VARCHAR, Q_NQ_IND VARCHAR, INITIAL_ROW_NULL_CODE INTEGER, DIST_CH VARCHAR, "
                 "PROD_DESC_SHORT VARCHAR, cohort_test VARCHAR, OUT_OF_SURRENDER_ACCOUNT_VALUE DOUBLE, ISSUING_COMPANY VARCHAR, PLAN_CD VARCHAR, OWNER_DATE_OF_BIRTH DATE, "
                 "IN_FORCE_AT_OOS INTEGER, OOS_BEFORE_2021 INTEGER)")
    duck.execute(f"CREATE TABLE t_shir (DSHIR_REC_POL_NUMB {S}, DSHIR_FUNCTION {S}, DSHIR_REC_ITEM INTEGER, DSHIR_EFFECTIVE_DATE BIGINT, DSHIR_PROCESS_DATE BIGINT, "
                 f"DSHIR_RATE_EFF_DATE BIGINT, DSHIR_INT_RATE {X}, DSHIR_PRN_DEPOSIT {X})")
    duck.execute(f"CREATE TABLE t_smar (DSMAR_REC_POL_NUMB {S}, DSMAR_REC_COMPANY {S}, DSMAR_PLAN {S})")
    duck.execute(f"CREATE TABLE t_splr (DSPLR_REC_COMPANY {S}, DSPLR_REC_PLAN {S}, " + ", ".join(f"DSPLR_SURR_CHARGE_{i} INTEGER" for i in range(1, 18)) + ")")
    duck.execute(f"CREATE TABLE t_pi (POLICY_NUM {S}, PROD_DESC_CD {S}, PLAN_CD {S}, SOURCE_ID {S}, ORIG_WRITING_CBD_NAME {S}, POLICY_ISSUE_DTE DATE)")
    duck.execute(f"CREATE TABLE t_pr (PROD_DESC_CD {S}, PLAN_CD {S}, PRODUCT_LINE_DESC {S}, PROD_DESC {S}, PROD_DESC_SHORT {S})")
    duck.execute(f"CREATE TABLE t_ai (POLICY_NUM {S}, RESERVE_VALUATION_DTE DATE, TOTAL_CASH_VALUE {X})")
    duck.execute(f"CREATE TABLE t_tsy (TIME_INDEX DATE, MATURITY_1Y {X}, MATURITY_3Y {X}, MATURITY_5Y {X}, MATURITY_7Y {X}, MATURITY_10Y {X})")

    ins = lambda t, row: duck.execute(f"INSERT INTO {t} VALUES ({', '.join('?' * len(row))})", list(row))
    sched = lambda term: [5] * term + [0] * (17 - term)
    plans = {"PA": ("CO1", "ALPHA 1", 3), "PB": ("CO1", "ALPHA 2", 3), "PC": ("CO1", "ALPHA 3 MVA", 3), "PD": ("CO1", "ALPHA 4", 5), "PE": ("CO1", "BETA 1", 3),
             "PW": ("CO1", "ALPHA 9", 3), "PM": ("CO1", "DELTA 2", 3), "PH": ("CO1", "ALPHA 8", 3), "PX": ("CO2", "ALPHA 5", 3)}
    for p, (co, short, term) in plans.items():
        ins("t_splr", (co, p, *sched(term)))
        ins("t_pr", ("C" + p, p, "FIXED", "PLAIN", short))
    ins("t_splr", ("CO1", "PB", *sched(3)))  # the plan row repeated
    n = [0]

    def issue(plan, eff, proc, rate, prem, key=None, writer="WOK", pop=True, dup_det=False, kind="ISS", item=1):
        if key is None:
            n[0] += 1
            key = f"I{n[0]:07d}"
            ins("t_smar", (key, plans[plan][0], plan))
            if dup_det:
                ins("t_smar", (key, plans[plan][0], plan))
            if pop:
                ins("t_pi", (key, "C" + plan, plan, "OASYS", writer, D(2020, 1, 1)))
        ins("t_shir", (key, kind, item, ymd(eff), ymd(proc), 0, rate, prem))
        return key

    issue("PA", D(2025, 12, 2), D(2025, 12, 13), 0.04, 50, dup_det=True)
    issue("PA", D(2025, 12, 14), D(2025, 12, 12), 0.06, 50)
    k7 = issue("PA", D(2025, 12, 8), D(2025, 12, 9), 0.08, 50)
    issue("PA", D(2025, 12, 20), D(2025, 12, 20), 0.99, 50, key=k7, item=2)  # a later row of i7: out of the filter
    issue("PA", D(2025, 11, 30), D(2025, 11, 30), 0.97, 50)
    issue("PA", D(2025, 12, 15), D(2025, 12, 15), 0.99, 50)
    issue("PA", D(2025, 12, 10), D(2025, 12, 15), 0.98, 50)  # backdated: processed after the cutoff
    issue("PA", D(2025, 12, 16), D(2025, 12, 10), 0.96, 50)  # processed early, effective after day 14
    ins("t_shir", ("I9999999", "ISS", 1, 20251204, None, 0, 0.90, 50))  # no process date
    ins("t_smar", ("I9999999", "CO1", "PA"))
    issue("PA", D(2025, 12, 4), D(2025, 12, 4), None, 50)  # no rate
    issue("PA", D(2025, 12, 5), D(2025, 12, 14), 0.05, 150000)
    issue("PA", D(2025, 12, 11), D(2025, 12, 12), 0.07, 100000)
    issue("PA", D(2025, 12, 9), D(2025, 12, 9), 0.01, 250000)
    issue("PA", D(2025, 12, 9), D(2025, 12, 9), 0.55, 50, kind="TRM")  # not an issue transaction
    issue("PB", D(2025, 12, 6), D(2025, 12, 6), 0.20, 50)
    issue("PB", D(2025, 12, 12), D(2025, 12, 13), 0.21, 50)
    for plan, rate in (("PC", 0.50), ("PD", 0.51), ("PE", 0.52), ("PX", 0.53)):
        issue(plan, D(2025, 12, 6), D(2025, 12, 6), rate, 50)
    issue("PH", D(2025, 12, 6), D(2025, 12, 6), 0.70, 50, pop=False)
    issue("PW", D(2025, 12, 6), D(2025, 12, 6), 0.02, 50, writer=excluded_writer())
    km = issue("PM", D(2025, 12, 3), D(2025, 12, 4), 0.30, 50)  # the same key in the next month: a later month never evicts an earlier one
    issue("PM", D(2026, 1, 6), D(2026, 1, 7), 0.31, 50, key=km)
    issue("PA", D(2026, 1, 5), D(2026, 1, 6), 0.077, 50)

    for r in [(D(2025, 12, 12), 4.0, 4.2, 4.4, 4.6, 5.0), (D(2025, 12, 14), 4.1, None, 4.5, 4.7, 5.1), (D(2025, 12, 14), 3.0, None, None, None, None),
              (D(2025, 12, 15), 9.9, 9.9, 9.9, 9.9, 9.9), (D(2026, 1, 2), 3.9, 3.7, 3.8, 3.85, 4.0)]:
        ins("t_tsy", r)

    def unit(name, plan, short, term=3, oos=OOS, dob=None, snaps=(), co="CO1", inforce=1, pre21=0, av_oos=777.0, **_):
        ins("t5", (key(name), oos, FEED, 1, term, 5.5, 0.5, "CMP", "Q", 0, "CH", short, name, av_oos, co, plan, dob, inforce, pre21))
        for d, v in snaps:
            ins("t_ai", (key(name), d, v))

    # name: (plan, description, term, oos, dob, snapshots (date, cash), expected values)
    U = {}
    S1 = [(D(2025, 12, 1), 60.0)]
    U["u1"] = (dict(plan="PA", short="ALPHA 1", snaps=[(D(2025, 11, 30), 50.0), (D(2025, 12, 10), 30.0), (D(2025, 12, 10), 30.0), (D(2025, 12, 15), 150000.0)]),
               dict(AV_ASOF=60.0, AV_DATE=D(2025, 12, 10), NB=6.0, MATCH_LEVEL=1, N_ISSUE=3, LAST_ISSUE_DATE=D(2025, 12, 14), LAST_PROCESS_DATE=D(2025, 12, 13),
                    DECISION_DATE=D(2025, 12, 14), T1=4.1, TK=4.2, TSY_DATE=D(2025, 12, 14), AGEBAND="missing"))
    U["u2"] = (dict(plan="PA", short="ALPHA 1", snaps=[(D(2025, 12, 5), 50.0), (D(2025, 12, 14), 150000.0)]),
               dict(AV_ASOF=150000.0, AV_DATE=D(2025, 12, 14), NB=6.0, MATCH_LEVEL=1, N_ISSUE=2, LAST_ISSUE_DATE=D(2025, 12, 11), LAST_PROCESS_DATE=D(2025, 12, 14)))
    U["u3"] = (dict(plan="PQ", short="ALPHA 6", snaps=S1),
               dict(NB=8.0, MATCH_LEVEL=2, N_ISSUE=5, LAST_ISSUE_DATE=D(2025, 12, 14), LAST_PROCESS_DATE=D(2025, 12, 13)))  # pooled, not a median of medians
    U["u4"] = (dict(plan="PQ", short="ALPHA 6"), dict(AV_ASOF=None, AV_DATE=None, NB=None, MATCH_LEVEL=0, N_ISSUE=0, LAST_ISSUE_DATE=None, LAST_PROCESS_DATE=None))
    U["u5"] = (dict(plan="PU", short="ZETA 1", snaps=S1), dict(NB=None, MATCH_LEVEL=0, N_ISSUE=0))
    U["u6"] = (dict(plan="PQ", short="ALPHA 6", snaps=[(D(2025, 12, 1), 250000.0)]), dict(NB=1.0, MATCH_LEVEL=2, N_ISSUE=1))  # 250000 is in its tier
    U["u6b"] = (dict(plan="PQ", short="ALPHA 6", snaps=[(D(2025, 12, 1), 249999.99)]), dict(NB=6.0, MATCH_LEVEL=2, N_ISSUE=2))
    U["u7"] = (dict(plan="PQ", short="ALPHA 6", snaps=[(D(2025, 12, 1), -5.0)]), dict(AV_ASOF=-5.0, NB=None, MATCH_LEVEL=0, N_ISSUE=0))  # no tier
    U["u8"] = (dict(plan="PQ", short=None, snaps=S1), dict(NB=None, MATCH_LEVEL=0, N_ISSUE=0))  # no description: no sister
    U["u9"] = (dict(plan="PB", short="ALPHA 2", snaps=[(D(2025, 12, 1), 150000.0)]), dict(NB=6.0, MATCH_LEVEL=2, N_ISSUE=2))  # own plan has no such tier
    U["u10"] = (dict(plan="PA", short="ALPHA 1", oos=D(2026, 2, 10), snaps=[(D(2025, 12, 31), 50.0), (D(2026, 1, 14), 70.0), (D(2026, 1, 15), 999999.0)]),
                dict(AV_ASOF=70.0, AV_DATE=D(2026, 1, 14), DECISION_DATE=D(2026, 1, 14), NB=7.7, MATCH_LEVEL=1, N_ISSUE=1, T1=3.9, TK=3.7, TSY_DATE=D(2026, 1, 2)))
    U["u11"] = (dict(plan="PA", short="ALPHA 1", oos=D(2026, 1, 1), snaps=[(D(2025, 12, 13), 60.0)]), dict(DECISION_DATE=D(2025, 12, 14), NB=6.0, N_ISSUE=3))
    U["u12"] = (dict(plan="PA", short="ALPHA 1", oos=D(2025, 12, 31), snaps=[(D(2025, 11, 14), 60.0)]),
                dict(DECISION_DATE=D(2025, 11, 14), NB=None, MATCH_LEVEL=0, T1=None, TK=None, TSY_DATE=None))  # no November issue, before the first Treasury date
    U["u13"] = (dict(plan="PT4", short="GAMMA 1", term=4), dict(T1=4.1, TK=4.35))
    U["u14"] = (dict(plan="PT5", short="GAMMA 1", term=5), dict(TK=4.5))
    U["u15"] = (dict(plan="PT6", short="GAMMA 1", term=6), dict(TK=4.6))
    U["u16"] = (dict(plan="PT7", short="GAMMA 1", term=7), dict(TK=4.7))
    U["u17"] = (dict(plan="PT8", short="GAMMA 1", term=8), dict(TK=None))
    U["u18"] = (dict(plan="PN", short="DELTA 2", snaps=S1), dict(NB=30.0, MATCH_LEVEL=2, N_ISSUE=1, LAST_ISSUE_DATE=D(2025, 12, 3)))  # December row of the key
    U["u19"] = (dict(plan="PN", short="DELTA 2", oos=D(2026, 2, 10), snaps=S1), dict(NB=31.0, MATCH_LEVEL=2, N_ISSUE=1, LAST_ISSUE_DATE=D(2026, 1, 6)))
    U["a1"] = (dict(plan="PU", short="ZETA 1", dob=D(1956, 1, 21)), dict(AGEBAND="3_65_to_69"))  # 69 the day before the birthday
    U["a2"] = (dict(plan="PU", short="ZETA 1", dob=D(1956, 1, 20)), dict(AGEBAND="4_70_to_74"))
    U["a3"] = (dict(plan="PU", short="ZETA 1", dob=D(1950, 3, 1)), dict(AGEBAND="5_75_to_79"))
    U["a4"] = (dict(plan="PU", short="ZETA 1", dob=D(2000, 1, 1)), dict(AGEBAND="1_lt_60"))
    U["a5"] = (dict(plan="PU", short="ZETA 1", dob=D(1963, 1, 20)), dict(AGEBAND="2_60_to_64"))
    U["a6"] = (dict(plan="PU", short="ZETA 1", dob=D(1930, 1, 1)), dict(AGEBAND="6_80_plus"))
    X = {"x1": dict(inforce=0), "x2": dict(pre21=1), "x3": dict(term=10), "x4": dict(inforce=None)}
    for name, (kw, _) in U.items():
        unit(name, **kw)
    for name, kw in X.items():
        unit(name, plan="PA", short="ALPHA 1", snaps=S1, **kw)
    return duck, U


def pull():
    if "p" not in _CACHE:
        duck, U = build()
        cur = duck.execute(to_duck(f5_inputs.SQL_DATA))
        names = [c[0] for c in cur.description]
        _CACHE["p"] = (names, [dict(zip(names, r)) for r in cur.fetchall()], U)
    return _CACHE["p"]


def near(a, b):
    return (a is None and b is None) or (a is not None and b is not None and abs(a - b) < 1e-9)


def test_one_select_of_ctes_no_ddl_and_only_the_contract_columns():
    sql = f5_inputs.SQL_DATA
    assert sql.lstrip().startswith("WITH") and ";" not in sql
    assert not re.search(r"\b(CREATE|INSERT|DROP|ALTER|UPDATE|DELETE|USE)\b", sql, re.I)
    assert "SELECT *" not in sql.upper()
    names, rows, U = pull()
    assert names == COLUMNS  # exact columns, exact order, no key, no birth date
    assert "POLICY_NUM" not in names and "OWNER_DATE_OF_BIRTH" not in names


def test_the_rows_are_the_eligible_units_once_each_and_no_key_value_is_returned():
    names, rows, U = pull()
    assert sorted(r["COHORT"] for r in rows) == sorted(U)  # x1 .. x4 (not in force, before 2021, term 10, unknown) are out; every other unit stays
    cells = {str(v) for r in rows for v in r.values() if v is not None}
    assert not cells & {key(u) for u in U}


def test_decision_date_matches_prices_treasury_and_age_band_by_hand():
    names, rows, U = pull()
    by = {r["COHORT"]: r for r in rows}
    for name, (_, exp) in U.items():
        for col, want in exp.items():
            got = by[name][col]
            assert (near(got, want) if want is None or isinstance(want, float) else got == want), (name, col, got, want)


def test_pass_through_columns_and_the_opening_value_are_unchanged():
    r = {x["COHORT"]: x for x in pull()[1]}["u1"]
    assert (r["POLICY_OUT_OF_SURRENDER_DATE"], r["TRANSACTION_FEED_DATE"], r["LAPSE_90"], r["SURRENDER_CHARGE_PERIOD"], r["POLICY_RENEWAL_CREDITING_RATE"], r["IG_EFF"]) \
        == (OOS, FEED, 1, 3, 5.5, 0.5)
    assert (r["CMP_SHORT_NAME"], r["Q_NQ_IND"], r["INITIAL_ROW_NULL_CODE"], r["DIST_CH"], r["PROD_DESC_SHORT"], r["OUT_OF_SURRENDER_ACCOUNT_VALUE"]) \
        == ("CMP", "Q", 0, "CH", "ALPHA 1", 777.0)
    assert r["DECISION_DATE"] < r["POLICY_OUT_OF_SURRENDER_DATE"] < r["TRANSACTION_FEED_DATE"]


def test_nothing_after_the_decision_date_is_used():
    by = {r["COHORT"]: r for r in pull()[1]}
    for r in by.values():
        for col in ("AV_DATE", "TSY_DATE", "LAST_PROCESS_DATE"):
            assert r[col] is None or r[col] <= r["DECISION_DATE"], (r["COHORT"], col)
        assert r["LAST_ISSUE_DATE"] is None or r["LAST_ISSUE_DATE"] <= r["DECISION_DATE"]
    assert by["u1"]["AV_ASOF"] != 150000.0 and by["u1"]["T1"] != 9.9  # the later snapshot and the 12-15 Treasury row
    assert by["u2"]["NB"] != 99.0 and by["u1"]["NB"] != 99.0 and by["u1"]["N_ISSUE"] == 3  # day 15, the backdated issue and the second row of i7 never count


def test_the_age_band_is_fit_es_text():
    one = lambda t: " ".join(t.split())
    case = f5_inputs.SQL_DATA[f5_inputs.SQL_DATA.index("CASE WHEN T.AGE_Y IS NULL"):].split(" AS AGEBAND")[0].replace("T.AGE_Y", "AGE_Y")
    assert one(case) in one(fit_e.SQL_TAIL)


def test_the_writer_predicate_is_the_one_line_of_the_checked_in_v5_sql():
    with open(f5_inputs.V5_SQL, encoding="utf-8") as f:
        lines = [x.strip() for x in f if "POL.ORIG_WRITING_CBD_NAME NOT IN" in x]
    assert len(lines) == 1 and lines[0] == "AND " + f5_inputs.WRITER_PREDICATE
    assert f5_inputs.SQL_DATA.count(f5_inputs.WRITER_PREDICATE) == 1
    assert excluded_writer() in f5_inputs.WRITER_PREDICATE
    by = {r["COHORT"]: r for r in pull()[1]}
    assert near(by["u3"]["NB"], 8.0)  # PW's 2.0 would move the pooled median to 7.0


def test_a_later_month_does_not_evict_the_same_issue_of_an_earlier_month():
    by = {r["COHORT"]: r for r in pull()[1]}
    assert near(by["u18"]["NB"], 30.0) and near(by["u19"]["NB"], 31.0)  # one key, December 0.30 and January 0.31, each priced in its own month


def test_pull_feeds_batch5_prepare_with_no_findings():
    """The actual DuckDB output (the contract columns, nothing else) goes through batch5.prepare: DECISION_DATE equals the pricing cutoff of the OOS month."""
    import pandas as pd

    names, rows, U = pull()
    ck = batch5.Checks()
    d = batch5.prepare(pd.DataFrame(rows, columns=names), ck)
    assert d is not None and len(d) == len(rows)
    assert not any(ck.n.values()), ck.lines  # no fatal, no core, no warning
    assert (d["DECISION_DATE"] == d["CUTOFF"]).all()


if __name__ == "__main__":
    import traceback

    bad = 0
    for k, fn in sorted(vars().items()):
        if k.startswith("test_") and callable(fn):
            try:
                fn()
                print("PASS", k)
            except Exception:
                bad += 1
                print("FAIL", k)
                traceback.print_exc()
    sys.exit(1 if bad else 0)
