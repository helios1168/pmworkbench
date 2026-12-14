-- New-money rate on the units of the fourth master table (SSDB_PROD.LR_STRATEGY.nl_scratch_v4, sql/15_master_v4.sql): units in force at OOS
-- (IN_FORCE_AT_OOS = 1) with OOS on or after 2021-01-01 (OOS_BEFORE_2021 = 0), the population of sql/13_eda.sql and sql/14_rate_gaps.sql.
-- Read only: the only objects created are TEMPORARY tables. The USE lines are the ones sql/11_master_v3.sql runs under.
-- One Run All, one result: SECTION, ITEM, COLUMN_NAME, METRIC, VALUE (all text), ordered by section, then by the group's order.
-- The key column is never selected: only counts, ratios, means and quantiles come back. DISCLOSURE RULE: a group with fewer than
-- MIN_N (10, set once below) units returns its count n only; a cohort with fewer than MIN_N units is not listed, only counted in the
-- 'small_cohorts' line. No sum or total of an amount or of a count of outcomes is returned: rates are ratios (decimals, 4 places), and the
-- account-value-weighted rate is a ratio of two sums that are not returned. The min and max lines of N5 are the extremes of a rate
-- difference, listed only for a group with MIN_N or more values. The rule holds inside this result; a total of the same units in another
-- file is not covered by it. N7 counts plans (not units) and is outside the unit rule.
-- Units: percent points (the rate columns of the table and the Treasury yields). NG = POLICY_RENEWAL_CREDITING_RATE - NEW_MONEY_RATE_AT_OOS,
-- RG = POLICY_RENEWAL_CREDITING_RATE - TSY_1Y_AT_OOS, as sql/15_master_v4.sql defines them; a value is null when a term is null.
-- Level-2 candidates of NM_MATCH_LEVEL come from the plans of v3's own units (sql/15_master_v4.sql); N7 tests the other source.
-- Group columns: a bucket label is the lower bound (percent points) of a bucket: '0.25' = from 0.25 up to but not including 0.50
-- (0.25 buckets; N4 uses 0.50 buckets). The values are rounded to 4 places before the bucket is chosen. A two-way ITEM is
-- '<first>|<second>'. The label of an empty value is 'null'.
-- Metrics per group (N1 .. N4, N6, as sql/13_eda.sql): n, lapse_90_count, lapse_90_rate, exchange_90_rate, cash_90_rate, death_90_rate,
-- lapse_90_rate_av_weighted (sum of OUT_OF_SURRENDER_ACCOUNT_VALUE of the units with LAPSE_90 = 1 over the sum for all units of the
-- group; a unit with no account value is in neither sum). N0 metrics: n and share.
-- Sections: N0A_LEVEL .. N0E_NULL_CODE_ROW (coverage: units by NM_MATCH_LEVEL, by level and OOS year, by level and SURRENDER_CHARGE_PERIOD,
-- the NM_PLAN_CANDIDATES values, the NM_ROW_NULL_CODE values; share = n over the population in N0A, N0D, N0E, over the OOS year in N0B and
-- over the term in N0C; a share only for a group with MIN_N or more units); N1_NG; N2_NG_BY_OOS_YEAR; N3_NG_BY_TERM; N4_NG_BY_RG (NG x RG);
-- N5_PCTL (n, min, p10, p25, p50, p75, p90, max of NG, NEW_MONEY_RATE_AT_OOS - TSY_1Y_AT_OOS and RG by OOS year; n counts the units with
-- a value); N6_NG_BY_LEVEL (levels 1 and 2: '<level>|<bucket>'); N7_PLAN_LINKAGE (plan counts, see below); COHORT (as sql/14_rate_gaps.sql,
-- plus ng_mean and new_money_mean, means over the cohort's units that have a value).
-- N7_PLAN_LINKAGE: rate-table plans live in 2021 to 2026 = distinct (company, plan code) of rows with a code other than 'C', both dates
-- present, start on or before 2026-12-31 and end on or after 2021-01-01. Lines: plans_live_codes (distinct plan codes), plans_live_pairs,
-- live_codes_in_product_info (live plan codes that appear as PLAN_CD in LIFE_PROD.LIF_MURKYLAKE.PRODUCT_INFO, compared as text),
-- product_info_codes (distinct PLAN_CD there), product_info_codes_with_several_short_descs (PLAN_CD with more than one distinct
-- PROD_DESC_SHORT), live_pairs_without_unit and live_codes_without_unit (no row of the table with that company and plan code / that plan code).

USE ROLE rl_ssdb_prod_life_annuities_analytics_pii_rw;
USE WAREHOUSE wh_ir_prod_xs;
USE DATABASE SSDB_PROD;
USE SCHEMA SSDB_PROD.LR_STRATEGY;

-- ====================================================================================================
-- PARAMETERS: the disclosure minimum.
-- ====================================================================================================
CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp16_param AS
SELECT 10 AS MIN_N;

-- ====================================================================================================
-- STEPS: one row per unit of the population (no key column), then the lower bound of each bucket (B_*, null when the value is null),
--     its label (LB_*) and its sort value (K_*, null last). NG25 / NG50 = 0.25 / 0.50 buckets of NG; RG50 = 0.50 bucket of RG.
-- ====================================================================================================
CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp16_pop AS
SELECT
    V.LAPSE_90 AS L
    , V.EXCHANGE_90 AS X
    , V.CASH_90 AS C
    , V.DEATH_90 AS D
    , V.OUT_OF_SURRENDER_ACCOUNT_VALUE AS AV
    , V.POLICY_RENEWAL_CREDITING_RATE AS REN
    , V.POLICY_INITIAL_CREDITING_RATE AS INIT
    , V.TSY_1Y_AT_OOS AS T1
    , V.NEW_MONEY_RATE_AT_OOS AS NMR
    , V.NEW_MONEY_RATE_AT_OOS - V.TSY_1Y_AT_OOS AS NMS
    , V.NG AS NG
    , V.RG AS RG
    , V.NM_MATCH_LEVEL AS LVL
    , V.NM_PLAN_CANDIDATES AS NPC
    , V.NM_ROW_NULL_CODE AS NULLC
    , V.SURRENDER_CHARGE_PERIOD AS TERM
    , V.POLICY_OUT_OF_SURRENDER_DATE AS OOS
    , YEAR(V.POLICY_OUT_OF_SURRENDER_DATE) AS OOS_Y
    , V.PROD_DESC_SHORT AS PROD
    , V.CMP_SHORT_NAME AS CMP
    , COALESCE(V.cohort_test, 'null') AS COH
FROM SSDB_PROD.LR_STRATEGY.nl_scratch_v4 V
WHERE V.IN_FORCE_AT_OOS = 1
    AND V.OOS_BEFORE_2021 = 0;

CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp16_base AS
SELECT
    Q.*
    , CASE WHEN Q.B_NG25 IS NULL THEN 'null' ELSE CAST(CAST(Q.B_NG25 AS DECIMAL(10, 2)) AS VARCHAR) END AS LB_NG25
    , CASE WHEN Q.B_NG50 IS NULL THEN 'null' ELSE CAST(CAST(Q.B_NG50 AS DECIMAL(10, 2)) AS VARCHAR) END AS LB_NG50
    , CASE WHEN Q.B_RG50 IS NULL THEN 'null' ELSE CAST(CAST(Q.B_RG50 AS DECIMAL(10, 2)) AS VARCHAR) END AS LB_RG50
    , CAST(COALESCE(Q.B_NG25, 500) AS DOUBLE) AS K_NG25
    , CAST(COALESCE(Q.B_NG50, 500) AS DOUBLE) AS K_NG50
    , CAST(COALESCE(Q.B_RG50, 500) AS DOUBLE) AS K_RG50
FROM (
    SELECT
        P.*
        , FLOOR(ROUND(P.NG, 4) / 0.25) * 0.25 AS B_NG25
        , FLOOR(ROUND(P.NG, 4) / 0.5) * 0.5 AS B_NG50
        , FLOOR(ROUND(P.RG, 4) / 0.5) * 0.5 AS B_RG50
    FROM SSDB_PROD.LR_STRATEGY.tmp16_pop P
) Q;

-- ====================================================================================================
-- N1 .. N4, N6. One row per unit per dimension: the section, the group label (ITEM), the group's order, the source column(s).
--     The order of a two-way group is the first sort value * 100000 + the second (a null bucket sorts last).
-- ====================================================================================================
CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp16_dim AS
SELECT 'N1_NG' AS SECTION
    , LB_NG25 AS ITEM
    , K_NG25 AS SORT_KEY
    , 'POLICY_RENEWAL_CREDITING_RATE-NEW_MONEY_RATE_AT_OOS' AS COLUMN_NAME
    , L, X, C, D, AV
FROM SSDB_PROD.LR_STRATEGY.tmp16_base
UNION ALL
SELECT 'N2_NG_BY_OOS_YEAR'
    , LB_NG25 || '|' || COALESCE(CAST(OOS_Y AS VARCHAR), 'null')
    , K_NG25 * 100000 + COALESCE(OOS_Y, 99999)
    , 'NG|POLICY_OUT_OF_SURRENDER_DATE'
    , L, X, C, D, AV
FROM SSDB_PROD.LR_STRATEGY.tmp16_base
UNION ALL
SELECT 'N3_NG_BY_TERM'
    , LB_NG25 || '|' || COALESCE(CAST(TERM AS VARCHAR), 'null')
    , K_NG25 * 100000 + COALESCE(TERM, 99999)
    , 'NG|SURRENDER_CHARGE_PERIOD'
    , L, X, C, D, AV
FROM SSDB_PROD.LR_STRATEGY.tmp16_base
UNION ALL
SELECT 'N4_NG_BY_RG'
    , LB_NG50 || '|' || LB_RG50
    , K_NG50 * 100000 + K_RG50
    , 'NG|RG'
    , L, X, C, D, AV
FROM SSDB_PROD.LR_STRATEGY.tmp16_base
UNION ALL
SELECT 'N6_NG_BY_LEVEL'
    , CAST(LVL AS VARCHAR) || '|' || LB_NG25
    , CAST(LVL AS DOUBLE) * 100000 + K_NG25
    , 'NM_MATCH_LEVEL|NG'
    , L, X, C, D, AV
FROM SSDB_PROD.LR_STRATEGY.tmp16_base
WHERE LVL IN (1, 2);

CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp16_agg AS
SELECT
    SECTION
    , ITEM
    , COLUMN_NAME
    , MIN(SORT_KEY) AS SORT_KEY
    , COUNT(*) AS N
    , SUM(L) AS NL
    , SUM(X) AS NX
    , SUM(C) AS NC
    , SUM(D) AS ND
    , SUM(CASE WHEN AV IS NOT NULL THEN AV * L END) AS AV_L
    , SUM(AV) AS AV_ALL
FROM SSDB_PROD.LR_STRATEGY.tmp16_dim
GROUP BY SECTION, ITEM, COLUMN_NAME;

-- The result rows of the dimensions: n always; the other metrics only for a group with MIN_N or more units.
CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp16_out_d AS
SELECT
    A.SECTION
    , A.ITEM
    , A.COLUMN_NAME
    , M.METRIC
    , CASE M.METRIC
        WHEN 'n' THEN CAST(A.N AS VARCHAR)
        WHEN 'lapse_90_count' THEN CAST(A.NL AS VARCHAR)
        WHEN 'lapse_90_rate' THEN CAST(CAST(ROUND(A.NL * 1.0 / A.N, 4) AS DECIMAL(10, 4)) AS VARCHAR)
        WHEN 'exchange_90_rate' THEN CAST(CAST(ROUND(A.NX * 1.0 / A.N, 4) AS DECIMAL(10, 4)) AS VARCHAR)
        WHEN 'cash_90_rate' THEN CAST(CAST(ROUND(A.NC * 1.0 / A.N, 4) AS DECIMAL(10, 4)) AS VARCHAR)
        WHEN 'death_90_rate' THEN CAST(CAST(ROUND(A.ND * 1.0 / A.N, 4) AS DECIMAL(10, 4)) AS VARCHAR)
        WHEN 'lapse_90_rate_av_weighted' THEN CAST(CAST(ROUND(A.AV_L * 1.0 / NULLIF(A.AV_ALL, 0), 4) AS DECIMAL(10, 4)) AS VARCHAR)
    END AS VALUE
    , A.SORT_KEY
    , M.ORD AS ORD
FROM SSDB_PROD.LR_STRATEGY.tmp16_agg A
CROSS JOIN SSDB_PROD.LR_STRATEGY.tmp16_param P
CROSS JOIN (VALUES
    ('n', 1), ('lapse_90_count', 2), ('lapse_90_rate', 3), ('exchange_90_rate', 4), ('cash_90_rate', 5), ('death_90_rate', 6)
    , ('lapse_90_rate_av_weighted', 7)
) M(METRIC, ORD)
WHERE M.ORD = 1 OR A.N >= P.MIN_N;

-- ====================================================================================================
-- N0. Coverage. One row per group with its units (N) and the units of the group it is a share of (DEN); n always, share for N >= MIN_N.
-- ====================================================================================================
CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp16_cov AS
SELECT 'N0A_LEVEL' AS SECTION
    , COALESCE(CAST(LVL AS VARCHAR), 'null') AS ITEM
    , 'NM_MATCH_LEVEL' AS COLUMN_NAME
    , CAST(COALESCE(LVL, 99999) AS DOUBLE) AS SORT_KEY
    , COUNT(*) AS N
    , SUM(COUNT(*)) OVER () AS DEN
FROM SSDB_PROD.LR_STRATEGY.tmp16_base
GROUP BY LVL
UNION ALL
SELECT 'N0B_LEVEL_BY_OOS_YEAR'
    , COALESCE(CAST(LVL AS VARCHAR), 'null') || '|' || COALESCE(CAST(OOS_Y AS VARCHAR), 'null')
    , 'NM_MATCH_LEVEL|POLICY_OUT_OF_SURRENDER_DATE'
    , CAST(COALESCE(LVL, 99999) AS DOUBLE) * 100000 + COALESCE(OOS_Y, 99999)
    , COUNT(*)
    , SUM(COUNT(*)) OVER (PARTITION BY OOS_Y)
FROM SSDB_PROD.LR_STRATEGY.tmp16_base
GROUP BY LVL, OOS_Y
UNION ALL
SELECT 'N0C_LEVEL_BY_TERM'
    , COALESCE(CAST(LVL AS VARCHAR), 'null') || '|' || COALESCE(CAST(TERM AS VARCHAR), 'null')
    , 'NM_MATCH_LEVEL|SURRENDER_CHARGE_PERIOD'
    , CAST(COALESCE(LVL, 99999) AS DOUBLE) * 100000 + COALESCE(TERM, 99999)
    , COUNT(*)
    , SUM(COUNT(*)) OVER (PARTITION BY TERM)
FROM SSDB_PROD.LR_STRATEGY.tmp16_base
GROUP BY LVL, TERM
UNION ALL
SELECT 'N0D_PLAN_CANDIDATES'
    , COALESCE(CAST(NPC AS VARCHAR), 'null')
    , 'NM_PLAN_CANDIDATES'
    , CAST(COALESCE(NPC, 99999) AS DOUBLE)
    , COUNT(*)
    , SUM(COUNT(*)) OVER ()
FROM SSDB_PROD.LR_STRATEGY.tmp16_base
GROUP BY NPC
UNION ALL
SELECT 'N0E_NULL_CODE_ROW'
    , COALESCE(CAST(NULLC AS VARCHAR), 'null')
    , 'NM_ROW_NULL_CODE'
    , CAST(COALESCE(NULLC, 99999) AS DOUBLE)
    , COUNT(*)
    , SUM(COUNT(*)) OVER ()
FROM SSDB_PROD.LR_STRATEGY.tmp16_base
GROUP BY NULLC;

CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp16_out_n0 AS
SELECT
    A.SECTION
    , A.ITEM
    , A.COLUMN_NAME
    , M.METRIC
    , CASE M.METRIC
        WHEN 'n' THEN CAST(A.N AS VARCHAR)
        WHEN 'share' THEN CAST(CAST(ROUND(A.N * 1.0 / A.DEN, 4) AS DECIMAL(10, 4)) AS VARCHAR)
    END AS VALUE
    , A.SORT_KEY
    , M.ORD AS ORD
FROM SSDB_PROD.LR_STRATEGY.tmp16_cov A
CROSS JOIN SSDB_PROD.LR_STRATEGY.tmp16_param P
CROSS JOIN (VALUES ('n', 1), ('share', 2)) M(METRIC, ORD)
WHERE M.ORD = 1 OR A.N >= P.MIN_N;

-- ====================================================================================================
-- N5_PCTL. NG, NEW_MONEY_RATE_AT_OOS - TSY_1Y_AT_OOS and RG by OOS year: n (the units with a value) always; min, p10, p25, p50, p75,
--     p90, max (continuous quantiles, 4 places) only for a group with MIN_N or more values. ITEM = '<measure>|oos_year|<year>'.
-- ====================================================================================================
CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp16_meas AS
SELECT 'NG' AS MEAS, 1 AS MORD, 'POLICY_RENEWAL_CREDITING_RATE-NEW_MONEY_RATE_AT_OOS' AS COLUMN_NAME, OOS_Y, NG AS V
FROM SSDB_PROD.LR_STRATEGY.tmp16_base
UNION ALL
SELECT 'NM_MINUS_TSY_1Y', 2, 'NEW_MONEY_RATE_AT_OOS-TSY_1Y_AT_OOS', OOS_Y, NMS
FROM SSDB_PROD.LR_STRATEGY.tmp16_base
UNION ALL
SELECT 'RG', 3, 'POLICY_RENEWAL_CREDITING_RATE-TSY_1Y_AT_OOS', OOS_Y, RG
FROM SSDB_PROD.LR_STRATEGY.tmp16_base;

CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp16_pc AS
SELECT
    MEAS
    , MORD
    , COLUMN_NAME
    , OOS_Y AS YR
    , COUNT(V) AS N
    , MIN(V) AS V_MIN
    , PERCENTILE_CONT(0.1) WITHIN GROUP (ORDER BY V) AS V_P10
    , PERCENTILE_CONT(0.25) WITHIN GROUP (ORDER BY V) AS V_P25
    , PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY V) AS V_P50
    , PERCENTILE_CONT(0.75) WITHIN GROUP (ORDER BY V) AS V_P75
    , PERCENTILE_CONT(0.9) WITHIN GROUP (ORDER BY V) AS V_P90
    , MAX(V) AS V_MAX
