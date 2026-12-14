-- Master build, v5. Writes a NEW table (SSDB_PROD.LR_STRATEGY.nl_scratch_v5) = every column of SSDB_PROD.LR_STRATEGY.nl_scratch_v4,
-- unchanged and in the same order, plus the columns below. The earlier tables are only read, never touched. One row per unit, the rows of v4.
-- One Run All, one result: SECTION, ITEM, COLUMN_NAME, METRIC, VALUE (all text): counts only (a count of units or plans is an n, no small-cell rule applies).
-- Units: the rate columns are percent points as in v3 and v4.
-- A new-money rate taken from OBSERVED ISSUE RATES instead of the rate table (sql/15_master_v4.sql NEW_MONEY_RATE_AT_OOS).
-- Issue set (tmp17_iss): every issue transaction of IR_PROD.OASYS.DATASHIR built as the ISS step of sql/11_master_v3.sql builds it (same source,
--   same filters, same tie rule, one row per policy), joined to the details (DATASMAR) and the product table (DATASPLR) as v3's OA_BASE joins them.
--   Not as in v3: no cut on the OOS date (sql/11_master_v3.sql WHERE on POLICY_OUT_OF_SURRENDER_DATE), no restriction to v3's units, no join to
--   the rate table (an issue with no qualifying rate row stays): all issues of all plans, any issue date. Carried per issue: company, plan,
--   term (SURRENDER_CHARGE_PERIOD as v3 derives it, null when the schedule has no zero), issue date, rate (DSHIR_INT_RATE * 100, the scale of
--   POLICY_INITIAL_CREDITING_RATE), initial premium (DSHIR_PRN_DEPOSIT, the column v3 carries as POLICY_INITIAL_PREMIUM_AMT), product description
--   (PROD_DESC_SHORT of the policy through the POP join of sql/11_master_v3.sql, same filters; null for a policy outside that population).
--   A policy with several descriptions in that join gets the lowest and is counted (policies_with_several_descs).
--   One row per issue: the details / product joins can return several rows for one issue (a repeated details or product row); the set keeps one per issue
--   after those joins (the lowest company, plan, term, in that order, a null term last, as sql/11_master_v3.sql keeps one row per policy), so the medians
--   and NM2_ISSUE_N count each issue once. The issues that had more than one such row are counted (issues_with_several_metadata_rows).
-- Added columns:
--   NM2_RATE           median issue rate of the unit's own (company, plan) over the issues dated within 30 days either side of
--                      POLICY_OUT_OF_SURRENDER_DATE (level 1); if none, the same pooled over the sister plans (level 2): same company, other plan,
--                      same SURRENDER_CHARGE_PERIOD, same first word of PROD_DESC_SHORT, same MVA flag (PROD_DESC_SHORT contains 'MVA'), as
--                      sql/15_master_v4.sql defines them, taken from the issues' own description; null when none (level 0).
--   NM2_ISSUE_N        number of issues the median is over (0 at level 0)
--   NM2_MATCH_LEVEL    1, 2 or 0, as above
--   NM2_PLAN_CANDIDATES number of sister plans with an issue in the window (null at level 1, 0 at level 0)
--   NM2_BAND_RATE      as NM2_RATE over the issues whose initial premium is in the same band as the unit's OUT_OF_SURRENDER_ACCOUNT_VALUE: own plan,
--                      then the sister plans, else null. Bands by their minimums as v2 / v3 use (0, 100000, 250000); a null or negative value has no band.
--   NM2_BAND_LEVEL     1 = own plan, 2 = sister plans, null = none
--   NG2                POLICY_RENEWAL_CREDITING_RATE - NM2_RATE
--   NG2_BAND           POLICY_RENEWAL_CREDITING_RATE - NM2_BAND_RATE
-- An issue with no rate is not counted. A value is null when a term of its difference is null. The window is DATEADD('day', -30 / 30, OOS date), ends included.
-- Description ambiguity: v3 reads PROD_DESC_SHORT through POLICY_INFO and PRODUCT_INFO joined on the product description code and the plan code
--   (no company), so one plan can carry several descriptions. The units' own description is as v3 has it; a plan that has no unit in v4 has only
--   this join. The result counts the plans of the issue set that have no unit in v4 and (a) have more than one description among their issues
--   or a policy with several, (b) have no description at all (not a level-2 candidate). An issue is a level-2 candidate by its own description.
-- The key column is never returned: only counts of it.

USE ROLE rl_ssdb_prod_life_annuities_analytics_pii_rw;
USE WAREHOUSE wh_ir_prod_xs;
USE DATABASE SSDB_PROD;
USE SCHEMA SSDB_PROD.LR_STRATEGY;

