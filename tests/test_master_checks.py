"""
test_master_checks.py -- `sql/02_master_checks.sql` on made-up tables in DuckDB.

Tokens are filled from a FAKE names map (neutral made-up names, same fill code as tools/run_sql.py), the file is run
statement by statement and its last result is checked against values worked by hand from the small tables below.
DuckDB needs `duckdb` (not in the work-machine venv): run `uvx --with duckdb python tests/run_all.py`.

Snowflake things DuckDB cannot run, and what stands in for them:
  - TRY_TO_DATE(x, 'YYYYMMDD'): SHIM, a macro (TRY_STRPTIME with a fixed %Y%m%d; the format argument is ignored).
  - DATEADD(YEAR, n, d): SHIM, the text is rewritten to ADD_YEARS(n, d), a macro (DuckDB cannot take the bare YEAR).
  - <database>.INFORMATION_SCHEMA.COLUMNS (K): STUB, the text is rewritten to a view over DuckDB's information_schema
    for the test catalog (DuckDB has no per-catalog one); the data types are DuckDB's, not Snowflake's.
  - Not testable here: Snowflake's resolution of an alias that has the column's own name inside QUALIFY ... ORDER BY
    (tmp_iss); SELECT * EXCLUDE (x) ... ORDER BY x on a UNION subquery; EXCLUDE itself is tested only as DuckDB runs it.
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
import run_sql  # noqa: E402

SQL_FILE = os.path.join(ROOT, "sql", "02_master_checks.sql")

FAKE = {
    "D01": "FDB_A",
    "T01": "FDB_B.FSCH_B.T_POP_A",
    "T02": "FDB_B.FSCH_B.T_POP_B",
    "T03": "FDB_A.FSCH_A.T_TXN",
    "T04": "FDB_A.FSCH_A.T_DET",
    "T05": "FDB_A.FSCH_A.T_PLAN",
    "T06": "FDB_A.FSCH_A.T_RATE",
    "T07": "FDB_C.FSCH_C.T_MASTER",
    "T08": "FDB_C.FSCH_C.T_SALES",
    "V01": "FX",
    "V02": "SRC",
    "V03": "%ELT%",
    "V04": "WRX",
    "V05": "%CRT%",
    "V06": "%DFL%",
    "V07": "K_ISS",
    "V08": "K_TRM",
    "V09": "B1",
    "V10": "100",
    "V11": "B2",
    "V12": "200",
    "V13": "B3",
    "V14": "300",
    "V15": "B4",
    "V16": "400",
    "V17": "FO",
    "C001": "key_a",
    "C002": "pcd",
    "C003": "plcd",
    "C004": "line",
    "C005": "src",
    "C006": "pdesc",
    "C007": "writer",
    "C008": "pshort",
    "C009": "pissue",
    "C010": "tx_key",
    "C011": "tx_eff",
    "C012": "tx_rate_eff",
    "C013": "tx_rate",
    "C014": "tx_dep",
    "C015": "tx_kind",
    "C016": "tx_item",
    "C017": "dt_key",
    "C018": "dt_co",
    "C019": "dt_plan",
    "C020": "pl_co",
    "C021": "pl_plan",
    "C022": "pl_c1",
    "C023": "pl_c2",
    "C024": "pl_c3",
    "C025": "pl_c4",
    "C026": "pl_c5",
    "C027": "pl_c6",
    "C028": "pl_c7",
    "C029": "pl_c8",
    "C030": "pl_c9",
    "C031": "pl_c10",
    "C032": "pl_c11",
    "C033": "pl_c12",
    "C034": "pl_c13",
    "C035": "pl_c14",
    "C036": "pl_c15",
    "C037": "pl_c16",
    "C038": "pl_c17",
    "C039": "hold_yrs",
    "C040": "rt_eff",
    "C041": "rt_end",
    "C042": "rt_co",
    "C043": "rt_code",
    "C044": "rt_pcode",
    "C045": "min_amt",
    "C046": "rt_cur",
    "C047": "rt_item",
    "C048": "rt_consld",
    "C049": "m_co",
    "C050": "m_q",
    "C051": "m_repl",
    "C052": "m_glb",
    "C053": "ch",
    "C054": "broker",
    "C055": "m_issue",
    "C056": "m_release",
    "C057": "m_end",
    "C058": "m_age",
    "C059": "m_dob",
    "C060": "m_state",
    "C061": "m_sys",
    "C062": "m_issuer",
    "C063": "m_plan_name",
    "C064": "m_band",
    "C065": "m_rs",
    "C066": "m_re",
    "C067": "m_rate_eff",
    "C068": "m_rate0",
    "C069": "m_rate1",
    "C070": "m_dep",
    "C071": "m_snap",
    "C072": "m_bal",
    "C073": "m_tag",
    "C074": "sl_key",
}

POP_A = [  # key, prod cd, plan cd, source, writer, issue date
    *[(f"P000000{i}", "PC1", "PL1", "SRC", "WOK", date(2017, 6, 1)) for i in range(1, 10)],
    ("P0000002", "PC1", "PL1", "SRC", "WOK", date(2017, 6, 1)),  # duplicated in the population
    ("P0000010", "PC1", "PL1", "OTH", "WOK", date(2017, 6, 1)),  # other source
    ("P0000011", "PC1", "PL1", "SRC", "WOK", date(2017, 6, 1)),  # in, no issue transaction
    ("P0000012", "PC1", "PL1", "SRC", "WOK", date(2015, 12, 31)),  # issued before the cut
    ("P0000013", "PC1", "PL1", "SRC", "WRX", date(2017, 6, 1)),  # excluded writer
    ("P000014", "PC1", "PL1", "SRC", "WOK", date(2017, 6, 1)),  # key length 7
    ("P0000015", "PC2", "PL1", "SRC", "WOK", date(2017, 6, 1)),  # excluded product description
    ("P0000016", "PC3", "PL1", "SRC", "WOK", date(2017, 6, 1)),  # other product line
    ("P0000017", "PC4", "PL1", "SRC", "WOK", date(2017, 6, 1)),  # excluded short description
    ("P0000018", "PC5", "PL1", "SRC", "WOK", date(2017, 6, 1)),  # excluded short description
    ("P0000019", "PC1", "PL1", "SRC", "WOK", date(2016, 1, 1)),  # in: issue date on the cut
]
POP_B = [  # prod cd, plan cd, line, desc, short
    ("PC1", "PL1", "FX", "PLAIN", "SH1"), ("PC2", "PL1", "FX", "ELTX", "SH2"), ("PC3", "PL1", "XX", "PLAIN", "SH3"),
    ("PC4", "PL1", "FX", "PLAIN", "SHCRT"), ("PC5", "PL1", "FX", "PLAIN", "SHDFL"),
]
# key, kind, effective date, rate effective date (0 = none), rate, deposit, item
TXN = [
    ("P0000001", "K_ISS", 20170115, 20170201, 0.04, 30000, 1),
    ("P0000002", "K_ISS", 20180301, 0, 5.0, 60000, 1),
    ("P0000003", "K_ISS", 20190601, 20190601, 480.0, 250, 1),
    ("P0000004", "K_ISS", 20170101, 20170101, 1.0, 1000, 1),
    ("P0000005", "K_ISS", 20170101, 20170101, 1.0, 1000, 1),
    ("P0000006", "K_ISS", 20150301, 20150301, 1.0, 1000, 1),
    ("P0000007", "K_ISS", 20180101, 20180101, 6.5, 1000, 1),
    ("P0000008", "K_ISS", 20250601, 20250601, None, 50, 1),
    ("P0000009", "K_ISS", 20170101, 20170101, 9.9, 1000, 1),  # older issue row, dropped by the one-per-key rule
    ("P0000009", "K_ISS", 20171201, 20171201, 7.0, 1000, 1),
    ("P0000010", "K_ISS", 20170115, 20170201, 0.04, 30000, 1),
    ("P0000011", "K_OTH", 20170101, 20170101, 1.0, 1000, 1),  # not an issue transaction
    ("P0000001", "K_TRM", 20200301, 0, None, None, 2),
    ("P0000003", "K_TRM", 20220601, 0, None, None, 2),
    ("P0000003", "K_TRM", 20230101, 0, None, None, 3),
    ("P0000009", "K_TRM", 20180301, 0, None, None, 2),
    ("P0000009", "K_TRM", 20180301, 0, None, None, 3),
    ("P0000010", "K_TRM", 20200301, 0, None, None, 2),
]
DET = [(k, "CO1", p) for k, p in [("P0000001", "PLAN1"), ("P0000002", "PLAN2"), ("P0000003", "PLAN1"),
                                  ("P0000005", "PLANX"), ("P0000006", "PLAN2"), ("P0000007", "PLAN3"),
                                  ("P0000008", "PLAN1"), ("P0000009", "PLAN4"), ("P0000010", "PLAN1")]]
PLAN = [  # company, plan, 17 schedule values: the first zero's index is the hold period
    ("CO1", "PLAN1", [5, 3, 1] + [0] * 14),  # 3
    ("CO1", "PLAN2", [2] + [0] * 16),  # 1
    ("CO1", "PLAN3", [9] * 17),  # none
    ("CO1", "PLAN4", [0] * 17),  # 0
]
RATE = [  # eff, end, company, code, band code, current, item, consolidated item
    (20160101, 20171231, "CO1", "PLAN1", "ZZ", 3.0, 1, 101),
    (20160101, 20171231, "CO1", "PLAN1", "B1", 4.0, 2, 102),
    (20180101, 20991231, "CO1", "PLAN1", "ZZ", 4.5, 3, 103),
    (20180101, 20991231, "CO1", "PLAN1", "B2", 4.8, 4, 104),
    (20170101, 20991231, "CO1", "PLAN2", "ZZ", 5.0, 5, 105),
    (20150101, 20991231, "CO1", "PLAN3", "ZZ", 6.0, 6, 106),
    (20150101, 20991231, "CO1", "PLAN4", "ZZ", 7.0, 7, None),
    (20180101, 20991231, "CO1", "PLAN1", "FO", 4.1, 101, None),
    (20180101, 20991231, "CO1", "PLAN1", "FO", 4.2, 102, None),
    (None, 20991231, "CO1", "PLAN1", "FO", 4.3, 102, None),  # two rows for key 102, one without a start date
    (20180101, None, "CO1", "PLAN1", "FO", 5.5, 103, None),  # no end date
]
SALES = [("P0000001", "W", "BR1"), ("P0000002", "W", "BR1"), ("P0000002", "X", "BR2"), ("P0000003", "W", "BR1"),
         ("P0000003", "W", "BR2"), ("P0000004", None, "BR1"), ("P0000010", "W", "BR1")]

MASTER_COLS = ["key_a", "m_co", "m_q", "m_repl", "line", "pshort", "m_glb", "ch", "broker", "m_issue", "m_release",
               "m_end", "m_age", "m_dob", "m_state", "m_sys", "m_issuer", "m_plan_name", "plcd", "hold_yrs", "m_band",
               "min_amt", "m_rs", "m_re", "m_rate_eff", "m_rate0", "m_rate1", "m_dep", "m_snap", "m_bal", "m_tag"]
MASTER_TYPES = {c: "VARCHAR" for c in MASTER_COLS}
MASTER_TYPES.update({c: "DATE" for c in ["m_issue", "m_release", "m_end", "m_dob", "m_rs", "m_re", "m_rate_eff", "m_snap"]})
MASTER_TYPES.update({c: "DOUBLE" for c in ["min_amt", "m_rate0", "m_rate1", "m_dep", "m_bal"]})
MASTER_TYPES.update({"m_age": "INTEGER", "hold_yrs": "INTEGER"})
D = date
MASTER = [  # only the columns the checks look at; the rest stay null
    dict(key_a="M0000001", m_co="X", m_issue=D(2017, 1, 15), m_release=D(2020, 1, 15), m_end=D(2020, 3, 1), m_age=40,
         m_rate0=4.0, m_rate1=4.1, m_snap=D(2019, 12, 31), m_bal=1000.0),  # end after release: 46 days
    dict(key_a="M0000001", m_co="X", m_issue=D(2017, 1, 15), m_release=D(2020, 1, 15), m_end=D(2023, 1, 1), m_age=40,
         m_rate0=4.0, m_rate1=4.2, m_snap=D(2019, 12, 31), m_bal=1000.0),  # > 180
    dict(key_a="M0000002", m_co="Y", m_issue=D(2018, 3, 1), m_release=D(2019, 3, 1), m_end=None, m_age=50,
         m_rate0=0.5, m_rate1=None, m_snap=D(2019, 2, 1), m_bal=2000.0),  # no end; lag 28
    dict(key_a="M0000003", m_co="Y", m_issue=D(2019, 6, 1), m_release=D(2022, 6, 1), m_end=D(2022, 6, 1), m_age=60,
         m_rate0=25.0, m_rate1=20.0, m_snap=D(2022, 3, 31), m_bal=3000.0),  # 0 days; lag 62
    dict(key_a="M0000004", m_co="Y", m_issue=None, m_release=D(2022, 6, 30), m_end=D(2022, 6, 10), m_age=None,
         m_rate0=1.0, m_rate1=4.4, m_snap=D(2022, 4, 15), m_bal=None),  # before; lag 76
    dict(key_a="M0000005", m_co=None, m_issue=None, m_release=D(2020, 1, 15), m_end=D(2020, 7, 13), m_age=70,
         m_rate0=None, m_rate1=3.0, m_snap=None, m_bal=500.0),  # 180 days; no snapshot
]

_CACHE = {}


def split(sql):
    """Statements of the file; no ; may sit anywhere but at a statement's end."""
    body = "\n".join(l for l in sql.splitlines() if not l.strip().startswith("--"))
    assert body.count(";") == len(re.findall(r";\s*$", body, re.M)), "a ; inside a statement or string"
    return [s.strip() for s in body.split(";") if s.strip()]