FROM SSDB_PROD.LR_STRATEGY.tmp16_meas
GROUP BY MEAS, MORD, COLUMN_NAME, OOS_Y;

CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp16_out_p AS
SELECT
    'N5_PCTL' AS SECTION
    , A.MEAS || '|oos_year|' || COALESCE(CAST(A.YR AS VARCHAR), 'null') AS ITEM
    , A.COLUMN_NAME AS COLUMN_NAME
    , M.METRIC AS METRIC
    , CASE M.METRIC
        WHEN 'n' THEN CAST(A.N AS VARCHAR)
        WHEN 'min' THEN CAST(CAST(ROUND(A.V_MIN, 4) AS DECIMAL(10, 4)) AS VARCHAR)
        WHEN 'p10' THEN CAST(CAST(ROUND(A.V_P10, 4) AS DECIMAL(10, 4)) AS VARCHAR)
        WHEN 'p25' THEN CAST(CAST(ROUND(A.V_P25, 4) AS DECIMAL(10, 4)) AS VARCHAR)
        WHEN 'p50' THEN CAST(CAST(ROUND(A.V_P50, 4) AS DECIMAL(10, 4)) AS VARCHAR)
        WHEN 'p75' THEN CAST(CAST(ROUND(A.V_P75, 4) AS DECIMAL(10, 4)) AS VARCHAR)
        WHEN 'p90' THEN CAST(CAST(ROUND(A.V_P90, 4) AS DECIMAL(10, 4)) AS VARCHAR)
        WHEN 'max' THEN CAST(CAST(ROUND(A.V_MAX, 4) AS DECIMAL(10, 4)) AS VARCHAR)
    END AS VALUE
    , CAST(A.MORD * 100000 + COALESCE(A.YR, 99999) AS DOUBLE) AS SORT_KEY
    , M.ORD AS ORD
