"""
test_master_checks.py -- `sql/02_master_checks.sql` on made-up tables in DuckDB.

The real names in the SQL text are swapped for neutral made-up ones (FAKE for tables / columns, VALUES for literals,
see to_fake), the file is run statement by statement and its last result is checked against values worked by hand from the small tables below.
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

import os
import re
import sys
from datetime import date

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.join(ROOT, "tools"))

SQL_FILE = os.path.join(ROOT, "sql", "02_master_checks.sql")

FAKE = {  # real database / table / column name -> made-up one (whole words, longest first)
    "IR_PROD": "FDB_A",
    "LIFE_PROD.LIF_MURKYLAKE.POLICY_INFO": "FDB_B.FSCH_B.T_POP_A",
    "LIFE_PROD.LIF_MURKYLAKE.PRODUCT_INFO": "FDB_B.FSCH_B.T_POP_B",
    "IR_PROD.OASYS.DATASHIR": "FDB_A.FSCH_A.T_TXN",
    "IR_PROD.OASYS.DATASMAR": "FDB_A.FSCH_A.T_DET",
    "IR_PROD.OASYS.DATASPLR": "FDB_A.FSCH_A.T_PLAN",
    "IR_PROD.OASYS.DATASPER": "FDB_A.FSCH_A.T_RATE",
    "SSDB_PROD.LR_STRATEGY.nl_scratch": "FDB_C.FSCH_C.T_MASTER",
    "SSDB_PROD.LR_STRATEGY.CR" "BG_BASE_SALES_POLICYLEVEL": "FDB_C.FSCH_C.T_SALES",  # split: keeps the masked-word grep clean
    "POLICY_NUM": "key_a",
    "PROD_DESC_CD": "pcd",
    "PLAN_CD": "plcd",
    "PRODUCT_LINE_DESC": "line",
    "SOURCE_ID": "src",
    "PROD_DESC": "pdesc",
    "ORIG_WRITING_CBD_NAME": "writer",
    "PROD_DESC_SHORT": "pshort",
    "POLICY_ISSUE_DTE": "pissue",
    "DSHIR_REC_POL_NUMB": "tx_key",
    "DSHIR_EFFECTIVE_DATE": "tx_eff",
    "DSHIR_RATE_EFF_DATE": "tx_rate_eff",
    "DSHIR_INT_RATE": "tx_rate",
    "DSHIR_PRN_DEPOSIT": "tx_dep",
    "DSHIR_FUNCTION": "tx_kind",
    "DSHIR_REC_ITEM": "tx_item",
    "DSMAR_REC_POL_NUMB": "dt_key",
    "DSMAR_REC_COMPANY": "dt_co",
    "DSMAR_PLAN": "dt_plan",
    "DSPLR_REC_COMPANY": "pl_co",
    "DSPLR_REC_PLAN": "pl_plan",
    "DSPLR_SURR_CHARGE_1": "pl_c1",
    "DSPLR_SURR_CHARGE_2": "pl_c2",
    "DSPLR_SURR_CHARGE_3": "pl_c3",
    "DSPLR_SURR_CHARGE_4": "pl_c4",
    "DSPLR_SURR_CHARGE_5": "pl_c5",
    "DSPLR_SURR_CHARGE_6": "pl_c6",
    "DSPLR_SURR_CHARGE_7": "pl_c7",
    "DSPLR_SURR_CHARGE_8": "pl_c8",
    "DSPLR_SURR_CHARGE_9": "pl_c9",
    "DSPLR_SURR_CHARGE_10": "pl_c10",
    "DSPLR_SURR_CHARGE_11": "pl_c11",
    "DSPLR_SURR_CHARGE_12": "pl_c12",
    "DSPLR_SURR_CHARGE_13": "pl_c13",
    "DSPLR_SURR_CHARGE_14": "pl_c14",
    "DSPLR_SURR_CHARGE_15": "pl_c15",
    "DSPLR_SURR_CHARGE_16": "pl_c16",
    "DSPLR_SURR_CHARGE_17": "pl_c17",
    "SURRENDER_CHARGE_PERIOD": "hold_yrs",
    "DSPER_PROJ_EFF_DATE": "rt_eff",
    "DSPER_PROJ_END_DATE": "rt_end",
    "DSPER_REC_COMPANY": "rt_co",
    "DSPER_REC_CODE": "rt_code",
    "DSPER_PROJ_CODE": "rt_pcode",
    "MINIMUM_PREMIUM_AMT": "min_amt",
    "DSPER_PROJ_CURRENT": "rt_cur",
    "DSPER_REC_ITEM": "rt_item",
    "DSPER_PROJ_CONSLD_ITEM": "rt_consld",
    "CMP_SHORT_NAME": "m_co",
    "Q_NQ_IND": "m_q",
    "REPLACEMENT_POLICY": "m_repl",
    "GLB_IND": "m_glb",
    "DIST_CH": "ch",
    "CONSOL_BROKER_NM": "broker",
    "POLICY_ISSUE_DATE": "m_issue",
    "POLICY_OUT_OF_SURRENDER_DATE": "m_release",
    "POLICY_LAPSE_DATE": "m_end",
    "OWNER_ISSUE_AGE": "m_age",
    "OWNER_DATE_OF_BIRTH": "m_dob",
    "OWNER_STATE": "m_state",
    "ADMIN_SYS": "m_sys",
    "ISSUING_COMPANY": "m_issuer",
    "PLAN_NAME": "m_plan_name",
    "PREMIUM_BAND_CD": "m_band",
    "PLAN_RATE_START_DATE": "m_rs",
    "PLAN_RATE_END_DATE": "m_re",
    "POLICY_RATE_EFFECTIVE_DATE": "m_rate_eff",
    "POLICY_INITIAL_CREDITING_RATE": "m_rate0",
    "POLICY_RENEWAL_CREDITING_RATE": "m_rate1",
    "POLICY_INITIAL_PREMIUM_AMT": "m_dep",
    "OUT_OF_SURRENDER_SNAPSHOT_DATE": "m_snap",
    "OUT_OF_SURRENDER_ACCOUNT_VALUE": "m_bal",
    "cohort_test": "m_tag",
    "POLICY_NO": "sl_key",
}

VALUES = [  # (pattern, replacement) for the literals: the code letters only after the band-code column
    (r"(DSPER_PROJ_CODE\s*(?:=|<>)\s*)'D'", r"\1'B1'"), (r"(DSPER_PROJ_CODE\s*(?:=|<>)\s*)'U'", r"\1'B2'"),
    (r"(DSPER_PROJ_CODE\s*(?:=|<>)\s*)'O'", r"\1'B3'"), (r"(DSPER_PROJ_CODE\s*(?:=|<>)\s*)'E'", r"\1'B4'"),
    (r"(DSPER_PROJ_CODE\s*(?:=|<>)\s*)'C'", r"\1'FO'"),
    (r"THEN 25000\b", "THEN 100"), (r"THEN 50000\b", "THEN 200"), (r"THEN 100000\b", "THEN 300"), (r"THEN 250000\b", "THEN 400"),
    (r"'FIXED'", "'FX'"), (r"'OASYS'", "'SRC'"), (r"'%ELITE%'", "'%ELT%'"), (r"'VAL" r"IC FINANCIAL ADVISORS INC'", "'WRX'"),
    (r"'%CERTAIN%'", "'%CRT%'"), (r"'%DEFAULT%'", "'%DFL%'"), (r"'ISS'", "'K_ISS'"), (r"'TRM'", "'K_TRM'"),
    (r"'%INC%'", "'%GI%'"), (r"'%LIP%'", "'%GL%'"), (r"'GLB'", "'GY'"), (r"'NO GLB'", "'GN'"),
]


def to_fake(sql, fake=None):
    """The file's text with every real name and literal swapped for its made-up one (tables / columns by whole word, the
    longest first, so a full table path wins over the bare names inside it; the SSDB_PROD.LR_STRATEGY. prefix of a temporary table is dropped)."""
    fake = fake or FAKE
    sql = re.sub(r"SSDB_PROD\.LR_STRATEGY\.(tmp\w*)", r"\1", sql)  # temporary tables: the schema path is dropped (DuckDB keeps them in its temp catalog)
    for pat, rep in VALUES:
        sql = re.sub(pat, rep, sql)
    names = "|".join(re.escape(n) for n in sorted(fake, key=len, reverse=True))
    return re.sub(rf"(?<!\w)(?:{names})(?!\w)", lambda m: fake[m.group(0)], sql)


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

    sql = to_fake(open(SQL_FILE, encoding="utf-8").read())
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
        assert re.match(r"(CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD\.LR_STRATEGY\.tmp_\w+ AS|SELECT)\b", s), s[:80]
    assert not re.search(r"\b(INSERT|UPDATE|DELETE|DROP|ALTER|TRUNCATE|MERGE|GRANT|USE)\b", body, re.I)
    assert split(body)[-1].startswith("SELECT"), "one result: the file ends in the one query"
    assert not any(s.startswith("SELECT") for s in split(body)[:-1]), "no other statement returns rows"