def shim(duck):
    """TRY_TO_DATE and DATEADD(YEAR) stand-ins, see the module note."""
    duck.execute("CREATE MACRO TRY_TO_DATE(x, f) AS TRY_CAST(TRY_STRPTIME(x, '%Y%m%d') AS DATE)")
    duck.execute("CREATE MACRO ADD_YEARS(n, d) AS CAST(d + to_years(CAST(n AS INTEGER)) AS DATE)")


def build(duck):
    for db in ("FDB_A", "FDB_B", "FDB_C"):
        duck.execute(f"ATTACH ':memory:' AS {db}")
        duck.execute(f"CREATE SCHEMA {db}.FSCH_{db[-1]}")

    # STUB for INFORMATION_SCHEMA.COLUMNS (see the module note): a view the rewritten FROM clause reads.
    duck.execute("CREATE VIEW stub_columns AS SELECT table_catalog, table_schema, table_name, column_name, data_type, "
                 "ordinal_position FROM information_schema.columns WHERE table_catalog = 'FDB_A'")

    def make(table, cols, rows):
        duck.execute(f"CREATE TABLE {table} ({', '.join(f'{c} {t}' for c, t in cols)})")
        for r in rows:
            duck.execute(f"INSERT INTO {table} VALUES ({', '.join('?' * len(cols))})", list(r))

    make("FDB_B.FSCH_B.T_POP_A", [("key_a", "VARCHAR"), ("pcd", "VARCHAR"), ("plcd", "VARCHAR"), ("src", "VARCHAR"),
                                  ("writer", "VARCHAR"), ("pissue", "DATE")], POP_A)
    make("FDB_B.FSCH_B.T_POP_B", [("pcd", "VARCHAR"), ("plcd", "VARCHAR"), ("line", "VARCHAR"), ("pdesc", "VARCHAR"),
                                  ("pshort", "VARCHAR")], POP_B)
    make("FDB_A.FSCH_A.T_TXN", [("tx_key", "VARCHAR"), ("tx_kind", "VARCHAR"), ("tx_eff", "BIGINT"),
                                ("tx_rate_eff", "BIGINT"), ("tx_rate", "DOUBLE"), ("tx_dep", "DOUBLE"),
                                ("tx_item", "INTEGER")], TXN)
    make("FDB_A.FSCH_A.T_DET", [("dt_key", "VARCHAR"), ("dt_co", "VARCHAR"), ("dt_plan", "VARCHAR")], DET)
    make("FDB_A.FSCH_A.T_PLAN", [("pl_co", "VARCHAR"), ("pl_plan", "VARCHAR")] + [(f"pl_c{i}", "INTEGER") for i in range(1, 18)],
         [(c, p, *s) for c, p, s in PLAN])
    make("FDB_A.FSCH_A.T_RATE", [("rt_eff", "BIGINT"), ("rt_end", "BIGINT"), ("rt_co", "VARCHAR"), ("rt_code", "VARCHAR"),
                                 ("rt_pcode", "VARCHAR"), ("rt_cur", "DOUBLE"), ("rt_item", "INTEGER"),
                                 ("rt_consld", "INTEGER")], RATE)
    make("FDB_C.FSCH_C.T_SALES", [("sl_key", "VARCHAR"), ("ch", "VARCHAR"), ("broker", "VARCHAR")], SALES)
    make("FDB_C.FSCH_C.T_MASTER", [(c, MASTER_TYPES[c]) for c in MASTER_COLS],
         [tuple(r.get(c) for c in MASTER_COLS) for r in MASTER])