FROM SSDB_PROD.LR_STRATEGY.tmp16_pc A
CROSS JOIN SSDB_PROD.LR_STRATEGY.tmp16_param P
CROSS JOIN (VALUES
    ('n', 1), ('min', 2), ('p10', 3), ('p25', 4), ('p50', 5), ('p75', 6), ('p90', 7), ('max', 8)
) M(METRIC, ORD)
WHERE M.ORD = 1 OR A.N >= P.MIN_N;

-- ====================================================================================================
-- N7_PLAN_LINKAGE. Counts of plans (see the header). LV = rate rows live in 2021 to 2026, one row per (company, plan code).
-- ====================================================================================================
CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp16_live AS
SELECT DISTINCT DSPER_REC_COMPANY AS CO, DSPER_REC_CODE AS CD
FROM (
    SELECT
        DSPER_REC_COMPANY
        , DSPER_REC_CODE
        , DSPER_PROJ_CODE
        , TRY_TO_DATE(DSPER_PROJ_EFF_DATE::VARCHAR, 'YYYYMMDD') AS EFF_D
        , TRY_TO_DATE(DSPER_PROJ_END_DATE::VARCHAR, 'YYYYMMDD') AS END_D
    FROM IR_PROD.OASYS.DATASPER
) R
WHERE R.DSPER_PROJ_CODE IS DISTINCT FROM 'C'
    AND R.EFF_D IS NOT NULL
    AND R.END_D IS NOT NULL
    AND R.EFF_D <= CAST('2026-12-31' AS DATE)
    AND R.END_D >= CAST('2021-01-01' AS DATE);

CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp16_pi AS
SELECT
    CAST(PLAN_CD AS VARCHAR) AS CD
    , COUNT(DISTINCT PROD_DESC_SHORT) AS N_SHORT
FROM LIFE_PROD.LIF_MURKYLAKE.PRODUCT_INFO
WHERE PLAN_CD IS NOT NULL
GROUP BY CAST(PLAN_CD AS VARCHAR);

CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp16_out_l AS
SELECT
    'N7_PLAN_LINKAGE' AS SECTION
    , 'plan_codes' AS ITEM
    , M.COLUMN_NAME AS COLUMN_NAME
    , M.METRIC AS METRIC
    , M.VALUE AS VALUE
    , CAST(0 AS DOUBLE) AS SORT_KEY
    , M.ORD AS ORD
FROM (
    SELECT 'DSPER_REC_CODE' AS COLUMN_NAME, 'plans_live_codes' AS METRIC, CAST(COUNT(DISTINCT CD) AS VARCHAR) AS VALUE, 1 AS ORD
    FROM SSDB_PROD.LR_STRATEGY.tmp16_live
    UNION ALL
    SELECT 'DSPER_REC_COMPANY|DSPER_REC_CODE', 'plans_live_pairs', CAST(COUNT(*) AS VARCHAR), 2
    FROM SSDB_PROD.LR_STRATEGY.tmp16_live
    UNION ALL
    SELECT 'DSPER_REC_CODE|PLAN_CD', 'live_codes_in_product_info', CAST(COUNT(DISTINCT CAST(L.CD AS VARCHAR)) AS VARCHAR), 3
    FROM SSDB_PROD.LR_STRATEGY.tmp16_live L
    JOIN SSDB_PROD.LR_STRATEGY.tmp16_pi PI
        ON CAST(L.CD AS VARCHAR) = PI.CD
    UNION ALL
    SELECT 'PLAN_CD', 'product_info_codes', CAST(COUNT(*) AS VARCHAR), 4
    FROM SSDB_PROD.LR_STRATEGY.tmp16_pi
    UNION ALL
    SELECT 'PLAN_CD|PROD_DESC_SHORT', 'product_info_codes_with_several_short_descs', CAST(COUNT(*) AS VARCHAR), 5
    FROM SSDB_PROD.LR_STRATEGY.tmp16_pi
    WHERE N_SHORT > 1
    UNION ALL
    SELECT 'DSPER_REC_COMPANY|DSPER_REC_CODE|ISSUING_COMPANY|PLAN_CD', 'live_pairs_without_unit', CAST(COUNT(*) AS VARCHAR), 6
    FROM SSDB_PROD.LR_STRATEGY.tmp16_live L
    WHERE NOT EXISTS (
        SELECT 1
        FROM SSDB_PROD.LR_STRATEGY.nl_scratch_v4 V
        WHERE V.ISSUING_COMPANY = L.CO
            AND V.PLAN_CD = L.CD
    )
    UNION ALL
    SELECT 'DSPER_REC_CODE|PLAN_CD', 'live_codes_without_unit', CAST(COUNT(DISTINCT L.CD) AS VARCHAR), 7
    FROM SSDB_PROD.LR_STRATEGY.tmp16_live L
    WHERE NOT EXISTS (
        SELECT 1
        FROM SSDB_PROD.LR_STRATEGY.nl_scratch_v4 V
        WHERE V.PLAN_CD = L.CD
    )
) M;

