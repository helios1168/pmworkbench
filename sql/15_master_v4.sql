-- Master build, v4. Writes a NEW table (SSDB_PROD.LR_STRATEGY.nl_scratch_v4) = every column of SSDB_PROD.LR_STRATEGY.nl_scratch_v3,
-- unchanged and in the same order, plus the columns below. The earlier tables are only read, never touched. One row per unit, the rows of v3.
-- One Run All, one result: SECTION, ITEM, COLUMN_NAME, METRIC, VALUE (all text): counts only (a count of units is an n, no small-cell rule applies).
-- Units: the rate columns are percent points as in v3, the Treasury yields are percent: every difference is in percent points.
-- Added columns (all read from v3 columns and from the rate table IR_PROD.OASYS.DATASPER):
--   TSY_AT_TERM_AT_RATE_EFF  Treasury yield of the maturity equal to SURRENDER_CHARGE_PERIOD at POLICY_RATE_EFFECTIVE_DATE: periods 3, 5, 7
--                            and 10 are that maturity, 4 = the middle of 3 and 5, 6 = the middle of 5 and 7, any other period is null
--                            (the rule of sql/11_master_v3.sql TSY_AT_TERM_AT_OOS and of sql/14_rate_gaps.sql TSY_EFF).
--   IG_EFF                   POLICY_INITIAL_CREDITING_RATE - TSY_AT_TERM_AT_RATE_EFF
--   RG                       POLICY_RENEWAL_CREDITING_RATE - TSY_1Y_AT_OOS
--   NEW_MONEY_RATE_AT_OOS    the initial rate of the rate table on POLICY_OUT_OF_SURRENDER_DATE, with OUT_OF_SURRENDER_ACCOUNT_VALUE as the premium.
--   NM_MATCH_LEVEL           1 = a qualifying row of the unit's own company and plan; 2 = none, found in other plans of the same company with the
--                            same SURRENDER_CHARGE_PERIOD, the same first word of PROD_DESC_SHORT and the same MVA flag (PROD_DESC_SHORT contains
--                            'MVA'); 0 = none (rate null). The other plans (level-2 candidates) are the plans of v3's own units:
--                            (ISSUING_COMPANY, PLAN_CD) with their SURRENDER_CHARGE_PERIOD and PROD_DESC_SHORT as the v3 rows carry them.
--   NM_PLAN_CANDIDATES       number of distinct level-2 plans with a qualifying row (null at level 1, 0 at level 0).
--   NM_ROW_NULL_CODE         1 = the chosen new-money row has a NULL code, 0 = a coded row, null = no row.
--   NG                       POLICY_RENEWAL_CREDITING_RATE - NEW_MONEY_RATE_AT_OOS
-- A value is null when a term of its difference is null.
-- Qualifying row (the initial-row rules of sql/11_master_v3.sql, OA_BASE, taken at the OOS date): rate table row of the plan with
-- DSPER_PROJ_EFF_DATE <= OOS date <= DSPER_PROJ_END_DATE (both dates present), MINIMUM_PREMIUM_AMT <= OUT_OF_SURRENDER_ACCOUNT_VALUE (a unit with no
-- account value has no qualifying row), and a code other than 'C' (follow-on rows never; a NULL code is allowed).
-- Row pick at level 1: coded rows before NULL-code rows, then the highest band minimum, the latest start, and the same remaining keys as file 11
-- (end date, item, link, code, consolidation date, band column), then, new here, the higher rate (the rate comes from the row).
-- Row pick at level 2: coded rows before NULL-code rows; the plan whose qualifying row started most recently (the latest start over the plan's
-- rows of that kind), then the lowest plan code; inside that plan the level-1 pick.
-- The rate is DSPER_PROJ_CURRENT / 100 * 100: the arithmetic file 11 applies to the renewal rate (divided in the build, multiplied in the final
-- select), so an equal rate gives NG exactly 0 and the two rates are on one scale.
-- The key column is never returned: only counts of it.

USE ROLE rl_ssdb_prod_life_annuities_analytics_pii_rw;
USE WAREHOUSE wh_ir_prod_xs;
USE DATABASE SSDB_PROD;
USE SCHEMA SSDB_PROD.LR_STRATEGY;

-- ====================================================================================================
-- STEPS (temporary tables): rate rows, the Treasury series, the plans, the new-money row of each unit.
-- ====================================================================================================

-- Rate table rows, as sql/11_master_v3.sql builds them (band minimums included), built again because a fresh session does not have tmp11_rr.
CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp15_rr AS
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
FROM IR_PROD.OASYS.DATASPER;