def results():
    """(column names, column types, rows) of the file's last statement run on the made-up tables; once per process."""
    if "r" in _CACHE:
        return _CACHE["r"]
    import duckdb  # not in the work-machine venv: uvx --with duckdb python tests/run_all.py

    with tempfile.TemporaryDirectory() as d:
        names = os.path.join(d, "names.csv")
        with open(names, "w", newline="") as f:
            w = csv.writer(f)
            w.writerow(["token", "real"])
            w.writerows(FAKE.items())
        sql, err = run_sql.fill(open(SQL_FILE, encoding="utf-8").read(), names)
    assert err is None, err
    sql = re.sub(r"DATEADD\(\s*YEAR\s*,", "ADD_YEARS(", sql)  # shim
    sql = re.sub(r"FDB_A\.INFORMATION_SCHEMA\.COLUMNS", "stub_columns", sql)  # stub
    duck = duckdb.connect()
    shim(duck)
    build(duck)
    stmts = split(sql)
    for s in stmts[:-1]:
        duck.execute(s)
    cur = duck.execute(stmts[-1])
    rows = [(r[0], r[1], r[2] or "", *r[3:]) for r in cur.fetchall()]  # a null COLUMN_NAME reads as ""
    _CACHE["r"] = ([c[0] for c in cur.description], [c[1] for c in cur.description], rows)
    return _CACHE["r"]


