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
CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp_pop AS
SELECT POL.POLICY_NUM AS KEY_ID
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
    AND POL.POLICY_ISSUE_DTE >= '2016-01-01';

-- Issue transaction, one row per unit (latest effective date, then latest item).
CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp_iss AS
SELECT
    DSHIR_REC_POL_NUMB
    , TRY_TO_DATE(DSHIR_EFFECTIVE_DATE::VARCHAR, 'YYYYMMDD') AS DSHIR_EFFECTIVE_DATE
    , CASE
        WHEN DSHIR_RATE_EFF_DATE <> 0 THEN TRY_TO_DATE(DSHIR_RATE_EFF_DATE::VARCHAR, 'YYYYMMDD')
        ELSE TRY_TO_DATE(DSHIR_EFFECTIVE_DATE::VARCHAR, 'YYYYMMDD')
    END AS DSHIR_RATE_EFF_DATE
    , DSHIR_INT_RATE
    , DSHIR_PRN_DEPOSIT
FROM IR_PROD.OASYS.DATASHIR
WHERE DSHIR_FUNCTION = 'ISS'
    AND LENGTH(DSHIR_REC_POL_NUMB) = 8
QUALIFY ROW_NUMBER() OVER (
    PARTITION BY DSHIR_REC_POL_NUMB
    ORDER BY DSHIR_EFFECTIVE_DATE DESC, DSHIR_REC_ITEM DESC
) = 1;

-- Termination transactions, all rows (the build does not reduce them to one per unit).
CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp_trm AS
SELECT
    DSHIR_REC_POL_NUMB
    , TRY_TO_DATE(DSHIR_EFFECTIVE_DATE::VARCHAR, 'YYYYMMDD') AS DSHIR_EFFECTIVE_DATE
FROM IR_PROD.OASYS.DATASHIR
WHERE DSHIR_FUNCTION = 'TRM';

-- Details per unit.
CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp_details AS
SELECT DSMAR_REC_POL_NUMB, DSMAR_REC_COMPANY, DSMAR_PLAN
FROM IR_PROD.OASYS.DATASMAR;

-- Hold period per product: the index of the first zero in the 17-step schedule.
CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp_prodd AS
SELECT
    DSPLR_REC_COMPANY
    , DSPLR_REC_PLAN
    , CASE
        WHEN DSPLR_SURR_CHARGE_1 = 0 THEN 0
        WHEN DSPLR_SURR_CHARGE_2 = 0 THEN 1
        WHEN DSPLR_SURR_CHARGE_3 = 0 THEN 2
        WHEN DSPLR_SURR_CHARGE_4 = 0 THEN 3
        WHEN DSPLR_SURR_CHARGE_5 = 0 THEN 4
        WHEN DSPLR_SURR_CHARGE_6 = 0 THEN 5
        WHEN DSPLR_SURR_CHARGE_7 = 0 THEN 6
        WHEN DSPLR_SURR_CHARGE_8 = 0 THEN 7
        WHEN DSPLR_SURR_CHARGE_9 = 0 THEN 8
        WHEN DSPLR_SURR_CHARGE_10 = 0 THEN 9
        WHEN DSPLR_SURR_CHARGE_11 = 0 THEN 10
        WHEN DSPLR_SURR_CHARGE_12 = 0 THEN 11
        WHEN DSPLR_SURR_CHARGE_13 = 0 THEN 12
        WHEN DSPLR_SURR_CHARGE_14 = 0 THEN 13
        WHEN DSPLR_SURR_CHARGE_15 = 0 THEN 14
        WHEN DSPLR_SURR_CHARGE_16 = 0 THEN 15
        WHEN DSPLR_SURR_CHARGE_17 = 0 THEN 16
    END AS SURRENDER_CHARGE_PERIOD
FROM IR_PROD.OASYS.DATASPLR;

-- Rate table rows, with the band minimum derived from the band code.
CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp_rates_raw AS
SELECT
    TRY_TO_DATE(DSPER_PROJ_EFF_DATE::VARCHAR, 'YYYYMMDD') AS DSPER_PROJ_EFF_DATE
    , TRY_TO_DATE(DSPER_PROJ_END_DATE::VARCHAR, 'YYYYMMDD') AS DSPER_PROJ_END_DATE
    , DSPER_REC_COMPANY
    , DSPER_REC_CODE
    , DSPER_PROJ_CODE
    , CASE
        WHEN DSPER_PROJ_CODE = 'D' THEN 25000
        WHEN DSPER_PROJ_CODE = 'U' THEN 50000
        WHEN DSPER_PROJ_CODE = 'O' THEN 100000
        WHEN DSPER_PROJ_CODE = 'E' THEN 250000
        ELSE 0
    END AS MINIMUM_PREMIUM_AMT
    , DSPER_PROJ_CURRENT
    , DSPER_REC_ITEM
    , DSPER_PROJ_CONSLD_ITEM
FROM IR_PROD.OASYS.DATASPER;

-- Initial rate rows (not the follow-on code), each joined to its follow-on rows. FOLLOW_ITEM is null when none link.
CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp_rates AS
SELECT RI.*, RF.DSPER_REC_ITEM AS FOLLOW_ITEM
FROM SSDB_PROD.LR_STRATEGY.tmp_rates_raw RI
LEFT JOIN SSDB_PROD.LR_STRATEGY.tmp_rates_raw RF
    ON RI.DSPER_REC_COMPANY = RF.DSPER_REC_COMPANY
        AND RI.DSPER_REC_CODE = RF.DSPER_REC_CODE
        AND RI.DSPER_PROJ_CONSLD_ITEM = RF.DSPER_REC_ITEM
        AND RF.DSPER_PROJ_CODE = 'C'
WHERE RI.DSPER_PROJ_CODE <> 'C';

