-- Rate gaps on the units of the third master table (SSDB_PROD.LR_STRATEGY.nl_scratch_v3): units in force at OOS
-- (IN_FORCE_AT_OOS = 1) with OOS on or after 2021-01-01 (OOS_BEFORE_2021 = 0), the population of sql/13_eda.sql.
-- Read only: the only objects created are TEMPORARY tables. The USE lines are the ones sql/11_master_v3.sql runs under.
-- One Run All, one result: SECTION, ITEM, COLUMN_NAME, METRIC, VALUE (all text), ordered by section, then by the group's order.
-- The key column is never selected: only counts, ratios, means and quantiles come back. DISCLOSURE RULE: a group with fewer than
-- MIN_N (10, set once below) units returns its count n only; a cohort with fewer than MIN_N units is not listed, only counted in
-- the 'small_cohorts' line. No sum or total of an amount or of a count of outcomes is returned: rates are ratios (decimals,
-- 4 places), and the account-value-weighted rate is a ratio of two sums that are not returned. The min and max lines of G7 are
-- the extremes of a rate difference, listed only for a group with MIN_N or more values. The rule holds inside this result; a
-- total of the same units in another file is not covered by it.
-- Units: the crediting rates of the table and the Treasury yields are both percent points (sql/11_master_v3.sql: the rates are
-- multiplied by 100 in the final select; the yields are "percent"), so every difference below is in percent points.
-- Definitions (term-matched Treasury: the yield of the maturity equal to SURRENDER_CHARGE_PERIOD, see tmp14_pop):
--   IG_EFF = POLICY_INITIAL_CREDITING_RATE - term-matched Treasury at POLICY_RATE_EFFECTIVE_DATE (built here: tmp14_tsy)
--   IG_ISS = POLICY_INITIAL_CREDITING_RATE - term-matched Treasury at POLICY_ISSUE_DATE (the TSY_<m>Y_AT_ISSUE columns)
--   RG     = POLICY_RENEWAL_CREDITING_RATE - TSY_1Y_AT_OOS
--   DG     = RG - IG_EFF
-- A value is null when a term of its difference is null (no Treasury row on or before the date, a period other than 3 to 7 or 10).
-- Group columns: a bucket label is the lower bound (percent points) of a bucket: '4.25' = from 4.25 up to but not including
-- 4.50 (0.25 buckets; the two-way G3 and G6 use 0.50 buckets). The values are rounded to 4 places before the bucket is chosen.
-- A two-way ITEM is '<first bucket>|<second bucket>'. The label of an empty value is 'null'.
-- Metrics per group (as sql/13_eda.sql): n, lapse_90_count, lapse_90_rate, exchange_90_rate, cash_90_rate, death_90_rate,
-- lapse_90_rate_av_weighted (sum of OUT_OF_SURRENDER_ACCOUNT_VALUE of the units with LAPSE_90 = 1 over the sum for all units of
-- the group; a unit with no account value is in neither sum).
-- Sections: G0_DATES (rate effective date against issue date); G1_IG_EFF; G1B_IG_ISS; G2_RG; G3_IG_BY_RG (IG_EFF x RG);
-- G4_DG; G5A_RG_BY_OOS_YEAR; G5B_RG_BY_TERM; G5C_IG_BY_OOS_YEAR (IG_EFF); G6_RG_BY_AV (RG x account value band);
-- G7_PCTL (n, min, p10, p25, p50, p75, p90, max of IG_EFF, IG_ISS, RG, DG by OOS year and by issue year; n counts the units with
-- a value); COHORT (as sql/13_eda.sql, plus ig_eff_mean, rg_mean, tsy_term_at_eff_mean).
-- G0_DATES: days = issue date minus rate effective date, in whole days; its quantiles are discrete (an observed value).

USE ROLE rl_ssdb_prod_life_annuities_analytics_pii_rw;
USE WAREHOUSE wh_ir_prod_xs;
USE DATABASE SSDB_PROD;
USE SCHEMA SSDB_PROD.LR_STRATEGY;

-- ====================================================================================================
-- PARAMETERS: the disclosure minimum.
-- ====================================================================================================
CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp14_param AS
SELECT 10 AS MIN_N;

