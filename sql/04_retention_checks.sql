-- Retention checks: does the policy table lose keys by age, and where? Read only: the only objects created are
-- TEMPORARY tables.
-- One Run All, one result: SECTION, ITEM, COLUMN_NAME, METRIC, VALUE (all text), ordered by section.
-- Only counts and, in R1, the overall min / max date per function come back. The key column is never selected into
-- the result. No row-level output anywhere. Every number is a count of keys or rows (no shares, no min / percentile /
-- max of a group), so the rule "a group under 10 keys returns its count only" holds without a suppression step.
-- Sections: R1 transaction table volume, R2 coverage by issue year, R3 key test (termination keys against the policy
--           table), R4 policy table columns that look like a status or a close date, R5 bias check on the master,
--           R6 population keys with no transaction row.
-- Estimated result rows (year buckets: 'before_<FIRST_YEAR>' plus FIRST_YEAR to the year of the pull date, 18 today):
--   R1 66 (3 metrics x 18 buckets, 2 spill buckets, 6 min / max rows), R2 76 (4 x 18, 2 spill buckets, only if used),
--   R3 about 82 (4 views x 18 + 'no issue row' pair + spill buckets + 2 totals), R4 1 + the columns whose names match,
--   R5 by quarter 3 x (quarters from the first release date to the last, about 30) + 2, R5 by issue year x charge
--   period 3 x (cells with policies: at most 11 issue years x the distinct periods, about 40) = about 120, R6 about 24.
--   About 450 to 480 in all, above the 400 aim: the R5 cell block varies most; raising FIRST_YEAR cuts R1 to R3
--   by 11 rows per year.
-- Definitions used throughout:
--   * Key universe on the transaction side: 8-character keys only (the build's rule for the issue function, which
--     drops child contracts); the policy side is every key of the policy table, any length, any source.
--   * Year bucket YB: the calendar year of a date; FIRST_YEAR - 1 = every earlier year ('before_<FIRST_YEAR>');
--     9000 = a year after the year of the pull date ('after_pull_year'); 9999 = no date or a date that does not
--     parse ('date_missing'); 8000 = no issue transaction ('no_issue_txn', R3 only). Core buckets (FIRST_YEAR - 1
--     up to the pull year) are always listed, zero included; the others only when they hold something.
--   * One issue row per key: the latest effective date, then the latest item, as in the build; an unparsed date sorts
--     first in that order (the Snowflake default for DESC, written out). One termination date per key: the earliest
--     parsed effective date over its termination rows ('date_missing' when none parses).
--   * A key counts once per year bucket; a policy-table key on 2+ rows takes the earliest issue date.

-- ====================================================================================================
-- PARAMETERS: the date the data were pulled (the value to change); the first year listed.
-- ====================================================================================================
CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp4_param AS
SELECT CAST('2026-12-11' AS DATE) AS PULL_DATE, 2010 AS FIRST_YEAR;

-- Year buckets (see the definitions above): label and whether it is always listed.
CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp4_yr AS
SELECT
    Y.YB
    , CASE
        WHEN Y.YB < Y.FIRST_YEAR THEN 'before_' || CAST(Y.FIRST_YEAR AS VARCHAR)
        WHEN Y.YB = 9000 THEN 'after_pull_year'
        WHEN Y.YB = 9999 THEN 'date_missing'
        ELSE CAST(Y.YB AS VARCHAR)
    END AS LABEL
    , CASE WHEN Y.YB < 9000 THEN 1 ELSE 0 END AS CORE
FROM (
    SELECT P.FIRST_YEAR, P.FIRST_YEAR - 1 AS YB FROM SSDB_PROD.LR_STRATEGY.tmp4_param P
    UNION ALL
    SELECT P.FIRST_YEAR, P.FIRST_YEAR + A.N + B.N AS YB
    FROM SSDB_PROD.LR_STRATEGY.tmp4_param P
    CROSS JOIN (VALUES (0), (1), (2), (3), (4), (5), (6), (7), (8), (9)) A(N)
    CROSS JOIN (VALUES (0), (10), (20), (30)) B(N)
    WHERE P.FIRST_YEAR + A.N + B.N <= YEAR(P.PULL_DATE)
    UNION ALL
    SELECT P.FIRST_YEAR, 9000 FROM SSDB_PROD.LR_STRATEGY.tmp4_param P
    UNION ALL
    SELECT P.FIRST_YEAR, 9999 FROM SSDB_PROD.LR_STRATEGY.tmp4_param P
) Y;

