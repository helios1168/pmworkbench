-- Checks of the master table and of the steps that build it. Read only: the only objects created are TEMPORARY tables.
-- One Run All, one result: SECTION, ITEM, COLUMN_NAME, METRIC, VALUE (all text), ordered by section.
-- Only counts, shares, dates, numeric min / median / max and value counts come back. The key column is never selected:
-- only counts of it (sections A and B). No row-level output anywhere.
-- Sections: A grain, B every column, C step-by-step attrition, D termination transactions, E follow-on rate history,
--           F initial-rate agreement, G rate scale, H end timing, I sales source, J balance, K metadata.

-- ====================================================================================================
-- STEPS: the build query's pieces, recomputed from the source tables as temporary tables (same logic).
-- ====================================================================================================

-- Population: the units the build starts from.
CREATE OR REPLACE TEMPORARY TABLE tmp_pop AS
SELECT POL.{{C001}} AS KEY_ID
FROM {{T01}} POL
INNER JOIN {{T02}} PROD
    ON POL.{{C002}} = PROD.{{C002}}
        AND PROD.{{C003}} = POL.{{C003}}
WHERE PROD.{{C004}} = '{{V01}}'
    AND POL.{{C005}} = '{{V02}}'
    AND LENGTH(POL.{{C001}}) = 8
    AND UPPER(PROD.{{C006}}) NOT LIKE '{{V03}}'
    AND POL.{{C007}} NOT IN ('{{V04}}')
    AND PROD.{{C008}} NOT LIKE '{{V05}}'
    AND PROD.{{C008}} NOT LIKE '{{V06}}'
    AND POL.{{C009}} >= '2016-01-01';

-- Issue transaction, one row per unit (latest effective date, then latest item).
CREATE OR REPLACE TEMPORARY TABLE tmp_iss AS
SELECT
    {{C010}}
    , TRY_TO_DATE({{C011}}::VARCHAR, 'YYYYMMDD') AS {{C011}}
    , CASE
        WHEN {{C012}} <> 0 THEN TRY_TO_DATE({{C012}}::VARCHAR, 'YYYYMMDD')
        ELSE TRY_TO_DATE({{C011}}::VARCHAR, 'YYYYMMDD')
    END AS {{C012}}
    , {{C013}}
    , {{C014}}
FROM {{T03}}
WHERE {{C015}} = '{{V07}}'
    AND LENGTH({{C010}}) = 8
QUALIFY ROW_NUMBER() OVER (
    PARTITION BY {{C010}}
    ORDER BY {{C011}} DESC, {{C016}} DESC
) = 1;

-- Termination transactions, all rows (the build does not reduce them to one per unit).
CREATE OR REPLACE TEMPORARY TABLE tmp_trm AS
SELECT
    {{C010}}
    , TRY_TO_DATE({{C011}}::VARCHAR, 'YYYYMMDD') AS {{C011}}
FROM {{T03}}
WHERE {{C015}} = '{{V08}}';

-- Details per unit.
CREATE OR REPLACE TEMPORARY TABLE tmp_details AS
SELECT {{C017}}, {{C018}}, {{C019}}
FROM {{T04}};

-- Hold period per product: the index of the first zero in the 17-step schedule.
CREATE OR REPLACE TEMPORARY TABLE tmp_prodd AS
SELECT
    {{C020}}
    , {{C021}}
    , CASE
        WHEN {{C022}} = 0 THEN 0
        WHEN {{C023}} = 0 THEN 1
        WHEN {{C024}} = 0 THEN 2
        WHEN {{C025}} = 0 THEN 3
        WHEN {{C026}} = 0 THEN 4
        WHEN {{C027}} = 0 THEN 5
        WHEN {{C028}} = 0 THEN 6
        WHEN {{C029}} = 0 THEN 7
        WHEN {{C030}} = 0 THEN 8
        WHEN {{C031}} = 0 THEN 9
        WHEN {{C032}} = 0 THEN 10
        WHEN {{C033}} = 0 THEN 11
        WHEN {{C034}} = 0 THEN 12
        WHEN {{C035}} = 0 THEN 13
        WHEN {{C036}} = 0 THEN 14
        WHEN {{C037}} = 0 THEN 15
        WHEN {{C038}} = 0 THEN 16
    END AS {{C039}}
FROM {{T05}};

-- Rate table rows, with the band minimum derived from the band code.
CREATE OR REPLACE TEMPORARY TABLE tmp_rates_raw AS
SELECT
    TRY_TO_DATE({{C040}}::VARCHAR, 'YYYYMMDD') AS {{C040}}
    , TRY_TO_DATE({{C041}}::VARCHAR, 'YYYYMMDD') AS {{C041}}
    , {{C042}}
    , {{C043}}
    , {{C044}}
    , CASE
        WHEN {{C044}} = '{{V09}}' THEN {{V10}}
        WHEN {{C044}} = '{{V11}}' THEN {{V12}}
        WHEN {{C044}} = '{{V13}}' THEN {{V14}}
        WHEN {{C044}} = '{{V15}}' THEN {{V16}}
        ELSE 0
    END AS {{C045}}
    , {{C046}}
    , {{C047}}
    , {{C048}}