-- ====================================================================================================
-- TREASURY: the series of sql/11_master_v3.sql (tmp11_tsy), built again because a fresh session does not have tmp11_tsy.
--     One row per calendar date with the last known value of each maturity on or before the date (carried forward column by
--     column) and the next series date, so a date maps to exactly one row: SERIES_DATE <= date < NEXT_DATE (NEXT_DATE null on the
--     last row). A date before the first series date matches no row (null yields). Two series rows on one date: the larger value.
-- ====================================================================================================
CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp14_tsy AS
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

-- ====================================================================================================
-- STEPS: one row per unit of the population (no key column). tmp14_pop: the columns read and the two term-matched yields.
--     Term-matched yield, the rule of sql/11_master_v3.sql (TSY_AT_TERM_AT_OOS, lines 415-424): periods 3, 5, 7 and 10 are the
--     yield of that maturity; 4 = the middle of the 3 and 5 year yields, 6 = the middle of the 5 and 7 year yields; any other
--     period is null. TSY_EFF reads the yields at POLICY_RATE_EFFECTIVE_DATE, TSY_ISS the TSY_<m>Y_AT_ISSUE columns.
-- ====================================================================================================
CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp14_pop AS
SELECT
    V.LAPSE_90 AS L
    , V.EXCHANGE_90 AS X
    , V.CASH_90 AS C
    , V.DEATH_90 AS D
    , V.OUT_OF_SURRENDER_ACCOUNT_VALUE AS AV
    , V.POLICY_RENEWAL_CREDITING_RATE AS REN
    , V.POLICY_INITIAL_CREDITING_RATE AS INIT
    , V.TSY_1Y_AT_OOS AS T1
    , V.SURRENDER_CHARGE_PERIOD AS TERM
    , V.POLICY_RATE_EFFECTIVE_DATE AS EFF_D
    , V.POLICY_ISSUE_DATE AS ISS_D
    , V.POLICY_OUT_OF_SURRENDER_DATE AS OOS
    , V.PROD_DESC_SHORT AS PROD
    , V.CMP_SHORT_NAME AS CMP
    , COALESCE(V.cohort_test, 'null') AS COH
    , CASE V.SURRENDER_CHARGE_PERIOD
        WHEN 3 THEN TE.Y3
        WHEN 5 THEN TE.Y5
        WHEN 7 THEN TE.Y7
        WHEN 10 THEN TE.Y10
        WHEN 4 THEN (TE.Y3 + TE.Y5) / 2
        WHEN 6 THEN (TE.Y5 + TE.Y7) / 2
    END AS TSY_EFF
    , CASE V.SURRENDER_CHARGE_PERIOD
        WHEN 3 THEN V.TSY_3Y_AT_ISSUE
        WHEN 5 THEN V.TSY_5Y_AT_ISSUE
        WHEN 7 THEN V.TSY_7Y_AT_ISSUE
        WHEN 10 THEN V.TSY_10Y_AT_ISSUE
        WHEN 4 THEN (V.TSY_3Y_AT_ISSUE + V.TSY_5Y_AT_ISSUE) / 2
        WHEN 6 THEN (V.TSY_5Y_AT_ISSUE + V.TSY_7Y_AT_ISSUE) / 2
    END AS TSY_ISS
FROM SSDB_PROD.LR_STRATEGY.nl_scratch_v3 V
LEFT JOIN SSDB_PROD.LR_STRATEGY.tmp14_tsy TE
    ON V.POLICY_RATE_EFFECTIVE_DATE >= TE.SERIES_DATE
    AND (TE.NEXT_DATE IS NULL OR V.POLICY_RATE_EFFECTIVE_DATE < TE.NEXT_DATE)
WHERE V.IN_FORCE_AT_OOS = 1
    AND V.OOS_BEFORE_2021 = 0;

-- tmp14_val: the gaps and the date difference.
CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp14_val AS
SELECT
    P.*
    , P.INIT - P.TSY_EFF AS IG_EFF
    , P.INIT - P.TSY_ISS AS IG_ISS
    , P.REN - P.T1 AS RG
    , (P.REN - P.T1) - (P.INIT - P.TSY_EFF) AS DG
    , DATEDIFF('day', P.EFF_D, P.ISS_D) AS DAYS_GAP
    , YEAR(P.OOS) AS OOS_Y
    , YEAR(P.ISS_D) AS ISS_Y
FROM SSDB_PROD.LR_STRATEGY.tmp14_pop P;

