-- Exploration of the 90-day outcomes in the third master table (SSDB_PROD.LR_STRATEGY.nl_scratch_v3): units in force at OOS
-- (IN_FORCE_AT_OOS = 1) with OOS on or after 2021-01-01 (OOS_BEFORE_2021 = 0).
-- Read only: the only objects created are TEMPORARY tables. The USE lines are the ones sql/11_master_v3.sql runs under.
-- One Run All, one result: SECTION, ITEM, COLUMN_NAME, METRIC, VALUE (all text), ordered by section, then by the group's order.
-- The key column is never selected: only counts and ratios come back. DISCLOSURE RULE: a group with fewer than MIN_N (10, set
-- once below) units returns its count n only; a cohort with fewer than MIN_N units is not listed, only counted in the
-- 'small_cohorts' line. No sum, total or extreme of an amount or of a count of outcomes is returned: rates are ratios
-- (decimals, 4 places), and the account-value-weighted rate is a ratio of two sums that are not returned. The rule holds inside
-- this result; a total of the same units in another file is not covered by it.
-- Group columns: a bucket label is the lower bound (percent points) of a 0.25 bucket: '4.25' = from 4.25 up to but not
-- including 4.50. The rates are rounded to 4 places before the bucket is chosen. Percent points = the units of the rate columns.
-- Metrics per group: n, lapse_90_count, lapse_90_rate, exchange_90_rate, cash_90_rate, death_90_rate, lapse_90_rate_av_weighted
-- (sum of OUT_OF_SURRENDER_ACCOUNT_VALUE of the units with LAPSE_90 = 1 over the sum for all units of the group; a unit with
-- no account value is in neither sum).
-- Sections: A_POPULATION; D01 .. D16 one per dimension: renewal rate, renewal minus initial rate, renewal minus the 1 year
-- Treasury yield at OOS, renewal minus the yield at the surrender charge period, surrender charge period, premium band, account
-- value, owner age at OOS, product, company, channel, qualified flag, MVA in the plan name, OOS quarter, OOS year by renewal
-- minus 1 year yield, INITIAL_ROW_NULL_CODE; COHORT one block per cohort with MIN_N or more units.
-- Result rows: about 600 for A and D01-D16 (7 per group, a small group 1) and 13 per listed cohort.

USE ROLE rl_ssdb_prod_life_annuities_analytics_pii_rw;
USE WAREHOUSE wh_ir_prod_xs;
USE DATABASE SSDB_PROD;
USE SCHEMA SSDB_PROD.LR_STRATEGY;

-- ====================================================================================================
-- PARAMETERS: the disclosure minimum.
-- ====================================================================================================
CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp13_param AS
SELECT 10 AS MIN_N;

