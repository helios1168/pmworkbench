-- Rate rows with a NULL band code: are they the real initial-rate rows of the units that still fail the rate join on the
-- deposit, and what changes if the build keeps them?
-- Read only: the only objects created are TEMPORARY tables. The USE lines are the ones sql/10_master_build.sql runs under.
-- One Run All, one result: SECTION, ITEM, COLUMN_NAME, METRIC, VALUE (all text), ordered by section.
-- Only counts come back. The key column is never selected into the result. DISCLOSURE RULE: a split of a group (by band,
-- by agreement, by cut) is returned only when the group has MIN_N (10, set once below) or more keys; a smaller group
-- returns its count only. No sum, share, percentile or extreme is returned.
-- Sections: N1 rate rows with a NULL (and, in case, 'D', 'A', 'I', '0') code inside the window of the units that still
--           fail on the deposit, N2 units linked when a NULL code is kept, N3 rate agreement of the newly linked units,
--           N4 the pick among the already linked units when NULL-code rows may be chosen.
-- Result rows: N1 41, N2 22, N3 30, N4 21: 114 at most (a split of a group with fewer than MIN_N keys is left out).
-- The steps recompute the build's pieces from the source tables as temporary tables (tmp6_<x>); the shared ones have the
-- text of sql/05_master_v2_checks.sql (tmp5_ renamed tmp6_); the rate rows and the pick follow sql/10_master_build.sql.
-- The one rule that differs: the build keeps a rate row with `DSPER_PROJ_CODE <> 'C'`, which is NULL (so the row is
-- dropped) when the code is NULL; here `DSPER_PROJ_CODE IS DISTINCT FROM 'C'` keeps it, and its band minimum is 0 (the
-- build's ELSE 0). Band minimums: U 0, O 100000, E 250000, other codes 0.
-- Rate agreement = the issue rate x100 equals the initial row's current rate (the test of sql/02_master_checks.sql section F,
-- tolerance 0.000001): equal_x100 / other / null_rate (either rate is missing).

USE ROLE rl_ssdb_prod_life_annuities_analytics_pii_rw;
USE WAREHOUSE wh_ir_prod_xs;
USE DATABASE SSDB_PROD;
USE SCHEMA SSDB_PROD.LR_STRATEGY;