-- ====================================================================================================
-- STEPS (temporary tables): the description per policy, the issue set, the units, the medians.
-- ====================================================================================================

-- PROD_DESC_SHORT per policy, the POP step of sql/11_master_v3.sql (same joins and filters).
CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp17_pd AS
SELECT
    POL.POLICY_NUM
    , MIN(PROD.PROD_DESC_SHORT) AS PD
    , COUNT(DISTINCT PROD.PROD_DESC_SHORT) AS N_PD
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
GROUP BY POL.POLICY_NUM;

-- The issue set: ISS, DET and PROD_DET as in sql/11_master_v3.sql (copied), no rate-table join, no OOS cut.
CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp17_iss AS
WITH
ISS AS (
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
    ) = 1
),
DET AS (
    SELECT
        DSMAR_REC_POL_NUMB
        , DSMAR_REC_COMPANY
        , DSMAR_PLAN
    FROM IR_PROD.OASYS.DATASMAR
),
PROD_DET AS (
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
    FROM IR_PROD.OASYS.DATASPLR
)
SELECT
    ISS.DSHIR_REC_POL_NUMB AS ISS_NUM
    , DET.DSMAR_REC_COMPANY AS CO
    , DET.DSMAR_PLAN AS PLN
    , PROD_DET.SURRENDER_CHARGE_PERIOD AS TERM
    , ISS.DSHIR_EFFECTIVE_DATE AS ISS_DATE
    , ISS.DSHIR_INT_RATE * 100 AS RATE
    , ISS.DSHIR_PRN_DEPOSIT AS PREM
    -- the band minimum of the premium (the minimums of sql/11_master_v3.sql: 0, 100000, 250000); a null or negative premium has none
    , CASE
        WHEN ISS.DSHIR_PRN_DEPOSIT >= 250000 THEN 250000
        WHEN ISS.DSHIR_PRN_DEPOSIT >= 100000 THEN 100000
        WHEN ISS.DSHIR_PRN_DEPOSIT >= 0 THEN 0
    END AS PBAND
    , PD.PD AS PROD_DESC_SHORT
    , PD.N_PD
    , SPLIT_PART(PD.PD, ' ', 1) AS W1
    , CASE WHEN PD.PD LIKE '%MVA%' THEN 1 ELSE 0 END AS MVA
    -- rows this issue had after the metadata joins (counted before the pick below)
    , COUNT(*) OVER (PARTITION BY ISS.DSHIR_REC_POL_NUMB) AS N_META
FROM ISS
JOIN DET
    ON ISS.DSHIR_REC_POL_NUMB = DET.DSMAR_REC_POL_NUMB
JOIN PROD_DET
    ON DET.DSMAR_REC_COMPANY = PROD_DET.DSPLR_REC_COMPANY
    AND DET.DSMAR_PLAN = PROD_DET.DSPLR_REC_PLAN
LEFT JOIN SSDB_PROD.LR_STRATEGY.tmp17_pd PD
    ON ISS.DSHIR_REC_POL_NUMB = PD.POLICY_NUM
-- One row per issue: every carried field is in the order, so the pick is the same whatever the row order.
QUALIFY ROW_NUMBER() OVER (
    PARTITION BY ISS.DSHIR_REC_POL_NUMB
    ORDER BY DET.DSMAR_REC_COMPANY ASC NULLS LAST, DET.DSMAR_PLAN ASC NULLS LAST, PROD_DET.SURRENDER_CHARGE_PERIOD ASC NULLS LAST
) = 1;

-- The units of v4 with what the match needs: the window, the first word and MVA flag of the description, the band of the account value.
CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp17_u AS
SELECT
    V.POLICY_NUM
    , V.ISSUING_COMPANY AS CO
    , V.PLAN_CD AS PLN
    , V.SURRENDER_CHARGE_PERIOD AS TERM
    , SPLIT_PART(V.PROD_DESC_SHORT, ' ', 1) AS W1
    , CASE WHEN V.PROD_DESC_SHORT LIKE '%MVA%' THEN 1 ELSE 0 END AS MVA
    , DATEADD('day', -30, V.POLICY_OUT_OF_SURRENDER_DATE) AS W_FROM
    , DATEADD('day', 30, V.POLICY_OUT_OF_SURRENDER_DATE) AS W_TO
    , CASE
        WHEN V.OUT_OF_SURRENDER_ACCOUNT_VALUE >= 250000 THEN 250000
        WHEN V.OUT_OF_SURRENDER_ACCOUNT_VALUE >= 100000 THEN 100000
        WHEN V.OUT_OF_SURRENDER_ACCOUNT_VALUE >= 0 THEN 0
    END AS UBAND
    , V.POLICY_RENEWAL_CREDITING_RATE AS REN