FROM {{T06}};

-- Initial rate rows (not the follow-on code), each joined to its follow-on rows. FOLLOW_ITEM is null when none link.
CREATE OR REPLACE TEMPORARY TABLE tmp_rates AS
SELECT RI.*, RF.{{C047}} AS FOLLOW_ITEM
FROM tmp_rates_raw RI
LEFT JOIN tmp_rates_raw RF
    ON RI.{{C042}} = RF.{{C042}}
        AND RI.{{C043}} = RF.{{C043}}
        AND RI.{{C048}} = RF.{{C047}}
        AND RF.{{C044}} = '{{V17}}'
WHERE RI.{{C044}} <> '{{V17}}';

-- Build chain, before the join to the population: issue + details, + product, + rate match (all matching rows),
-- then one row per unit (highest band minimum, latest rate start) with the release date.
CREATE OR REPLACE TEMPORARY TABLE tmp_oa3 AS
SELECT
    ISS.{{C010}} AS KEY_ID
    , ISS.{{C011}} AS ISS_DATE
    , ISS.{{C012}} AS RATE_DATE
    , ISS.{{C013}} AS ISS_RATE
    , ISS.{{C014}} AS DEPOSIT
    , DET.{{C018}} AS COMPANY
    , DET.{{C019}} AS PLAN_CODE
FROM tmp_iss ISS
JOIN tmp_details DET
    ON ISS.{{C010}} = DET.{{C017}};

CREATE OR REPLACE TEMPORARY TABLE tmp_oa4 AS
SELECT O.*, PD.{{C039}} AS HOLD_YEARS
FROM tmp_oa3 O
JOIN tmp_prodd PD
    ON O.COMPANY = PD.{{C020}}
        AND O.PLAN_CODE = PD.{{C021}};

CREATE OR REPLACE TEMPORARY TABLE tmp_oa5 AS
SELECT
    O.*
    , R.{{C045}} AS MIN_AMT
    , R.{{C040}} AS BAND_START
    , R.{{C046}} AS INIT_CURRENT
FROM tmp_oa4 O
JOIN tmp_rates R
    ON O.COMPANY = R.{{C042}}
        AND O.PLAN_CODE = R.{{C043}}
        AND R.{{C040}} IS NOT NULL
        AND O.RATE_DATE BETWEEN R.{{C040}} AND R.{{C041}}
        AND O.DEPOSIT >= R.{{C045}};

CREATE OR REPLACE TEMPORARY TABLE tmp_oa5q AS
SELECT O.*, DATEADD(YEAR, O.HOLD_YEARS, O.ISS_DATE) AS RELEASE_DATE
FROM tmp_oa5 O
QUALIFY ROW_NUMBER() OVER (PARTITION BY O.KEY_ID ORDER BY O.MIN_AMT DESC, O.BAND_START DESC) = 1;