-- ====================================================================================================
-- PARAMETERS: the feed end date (as the second build's table carries it), the follow-up window, the disclosure minimum.
-- The cut = feed end date minus the window, as in the build.
-- ====================================================================================================
CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp6_param AS
SELECT P.*, DATEADD('day', -P.HORIZON_DAYS, P.FEED_DATE) AS V2_CUT
FROM (
    SELECT
        MAX(TRANSACTION_FEED_DATE) AS FEED_DATE
        , 90 AS HORIZON_DAYS
        , 10 AS MIN_N
    FROM SSDB_PROD.LR_STRATEGY.nl_scratch_v2
) P;

-- ====================================================================================================
-- STEPS: the build query's pieces, recomputed from the source tables.
-- ====================================================================================================

-- Population: the units the build starts from.
CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp6_pop AS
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

-- Issue transaction, one row per unit.
-- v2: ties on date and item broken by the remaining columns (the build's ordering).
CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp6_iss AS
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
    ORDER BY DSHIR_EFFECTIVE_DATE DESC, DSHIR_REC_ITEM DESC, DSHIR_INT_RATE DESC NULLS LAST, DSHIR_PRN_DEPOSIT DESC NULLS LAST, DSHIR_RATE_EFF_DATE DESC NULLS LAST
) = 1;

-- Details per unit.
CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp6_details AS
SELECT DSMAR_REC_POL_NUMB, DSMAR_REC_COMPANY, DSMAR_PLAN
FROM IR_PROD.OASYS.DATASMAR;

-- Hold period per product: the index of the first zero in the 17-step schedule.
CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp6_prodd AS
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

-- Every rate table row (the follow-on code too), with the v2 band minimum and the same columns as the build's step.
-- CODE_GRP = the code groups looked at in N1: 'null' for a NULL code, the letter for 'D', 'A', 'I', '0', else NULL.
CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp6_rr AS
SELECT
    TRY_TO_DATE(DSPER_PROJ_EFF_DATE::VARCHAR, 'YYYYMMDD') AS DSPER_PROJ_EFF_DATE
    , TRY_TO_DATE(DSPER_PROJ_END_DATE::VARCHAR, 'YYYYMMDD') AS DSPER_PROJ_END_DATE
    , DSPER_REC_COMPANY
    , DSPER_REC_CODE
    , DSPER_PROJ_CODE
    , CASE
        WHEN DSPER_PROJ_CODE = 'U' THEN 0
        WHEN DSPER_PROJ_CODE = 'O' THEN 100000
        WHEN DSPER_PROJ_CODE = 'E' THEN 250000
        ELSE 0
    END AS MINIMUM_PREMIUM_AMT
    , DSPER_PROJ_CURRENT
    , DSPER_REC_ITEM
    , TRY_TO_NUMBER(DSPER_PROJ_CONSLD_ITEM::VARCHAR) AS LINK_N
    , TRY_TO_DATE(DSPER_PROJ_CONSLD_DATE::VARCHAR, 'YYYYMMDD') AS DSPER_PROJ_CONSLD_DATE
    , DSPER_PROJ_PREM_BAND
    , CASE
        WHEN DSPER_PROJ_CODE IS NULL THEN 'null'
        WHEN DSPER_PROJ_CODE = 'D' THEN 'D'
        WHEN DSPER_PROJ_CODE = 'A' THEN 'A'
        WHEN DSPER_PROJ_CODE = 'I' THEN 'I'
        WHEN DSPER_PROJ_CODE = '0' THEN '0'
    END AS CODE_GRP
FROM IR_PROD.OASYS.DATASPER;

-- The build's initial rows (NULL-code rows dropped, because NULL <> 'C' is NULL) and the rows kept when NULL counts as "not C".
CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp6_ri_old AS
SELECT * FROM SSDB_PROD.LR_STRATEGY.tmp6_rr
WHERE DSPER_PROJ_CODE <> 'C';

CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp6_ri_new AS
SELECT * FROM SSDB_PROD.LR_STRATEGY.tmp6_rr
WHERE DSPER_PROJ_CODE IS DISTINCT FROM 'C';

-- Issue + details, then + product (same text as sql/02_master_checks.sql, steps 3 and 4).
CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp6_oa3 AS
SELECT
    ISS.DSHIR_REC_POL_NUMB AS KEY_ID
    , ISS.DSHIR_EFFECTIVE_DATE AS ISS_DATE
    , ISS.DSHIR_RATE_EFF_DATE AS RATE_DATE
    , ISS.DSHIR_INT_RATE AS ISS_RATE
    , ISS.DSHIR_PRN_DEPOSIT AS DEPOSIT
    , DET.DSMAR_REC_COMPANY AS COMPANY
    , DET.DSMAR_PLAN AS PLAN_CODE
FROM SSDB_PROD.LR_STRATEGY.tmp6_iss ISS
JOIN SSDB_PROD.LR_STRATEGY.tmp6_details DET
    ON ISS.DSHIR_REC_POL_NUMB = DET.DSMAR_REC_POL_NUMB;

CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp6_oa4 AS
SELECT O.*, PD.SURRENDER_CHARGE_PERIOD AS HOLD_YEARS
FROM SSDB_PROD.LR_STRATEGY.tmp6_oa3 O
JOIN SSDB_PROD.LR_STRATEGY.tmp6_prodd PD
    ON O.COMPANY = PD.DSPLR_REC_COMPANY
        AND O.PLAN_CODE = PD.DSPLR_REC_PLAN;

-- Per unit (step 4 units that are in the population): how far the rate join gets under the v2 minimums, with the build's
-- rate rows (LVL_OLD) and with NULL-code rows kept (LVL_NEW). 0 = no initial rate rows for the company and plan; 1 = rows,
-- but the rate date is in no window (or a date is missing); 2 = a window, but the deposit is missing; 3 = a window, but the
-- deposit is below every band minimum there; 4 = all predicates hold. OOS_DATE = issue date plus the hold years (null when
-- the product has no hold period).
CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp6_lvl_old AS
SELECT
    O.KEY_ID
    , MAX(CASE
        WHEN R.DSPER_REC_COMPANY IS NULL THEN 0
        WHEN R.DSPER_PROJ_EFF_DATE IS NOT NULL AND O.RATE_DATE BETWEEN R.DSPER_PROJ_EFF_DATE AND R.DSPER_PROJ_END_DATE THEN
            CASE WHEN O.DEPOSIT IS NULL THEN 2 WHEN O.DEPOSIT >= R.MINIMUM_PREMIUM_AMT THEN 4 ELSE 3 END
        ELSE 1
    END) AS LVL
    , MAX(DATEADD(YEAR, O.HOLD_YEARS, O.ISS_DATE)) AS OOS_DATE
FROM SSDB_PROD.LR_STRATEGY.tmp6_oa4 O
LEFT JOIN SSDB_PROD.LR_STRATEGY.tmp6_ri_old R
    ON O.COMPANY = R.DSPER_REC_COMPANY
        AND O.PLAN_CODE = R.DSPER_REC_CODE
WHERE O.KEY_ID IN (SELECT KEY_ID FROM SSDB_PROD.LR_STRATEGY.tmp6_pop)
GROUP BY O.KEY_ID;

CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp6_lvl_new AS
SELECT
    O.KEY_ID
    , MAX(CASE
        WHEN R.DSPER_REC_COMPANY IS NULL THEN 0
        WHEN R.DSPER_PROJ_EFF_DATE IS NOT NULL AND O.RATE_DATE BETWEEN R.DSPER_PROJ_EFF_DATE AND R.DSPER_PROJ_END_DATE THEN
            CASE WHEN O.DEPOSIT IS NULL THEN 2 WHEN O.DEPOSIT >= R.MINIMUM_PREMIUM_AMT THEN 4 ELSE 3 END
        ELSE 1
    END) AS LVL
FROM SSDB_PROD.LR_STRATEGY.tmp6_oa4 O
LEFT JOIN SSDB_PROD.LR_STRATEGY.tmp6_ri_new R
    ON O.COMPANY = R.DSPER_REC_COMPANY
        AND O.PLAN_CODE = R.DSPER_REC_CODE
WHERE O.KEY_ID IN (SELECT KEY_ID FROM SSDB_PROD.LR_STRATEGY.tmp6_pop)
GROUP BY O.KEY_ID;

-- CUT_CLS: where a unit's OOS date stands against the cut (feed end date minus the window).
CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp6_lvl AS
SELECT
    A.KEY_ID
    , A.LVL AS LVL_OLD
    , B.LVL AS LVL_NEW
    , CASE WHEN B.LVL = 4 AND A.LVL < 4 THEN 1 ELSE 0 END AS NEWLY
    , CASE
        WHEN A.OOS_DATE IS NULL THEN 'hold_period_missing'
        WHEN A.OOS_DATE <= P.V2_CUT THEN 'passes_cut'
        ELSE 'after_cut'
    END AS CUT_CLS
FROM SSDB_PROD.LR_STRATEGY.tmp6_lvl_old A
JOIN SSDB_PROD.LR_STRATEGY.tmp6_lvl_new B ON A.KEY_ID = B.KEY_ID
CROSS JOIN SSDB_PROD.LR_STRATEGY.tmp6_param P;

-- The chosen initial row per unit under each rule: the build's pick (highest band minimum, latest start, then the full
-- tie-break of the build; the last key, the current rate, is added here so that a tie on every build key has one answer).
-- AGREE: the issue rate x100 against the row's current rate; NULL_CODE = 1 when the row's code is NULL; BAND_CLS = the row's
-- DSPER_PROJ_PREM_BAND as null / 0 / other; ROW_SIG = the row's start, end, item, link, code, consolidation date, band column and
-- current rate as one text (a NULL as '<null>'), so that two picks can be compared for being the same row.
CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp6_pick_old AS
SELECT
    O.KEY_ID
    , R.DSPER_PROJ_CODE
    , COALESCE(R.DSPER_PROJ_EFF_DATE::VARCHAR, '<null>') || '|' || COALESCE(R.DSPER_PROJ_END_DATE::VARCHAR, '<null>') || '|' || COALESCE(R.DSPER_REC_ITEM::VARCHAR, '<null>')
        || '|' || COALESCE(R.LINK_N::VARCHAR, '<null>') || '|' || COALESCE(R.DSPER_PROJ_CODE::VARCHAR, '<null>') || '|' || COALESCE(R.DSPER_PROJ_CONSLD_DATE::VARCHAR, '<null>')
        || '|' || COALESCE(R.DSPER_PROJ_PREM_BAND::VARCHAR, '<null>') || '|' || COALESCE(R.DSPER_PROJ_CURRENT::VARCHAR, '<null>') AS ROW_SIG
    , CASE
        WHEN O.ISS_RATE IS NULL OR R.DSPER_PROJ_CURRENT IS NULL THEN 'null_rate'
        WHEN ABS(O.ISS_RATE * 100 - R.DSPER_PROJ_CURRENT) < 0.000001 THEN 'equal_x100'
        ELSE 'other'
    END AS AGREE
    , CASE WHEN R.DSPER_PROJ_CODE IS NULL THEN 1 ELSE 0 END AS NULL_CODE
    , CASE
        WHEN R.DSPER_PROJ_PREM_BAND IS NULL THEN 'null'
        WHEN R.DSPER_PROJ_PREM_BAND::VARCHAR = '0' THEN '0'
        ELSE 'other'
    END AS BAND_CLS