-- The same list with the bucket for termination keys that have no issue row.
CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp4_yr_i AS
SELECT YB, LABEL, CORE FROM SSDB_PROD.LR_STRATEGY.tmp4_yr
UNION ALL
SELECT 8000, 'no_issue_txn', 1;

-- ====================================================================================================
-- STEPS: recomputed from the source tables as temporary tables.
-- ====================================================================================================

-- Every transaction row: key, function, item, parsed effective date, year bucket.
CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp4_txd AS
SELECT
    T.KEY_ID
    , T.FN
    , T.ITEM
    , T.D
    , CASE
        WHEN T.D IS NULL THEN 9999
        WHEN YEAR(T.D) < P.FIRST_YEAR THEN P.FIRST_YEAR - 1
        WHEN YEAR(T.D) > YEAR(P.PULL_DATE) THEN 9000
        ELSE YEAR(T.D)
    END AS YB
FROM (
    SELECT
        DSHIR_REC_POL_NUMB AS KEY_ID
        , DSHIR_FUNCTION AS FN
        , DSHIR_REC_ITEM AS ITEM
        , TRY_TO_DATE(DSHIR_EFFECTIVE_DATE::VARCHAR, 'YYYYMMDD') AS D
    FROM IR_PROD.OASYS.DATASHIR
) T
CROSS JOIN SSDB_PROD.LR_STRATEGY.tmp4_param P;

-- Policy table, one row per key (earliest issue date), year bucket of the issue date. No filter.
CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp4_pol_all AS
SELECT
    G.KEY_ID
    , CASE
        WHEN G.ISS IS NULL THEN 9999
        WHEN YEAR(G.ISS) < P.FIRST_YEAR THEN P.FIRST_YEAR - 1
        WHEN YEAR(G.ISS) > YEAR(P.PULL_DATE) THEN 9000
        ELSE YEAR(G.ISS)
    END AS YB
FROM (
    SELECT POLICY_NUM AS KEY_ID, MIN(POLICY_ISSUE_DTE) AS ISS
    FROM LIFE_PROD.LIF_MURKYLAKE.POLICY_INFO
    WHERE POLICY_NUM IS NOT NULL
    GROUP BY POLICY_NUM
) G
CROSS JOIN SSDB_PROD.LR_STRATEGY.tmp4_param P;

-- Population: the filters of 02 (same text), one row per key, year bucket of the policy table's issue date.
CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp4_pop AS
SELECT
    G.KEY_ID
    , CASE
        WHEN G.ISS IS NULL THEN 9999
        WHEN YEAR(G.ISS) < P.FIRST_YEAR THEN P.FIRST_YEAR - 1
        WHEN YEAR(G.ISS) > YEAR(P.PULL_DATE) THEN 9000
        ELSE YEAR(G.ISS)
    END AS YB
FROM (
    SELECT POL.POLICY_NUM AS KEY_ID, MIN(POL.POLICY_ISSUE_DTE) AS ISS
    FROM LIFE_PROD.LIF_MURKYLAKE.POLICY_INFO POL
    INNER JOIN LIFE_PROD.LIF_MURKYLAKE.PRODUCT_INFO PROD
        ON POL.PROD_DESC_CD = PROD.PROD_DESC_CD
            AND PROD.PLAN_CD = POL.PLAN_CD
    WHERE PROD.PRODUCT_LINE_DESC = 'FIXED'
        AND POL.SOURCE_ID = 'OASYS'
        AND LENGTH(POL.POLICY_NUM) = 8
        AND UPPER(PROD.PROD_DESC) NOT LIKE '%ELITE%'
        AND POL.ORIG_WRITING_CBD_NAME NOT IN ('VALIC FINANCIAL ADVISORS INC')
        AND PROD.PROD_DESC_SHORT NOT LIKE '%CERTAIN%'
        AND PROD.PROD_DESC_SHORT NOT LIKE '%DEFAULT%'
        AND POL.POLICY_ISSUE_DTE >= '2016-01-01'
    GROUP BY POL.POLICY_NUM
) G
CROSS JOIN SSDB_PROD.LR_STRATEGY.tmp4_param P;

