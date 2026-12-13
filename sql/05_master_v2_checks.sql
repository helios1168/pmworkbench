-- Checks of the second master build (SSDB_PROD.LR_STRATEGY.nl_scratch_v2) against the first (SSDB_PROD.LR_STRATEGY.nl_scratch).
-- Read only: the only objects created are TEMPORARY tables. The USE lines are the ones sql/10_master_build.sql runs under.
-- One Run All, one result: SECTION, ITEM, COLUMN_NAME, METRIC, VALUE (all text), ordered by section.
-- Only counts and dates come back (no sum, share, percentile or per-group min / max). The key column is never selected into
-- the result. DISCLOSURE RULE: a group with fewer than MIN_N (10, set once below) keys returns its count only; the only
-- extremes returned are the table-wide min / max of the OOS date, and only when the table has MIN_N or more keys.
-- Sections: V1 reconciliation by key, V2 selection under the v2 logic, V3 units that still fail on the deposit,
--           V4 v2 fields, V5 termination-row rate against the chosen renewal rate.
-- Result rows per section: V1 59, V2 28, V3 41 plus up to about 15 code signatures, V4 26 plus the code cross-tab (capped
-- at 200 pairs, the rest as 'other'), V5 21; at most about 400 in all.
-- The steps recompute the build's pieces from the source tables as temporary tables (tmp5_<x>); the shared ones have the
-- text of sql/02_master_checks.sql except the changes marked `-- v2:` (they follow sql/10_master_build.sql).
-- First-build rules recomputed here: band minimums D 25000, U 50000, O 100000, E 250000, cut date V1_CUT; v2 rules: band
-- minimums U 0, O 100000, E 250000 (other codes 0), cut = feed end date minus HORIZON_DAYS.

USE ROLE rl_ssdb_prod_life_annuities_analytics_pii_rw;
USE WAREHOUSE wh_ir_prod_xs;
USE DATABASE SSDB_PROD;
USE SCHEMA SSDB_PROD.LR_STRATEGY;

-- ====================================================================================================
-- PARAMETERS: the feed end date (latest termination effective date), the follow-up window, the first build's cut date
-- (the one value to change), the disclosure minimum.
-- ====================================================================================================
CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp5_param AS
SELECT P.*, DATEADD('day', -P.HORIZON_DAYS, P.FEED_DATE) AS V2_CUT
FROM (
    SELECT
        MAX(TRY_TO_DATE(DSHIR_EFFECTIVE_DATE::VARCHAR, 'YYYYMMDD')) AS FEED_DATE
        , 90 AS HORIZON_DAYS
        , CAST('2026-09-01' AS DATE) AS V1_CUT
        , 10 AS MIN_N
    FROM IR_PROD.OASYS.DATASHIR
    WHERE DSHIR_FUNCTION = 'TRM'
) P;

-- ====================================================================================================
-- STEPS: the build query's pieces, recomputed from the source tables.
-- ====================================================================================================

-- Population: the units the build starts from.
CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp5_pop AS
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
CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp5_iss AS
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
CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp5_details AS
SELECT DSMAR_REC_POL_NUMB, DSMAR_REC_COMPANY, DSMAR_PLAN
FROM IR_PROD.OASYS.DATASMAR;

-- Hold period per product: the index of the first zero in the 17-step schedule.
CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp5_prodd AS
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

-- Initial rate rows only (the follow-on code never joins as an initial rate), with the band minimum under both rule sets:
-- MIN_V1 = the first build's, MIN_V2 = the second build's (U 0, O 100000, E 250000, other codes 0).
CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp5_ri AS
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
    END AS MIN_V1
    , CASE
        WHEN DSPER_PROJ_CODE = 'U' THEN 0
        WHEN DSPER_PROJ_CODE = 'O' THEN 100000
        WHEN DSPER_PROJ_CODE = 'E' THEN 250000
        ELSE 0
    END AS MIN_V2
    , DSPER_REC_ITEM
FROM IR_PROD.OASYS.DATASPER
WHERE DSPER_PROJ_CODE <> 'C';

-- Issue + details, then + product (same text as sql/02_master_checks.sql, steps 3 and 4).
CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp5_oa3 AS
SELECT
    ISS.DSHIR_REC_POL_NUMB AS KEY_ID
    , ISS.DSHIR_EFFECTIVE_DATE AS ISS_DATE
    , ISS.DSHIR_RATE_EFF_DATE AS RATE_DATE
    , ISS.DSHIR_INT_RATE AS ISS_RATE
    , ISS.DSHIR_PRN_DEPOSIT AS DEPOSIT
    , DET.DSMAR_REC_COMPANY AS COMPANY
    , DET.DSMAR_PLAN AS PLAN_CODE
FROM SSDB_PROD.LR_STRATEGY.tmp5_iss ISS
JOIN SSDB_PROD.LR_STRATEGY.tmp5_details DET
    ON ISS.DSHIR_REC_POL_NUMB = DET.DSMAR_REC_POL_NUMB;

CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp5_oa4 AS
SELECT O.*, PD.SURRENDER_CHARGE_PERIOD AS HOLD_YEARS
FROM SSDB_PROD.LR_STRATEGY.tmp5_oa3 O
JOIN SSDB_PROD.LR_STRATEGY.tmp5_prodd PD
    ON O.COMPANY = PD.DSPLR_REC_COMPANY
        AND O.PLAN_CODE = PD.DSPLR_REC_PLAN;

-- Per unit (step 4 units that are in the population): how far the rate join gets, the best of its attempts, under each
-- rule set. 0 = no initial rate rows for the company and plan; 1 = rows, but the rate date is in no window (or a date is
-- missing); 2 = a window, but the deposit is missing; 3 = a window, but the deposit is below every band minimum there;
-- 4 = all predicates hold.
CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp5_lvl AS
SELECT
    O.KEY_ID
    , MAX(CASE
        WHEN R.DSPER_REC_COMPANY IS NULL THEN 0
        WHEN R.DSPER_PROJ_EFF_DATE IS NOT NULL AND O.RATE_DATE BETWEEN R.DSPER_PROJ_EFF_DATE AND R.DSPER_PROJ_END_DATE THEN
            CASE WHEN O.DEPOSIT IS NULL THEN 2 WHEN O.DEPOSIT >= R.MIN_V1 THEN 4 ELSE 3 END
        ELSE 1
    END) AS LVL_V1
    , MAX(CASE
        WHEN R.DSPER_REC_COMPANY IS NULL THEN 0
        WHEN R.DSPER_PROJ_EFF_DATE IS NOT NULL AND O.RATE_DATE BETWEEN R.DSPER_PROJ_EFF_DATE AND R.DSPER_PROJ_END_DATE THEN
            CASE WHEN O.DEPOSIT IS NULL THEN 2 WHEN O.DEPOSIT >= R.MIN_V2 THEN 4 ELSE 3 END
        ELSE 1
    END) AS LVL_V2
FROM SSDB_PROD.LR_STRATEGY.tmp5_oa4 O
LEFT JOIN SSDB_PROD.LR_STRATEGY.tmp5_ri R
    ON O.COMPANY = R.DSPER_REC_COMPANY
        AND O.PLAN_CODE = R.DSPER_REC_CODE
WHERE O.KEY_ID IN (SELECT KEY_ID FROM SSDB_PROD.LR_STRATEGY.tmp5_pop)
GROUP BY O.KEY_ID;

-- v2: rate match, all matching rows (v2 band minimums, initial rows only), then one row per unit with the OOS date
-- (issue date plus the hold years). Which row is kept does not change any count here.
CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp5_oa5 AS
SELECT
    O.*
    , R.MIN_V2 AS MIN_AMT
    , R.DSPER_PROJ_EFF_DATE AS BAND_START
    , R.DSPER_PROJ_END_DATE AS BAND_END
    , R.DSPER_REC_ITEM AS BAND_ITEM