-- ====================================================================================================
-- COHORT. As sql/14_rate_gaps.sql: one block per cohort_test value with MIN_N or more units: the first OOS month, product, company,
--     term (the most frequent value, the lowest on a tie), initial rate, renewal rate (the most frequent value rounded to 4
--     places, the lowest on a tie), mean 1 year yield at OOS, n and the rates; and two means over the cohort's units that have a
--     value: ng_mean (NG) and new_money_mean (NEW_MONEY_RATE_AT_OOS). Cohorts with fewer units are only counted ('small_cohorts').
-- ====================================================================================================
CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp16_coh AS
SELECT
    COH
    , COUNT(*) AS N
    , MIN(OOS) AS OOS_MIN
    , MIN(PROD) AS PROD
    , MIN(CMP) AS CMP
    , MIN(INIT) AS INIT
    , AVG(T1) AS T1_MEAN
    , AVG(NG) AS NG_MEAN
    , AVG(NMR) AS NM_MEAN
    , SUM(L) AS NL
    , SUM(X) AS NX
    , SUM(C) AS NC
    , SUM(D) AS ND
    , SUM(CASE WHEN AV IS NOT NULL THEN AV * L END) AS AV_L
    , SUM(AV) AS AV_ALL
FROM SSDB_PROD.LR_STRATEGY.tmp16_base
GROUP BY COH;

CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp16_mode_term AS
SELECT COH, TERM
FROM (
    SELECT COH, TERM, COUNT(*) AS N
    FROM SSDB_PROD.LR_STRATEGY.tmp16_base
    WHERE TERM IS NOT NULL
    GROUP BY COH, TERM
) T
QUALIFY ROW_NUMBER() OVER (PARTITION BY COH ORDER BY N DESC, TERM ASC) = 1;

CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp16_mode_ren AS
SELECT COH, REN4
FROM (
    SELECT COH, ROUND(REN, 4) AS REN4, COUNT(*) AS N
    FROM SSDB_PROD.LR_STRATEGY.tmp16_base
    WHERE REN IS NOT NULL
    GROUP BY COH, ROUND(REN, 4)
) T
QUALIFY ROW_NUMBER() OVER (PARTITION BY COH ORDER BY N DESC, REN4 ASC) = 1;

CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp16_out_c AS
SELECT
    'COHORT' AS SECTION
    , K.COH AS ITEM
    , M.COLUMN_NAME AS COLUMN_NAME
    , M.METRIC AS METRIC
    , CASE M.METRIC
        WHEN 'oos_month_min' THEN SUBSTR(CAST(K.OOS_MIN AS VARCHAR), 1, 7)
        WHEN 'product' THEN K.PROD
        WHEN 'company' THEN K.CMP
        WHEN 'term' THEN CAST(MT.TERM AS VARCHAR)
        WHEN 'initial_rate' THEN CAST(CAST(ROUND(K.INIT, 4) AS DECIMAL(10, 4)) AS VARCHAR)
        WHEN 'renewal_rate_mode' THEN CAST(CAST(MR.REN4 AS DECIMAL(10, 4)) AS VARCHAR)
        WHEN 'tsy_1y_at_oos_mean' THEN CAST(CAST(ROUND(K.T1_MEAN, 4) AS DECIMAL(10, 4)) AS VARCHAR)
        WHEN 'n' THEN CAST(K.N AS VARCHAR)
        WHEN 'lapse_90_rate' THEN CAST(CAST(ROUND(K.NL * 1.0 / K.N, 4) AS DECIMAL(10, 4)) AS VARCHAR)
        WHEN 'exchange_90_rate' THEN CAST(CAST(ROUND(K.NX * 1.0 / K.N, 4) AS DECIMAL(10, 4)) AS VARCHAR)
        WHEN 'cash_90_rate' THEN CAST(CAST(ROUND(K.NC * 1.0 / K.N, 4) AS DECIMAL(10, 4)) AS VARCHAR)
        WHEN 'death_90_rate' THEN CAST(CAST(ROUND(K.ND * 1.0 / K.N, 4) AS DECIMAL(10, 4)) AS VARCHAR)
        WHEN 'lapse_90_rate_av_weighted' THEN CAST(CAST(ROUND(K.AV_L * 1.0 / NULLIF(K.AV_ALL, 0), 4) AS DECIMAL(10, 4)) AS VARCHAR)
        WHEN 'ng_mean' THEN CAST(CAST(ROUND(K.NG_MEAN, 4) AS DECIMAL(10, 4)) AS VARCHAR)
        WHEN 'new_money_mean' THEN CAST(CAST(ROUND(K.NM_MEAN, 4) AS DECIMAL(10, 4)) AS VARCHAR)
    END AS VALUE
    , CAST(COALESCE(YEAR(K.OOS_MIN) * 100 + MONTH(K.OOS_MIN), 999999) AS DOUBLE) AS SORT_KEY
    , M.ORD AS ORD