FROM SSDB_PROD.LR_STRATEGY.nl_scratch_v4 V;

-- Level 1: the unit's own company and plan. R / N over every issue in the window, RB / NB over those in the unit's band.
CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp17_a1 AS
SELECT
    U.POLICY_NUM
    , MEDIAN(I.RATE) AS R
    , COUNT(*) AS N
    , MEDIAN(CASE WHEN I.PBAND = U.UBAND THEN I.RATE END) AS RB
FROM SSDB_PROD.LR_STRATEGY.tmp17_u U
JOIN SSDB_PROD.LR_STRATEGY.tmp17_iss I
    ON U.CO = I.CO
    AND U.PLN = I.PLN
    AND I.RATE IS NOT NULL
    AND I.ISS_DATE BETWEEN U.W_FROM AND U.W_TO
GROUP BY U.POLICY_NUM;

-- Level 2: the sister plans, pooled. NP = number of sister plans with an issue in the window.
CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp17_a2 AS
SELECT
    U.POLICY_NUM
    , MEDIAN(I.RATE) AS R
    , COUNT(*) AS N
    , COUNT(DISTINCT I.PLN) AS NP
    , MEDIAN(CASE WHEN I.PBAND = U.UBAND THEN I.RATE END) AS RB
FROM SSDB_PROD.LR_STRATEGY.tmp17_u U
JOIN SSDB_PROD.LR_STRATEGY.tmp17_iss I
    ON U.CO = I.CO
    AND U.PLN <> I.PLN
    AND U.TERM = I.TERM
    AND U.W1 = I.W1
    AND U.MVA = I.MVA
    AND I.RATE IS NOT NULL
    AND I.ISS_DATE BETWEEN U.W_FROM AND U.W_TO
GROUP BY U.POLICY_NUM;

-- The added columns, one row per unit of v4, in the order they are appended.
CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp17_add AS
SELECT
    U.POLICY_NUM
    , COALESCE(A1.R, A2.R) AS NM2_RATE
    , CASE WHEN A1.POLICY_NUM IS NOT NULL THEN A1.N WHEN A2.POLICY_NUM IS NOT NULL THEN A2.N ELSE 0 END AS NM2_ISSUE_N
    , CASE WHEN A1.POLICY_NUM IS NOT NULL THEN 1 WHEN A2.POLICY_NUM IS NOT NULL THEN 2 ELSE 0 END AS NM2_MATCH_LEVEL
    , CASE WHEN A1.POLICY_NUM IS NOT NULL THEN NULL ELSE COALESCE(A2.NP, 0) END AS NM2_PLAN_CANDIDATES
    , COALESCE(A1.RB, A2.RB) AS NM2_BAND_RATE
    , CASE WHEN A1.RB IS NOT NULL THEN 1 WHEN A2.RB IS NOT NULL THEN 2 END AS NM2_BAND_LEVEL
    , U.REN - COALESCE(A1.R, A2.R) AS NG2
    , U.REN - COALESCE(A1.RB, A2.RB) AS NG2_BAND
FROM SSDB_PROD.LR_STRATEGY.tmp17_u U
LEFT JOIN SSDB_PROD.LR_STRATEGY.tmp17_a1 A1
    ON U.POLICY_NUM = A1.POLICY_NUM
LEFT JOIN SSDB_PROD.LR_STRATEGY.tmp17_a2 A2
    ON U.POLICY_NUM = A2.POLICY_NUM;

-- ====================================================================================================
-- THE TABLE: v4 as it is, then the added columns.
-- ====================================================================================================
CREATE OR REPLACE TABLE SSDB_PROD.LR_STRATEGY.nl_scratch_v5 AS
SELECT
    V.*
    , A.NM2_RATE
    , A.NM2_ISSUE_N
    , A.NM2_MATCH_LEVEL
    , A.NM2_PLAN_CANDIDATES
    , A.NM2_BAND_RATE
    , A.NM2_BAND_LEVEL
    , A.NG2
    , A.NG2_BAND
FROM SSDB_PROD.LR_STRATEGY.nl_scratch_v4 V
LEFT JOIN SSDB_PROD.LR_STRATEGY.tmp17_add A
    ON V.POLICY_NUM = A.POLICY_NUM
ORDER BY V.POLICY_NUM;