-- ====================================================================================================
-- STEPS: one row per unit of the population with the derived group values (no key column).
-- ====================================================================================================
CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp13_base AS
SELECT
    LAPSE_90 AS L
    , EXCHANGE_90 AS X
    , CASH_90 AS C
    , DEATH_90 AS D
    , OUT_OF_SURRENDER_ACCOUNT_VALUE AS AV
    , POLICY_RENEWAL_CREDITING_RATE AS REN
    , POLICY_INITIAL_CREDITING_RATE AS INIT
    , TSY_1Y_AT_OOS AS T1
    -- the lower bound of the 0.25 bucket of the rate, of each difference (null when a term is null)
    , FLOOR(ROUND(POLICY_RENEWAL_CREDITING_RATE, 4) / 0.25) * 0.25 AS B_REN
    , FLOOR(ROUND(POLICY_RENEWAL_CREDITING_RATE - POLICY_INITIAL_CREDITING_RATE, 4) / 0.25) * 0.25 AS B_INIT
    , FLOOR(ROUND(POLICY_RENEWAL_CREDITING_RATE - TSY_1Y_AT_OOS, 4) / 0.25) * 0.25 AS B_T1
    , FLOOR(ROUND(POLICY_RENEWAL_CREDITING_RATE - TSY_AT_TERM_AT_OOS, 4) / 0.25) * 0.25 AS B_TT
    , SURRENDER_CHARGE_PERIOD AS TERM
    , PREMIUM_BAND_CD AS BAND
    -- whole years from the date of birth to the OOS date (null without a date of birth)
    , CASE
        WHEN OWNER_DATE_OF_BIRTH IS NULL THEN NULL
        ELSE DATEDIFF('year', OWNER_DATE_OF_BIRTH, POLICY_OUT_OF_SURRENDER_DATE)
            - CASE WHEN MONTH(POLICY_OUT_OF_SURRENDER_DATE) * 100 + DAY(POLICY_OUT_OF_SURRENDER_DATE) < MONTH(OWNER_DATE_OF_BIRTH) * 100 + DAY(OWNER_DATE_OF_BIRTH) THEN 1 ELSE 0 END
    END AS AGE
    , PROD_DESC_SHORT AS PROD
    , CMP_SHORT_NAME AS CMP
    , DIST_CH AS CH
    , Q_NQ_IND AS QNQ
    , CASE
        WHEN PLAN_NAME IS NULL THEN 'null'
        WHEN UPPER(PLAN_NAME) LIKE '%MVA%' THEN 'mva'
        ELSE 'no_mva'
    END AS MVA
    , POLICY_OUT_OF_SURRENDER_DATE AS OOS
    , YEAR(POLICY_OUT_OF_SURRENDER_DATE) AS OOS_Y
    , QUARTER(POLICY_OUT_OF_SURRENDER_DATE) AS OOS_Q
    , INITIAL_ROW_NULL_CODE AS NULLCODE
    , COALESCE(cohort_test, 'null') AS COH
FROM SSDB_PROD.LR_STRATEGY.nl_scratch_v3
WHERE IN_FORCE_AT_OOS = 1
    AND OOS_BEFORE_2021 = 0;

-- ====================================================================================================
-- D01 .. D16. One row per unit per dimension: the section, the group label (ITEM), the group's order, the source column(s).
--     The label of an empty value is 'null'. The order is numeric where the label is a number or a bucket.
-- ====================================================================================================
CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp13_dim AS
SELECT 'D01_RENEWAL_RATE' AS SECTION
    , CASE WHEN B_REN IS NULL THEN 'null' ELSE CAST(CAST(B_REN AS DECIMAL(10, 2)) AS VARCHAR) END AS ITEM
    , CAST(COALESCE(B_REN, 1000000) AS DOUBLE) AS SORT_KEY
    , 'POLICY_RENEWAL_CREDITING_RATE' AS COLUMN_NAME
    , L, X, C, D, AV
FROM SSDB_PROD.LR_STRATEGY.tmp13_base
UNION ALL
SELECT 'D02_RENEWAL_MINUS_INITIAL'
    , CASE WHEN B_INIT IS NULL THEN 'null' ELSE CAST(CAST(B_INIT AS DECIMAL(10, 2)) AS VARCHAR) END
    , CAST(COALESCE(B_INIT, 1000000) AS DOUBLE)
    , 'POLICY_RENEWAL_CREDITING_RATE-POLICY_INITIAL_CREDITING_RATE'
    , L, X, C, D, AV
FROM SSDB_PROD.LR_STRATEGY.tmp13_base
UNION ALL
SELECT 'D03_RENEWAL_MINUS_TSY_1Y'
    , CASE WHEN B_T1 IS NULL THEN 'null' ELSE CAST(CAST(B_T1 AS DECIMAL(10, 2)) AS VARCHAR) END
    , CAST(COALESCE(B_T1, 1000000) AS DOUBLE)
    , 'POLICY_RENEWAL_CREDITING_RATE-TSY_1Y_AT_OOS'
    , L, X, C, D, AV
FROM SSDB_PROD.LR_STRATEGY.tmp13_base
UNION ALL
SELECT 'D04_RENEWAL_MINUS_TSY_TERM'
    , CASE WHEN B_TT IS NULL THEN 'null' ELSE CAST(CAST(B_TT AS DECIMAL(10, 2)) AS VARCHAR) END
    , CAST(COALESCE(B_TT, 1000000) AS DOUBLE)
    , 'POLICY_RENEWAL_CREDITING_RATE-TSY_AT_TERM_AT_OOS'
    , L, X, C, D, AV