-- Issue transaction, one row per 8-character key (the build's rule).
CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp4_iss AS
SELECT KEY_ID, D, YB
FROM SSDB_PROD.LR_STRATEGY.tmp4_txd
WHERE FN = 'ISS'
    AND LENGTH(KEY_ID) = 8
QUALIFY ROW_NUMBER() OVER (PARTITION BY KEY_ID ORDER BY D DESC NULLS FIRST, ITEM DESC) = 1;

-- Termination rows per key (all keys): earliest parsed date, rows with a date that does not parse.
CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp4_trm0 AS
SELECT KEY_ID, MIN(D) AS FIRST_D, SUM(CASE WHEN D IS NULL THEN 1 ELSE 0 END) AS N_UNDATED
FROM SSDB_PROD.LR_STRATEGY.tmp4_txd
WHERE FN = 'TRM'
GROUP BY KEY_ID;

-- 8-character keys with a termination row: year bucket of the first termination date, year bucket of the issue
-- row (8000 = no issue row), and whether the key is in the policy table (1 / 0).
CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp4_trm AS
SELECT
    T.KEY_ID
    , T.YB_T
    , COALESCE(I.YB, 8000) AS YB_I
    , CASE WHEN PA.KEY_ID IS NULL THEN 0 ELSE 1 END AS IN_POL
FROM (
    SELECT
        G.KEY_ID
        , CASE
            WHEN G.FIRST_D IS NULL THEN 9999
            WHEN YEAR(G.FIRST_D) < P.FIRST_YEAR THEN P.FIRST_YEAR - 1
            WHEN YEAR(G.FIRST_D) > YEAR(P.PULL_DATE) THEN 9000
            ELSE YEAR(G.FIRST_D)
        END AS YB_T
    FROM SSDB_PROD.LR_STRATEGY.tmp4_trm0 G
    CROSS JOIN SSDB_PROD.LR_STRATEGY.tmp4_param P
    WHERE LENGTH(G.KEY_ID) = 8
) T
LEFT JOIN SSDB_PROD.LR_STRATEGY.tmp4_iss I ON T.KEY_ID = I.KEY_ID
LEFT JOIN SSDB_PROD.LR_STRATEGY.tmp4_pol_all PA ON T.KEY_ID = PA.KEY_ID;

-- ====================================================================================================
-- R1. Transaction table volume. Question: how many rows does the transaction table hold per calendar year of the
--     effective date, for the issue function, the termination function and all rows? Then the overall earliest and
--     latest parsed effective date per scope. Year buckets as defined above.
-- ====================================================================================================
CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp4_r1c AS
SELECT
    YB
    , SUM(CASE WHEN FN = 'ISS' THEN 1 ELSE 0 END) AS N_ISS
    , SUM(CASE WHEN FN = 'TRM' THEN 1 ELSE 0 END) AS N_TRM
    , COUNT(*) AS N_ALL
FROM SSDB_PROD.LR_STRATEGY.tmp4_txd
GROUP BY YB;

CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp4_out_r1 AS
SELECT 'R1_TXN_VOLUME' AS SECTION, 'year_' || Y.LABEL AS ITEM, 'DSHIR_EFFECTIVE_DATE' AS COLUMN_NAME, 'rows_issue_function' AS METRIC
    , COALESCE(C.N_ISS, 0)::VARCHAR AS VALUE, Y.YB * 10 + 1 AS SORT_KEY
FROM SSDB_PROD.LR_STRATEGY.tmp4_yr Y
LEFT JOIN SSDB_PROD.LR_STRATEGY.tmp4_r1c C ON Y.YB = C.YB
WHERE Y.CORE = 1 OR C.YB IS NOT NULL
UNION ALL
SELECT 'R1_TXN_VOLUME', 'year_' || Y.LABEL, 'DSHIR_EFFECTIVE_DATE', 'rows_termination_function', COALESCE(C.N_TRM, 0)::VARCHAR, Y.YB * 10 + 2
FROM SSDB_PROD.LR_STRATEGY.tmp4_yr Y
LEFT JOIN SSDB_PROD.LR_STRATEGY.tmp4_r1c C ON Y.YB = C.YB
WHERE Y.CORE = 1 OR C.YB IS NOT NULL
UNION ALL
SELECT 'R1_TXN_VOLUME', 'year_' || Y.LABEL, 'DSHIR_EFFECTIVE_DATE', 'rows_all', COALESCE(C.N_ALL, 0)::VARCHAR, Y.YB * 10 + 3
FROM SSDB_PROD.LR_STRATEGY.tmp4_yr Y
LEFT JOIN SSDB_PROD.LR_STRATEGY.tmp4_r1c C ON Y.YB = C.YB
WHERE Y.CORE = 1 OR C.YB IS NOT NULL
UNION ALL
SELECT 'R1_TXN_VOLUME', L.ITEM, 'DSHIR_EFFECTIVE_DATE', L.METRIC
    , CASE
        WHEN L.ITEM = 'all_rows' AND L.METRIC = 'min_date' THEN S.MIN_ALL
        WHEN L.ITEM = 'all_rows' THEN S.MAX_ALL
        WHEN L.ITEM = 'issue_function' AND L.METRIC = 'min_date' THEN S.MIN_ISS
        WHEN L.ITEM = 'issue_function' THEN S.MAX_ISS
        WHEN L.METRIC = 'min_date' THEN S.MIN_TRM
        ELSE S.MAX_TRM
    END
    , L.SORT_KEY
FROM (VALUES
    ('all_rows', 'min_date', 200001), ('all_rows', 'max_date', 200002),
    ('issue_function', 'min_date', 200003), ('issue_function', 'max_date', 200004),
    ('termination_function', 'min_date', 200005), ('termination_function', 'max_date', 200006)
) L(ITEM, METRIC, SORT_KEY)
CROSS JOIN (
    SELECT
        CAST(MIN(D) AS VARCHAR) AS MIN_ALL, CAST(MAX(D) AS VARCHAR) AS MAX_ALL
        , CAST(MIN(CASE WHEN FN = 'ISS' THEN D END) AS VARCHAR) AS MIN_ISS
        , CAST(MAX(CASE WHEN FN = 'ISS' THEN D END) AS VARCHAR) AS MAX_ISS
        , CAST(MIN(CASE WHEN FN = 'TRM' THEN D END) AS VARCHAR) AS MIN_TRM
        , CAST(MAX(CASE WHEN FN = 'TRM' THEN D END) AS VARCHAR) AS MAX_TRM
    FROM SSDB_PROD.LR_STRATEGY.tmp4_txd
) S;

-- ====================================================================================================
-- R2. Coverage by issue year. Question: for each issue year, how many distinct keys are in the policy table (all, and
--     after the population filters of 02, which include its issue-date cut), how many have an issue row in the
--     transaction table, and how many of those are also in the policy table? policy_* are by the policy table's issue
--     date, txn_* and keys_in_both by the issue row's effective date.
-- ====================================================================================================
CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp4_r2c AS
SELECT 'policy_keys_all' AS METRIC, 'POLICY_ISSUE_DTE' AS COLUMN_NAME, 1 AS MORD, YB, COUNT(*) AS N
FROM SSDB_PROD.LR_STRATEGY.tmp4_pol_all
GROUP BY YB
UNION ALL
SELECT 'policy_keys_population', 'POLICY_ISSUE_DTE', 2, YB, COUNT(*)
FROM SSDB_PROD.LR_STRATEGY.tmp4_pop
GROUP BY YB
UNION ALL
SELECT 'txn_issue_keys', 'DSHIR_EFFECTIVE_DATE', 3, YB, COUNT(*)
FROM SSDB_PROD.LR_STRATEGY.tmp4_iss
GROUP BY YB
UNION ALL
SELECT 'keys_in_both', 'DSHIR_EFFECTIVE_DATE', 4, I.YB, COUNT(*)
FROM SSDB_PROD.LR_STRATEGY.tmp4_iss I
JOIN SSDB_PROD.LR_STRATEGY.tmp4_pol_all PA ON I.KEY_ID = PA.KEY_ID
GROUP BY I.YB;

CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp4_out_r2 AS
SELECT
    'R2_COVERAGE' AS SECTION, 'issue_year_' || Y.LABEL AS ITEM, M.COLUMN_NAME, M.METRIC
    , COALESCE(C.N, 0)::VARCHAR AS VALUE, Y.YB * 10 + M.MORD AS SORT_KEY
FROM SSDB_PROD.LR_STRATEGY.tmp4_yr Y
CROSS JOIN (VALUES
    ('policy_keys_all', 'POLICY_ISSUE_DTE', 1), ('policy_keys_population', 'POLICY_ISSUE_DTE', 2),
    ('txn_issue_keys', 'DSHIR_EFFECTIVE_DATE', 3), ('keys_in_both', 'DSHIR_EFFECTIVE_DATE', 4)
) M(METRIC, COLUMN_NAME, MORD)
LEFT JOIN SSDB_PROD.LR_STRATEGY.tmp4_r2c C ON Y.YB = C.YB AND M.METRIC = C.METRIC
WHERE Y.CORE = 1 OR C.YB IS NOT NULL;

-- ====================================================================================================
-- R3. Key test. Question: of the 8-character keys with a termination row, how many are absent from the policy table
--     and how many are in it, by the year of the key's first termination date and by its issue year (the issue row's
--     effective date; no_issue_txn = no issue row)? A retention cut on the policy table shows as many absent keys
--     for the older termination years and few for the newer ones.
-- ====================================================================================================
CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp4_r3t AS
SELECT YB_T AS YB, SUM(CASE WHEN IN_POL = 0 THEN 1 ELSE 0 END) AS N_ABSENT, SUM(IN_POL) AS N_IN
FROM SSDB_PROD.LR_STRATEGY.tmp4_trm
GROUP BY YB_T;

CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp4_r3i AS
SELECT YB_I AS YB, SUM(CASE WHEN IN_POL = 0 THEN 1 ELSE 0 END) AS N_ABSENT, SUM(IN_POL) AS N_IN
FROM SSDB_PROD.LR_STRATEGY.tmp4_trm
GROUP BY YB_I;

CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp4_out_r3 AS
SELECT 'R3_KEY_TEST' AS SECTION, 'termination_year_' || Y.LABEL AS ITEM, 'DSHIR_EFFECTIVE_DATE' AS COLUMN_NAME, 'keys_absent_from_policy_table' AS METRIC
    , COALESCE(C.N_ABSENT, 0)::VARCHAR AS VALUE, Y.YB * 10 + 1 AS SORT_KEY
FROM SSDB_PROD.LR_STRATEGY.tmp4_yr Y
LEFT JOIN SSDB_PROD.LR_STRATEGY.tmp4_r3t C ON Y.YB = C.YB
WHERE Y.CORE = 1 OR C.YB IS NOT NULL
UNION ALL
SELECT 'R3_KEY_TEST', 'termination_year_' || Y.LABEL, 'DSHIR_EFFECTIVE_DATE', 'keys_in_policy_table', COALESCE(C.N_IN, 0)::VARCHAR, Y.YB * 10 + 2
FROM SSDB_PROD.LR_STRATEGY.tmp4_yr Y
LEFT JOIN SSDB_PROD.LR_STRATEGY.tmp4_r3t C ON Y.YB = C.YB
WHERE Y.CORE = 1 OR C.YB IS NOT NULL
UNION ALL
SELECT 'R3_KEY_TEST', 'issue_year_' || Y.LABEL, 'DSHIR_EFFECTIVE_DATE', 'keys_absent_from_policy_table', COALESCE(C.N_ABSENT, 0)::VARCHAR, 1000000 + Y.YB * 10 + 1
FROM SSDB_PROD.LR_STRATEGY.tmp4_yr_i Y
LEFT JOIN SSDB_PROD.LR_STRATEGY.tmp4_r3i C ON Y.YB = C.YB
WHERE Y.CORE = 1 OR C.YB IS NOT NULL
UNION ALL
SELECT 'R3_KEY_TEST', 'issue_year_' || Y.LABEL, 'DSHIR_EFFECTIVE_DATE', 'keys_in_policy_table', COALESCE(C.N_IN, 0)::VARCHAR, 1000000 + Y.YB * 10 + 2
FROM SSDB_PROD.LR_STRATEGY.tmp4_yr_i Y
LEFT JOIN SSDB_PROD.LR_STRATEGY.tmp4_r3i C ON Y.YB = C.YB
WHERE Y.CORE = 1 OR C.YB IS NOT NULL
UNION ALL
SELECT 'R3_KEY_TEST', 'all_termination_keys', CAST(NULL AS VARCHAR), 'keys_absent_from_policy_table', COALESCE(SUM(CASE WHEN IN_POL = 0 THEN 1 ELSE 0 END), 0)::VARCHAR, 2000001
FROM SSDB_PROD.LR_STRATEGY.tmp4_trm
UNION ALL
SELECT 'R3_KEY_TEST', 'all_termination_keys', CAST(NULL AS VARCHAR), 'keys_in_policy_table', COALESCE(SUM(IN_POL), 0)::VARCHAR, 2000002
FROM SSDB_PROD.LR_STRATEGY.tmp4_trm;