def get(section, item, col, metric):
    rows = [r for r in results()[2] if r[:4] == (section, item, col, metric)]
    assert len(rows) == 1, f"{(section, item, col, metric)}: {len(rows)} rows"
    return rows[0][4]


def check(section, metric, expected, col=""):
    """expected: {item: value}; values compare as numbers when they are numbers."""
    for item, want in expected.items():
        got = get(section, item, col, metric)
        ok = abs(float(got) - want) < 1e-4 if isinstance(want, (int, float)) else got == want
        assert ok, f"{section} {item} {col} {metric}: got {got!r}, want {want!r}"


def test_the_result_is_five_text_columns_and_no_sort_key():
    names, types, rows = results()
    assert names == ["SECTION", "ITEM", "COLUMN_NAME", "METRIC", "VALUE"], names
    assert all("VARCHAR" in str(t) for t in types), types
    assert [r[0] for r in rows] == sorted(r[0] for r in rows), "ordered by section"
    assert {r[0][0] for r in rows} == set("ABCDEFGHIJK"), "a section is missing"


def test_a_grain():
    check("A_GRAIN", "row_count", {"master": 6})
    check("A_GRAIN", "distinct_count", {"master": 5}, "key_a")
    check("A_GRAIN", "keys_on_2plus_rows", {"master": 1}, "key_a")