-- Treasury par yields (percent): the series of sql/11_master_v3.sql (tmp11_tsy), built again. One row per calendar date with the last known
-- value of each maturity on or before the date and the next series date, so a date maps to one row: SERIES_DATE <= date < NEXT_DATE.
CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp15_tsy AS
SELECT
    SERIES_DATE
    , LEAD(SERIES_DATE) OVER (ORDER BY SERIES_DATE) AS NEXT_DATE
    , MAX(Y1) OVER (PARTITION BY G1) AS Y1
    , MAX(Y3) OVER (PARTITION BY G3) AS Y3
    , MAX(Y5) OVER (PARTITION BY G5) AS Y5
    , MAX(Y7) OVER (PARTITION BY G7) AS Y7
    , MAX(Y10) OVER (PARTITION BY G10) AS Y10
FROM (
    SELECT
        SERIES_DATE
        , Y1, Y3, Y5, Y7, Y10
        , COUNT(Y1) OVER (ORDER BY SERIES_DATE ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW) AS G1
        , COUNT(Y3) OVER (ORDER BY SERIES_DATE ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW) AS G3
        , COUNT(Y5) OVER (ORDER BY SERIES_DATE ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW) AS G5
        , COUNT(Y7) OVER (ORDER BY SERIES_DATE ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW) AS G7
        , COUNT(Y10) OVER (ORDER BY SERIES_DATE ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW) AS G10
    FROM (
        SELECT
            TIME_INDEX::DATE AS SERIES_DATE
            , MAX(MATURITY_1Y) AS Y1
            , MAX(MATURITY_3Y) AS Y3
            , MAX(MATURITY_5Y) AS Y5
            , MAX(MATURITY_7Y) AS Y7
            , MAX(MATURITY_10Y) AS Y10
        FROM SSDB_PROD.LR_STRATEGY.TSR_YIELD_CURVE_DAILY
        WHERE TIME_INDEX IS NOT NULL
        GROUP BY TIME_INDEX::DATE
    ) D
) E;

-- The plans of v3's units: (company, plan) with the term, the product description and its first word, and the MVA flag. A plan with no unit
-- in v3 is not here. A plan needs a term and a description to be a level-2 candidate.
CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp15_plan AS
SELECT DISTINCT
    ISSUING_COMPANY AS CO
    , PLAN_CD AS PLN
    , SURRENDER_CHARGE_PERIOD AS TERM
    , SPLIT_PART(PROD_DESC_SHORT, ' ', 1) AS W1
    , CASE WHEN PROD_DESC_SHORT LIKE '%MVA%' THEN 1 ELSE 0 END AS MVA
FROM SSDB_PROD.LR_STRATEGY.nl_scratch_v3
WHERE ISSUING_COMPANY IS NOT NULL
    AND PLAN_CD IS NOT NULL
    AND SURRENDER_CHARGE_PERIOD IS NOT NULL
    AND PROD_DESC_SHORT IS NOT NULL;

-- Level 1: the qualifying row of the unit's own company and plan, one per unit.
CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp15_nm1 AS
SELECT
    V.POLICY_NUM
    , R.DSPER_PROJ_CURRENT / 100 * 100 AS RATE
    , CASE WHEN R.DSPER_PROJ_CODE IS NULL THEN 1 ELSE 0 END AS NULL_CODE
FROM SSDB_PROD.LR_STRATEGY.nl_scratch_v3 V
JOIN SSDB_PROD.LR_STRATEGY.tmp15_rr R
    ON V.ISSUING_COMPANY = R.DSPER_REC_COMPANY
    AND V.PLAN_CD = R.DSPER_REC_CODE
    AND R.DSPER_PROJ_EFF_DATE IS NOT NULL
    AND V.POLICY_OUT_OF_SURRENDER_DATE BETWEEN R.DSPER_PROJ_EFF_DATE AND R.DSPER_PROJ_END_DATE
    AND V.OUT_OF_SURRENDER_ACCOUNT_VALUE >= R.MINIMUM_PREMIUM_AMT
    AND R.DSPER_PROJ_CODE IS DISTINCT FROM 'C'
QUALIFY ROW_NUMBER() OVER (
    PARTITION BY V.POLICY_NUM
    ORDER BY CASE WHEN R.DSPER_PROJ_CODE IS NULL THEN 1 ELSE 0 END ASC
        , R.MINIMUM_PREMIUM_AMT DESC, R.DSPER_PROJ_EFF_DATE DESC, R.DSPER_PROJ_END_DATE DESC NULLS LAST, R.DSPER_REC_ITEM DESC NULLS LAST
        , R.LINK_N DESC NULLS LAST, R.DSPER_PROJ_CODE DESC NULLS LAST, R.DSPER_PROJ_CONSLD_DATE DESC NULLS LAST, R.DSPER_PROJ_PREM_BAND DESC NULLS LAST
        , R.DSPER_PROJ_CURRENT DESC NULLS LAST
) = 1;