-- ====================================================================================================
-- R4. Policy table status or close-date columns. Question: does the policy table have a status, termination or close
--     date column that could be counted by year? The master build reads no such column from it, and the metadata
--     in 02 section K covers the transaction and rate tables only, so none is known. This lists the policy table's
--     columns whose names suggest one (status, term, clos, laps, surr, canc, end, expir, matur, death, activ, force,
--     trm, void) with their data type, and the column count of the table. Counts by status and by that date's year
--     are NOT run: no column is named yet. Name a column and the same counts go into this file.
-- ====================================================================================================
CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp4_out_r4 AS
SELECT 'R4_POLICY_COLUMNS' AS SECTION, 'POLICY_INFO' AS ITEM, CAST(NULL AS VARCHAR) AS COLUMN_NAME, 'column_count' AS METRIC, COUNT(*)::VARCHAR AS VALUE, 0 AS SORT_KEY
FROM LIFE_PROD.INFORMATION_SCHEMA.COLUMNS
WHERE UPPER(TABLE_CATALOG || '.' || TABLE_SCHEMA || '.' || TABLE_NAME) = UPPER('LIFE_PROD.LIF_MURKYLAKE.POLICY_INFO')
UNION ALL
SELECT 'R4_POLICY_COLUMNS', 'POLICY_INFO', C.COLUMN_NAME, 'data_type', C.DATA_TYPE, C.ORDINAL_POSITION
FROM LIFE_PROD.INFORMATION_SCHEMA.COLUMNS C
WHERE UPPER(C.TABLE_CATALOG || '.' || C.TABLE_SCHEMA || '.' || C.TABLE_NAME) = UPPER('LIFE_PROD.LIF_MURKYLAKE.POLICY_INFO')
    AND EXISTS (
        SELECT 1
        FROM (VALUES ('%STAT%'), ('%TERM%'), ('%CLOS%'), ('%LAPS%'), ('%SURR%'), ('%CANC%'), ('%END%'), ('%EXPIR%'),
                     ('%MATUR%'), ('%DEATH%'), ('%ACTIV%'), ('%FORCE%'), ('%TRM%'), ('%VOID%')) PT(PAT)
        WHERE UPPER(C.COLUMN_NAME) LIKE PT.PAT
    );