FROM SSDB_PROD.LR_STRATEGY.tmp13_base
UNION ALL
SELECT 'D05_SURRENDER_CHARGE_PERIOD'
    , COALESCE(CAST(TERM AS VARCHAR), 'null')
    , CAST(COALESCE(TERM, 1000000) AS DOUBLE)
    , 'SURRENDER_CHARGE_PERIOD'
    , L, X, C, D, AV
FROM SSDB_PROD.LR_STRATEGY.tmp13_base
UNION ALL
SELECT 'D06_PREMIUM_BAND_CD'
    , COALESCE(BAND, 'null')
    , CAST(0 AS DOUBLE)
    , 'PREMIUM_BAND_CD'
    , L, X, C, D, AV
FROM SSDB_PROD.LR_STRATEGY.tmp13_base
UNION ALL
SELECT 'D07_ACCOUNT_VALUE'
    , CASE
        WHEN AV IS NULL THEN '7_null'
        WHEN AV < 25000 THEN '1_lt_25k'
        WHEN AV < 50000 THEN '2_25k_to_50k'
        WHEN AV < 100000 THEN '3_50k_to_100k'
        WHEN AV < 250000 THEN '4_100k_to_250k'
        WHEN AV < 1000000 THEN '5_250k_to_1m'
        ELSE '6_1m_plus'
    END
    , CAST(0 AS DOUBLE)
    , 'OUT_OF_SURRENDER_ACCOUNT_VALUE'
    , L, X, C, D, AV
FROM SSDB_PROD.LR_STRATEGY.tmp13_base
UNION ALL
SELECT 'D08_OWNER_AGE_AT_OOS'
    , CASE
        WHEN AGE IS NULL THEN '7_null'
        WHEN AGE < 60 THEN '1_lt_60'
        WHEN AGE < 65 THEN '2_60_to_64'
        WHEN AGE < 70 THEN '3_65_to_69'
        WHEN AGE < 75 THEN '4_70_to_74'
        WHEN AGE < 80 THEN '5_75_to_79'
        ELSE '6_80_plus'
    END
    , CAST(0 AS DOUBLE)
    , 'OWNER_DATE_OF_BIRTH|POLICY_OUT_OF_SURRENDER_DATE'
    , L, X, C, D, AV
FROM SSDB_PROD.LR_STRATEGY.tmp13_base
UNION ALL
SELECT 'D09_PRODUCT'
    , COALESCE(PROD, 'null')
    , CAST(0 AS DOUBLE)
    , 'PROD_DESC_SHORT'
    , L, X, C, D, AV
FROM SSDB_PROD.LR_STRATEGY.tmp13_base
UNION ALL
SELECT 'D10_COMPANY'
    , COALESCE(CMP, 'null')
    , CAST(0 AS DOUBLE)
    , 'CMP_SHORT_NAME'
    , L, X, C, D, AV
FROM SSDB_PROD.LR_STRATEGY.tmp13_base
UNION ALL
SELECT 'D11_CHANNEL'
    , COALESCE(CH, 'null')
    , CAST(0 AS DOUBLE)
    , 'DIST_CH'
    , L, X, C, D, AV
FROM SSDB_PROD.LR_STRATEGY.tmp13_base
UNION ALL
SELECT 'D12_QUALIFIED'
    , COALESCE(QNQ, 'null')
    , CAST(0 AS DOUBLE)
    , 'Q_NQ_IND'
    , L, X, C, D, AV
FROM SSDB_PROD.LR_STRATEGY.tmp13_base
UNION ALL
SELECT 'D13_MVA'
    , MVA
    , CAST(0 AS DOUBLE)
    , 'PLAN_NAME'
    , L, X, C, D, AV