-- tmp14_base: the lower bound of each bucket (B_*, null when the value is null), its label (LB_*) and its sort value (K_*, null last).
--     IGE = IG_EFF, IGI = IG_ISS; 25 = a 0.25 bucket, 50 = a 0.50 bucket. AV_BN / AV_BAND: the account value bands of sql/13_eda.sql.
CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp14_base AS
SELECT
    Q.*
    , CASE WHEN Q.B_IGE25 IS NULL THEN 'null' ELSE CAST(CAST(Q.B_IGE25 AS DECIMAL(10, 2)) AS VARCHAR) END AS LB_IGE25
    , CASE WHEN Q.B_IGI25 IS NULL THEN 'null' ELSE CAST(CAST(Q.B_IGI25 AS DECIMAL(10, 2)) AS VARCHAR) END AS LB_IGI25
    , CASE WHEN Q.B_RG25 IS NULL THEN 'null' ELSE CAST(CAST(Q.B_RG25 AS DECIMAL(10, 2)) AS VARCHAR) END AS LB_RG25
    , CASE WHEN Q.B_DG25 IS NULL THEN 'null' ELSE CAST(CAST(Q.B_DG25 AS DECIMAL(10, 2)) AS VARCHAR) END AS LB_DG25
    , CASE WHEN Q.B_IGE50 IS NULL THEN 'null' ELSE CAST(CAST(Q.B_IGE50 AS DECIMAL(10, 2)) AS VARCHAR) END AS LB_IGE50
    , CASE WHEN Q.B_RG50 IS NULL THEN 'null' ELSE CAST(CAST(Q.B_RG50 AS DECIMAL(10, 2)) AS VARCHAR) END AS LB_RG50
    , CAST(COALESCE(Q.B_IGE25, 500) AS DOUBLE) AS K_IGE25
    , CAST(COALESCE(Q.B_IGI25, 500) AS DOUBLE) AS K_IGI25
    , CAST(COALESCE(Q.B_RG25, 500) AS DOUBLE) AS K_RG25
    , CAST(COALESCE(Q.B_DG25, 500) AS DOUBLE) AS K_DG25
    , CAST(COALESCE(Q.B_IGE50, 500) AS DOUBLE) AS K_IGE50
    , CAST(COALESCE(Q.B_RG50, 500) AS DOUBLE) AS K_RG50
    , CASE Q.AV_BN
        WHEN 1 THEN '1_lt_25k'
        WHEN 2 THEN '2_25k_to_50k'
        WHEN 3 THEN '3_50k_to_100k'
        WHEN 4 THEN '4_100k_to_250k'
        WHEN 5 THEN '5_250k_to_1m'
        WHEN 6 THEN '6_1m_plus'
        ELSE '7_null'
    END AS AV_BAND
FROM (
    SELECT
        V.*
        , FLOOR(ROUND(V.IG_EFF, 4) / 0.25) * 0.25 AS B_IGE25
        , FLOOR(ROUND(V.IG_ISS, 4) / 0.25) * 0.25 AS B_IGI25
        , FLOOR(ROUND(V.RG, 4) / 0.25) * 0.25 AS B_RG25
        , FLOOR(ROUND(V.DG, 4) / 0.25) * 0.25 AS B_DG25
        , FLOOR(ROUND(V.IG_EFF, 4) / 0.5) * 0.5 AS B_IGE50
        , FLOOR(ROUND(V.RG, 4) / 0.5) * 0.5 AS B_RG50
        , CASE
            WHEN V.AV IS NULL THEN 7
            WHEN V.AV < 25000 THEN 1
            WHEN V.AV < 50000 THEN 2
            WHEN V.AV < 100000 THEN 3
            WHEN V.AV < 250000 THEN 4
            WHEN V.AV < 1000000 THEN 5
            ELSE 6
        END AS AV_BN
    FROM SSDB_PROD.LR_STRATEGY.tmp14_val V
) Q;

-- ====================================================================================================
-- G1 .. G6. One row per unit per dimension: the section, the group label (ITEM), the group's order, the source column(s).
--     The order of a two-way group is the first sort value * 100000 + the second (a null bucket sorts last).
-- ====================================================================================================
CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp14_dim AS
SELECT 'G1_IG_EFF' AS SECTION
    , LB_IGE25 AS ITEM
    , K_IGE25 AS SORT_KEY
    , 'POLICY_INITIAL_CREDITING_RATE-TSY_AT_TERM_AT_POLICY_RATE_EFFECTIVE_DATE' AS COLUMN_NAME
    , L, X, C, D, AV