-- ====================================================================================================
-- R5. Bias check on the master. Question: by release-date (out of surrender) quarter, and by issue year x surrender
--     charge period, how many master keys are there, how many are in force at the release date, and how many of
--     those end within 0 to 90 days after it? Counts only. The master is read one row per key (as 03).
--     In force = a release date, no termination row dated before it, and no termination row whose date does not
--     parse (those keys cannot be placed, they are in no in-force count; undated_termination_keys counts them).
--     Ends within 0-90 days = in force and the key's first termination date is 0 to 90 days after the release date.
--     Quarter ITEMs: oos_<year>Q<n>; oos_missing = no release date; oos_before_<FIRST_YEAR>; oos_after_pull_year.
--     Cell ITEMs: issue_<year bucket>_scp_<periods>; scp_null = no surrender charge period.
-- ====================================================================================================
CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp4_m AS
SELECT
    M.KEY_ID
    , M.OOS
    , M.SCP
    , CASE
        WHEN M.OOS IS NULL THEN 99999
        WHEN YEAR(M.OOS) < P.FIRST_YEAR THEN 1
        WHEN YEAR(M.OOS) > YEAR(P.PULL_DATE) THEN 99000
        ELSE YEAR(M.OOS) * 10 + QUARTER(M.OOS)
    END AS QB
    , CASE
        WHEN M.ISS IS NULL THEN 9999
        WHEN YEAR(M.ISS) < P.FIRST_YEAR THEN P.FIRST_YEAR - 1
        WHEN YEAR(M.ISS) > YEAR(P.PULL_DATE) THEN 9000
        ELSE YEAR(M.ISS)
    END AS YB
FROM (
    SELECT
        POLICY_NUM AS KEY_ID
        , POLICY_OUT_OF_SURRENDER_DATE AS OOS
        , POLICY_ISSUE_DATE AS ISS
        , SURRENDER_CHARGE_PERIOD AS SCP
    FROM SSDB_PROD.LR_STRATEGY.nl_scratch
    QUALIFY ROW_NUMBER() OVER (PARTITION BY POLICY_NUM ORDER BY POLICY_OUT_OF_SURRENDER_DATE, POLICY_RENEWAL_CREDITING_RATE, OUT_OF_SURRENDER_ACCOUNT_VALUE) = 1
) M
CROSS JOIN SSDB_PROD.LR_STRATEGY.tmp4_param P;

CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp4_mf AS
SELECT
    Z.KEY_ID, Z.QB, Z.YB, Z.SCP, Z.IN_FORCE, Z.N_UNDATED
    , CASE WHEN Z.IN_FORCE = 1 AND Z.FIRST_D IS NOT NULL AND DATEDIFF('day', Z.OOS, Z.FIRST_D) <= 90 THEN 1 ELSE 0 END AS T90
FROM (
    SELECT
        M.KEY_ID, M.QB, M.YB, M.SCP, M.OOS, T.FIRST_D
        , COALESCE(T.N_UNDATED, 0) AS N_UNDATED
        , CASE
            WHEN M.OOS IS NOT NULL AND COALESCE(T.N_UNDATED, 0) = 0 AND (T.FIRST_D IS NULL OR T.FIRST_D >= M.OOS) THEN 1
            ELSE 0
        END AS IN_FORCE
    FROM SSDB_PROD.LR_STRATEGY.tmp4_m M
    LEFT JOIN SSDB_PROD.LR_STRATEGY.tmp4_trm0 T ON M.KEY_ID = T.KEY_ID
) Z;

CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp4_r5q AS
SELECT
    QB
    , CASE
        WHEN QB = 99999 THEN 'oos_missing'
        WHEN QB = 99000 THEN 'oos_after_pull_year'
        WHEN QB = 1 THEN 'oos_before_' || CAST((SELECT FIRST_YEAR FROM SSDB_PROD.LR_STRATEGY.tmp4_param) AS VARCHAR)
        ELSE 'oos_' || SUBSTR(CAST(QB AS VARCHAR), 1, 4) || 'Q' || SUBSTR(CAST(QB AS VARCHAR), 5, 1)
    END AS ITEM
    , COUNT(*) AS N_POL, SUM(IN_FORCE) AS N_INF, SUM(T90) AS N_T90
FROM SSDB_PROD.LR_STRATEGY.tmp4_mf
GROUP BY QB;

CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp4_r5c AS
SELECT
    F.YB, F.SCP, Y.LABEL
    , COUNT(*) AS N_POL, SUM(F.IN_FORCE) AS N_INF, SUM(F.T90) AS N_T90
FROM SSDB_PROD.LR_STRATEGY.tmp4_mf F
JOIN SSDB_PROD.LR_STRATEGY.tmp4_yr Y ON F.YB = Y.YB
GROUP BY F.YB, F.SCP, Y.LABEL;

CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp4_out_r5 AS
SELECT 'R5_BIAS_OOS_QUARTER' AS SECTION, ITEM, 'POLICY_OUT_OF_SURRENDER_DATE' AS COLUMN_NAME, 'policies' AS METRIC, N_POL::VARCHAR AS VALUE, QB * 10 + 1 AS SORT_KEY
FROM SSDB_PROD.LR_STRATEGY.tmp4_r5q
UNION ALL
SELECT 'R5_BIAS_OOS_QUARTER', ITEM, 'POLICY_OUT_OF_SURRENDER_DATE', 'in_force_at_oos', N_INF::VARCHAR, QB * 10 + 2
FROM SSDB_PROD.LR_STRATEGY.tmp4_r5q
UNION ALL
SELECT 'R5_BIAS_OOS_QUARTER', ITEM, 'POLICY_OUT_OF_SURRENDER_DATE', 'terminated_0_90_days_after_oos', N_T90::VARCHAR, QB * 10 + 3
FROM SSDB_PROD.LR_STRATEGY.tmp4_r5q
UNION ALL
SELECT 'R5_BIAS_OOS_QUARTER', 'all', CAST(NULL AS VARCHAR), 'policies', COUNT(*)::VARCHAR, -3
FROM SSDB_PROD.LR_STRATEGY.tmp4_mf
UNION ALL
SELECT 'R5_BIAS_OOS_QUARTER', 'all', CAST(NULL AS VARCHAR), 'undated_termination_keys', COALESCE(SUM(CASE WHEN N_UNDATED > 0 THEN 1 ELSE 0 END), 0)::VARCHAR, -2
FROM SSDB_PROD.LR_STRATEGY.tmp4_mf
UNION ALL
SELECT 'R5_BIAS_ISSUE_SCP', 'issue_' || LABEL || '_scp_' || COALESCE(CAST(SCP AS VARCHAR), 'null'), 'POLICY_ISSUE_DATE, SURRENDER_CHARGE_PERIOD', 'policies'
    , N_POL::VARCHAR, YB * 1000 + COALESCE(SCP + 1, 99) * 10 + 1