def test_b_columns():
    check("B_COLUMNS", "null_share", {"master": 0.0}, "key_a")
    check("B_COLUMNS", "distinct_count", {"master": 5}, "key_a")
    check("B_COLUMNS", "null_share", {"master": 1 / 6}, "m_co")
    check("B_COLUMNS", "distinct_count", {"master": 2}, "m_co")
    check("B_COLUMNS", "value_count", {"X": 2, "Y": 3}, "m_co")
    check("B_COLUMNS", "null_share", {"master": 1 / 6}, "m_age")
    check("B_COLUMNS", "distinct_count", {"master": 4}, "m_age")
    check("B_COLUMNS", "min", {"master": 40}, "m_age")
    check("B_COLUMNS", "p50", {"master": 50}, "m_age")
    check("B_COLUMNS", "max", {"master": 70}, "m_age")
    check("B_COLUMNS", "min_date", {"master": "2017-01-15"}, "m_issue")
    check("B_COLUMNS", "max_date", {"master": "2019-06-01"}, "m_issue")
    check("B_COLUMNS", "null_share", {"master": 1.0}, "m_tag")  # an all-null column still reports
    rows = results()[2]
    assert not [r for r in rows if r[1:4] == ("master", "m_issue", "value_count") or (r[2] == "m_issue" and r[3] == "value_count")]
    assert not [r for r in rows if r[2] == "key_a" and r[3] == "value_count"], "no value counts for the key column"