-- ====================================================================================================
-- RESULT: counts only: rows (and v4's), distinct keys, units per match level and per band level, plans of the issue set.
-- ====================================================================================================
CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp17_plan AS
SELECT
    I.CO
    , I.PLN
    , COUNT(DISTINCT I.PROD_DESC_SHORT) AS N_DESC
    , MAX(COALESCE(I.N_PD, 0)) AS MAX_N_PD
    , MAX(CASE WHEN VP.CO IS NOT NULL THEN 1 ELSE 0 END) AS HAS_UNIT
FROM SSDB_PROD.LR_STRATEGY.tmp17_iss I
LEFT JOIN (
    SELECT DISTINCT ISSUING_COMPANY AS CO, PLAN_CD AS PLN
    FROM SSDB_PROD.LR_STRATEGY.nl_scratch_v4
) VP
    ON I.CO = VP.CO
    AND I.PLN = VP.PLN
GROUP BY I.CO, I.PLN;

SELECT * FROM (
    SELECT 'V5_TABLE' AS SECTION, 'master_v5' AS ITEM, CAST(NULL AS VARCHAR) AS COLUMN_NAME, 'row_count' AS METRIC, COUNT(*)::VARCHAR AS VALUE
    FROM SSDB_PROD.LR_STRATEGY.nl_scratch_v5
    UNION ALL
    SELECT 'V5_TABLE', 'master_v5', CAST(NULL AS VARCHAR), 'v4_row_count', COUNT(*)::VARCHAR
    FROM SSDB_PROD.LR_STRATEGY.nl_scratch_v4
    UNION ALL
    SELECT 'V5_TABLE', 'master_v5', 'POLICY_NUM', 'distinct_count', COUNT(DISTINCT POLICY_NUM)::VARCHAR
    FROM SSDB_PROD.LR_STRATEGY.nl_scratch_v5
    UNION ALL
    SELECT 'V5_TABLE', 'master_v5', 'NM2_MATCH_LEVEL', 'unit_count_' || COALESCE(NM2_MATCH_LEVEL::VARCHAR, 'null'), COUNT(*)::VARCHAR
    FROM SSDB_PROD.LR_STRATEGY.nl_scratch_v5
    GROUP BY NM2_MATCH_LEVEL
    UNION ALL
    SELECT 'V5_TABLE', 'master_v5', 'NM2_BAND_LEVEL', 'unit_count_' || COALESCE(NM2_BAND_LEVEL::VARCHAR, 'null'), COUNT(*)::VARCHAR
    FROM SSDB_PROD.LR_STRATEGY.nl_scratch_v5
    GROUP BY NM2_BAND_LEVEL
    UNION ALL
    SELECT 'V5_ISSUE_SET', 'issues', CAST(NULL AS VARCHAR), 'issue_count', COUNT(*)::VARCHAR
    FROM SSDB_PROD.LR_STRATEGY.tmp17_iss
    UNION ALL
    SELECT 'V5_ISSUE_SET', 'issues', 'POLICY_NUM', 'issues_with_several_metadata_rows', COUNT(*)::VARCHAR
    FROM SSDB_PROD.LR_STRATEGY.tmp17_iss
    WHERE N_META > 1
    UNION ALL
    SELECT 'V5_ISSUE_SET', 'issues', 'POLICY_NUM', 'policies_with_several_descs', COUNT(*)::VARCHAR
    FROM SSDB_PROD.LR_STRATEGY.tmp17_pd
    WHERE N_PD > 1
    UNION ALL
    SELECT 'V5_ISSUE_SET', 'plans', 'PLAN_CD', 'plan_count', COUNT(*)::VARCHAR
    FROM SSDB_PROD.LR_STRATEGY.tmp17_plan
    UNION ALL
    SELECT 'V5_ISSUE_SET', 'plans', 'PLAN_CD', 'plans_without_v4_unit', COUNT(*)::VARCHAR
    FROM SSDB_PROD.LR_STRATEGY.tmp17_plan
    WHERE HAS_UNIT = 0
    UNION ALL
    SELECT 'V5_ISSUE_SET', 'plans', 'PLAN_CD', 'plans_without_v4_unit_ambiguous_desc', COUNT(*)::VARCHAR
    FROM SSDB_PROD.LR_STRATEGY.tmp17_plan
    WHERE HAS_UNIT = 0 AND (N_DESC > 1 OR MAX_N_PD > 1)
    UNION ALL
    SELECT 'V5_ISSUE_SET', 'plans', 'PLAN_CD', 'plans_without_v4_unit_no_desc', COUNT(*)::VARCHAR
    FROM SSDB_PROD.LR_STRATEGY.tmp17_plan
    WHERE HAS_UNIT = 0 AND N_DESC = 0
) R
ORDER BY R.SECTION, R.ITEM, R.COLUMN_NAME, R.METRIC;