-- Build chain, before the join to the population: issue + details, + product, + rate match (all matching rows),
-- then one row per unit (highest band minimum, latest rate start) with the release date.
CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp_oa3 AS
SELECT
    ISS.DSHIR_REC_POL_NUMB AS KEY_ID
    , ISS.DSHIR_EFFECTIVE_DATE AS ISS_DATE
    , ISS.DSHIR_RATE_EFF_DATE AS RATE_DATE
    , ISS.DSHIR_INT_RATE AS ISS_RATE
    , ISS.DSHIR_PRN_DEPOSIT AS DEPOSIT
    , DET.DSMAR_REC_COMPANY AS COMPANY
    , DET.DSMAR_PLAN AS PLAN_CODE
FROM SSDB_PROD.LR_STRATEGY.tmp_iss ISS
JOIN SSDB_PROD.LR_STRATEGY.tmp_details DET
    ON ISS.DSHIR_REC_POL_NUMB = DET.DSMAR_REC_POL_NUMB;

CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp_oa4 AS
SELECT O.*, PD.SURRENDER_CHARGE_PERIOD AS HOLD_YEARS
FROM SSDB_PROD.LR_STRATEGY.tmp_oa3 O
JOIN SSDB_PROD.LR_STRATEGY.tmp_prodd PD
    ON O.COMPANY = PD.DSPLR_REC_COMPANY
        AND O.PLAN_CODE = PD.DSPLR_REC_PLAN;

CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp_oa5 AS
SELECT
    O.*
    , R.MINIMUM_PREMIUM_AMT AS MIN_AMT
    , R.DSPER_PROJ_EFF_DATE AS BAND_START
    , R.DSPER_PROJ_CURRENT AS INIT_CURRENT
FROM SSDB_PROD.LR_STRATEGY.tmp_oa4 O
JOIN SSDB_PROD.LR_STRATEGY.tmp_rates R
    ON O.COMPANY = R.DSPER_REC_COMPANY
        AND O.PLAN_CODE = R.DSPER_REC_CODE
        AND R.DSPER_PROJ_EFF_DATE IS NOT NULL
        AND O.RATE_DATE BETWEEN R.DSPER_PROJ_EFF_DATE AND R.DSPER_PROJ_END_DATE
        AND O.DEPOSIT >= R.MINIMUM_PREMIUM_AMT;

CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp_oa5q AS
SELECT O.*, DATEADD(YEAR, O.HOLD_YEARS, O.ISS_DATE) AS RELEASE_DATE
FROM SSDB_PROD.LR_STRATEGY.tmp_oa5 O
QUALIFY ROW_NUMBER() OVER (PARTITION BY O.KEY_ID ORDER BY O.MIN_AMT DESC, O.BAND_START DESC) = 1;