-- Population rows after each step (population joined to the step's result, as the build joins them).
CREATE OR REPLACE TEMPORARY TABLE tmp_steps AS
SELECT 1 AS STEP_NO, '1_population' AS STEP_NAME, KEY_ID FROM tmp_pop
UNION ALL
SELECT 2, '2_issue_txn', PH.KEY_ID
FROM tmp_pop PH JOIN tmp_iss ISS ON PH.KEY_ID = ISS.{{C010}}
UNION ALL
SELECT 3, '3_details', PH.KEY_ID
FROM tmp_pop PH JOIN tmp_oa3 O ON PH.KEY_ID = O.KEY_ID
UNION ALL
SELECT 4, '4_product', PH.KEY_ID
FROM tmp_pop PH JOIN tmp_oa4 O ON PH.KEY_ID = O.KEY_ID
UNION ALL
SELECT 5, '5_rate_match', PH.KEY_ID
FROM tmp_pop PH JOIN tmp_oa5 O ON PH.KEY_ID = O.KEY_ID
UNION ALL
SELECT 6, '6_hold_period', PH.KEY_ID
FROM tmp_pop PH JOIN tmp_oa5q O ON PH.KEY_ID = O.KEY_ID
WHERE O.HOLD_YEARS IS NOT NULL
UNION ALL
SELECT 7, '7_final', PH.KEY_ID
FROM tmp_pop PH
JOIN tmp_oa5q O ON PH.KEY_ID = O.KEY_ID
LEFT JOIN tmp_trm TRM ON PH.KEY_ID = TRM.{{C010}}
WHERE O.RELEASE_DATE <= '2026-09-01';

-- ====================================================================================================
-- A. Grain. Question: is the master table one row per unit? Rows, distinct keys, keys on 2+ rows.
-- ====================================================================================================
CREATE OR REPLACE TEMPORARY TABLE tmp_out_a AS
SELECT 'A_GRAIN' AS SECTION, 'master' AS ITEM, CAST(NULL AS VARCHAR) AS COLUMN_NAME, 'row_count' AS METRIC, COUNT(*)::VARCHAR AS VALUE, 10 AS SORT_KEY
FROM {{T07}}
UNION ALL
SELECT 'A_GRAIN', 'master', '{{C001}}', 'distinct_count', COUNT(DISTINCT {{C001}})::VARCHAR, 20
FROM {{T07}}
UNION ALL
SELECT 'A_GRAIN', 'master', '{{C001}}', 'keys_on_2plus_rows', COUNT(*)::VARCHAR, 30
FROM (SELECT {{C001}} FROM {{T07}} GROUP BY {{C001}} HAVING COUNT(*) > 1);

-- ====================================================================================================
-- B. Every master column. Question: how complete and how varied is each column?
--    null_share, distinct_count; dates min / max; numerics min / p50 / max; value_count per value when the column
--    has <= 30 distinct values (dates excluded). The key column gets null_share and distinct_count only.
--    KIND: T text, N numeric, D date (the kind is fixed here: a wrong kind fails the cast loudly).
-- ====================================================================================================
CREATE OR REPLACE TEMPORARY TABLE tmp_cols AS
SELECT 1 AS ORD, '{{C049}}' AS COL, 'T' AS KIND, CAST({{C049}} AS VARCHAR) AS V, CAST(NULL AS DOUBLE) AS N, CAST(NULL AS DATE) AS D FROM {{T07}}
UNION ALL SELECT 2, '{{C050}}', 'T', CAST({{C050}} AS VARCHAR), CAST(NULL AS DOUBLE), CAST(NULL AS DATE) FROM {{T07}}
UNION ALL SELECT 3, '{{C051}}', 'T', CAST({{C051}} AS VARCHAR), CAST(NULL AS DOUBLE), CAST(NULL AS DATE) FROM {{T07}}
UNION ALL SELECT 4, '{{C004}}', 'T', CAST({{C004}} AS VARCHAR), CAST(NULL AS DOUBLE), CAST(NULL AS DATE) FROM {{T07}}
UNION ALL SELECT 5, '{{C008}}', 'T', CAST({{C008}} AS VARCHAR), CAST(NULL AS DOUBLE), CAST(NULL AS DATE) FROM {{T07}}
UNION ALL SELECT 6, '{{C052}}', 'T', CAST({{C052}} AS VARCHAR), CAST(NULL AS DOUBLE), CAST(NULL AS DATE) FROM {{T07}}
UNION ALL SELECT 7, '{{C053}}', 'T', CAST({{C053}} AS VARCHAR), CAST(NULL AS DOUBLE), CAST(NULL AS DATE) FROM {{T07}}
UNION ALL SELECT 8, '{{C054}}', 'T', CAST({{C054}} AS VARCHAR), CAST(NULL AS DOUBLE), CAST(NULL AS DATE) FROM {{T07}}
UNION ALL SELECT 9, '{{C055}}', 'D', CAST({{C055}} AS VARCHAR), CAST(NULL AS DOUBLE), CAST({{C055}} AS DATE) FROM {{T07}}
UNION ALL SELECT 10, '{{C056}}', 'D', CAST({{C056}} AS VARCHAR), CAST(NULL AS DOUBLE), CAST({{C056}} AS DATE) FROM {{T07}}
UNION ALL SELECT 11, '{{C057}}', 'D', CAST({{C057}} AS VARCHAR), CAST(NULL AS DOUBLE), CAST({{C057}} AS DATE) FROM {{T07}}
UNION ALL SELECT 12, '{{C058}}', 'N', CAST({{C058}} AS VARCHAR), CAST({{C058}} AS DOUBLE), CAST(NULL AS DATE) FROM {{T07}}
UNION ALL SELECT 13, '{{C059}}', 'D', CAST({{C059}} AS VARCHAR), CAST(NULL AS DOUBLE), CAST({{C059}} AS DATE) FROM {{T07}}
UNION ALL SELECT 14, '{{C060}}', 'T', CAST({{C060}} AS VARCHAR), CAST(NULL AS DOUBLE), CAST(NULL AS DATE) FROM {{T07}}
UNION ALL SELECT 15, '{{C061}}', 'T', CAST({{C061}} AS VARCHAR), CAST(NULL AS DOUBLE), CAST(NULL AS DATE) FROM {{T07}}
UNION ALL SELECT 16, '{{C062}}', 'T', CAST({{C062}} AS VARCHAR), CAST(NULL AS DOUBLE), CAST(NULL AS DATE) FROM {{T07}}
UNION ALL SELECT 17, '{{C063}}', 'T', CAST({{C063}} AS VARCHAR), CAST(NULL AS DOUBLE), CAST(NULL AS DATE) FROM {{T07}}
UNION ALL SELECT 18, '{{C003}}', 'T', CAST({{C003}} AS VARCHAR), CAST(NULL AS DOUBLE), CAST(NULL AS DATE) FROM {{T07}}
UNION ALL SELECT 19, '{{C039}}', 'N', CAST({{C039}} AS VARCHAR), CAST({{C039}} AS DOUBLE), CAST(NULL AS DATE) FROM {{T07}}
UNION ALL SELECT 20, '{{C064}}', 'T', CAST({{C064}} AS VARCHAR), CAST(NULL AS DOUBLE), CAST(NULL AS DATE) FROM {{T07}}
UNION ALL SELECT 21, '{{C045}}', 'N', CAST({{C045}} AS VARCHAR), CAST({{C045}} AS DOUBLE), CAST(NULL AS DATE) FROM {{T07}}
UNION ALL SELECT 22, '{{C065}}', 'D', CAST({{C065}} AS VARCHAR), CAST(NULL AS DOUBLE), CAST({{C065}} AS DATE) FROM {{T07}}
UNION ALL SELECT 23, '{{C066}}', 'D', CAST({{C066}} AS VARCHAR), CAST(NULL AS DOUBLE), CAST({{C066}} AS DATE) FROM {{T07}}
UNION ALL SELECT 24, '{{C067}}', 'D', CAST({{C067}} AS VARCHAR), CAST(NULL AS DOUBLE), CAST({{C067}} AS DATE) FROM {{T07}}
UNION ALL SELECT 25, '{{C068}}', 'N', CAST({{C068}} AS VARCHAR), CAST({{C068}} AS DOUBLE), CAST(NULL AS DATE) FROM {{T07}}
UNION ALL SELECT 26, '{{C069}}', 'N', CAST({{C069}} AS VARCHAR), CAST({{C069}} AS DOUBLE), CAST(NULL AS DATE) FROM {{T07}}
UNION ALL SELECT 27, '{{C070}}', 'N', CAST({{C070}} AS VARCHAR), CAST({{C070}} AS DOUBLE), CAST(NULL AS DATE) FROM {{T07}}
UNION ALL SELECT 28, '{{C071}}', 'D', CAST({{C071}} AS VARCHAR), CAST(NULL AS DOUBLE), CAST({{C071}} AS DATE) FROM {{T07}}
UNION ALL SELECT 29, '{{C072}}', 'N', CAST({{C072}} AS VARCHAR), CAST({{C072}} AS DOUBLE), CAST(NULL AS DATE) FROM {{T07}}
UNION ALL SELECT 30, '{{C073}}', 'T', CAST({{C073}} AS VARCHAR), CAST(NULL AS DOUBLE), CAST(NULL AS DATE) FROM {{T07}};

CREATE OR REPLACE TEMPORARY TABLE tmp_colstat AS
SELECT
    ORD, COL, KIND
    , COUNT(*) AS N_ROWS, COUNT(V) AS N_VAL, COUNT(DISTINCT V) AS N_DIST
    , MIN(D) AS MIN_D, MAX(D) AS MAX_D
    , MIN(N) AS MIN_N, MEDIAN(N) AS MID_N, MAX(N) AS MAX_N
FROM tmp_cols
GROUP BY ORD, COL, KIND;

CREATE OR REPLACE TEMPORARY TABLE tmp_out_b AS
SELECT 'B_COLUMNS' AS SECTION, 'master' AS ITEM, COL AS COLUMN_NAME, 'null_share' AS METRIC, ROUND(1 - N_VAL * 1.0 / NULLIF(N_ROWS, 0), 4)::VARCHAR AS VALUE, ORD * 10 + 1 AS SORT_KEY
FROM tmp_colstat
UNION ALL
SELECT 'B_COLUMNS', 'master', COL, 'distinct_count', N_DIST::VARCHAR, ORD * 10 + 2 FROM tmp_colstat
UNION ALL
SELECT 'B_COLUMNS', 'master', COL, 'min_date', MIN_D::VARCHAR, ORD * 10 + 3 FROM tmp_colstat WHERE KIND = 'D'
UNION ALL
SELECT 'B_COLUMNS', 'master', COL, 'max_date', MAX_D::VARCHAR, ORD * 10 + 4 FROM tmp_colstat WHERE KIND = 'D'
UNION ALL
SELECT 'B_COLUMNS', 'master', COL, 'min', MIN_N::VARCHAR, ORD * 10 + 5 FROM tmp_colstat WHERE KIND = 'N'
UNION ALL
SELECT 'B_COLUMNS', 'master', COL, 'p50', MID_N::VARCHAR, ORD * 10 + 6 FROM tmp_colstat WHERE KIND = 'N'
UNION ALL
SELECT 'B_COLUMNS', 'master', COL, 'max', MAX_N::VARCHAR, ORD * 10 + 7 FROM tmp_colstat WHERE KIND = 'N'
UNION ALL
SELECT 'B_COLUMNS', C.V, C.COL, 'value_count', COUNT(*)::VARCHAR, S.ORD * 10 + 8
FROM tmp_cols C
JOIN tmp_colstat S ON C.COL = S.COL
WHERE S.KIND <> 'D' AND S.N_DIST <= 30 AND C.V IS NOT NULL
GROUP BY C.V, C.COL, S.ORD
UNION ALL
SELECT 'B_COLUMNS', 'master', '{{C001}}', 'null_share', ROUND(1 - COUNT({{C001}}) * 1.0 / NULLIF(COUNT(*), 0), 4)::VARCHAR, 1
FROM {{T07}}
UNION ALL
SELECT 'B_COLUMNS', 'master', '{{C001}}', 'distinct_count', COUNT(DISTINCT {{C001}})::VARCHAR, 2
FROM {{T07}};

-- ====================================================================================================
-- C. Attrition. Question: how many units survive each step of the build, recomputed from the source tables?
--    unit_count = distinct keys, row_count = rows (population joined to the step, so duplicates and fan-out show).
--    Step 5 is before the one-row-per-unit reduction. Step 7 also includes the termination join, so its row_count is
--    the row count the master table should have, and its unit_count the distinct keys it should have.
-- ====================================================================================================
CREATE OR REPLACE TEMPORARY TABLE tmp_out_c AS
SELECT 'C_STEPS' AS SECTION, STEP_NAME AS ITEM, CAST(NULL AS VARCHAR) AS COLUMN_NAME, 'unit_count' AS METRIC, COUNT(DISTINCT KEY_ID)::VARCHAR AS VALUE, STEP_NO * 10 AS SORT_KEY
FROM tmp_steps
GROUP BY STEP_NO, STEP_NAME
UNION ALL
SELECT 'C_STEPS', STEP_NAME, CAST(NULL AS VARCHAR), 'row_count', COUNT(*)::VARCHAR, STEP_NO * 10 + 1
FROM tmp_steps
GROUP BY STEP_NO, STEP_NAME;

-- ====================================================================================================
-- D. Termination transactions. Question: how many termination rows does each population unit have, and when there
--    are 2+, do their dates differ? (Dates are compared among the non-null ones.)
-- ====================================================================================================
CREATE OR REPLACE TEMPORARY TABLE tmp_term_per AS
SELECT P.KEY_ID, COUNT(T.{{C010}}) AS N_TRM, COUNT(DISTINCT T.{{C011}}) AS N_DATES
FROM (SELECT DISTINCT KEY_ID FROM tmp_pop) P
LEFT JOIN tmp_trm T ON P.KEY_ID = T.{{C010}}
GROUP BY P.KEY_ID;

CREATE OR REPLACE TEMPORARY TABLE tmp_out_d AS
SELECT 'D_TERMINATION' AS SECTION, L.ITEM, CAST(NULL AS VARCHAR) AS COLUMN_NAME, 'unit_count' AS METRIC, COALESCE(H.N, 0)::VARCHAR AS VALUE, L.SORT_KEY
FROM (VALUES ('n_0', 10), ('n_1', 20), ('n_2plus', 30), ('n_2plus_dates_differ', 40), ('n_2plus_dates_same', 50)) L(ITEM, SORT_KEY)
LEFT JOIN (
    SELECT CASE WHEN N_TRM = 0 THEN 'n_0' WHEN N_TRM = 1 THEN 'n_1' ELSE 'n_2plus' END AS ITEM, COUNT(*) AS N
    FROM tmp_term_per
    GROUP BY 1
    UNION ALL
    SELECT CASE WHEN N_DATES > 1 THEN 'n_2plus_dates_differ' ELSE 'n_2plus_dates_same' END, COUNT(*)
    FROM tmp_term_per
    WHERE N_TRM >= 2
    GROUP BY 1
) H ON L.ITEM = H.ITEM;

-- ====================================================================================================
-- E. Follow-on rate history. Question: in the rate table, are follow-on rows unique per (company, code, item),
--    are their dates filled, and how many initial rows link to a follow-on row at all?
-- ====================================================================================================
CREATE OR REPLACE TEMPORARY TABLE tmp_fo_keys AS
SELECT {{C042}} AS CO, {{C043}} AS CD, {{C047}} AS IT, COUNT(*) AS N
FROM tmp_rates_raw
WHERE {{C044}} = '{{V17}}'
GROUP BY {{C042}}, {{C043}}, {{C047}};

CREATE OR REPLACE TEMPORARY TABLE tmp_out_e AS
SELECT 'E_FOLLOWON_RATES' AS SECTION, 'followon_rows' AS ITEM, CAST(NULL AS VARCHAR) AS COLUMN_NAME, 'row_count' AS METRIC, COUNT(*)::VARCHAR AS VALUE, 10 AS SORT_KEY
FROM tmp_rates_raw
WHERE {{C044}} = '{{V17}}'
UNION ALL
SELECT 'E_FOLLOWON_RATES', 'followon_keys_1_row', CAST(NULL AS VARCHAR), 'key_count', COUNT(*)::VARCHAR, 20 FROM tmp_fo_keys WHERE N = 1
UNION ALL
SELECT 'E_FOLLOWON_RATES', 'followon_keys_2plus_rows', CAST(NULL AS VARCHAR), 'key_count', COUNT(*)::VARCHAR, 30 FROM tmp_fo_keys WHERE N > 1
UNION ALL
SELECT 'E_FOLLOWON_RATES', 'followon_rows', '{{C040}}', 'null_share', ROUND(AVG(CASE WHEN {{C040}} IS NULL THEN 1.0 ELSE 0.0 END), 4)::VARCHAR, 40
FROM tmp_rates_raw
WHERE {{C044}} = '{{V17}}'
UNION ALL
SELECT 'E_FOLLOWON_RATES', 'followon_rows', '{{C041}}', 'null_share', ROUND(AVG(CASE WHEN {{C041}} IS NULL THEN 1.0 ELSE 0.0 END), 4)::VARCHAR, 50
FROM tmp_rates_raw
WHERE {{C044}} = '{{V17}}'
UNION ALL
SELECT 'E_FOLLOWON_RATES', 'initial_rows', CAST(NULL AS VARCHAR), 'row_count', COUNT(*)::VARCHAR, 60
FROM tmp_rates_raw
WHERE {{C044}} <> '{{V17}}'
UNION ALL
SELECT 'E_FOLLOWON_RATES', 'initial_rows_linked', CAST(NULL AS VARCHAR), 'row_count', COUNT(K.IT)::VARCHAR, 70
FROM tmp_rates_raw I
LEFT JOIN tmp_fo_keys K
    ON I.{{C042}} = K.CO AND I.{{C043}} = K.CD AND I.{{C048}} = K.IT
WHERE I.{{C044}} <> '{{V17}}'
UNION ALL
SELECT 'E_FOLLOWON_RATES', 'initial_rows_not_linked', CAST(NULL AS VARCHAR), 'row_count', COUNT(*)::VARCHAR, 80
FROM tmp_rates_raw I
LEFT JOIN tmp_fo_keys K
    ON I.{{C042}} = K.CO AND I.{{C043}} = K.CD AND I.{{C048}} = K.IT
WHERE I.{{C044}} <> '{{V17}}' AND K.IT IS NULL;

-- ====================================================================================================
-- F. Initial-rate agreement. Question: does the issue transaction's rate equal the linked initial rate row's current
--    rate, or only after x100 or /100? Units: population units that reach step 4 (issue, details, product).
--    no_link = no initial rate row matched; null_rate = either rate is null. Tolerance 0.000001.
-- ====================================================================================================
CREATE OR REPLACE TEMPORARY TABLE tmp_rate_cmp AS
SELECT
    B.KEY_ID
    , CASE
        WHEN Q.KEY_ID IS NULL THEN 'no_link'
        WHEN Q.ISS_RATE IS NULL OR Q.INIT_CURRENT IS NULL THEN 'null_rate'
        WHEN ABS(Q.ISS_RATE - Q.INIT_CURRENT) < 0.000001 THEN 'equal'
        WHEN ABS(Q.ISS_RATE * 100 - Q.INIT_CURRENT) < 0.000001 THEN 'equal_x100'
        WHEN ABS(Q.ISS_RATE / 100 - Q.INIT_CURRENT) < 0.000001 THEN 'equal_div100'
        ELSE 'other'
    END AS ITEM
FROM (SELECT DISTINCT KEY_ID FROM tmp_oa4 WHERE KEY_ID IN (SELECT KEY_ID FROM tmp_pop)) B
LEFT JOIN tmp_oa5q Q ON B.KEY_ID = Q.KEY_ID;

CREATE OR REPLACE TEMPORARY TABLE tmp_out_f AS
SELECT 'F_INITIAL_RATE' AS SECTION, L.ITEM, CAST(NULL AS VARCHAR) AS COLUMN_NAME, 'unit_count' AS METRIC, COALESCE(H.N, 0)::VARCHAR AS VALUE, L.SORT_KEY
FROM (VALUES ('equal', 10), ('equal_x100', 20), ('equal_div100', 30), ('other', 40), ('null_rate', 50), ('no_link', 60)) L(ITEM, SORT_KEY)
LEFT JOIN (SELECT ITEM, COUNT(*) AS N FROM tmp_rate_cmp GROUP BY ITEM) H ON L.ITEM = H.ITEM;

-- ====================================================================================================
-- G. Rate scale. Question: are the initial and follow-on rates in the master table on the same scale?
--    Rows by value: < 1, 1 to 20, > 20, null.
-- ====================================================================================================
CREATE OR REPLACE TEMPORARY TABLE tmp_out_g AS
SELECT 'G_RATE_SCALE' AS SECTION, L.ITEM, L.COLUMN_NAME, 'row_count' AS METRIC, COALESCE(H.N, 0)::VARCHAR AS VALUE, L.SORT_KEY
FROM (VALUES
    ('lt_1', '{{C068}}', 10), ('1_to_20', '{{C068}}', 20),
    ('gt_20', '{{C068}}', 30), ('null', '{{C068}}', 40),
    ('lt_1', '{{C069}}', 50), ('1_to_20', '{{C069}}', 60),
    ('gt_20', '{{C069}}', 70), ('null', '{{C069}}', 80)
) L(ITEM, COLUMN_NAME, SORT_KEY)
LEFT JOIN (
    SELECT CASE WHEN {{C068}} IS NULL THEN 'null' WHEN {{C068}} < 1 THEN 'lt_1'
                WHEN {{C068}} <= 20 THEN '1_to_20' ELSE 'gt_20' END AS ITEM
        , '{{C068}}' AS COLUMN_NAME, COUNT(*) AS N
    FROM {{T07}}
    GROUP BY 1
    UNION ALL
    SELECT CASE WHEN {{C069}} IS NULL THEN 'null' WHEN {{C069}} < 1 THEN 'lt_1'
                WHEN {{C069}} <= 20 THEN '1_to_20' ELSE 'gt_20' END
        , '{{C069}}', COUNT(*)
    FROM {{T07}}
    GROUP BY 1
) H ON L.ITEM = H.ITEM AND L.COLUMN_NAME = H.COLUMN_NAME;

-- ====================================================================================================
-- H. End timing. Question: how long after the release date do units end (days, end date minus release date), and
--    how are release dates spread over months? none = no end date; before = end date earlier than release date.
-- ====================================================================================================
CREATE OR REPLACE TEMPORARY TABLE tmp_out_h AS
SELECT 'H_END_TIMING' AS SECTION, L.ITEM, '{{C057}}' AS COLUMN_NAME, 'row_count' AS METRIC, COALESCE(H.N, 0)::VARCHAR AS VALUE, L.SORT_KEY
FROM (VALUES ('none', 10), ('before', 20), ('0_30', 30), ('31_90', 40), ('91_180', 50), ('gt_180', 60)) L(ITEM, SORT_KEY)
LEFT JOIN (
    SELECT
        CASE
            WHEN {{C057}} IS NULL THEN 'none'
            WHEN DATEDIFF('day', {{C056}}, {{C057}}) < 0 THEN 'before'
            WHEN DATEDIFF('day', {{C056}}, {{C057}}) <= 30 THEN '0_30'
            WHEN DATEDIFF('day', {{C056}}, {{C057}}) <= 90 THEN '31_90'
            WHEN DATEDIFF('day', {{C056}}, {{C057}}) <= 180 THEN '91_180'
            ELSE 'gt_180'
        END AS ITEM
        , COUNT(*) AS N
    FROM {{T07}}
    GROUP BY 1
) H ON L.ITEM = H.ITEM
UNION ALL
SELECT
    'H_END_TIMING'
    , CAST(YEAR({{C056}}) AS VARCHAR) || '-' || LPAD(CAST(MONTH({{C056}}) AS VARCHAR), 2, '0')
    , '{{C056}}'
    , 'rows_in_month'
    , COUNT(*)::VARCHAR
    , 100
FROM {{T07}}
WHERE {{C056}} IS NOT NULL
GROUP BY YEAR({{C056}}), MONTH({{C056}});

-- ====================================================================================================
-- I. Sales source. Question: does each population unit have exactly one row in the sales table, and one channel?
--    rows_*: sales rows per unit (0 / 1 / 2+). channels_*: distinct channel values per unit, for units with 1+ rows
--    (0 = every channel value is null).
-- ====================================================================================================
CREATE OR REPLACE TEMPORARY TABLE tmp_sales_per AS
SELECT P.KEY_ID, COUNT(S.{{C074}}) AS N_ROWS, COUNT(DISTINCT S.{{C053}}) AS N_CH
FROM (SELECT DISTINCT KEY_ID FROM tmp_pop) P
LEFT JOIN {{T08}} S ON P.KEY_ID = S.{{C074}}
GROUP BY P.KEY_ID;

CREATE OR REPLACE TEMPORARY TABLE tmp_out_i AS
SELECT 'I_SALES_SOURCE' AS SECTION, L.ITEM, CAST(NULL AS VARCHAR) AS COLUMN_NAME, 'unit_count' AS METRIC, COALESCE(H.N, 0)::VARCHAR AS VALUE, L.SORT_KEY
FROM (VALUES ('rows_0', 10), ('rows_1', 20), ('rows_2plus', 30), ('channels_0', 40), ('channels_1', 50), ('channels_2plus', 60)) L(ITEM, SORT_KEY)
LEFT JOIN (
    SELECT CASE WHEN N_ROWS = 0 THEN 'rows_0' WHEN N_ROWS = 1 THEN 'rows_1' ELSE 'rows_2plus' END AS ITEM, COUNT(*) AS N
    FROM tmp_sales_per
    GROUP BY 1
    UNION ALL
    SELECT CASE WHEN N_CH = 0 THEN 'channels_0' WHEN N_CH = 1 THEN 'channels_1' ELSE 'channels_2plus' END, COUNT(*)
    FROM tmp_sales_per
    WHERE N_ROWS >= 1
    GROUP BY 1
) H ON L.ITEM = H.ITEM;

-- ====================================================================================================
-- J. Balance. Question: how often is the balance missing, and how far before the release date is the snapshot it
--    came from (days, release date minus snapshot date)? negative should not happen.
-- ====================================================================================================
CREATE OR REPLACE TEMPORARY TABLE tmp_out_j AS
SELECT 'J_BALANCE' AS SECTION, 'master' AS ITEM, '{{C072}}' AS COLUMN_NAME, 'null_share' AS METRIC,
    ROUND(AVG(CASE WHEN {{C072}} IS NULL THEN 1.0 ELSE 0.0 END), 4)::VARCHAR AS VALUE, 10 AS SORT_KEY
FROM {{T07}}
UNION ALL
SELECT 'J_BALANCE', L.ITEM, '{{C071}}', 'row_count', COALESCE(H.N, 0)::VARCHAR, L.SORT_KEY
FROM (VALUES ('lag_negative', 20), ('lag_0_31', 30), ('lag_32_62', 40), ('lag_gt_62', 50), ('lag_null', 60)) L(ITEM, SORT_KEY)
LEFT JOIN (
    SELECT
        CASE
            WHEN {{C071}} IS NULL THEN 'lag_null'
            WHEN DATEDIFF('day', {{C071}}, {{C056}}) < 0 THEN 'lag_negative'
            WHEN DATEDIFF('day', {{C071}}, {{C056}}) <= 31 THEN 'lag_0_31'
            WHEN DATEDIFF('day', {{C071}}, {{C056}}) <= 62 THEN 'lag_32_62'
            ELSE 'lag_gt_62'
        END AS ITEM
        , COUNT(*) AS N
    FROM {{T07}}
    GROUP BY 1
) H ON L.ITEM = H.ITEM;

-- ====================================================================================================
-- K. Metadata. Question: which columns do the transaction table and the rate table have (names, data types)?
--    Look here for a termination-reason field and for rate-history fields.
-- ====================================================================================================
CREATE OR REPLACE TEMPORARY TABLE tmp_out_k AS
SELECT
    'K_METADATA' AS SECTION, TABLE_NAME AS ITEM, COLUMN_NAME, 'data_type' AS METRIC, DATA_TYPE AS VALUE
    , ORDINAL_POSITION + CASE WHEN UPPER(TABLE_CATALOG || '.' || TABLE_SCHEMA || '.' || TABLE_NAME) = UPPER('{{T03}}') THEN 1000 ELSE 2000 END AS SORT_KEY
FROM {{D01}}.INFORMATION_SCHEMA.COLUMNS
WHERE UPPER(TABLE_CATALOG || '.' || TABLE_SCHEMA || '.' || TABLE_NAME) IN (UPPER('{{T03}}'), UPPER('{{T06}}'));

-- ====================================================================================================
-- RESULT: everything, ordered by section then sort key (the sort key is dropped).
-- ====================================================================================================
SELECT * EXCLUDE (SORT_KEY)
FROM (
    SELECT * FROM tmp_out_a
    UNION ALL SELECT * FROM tmp_out_b
    UNION ALL SELECT * FROM tmp_out_c
    UNION ALL SELECT * FROM tmp_out_d
    UNION ALL SELECT * FROM tmp_out_e
    UNION ALL SELECT * FROM tmp_out_f
    UNION ALL SELECT * FROM tmp_out_g
    UNION ALL SELECT * FROM tmp_out_h
    UNION ALL SELECT * FROM tmp_out_i
    UNION ALL SELECT * FROM tmp_out_j
    UNION ALL SELECT * FROM tmp_out_k
)
ORDER BY SECTION, SORT_KEY, ITEM, COLUMN_NAME, METRIC;