FROM SSDB_PROD.LR_STRATEGY.tmp4_r5c
UNION ALL
SELECT 'R5_BIAS_ISSUE_SCP', 'issue_' || LABEL || '_scp_' || COALESCE(CAST(SCP AS VARCHAR), 'null'), 'POLICY_ISSUE_DATE, SURRENDER_CHARGE_PERIOD', 'in_force_at_oos'
    , N_INF::VARCHAR, YB * 1000 + COALESCE(SCP + 1, 99) * 10 + 2
FROM SSDB_PROD.LR_STRATEGY.tmp4_r5c
UNION ALL
SELECT 'R5_BIAS_ISSUE_SCP', 'issue_' || LABEL || '_scp_' || COALESCE(CAST(SCP AS VARCHAR), 'null'), 'POLICY_ISSUE_DATE, SURRENDER_CHARGE_PERIOD', 'terminated_0_90_days_after_oos'
    , N_T90::VARCHAR, YB * 1000 + COALESCE(SCP + 1, 99) * 10 + 3
FROM SSDB_PROD.LR_STRATEGY.tmp4_r5c;

-- ====================================================================================================
-- R6. Population keys with no transaction row. Question: of the population keys (as 02), how many have no row at
--     all in the transaction table (any function, any key length), by the policy table's issue year? No status
--     column of the policy table is named (see R4), so no split by status is run.
-- ====================================================================================================
CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp4_nt AS
SELECT P.KEY_ID, P.YB, CASE WHEN X.KEY_ID IS NULL THEN 1 ELSE 0 END AS NO_TXN
FROM SSDB_PROD.LR_STRATEGY.tmp4_pop P
LEFT JOIN (SELECT DISTINCT KEY_ID FROM SSDB_PROD.LR_STRATEGY.tmp4_txd) X ON P.KEY_ID = X.KEY_ID;

CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp4_r6c AS
SELECT N.YB, Y.LABEL, COUNT(*) AS N_POP, SUM(N.NO_TXN) AS N_NO
FROM SSDB_PROD.LR_STRATEGY.tmp4_nt N
JOIN SSDB_PROD.LR_STRATEGY.tmp4_yr Y ON N.YB = Y.YB
GROUP BY N.YB, Y.LABEL;

CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp4_out_r6 AS
SELECT 'R6_NO_TXN_ROWS' AS SECTION, 'issue_year_' || LABEL AS ITEM, 'POLICY_ISSUE_DTE' AS COLUMN_NAME, 'population_keys' AS METRIC, N_POP::VARCHAR AS VALUE, YB * 10 + 1 AS SORT_KEY
FROM SSDB_PROD.LR_STRATEGY.tmp4_r6c
UNION ALL
SELECT 'R6_NO_TXN_ROWS', 'issue_year_' || LABEL, 'POLICY_ISSUE_DTE', 'population_keys_no_txn_rows', N_NO::VARCHAR, YB * 10 + 2
FROM SSDB_PROD.LR_STRATEGY.tmp4_r6c
UNION ALL
SELECT 'R6_NO_TXN_ROWS', 'all', CAST(NULL AS VARCHAR), 'population_keys', COUNT(*)::VARCHAR, 200001
FROM SSDB_PROD.LR_STRATEGY.tmp4_nt
UNION ALL
SELECT 'R6_NO_TXN_ROWS', 'all', CAST(NULL AS VARCHAR), 'population_keys_no_txn_rows', COALESCE(SUM(NO_TXN), 0)::VARCHAR, 200002
FROM SSDB_PROD.LR_STRATEGY.tmp4_nt;

-- ====================================================================================================
-- RESULT: everything, ordered by section then sort key (the sort key is dropped).
-- ====================================================================================================
SELECT * EXCLUDE (SORT_KEY)
FROM (
    SELECT * FROM SSDB_PROD.LR_STRATEGY.tmp4_out_r1
    UNION ALL SELECT * FROM SSDB_PROD.LR_STRATEGY.tmp4_out_r2
    UNION ALL SELECT * FROM SSDB_PROD.LR_STRATEGY.tmp4_out_r3
    UNION ALL SELECT * FROM SSDB_PROD.LR_STRATEGY.tmp4_out_r4
    UNION ALL SELECT * FROM SSDB_PROD.LR_STRATEGY.tmp4_out_r5
    UNION ALL SELECT * FROM SSDB_PROD.LR_STRATEGY.tmp4_out_r6
)
ORDER BY SECTION, SORT_KEY, ITEM, COLUMN_NAME, METRIC;