-- Population rows after each step (population joined to the step's result, as the build joins them).
CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp_steps AS
SELECT 1 AS STEP_NO, '1_population' AS STEP_NAME, KEY_ID FROM SSDB_PROD.LR_STRATEGY.tmp_pop
UNION ALL
SELECT 2, '2_issue_txn', PH.KEY_ID
FROM SSDB_PROD.LR_STRATEGY.tmp_pop PH JOIN SSDB_PROD.LR_STRATEGY.tmp_iss ISS ON PH.KEY_ID = ISS.DSHIR_REC_POL_NUMB
UNION ALL
SELECT 3, '3_details', PH.KEY_ID
FROM SSDB_PROD.LR_STRATEGY.tmp_pop PH JOIN SSDB_PROD.LR_STRATEGY.tmp_oa3 O ON PH.KEY_ID = O.KEY_ID
UNION ALL
SELECT 4, '4_product', PH.KEY_ID
FROM SSDB_PROD.LR_STRATEGY.tmp_pop PH JOIN SSDB_PROD.LR_STRATEGY.tmp_oa4 O ON PH.KEY_ID = O.KEY_ID
UNION ALL
SELECT 5, '5_rate_match', PH.KEY_ID
FROM SSDB_PROD.LR_STRATEGY.tmp_pop PH JOIN SSDB_PROD.LR_STRATEGY.tmp_oa5 O ON PH.KEY_ID = O.KEY_ID
UNION ALL
SELECT 6, '6_hold_period', PH.KEY_ID
FROM SSDB_PROD.LR_STRATEGY.tmp_pop PH JOIN SSDB_PROD.LR_STRATEGY.tmp_oa5q O ON PH.KEY_ID = O.KEY_ID
WHERE O.HOLD_YEARS IS NOT NULL
UNION ALL
SELECT 7, '7_final', PH.KEY_ID
FROM SSDB_PROD.LR_STRATEGY.tmp_pop PH
JOIN SSDB_PROD.LR_STRATEGY.tmp_oa5q O ON PH.KEY_ID = O.KEY_ID
WHERE O.RELEASE_DATE <= '2026-09-01';

-- ====================================================================================================
-- A. Grain. Question: is the master table one row per unit? Rows, distinct keys, keys on 2+ rows.
-- ====================================================================================================
CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp_out_a AS
SELECT 'A_GRAIN' AS SECTION, 'master' AS ITEM, CAST(NULL AS VARCHAR) AS COLUMN_NAME, 'row_count' AS METRIC, COUNT(*)::VARCHAR AS VALUE, 10 AS SORT_KEY
FROM SSDB_PROD.LR_STRATEGY.nl_scratch
UNION ALL
SELECT 'A_GRAIN', 'master', 'POLICY_NUM', 'distinct_count', COUNT(DISTINCT POLICY_NUM)::VARCHAR, 20
FROM SSDB_PROD.LR_STRATEGY.nl_scratch
UNION ALL
SELECT 'A_GRAIN', 'master', 'POLICY_NUM', 'keys_on_2plus_rows', COUNT(*)::VARCHAR, 30
FROM (SELECT POLICY_NUM FROM SSDB_PROD.LR_STRATEGY.nl_scratch GROUP BY POLICY_NUM HAVING COUNT(*) > 1);

-- ====================================================================================================
-- B. Every master column. Question: how complete and how varied is each column?
--    null_share, distinct_count; dates min / max; numerics min / p50 / max; value_count per value when the column
--    has <= 30 distinct values (dates excluded). The key column gets null_share and distinct_count only.
--    KIND: T text, N numeric, D date (the kind is fixed here: a wrong kind fails the cast loudly).
-- ====================================================================================================
CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp_cols AS
SELECT 1 AS ORD, 'CMP_SHORT_NAME' AS COL, 'T' AS KIND, CAST(CMP_SHORT_NAME AS VARCHAR) AS V, CAST(NULL AS DOUBLE) AS N, CAST(NULL AS DATE) AS D FROM SSDB_PROD.LR_STRATEGY.nl_scratch
UNION ALL SELECT 2, 'Q_NQ_IND', 'T', CAST(Q_NQ_IND AS VARCHAR), CAST(NULL AS DOUBLE), CAST(NULL AS DATE) FROM SSDB_PROD.LR_STRATEGY.nl_scratch
UNION ALL SELECT 3, 'REPLACEMENT_POLICY', 'T', CAST(REPLACEMENT_POLICY AS VARCHAR), CAST(NULL AS DOUBLE), CAST(NULL AS DATE) FROM SSDB_PROD.LR_STRATEGY.nl_scratch
UNION ALL SELECT 4, 'PRODUCT_LINE_DESC', 'T', CAST(PRODUCT_LINE_DESC AS VARCHAR), CAST(NULL AS DOUBLE), CAST(NULL AS DATE) FROM SSDB_PROD.LR_STRATEGY.nl_scratch
UNION ALL SELECT 5, 'PROD_DESC_SHORT', 'T', CAST(PROD_DESC_SHORT AS VARCHAR), CAST(NULL AS DOUBLE), CAST(NULL AS DATE) FROM SSDB_PROD.LR_STRATEGY.nl_scratch
UNION ALL SELECT 6, 'GLB_IND', 'T', CAST(GLB_IND AS VARCHAR), CAST(NULL AS DOUBLE), CAST(NULL AS DATE) FROM SSDB_PROD.LR_STRATEGY.nl_scratch
UNION ALL SELECT 7, 'DIST_CH', 'T', CAST(DIST_CH AS VARCHAR), CAST(NULL AS DOUBLE), CAST(NULL AS DATE) FROM SSDB_PROD.LR_STRATEGY.nl_scratch
UNION ALL SELECT 8, 'CONSOL_BROKER_NM', 'T', CAST(CONSOL_BROKER_NM AS VARCHAR), CAST(NULL AS DOUBLE), CAST(NULL AS DATE) FROM SSDB_PROD.LR_STRATEGY.nl_scratch
UNION ALL SELECT 9, 'POLICY_ISSUE_DATE', 'D', CAST(POLICY_ISSUE_DATE AS VARCHAR), CAST(NULL AS DOUBLE), CAST(POLICY_ISSUE_DATE AS DATE) FROM SSDB_PROD.LR_STRATEGY.nl_scratch
UNION ALL SELECT 10, 'POLICY_OUT_OF_SURRENDER_DATE', 'D', CAST(POLICY_OUT_OF_SURRENDER_DATE AS VARCHAR), CAST(NULL AS DOUBLE), CAST(POLICY_OUT_OF_SURRENDER_DATE AS DATE) FROM SSDB_PROD.LR_STRATEGY.nl_scratch
UNION ALL SELECT 11, 'POLICY_LAPSE_DATE', 'D', CAST(POLICY_LAPSE_DATE AS VARCHAR), CAST(NULL AS DOUBLE), CAST(POLICY_LAPSE_DATE AS DATE) FROM SSDB_PROD.LR_STRATEGY.nl_scratch
UNION ALL SELECT 12, 'OWNER_ISSUE_AGE', 'N', CAST(OWNER_ISSUE_AGE AS VARCHAR), CAST(OWNER_ISSUE_AGE AS DOUBLE), CAST(NULL AS DATE) FROM SSDB_PROD.LR_STRATEGY.nl_scratch
UNION ALL SELECT 13, 'OWNER_DATE_OF_BIRTH', 'D', CAST(OWNER_DATE_OF_BIRTH AS VARCHAR), CAST(NULL AS DOUBLE), CAST(OWNER_DATE_OF_BIRTH AS DATE) FROM SSDB_PROD.LR_STRATEGY.nl_scratch
UNION ALL SELECT 14, 'OWNER_STATE', 'T', CAST(OWNER_STATE AS VARCHAR), CAST(NULL AS DOUBLE), CAST(NULL AS DATE) FROM SSDB_PROD.LR_STRATEGY.nl_scratch
UNION ALL SELECT 15, 'ADMIN_SYS', 'T', CAST(ADMIN_SYS AS VARCHAR), CAST(NULL AS DOUBLE), CAST(NULL AS DATE) FROM SSDB_PROD.LR_STRATEGY.nl_scratch
UNION ALL SELECT 16, 'ISSUING_COMPANY', 'T', CAST(ISSUING_COMPANY AS VARCHAR), CAST(NULL AS DOUBLE), CAST(NULL AS DATE) FROM SSDB_PROD.LR_STRATEGY.nl_scratch
UNION ALL SELECT 17, 'PLAN_NAME', 'T', CAST(PLAN_NAME AS VARCHAR), CAST(NULL AS DOUBLE), CAST(NULL AS DATE) FROM SSDB_PROD.LR_STRATEGY.nl_scratch
UNION ALL SELECT 18, 'PLAN_CD', 'T', CAST(PLAN_CD AS VARCHAR), CAST(NULL AS DOUBLE), CAST(NULL AS DATE) FROM SSDB_PROD.LR_STRATEGY.nl_scratch
UNION ALL SELECT 19, 'SURRENDER_CHARGE_PERIOD', 'N', CAST(SURRENDER_CHARGE_PERIOD AS VARCHAR), CAST(SURRENDER_CHARGE_PERIOD AS DOUBLE), CAST(NULL AS DATE) FROM SSDB_PROD.LR_STRATEGY.nl_scratch
UNION ALL SELECT 20, 'PREMIUM_BAND_CD', 'T', CAST(PREMIUM_BAND_CD AS VARCHAR), CAST(NULL AS DOUBLE), CAST(NULL AS DATE) FROM SSDB_PROD.LR_STRATEGY.nl_scratch
UNION ALL SELECT 21, 'MINIMUM_PREMIUM_AMT', 'N', CAST(MINIMUM_PREMIUM_AMT AS VARCHAR), CAST(MINIMUM_PREMIUM_AMT AS DOUBLE), CAST(NULL AS DATE) FROM SSDB_PROD.LR_STRATEGY.nl_scratch
UNION ALL SELECT 22, 'PLAN_RATE_START_DATE', 'D', CAST(PLAN_RATE_START_DATE AS VARCHAR), CAST(NULL AS DOUBLE), CAST(PLAN_RATE_START_DATE AS DATE) FROM SSDB_PROD.LR_STRATEGY.nl_scratch
UNION ALL SELECT 23, 'PLAN_RATE_END_DATE', 'D', CAST(PLAN_RATE_END_DATE AS VARCHAR), CAST(NULL AS DOUBLE), CAST(PLAN_RATE_END_DATE AS DATE) FROM SSDB_PROD.LR_STRATEGY.nl_scratch
UNION ALL SELECT 24, 'POLICY_RATE_EFFECTIVE_DATE', 'D', CAST(POLICY_RATE_EFFECTIVE_DATE AS VARCHAR), CAST(NULL AS DOUBLE), CAST(POLICY_RATE_EFFECTIVE_DATE AS DATE) FROM SSDB_PROD.LR_STRATEGY.nl_scratch
UNION ALL SELECT 25, 'POLICY_INITIAL_CREDITING_RATE', 'N', CAST(POLICY_INITIAL_CREDITING_RATE AS VARCHAR), CAST(POLICY_INITIAL_CREDITING_RATE AS DOUBLE), CAST(NULL AS DATE) FROM SSDB_PROD.LR_STRATEGY.nl_scratch
UNION ALL SELECT 26, 'POLICY_RENEWAL_CREDITING_RATE', 'N', CAST(POLICY_RENEWAL_CREDITING_RATE AS VARCHAR), CAST(POLICY_RENEWAL_CREDITING_RATE AS DOUBLE), CAST(NULL AS DATE) FROM SSDB_PROD.LR_STRATEGY.nl_scratch
UNION ALL SELECT 27, 'POLICY_INITIAL_PREMIUM_AMT', 'N', CAST(POLICY_INITIAL_PREMIUM_AMT AS VARCHAR), CAST(POLICY_INITIAL_PREMIUM_AMT AS DOUBLE), CAST(NULL AS DATE) FROM SSDB_PROD.LR_STRATEGY.nl_scratch
UNION ALL SELECT 28, 'OUT_OF_SURRENDER_SNAPSHOT_DATE', 'D', CAST(OUT_OF_SURRENDER_SNAPSHOT_DATE AS VARCHAR), CAST(NULL AS DOUBLE), CAST(OUT_OF_SURRENDER_SNAPSHOT_DATE AS DATE) FROM SSDB_PROD.LR_STRATEGY.nl_scratch
UNION ALL SELECT 29, 'OUT_OF_SURRENDER_ACCOUNT_VALUE', 'N', CAST(OUT_OF_SURRENDER_ACCOUNT_VALUE AS VARCHAR), CAST(OUT_OF_SURRENDER_ACCOUNT_VALUE AS DOUBLE), CAST(NULL AS DATE) FROM SSDB_PROD.LR_STRATEGY.nl_scratch
UNION ALL SELECT 30, 'cohort_test', 'T', CAST(cohort_test AS VARCHAR), CAST(NULL AS DOUBLE), CAST(NULL AS DATE) FROM SSDB_PROD.LR_STRATEGY.nl_scratch;

CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp_colstat AS
SELECT
    ORD, COL, KIND
    , COUNT(*) AS N_ROWS, COUNT(V) AS N_VAL, COUNT(DISTINCT V) AS N_DIST
    , MIN(D) AS MIN_D, MAX(D) AS MAX_D
    , MIN(N) AS MIN_N, MEDIAN(N) AS MID_N, MAX(N) AS MAX_N
FROM SSDB_PROD.LR_STRATEGY.tmp_cols
GROUP BY ORD, COL, KIND;

CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp_out_b AS
SELECT 'B_COLUMNS' AS SECTION, 'master' AS ITEM, COL AS COLUMN_NAME, 'null_share' AS METRIC, ROUND(1 - N_VAL * 1.0 / NULLIF(N_ROWS, 0), 4)::VARCHAR AS VALUE, ORD * 10 + 1 AS SORT_KEY
FROM SSDB_PROD.LR_STRATEGY.tmp_colstat
UNION ALL
SELECT 'B_COLUMNS', 'master', COL, 'distinct_count', N_DIST::VARCHAR, ORD * 10 + 2 FROM SSDB_PROD.LR_STRATEGY.tmp_colstat
UNION ALL
SELECT 'B_COLUMNS', 'master', COL, 'min_date', MIN_D::VARCHAR, ORD * 10 + 3 FROM SSDB_PROD.LR_STRATEGY.tmp_colstat WHERE KIND = 'D'
UNION ALL
SELECT 'B_COLUMNS', 'master', COL, 'max_date', MAX_D::VARCHAR, ORD * 10 + 4 FROM SSDB_PROD.LR_STRATEGY.tmp_colstat WHERE KIND = 'D'
UNION ALL
SELECT 'B_COLUMNS', 'master', COL, 'min', MIN_N::VARCHAR, ORD * 10 + 5 FROM SSDB_PROD.LR_STRATEGY.tmp_colstat WHERE KIND = 'N'
UNION ALL
SELECT 'B_COLUMNS', 'master', COL, 'p50', MID_N::VARCHAR, ORD * 10 + 6 FROM SSDB_PROD.LR_STRATEGY.tmp_colstat WHERE KIND = 'N'
UNION ALL
SELECT 'B_COLUMNS', 'master', COL, 'max', MAX_N::VARCHAR, ORD * 10 + 7 FROM SSDB_PROD.LR_STRATEGY.tmp_colstat WHERE KIND = 'N'
UNION ALL
SELECT 'B_COLUMNS', C.V, C.COL, 'value_count', COUNT(*)::VARCHAR, S.ORD * 10 + 8
FROM SSDB_PROD.LR_STRATEGY.tmp_cols C
JOIN SSDB_PROD.LR_STRATEGY.tmp_colstat S ON C.COL = S.COL
WHERE S.KIND <> 'D' AND S.N_DIST <= 30 AND C.V IS NOT NULL
GROUP BY C.V, C.COL, S.ORD
UNION ALL
SELECT 'B_COLUMNS', 'master', 'POLICY_NUM', 'null_share', ROUND(1 - COUNT(POLICY_NUM) * 1.0 / NULLIF(COUNT(*), 0), 4)::VARCHAR, 1
FROM SSDB_PROD.LR_STRATEGY.nl_scratch
UNION ALL
SELECT 'B_COLUMNS', 'master', 'POLICY_NUM', 'distinct_count', COUNT(DISTINCT POLICY_NUM)::VARCHAR, 2
FROM SSDB_PROD.LR_STRATEGY.nl_scratch;

-- ====================================================================================================
-- C. Attrition. Question: how many units survive each step of the build, recomputed from the source tables?
--    unit_count = distinct keys, row_count = rows (population joined to the step, so duplicates and fan-out show).
--    Step 5 is before the one-row-per-unit reduction. The termination join comes before that reduction in the build,
--    so it never adds rows; step 7's row_count is the row count the master table should have.
-- ====================================================================================================
CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp_out_c AS
SELECT 'C_STEPS' AS SECTION, STEP_NAME AS ITEM, CAST(NULL AS VARCHAR) AS COLUMN_NAME, 'unit_count' AS METRIC, COUNT(DISTINCT KEY_ID)::VARCHAR AS VALUE, STEP_NO * 10 AS SORT_KEY
FROM SSDB_PROD.LR_STRATEGY.tmp_steps
GROUP BY STEP_NO, STEP_NAME
UNION ALL
SELECT 'C_STEPS', STEP_NAME, CAST(NULL AS VARCHAR), 'row_count', COUNT(*)::VARCHAR, STEP_NO * 10 + 1
FROM SSDB_PROD.LR_STRATEGY.tmp_steps
GROUP BY STEP_NO, STEP_NAME;

-- ====================================================================================================
-- D. Termination transactions. Question: how many termination rows does each population unit have, and when there
--    are 2+, do their dates differ? (Dates are compared among the non-null ones.)
-- ====================================================================================================
CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp_term_per AS
SELECT P.KEY_ID, COUNT(T.DSHIR_REC_POL_NUMB) AS N_TRM, COUNT(DISTINCT T.DSHIR_EFFECTIVE_DATE) AS N_DATES
FROM (SELECT DISTINCT KEY_ID FROM SSDB_PROD.LR_STRATEGY.tmp_pop) P
LEFT JOIN SSDB_PROD.LR_STRATEGY.tmp_trm T ON P.KEY_ID = T.DSHIR_REC_POL_NUMB
GROUP BY P.KEY_ID;

CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp_out_d AS
SELECT 'D_TERMINATION' AS SECTION, L.ITEM, CAST(NULL AS VARCHAR) AS COLUMN_NAME, 'unit_count' AS METRIC, COALESCE(H.N, 0)::VARCHAR AS VALUE, L.SORT_KEY
FROM (VALUES ('n_0', 10), ('n_1', 20), ('n_2plus', 30), ('n_2plus_dates_differ', 40), ('n_2plus_dates_same', 50)) L(ITEM, SORT_KEY)
LEFT JOIN (
    SELECT CASE WHEN N_TRM = 0 THEN 'n_0' WHEN N_TRM = 1 THEN 'n_1' ELSE 'n_2plus' END AS ITEM, COUNT(*) AS N
    FROM SSDB_PROD.LR_STRATEGY.tmp_term_per
    GROUP BY 1
    UNION ALL
    SELECT CASE WHEN N_DATES > 1 THEN 'n_2plus_dates_differ' ELSE 'n_2plus_dates_same' END, COUNT(*)
    FROM SSDB_PROD.LR_STRATEGY.tmp_term_per
    WHERE N_TRM >= 2
    GROUP BY 1
) H ON L.ITEM = H.ITEM;

-- ====================================================================================================
-- E. Follow-on rate history. Question: in the rate table, are follow-on rows unique per (company, code, item),
--    are their dates filled, and how many initial rows link to a follow-on row at all?
-- ====================================================================================================
CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp_fo_keys AS
SELECT DSPER_REC_COMPANY AS CO, DSPER_REC_CODE AS CD, DSPER_REC_ITEM AS IT, COUNT(*) AS N
FROM SSDB_PROD.LR_STRATEGY.tmp_rates_raw
WHERE DSPER_PROJ_CODE = 'C'
GROUP BY DSPER_REC_COMPANY, DSPER_REC_CODE, DSPER_REC_ITEM;

CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp_out_e AS
SELECT 'E_FOLLOWON_RATES' AS SECTION, 'followon_rows' AS ITEM, CAST(NULL AS VARCHAR) AS COLUMN_NAME, 'row_count' AS METRIC, COUNT(*)::VARCHAR AS VALUE, 10 AS SORT_KEY
FROM SSDB_PROD.LR_STRATEGY.tmp_rates_raw
WHERE DSPER_PROJ_CODE = 'C'
UNION ALL
SELECT 'E_FOLLOWON_RATES', 'followon_keys_1_row', CAST(NULL AS VARCHAR), 'key_count', COUNT(*)::VARCHAR, 20 FROM SSDB_PROD.LR_STRATEGY.tmp_fo_keys WHERE N = 1
UNION ALL
SELECT 'E_FOLLOWON_RATES', 'followon_keys_2plus_rows', CAST(NULL AS VARCHAR), 'key_count', COUNT(*)::VARCHAR, 30 FROM SSDB_PROD.LR_STRATEGY.tmp_fo_keys WHERE N > 1
UNION ALL
SELECT 'E_FOLLOWON_RATES', 'followon_rows', 'DSPER_PROJ_EFF_DATE', 'null_share', ROUND(AVG(CASE WHEN DSPER_PROJ_EFF_DATE IS NULL THEN 1.0 ELSE 0.0 END), 4)::VARCHAR, 40
FROM SSDB_PROD.LR_STRATEGY.tmp_rates_raw
WHERE DSPER_PROJ_CODE = 'C'
UNION ALL
SELECT 'E_FOLLOWON_RATES', 'followon_rows', 'DSPER_PROJ_END_DATE', 'null_share', ROUND(AVG(CASE WHEN DSPER_PROJ_END_DATE IS NULL THEN 1.0 ELSE 0.0 END), 4)::VARCHAR, 50
FROM SSDB_PROD.LR_STRATEGY.tmp_rates_raw
WHERE DSPER_PROJ_CODE = 'C'
UNION ALL
SELECT 'E_FOLLOWON_RATES', 'initial_rows', CAST(NULL AS VARCHAR), 'row_count', COUNT(*)::VARCHAR, 60
FROM SSDB_PROD.LR_STRATEGY.tmp_rates_raw
WHERE DSPER_PROJ_CODE <> 'C'
UNION ALL
SELECT 'E_FOLLOWON_RATES', 'initial_rows_linked', CAST(NULL AS VARCHAR), 'row_count', COUNT(K.IT)::VARCHAR, 70
FROM SSDB_PROD.LR_STRATEGY.tmp_rates_raw I
LEFT JOIN SSDB_PROD.LR_STRATEGY.tmp_fo_keys K
    ON I.DSPER_REC_COMPANY = K.CO AND I.DSPER_REC_CODE = K.CD AND I.DSPER_PROJ_CONSLD_ITEM = K.IT
WHERE I.DSPER_PROJ_CODE <> 'C'
UNION ALL
SELECT 'E_FOLLOWON_RATES', 'initial_rows_not_linked', CAST(NULL AS VARCHAR), 'row_count', COUNT(*)::VARCHAR, 80
FROM SSDB_PROD.LR_STRATEGY.tmp_rates_raw I
LEFT JOIN SSDB_PROD.LR_STRATEGY.tmp_fo_keys K
    ON I.DSPER_REC_COMPANY = K.CO AND I.DSPER_REC_CODE = K.CD AND I.DSPER_PROJ_CONSLD_ITEM = K.IT
WHERE I.DSPER_PROJ_CODE <> 'C' AND K.IT IS NULL;

-- ====================================================================================================
-- F. Initial-rate agreement. Question: does the issue transaction's rate equal the linked initial rate row's current
--    rate, or only after x100 or /100? Units: population units that reach step 4 (issue, details, product).
--    no_link = no initial rate row matched; null_rate = either rate is null. Tolerance 0.000001.
-- ====================================================================================================
CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp_rate_cmp AS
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
FROM (SELECT DISTINCT KEY_ID FROM SSDB_PROD.LR_STRATEGY.tmp_oa4 WHERE KEY_ID IN (SELECT KEY_ID FROM SSDB_PROD.LR_STRATEGY.tmp_pop)) B
LEFT JOIN SSDB_PROD.LR_STRATEGY.tmp_oa5q Q ON B.KEY_ID = Q.KEY_ID;

CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp_out_f AS
SELECT 'F_INITIAL_RATE' AS SECTION, L.ITEM, CAST(NULL AS VARCHAR) AS COLUMN_NAME, 'unit_count' AS METRIC, COALESCE(H.N, 0)::VARCHAR AS VALUE, L.SORT_KEY
FROM (VALUES ('equal', 10), ('equal_x100', 20), ('equal_div100', 30), ('other', 40), ('null_rate', 50), ('no_link', 60)) L(ITEM, SORT_KEY)
LEFT JOIN (SELECT ITEM, COUNT(*) AS N FROM SSDB_PROD.LR_STRATEGY.tmp_rate_cmp GROUP BY ITEM) H ON L.ITEM = H.ITEM;

-- ====================================================================================================
-- G. Rate scale. Question: are the initial and follow-on rates in the master table on the same scale?
--    Rows by value: < 1, 1 to 20, > 20, null.
-- ====================================================================================================
CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp_out_g AS
SELECT 'G_RATE_SCALE' AS SECTION, L.ITEM, L.COLUMN_NAME, 'row_count' AS METRIC, COALESCE(H.N, 0)::VARCHAR AS VALUE, L.SORT_KEY
FROM (VALUES
    ('lt_1', 'POLICY_INITIAL_CREDITING_RATE', 10), ('1_to_20', 'POLICY_INITIAL_CREDITING_RATE', 20),
    ('gt_20', 'POLICY_INITIAL_CREDITING_RATE', 30), ('null', 'POLICY_INITIAL_CREDITING_RATE', 40),
    ('lt_1', 'POLICY_RENEWAL_CREDITING_RATE', 50), ('1_to_20', 'POLICY_RENEWAL_CREDITING_RATE', 60),
    ('gt_20', 'POLICY_RENEWAL_CREDITING_RATE', 70), ('null', 'POLICY_RENEWAL_CREDITING_RATE', 80)
) L(ITEM, COLUMN_NAME, SORT_KEY)
LEFT JOIN (
    SELECT CASE WHEN POLICY_INITIAL_CREDITING_RATE IS NULL THEN 'null' WHEN POLICY_INITIAL_CREDITING_RATE < 1 THEN 'lt_1'
                WHEN POLICY_INITIAL_CREDITING_RATE <= 20 THEN '1_to_20' ELSE 'gt_20' END AS ITEM
        , 'POLICY_INITIAL_CREDITING_RATE' AS COLUMN_NAME, COUNT(*) AS N
    FROM SSDB_PROD.LR_STRATEGY.nl_scratch
    GROUP BY 1
    UNION ALL
    SELECT CASE WHEN POLICY_RENEWAL_CREDITING_RATE IS NULL THEN 'null' WHEN POLICY_RENEWAL_CREDITING_RATE < 1 THEN 'lt_1'
                WHEN POLICY_RENEWAL_CREDITING_RATE <= 20 THEN '1_to_20' ELSE 'gt_20' END
        , 'POLICY_RENEWAL_CREDITING_RATE', COUNT(*)
    FROM SSDB_PROD.LR_STRATEGY.nl_scratch
    GROUP BY 1
) H ON L.ITEM = H.ITEM AND L.COLUMN_NAME = H.COLUMN_NAME;

-- ====================================================================================================
-- H. End timing. Question: how long after the release date do units end (days, end date minus release date), and
--    how are release dates spread over months? none = no end date; before = end date earlier than release date.
-- ====================================================================================================
CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp_out_h AS
SELECT 'H_END_TIMING' AS SECTION, L.ITEM, 'POLICY_LAPSE_DATE' AS COLUMN_NAME, 'row_count' AS METRIC, COALESCE(H.N, 0)::VARCHAR AS VALUE, L.SORT_KEY
FROM (VALUES ('none', 10), ('before', 20), ('0_30', 30), ('31_90', 40), ('91_180', 50), ('gt_180', 60)) L(ITEM, SORT_KEY)
LEFT JOIN (
    SELECT
        CASE
            WHEN POLICY_LAPSE_DATE IS NULL THEN 'none'
            WHEN DATEDIFF('day', POLICY_OUT_OF_SURRENDER_DATE, POLICY_LAPSE_DATE) < 0 THEN 'before'
            WHEN DATEDIFF('day', POLICY_OUT_OF_SURRENDER_DATE, POLICY_LAPSE_DATE) <= 30 THEN '0_30'
            WHEN DATEDIFF('day', POLICY_OUT_OF_SURRENDER_DATE, POLICY_LAPSE_DATE) <= 90 THEN '31_90'
            WHEN DATEDIFF('day', POLICY_OUT_OF_SURRENDER_DATE, POLICY_LAPSE_DATE) <= 180 THEN '91_180'
            ELSE 'gt_180'
        END AS ITEM
        , COUNT(*) AS N
    FROM SSDB_PROD.LR_STRATEGY.nl_scratch
    GROUP BY 1
) H ON L.ITEM = H.ITEM
UNION ALL
SELECT
    'H_END_TIMING'
    , CAST(YEAR(POLICY_OUT_OF_SURRENDER_DATE) AS VARCHAR) || '-' || LPAD(CAST(MONTH(POLICY_OUT_OF_SURRENDER_DATE) AS VARCHAR), 2, '0')
    , 'POLICY_OUT_OF_SURRENDER_DATE'
    , 'rows_in_month'
    , COUNT(*)::VARCHAR
    , 100
FROM SSDB_PROD.LR_STRATEGY.nl_scratch
WHERE POLICY_OUT_OF_SURRENDER_DATE IS NOT NULL
GROUP BY YEAR(POLICY_OUT_OF_SURRENDER_DATE), MONTH(POLICY_OUT_OF_SURRENDER_DATE);

-- ====================================================================================================
-- I. Sales source. Question: does each population unit have exactly one row in the sales table, and one channel?
--    rows_*: sales rows per unit (0 / 1 / 2+). channels_*: distinct channel values per unit, for units with 1+ rows
--    (0 = every channel value is null).
-- ====================================================================================================
CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp_sales_per AS
SELECT P.KEY_ID, COUNT(S.POLICY_NO) AS N_ROWS, COUNT(DISTINCT S.DIST_CH) AS N_CH
FROM (SELECT DISTINCT KEY_ID FROM SSDB_PROD.LR_STRATEGY.tmp_pop) P
LEFT JOIN SSDB_PROD.LR_STRATEGY.CRBG_BASE_SALES_POLICYLEVEL S ON P.KEY_ID = S.POLICY_NO
GROUP BY P.KEY_ID;

CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp_out_i AS
SELECT 'I_SALES_SOURCE' AS SECTION, L.ITEM, CAST(NULL AS VARCHAR) AS COLUMN_NAME, 'unit_count' AS METRIC, COALESCE(H.N, 0)::VARCHAR AS VALUE, L.SORT_KEY
FROM (VALUES ('rows_0', 10), ('rows_1', 20), ('rows_2plus', 30), ('channels_0', 40), ('channels_1', 50), ('channels_2plus', 60)) L(ITEM, SORT_KEY)
LEFT JOIN (
    SELECT CASE WHEN N_ROWS = 0 THEN 'rows_0' WHEN N_ROWS = 1 THEN 'rows_1' ELSE 'rows_2plus' END AS ITEM, COUNT(*) AS N
    FROM SSDB_PROD.LR_STRATEGY.tmp_sales_per
    GROUP BY 1
    UNION ALL
    SELECT CASE WHEN N_CH = 0 THEN 'channels_0' WHEN N_CH = 1 THEN 'channels_1' ELSE 'channels_2plus' END, COUNT(*)
    FROM SSDB_PROD.LR_STRATEGY.tmp_sales_per
    WHERE N_ROWS >= 1
    GROUP BY 1
) H ON L.ITEM = H.ITEM;

-- ====================================================================================================
-- J. Balance. Question: how often is the balance missing, and how far before the release date is the snapshot it
--    came from (days, release date minus snapshot date)? negative should not happen.
-- ====================================================================================================
CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp_out_j AS
SELECT 'J_BALANCE' AS SECTION, 'master' AS ITEM, 'OUT_OF_SURRENDER_ACCOUNT_VALUE' AS COLUMN_NAME, 'null_share' AS METRIC,
    ROUND(AVG(CASE WHEN OUT_OF_SURRENDER_ACCOUNT_VALUE IS NULL THEN 1.0 ELSE 0.0 END), 4)::VARCHAR AS VALUE, 10 AS SORT_KEY
FROM SSDB_PROD.LR_STRATEGY.nl_scratch
UNION ALL
SELECT 'J_BALANCE', L.ITEM, 'OUT_OF_SURRENDER_SNAPSHOT_DATE', 'row_count', COALESCE(H.N, 0)::VARCHAR, L.SORT_KEY
FROM (VALUES ('lag_negative', 20), ('lag_0_31', 30), ('lag_32_62', 40), ('lag_gt_62', 50), ('lag_null', 60)) L(ITEM, SORT_KEY)
LEFT JOIN (
    SELECT
        CASE
            WHEN OUT_OF_SURRENDER_SNAPSHOT_DATE IS NULL THEN 'lag_null'
            WHEN DATEDIFF('day', OUT_OF_SURRENDER_SNAPSHOT_DATE, POLICY_OUT_OF_SURRENDER_DATE) < 0 THEN 'lag_negative'
            WHEN DATEDIFF('day', OUT_OF_SURRENDER_SNAPSHOT_DATE, POLICY_OUT_OF_SURRENDER_DATE) <= 31 THEN 'lag_0_31'
            WHEN DATEDIFF('day', OUT_OF_SURRENDER_SNAPSHOT_DATE, POLICY_OUT_OF_SURRENDER_DATE) <= 62 THEN 'lag_32_62'
            ELSE 'lag_gt_62'
        END AS ITEM
        , COUNT(*) AS N
    FROM SSDB_PROD.LR_STRATEGY.nl_scratch
    GROUP BY 1
) H ON L.ITEM = H.ITEM;

-- ====================================================================================================
-- K. Metadata. Question: which columns do the transaction table and the rate table have (names, data types)?
--    Look here for a termination-reason field and for rate-history fields.
-- ====================================================================================================
CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp_out_k AS
SELECT
    'K_METADATA' AS SECTION, TABLE_NAME AS ITEM, COLUMN_NAME, 'data_type' AS METRIC, DATA_TYPE AS VALUE
    , ORDINAL_POSITION + CASE WHEN UPPER(TABLE_CATALOG || '.' || TABLE_SCHEMA || '.' || TABLE_NAME) = UPPER('IR_PROD.OASYS.DATASHIR') THEN 1000 ELSE 2000 END AS SORT_KEY
FROM IR_PROD.INFORMATION_SCHEMA.COLUMNS
WHERE UPPER(TABLE_CATALOG || '.' || TABLE_SCHEMA || '.' || TABLE_NAME) IN (UPPER('IR_PROD.OASYS.DATASHIR'), UPPER('IR_PROD.OASYS.DATASPER'));

-- ====================================================================================================
-- RESULT: everything, ordered by section then sort key (the sort key is dropped).
-- ====================================================================================================
SELECT * EXCLUDE (SORT_KEY)
FROM (
    SELECT * FROM SSDB_PROD.LR_STRATEGY.tmp_out_a
    UNION ALL SELECT * FROM SSDB_PROD.LR_STRATEGY.tmp_out_b
    UNION ALL SELECT * FROM SSDB_PROD.LR_STRATEGY.tmp_out_c
    UNION ALL SELECT * FROM SSDB_PROD.LR_STRATEGY.tmp_out_d
    UNION ALL SELECT * FROM SSDB_PROD.LR_STRATEGY.tmp_out_e
    UNION ALL SELECT * FROM SSDB_PROD.LR_STRATEGY.tmp_out_f
    UNION ALL SELECT * FROM SSDB_PROD.LR_STRATEGY.tmp_out_g
    UNION ALL SELECT * FROM SSDB_PROD.LR_STRATEGY.tmp_out_h
    UNION ALL SELECT * FROM SSDB_PROD.LR_STRATEGY.tmp_out_i
    UNION ALL SELECT * FROM SSDB_PROD.LR_STRATEGY.tmp_out_j
    UNION ALL SELECT * FROM SSDB_PROD.LR_STRATEGY.tmp_out_k
)
ORDER BY SECTION, SORT_KEY, ITEM, COLUMN_NAME, METRIC;