FROM SSDB_PROD.LR_STRATEGY.tmp14_base
UNION ALL
SELECT 'G1B_IG_ISS'
    , LB_IGI25
    , K_IGI25
    , 'POLICY_INITIAL_CREDITING_RATE-TSY_AT_TERM_AT_POLICY_ISSUE_DATE'
    , L, X, C, D, AV
FROM SSDB_PROD.LR_STRATEGY.tmp14_base
UNION ALL
SELECT 'G2_RG'
    , LB_RG25
    , K_RG25
    , 'POLICY_RENEWAL_CREDITING_RATE-TSY_1Y_AT_OOS'
    , L, X, C, D, AV
FROM SSDB_PROD.LR_STRATEGY.tmp14_base
UNION ALL
SELECT 'G3_IG_BY_RG'
    , LB_IGE50 || '|' || LB_RG50
    , K_IGE50 * 100000 + K_RG50
    , 'IG_EFF|RG'
    , L, X, C, D, AV
FROM SSDB_PROD.LR_STRATEGY.tmp14_base
UNION ALL
SELECT 'G4_DG'
    , LB_DG25
    , K_DG25
    , 'RG-IG_EFF'
    , L, X, C, D, AV
FROM SSDB_PROD.LR_STRATEGY.tmp14_base
UNION ALL
SELECT 'G5A_RG_BY_OOS_YEAR'
    , LB_RG25 || '|' || COALESCE(CAST(OOS_Y AS VARCHAR), 'null')
    , K_RG25 * 100000 + COALESCE(OOS_Y, 99999)
    , 'RG|POLICY_OUT_OF_SURRENDER_DATE'
    , L, X, C, D, AV
FROM SSDB_PROD.LR_STRATEGY.tmp14_base
UNION ALL
SELECT 'G5B_RG_BY_TERM'
    , LB_RG25 || '|' || COALESCE(CAST(TERM AS VARCHAR), 'null')
    , K_RG25 * 100000 + COALESCE(TERM, 99999)
    , 'RG|SURRENDER_CHARGE_PERIOD'
    , L, X, C, D, AV
FROM SSDB_PROD.LR_STRATEGY.tmp14_base
UNION ALL
SELECT 'G5C_IG_BY_OOS_YEAR'
    , LB_IGE25 || '|' || COALESCE(CAST(OOS_Y AS VARCHAR), 'null')
    , K_IGE25 * 100000 + COALESCE(OOS_Y, 99999)
    , 'IG_EFF|POLICY_OUT_OF_SURRENDER_DATE'
    , L, X, C, D, AV
FROM SSDB_PROD.LR_STRATEGY.tmp14_base
UNION ALL
SELECT 'G6_RG_BY_AV'
    , LB_RG50 || '|' || AV_BAND
    , K_RG50 * 100000 + AV_BN
    , 'RG|OUT_OF_SURRENDER_ACCOUNT_VALUE'
    , L, X, C, D, AV
FROM SSDB_PROD.LR_STRATEGY.tmp14_base;

CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp14_agg AS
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
FROM SSDB_PROD.LR_STRATEGY.tmp14_dim
GROUP BY SECTION, ITEM, COLUMN_NAME;

-- The result rows of the dimensions: n always; the other metrics only for a group with MIN_N or more units.
CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp14_out_d AS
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
FROM SSDB_PROD.LR_STRATEGY.tmp14_agg A
CROSS JOIN SSDB_PROD.LR_STRATEGY.tmp14_param P
CROSS JOIN (VALUES
    ('n', 1), ('lapse_90_count', 2), ('lapse_90_rate', 3), ('exchange_90_rate', 4), ('cash_90_rate', 5), ('death_90_rate', 6)
    , ('lapse_90_rate_av_weighted', 7)
) M(METRIC, ORD)
WHERE M.ORD = 1 OR A.N >= P.MIN_N;