def test_the_key_values_never_come_back():
    cells = {c for r in results()[2] for c in r}
    keys = {r["key_a"] for r in MASTER} | {r[0] for r in POP_A} | {r[0] for r in TXN} | {r[0] for r in SALES}
    assert not (cells & keys), cells & keys


def test_c_attrition_by_hand():
    units = {"1_population": 11, "2_issue_txn": 9, "3_details": 8, "4_product": 7, "5_rate_match": 6,
             "6_hold_period": 5, "7_final": 4}
    rows = {"1_population": 12, "2_issue_txn": 10, "3_details": 9, "4_product": 8, "5_rate_match": 10,
            "6_hold_period": 6, "7_final": 5}  # 4 units + the doubled population key; termination rows add none
    check("C_STEPS", "unit_count", units)
    check("C_STEPS", "row_count", rows)


def test_d_termination_buckets():
    check("D_TERMINATION", "unit_count", {"n_0": 8, "n_1": 1, "n_2plus": 2, "n_2plus_dates_differ": 1,
                                          "n_2plus_dates_same": 1})


def test_e_followon_history():
    check("E_FOLLOWON_RATES", "row_count", {"followon_rows": 4, "initial_rows": 7, "initial_rows_linked": 3,
                                            "initial_rows_not_linked": 4})
    check("E_FOLLOWON_RATES", "key_count", {"followon_keys_1_row": 2, "followon_keys_2plus_rows": 1})
    check("E_FOLLOWON_RATES", "null_share", {"followon_rows": 0.25}, "rt_eff")
    check("E_FOLLOWON_RATES", "null_share", {"followon_rows": 0.25}, "rt_end")