FROM SSDB_PROD.LR_STRATEGY.tmp6_oa4 O
JOIN SSDB_PROD.LR_STRATEGY.tmp6_lvl L
    ON O.KEY_ID = L.KEY_ID AND L.LVL_OLD = 4
JOIN SSDB_PROD.LR_STRATEGY.tmp6_ri_old R
    ON O.COMPANY = R.DSPER_REC_COMPANY
        AND O.PLAN_CODE = R.DSPER_REC_CODE
        AND R.DSPER_PROJ_EFF_DATE IS NOT NULL
        AND O.RATE_DATE BETWEEN R.DSPER_PROJ_EFF_DATE AND R.DSPER_PROJ_END_DATE
        AND O.DEPOSIT >= R.MINIMUM_PREMIUM_AMT
QUALIFY ROW_NUMBER() OVER (
    PARTITION BY O.KEY_ID
    ORDER BY R.MINIMUM_PREMIUM_AMT DESC, R.DSPER_PROJ_EFF_DATE DESC, R.DSPER_PROJ_END_DATE DESC NULLS LAST, R.DSPER_REC_ITEM DESC NULLS LAST
        , R.LINK_N DESC NULLS LAST, R.DSPER_PROJ_CODE DESC NULLS LAST, R.DSPER_PROJ_CONSLD_DATE DESC NULLS LAST, R.DSPER_PROJ_PREM_BAND DESC NULLS LAST
        , R.DSPER_PROJ_CURRENT DESC NULLS LAST
) = 1;

CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp6_pick_new AS
SELECT
    O.KEY_ID
    , R.DSPER_PROJ_CODE
    , COALESCE(R.DSPER_PROJ_EFF_DATE::VARCHAR, '<null>') || '|' || COALESCE(R.DSPER_PROJ_END_DATE::VARCHAR, '<null>') || '|' || COALESCE(R.DSPER_REC_ITEM::VARCHAR, '<null>')
        || '|' || COALESCE(R.LINK_N::VARCHAR, '<null>') || '|' || COALESCE(R.DSPER_PROJ_CODE::VARCHAR, '<null>') || '|' || COALESCE(R.DSPER_PROJ_CONSLD_DATE::VARCHAR, '<null>')
        || '|' || COALESCE(R.DSPER_PROJ_PREM_BAND::VARCHAR, '<null>') || '|' || COALESCE(R.DSPER_PROJ_CURRENT::VARCHAR, '<null>') AS ROW_SIG
    , CASE
        WHEN O.ISS_RATE IS NULL OR R.DSPER_PROJ_CURRENT IS NULL THEN 'null_rate'
        WHEN ABS(O.ISS_RATE * 100 - R.DSPER_PROJ_CURRENT) < 0.000001 THEN 'equal_x100'
        ELSE 'other'
    END AS AGREE
    , CASE WHEN R.DSPER_PROJ_CODE IS NULL THEN 1 ELSE 0 END AS NULL_CODE
    , CASE
        WHEN R.DSPER_PROJ_PREM_BAND IS NULL THEN 'null'
        WHEN R.DSPER_PROJ_PREM_BAND::VARCHAR = '0' THEN '0'
        ELSE 'other'
    END AS BAND_CLS
FROM SSDB_PROD.LR_STRATEGY.tmp6_oa4 O
JOIN SSDB_PROD.LR_STRATEGY.tmp6_lvl L
    ON O.KEY_ID = L.KEY_ID AND L.LVL_NEW = 4