FROM SSDB_PROD.LR_STRATEGY.tmp13_base
UNION ALL
SELECT 'D14_OOS_QUARTER'
    , CAST(OOS_Y AS VARCHAR) || 'Q' || CAST(OOS_Q AS VARCHAR)
    , CAST(OOS_Y * 10 + OOS_Q AS DOUBLE)
    , 'POLICY_OUT_OF_SURRENDER_DATE'
    , L, X, C, D, AV
FROM SSDB_PROD.LR_STRATEGY.tmp13_base
UNION ALL
SELECT 'D15_OOS_YEAR_BY_RENEWAL_MINUS_TSY_1Y'
    , CAST(OOS_Y AS VARCHAR) || '|' || CASE WHEN B_T1 IS NULL THEN 'null' ELSE CAST(CAST(B_T1 AS DECIMAL(10, 2)) AS VARCHAR) END
    , CAST(OOS_Y * 1000000 + COALESCE(B_T1 * 100 + 50000, 999999) AS DOUBLE)
    , 'POLICY_OUT_OF_SURRENDER_DATE|POLICY_RENEWAL_CREDITING_RATE-TSY_1Y_AT_OOS'
    , L, X, C, D, AV
FROM SSDB_PROD.LR_STRATEGY.tmp13_base
UNION ALL
SELECT 'D16_INITIAL_ROW_NULL_CODE'
    , COALESCE(CAST(NULLCODE AS VARCHAR), 'null')
    , CAST(0 AS DOUBLE)
    , 'INITIAL_ROW_NULL_CODE'
    , L, X, C, D, AV
FROM SSDB_PROD.LR_STRATEGY.tmp13_base;

CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp13_agg AS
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
FROM SSDB_PROD.LR_STRATEGY.tmp13_dim
GROUP BY SECTION, ITEM, COLUMN_NAME;

-- The result rows of the dimensions: n always; the other metrics only for a group with MIN_N or more units.
CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp13_out_d AS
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
FROM SSDB_PROD.LR_STRATEGY.tmp13_agg A
CROSS JOIN SSDB_PROD.LR_STRATEGY.tmp13_param P
CROSS JOIN (VALUES
    ('n', 1), ('lapse_90_count', 2), ('lapse_90_rate', 3), ('exchange_90_rate', 4), ('cash_90_rate', 5), ('death_90_rate', 6)
    , ('lapse_90_rate_av_weighted', 7)
) M(METRIC, ORD)
WHERE M.ORD = 1 OR A.N >= P.MIN_N;

-- ====================================================================================================
-- COHORT. One block per cohort_test value with MIN_N or more units: the first OOS month, product, company, term (the most
--     frequent value, the lowest on a tie), initial rate, renewal rate (the most frequent value rounded to 4 places, the lowest
--     on a tie), mean 1 year yield at OOS, n and the rates. Cohorts with fewer units are only counted ('small_cohorts').
-- ====================================================================================================
CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp13_coh AS
SELECT
    COH
    , COUNT(*) AS N
    , MIN(OOS) AS OOS_MIN
    , MIN(PROD) AS PROD
    , MIN(CMP) AS CMP
    , MIN(INIT) AS INIT
    , AVG(T1) AS T1_MEAN
    , SUM(L) AS NL
    , SUM(X) AS NX
    , SUM(C) AS NC
    , SUM(D) AS ND
    , SUM(CASE WHEN AV IS NOT NULL THEN AV * L END) AS AV_L
    , SUM(AV) AS AV_ALL
FROM SSDB_PROD.LR_STRATEGY.tmp13_base
GROUP BY COH;

CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp13_mode_term AS
SELECT COH, TERM
FROM (
    SELECT COH, TERM, COUNT(*) AS N
    FROM SSDB_PROD.LR_STRATEGY.tmp13_base
    WHERE TERM IS NOT NULL
    GROUP BY COH, TERM
) T
QUALIFY ROW_NUMBER() OVER (PARTITION BY COH ORDER BY N DESC, TERM ASC) = 1;

CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp13_mode_ren AS
SELECT COH, REN4
FROM (
    SELECT COH, ROUND(REN, 4) AS REN4, COUNT(*) AS N
    FROM SSDB_PROD.LR_STRATEGY.tmp13_base
    WHERE REN IS NOT NULL
    GROUP BY COH, ROUND(REN, 4)
) T
QUALIFY ROW_NUMBER() OVER (PARTITION BY COH ORDER BY N DESC, REN4 ASC) = 1;

CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp13_out_c AS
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
    END AS VALUE
    , CAST(COALESCE(YEAR(K.OOS_MIN) * 100 + MONTH(K.OOS_MIN), 999999) AS DOUBLE) AS SORT_KEY
    , M.ORD AS ORD
FROM SSDB_PROD.LR_STRATEGY.tmp13_coh K
CROSS JOIN SSDB_PROD.LR_STRATEGY.tmp13_param P
CROSS JOIN (VALUES
    ('oos_month_min', 1, 'POLICY_OUT_OF_SURRENDER_DATE'), ('product', 2, 'PROD_DESC_SHORT'), ('company', 3, 'CMP_SHORT_NAME')
    , ('term', 4, 'SURRENDER_CHARGE_PERIOD'), ('initial_rate', 5, 'POLICY_INITIAL_CREDITING_RATE')
    , ('renewal_rate_mode', 6, 'POLICY_RENEWAL_CREDITING_RATE'), ('tsy_1y_at_oos_mean', 7, 'TSY_1Y_AT_OOS')
    , ('n', 8, 'cohort_test'), ('lapse_90_rate', 9, 'LAPSE_90'), ('exchange_90_rate', 10, 'EXCHANGE_90')
    , ('cash_90_rate', 11, 'CASH_90'), ('death_90_rate', 12, 'DEATH_90')
    , ('lapse_90_rate_av_weighted', 13, 'LAPSE_90|OUT_OF_SURRENDER_ACCOUNT_VALUE')
) M(METRIC, ORD, COLUMN_NAME)
LEFT JOIN SSDB_PROD.LR_STRATEGY.tmp13_mode_term MT ON K.COH = MT.COH
LEFT JOIN SSDB_PROD.LR_STRATEGY.tmp13_mode_ren MR ON K.COH = MR.COH
WHERE K.N >= P.MIN_N
UNION ALL
SELECT 'COHORT', 'small_cohorts', 'cohort_test', 'cohort_count', CAST(COUNT(*) AS VARCHAR), CAST(2000000 AS DOUBLE), 1
FROM SSDB_PROD.LR_STRATEGY.tmp13_coh K
CROSS JOIN SSDB_PROD.LR_STRATEGY.tmp13_param P
WHERE K.N < P.MIN_N
UNION ALL
SELECT 'COHORT', 'listed_cohorts', 'cohort_test', 'cohort_count', CAST(COUNT(*) AS VARCHAR), CAST(-1 AS DOUBLE), 1
FROM SSDB_PROD.LR_STRATEGY.tmp13_coh K
CROSS JOIN SSDB_PROD.LR_STRATEGY.tmp13_param P
WHERE K.N >= P.MIN_N;

-- ====================================================================================================
-- RESULT: everything, ordered by section then the group's order (the order columns are dropped).
-- ====================================================================================================
SELECT * EXCLUDE (SORT_KEY, ORD)
FROM (
    SELECT 'A_POPULATION' AS SECTION, 'population' AS ITEM, 'IN_FORCE_AT_OOS|OOS_BEFORE_2021' AS COLUMN_NAME, 'n' AS METRIC, CAST(COUNT(*) AS VARCHAR) AS VALUE, CAST(0 AS DOUBLE) AS SORT_KEY, 1 AS ORD
    FROM SSDB_PROD.LR_STRATEGY.tmp13_base
    UNION ALL SELECT * FROM SSDB_PROD.LR_STRATEGY.tmp13_out_d
    UNION ALL SELECT * FROM SSDB_PROD.LR_STRATEGY.tmp13_out_c
)
ORDER BY SECTION, SORT_KEY, ITEM, ORD;