-- ====================================================================================================
-- G0_DATES. One row of counts over the population, then the result rows. The share lines of an item need MIN_N or more units in
--     the item (GATE 1 = the units with the two dates equal, 2 = the units with no rate effective date, 3 = the units with both
--     dates); n is always returned. Shares of the first two items are over the population, the day shares over GATE 3.
-- ====================================================================================================
CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp14_g0 AS
SELECT
    COUNT(*) AS N
    , SUM(CASE WHEN EFF_D = ISS_D THEN 1 ELSE 0 END) AS N_EQ
    , SUM(CASE WHEN EFF_D IS NULL THEN 1 ELSE 0 END) AS N_NULL
    , COUNT(DAYS_GAP) AS N_DAYS
    , MIN(DAYS_GAP) AS D_MIN
    , PERCENTILE_DISC(0.1) WITHIN GROUP (ORDER BY DAYS_GAP) AS D_P10
    , PERCENTILE_DISC(0.5) WITHIN GROUP (ORDER BY DAYS_GAP) AS D_P50
    , PERCENTILE_DISC(0.9) WITHIN GROUP (ORDER BY DAYS_GAP) AS D_P90
    , MAX(DAYS_GAP) AS D_MAX
    , SUM(CASE WHEN DAYS_GAP < 0 THEN 1 ELSE 0 END) AS N_LT0
    , SUM(CASE WHEN DAYS_GAP > 30 THEN 1 ELSE 0 END) AS N_GT30
    , SUM(CASE WHEN DAYS_GAP > 90 THEN 1 ELSE 0 END) AS N_GT90
FROM SSDB_PROD.LR_STRATEGY.tmp14_val;

CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp14_out_g0 AS
SELECT
    'G0_DATES' AS SECTION
    , M.ITEM AS ITEM
    , M.COLUMN_NAME AS COLUMN_NAME
    , M.METRIC AS METRIC
    , CASE M.ITEM || '.' || M.METRIC
        WHEN 'population.n' THEN CAST(G.N AS VARCHAR)
        WHEN 'rate_eff_equals_issue.n' THEN CAST(G.N_EQ AS VARCHAR)
        WHEN 'rate_eff_equals_issue.share' THEN CAST(CAST(ROUND(G.N_EQ * 1.0 / G.N, 4) AS DECIMAL(10, 4)) AS VARCHAR)
        WHEN 'rate_eff_null.n' THEN CAST(G.N_NULL AS VARCHAR)
        WHEN 'rate_eff_null.share' THEN CAST(CAST(ROUND(G.N_NULL * 1.0 / G.N, 4) AS DECIMAL(10, 4)) AS VARCHAR)
        WHEN 'days_issue_minus_rate_eff.n' THEN CAST(G.N_DAYS AS VARCHAR)
        WHEN 'days_issue_minus_rate_eff.min' THEN CAST(G.D_MIN AS VARCHAR)
        WHEN 'days_issue_minus_rate_eff.p10' THEN CAST(G.D_P10 AS VARCHAR)
        WHEN 'days_issue_minus_rate_eff.p50' THEN CAST(G.D_P50 AS VARCHAR)
        WHEN 'days_issue_minus_rate_eff.p90' THEN CAST(G.D_P90 AS VARCHAR)
        WHEN 'days_issue_minus_rate_eff.max' THEN CAST(G.D_MAX AS VARCHAR)
        WHEN 'days_issue_minus_rate_eff.share_lt_0' THEN CAST(CAST(ROUND(G.N_LT0 * 1.0 / G.N_DAYS, 4) AS DECIMAL(10, 4)) AS VARCHAR)
        WHEN 'days_issue_minus_rate_eff.share_gt_30' THEN CAST(CAST(ROUND(G.N_GT30 * 1.0 / G.N_DAYS, 4) AS DECIMAL(10, 4)) AS VARCHAR)
        WHEN 'days_issue_minus_rate_eff.share_gt_90' THEN CAST(CAST(ROUND(G.N_GT90 * 1.0 / G.N_DAYS, 4) AS DECIMAL(10, 4)) AS VARCHAR)
    END AS VALUE
    , CAST(M.ITEM_ORD AS DOUBLE) AS SORT_KEY
    , M.ORD AS ORD