JOIN SSDB_PROD.LR_STRATEGY.tmp6_ri_new R
    ON O.COMPANY = R.DSPER_REC_COMPANY
        AND O.PLAN_CODE = R.DSPER_REC_CODE
        AND R.DSPER_PROJ_EFF_DATE IS NOT NULL
        AND O.RATE_DATE BETWEEN R.DSPER_PROJ_EFF_DATE AND R.DSPER_PROJ_END_DATE
        AND O.DEPOSIT >= R.MINIMUM_PREMIUM_AMT
QUALIFY ROW_NUMBER() OVER (
    PARTITION BY O.KEY_ID
    ORDER BY R.MINIMUM_PREMIUM_AMT DESC, R.DSPER_PROJ_EFF_DATE DESC, R.DSPER_PROJ_END_DATE DESC NULLS LAST, R.DSPER_REC_ITEM DESC NULLS LAST
        , R.LINK_N DESC NULLS LAST, R.DSPER_PROJ_CODE DESC NULLS LAST, R.DSPER_PROJ_CONSLD_DATE DESC NULLS LAST, R.DSPER_PROJ_PREM_BAND DESC NULLS LAST
        , R.DSPER_PROJ_CURRENT DESC NULLS LAST
) = 1;

-- ====================================================================================================
-- N1. Rate rows with a NULL code (and 'D', 'A', 'I', '0', in case) in the window of the units that still fail on the
--     deposit. Population: the units of step 4 (in the population) whose first failing predicate under the v2 minimums
--     is deposit_below_minimum (failing_units). Questions: how many of them have at least one rate row of that code for
--     the same company and plan whose window holds the rate date (any deposit; the build's initial join without its
--     deposit predicate)? Of those, how many have such a row whose rate agrees (the issue rate x100 equals the row's
--     current rate)? Each split by the DSPER_PROJ_PREM_BAND of the row: null / 0 / other. Metrics: unit_count_with_row,
--     unit_count_with_row_band_<null|0|other> (units with a row of that band; a unit with rows of several bands counts in
--     each), unit_count_with_agreeing_row, unit_count_with_agreeing_row_band_<null|0|other> (same, among the agreeing
--     rows). Items code_null, code_D, code_A, code_I, code_0.
-- ====================================================================================================
CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp6_n1m AS
SELECT
    O.KEY_ID
    , R.CODE_GRP
    , CASE
        WHEN R.DSPER_PROJ_PREM_BAND IS NULL THEN 'null'
        WHEN R.DSPER_PROJ_PREM_BAND::VARCHAR = '0' THEN '0'
        ELSE 'other'
    END AS BAND_CLS
    , CASE
        WHEN O.ISS_RATE IS NULL OR R.DSPER_PROJ_CURRENT IS NULL THEN 'null_rate'
        WHEN ABS(O.ISS_RATE * 100 - R.DSPER_PROJ_CURRENT) < 0.000001 THEN 'equal_x100'
        ELSE 'other'
    END AS AGREE
FROM SSDB_PROD.LR_STRATEGY.tmp6_oa4 O
JOIN SSDB_PROD.LR_STRATEGY.tmp6_lvl L
    ON O.KEY_ID = L.KEY_ID AND L.LVL_OLD = 3
JOIN SSDB_PROD.LR_STRATEGY.tmp6_rr R
    ON O.COMPANY = R.DSPER_REC_COMPANY
        AND O.PLAN_CODE = R.DSPER_REC_CODE
        AND R.CODE_GRP IS NOT NULL
        AND R.DSPER_PROJ_EFF_DATE IS NOT NULL
        AND O.RATE_DATE BETWEEN R.DSPER_PROJ_EFF_DATE AND R.DSPER_PROJ_END_DATE;

CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp6_n1c AS
SELECT
    G.GRP
    , G.ORD
    , COALESCE(C.N_ROW, 0) AS N_ROW
    , COALESCE(C.B_NULL, 0) AS B_NULL
    , COALESCE(C.B_0, 0) AS B_0
    , COALESCE(C.B_OTHER, 0) AS B_OTHER
    , COALESCE(C.N_AGR, 0) AS N_AGR
    , COALESCE(C.AB_NULL, 0) AS AB_NULL
    , COALESCE(C.AB_0, 0) AS AB_0
    , COALESCE(C.AB_OTHER, 0) AS AB_OTHER
FROM (VALUES ('null', 1), ('D', 2), ('A', 3), ('I', 4), ('0', 5)) G(GRP, ORD)
LEFT JOIN (
    SELECT
        CODE_GRP
        , COUNT(*) AS N_ROW
        , SUM(B_NULL) AS B_NULL
        , SUM(B_0) AS B_0
        , SUM(B_OTHER) AS B_OTHER
        , SUM(AGR) AS N_AGR
        , SUM(AB_NULL) AS AB_NULL
        , SUM(AB_0) AS AB_0
        , SUM(AB_OTHER) AS AB_OTHER
    FROM (
        SELECT
            KEY_ID
            , CODE_GRP
            , MAX(CASE WHEN BAND_CLS = 'null' THEN 1 ELSE 0 END) AS B_NULL
            , MAX(CASE WHEN BAND_CLS = '0' THEN 1 ELSE 0 END) AS B_0
            , MAX(CASE WHEN BAND_CLS = 'other' THEN 1 ELSE 0 END) AS B_OTHER
            , MAX(CASE WHEN AGREE = 'equal_x100' THEN 1 ELSE 0 END) AS AGR
            , MAX(CASE WHEN AGREE = 'equal_x100' AND BAND_CLS = 'null' THEN 1 ELSE 0 END) AS AB_NULL
            , MAX(CASE WHEN AGREE = 'equal_x100' AND BAND_CLS = '0' THEN 1 ELSE 0 END) AS AB_0
            , MAX(CASE WHEN AGREE = 'equal_x100' AND BAND_CLS = 'other' THEN 1 ELSE 0 END) AS AB_OTHER
        FROM SSDB_PROD.LR_STRATEGY.tmp6_n1m
        GROUP BY KEY_ID, CODE_GRP
    )
    GROUP BY CODE_GRP
) C ON G.GRP = C.CODE_GRP;

CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp6_out_n1 AS
SELECT 'N1_NULL_CODE_ROWS' AS SECTION, 'failing_units' AS ITEM, CAST(NULL AS VARCHAR) AS COLUMN_NAME, 'unit_count' AS METRIC, COUNT(*)::VARCHAR AS VALUE, 10 AS SORT_KEY, CAST(NULL AS BIGINT) AS PARENT_N
FROM SSDB_PROD.LR_STRATEGY.tmp6_lvl WHERE LVL_OLD = 3
UNION ALL
SELECT 'N1_NULL_CODE_ROWS', 'code_' || GRP, 'DSPER_PROJ_CODE', 'unit_count_with_row', N_ROW::VARCHAR, 100 * ORD + 1, CAST(NULL AS BIGINT) FROM SSDB_PROD.LR_STRATEGY.tmp6_n1c
UNION ALL
SELECT 'N1_NULL_CODE_ROWS', 'code_' || GRP, 'DSPER_PROJ_PREM_BAND', 'unit_count_with_row_band_null', B_NULL::VARCHAR, 100 * ORD + 2, N_ROW FROM SSDB_PROD.LR_STRATEGY.tmp6_n1c
UNION ALL
SELECT 'N1_NULL_CODE_ROWS', 'code_' || GRP, 'DSPER_PROJ_PREM_BAND', 'unit_count_with_row_band_0', B_0::VARCHAR, 100 * ORD + 3, N_ROW FROM SSDB_PROD.LR_STRATEGY.tmp6_n1c
UNION ALL
SELECT 'N1_NULL_CODE_ROWS', 'code_' || GRP, 'DSPER_PROJ_PREM_BAND', 'unit_count_with_row_band_other', B_OTHER::VARCHAR, 100 * ORD + 4, N_ROW FROM SSDB_PROD.LR_STRATEGY.tmp6_n1c
UNION ALL
SELECT 'N1_NULL_CODE_ROWS', 'code_' || GRP, 'DSHIR_INT_RATE*100|DSPER_PROJ_CURRENT', 'unit_count_with_agreeing_row', N_AGR::VARCHAR, 100 * ORD + 5, N_ROW FROM SSDB_PROD.LR_STRATEGY.tmp6_n1c
UNION ALL
SELECT 'N1_NULL_CODE_ROWS', 'code_' || GRP, 'DSPER_PROJ_PREM_BAND', 'unit_count_with_agreeing_row_band_null', AB_NULL::VARCHAR, 100 * ORD + 6, N_AGR FROM SSDB_PROD.LR_STRATEGY.tmp6_n1c
UNION ALL
SELECT 'N1_NULL_CODE_ROWS', 'code_' || GRP, 'DSPER_PROJ_PREM_BAND', 'unit_count_with_agreeing_row_band_0', AB_0::VARCHAR, 100 * ORD + 7, N_AGR FROM SSDB_PROD.LR_STRATEGY.tmp6_n1c
UNION ALL
SELECT 'N1_NULL_CODE_ROWS', 'code_' || GRP, 'DSPER_PROJ_PREM_BAND', 'unit_count_with_agreeing_row_band_other', AB_OTHER::VARCHAR, 100 * ORD + 8, N_AGR FROM SSDB_PROD.LR_STRATEGY.tmp6_n1c;