FROM SSDB_PROD.LR_STRATEGY.tmp5_oa4 O
JOIN SSDB_PROD.LR_STRATEGY.tmp5_ri R
    ON O.COMPANY = R.DSPER_REC_COMPANY
        AND O.PLAN_CODE = R.DSPER_REC_CODE
        AND R.DSPER_PROJ_EFF_DATE IS NOT NULL
        AND O.RATE_DATE BETWEEN R.DSPER_PROJ_EFF_DATE AND R.DSPER_PROJ_END_DATE
        AND O.DEPOSIT >= R.MIN_V2;

CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp5_oa5q AS
SELECT O.*, DATEADD(YEAR, O.HOLD_YEARS, O.ISS_DATE) AS OOS_DATE
FROM SSDB_PROD.LR_STRATEGY.tmp5_oa5 O
QUALIFY ROW_NUMBER() OVER (
    PARTITION BY O.KEY_ID ORDER BY O.MIN_AMT DESC, O.BAND_START DESC, O.BAND_END DESC NULLS LAST, O.BAND_ITEM DESC NULLS LAST
) = 1;

-- Population rows after each step (population joined to the step's result, as the build joins them).
CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp5_steps AS
SELECT 1 AS STEP_NO, KEY_ID FROM SSDB_PROD.LR_STRATEGY.tmp5_pop
UNION ALL
SELECT 2, PH.KEY_ID
FROM SSDB_PROD.LR_STRATEGY.tmp5_pop PH JOIN SSDB_PROD.LR_STRATEGY.tmp5_iss ISS ON PH.KEY_ID = ISS.DSHIR_REC_POL_NUMB
UNION ALL
SELECT 3, PH.KEY_ID
FROM SSDB_PROD.LR_STRATEGY.tmp5_pop PH JOIN SSDB_PROD.LR_STRATEGY.tmp5_oa3 O ON PH.KEY_ID = O.KEY_ID
UNION ALL
SELECT 4, PH.KEY_ID
FROM SSDB_PROD.LR_STRATEGY.tmp5_pop PH JOIN SSDB_PROD.LR_STRATEGY.tmp5_oa4 O ON PH.KEY_ID = O.KEY_ID
UNION ALL
SELECT 5, PH.KEY_ID
FROM SSDB_PROD.LR_STRATEGY.tmp5_pop PH JOIN SSDB_PROD.LR_STRATEGY.tmp5_oa5 O ON PH.KEY_ID = O.KEY_ID
UNION ALL
SELECT 6, PH.KEY_ID
FROM SSDB_PROD.LR_STRATEGY.tmp5_pop PH JOIN SSDB_PROD.LR_STRATEGY.tmp5_oa5q O ON PH.KEY_ID = O.KEY_ID
WHERE O.HOLD_YEARS IS NOT NULL
UNION ALL
SELECT 7, PH.KEY_ID
FROM SSDB_PROD.LR_STRATEGY.tmp5_pop PH
JOIN SSDB_PROD.LR_STRATEGY.tmp5_oa5q O ON PH.KEY_ID = O.KEY_ID
CROSS JOIN SSDB_PROD.LR_STRATEGY.tmp5_param P
WHERE O.OOS_DATE <= P.V2_CUT;

-- ====================================================================================================
-- V1. Reconciliation by key. Questions: how many keys are in both tables, only in the first (v1), only in the second (v2)?
--     Each key in only one is walked through the build's steps under the OTHER table's rules (v1 keys under the v2 rules,
--     v2 keys under the v1 rules) and put under the first step it fails, in build order:
--     not_in_population, no_issue_txn, no_details, no_product, no_rate_rows_for_plan, no_date_window, deposit_missing,
--     deposit_below_minimum (the band reason), hold_period_missing, oos_after_cut (the OOS date is past the other table's
--     cut date), passes_recompute (every step passes: the recompute does not explain the key). Items only_v1 / only_v2,
--     metric unit_count_<step>. The build's as-of join to the monthly snapshots is not a step here: a key with no snapshot
--     stays (null snapshot columns).
--     For keys in both (one row per key; tables with 2+ rows per key are reduced to one): per field, equal / different /
--     both_null / a_null_only / b_null_only, with a = v1 and b = v2 (renewal rate: a = v1's, b = v2's chosen rate; the
--     first-hop line: a = v1's, b = v2's first-hop rate). Numbers compare with tolerance 0.0001.
-- ====================================================================================================
CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp5_v1 AS
SELECT
    POLICY_NUM AS KEY_ID
    , POLICY_OUT_OF_SURRENDER_DATE AS OOS_DATE
    , PREMIUM_BAND_CD AS BAND_CD
    , POLICY_INITIAL_CREDITING_RATE AS INIT_RATE
    , POLICY_RENEWAL_CREDITING_RATE AS REN_RATE
    , POLICY_INITIAL_PREMIUM_AMT AS PREM_AMT
FROM SSDB_PROD.LR_STRATEGY.nl_scratch
QUALIFY ROW_NUMBER() OVER (
    PARTITION BY POLICY_NUM
    ORDER BY POLICY_OUT_OF_SURRENDER_DATE NULLS LAST, POLICY_RENEWAL_CREDITING_RATE NULLS LAST, POLICY_INITIAL_CREDITING_RATE NULLS LAST, POLICY_INITIAL_PREMIUM_AMT NULLS LAST, PREMIUM_BAND_CD NULLS LAST
) = 1;

CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp5_v2 AS
SELECT
    POLICY_NUM AS KEY_ID
    , POLICY_OUT_OF_SURRENDER_DATE AS OOS_DATE
    , PREMIUM_BAND_CD AS BAND_CD
    , POLICY_INITIAL_CREDITING_RATE AS INIT_RATE
    , POLICY_RENEWAL_CREDITING_RATE AS REN_RATE
    , POLICY_RENEWAL_CREDITING_RATE_FIRST_HOP AS FH_RATE
    , POLICY_INITIAL_PREMIUM_AMT AS PREM_AMT
FROM SSDB_PROD.LR_STRATEGY.nl_scratch_v2
QUALIFY ROW_NUMBER() OVER (
    PARTITION BY POLICY_NUM
    ORDER BY POLICY_OUT_OF_SURRENDER_DATE NULLS LAST, POLICY_RENEWAL_CREDITING_RATE NULLS LAST, POLICY_INITIAL_CREDITING_RATE NULLS LAST, POLICY_INITIAL_PREMIUM_AMT NULLS LAST, PREMIUM_BAND_CD NULLS LAST
) = 1;

CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp5_ov AS
SELECT
    COALESCE(A.KEY_ID, B.KEY_ID) AS KEY_ID
    , CASE WHEN A.KEY_ID IS NULL THEN 0 ELSE 1 END AS IN_V1
    , CASE WHEN B.KEY_ID IS NULL THEN 0 ELSE 1 END AS IN_V2
    , A.OOS_DATE AS A_OOS
    , B.OOS_DATE AS B_OOS
    , A.BAND_CD AS A_BAND
    , B.BAND_CD AS B_BAND
    , A.INIT_RATE AS A_INIT
    , B.INIT_RATE AS B_INIT
    , A.PREM_AMT AS A_PREM
    , B.PREM_AMT AS B_PREM
    , A.REN_RATE AS A_REN
    , B.REN_RATE AS B_REN
    , B.FH_RATE AS B_FH
FROM SSDB_PROD.LR_STRATEGY.tmp5_v1 A
FULL OUTER JOIN SSDB_PROD.LR_STRATEGY.tmp5_v2 B
    ON A.KEY_ID = B.KEY_ID;

-- Keys in only one table, with how far each step gets (see the V1 note).
CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp5_k AS
SELECT
    S.KEY_ID
    , S.IN_V1
    , S.IN_V2
    , CASE WHEN P.KEY_ID IS NULL THEN 0 ELSE 1 END AS IN_POP
    , CASE WHEN I.DSHIR_REC_POL_NUMB IS NULL THEN 0 ELSE 1 END AS HAS_ISS
    , CASE WHEN O3.KEY_ID IS NULL THEN 0 ELSE 1 END AS HAS_DET
    , CASE WHEN O4.KEY_ID IS NULL THEN 0 ELSE 1 END AS HAS_PROD
    , L.LVL_V1
    , L.LVL_V2
    , O4.OOS_DATE
FROM (SELECT KEY_ID, IN_V1, IN_V2 FROM SSDB_PROD.LR_STRATEGY.tmp5_ov WHERE IN_V1 <> IN_V2) S
LEFT JOIN (SELECT DISTINCT KEY_ID FROM SSDB_PROD.LR_STRATEGY.tmp5_pop) P ON S.KEY_ID = P.KEY_ID
LEFT JOIN SSDB_PROD.LR_STRATEGY.tmp5_iss I ON S.KEY_ID = I.DSHIR_REC_POL_NUMB
LEFT JOIN (SELECT DISTINCT KEY_ID FROM SSDB_PROD.LR_STRATEGY.tmp5_oa3) O3 ON S.KEY_ID = O3.KEY_ID
LEFT JOIN (SELECT KEY_ID, MAX(DATEADD(YEAR, HOLD_YEARS, ISS_DATE)) AS OOS_DATE FROM SSDB_PROD.LR_STRATEGY.tmp5_oa4 GROUP BY KEY_ID) O4 ON S.KEY_ID = O4.KEY_ID
LEFT JOIN SSDB_PROD.LR_STRATEGY.tmp5_lvl L ON S.KEY_ID = L.KEY_ID;

CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp5_why AS
SELECT
    K.KEY_ID
    , K.IN_V1
    , K.IN_V2
    , CASE
        WHEN K.IN_POP = 0 THEN 'not_in_population'
        WHEN K.HAS_ISS = 0 THEN 'no_issue_txn'
        WHEN K.HAS_DET = 0 THEN 'no_details'
        WHEN K.HAS_PROD = 0 THEN 'no_product'
        WHEN K.LVL_V1 = 0 THEN 'no_rate_rows_for_plan'
        WHEN K.LVL_V1 = 1 THEN 'no_date_window'
        WHEN K.LVL_V1 = 2 THEN 'deposit_missing'
        WHEN K.LVL_V1 = 3 THEN 'deposit_below_minimum'
        WHEN K.OOS_DATE IS NULL THEN 'hold_period_missing'
        WHEN K.OOS_DATE > P.V1_CUT THEN 'oos_after_cut'
        ELSE 'passes_recompute'
    END AS WHY_V1
    , CASE
        WHEN K.IN_POP = 0 THEN 'not_in_population'
        WHEN K.HAS_ISS = 0 THEN 'no_issue_txn'
        WHEN K.HAS_DET = 0 THEN 'no_details'
        WHEN K.HAS_PROD = 0 THEN 'no_product'
        WHEN K.LVL_V2 = 0 THEN 'no_rate_rows_for_plan'
        WHEN K.LVL_V2 = 1 THEN 'no_date_window'
        WHEN K.LVL_V2 = 2 THEN 'deposit_missing'
        WHEN K.LVL_V2 = 3 THEN 'deposit_below_minimum'
        WHEN K.OOS_DATE IS NULL THEN 'hold_period_missing'
        WHEN K.OOS_DATE > P.V2_CUT THEN 'oos_after_cut'
        ELSE 'passes_recompute'
    END AS WHY_V2
FROM SSDB_PROD.LR_STRATEGY.tmp5_k K
CROSS JOIN SSDB_PROD.LR_STRATEGY.tmp5_param P;

-- Field agreement for keys in both tables, one row per key and field.
CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp5_cmp AS
SELECT KEY_ID, 'POLICY_OUT_OF_SURRENDER_DATE' AS FLD
    , CASE WHEN A_OOS IS NULL AND B_OOS IS NULL THEN 'both_null' WHEN A_OOS IS NULL THEN 'a_null_only' WHEN B_OOS IS NULL THEN 'b_null_only'
           WHEN A_OOS = B_OOS THEN 'equal' ELSE 'different' END AS CLS
FROM SSDB_PROD.LR_STRATEGY.tmp5_ov WHERE IN_V1 = 1 AND IN_V2 = 1
UNION ALL
SELECT KEY_ID, 'PREMIUM_BAND_CD'
    , CASE WHEN A_BAND IS NULL AND B_BAND IS NULL THEN 'both_null' WHEN A_BAND IS NULL THEN 'a_null_only' WHEN B_BAND IS NULL THEN 'b_null_only'
           WHEN A_BAND = B_BAND THEN 'equal' ELSE 'different' END
FROM SSDB_PROD.LR_STRATEGY.tmp5_ov WHERE IN_V1 = 1 AND IN_V2 = 1
UNION ALL
SELECT KEY_ID, 'POLICY_INITIAL_CREDITING_RATE'
    , CASE WHEN A_INIT IS NULL AND B_INIT IS NULL THEN 'both_null' WHEN A_INIT IS NULL THEN 'a_null_only' WHEN B_INIT IS NULL THEN 'b_null_only'
           WHEN ABS(A_INIT - B_INIT) < 0.0001 THEN 'equal' ELSE 'different' END
FROM SSDB_PROD.LR_STRATEGY.tmp5_ov WHERE IN_V1 = 1 AND IN_V2 = 1
UNION ALL
SELECT KEY_ID, 'POLICY_INITIAL_PREMIUM_AMT'
    , CASE WHEN A_PREM IS NULL AND B_PREM IS NULL THEN 'both_null' WHEN A_PREM IS NULL THEN 'a_null_only' WHEN B_PREM IS NULL THEN 'b_null_only'
           WHEN ABS(A_PREM - B_PREM) < 0.0001 THEN 'equal' ELSE 'different' END
FROM SSDB_PROD.LR_STRATEGY.tmp5_ov WHERE IN_V1 = 1 AND IN_V2 = 1
UNION ALL
SELECT KEY_ID, 'POLICY_RENEWAL_CREDITING_RATE'
    , CASE WHEN A_REN IS NULL AND B_REN IS NULL THEN 'both_null' WHEN A_REN IS NULL THEN 'a_null_only' WHEN B_REN IS NULL THEN 'b_null_only'
           WHEN ABS(A_REN - B_REN) < 0.0001 THEN 'equal' ELSE 'different' END
FROM SSDB_PROD.LR_STRATEGY.tmp5_ov WHERE IN_V1 = 1 AND IN_V2 = 1
UNION ALL
SELECT KEY_ID, 'POLICY_RENEWAL_CREDITING_RATE_FIRST_HOP'
    , CASE WHEN A_REN IS NULL AND B_FH IS NULL THEN 'both_null' WHEN A_REN IS NULL THEN 'a_null_only' WHEN B_FH IS NULL THEN 'b_null_only'
           WHEN ABS(A_REN - B_FH) < 0.0001 THEN 'equal' ELSE 'different' END
FROM SSDB_PROD.LR_STRATEGY.tmp5_ov WHERE IN_V1 = 1 AND IN_V2 = 1;

CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp5_out_v1 AS
SELECT 'V1_RECONCILE' AS SECTION, 'v1_table' AS ITEM, CAST(NULL AS VARCHAR) AS COLUMN_NAME, 'row_count' AS METRIC, COUNT(*)::VARCHAR AS VALUE, 10 AS SORT_KEY
FROM SSDB_PROD.LR_STRATEGY.nl_scratch
UNION ALL
SELECT 'V1_RECONCILE', 'v1_table', 'POLICY_NUM', 'distinct_count', COUNT(DISTINCT POLICY_NUM)::VARCHAR, 11
FROM SSDB_PROD.LR_STRATEGY.nl_scratch
UNION ALL
SELECT 'V1_RECONCILE', 'v2_table', CAST(NULL AS VARCHAR), 'row_count', COUNT(*)::VARCHAR, 20
FROM SSDB_PROD.LR_STRATEGY.nl_scratch_v2
UNION ALL
SELECT 'V1_RECONCILE', 'v2_table', 'POLICY_NUM', 'distinct_count', COUNT(DISTINCT POLICY_NUM)::VARCHAR, 21
FROM SSDB_PROD.LR_STRATEGY.nl_scratch_v2
UNION ALL
SELECT 'V1_RECONCILE', 'in_both', CAST(NULL AS VARCHAR), 'unit_count', COUNT(*)::VARCHAR, 30 FROM SSDB_PROD.LR_STRATEGY.tmp5_ov WHERE IN_V1 = 1 AND IN_V2 = 1
UNION ALL
SELECT 'V1_RECONCILE', 'only_v1', CAST(NULL AS VARCHAR), 'unit_count', COUNT(*)::VARCHAR, 1000 FROM SSDB_PROD.LR_STRATEGY.tmp5_ov WHERE IN_V1 = 1 AND IN_V2 = 0
UNION ALL
SELECT 'V1_RECONCILE', 'only_v2', CAST(NULL AS VARCHAR), 'unit_count', COUNT(*)::VARCHAR, 2000 FROM SSDB_PROD.LR_STRATEGY.tmp5_ov WHERE IN_V1 = 0 AND IN_V2 = 1
UNION ALL
SELECT 'V1_RECONCILE', I.ITEM, CAST(NULL AS VARCHAR), 'unit_count_' || W.LBL, COALESCE(H.N, 0)::VARCHAR, I.SK + W.ORD
FROM (VALUES ('only_v1', 1000), ('only_v2', 2000)) I(ITEM, SK)
CROSS JOIN (VALUES
    ('not_in_population', 1), ('no_issue_txn', 2), ('no_details', 3), ('no_product', 4), ('no_rate_rows_for_plan', 5),
    ('no_date_window', 6), ('deposit_missing', 7), ('deposit_below_minimum', 8), ('hold_period_missing', 9),
    ('oos_after_cut', 10), ('passes_recompute', 11)
) W(LBL, ORD)
LEFT JOIN (
    SELECT 'only_v1' AS ITEM, WHY_V2 AS LBL, COUNT(*) AS N FROM SSDB_PROD.LR_STRATEGY.tmp5_why WHERE IN_V1 = 1 AND IN_V2 = 0 GROUP BY WHY_V2
    UNION ALL
    SELECT 'only_v2', WHY_V1, COUNT(*) FROM SSDB_PROD.LR_STRATEGY.tmp5_why WHERE IN_V1 = 0 AND IN_V2 = 1 GROUP BY WHY_V1
) H ON I.ITEM = H.ITEM AND W.LBL = H.LBL
UNION ALL
SELECT 'V1_RECONCILE', 'in_both', F.FLD, 'unit_count_' || C.CLS, COALESCE(H.N, 0)::VARCHAR, 3000 + F.ORD * 10 + C.ORD
FROM (VALUES
    ('POLICY_OUT_OF_SURRENDER_DATE', 1), ('PREMIUM_BAND_CD', 2), ('POLICY_INITIAL_CREDITING_RATE', 3),
    ('POLICY_INITIAL_PREMIUM_AMT', 4), ('POLICY_RENEWAL_CREDITING_RATE', 5), ('POLICY_RENEWAL_CREDITING_RATE_FIRST_HOP', 6)
) F(FLD, ORD)
CROSS JOIN (VALUES ('equal', 1), ('different', 2), ('both_null', 3), ('a_null_only', 4), ('b_null_only', 5)) C(CLS, ORD)
LEFT JOIN (SELECT FLD, CLS, COUNT(*) AS N FROM SSDB_PROD.LR_STRATEGY.tmp5_cmp GROUP BY FLD, CLS) H
    ON F.FLD = H.FLD AND C.CLS = H.CLS;

-- ====================================================================================================
-- V2. Selection under the v2 logic. Questions: how many units and rows survive each step (recomputed with the v2 band
--     minimums, 02's step shape: 1 population, 2 issue transaction, 3 details, 4 product, 5 rate match before the reduction
--     to one row per unit, 6 one row per unit with a hold period, 7 OOS date on or before the cut (feed end date minus
--     HORIZON_DAYS))? Step 7's row_count should equal the v2 table's row_count.
--     Then the units of step 4 (in the population) by the first predicate of the rate join that fails, in build order
--     (the best of a unit's attempts, as in 03's section E): no_rate_rows_for_plan, no_date_window, deposit_below_minimum
--     (a deposit, but below every band minimum in the window), deposit_missing (a window, no deposit), linked = all hold.
--     Under the v2 minimums (unit_count_v2_minimums) and, for comparison, the first build's (unit_count_v1_minimums).
-- ====================================================================================================
CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp5_out_v2 AS
SELECT 'V2_SELECTION' AS SECTION, L.ITEM, CAST(NULL AS VARCHAR) AS COLUMN_NAME, 'unit_count' AS METRIC, COALESCE(H.U, 0)::VARCHAR AS VALUE, L.STEP_NO * 10 AS SORT_KEY
FROM (VALUES
    (1, '1_population'), (2, '2_issue_txn'), (3, '3_details'), (4, '4_product'), (5, '5_rate_match'),
    (6, '6_hold_period'), (7, '7_oos_cut')
) L(STEP_NO, ITEM)
LEFT JOIN (SELECT STEP_NO, COUNT(DISTINCT KEY_ID) AS U, COUNT(*) AS R FROM SSDB_PROD.LR_STRATEGY.tmp5_steps GROUP BY STEP_NO) H ON L.STEP_NO = H.STEP_NO
UNION ALL
SELECT 'V2_SELECTION', L.ITEM, CAST(NULL AS VARCHAR), 'row_count', COALESCE(H.R, 0)::VARCHAR, L.STEP_NO * 10 + 1
FROM (VALUES
    (1, '1_population'), (2, '2_issue_txn'), (3, '3_details'), (4, '4_product'), (5, '5_rate_match'),
    (6, '6_hold_period'), (7, '7_oos_cut')
) L(STEP_NO, ITEM)
LEFT JOIN (SELECT STEP_NO, COUNT(DISTINCT KEY_ID) AS U, COUNT(*) AS R FROM SSDB_PROD.LR_STRATEGY.tmp5_steps GROUP BY STEP_NO) H ON L.STEP_NO = H.STEP_NO
UNION ALL
SELECT 'V2_SELECTION', 'v2_table', CAST(NULL AS VARCHAR), 'row_count', COUNT(*)::VARCHAR, 100
FROM SSDB_PROD.LR_STRATEGY.nl_scratch_v2
UNION ALL
SELECT 'V2_SELECTION', 'v2_table', 'POLICY_NUM', 'distinct_count', COUNT(DISTINCT POLICY_NUM)::VARCHAR, 101
FROM SSDB_PROD.LR_STRATEGY.nl_scratch_v2
UNION ALL
SELECT 'V2_SELECTION', 'base_units', CAST(NULL AS VARCHAR), 'unit_count_v2_minimums', COUNT(*)::VARCHAR, 200
FROM SSDB_PROD.LR_STRATEGY.tmp5_lvl
UNION ALL
SELECT 'V2_SELECTION', 'base_units', CAST(NULL AS VARCHAR), 'unit_count_v1_minimums', COUNT(*)::VARCHAR, 201
FROM SSDB_PROD.LR_STRATEGY.tmp5_lvl
UNION ALL
SELECT 'V2_SELECTION', L.ITEM, CAST(NULL AS VARCHAR), 'unit_count_v2_minimums', COALESCE(H.N, 0)::VARCHAR, L.SORT_KEY
FROM (VALUES ('linked', 4, 210), ('no_rate_rows_for_plan', 0, 220), ('no_date_window', 1, 230), ('deposit_below_minimum', 3, 240), ('deposit_missing', 2, 250)) L(ITEM, LVL, SORT_KEY)
LEFT JOIN (SELECT LVL_V2 AS LVL, COUNT(*) AS N FROM SSDB_PROD.LR_STRATEGY.tmp5_lvl GROUP BY LVL_V2) H ON L.LVL = H.LVL
UNION ALL
SELECT 'V2_SELECTION', L.ITEM, CAST(NULL AS VARCHAR), 'unit_count_v1_minimums', COALESCE(H.N, 0)::VARCHAR, L.SORT_KEY + 1
FROM (VALUES ('linked', 4, 210), ('no_rate_rows_for_plan', 0, 220), ('no_date_window', 1, 230), ('deposit_below_minimum', 3, 240), ('deposit_missing', 2, 250)) L(ITEM, LVL, SORT_KEY)
LEFT JOIN (SELECT LVL_V1 AS LVL, COUNT(*) AS N FROM SSDB_PROD.LR_STRATEGY.tmp5_lvl GROUP BY LVL_V1) H ON L.LVL = H.LVL;

-- ====================================================================================================
-- V3. Units that still fail on the deposit. Population: the units of V2 whose first failing predicate under the v2 minimums
--     is deposit_below_minimum. Questions: (1) issue deposit in buckets (lt_0, eq_0, 0_2k = above 0 and below 2,000,
--     2k_10k, 10k_25k, 25k_50k, 50k_100k, 100k_plus; the lower bound is inclusive). (2) Which band codes exist among the
--     initial rate rows of the unit's company and plan whose window holds the rate date (any deposit): band_codes_in_window
--     = has_U (a U row exists), else has_other (a code other than E, O, U), else only_O_E; band_codes_signature = the
--     letters of the codes present (E, O, U; x = any other code). (3) Do the transactions of ANY function dated from the
--     issue date to the issue date plus HORIZON_DAYS (both ends included) add up to more than the issue deposit?
--     total_90_day = the sum of DSHIR_PRN_DEPOSIT over those rows (null = no row with a deposit, or the issue date does
--     not parse); deposit_vs_total_90_day: equal (within 0.005), total_greater, total_smaller, total_null; the total in the
--     same buckets; lowest_band_minimum = the lowest v2 band minimum among the rows of (2); total_90_day_vs_lowest_band_minimum:
--     clears (total at or above it), below, total_null. linked_baseline_* = the same comparison for the units whose rate
--     join holds under the v2 minimums. Counts only.
-- ====================================================================================================
CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp5_fail AS
SELECT
    O.KEY_ID
    , MAX(O.DEPOSIT) AS DEPOSIT
    , MAX(CASE WHEN R.DSPER_PROJ_CODE = 'E' THEN 1 ELSE 0 END) AS H_E
    , MAX(CASE WHEN R.DSPER_PROJ_CODE = 'O' THEN 1 ELSE 0 END) AS H_O
    , MAX(CASE WHEN R.DSPER_PROJ_CODE = 'U' THEN 1 ELSE 0 END) AS H_U
    , MAX(CASE WHEN R.DSPER_PROJ_CODE <> 'E' AND R.DSPER_PROJ_CODE <> 'O' AND R.DSPER_PROJ_CODE <> 'U' THEN 1 ELSE 0 END) AS H_X
    , MIN(R.MIN_V2) AS LOW_MIN
FROM SSDB_PROD.LR_STRATEGY.tmp5_oa4 O
JOIN SSDB_PROD.LR_STRATEGY.tmp5_lvl L
    ON O.KEY_ID = L.KEY_ID AND L.LVL_V2 = 3
JOIN SSDB_PROD.LR_STRATEGY.tmp5_ri R
    ON O.COMPANY = R.DSPER_REC_COMPANY
        AND O.PLAN_CODE = R.DSPER_REC_CODE
        AND R.DSPER_PROJ_EFF_DATE IS NOT NULL
        AND O.RATE_DATE BETWEEN R.DSPER_PROJ_EFF_DATE AND R.DSPER_PROJ_END_DATE
GROUP BY O.KEY_ID;

-- The 90-day total per unit (failing and linked units): every transaction row of the key, any function.
CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp5_tot AS
SELECT I.DSHIR_REC_POL_NUMB AS KEY_ID, SUM(T.DSHIR_PRN_DEPOSIT) AS TOT90
FROM SSDB_PROD.LR_STRATEGY.tmp5_iss I
JOIN SSDB_PROD.LR_STRATEGY.tmp5_lvl L
    ON I.DSHIR_REC_POL_NUMB = L.KEY_ID AND L.LVL_V2 >= 3
CROSS JOIN SSDB_PROD.LR_STRATEGY.tmp5_param P
JOIN IR_PROD.OASYS.DATASHIR T
    ON T.DSHIR_REC_POL_NUMB = I.DSHIR_REC_POL_NUMB
        AND TRY_TO_DATE(T.DSHIR_EFFECTIVE_DATE::VARCHAR, 'YYYYMMDD') BETWEEN I.DSHIR_EFFECTIVE_DATE AND DATEADD('day', P.HORIZON_DAYS, I.DSHIR_EFFECTIVE_DATE)
GROUP BY I.DSHIR_REC_POL_NUMB;

CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp5_grp AS
SELECT F.KEY_ID, 'failing' AS GRP, F.DEPOSIT, T.TOT90, F.LOW_MIN, F.H_E, F.H_O, F.H_U, F.H_X
FROM SSDB_PROD.LR_STRATEGY.tmp5_fail F
LEFT JOIN SSDB_PROD.LR_STRATEGY.tmp5_tot T ON F.KEY_ID = T.KEY_ID
UNION ALL
SELECT
    O.KEY_ID, 'linked', MAX(O.DEPOSIT), MAX(T.TOT90), CAST(NULL AS INTEGER), CAST(NULL AS INTEGER), CAST(NULL AS INTEGER), CAST(NULL AS INTEGER), CAST(NULL AS INTEGER)
FROM SSDB_PROD.LR_STRATEGY.tmp5_oa4 O
JOIN SSDB_PROD.LR_STRATEGY.tmp5_lvl L
    ON O.KEY_ID = L.KEY_ID AND L.LVL_V2 = 4
LEFT JOIN SSDB_PROD.LR_STRATEGY.tmp5_tot T ON O.KEY_ID = T.KEY_ID
GROUP BY O.KEY_ID;

CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp5_grpb AS
SELECT
    G.*
    , CASE
        WHEN G.TOT90 IS NULL THEN 'total_null'
        WHEN ABS(G.TOT90 - G.DEPOSIT) < 0.005 THEN 'equal'
        WHEN G.TOT90 > G.DEPOSIT THEN 'total_greater'
        ELSE 'total_smaller'
    END AS CMP
    , CASE
        WHEN G.DEPOSIT IS NULL THEN 'null'
        WHEN G.DEPOSIT < 0 THEN 'lt_0'
        WHEN G.DEPOSIT = 0 THEN 'eq_0'
        WHEN G.DEPOSIT < 2000 THEN '0_2k'
        WHEN G.DEPOSIT < 10000 THEN '2k_10k'
        WHEN G.DEPOSIT < 25000 THEN '10k_25k'
        WHEN G.DEPOSIT < 50000 THEN '25k_50k'
        WHEN G.DEPOSIT < 100000 THEN '50k_100k'
        ELSE '100k_plus'
    END AS DBKT
    , CASE
        WHEN G.TOT90 IS NULL THEN 'null'
        WHEN G.TOT90 < 0 THEN 'lt_0'
        WHEN G.TOT90 = 0 THEN 'eq_0'
        WHEN G.TOT90 < 2000 THEN '0_2k'
        WHEN G.TOT90 < 10000 THEN '2k_10k'
        WHEN G.TOT90 < 25000 THEN '10k_25k'
        WHEN G.TOT90 < 50000 THEN '25k_50k'
        WHEN G.TOT90 < 100000 THEN '50k_100k'
        ELSE '100k_plus'
    END AS TBKT
    , CASE
        WHEN G.TOT90 IS NULL THEN 'total_null'
        WHEN G.TOT90 >= G.LOW_MIN THEN 'clears'
        ELSE 'below'
    END AS CLR
    , CASE WHEN G.H_U = 1 THEN 'has_U' WHEN G.H_X = 1 THEN 'has_other' ELSE 'only_O_E' END AS CLS
    , (CASE WHEN G.H_E = 1 THEN 'E' ELSE '' END) || (CASE WHEN G.H_O = 1 THEN 'O' ELSE '' END) || (CASE WHEN G.H_U = 1 THEN 'U' ELSE '' END) || (CASE WHEN G.H_X = 1 THEN 'x' ELSE '' END) AS SIG
FROM SSDB_PROD.LR_STRATEGY.tmp5_grp G;

CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp5_out_v3 AS
SELECT 'V3_FAILING_DEPOSIT' AS SECTION, 'failing_units' AS ITEM, CAST(NULL AS VARCHAR) AS COLUMN_NAME, 'unit_count' AS METRIC, COUNT(*)::VARCHAR AS VALUE, 10 AS SORT_KEY
FROM SSDB_PROD.LR_STRATEGY.tmp5_grpb WHERE GRP = 'failing'
UNION ALL
SELECT 'V3_FAILING_DEPOSIT', 'issue_deposit', 'DSHIR_PRN_DEPOSIT', 'unit_count_' || L.LBL, COALESCE(H.N, 0)::VARCHAR, 100 + L.ORD
FROM (VALUES ('lt_0', 1), ('eq_0', 2), ('0_2k', 3), ('2k_10k', 4), ('10k_25k', 5), ('25k_50k', 6), ('50k_100k', 7), ('100k_plus', 8), ('null', 9)) L(LBL, ORD)
LEFT JOIN (SELECT DBKT, COUNT(*) AS N FROM SSDB_PROD.LR_STRATEGY.tmp5_grpb WHERE GRP = 'failing' GROUP BY DBKT) H ON L.LBL = H.DBKT
UNION ALL
SELECT 'V3_FAILING_DEPOSIT', 'total_90_day', 'DSHIR_PRN_DEPOSIT', 'unit_count_' || L.LBL, COALESCE(H.N, 0)::VARCHAR, 200 + L.ORD
FROM (VALUES ('lt_0', 1), ('eq_0', 2), ('0_2k', 3), ('2k_10k', 4), ('10k_25k', 5), ('25k_50k', 6), ('50k_100k', 7), ('100k_plus', 8), ('null', 9)) L(LBL, ORD)
LEFT JOIN (SELECT TBKT, COUNT(*) AS N FROM SSDB_PROD.LR_STRATEGY.tmp5_grpb WHERE GRP = 'failing' GROUP BY TBKT) H ON L.LBL = H.TBKT
UNION ALL
SELECT 'V3_FAILING_DEPOSIT', 'deposit_vs_total_90_day', 'DSHIR_PRN_DEPOSIT', 'unit_count_' || L.LBL, COALESCE(H.N, 0)::VARCHAR, 300 + L.ORD
FROM (VALUES ('equal', 1), ('total_greater', 2), ('total_smaller', 3), ('total_null', 4)) L(LBL, ORD)
LEFT JOIN (SELECT CMP, COUNT(*) AS N FROM SSDB_PROD.LR_STRATEGY.tmp5_grpb WHERE GRP = 'failing' GROUP BY CMP) H ON L.LBL = H.CMP
UNION ALL
SELECT 'V3_FAILING_DEPOSIT', 'total_90_day_vs_lowest_band_minimum', 'DSPER_PROJ_CODE', 'unit_count_' || L.LBL, COALESCE(H.N, 0)::VARCHAR, 400 + L.ORD
FROM (VALUES ('clears', 1), ('below', 2), ('total_null', 3)) L(LBL, ORD)
LEFT JOIN (SELECT CLR, COUNT(*) AS N FROM SSDB_PROD.LR_STRATEGY.tmp5_grpb WHERE GRP = 'failing' GROUP BY CLR) H ON L.LBL = H.CLR
UNION ALL
SELECT 'V3_FAILING_DEPOSIT', 'lowest_band_minimum', 'DSPER_PROJ_CODE', 'unit_count_' || CAST(LOW_MIN AS VARCHAR), COUNT(*)::VARCHAR, 500 + ROW_NUMBER() OVER (ORDER BY LOW_MIN)
FROM SSDB_PROD.LR_STRATEGY.tmp5_grpb WHERE GRP = 'failing'
GROUP BY LOW_MIN
UNION ALL
SELECT 'V3_FAILING_DEPOSIT', 'band_codes_in_window', 'DSPER_PROJ_CODE', 'unit_count_' || L.LBL, COALESCE(H.N, 0)::VARCHAR, 600 + L.ORD
FROM (VALUES ('only_O_E', 1), ('has_U', 2), ('has_other', 3)) L(LBL, ORD)
LEFT JOIN (SELECT CLS, COUNT(*) AS N FROM SSDB_PROD.LR_STRATEGY.tmp5_grpb WHERE GRP = 'failing' GROUP BY CLS) H ON L.LBL = H.CLS
UNION ALL
SELECT 'V3_FAILING_DEPOSIT', 'band_codes_signature', 'DSPER_PROJ_CODE', 'unit_count_' || CASE WHEN SIG = '' THEN 'none' ELSE SIG END, COUNT(*)::VARCHAR, 700 + ROW_NUMBER() OVER (ORDER BY SIG)
FROM SSDB_PROD.LR_STRATEGY.tmp5_grpb WHERE GRP = 'failing'
GROUP BY SIG
UNION ALL
SELECT 'V3_FAILING_DEPOSIT', 'linked_baseline_units', CAST(NULL AS VARCHAR), 'unit_count', COUNT(*)::VARCHAR, 800
FROM SSDB_PROD.LR_STRATEGY.tmp5_grpb WHERE GRP = 'linked'
UNION ALL
SELECT 'V3_FAILING_DEPOSIT', 'linked_baseline_deposit_vs_total_90_day', 'DSHIR_PRN_DEPOSIT', 'unit_count_' || L.LBL, COALESCE(H.N, 0)::VARCHAR, 810 + L.ORD
FROM (VALUES ('equal', 1), ('total_greater', 2), ('total_smaller', 3), ('total_null', 4)) L(LBL, ORD)
LEFT JOIN (SELECT CMP, COUNT(*) AS N FROM SSDB_PROD.LR_STRATEGY.tmp5_grpb WHERE GRP = 'linked' GROUP BY CMP) H ON L.LBL = H.CMP;

-- ====================================================================================================
-- V4. The v2 fields, over the rows of the v2 table. Questions: how many rows have no chain row holding the OOS date
--     (RENEWAL_NO_OOS_ROW_FLAG 1 / 0 / null); which chain row is used (RENEWAL_HOP_USED 1 to 10, null = none holds the
--     date); does the first-hop rate equal the chosen renewal rate (equal / different / both_null / a_null_only /
--     b_null_only, a = first hop, b = chosen; tolerance 0.0001); IN_FORCE_AT_OOS (1 / 0 / null); the transaction feed date
--     (distinct count, min, max: one value expected); the table-wide OOS date min / max (only with MIN_N or more rows);
--     the cross-tab of the first termination on or after the OOS date: transaction code | distribution code, rows per
--     pair ((null) = no such termination or a null code), the 200 largest pairs, the rest as 'other'.
-- ====================================================================================================
CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp5_pairs AS
SELECT
    COALESCE(CAST(FIRST_TERMINATION_ON_OR_AFTER_OOS_TRAN_CODE AS VARCHAR), '(null)') AS TRAN_V
    , COALESCE(CAST(FIRST_TERMINATION_ON_OR_AFTER_OOS_DIST_CODE AS VARCHAR), '(null)') AS DIST_V
    , COUNT(*) AS N
FROM SSDB_PROD.LR_STRATEGY.nl_scratch_v2
GROUP BY
    COALESCE(CAST(FIRST_TERMINATION_ON_OR_AFTER_OOS_TRAN_CODE AS VARCHAR), '(null)')
    , COALESCE(CAST(FIRST_TERMINATION_ON_OR_AFTER_OOS_DIST_CODE AS VARCHAR), '(null)');

CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp5_pairs_r AS
SELECT
    CASE WHEN RK <= 200 THEN TRAN_V || '|' || DIST_V ELSE 'other' END AS LBL
    , LEAST(RK, 201) AS RKL
    , SUM(N) AS N
FROM (SELECT TRAN_V, DIST_V, N, ROW_NUMBER() OVER (ORDER BY N DESC, TRAN_V, DIST_V) AS RK FROM SSDB_PROD.LR_STRATEGY.tmp5_pairs)
GROUP BY CASE WHEN RK <= 200 THEN TRAN_V || '|' || DIST_V ELSE 'other' END, LEAST(RK, 201);

CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp5_f AS
SELECT
    COALESCE(CAST(RENEWAL_NO_OOS_ROW_FLAG AS VARCHAR), 'null') AS FLAG_V
    , COALESCE(CAST(RENEWAL_HOP_USED AS VARCHAR), 'null') AS HOP_V
    , COALESCE(CAST(IN_FORCE_AT_OOS AS VARCHAR), 'null') AS INF_V
    , CASE
        WHEN POLICY_RENEWAL_CREDITING_RATE_FIRST_HOP IS NULL AND POLICY_RENEWAL_CREDITING_RATE IS NULL THEN 'both_null'
        WHEN POLICY_RENEWAL_CREDITING_RATE_FIRST_HOP IS NULL THEN 'a_null_only'
        WHEN POLICY_RENEWAL_CREDITING_RATE IS NULL THEN 'b_null_only'
        WHEN ABS(POLICY_RENEWAL_CREDITING_RATE_FIRST_HOP - POLICY_RENEWAL_CREDITING_RATE) < 0.0001 THEN 'equal'
        ELSE 'different'
    END AS RATE_V
FROM SSDB_PROD.LR_STRATEGY.nl_scratch_v2;

CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp5_out_v4 AS
SELECT 'V4_V2_FIELDS' AS SECTION, 'master_v2' AS ITEM, 'RENEWAL_NO_OOS_ROW_FLAG' AS COLUMN_NAME, 'row_count_' || L.LBL AS METRIC, COALESCE(H.N, 0)::VARCHAR AS VALUE, 100 + L.ORD AS SORT_KEY
FROM (VALUES ('1', 1), ('0', 2), ('null', 3)) L(LBL, ORD)
LEFT JOIN (SELECT FLAG_V, COUNT(*) AS N FROM SSDB_PROD.LR_STRATEGY.tmp5_f GROUP BY FLAG_V) H ON L.LBL = H.FLAG_V
UNION ALL
SELECT 'V4_V2_FIELDS', 'master_v2', 'RENEWAL_HOP_USED', 'row_count_' || L.LBL, COALESCE(H.N, 0)::VARCHAR, 200 + L.ORD
FROM (VALUES ('1', 1), ('2', 2), ('3', 3), ('4', 4), ('5', 5), ('6', 6), ('7', 7), ('8', 8), ('9', 9), ('10', 10), ('null', 11)) L(LBL, ORD)
LEFT JOIN (SELECT HOP_V, COUNT(*) AS N FROM SSDB_PROD.LR_STRATEGY.tmp5_f GROUP BY HOP_V) H ON L.LBL = H.HOP_V
UNION ALL
SELECT 'V4_V2_FIELDS', 'master_v2', 'POLICY_RENEWAL_CREDITING_RATE_FIRST_HOP|POLICY_RENEWAL_CREDITING_RATE', 'row_count_' || L.LBL, COALESCE(H.N, 0)::VARCHAR, 300 + L.ORD
FROM (VALUES ('equal', 1), ('different', 2), ('both_null', 3), ('a_null_only', 4), ('b_null_only', 5)) L(LBL, ORD)
LEFT JOIN (SELECT RATE_V, COUNT(*) AS N FROM SSDB_PROD.LR_STRATEGY.tmp5_f GROUP BY RATE_V) H ON L.LBL = H.RATE_V
UNION ALL
SELECT 'V4_V2_FIELDS', 'master_v2', 'IN_FORCE_AT_OOS', 'row_count_' || L.LBL, COALESCE(H.N, 0)::VARCHAR, 400 + L.ORD
FROM (VALUES ('1', 1), ('0', 2), ('null', 3)) L(LBL, ORD)
LEFT JOIN (SELECT INF_V, COUNT(*) AS N FROM SSDB_PROD.LR_STRATEGY.tmp5_f GROUP BY INF_V) H ON L.LBL = H.INF_V
UNION ALL
SELECT 'V4_V2_FIELDS', 'master_v2', 'TRANSACTION_FEED_DATE', 'distinct_count', COUNT(DISTINCT TRANSACTION_FEED_DATE)::VARCHAR, 500
FROM SSDB_PROD.LR_STRATEGY.nl_scratch_v2
UNION ALL
SELECT 'V4_V2_FIELDS', 'master_v2', 'TRANSACTION_FEED_DATE', 'min_date', MIN(TRANSACTION_FEED_DATE)::VARCHAR, 501
FROM SSDB_PROD.LR_STRATEGY.nl_scratch_v2
UNION ALL
SELECT 'V4_V2_FIELDS', 'master_v2', 'TRANSACTION_FEED_DATE', 'max_date', MAX(TRANSACTION_FEED_DATE)::VARCHAR, 502
FROM SSDB_PROD.LR_STRATEGY.nl_scratch_v2
UNION ALL
SELECT 'V4_V2_FIELDS', 'master_v2', 'POLICY_OUT_OF_SURRENDER_DATE', 'min_date', D0::VARCHAR, 510
FROM (SELECT COUNT(*) AS N, MIN(POLICY_OUT_OF_SURRENDER_DATE) AS D0, MAX(POLICY_OUT_OF_SURRENDER_DATE) AS D1 FROM SSDB_PROD.LR_STRATEGY.nl_scratch_v2)
WHERE N >= (SELECT MIN_N FROM SSDB_PROD.LR_STRATEGY.tmp5_param)
UNION ALL
SELECT 'V4_V2_FIELDS', 'master_v2', 'POLICY_OUT_OF_SURRENDER_DATE', 'max_date', D1::VARCHAR, 511
FROM (SELECT COUNT(*) AS N, MIN(POLICY_OUT_OF_SURRENDER_DATE) AS D0, MAX(POLICY_OUT_OF_SURRENDER_DATE) AS D1 FROM SSDB_PROD.LR_STRATEGY.nl_scratch_v2)
WHERE N >= (SELECT MIN_N FROM SSDB_PROD.LR_STRATEGY.tmp5_param)
UNION ALL
SELECT 'V4_V2_FIELDS', LBL, 'FIRST_TERMINATION_ON_OR_AFTER_OOS_TRAN_CODE|FIRST_TERMINATION_ON_OR_AFTER_OOS_DIST_CODE', 'row_count', N::VARCHAR, 1000 + RKL
FROM SSDB_PROD.LR_STRATEGY.tmp5_pairs_r;

-- ====================================================================================================
-- V5. Termination-row rate against the chosen renewal rate. Population: v2 rows with a termination on or after the OOS
--     date. The row is picked again from the transaction table with the build's rule (earliest date on or after the OOS
--     date, then lowest item, transaction code, distribution code, balance after, rate); pick_matches_table counts
--     whether its date equals the table's (date_equal / date_differs / no_termination_both). Then the row's rate x100
--     against the chosen renewal rate (tolerance 0.0001): equal, other, null (either rate missing), by days from the OOS
--     date to the row's date: 0_30, 31_90, 91_180, 181_365, 366_plus, and all. Metric rows_<class>.
-- ====================================================================================================
CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp5_t AS
SELECT
    M.KEY_ID
    , M.OOS_DATE
    , M.REN_RATE
    , M.T_DATE AS TABLE_T_DATE
    , T.T_DATE
    , T.T_RATE