FROM SSDB_PROD.LR_STRATEGY.tmp14_g0 G
CROSS JOIN SSDB_PROD.LR_STRATEGY.tmp14_param P
CROSS JOIN (VALUES
    ('population', 'n', 1, 1, 0, 'IN_FORCE_AT_OOS|OOS_BEFORE_2021')
    , ('rate_eff_equals_issue', 'n', 2, 1, 0, 'POLICY_RATE_EFFECTIVE_DATE|POLICY_ISSUE_DATE')
    , ('rate_eff_equals_issue', 'share', 2, 2, 1, 'POLICY_RATE_EFFECTIVE_DATE|POLICY_ISSUE_DATE')
    , ('rate_eff_null', 'n', 3, 1, 0, 'POLICY_RATE_EFFECTIVE_DATE')
    , ('rate_eff_null', 'share', 3, 2, 2, 'POLICY_RATE_EFFECTIVE_DATE')
    , ('days_issue_minus_rate_eff', 'n', 4, 1, 0, 'POLICY_ISSUE_DATE-POLICY_RATE_EFFECTIVE_DATE')
    , ('days_issue_minus_rate_eff', 'min', 4, 2, 3, 'POLICY_ISSUE_DATE-POLICY_RATE_EFFECTIVE_DATE')
    , ('days_issue_minus_rate_eff', 'p10', 4, 3, 3, 'POLICY_ISSUE_DATE-POLICY_RATE_EFFECTIVE_DATE')
    , ('days_issue_minus_rate_eff', 'p50', 4, 4, 3, 'POLICY_ISSUE_DATE-POLICY_RATE_EFFECTIVE_DATE')
    , ('days_issue_minus_rate_eff', 'p90', 4, 5, 3, 'POLICY_ISSUE_DATE-POLICY_RATE_EFFECTIVE_DATE')
    , ('days_issue_minus_rate_eff', 'max', 4, 6, 3, 'POLICY_ISSUE_DATE-POLICY_RATE_EFFECTIVE_DATE')
    , ('days_issue_minus_rate_eff', 'share_lt_0', 4, 7, 3, 'POLICY_ISSUE_DATE-POLICY_RATE_EFFECTIVE_DATE')
    , ('days_issue_minus_rate_eff', 'share_gt_30', 4, 8, 3, 'POLICY_ISSUE_DATE-POLICY_RATE_EFFECTIVE_DATE')
    , ('days_issue_minus_rate_eff', 'share_gt_90', 4, 9, 3, 'POLICY_ISSUE_DATE-POLICY_RATE_EFFECTIVE_DATE')
) M(ITEM, METRIC, ITEM_ORD, ORD, GATE, COLUMN_NAME)
WHERE M.GATE = 0
    OR (M.GATE = 1 AND G.N_EQ >= P.MIN_N)
    OR (M.GATE = 2 AND G.N_NULL >= P.MIN_N)
    OR (M.GATE = 3 AND G.N_DAYS >= P.MIN_N);

-- ====================================================================================================
-- G7_PCTL. The four gaps by OOS year and by issue year: n (the units with a value) always; min, p10, p25, p50, p75, p90, max
--     (continuous quantiles, 4 places) only for a group with MIN_N or more values. ITEM = '<gap>|oos_year|<year>' or
--     '<gap>|issue_year|<year>'; the order is gap, then OOS year before issue year, then the year.
-- ====================================================================================================
CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp14_meas AS
SELECT 'IG_EFF' AS MEAS, 1 AS MORD, 'POLICY_INITIAL_CREDITING_RATE-TSY_AT_TERM_AT_POLICY_RATE_EFFECTIVE_DATE' AS COLUMN_NAME, OOS_Y, ISS_Y, IG_EFF AS V
FROM SSDB_PROD.LR_STRATEGY.tmp14_base
UNION ALL
SELECT 'IG_ISS', 2, 'POLICY_INITIAL_CREDITING_RATE-TSY_AT_TERM_AT_POLICY_ISSUE_DATE', OOS_Y, ISS_Y, IG_ISS
FROM SSDB_PROD.LR_STRATEGY.tmp14_base
UNION ALL
SELECT 'RG', 3, 'POLICY_RENEWAL_CREDITING_RATE-TSY_1Y_AT_OOS', OOS_Y, ISS_Y, RG
FROM SSDB_PROD.LR_STRATEGY.tmp14_base
UNION ALL
SELECT 'DG', 4, 'RG-IG_EFF', OOS_Y, ISS_Y, DG
FROM SSDB_PROD.LR_STRATEGY.tmp14_base;

CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp14_pc AS
SELECT
    MEAS
    , MORD
    , COLUMN_NAME
    , KIND
    , KORD
    , YR
    , COUNT(V) AS N
    , MIN(V) AS V_MIN
    , PERCENTILE_CONT(0.1) WITHIN GROUP (ORDER BY V) AS V_P10
    , PERCENTILE_CONT(0.25) WITHIN GROUP (ORDER BY V) AS V_P25
    , PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY V) AS V_P50
    , PERCENTILE_CONT(0.75) WITHIN GROUP (ORDER BY V) AS V_P75
    , PERCENTILE_CONT(0.9) WITHIN GROUP (ORDER BY V) AS V_P90
    , MAX(V) AS V_MAX
FROM (
    SELECT
        MS.MEAS, MS.MORD, MS.COLUMN_NAME, MS.V
        , K.KIND
        , K.KORD
        , CASE K.KIND WHEN 'oos_year' THEN MS.OOS_Y ELSE MS.ISS_Y END AS YR
    FROM SSDB_PROD.LR_STRATEGY.tmp14_meas MS
    CROSS JOIN (VALUES ('oos_year', 1), ('issue_year', 2)) K(KIND, KORD)
) Z
GROUP BY MEAS, MORD, COLUMN_NAME, KIND, KORD, YR;

CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp14_out_p AS
SELECT
    'G7_PCTL' AS SECTION
    , A.MEAS || '|' || A.KIND || '|' || COALESCE(CAST(A.YR AS VARCHAR), 'null') AS ITEM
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
    , CAST(A.MORD * 1000000 + A.KORD * 100000 + COALESCE(A.YR, 99999) AS DOUBLE) AS SORT_KEY
    , M.ORD AS ORD
FROM SSDB_PROD.LR_STRATEGY.tmp14_pc A
CROSS JOIN SSDB_PROD.LR_STRATEGY.tmp14_param P
CROSS JOIN (VALUES
    ('n', 1), ('min', 2), ('p10', 3), ('p25', 4), ('p50', 5), ('p75', 6), ('p90', 7), ('max', 8)
) M(METRIC, ORD)
WHERE M.ORD = 1 OR A.N >= P.MIN_N;

-- ====================================================================================================
-- COHORT. As sql/13_eda.sql: one block per cohort_test value with MIN_N or more units: the first OOS month, product, company,
--     term (the most frequent value, the lowest on a tie), initial rate, renewal rate (the most frequent value rounded to 4
--     places, the lowest on a tie), mean 1 year yield at OOS, n and the rates; and three means over the cohort's units that have
--     a value: ig_eff_mean (IG_EFF), rg_mean (RG), tsy_term_at_eff_mean (the term-matched yield at the rate effective date).
--     Cohorts with fewer units are only counted ('small_cohorts').
-- ====================================================================================================
CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp14_coh AS
SELECT
    COH
    , COUNT(*) AS N
    , MIN(OOS) AS OOS_MIN
    , MIN(PROD) AS PROD
    , MIN(CMP) AS CMP
    , MIN(INIT) AS INIT
    , AVG(T1) AS T1_MEAN
    , AVG(IG_EFF) AS IGE_MEAN
    , AVG(RG) AS RG_MEAN
    , AVG(TSY_EFF) AS TE_MEAN
    , SUM(L) AS NL
    , SUM(X) AS NX
    , SUM(C) AS NC
    , SUM(D) AS ND
    , SUM(CASE WHEN AV IS NOT NULL THEN AV * L END) AS AV_L
    , SUM(AV) AS AV_ALL
FROM SSDB_PROD.LR_STRATEGY.tmp14_base
GROUP BY COH;

CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp14_mode_term AS
SELECT COH, TERM
FROM (
    SELECT COH, TERM, COUNT(*) AS N
    FROM SSDB_PROD.LR_STRATEGY.tmp14_base
    WHERE TERM IS NOT NULL
    GROUP BY COH, TERM
) T
QUALIFY ROW_NUMBER() OVER (PARTITION BY COH ORDER BY N DESC, TERM ASC) = 1;

CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp14_mode_ren AS
SELECT COH, REN4
FROM (
    SELECT COH, ROUND(REN, 4) AS REN4, COUNT(*) AS N
    FROM SSDB_PROD.LR_STRATEGY.tmp14_base
    WHERE REN IS NOT NULL
    GROUP BY COH, ROUND(REN, 4)
) T
QUALIFY ROW_NUMBER() OVER (PARTITION BY COH ORDER BY N DESC, REN4 ASC) = 1;

CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp14_out_c AS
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
        WHEN 'ig_eff_mean' THEN CAST(CAST(ROUND(K.IGE_MEAN, 4) AS DECIMAL(10, 4)) AS VARCHAR)
        WHEN 'rg_mean' THEN CAST(CAST(ROUND(K.RG_MEAN, 4) AS DECIMAL(10, 4)) AS VARCHAR)
        WHEN 'tsy_term_at_eff_mean' THEN CAST(CAST(ROUND(K.TE_MEAN, 4) AS DECIMAL(10, 4)) AS VARCHAR)
    END AS VALUE
    , CAST(COALESCE(YEAR(K.OOS_MIN) * 100 + MONTH(K.OOS_MIN), 999999) AS DOUBLE) AS SORT_KEY
    , M.ORD AS ORD
FROM SSDB_PROD.LR_STRATEGY.tmp14_coh K
CROSS JOIN SSDB_PROD.LR_STRATEGY.tmp14_param P
CROSS JOIN (VALUES
    ('oos_month_min', 1, 'POLICY_OUT_OF_SURRENDER_DATE'), ('product', 2, 'PROD_DESC_SHORT'), ('company', 3, 'CMP_SHORT_NAME')
    , ('term', 4, 'SURRENDER_CHARGE_PERIOD'), ('initial_rate', 5, 'POLICY_INITIAL_CREDITING_RATE')
    , ('renewal_rate_mode', 6, 'POLICY_RENEWAL_CREDITING_RATE'), ('tsy_1y_at_oos_mean', 7, 'TSY_1Y_AT_OOS')
    , ('n', 8, 'cohort_test'), ('lapse_90_rate', 9, 'LAPSE_90'), ('exchange_90_rate', 10, 'EXCHANGE_90')
    , ('cash_90_rate', 11, 'CASH_90'), ('death_90_rate', 12, 'DEATH_90')
    , ('lapse_90_rate_av_weighted', 13, 'LAPSE_90|OUT_OF_SURRENDER_ACCOUNT_VALUE')
    , ('ig_eff_mean', 14, 'POLICY_INITIAL_CREDITING_RATE-TSY_AT_TERM_AT_POLICY_RATE_EFFECTIVE_DATE')
    , ('rg_mean', 15, 'POLICY_RENEWAL_CREDITING_RATE-TSY_1Y_AT_OOS')
    , ('tsy_term_at_eff_mean', 16, 'TSY_AT_TERM_AT_POLICY_RATE_EFFECTIVE_DATE')
) M(METRIC, ORD, COLUMN_NAME)
LEFT JOIN SSDB_PROD.LR_STRATEGY.tmp14_mode_term MT ON K.COH = MT.COH
LEFT JOIN SSDB_PROD.LR_STRATEGY.tmp14_mode_ren MR ON K.COH = MR.COH
WHERE K.N >= P.MIN_N
UNION ALL
SELECT 'COHORT', 'small_cohorts', 'cohort_test', 'cohort_count', CAST(COUNT(*) AS VARCHAR), CAST(2000000 AS DOUBLE), 1
FROM SSDB_PROD.LR_STRATEGY.tmp14_coh K
CROSS JOIN SSDB_PROD.LR_STRATEGY.tmp14_param P
WHERE K.N < P.MIN_N
UNION ALL
SELECT 'COHORT', 'listed_cohorts', 'cohort_test', 'cohort_count', CAST(COUNT(*) AS VARCHAR), CAST(-1 AS DOUBLE), 1
FROM SSDB_PROD.LR_STRATEGY.tmp14_coh K
CROSS JOIN SSDB_PROD.LR_STRATEGY.tmp14_param P
WHERE K.N >= P.MIN_N;

-- ====================================================================================================
-- RESULT: everything, ordered by section then the group's order (the order columns are dropped).
-- ====================================================================================================
SELECT * EXCLUDE (SORT_KEY, ORD)
FROM (
    SELECT * FROM SSDB_PROD.LR_STRATEGY.tmp14_out_g0
    UNION ALL SELECT * FROM SSDB_PROD.LR_STRATEGY.tmp14_out_d
    UNION ALL SELECT * FROM SSDB_PROD.LR_STRATEGY.tmp14_out_p
    UNION ALL SELECT * FROM SSDB_PROD.LR_STRATEGY.tmp14_out_c
)
ORDER BY SECTION, SORT_KEY, ITEM, ORD;