-- ====================================================================================================
-- N2. The rate join with NULL-code rows kept (`DSPER_PROJ_CODE IS DISTINCT FROM 'C'`, a NULL code has band minimum 0).
--     Questions: how many units link under the build's rows (linked_old_predicate) and with NULL-code rows kept
--     (linked_new_predicate); how many are linked only now (newly_linked) and none the other way (no_longer_linked, 0
--     expected); the units by the first failing predicate under each rule (level_<...>); the newly linked units by the
--     level they had under the build's rows, and by where their OOS date (issue date plus the hold years) stands against
--     the cut (feed end date of the second build's table minus the 90-day window): passes_cut (on or before it),
--     after_cut, hold_period_missing.
-- ====================================================================================================
CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp6_out_n2 AS
SELECT 'N2_NEWLY_LINKED' AS SECTION, T.ITEM, CAST(NULL AS VARCHAR) AS COLUMN_NAME, 'unit_count' AS METRIC, T.N::VARCHAR AS VALUE, T.SK AS SORT_KEY, CAST(NULL AS BIGINT) AS PARENT_N
FROM (
    SELECT 'base_units' AS ITEM, COUNT(*) AS N, 10 AS SK FROM SSDB_PROD.LR_STRATEGY.tmp6_lvl
    UNION ALL SELECT 'linked_old_predicate', COUNT(*), 20 FROM SSDB_PROD.LR_STRATEGY.tmp6_lvl WHERE LVL_OLD = 4
    UNION ALL SELECT 'linked_new_predicate', COUNT(*), 30 FROM SSDB_PROD.LR_STRATEGY.tmp6_lvl WHERE LVL_NEW = 4
    UNION ALL SELECT 'newly_linked', COUNT(*), 40 FROM SSDB_PROD.LR_STRATEGY.tmp6_lvl WHERE NEWLY = 1
    UNION ALL SELECT 'no_longer_linked', COUNT(*), 50 FROM SSDB_PROD.LR_STRATEGY.tmp6_lvl WHERE LVL_OLD = 4 AND LVL_NEW < 4
) T
UNION ALL
SELECT 'N2_NEWLY_LINKED', 'level_' || L.ITEM, CAST(NULL AS VARCHAR), 'unit_count_old_predicate', COALESCE(H.N, 0)::VARCHAR, 100 + L.ORD * 2, CAST(NULL AS BIGINT)
FROM (VALUES ('linked', 4, 1), ('no_rate_rows_for_plan', 0, 2), ('no_date_window', 1, 3), ('deposit_below_minimum', 3, 4), ('deposit_missing', 2, 5)) L(ITEM, LVL, ORD)
LEFT JOIN (SELECT LVL_OLD AS LVL, COUNT(*) AS N FROM SSDB_PROD.LR_STRATEGY.tmp6_lvl GROUP BY LVL_OLD) H ON L.LVL = H.LVL
UNION ALL
SELECT 'N2_NEWLY_LINKED', 'level_' || L.ITEM, CAST(NULL AS VARCHAR), 'unit_count_new_predicate', COALESCE(H.N, 0)::VARCHAR, 100 + L.ORD * 2 + 1, CAST(NULL AS BIGINT)
FROM (VALUES ('linked', 4, 1), ('no_rate_rows_for_plan', 0, 2), ('no_date_window', 1, 3), ('deposit_below_minimum', 3, 4), ('deposit_missing', 2, 5)) L(ITEM, LVL, ORD)
LEFT JOIN (SELECT LVL_NEW AS LVL, COUNT(*) AS N FROM SSDB_PROD.LR_STRATEGY.tmp6_lvl GROUP BY LVL_NEW) H ON L.LVL = H.LVL
UNION ALL
SELECT 'N2_NEWLY_LINKED', 'newly_linked_by_level_under_build_rows', CAST(NULL AS VARCHAR), 'unit_count_' || L.ITEM, COALESCE(H.N, 0)::VARCHAR, 200 + L.ORD
    , (SELECT COUNT(*) FROM SSDB_PROD.LR_STRATEGY.tmp6_lvl WHERE NEWLY = 1)
FROM (VALUES ('no_rate_rows_for_plan', 0, 1), ('no_date_window', 1, 2), ('deposit_missing', 2, 3), ('deposit_below_minimum', 3, 4)) L(ITEM, LVL, ORD)
LEFT JOIN (SELECT LVL_OLD AS LVL, COUNT(*) AS N FROM SSDB_PROD.LR_STRATEGY.tmp6_lvl WHERE NEWLY = 1 GROUP BY LVL_OLD) H ON L.LVL = H.LVL
UNION ALL
SELECT 'N2_NEWLY_LINKED', 'newly_linked_by_oos_cut', CAST(NULL AS VARCHAR), 'unit_count_' || L.ITEM, COALESCE(H.N, 0)::VARCHAR, 300 + L.ORD
    , (SELECT COUNT(*) FROM SSDB_PROD.LR_STRATEGY.tmp6_lvl WHERE NEWLY = 1)
FROM (VALUES ('passes_cut', 1), ('after_cut', 2), ('hold_period_missing', 3)) L(ITEM, ORD)
LEFT JOIN (SELECT CUT_CLS, COUNT(*) AS N FROM SSDB_PROD.LR_STRATEGY.tmp6_lvl WHERE NEWLY = 1 GROUP BY CUT_CLS) H ON L.ITEM = H.CUT_CLS;

-- ====================================================================================================
-- N3. Rate agreement of the newly linked units, on the row the build's pick would choose once NULL-code rows are kept.
--     Items: newly_linked (all) and newly_linked_pass_cut (those whose OOS date is on or before the cut). Metrics:
--     unit_count; unit_count_<equal_x100|other|null_rate> (the issue rate x100 against the chosen row's current rate);
--     unit_count_chosen_null_code / unit_count_chosen_other_code (the chosen row's code is NULL or not);
--     unit_count_<null_code|other_code>_<equal_x100|other|null_rate> (the two crossed); unit_count_chosen_band_<null|0|other>
--     (the chosen row's DSPER_PROJ_PREM_BAND).
-- ====================================================================================================
CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp6_n3g AS
SELECT 'newly_linked' AS GRP, P.KEY_ID, P.AGREE, P.NULL_CODE, P.BAND_CLS
FROM SSDB_PROD.LR_STRATEGY.tmp6_pick_new P
JOIN SSDB_PROD.LR_STRATEGY.tmp6_lvl L ON P.KEY_ID = L.KEY_ID AND L.NEWLY = 1
UNION ALL
SELECT 'newly_linked_pass_cut', P.KEY_ID, P.AGREE, P.NULL_CODE, P.BAND_CLS
FROM SSDB_PROD.LR_STRATEGY.tmp6_pick_new P
JOIN SSDB_PROD.LR_STRATEGY.tmp6_lvl L ON P.KEY_ID = L.KEY_ID AND L.NEWLY = 1 AND L.CUT_CLS = 'passes_cut';

CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp6_out_n3 AS
SELECT 'N3_NEWLY_LINKED_RATE' AS SECTION, G.GRP AS ITEM, CAST(NULL AS VARCHAR) AS COLUMN_NAME, 'unit_count' AS METRIC, COALESCE(T.N, 0)::VARCHAR AS VALUE, G.ORD * 1000 + 1 AS SORT_KEY, CAST(NULL AS BIGINT) AS PARENT_N
FROM (VALUES ('newly_linked', 1), ('newly_linked_pass_cut', 2)) G(GRP, ORD)
LEFT JOIN (SELECT GRP, COUNT(*) AS N FROM SSDB_PROD.LR_STRATEGY.tmp6_n3g GROUP BY GRP) T ON G.GRP = T.GRP
UNION ALL
SELECT 'N3_NEWLY_LINKED_RATE', G.GRP, 'DSHIR_INT_RATE*100|DSPER_PROJ_CURRENT', 'unit_count_' || C.LBL, COALESCE(H.N, 0)::VARCHAR, G.ORD * 1000 + 100 + C.ORD, COALESCE(T.N, 0)
FROM (VALUES ('newly_linked', 1), ('newly_linked_pass_cut', 2)) G(GRP, ORD)
CROSS JOIN (VALUES ('equal_x100', 1), ('other', 2), ('null_rate', 3)) C(LBL, ORD)
LEFT JOIN (SELECT GRP, AGREE, COUNT(*) AS N FROM SSDB_PROD.LR_STRATEGY.tmp6_n3g GROUP BY GRP, AGREE) H ON G.GRP = H.GRP AND C.LBL = H.AGREE
LEFT JOIN (SELECT GRP, COUNT(*) AS N FROM SSDB_PROD.LR_STRATEGY.tmp6_n3g GROUP BY GRP) T ON G.GRP = T.GRP
UNION ALL
SELECT 'N3_NEWLY_LINKED_RATE', G.GRP, 'DSPER_PROJ_CODE', 'unit_count_chosen_' || C.LBL, COALESCE(H.N, 0)::VARCHAR, G.ORD * 1000 + 200 + C.ORD, COALESCE(T.N, 0)
FROM (VALUES ('newly_linked', 1), ('newly_linked_pass_cut', 2)) G(GRP, ORD)
CROSS JOIN (VALUES ('null_code', 1, 1), ('other_code', 0, 2)) C(LBL, FLAG, ORD)
LEFT JOIN (SELECT GRP, NULL_CODE, COUNT(*) AS N FROM SSDB_PROD.LR_STRATEGY.tmp6_n3g GROUP BY GRP, NULL_CODE) H ON G.GRP = H.GRP AND C.FLAG = H.NULL_CODE
LEFT JOIN (SELECT GRP, COUNT(*) AS N FROM SSDB_PROD.LR_STRATEGY.tmp6_n3g GROUP BY GRP) T ON G.GRP = T.GRP
UNION ALL
SELECT 'N3_NEWLY_LINKED_RATE', G.GRP, 'DSPER_PROJ_CODE|DSHIR_INT_RATE*100|DSPER_PROJ_CURRENT', 'unit_count_' || K.LBL || '_' || C.LBL, COALESCE(H.N, 0)::VARCHAR, G.ORD * 1000 + 300 + K.ORD * 10 + C.ORD, COALESCE(T.N, 0)
FROM (VALUES ('newly_linked', 1), ('newly_linked_pass_cut', 2)) G(GRP, ORD)
CROSS JOIN (VALUES ('null_code', 1, 1), ('other_code', 0, 2)) K(LBL, FLAG, ORD)
CROSS JOIN (VALUES ('equal_x100', 1), ('other', 2), ('null_rate', 3)) C(LBL, ORD)
LEFT JOIN (SELECT GRP, NULL_CODE, AGREE, COUNT(*) AS N FROM SSDB_PROD.LR_STRATEGY.tmp6_n3g GROUP BY GRP, NULL_CODE, AGREE) H ON G.GRP = H.GRP AND K.FLAG = H.NULL_CODE AND C.LBL = H.AGREE
LEFT JOIN (SELECT GRP, COUNT(*) AS N FROM SSDB_PROD.LR_STRATEGY.tmp6_n3g GROUP BY GRP) T ON G.GRP = T.GRP
UNION ALL
SELECT 'N3_NEWLY_LINKED_RATE', G.GRP, 'DSPER_PROJ_PREM_BAND', 'unit_count_chosen_band_' || C.LBL, COALESCE(H.N, 0)::VARCHAR, G.ORD * 1000 + 400 + C.ORD, COALESCE(T.N, 0)
FROM (VALUES ('newly_linked', 1), ('newly_linked_pass_cut', 2)) G(GRP, ORD)
CROSS JOIN (VALUES ('null', 1), ('0', 2), ('other', 3)) C(LBL, ORD)
LEFT JOIN (SELECT GRP, BAND_CLS, COUNT(*) AS N FROM SSDB_PROD.LR_STRATEGY.tmp6_n3g GROUP BY GRP, BAND_CLS) H ON G.GRP = H.GRP AND C.LBL = H.BAND_CLS
LEFT JOIN (SELECT GRP, COUNT(*) AS N FROM SSDB_PROD.LR_STRATEGY.tmp6_n3g GROUP BY GRP) T ON G.GRP = T.GRP;

-- ====================================================================================================
-- N4. The already linked units (linked under the build's rows) if NULL-code rows were allowed. Questions: does the
--     chosen row change for any unit (pick_changed: any of the row's start, end, item, link, code, consolidation date,
--     band column or current rate differs, NULL equal to NULL: the ROW_SIG text)? Agreement of the issue rate x100 with the chosen
--     row's current rate before (pick_before) and after (pick_after). For the changed picks: the agreement before and after
--     crossed (unit_count_<before>_to_<after>), the new row's band column, and how many new rows have a NULL code (all of
--     them, if only NULL-code rows were added).
-- ====================================================================================================
CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp6_n4 AS
SELECT
    A.KEY_ID
    , A.AGREE AS AGREE_BEFORE
    , B.AGREE AS AGREE_AFTER
    , B.BAND_CLS AS BAND_AFTER
    , B.NULL_CODE AS NULL_CODE_AFTER
    , CASE WHEN A.ROW_SIG <> B.ROW_SIG THEN 1 ELSE 0
    END AS CHANGED
FROM SSDB_PROD.LR_STRATEGY.tmp6_pick_old A
JOIN SSDB_PROD.LR_STRATEGY.tmp6_pick_new B ON A.KEY_ID = B.KEY_ID;

CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp6_out_n4 AS
SELECT 'N4_ALREADY_LINKED_PICK' AS SECTION, 'already_linked' AS ITEM, CAST(NULL AS VARCHAR) AS COLUMN_NAME, 'unit_count' AS METRIC, COUNT(*)::VARCHAR AS VALUE, 10 AS SORT_KEY, CAST(NULL AS BIGINT) AS PARENT_N
FROM SSDB_PROD.LR_STRATEGY.tmp6_n4
UNION ALL
SELECT 'N4_ALREADY_LINKED_PICK', 'pick_changed', CAST(NULL AS VARCHAR), 'unit_count', COUNT(*)::VARCHAR, 20, (SELECT COUNT(*) FROM SSDB_PROD.LR_STRATEGY.tmp6_n4)
FROM SSDB_PROD.LR_STRATEGY.tmp6_n4 WHERE CHANGED = 1
UNION ALL
SELECT 'N4_ALREADY_LINKED_PICK', 'pick_before', 'DSHIR_INT_RATE*100|DSPER_PROJ_CURRENT', 'unit_count_' || C.LBL, COALESCE(H.N, 0)::VARCHAR, 100 + C.ORD, (SELECT COUNT(*) FROM SSDB_PROD.LR_STRATEGY.tmp6_n4)
FROM (VALUES ('equal_x100', 1), ('other', 2), ('null_rate', 3)) C(LBL, ORD)
LEFT JOIN (SELECT AGREE_BEFORE AS LBL, COUNT(*) AS N FROM SSDB_PROD.LR_STRATEGY.tmp6_n4 GROUP BY AGREE_BEFORE) H ON C.LBL = H.LBL
UNION ALL
SELECT 'N4_ALREADY_LINKED_PICK', 'pick_after', 'DSHIR_INT_RATE*100|DSPER_PROJ_CURRENT', 'unit_count_' || C.LBL, COALESCE(H.N, 0)::VARCHAR, 200 + C.ORD, (SELECT COUNT(*) FROM SSDB_PROD.LR_STRATEGY.tmp6_n4)
FROM (VALUES ('equal_x100', 1), ('other', 2), ('null_rate', 3)) C(LBL, ORD)
LEFT JOIN (SELECT AGREE_AFTER AS LBL, COUNT(*) AS N FROM SSDB_PROD.LR_STRATEGY.tmp6_n4 GROUP BY AGREE_AFTER) H ON C.LBL = H.LBL
UNION ALL
SELECT 'N4_ALREADY_LINKED_PICK', 'changed_before_to_after', 'DSHIR_INT_RATE*100|DSPER_PROJ_CURRENT', 'unit_count_' || A.LBL || '_to_' || B.LBL, COALESCE(H.N, 0)::VARCHAR, 300 + A.ORD * 10 + B.ORD
    , (SELECT COUNT(*) FROM SSDB_PROD.LR_STRATEGY.tmp6_n4 WHERE CHANGED = 1)
FROM (VALUES ('equal_x100', 1), ('other', 2), ('null_rate', 3)) A(LBL, ORD)
CROSS JOIN (VALUES ('equal_x100', 1), ('other', 2), ('null_rate', 3)) B(LBL, ORD)
LEFT JOIN (SELECT AGREE_BEFORE, AGREE_AFTER, COUNT(*) AS N FROM SSDB_PROD.LR_STRATEGY.tmp6_n4 WHERE CHANGED = 1 GROUP BY AGREE_BEFORE, AGREE_AFTER) H
    ON A.LBL = H.AGREE_BEFORE AND B.LBL = H.AGREE_AFTER
UNION ALL
SELECT 'N4_ALREADY_LINKED_PICK', 'changed_new_row', 'DSPER_PROJ_PREM_BAND', 'unit_count_band_' || C.LBL, COALESCE(H.N, 0)::VARCHAR, 400 + C.ORD
    , (SELECT COUNT(*) FROM SSDB_PROD.LR_STRATEGY.tmp6_n4 WHERE CHANGED = 1)
FROM (VALUES ('null', 1), ('0', 2), ('other', 3)) C(LBL, ORD)
LEFT JOIN (SELECT BAND_AFTER, COUNT(*) AS N FROM SSDB_PROD.LR_STRATEGY.tmp6_n4 WHERE CHANGED = 1 GROUP BY BAND_AFTER) H ON C.LBL = H.BAND_AFTER
UNION ALL
SELECT 'N4_ALREADY_LINKED_PICK', 'changed_new_row', 'DSPER_PROJ_CODE', 'unit_count_null_code', COUNT(*)::VARCHAR, 410
    , (SELECT COUNT(*) FROM SSDB_PROD.LR_STRATEGY.tmp6_n4 WHERE CHANGED = 1)
FROM SSDB_PROD.LR_STRATEGY.tmp6_n4 WHERE CHANGED = 1 AND NULL_CODE_AFTER = 1;

-- ====================================================================================================
-- RESULT: everything, ordered by section then sort key (the sort key and the parent count are dropped). A split whose
-- group has fewer than MIN_N keys is left out: that group returns its count only.
-- ====================================================================================================
SELECT T.SECTION, T.ITEM, T.COLUMN_NAME, T.METRIC, T.VALUE
FROM (
    SELECT * FROM SSDB_PROD.LR_STRATEGY.tmp6_out_n1
    UNION ALL SELECT * FROM SSDB_PROD.LR_STRATEGY.tmp6_out_n2
    UNION ALL SELECT * FROM SSDB_PROD.LR_STRATEGY.tmp6_out_n3
    UNION ALL SELECT * FROM SSDB_PROD.LR_STRATEGY.tmp6_out_n4
) T
CROSS JOIN SSDB_PROD.LR_STRATEGY.tmp6_param P
WHERE T.PARENT_N IS NULL OR T.PARENT_N >= P.MIN_N
ORDER BY T.SECTION, T.SORT_KEY, T.ITEM, T.COLUMN_NAME, T.METRIC;