-- Level 2 candidates: the qualifying rows of the other plans of the same company that match on term, first word and MVA flag, for the units
-- with no level-1 row. PLAN_EFF = the latest start over the plan's rows of the same kind (coded or NULL code) for the unit.
CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp15_c2 AS
SELECT
    Q.*
    , MAX(Q.EFF_D) OVER (PARTITION BY Q.POLICY_NUM, Q.PLN, Q.NULL_CODE) AS PLAN_EFF
FROM (
    SELECT
        V.POLICY_NUM
        , R.DSPER_REC_CODE AS PLN
        , CASE WHEN R.DSPER_PROJ_CODE IS NULL THEN 1 ELSE 0 END AS NULL_CODE
        , R.DSPER_PROJ_EFF_DATE AS EFF_D
        , R.DSPER_PROJ_END_DATE AS END_D
        , R.DSPER_PROJ_CURRENT / 100 * 100 AS RATE
        , R.DSPER_PROJ_CURRENT AS CUR
        , R.MINIMUM_PREMIUM_AMT AS MIN_AMT
        , R.DSPER_REC_ITEM AS ITEM
        , R.LINK_N
        , R.DSPER_PROJ_CODE AS CD
        , R.DSPER_PROJ_CONSLD_DATE AS CONSLD_D
        , R.DSPER_PROJ_PREM_BAND AS PBAND
    FROM SSDB_PROD.LR_STRATEGY.nl_scratch_v3 V
    LEFT JOIN SSDB_PROD.LR_STRATEGY.tmp15_nm1 N1
        ON V.POLICY_NUM = N1.POLICY_NUM
    JOIN SSDB_PROD.LR_STRATEGY.tmp15_plan P
        ON V.ISSUING_COMPANY = P.CO
        AND V.PLAN_CD <> P.PLN
        AND V.SURRENDER_CHARGE_PERIOD = P.TERM
        AND SPLIT_PART(V.PROD_DESC_SHORT, ' ', 1) = P.W1
        AND (CASE WHEN V.PROD_DESC_SHORT LIKE '%MVA%' THEN 1 ELSE 0 END) = P.MVA
    JOIN SSDB_PROD.LR_STRATEGY.tmp15_rr R
        ON P.CO = R.DSPER_REC_COMPANY
        AND P.PLN = R.DSPER_REC_CODE
        AND R.DSPER_PROJ_EFF_DATE IS NOT NULL
        AND V.POLICY_OUT_OF_SURRENDER_DATE BETWEEN R.DSPER_PROJ_EFF_DATE AND R.DSPER_PROJ_END_DATE
        AND V.OUT_OF_SURRENDER_ACCOUNT_VALUE >= R.MINIMUM_PREMIUM_AMT
        AND R.DSPER_PROJ_CODE IS DISTINCT FROM 'C'
    WHERE N1.POLICY_NUM IS NULL
) Q;

-- Level 2 plan count per unit and the level-2 pick, one row per unit.
CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp15_c2n AS
SELECT POLICY_NUM, COUNT(DISTINCT PLN) AS N_PLANS
FROM SSDB_PROD.LR_STRATEGY.tmp15_c2
GROUP BY POLICY_NUM;

CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp15_nm2 AS
SELECT POLICY_NUM, RATE, NULL_CODE
FROM SSDB_PROD.LR_STRATEGY.tmp15_c2
QUALIFY ROW_NUMBER() OVER (
    PARTITION BY POLICY_NUM
    ORDER BY NULL_CODE ASC, PLAN_EFF DESC, PLN ASC
        , MIN_AMT DESC, EFF_D DESC, END_D DESC NULLS LAST, ITEM DESC NULLS LAST
        , LINK_N DESC NULLS LAST, CD DESC NULLS LAST, CONSLD_D DESC NULLS LAST, PBAND DESC NULLS LAST
        , CUR DESC NULLS LAST
) = 1;

-- The added columns, one row per unit of v3, in the order they are appended.
CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp15_add AS
SELECT
    Z.POLICY_NUM
    , Z.TSY_TERM AS TSY_AT_TERM_AT_RATE_EFF
    , Z.INIT - Z.TSY_TERM AS IG_EFF
    , Z.REN - Z.T1 AS RG
    , Z.NM_RATE AS NEW_MONEY_RATE_AT_OOS
    , Z.LVL AS NM_MATCH_LEVEL
    , Z.NPLANS AS NM_PLAN_CANDIDATES
    , Z.NULLCODE AS NM_ROW_NULL_CODE
    , Z.REN - Z.NM_RATE AS NG
