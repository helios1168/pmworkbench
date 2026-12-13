"""Every table in DDL and queries uses its full database.schema.table path (owner, 2026-12-13); CTE names are not tables.
A regex check over sql/*.sql, comments and string literals removed: each CREATE / DROP / INSERT / UPDATE / DELETE / MERGE
target and each FROM / JOIN target is a three-part name, or a CTE defined in the same statement.
"""
import glob, os, re

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
PATH = r'(?:"[^"]+"|\w+)(?:\.(?:"[^"]+"|\w+)){2}'  # three-part name
NAME = r'(?:"[^"]+"|\w+)(?:\.(?:"[^"]+"|\w+))*'  # one to any number of parts
ALLOWED_NON_TABLE = {}  # file name -> targets after FROM / JOIN that are not tables (none today)


def statements(text):
    text = re.sub(r"--[^\n]*", "", text)
    text = re.sub(r"'(?:[^']|'')*'", "''", text)
    return [s.strip() for s in text.split(";") if s.strip()]


def bad_targets(stmt, allowed=()):
    """Table names in the statement that are neither three-part nor a CTE defined in it."""
    ctes = set(re.findall(r"(?:\bWITH(?:\s+RECURSIVE)?|,)\s*(\w+)\s*(?:\([^()]*\))?\s*AS\s*\(", stmt, re.I)) | set(allowed)
    found = []
    for m in re.finditer(rf"\b(?:CREATE(?:\s+OR\s+REPLACE)?(?:\s+(?:LOCAL|GLOBAL|TEMPORARY|TEMP|TRANSIENT|VOLATILE))*\s+(?:TABLE|VIEW)"
                         rf"(?:\s+IF\s+NOT\s+EXISTS)?|DROP\s+(?:TABLE|VIEW)(?:\s+IF\s+EXISTS)?|INSERT\s+(?:OVERWRITE\s+)?INTO|MERGE\s+INTO"
                         rf"|TRUNCATE(?:\s+TABLE)?|UPDATE)\s+({NAME})", stmt, re.I):
        found.append((m.group(1), False))
    for m in re.finditer(rf"\b(?:FROM|JOIN)\s+(\(|{NAME})(?=(\s+(?:AS\s+)?(?!(?:JOIN|INNER|LEFT|RIGHT|FULL|CROSS|NATURAL|ASOF|ON|WHERE|GROUP|ORDER|HAVING|QUALIFY|UNION|LIMIT|USING)\b)\w+)?\s*(,))?", stmt, re.I):
        if m.group(1) == "(":
            continue
        found.append((m.group(1), True))
        assert not m.group(3), f"comma join after {m.group(1)}: write it as JOIN with a full path"
    return [n for n, may_be_cte in found if not re.fullmatch(PATH, n) and not (may_be_cte and n in ctes)]


def files():
    fs = sorted(glob.glob(os.path.join(ROOT, "sql", "*.sql")))
    assert fs, "no SQL files found"
    return fs


def test_every_table_has_its_full_path():
    for f in files():
        name = os.path.basename(f)
        allowed = ALLOWED_NON_TABLE.get(name, ())
        for s in statements(open(f, encoding="utf-8").read()):
            bad = bad_targets(s, allowed)
            assert not bad, f"{name}: not a three-part name or a CTE of the statement: {bad} in: {s[:60]!r}"


def test_the_check_catches_a_short_name():
    assert bad_targets("CREATE OR REPLACE TEMPORARY TABLE tmp_x AS SELECT 1") == ["tmp_x"]
    assert bad_targets("CREATE OR REPLACE TEMPORARY TABLE A.B.tmp_x AS SELECT * FROM tmp_y") == ["tmp_y"]
    assert bad_targets("SELECT * FROM A.B.t JOIN s.t u ON 1 = 1") == ["s.t"]
    assert bad_targets("WITH C AS (SELECT 1 FROM A.B.t), D (x) AS (SELECT 1 FROM C) SELECT * FROM D JOIN C ON 1 = 1") == []
    assert bad_targets("SELECT * FROM (SELECT 1 FROM tmp_y) q") == ["tmp_y"]
    assert bad_targets("WITH C AS (SELECT 1) SELECT * FROM C") == []
    assert bad_targets("SELECT * FROM A.B.t") == []
    assert [bad_targets(s) for s in statements("-- from x\nSELECT 'from y' FROM A.B.t;")] == [[]]


def test_the_sql_files_use_the_full_path_for_temporary_tables():
    for f in files():
        text = open(f, encoding="utf-8").read()
        for s in statements(text):
            for m in re.finditer(r"CREATE\s+OR\s+REPLACE\s+TEMPORARY\s+TABLE\s+(\S+)", s, re.I):
                assert m.group(1).startswith("SSDB_PROD.LR_STRATEGY."), (os.path.basename(f), m.group(1))


def test_the_check_catches_a_comma_join():
    try:
        bad_targets("SELECT * FROM A.B.t x, A.B.u y")
    except AssertionError:
        return
    raise AssertionError("a comma join passed")