FROM (
    SELECT POLICY_NUM AS KEY_ID, POLICY_OUT_OF_SURRENDER_DATE AS OOS_DATE, POLICY_RENEWAL_CREDITING_RATE AS REN_RATE, FIRST_TERMINATION_ON_OR_AFTER_OOS_DATE AS T_DATE
    FROM SSDB_PROD.LR_STRATEGY.nl_scratch_v2
) M
LEFT JOIN (
    SELECT
        DSHIR_REC_POL_NUMB AS KEY_ID
        , TRY_TO_DATE(DSHIR_EFFECTIVE_DATE::VARCHAR, 'YYYYMMDD') AS T_DATE
        , DSHIR_REC_ITEM AS ITEM
        , DSHIR_TRAN_CODE AS TRAN_CD
        , DSHIR_DISTRIBUTION_CODE AS DIST_CD
        , DSHIR_ACCUM_VAL_AFT AS VAL_AFT
        , DSHIR_INT_RATE AS T_RATE
    FROM IR_PROD.OASYS.DATASHIR
    WHERE DSHIR_FUNCTION = 'TRM'
) T
    ON M.KEY_ID = T.KEY_ID AND T.T_DATE >= M.OOS_DATE
QUALIFY ROW_NUMBER() OVER (
    PARTITION BY M.KEY_ID
    ORDER BY T.T_DATE ASC NULLS LAST, T.ITEM ASC NULLS LAST, T.TRAN_CD ASC NULLS LAST, T.DIST_CD ASC NULLS LAST, T.VAL_AFT ASC NULLS LAST, T.T_RATE ASC NULLS LAST
) = 1;

CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp5_tb AS
SELECT
    KEY_ID
    , CASE
        WHEN DATEDIFF('day', OOS_DATE, T_DATE) <= 30 THEN '0_30'
        WHEN DATEDIFF('day', OOS_DATE, T_DATE) <= 90 THEN '31_90'
        WHEN DATEDIFF('day', OOS_DATE, T_DATE) <= 180 THEN '91_180'
        WHEN DATEDIFF('day', OOS_DATE, T_DATE) <= 365 THEN '181_365'
        ELSE '366_plus'
    END AS BKT
    , CASE
        WHEN T_RATE IS NULL OR REN_RATE IS NULL THEN 'null'
        WHEN ABS(T_RATE * 100 - REN_RATE) < 0.0001 THEN 'equal'
        ELSE 'other'
    END AS CLS
FROM SSDB_PROD.LR_STRATEGY.tmp5_t
WHERE T_DATE IS NOT NULL;

CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp5_out_v5 AS
SELECT 'V5_TERMINATION_RATE' AS SECTION, 'termination_pick' AS ITEM, 'FIRST_TERMINATION_ON_OR_AFTER_OOS_DATE' AS COLUMN_NAME, 'row_count_' || L.LBL AS METRIC, COALESCE(H.N, 0)::VARCHAR AS VALUE, 10 + L.ORD AS SORT_KEY
FROM (VALUES ('date_equal', 1), ('date_differs', 2), ('no_termination_both', 3)) L(LBL, ORD)
LEFT JOIN (
    SELECT
        CASE
            WHEN T_DATE IS NULL AND TABLE_T_DATE IS NULL THEN 'no_termination_both'
            WHEN T_DATE = TABLE_T_DATE THEN 'date_equal'
            ELSE 'date_differs'
        END AS LBL
        , COUNT(*) AS N
    FROM SSDB_PROD.LR_STRATEGY.tmp5_t
    GROUP BY 1
) H ON L.LBL = H.LBL
UNION ALL
SELECT 'V5_TERMINATION_RATE', B.ITEM, 'DSHIR_INT_RATE*100|POLICY_RENEWAL_CREDITING_RATE', 'rows_' || C.CLS, COALESCE(H.N, 0)::VARCHAR, 100 + B.ORD * 10 + C.ORD
FROM (VALUES ('0_30', 1), ('31_90', 2), ('91_180', 3), ('181_365', 4), ('366_plus', 5)) B(ITEM, ORD)
CROSS JOIN (VALUES ('equal', 1), ('other', 2), ('null', 3)) C(CLS, ORD)
LEFT JOIN (SELECT BKT, CLS, COUNT(*) AS N FROM SSDB_PROD.LR_STRATEGY.tmp5_tb GROUP BY BKT, CLS) H
    ON B.ITEM = H.BKT AND C.CLS = H.CLS