FROM SSDB_PROD.LR_STRATEGY.tmp16_coh K
CROSS JOIN SSDB_PROD.LR_STRATEGY.tmp16_param P
CROSS JOIN (VALUES
    ('oos_month_min', 1, 'POLICY_OUT_OF_SURRENDER_DATE'), ('product', 2, 'PROD_DESC_SHORT'), ('company', 3, 'CMP_SHORT_NAME')
    , ('term', 4, 'SURRENDER_CHARGE_PERIOD'), ('initial_rate', 5, 'POLICY_INITIAL_CREDITING_RATE')
    , ('renewal_rate_mode', 6, 'POLICY_RENEWAL_CREDITING_RATE'), ('tsy_1y_at_oos_mean', 7, 'TSY_1Y_AT_OOS')
    , ('n', 8, 'cohort_test'), ('lapse_90_rate', 9, 'LAPSE_90'), ('exchange_90_rate', 10, 'EXCHANGE_90')
    , ('cash_90_rate', 11, 'CASH_90'), ('death_90_rate', 12, 'DEATH_90')
    , ('lapse_90_rate_av_weighted', 13, 'LAPSE_90|OUT_OF_SURRENDER_ACCOUNT_VALUE')
    , ('ng_mean', 14, 'POLICY_RENEWAL_CREDITING_RATE-NEW_MONEY_RATE_AT_OOS')
    , ('new_money_mean', 15, 'NEW_MONEY_RATE_AT_OOS')
) M(METRIC, ORD, COLUMN_NAME)
LEFT JOIN SSDB_PROD.LR_STRATEGY.tmp16_mode_term MT ON K.COH = MT.COH
LEFT JOIN SSDB_PROD.LR_STRATEGY.tmp16_mode_ren MR ON K.COH = MR.COH
WHERE K.N >= P.MIN_N
UNION ALL
SELECT 'COHORT', 'small_cohorts', 'cohort_test', 'cohort_count', CAST(COUNT(*) AS VARCHAR), CAST(2000000 AS DOUBLE), 1
FROM SSDB_PROD.LR_STRATEGY.tmp16_coh K
CROSS JOIN SSDB_PROD.LR_STRATEGY.tmp16_param P
WHERE K.N < P.MIN_N
UNION ALL
SELECT 'COHORT', 'listed_cohorts', 'cohort_test', 'cohort_count', CAST(COUNT(*) AS VARCHAR), CAST(-1 AS DOUBLE), 1
FROM SSDB_PROD.LR_STRATEGY.tmp16_coh K
CROSS JOIN SSDB_PROD.LR_STRATEGY.tmp16_param P
WHERE K.N >= P.MIN_N;

-- ====================================================================================================
-- RESULT: everything, ordered by section then the group's order (the order columns are dropped).
-- ====================================================================================================
SELECT * EXCLUDE (SORT_KEY, ORD)
FROM (
    SELECT * FROM SSDB_PROD.LR_STRATEGY.tmp16_out_n0
    UNION ALL SELECT * FROM SSDB_PROD.LR_STRATEGY.tmp16_out_d
    UNION ALL SELECT * FROM SSDB_PROD.LR_STRATEGY.tmp16_out_p
    UNION ALL SELECT * FROM SSDB_PROD.LR_STRATEGY.tmp16_out_l
    UNION ALL SELECT * FROM SSDB_PROD.LR_STRATEGY.tmp16_out_c
)
ORDER BY SECTION, SORT_KEY, ITEM, ORD;