FROM (
    SELECT
        V.POLICY_NUM
        , V.POLICY_INITIAL_CREDITING_RATE AS INIT
        , V.POLICY_RENEWAL_CREDITING_RATE AS REN
        , V.TSY_1Y_AT_OOS AS T1
        , CASE V.SURRENDER_CHARGE_PERIOD
            WHEN 3 THEN TE.Y3
            WHEN 5 THEN TE.Y5
            WHEN 7 THEN TE.Y7
            WHEN 10 THEN TE.Y10
            WHEN 4 THEN (TE.Y3 + TE.Y5) / 2
            WHEN 6 THEN (TE.Y5 + TE.Y7) / 2
        END AS TSY_TERM
        , COALESCE(N1.RATE, N2.RATE) AS NM_RATE
        , CASE WHEN N1.POLICY_NUM IS NOT NULL THEN 1 WHEN N2.POLICY_NUM IS NOT NULL THEN 2 ELSE 0 END AS LVL
        , CASE WHEN N1.POLICY_NUM IS NOT NULL THEN NULL ELSE COALESCE(CN.N_PLANS, 0) END AS NPLANS
        , COALESCE(N1.NULL_CODE, N2.NULL_CODE) AS NULLCODE
    FROM SSDB_PROD.LR_STRATEGY.nl_scratch_v3 V
    LEFT JOIN SSDB_PROD.LR_STRATEGY.tmp15_tsy TE
        ON V.POLICY_RATE_EFFECTIVE_DATE >= TE.SERIES_DATE
        AND (TE.NEXT_DATE IS NULL OR V.POLICY_RATE_EFFECTIVE_DATE < TE.NEXT_DATE)
    LEFT JOIN SSDB_PROD.LR_STRATEGY.tmp15_nm1 N1
        ON V.POLICY_NUM = N1.POLICY_NUM
    LEFT JOIN SSDB_PROD.LR_STRATEGY.tmp15_nm2 N2
        ON V.POLICY_NUM = N2.POLICY_NUM
    LEFT JOIN SSDB_PROD.LR_STRATEGY.tmp15_c2n CN
        ON V.POLICY_NUM = CN.POLICY_NUM
) Z;

-- ====================================================================================================
-- THE TABLE: v3 as it is, then the added columns.
-- ====================================================================================================
CREATE OR REPLACE TABLE SSDB_PROD.LR_STRATEGY.nl_scratch_v4 AS
SELECT
    V.*
    , A.TSY_AT_TERM_AT_RATE_EFF
    , A.IG_EFF
    , A.RG
    , A.NEW_MONEY_RATE_AT_OOS
    , A.NM_MATCH_LEVEL
    , A.NM_PLAN_CANDIDATES
    , A.NM_ROW_NULL_CODE
    , A.NG
FROM SSDB_PROD.LR_STRATEGY.nl_scratch_v3 V
LEFT JOIN SSDB_PROD.LR_STRATEGY.tmp15_add A
    ON V.POLICY_NUM = A.POLICY_NUM
ORDER BY V.POLICY_NUM;

-- ====================================================================================================
-- RESULT: counts of the new table only: rows (and v3's), distinct keys, units per match level.
-- ====================================================================================================
SELECT * FROM (
    SELECT 'V4_TABLE' AS SECTION, 'master_v4' AS ITEM, CAST(NULL AS VARCHAR) AS COLUMN_NAME, 'row_count' AS METRIC, COUNT(*)::VARCHAR AS VALUE
    FROM SSDB_PROD.LR_STRATEGY.nl_scratch_v4
    UNION ALL
    SELECT 'V4_TABLE', 'master_v4', CAST(NULL AS VARCHAR), 'v3_row_count', COUNT(*)::VARCHAR
    FROM SSDB_PROD.LR_STRATEGY.nl_scratch_v3
    UNION ALL
    SELECT 'V4_TABLE', 'master_v4', 'POLICY_NUM', 'distinct_count', COUNT(DISTINCT POLICY_NUM)::VARCHAR
    FROM SSDB_PROD.LR_STRATEGY.nl_scratch_v4
    UNION ALL
    SELECT 'V4_TABLE', 'master_v4', 'NM_MATCH_LEVEL', 'unit_count_' || COALESCE(NM_MATCH_LEVEL::VARCHAR, 'null'), COUNT(*)::VARCHAR
    FROM SSDB_PROD.LR_STRATEGY.nl_scratch_v4
    GROUP BY NM_MATCH_LEVEL
) R
ORDER BY R.SECTION, R.COLUMN_NAME, R.METRIC;