UNION ALL
SELECT 'V5_TERMINATION_RATE', 'all', 'DSHIR_INT_RATE*100|POLICY_RENEWAL_CREDITING_RATE', 'rows_' || C.CLS, COALESCE(H.N, 0)::VARCHAR, 200 + C.ORD
FROM (VALUES ('equal', 1), ('other', 2), ('null', 3)) C(CLS, ORD)
LEFT JOIN (SELECT CLS, COUNT(*) AS N FROM SSDB_PROD.LR_STRATEGY.tmp5_tb GROUP BY CLS) H ON C.CLS = H.CLS;

-- ====================================================================================================
-- RESULT: everything, ordered by section then sort key (the sort key is dropped).
-- ====================================================================================================
SELECT * EXCLUDE (SORT_KEY)
FROM (
    SELECT * FROM SSDB_PROD.LR_STRATEGY.tmp5_out_v1
    UNION ALL SELECT * FROM SSDB_PROD.LR_STRATEGY.tmp5_out_v2
    UNION ALL SELECT * FROM SSDB_PROD.LR_STRATEGY.tmp5_out_v3
    UNION ALL SELECT * FROM SSDB_PROD.LR_STRATEGY.tmp5_out_v4
    UNION ALL SELECT * FROM SSDB_PROD.LR_STRATEGY.tmp5_out_v5
)
ORDER BY SECTION, SORT_KEY, ITEM, COLUMN_NAME, METRIC;