def test_f_initial_rate_agreement():
    check("F_INITIAL_RATE", "unit_count", {"equal": 2, "equal_x100": 1, "equal_div100": 1, "other": 1, "null_rate": 1,
                                           "no_link": 1})


def test_g_rate_scale():
    check("G_RATE_SCALE", "row_count", {"lt_1": 1, "1_to_20": 3, "gt_20": 1, "null": 1}, "m_rate0")
    check("G_RATE_SCALE", "row_count", {"lt_1": 0, "1_to_20": 5, "gt_20": 0, "null": 1}, "m_rate1")


def test_h_end_timing():
    check("H_END_TIMING", "row_count", {"none": 1, "before": 1, "0_30": 1, "31_90": 1, "91_180": 1, "gt_180": 1}, "m_end")
    check("H_END_TIMING", "rows_in_month", {"2020-01": 3, "2019-03": 1, "2022-06": 2}, "m_release")


def test_i_sales_source():
    check("I_SALES_SOURCE", "unit_count", {"rows_0": 7, "rows_1": 2, "rows_2plus": 2, "channels_0": 1, "channels_1": 2,
                                           "channels_2plus": 1})


def test_j_balance():
    check("J_BALANCE", "null_share", {"master": 1 / 6}, "m_bal")
    check("J_BALANCE", "row_count", {"lag_negative": 0, "lag_0_31": 3, "lag_32_62": 1, "lag_gt_62": 1, "lag_null": 1}, "m_snap")


def test_k_metadata_lists_both_tables_columns():
    rows = [r for r in results()[2] if r[0] == "K_METADATA"]
    assert {r[3] for r in rows} == {"data_type"}
    assert {r[2] for r in rows if r[1] == "T_TXN"} == {"tx_key", "tx_kind", "tx_eff", "tx_rate_eff", "tx_rate", "tx_dep", "tx_item"}
    assert {r[2] for r in rows if r[1] == "T_RATE"} == {"rt_eff", "rt_end", "rt_co", "rt_code", "rt_pcode", "rt_cur",
                                                         "rt_item", "rt_consld"}
    assert {r[1] for r in rows} == {"T_TXN", "T_RATE"}, "only the two tables"
    assert all(r[4] for r in rows), "every column has a data type"


def test_the_file_only_reads():
    sql = open(SQL_FILE, encoding="utf-8").read()
    body = "\n".join(l for l in sql.splitlines() if not l.strip().startswith("--"))
    for s in split(body):
        assert re.match(r"(CREATE OR REPLACE TEMPORARY TABLE tmp_\w+ AS|SELECT)\b", s), s[:80]
    assert not re.search(r"\b(INSERT|UPDATE|DELETE|DROP|ALTER|TRUNCATE|MERGE|GRANT|USE)\b", body, re.I)
    assert split(body)[-1].startswith("SELECT"), "one result: the file ends in the one query"
    assert not any(s.startswith("SELECT") for s in split(body)[:-1]), "no other statement returns rows"


def test_every_token_in_sql_files_has_the_token_shape():
    for f in sorted(os.listdir(os.path.join(ROOT, "sql"))):
        for t in run_sql.FIND.findall(open(os.path.join(ROOT, "sql", f), encoding="utf-8").read()):
            assert run_sql.KIND.match(t), (f, t)


def test_tokens_are_numbered_in_order_of_first_use():
    sql = open(SQL_FILE, encoding="utf-8").read()
    for kind in "DTVC":
        seen = list(dict.fromkeys(t for t in run_sql.FIND.findall(sql) if t[0] == kind))
        assert seen == [f"{kind}{i:0{3 if kind == 'C' else 2}d}" for i in range(1, len(seen) + 1)], (kind, seen[:5])
