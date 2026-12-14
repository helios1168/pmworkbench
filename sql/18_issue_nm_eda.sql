-- New-money rate taken from observed issue rates, on the units of the fifth master table (SSDB_PROD.LR_STRATEGY.nl_scratch_v5, sql/17_master_v5.sql):
-- units in force at OOS (IN_FORCE_AT_OOS = 1) with OOS on or after 2021-01-01 (OOS_BEFORE_2021 = 0), the population of sql/13_eda.sql, sql/14_rate_gaps.sql
-- and sql/16_new_money_eda.sql. Read only: the only objects created are TEMPORARY tables. The USE lines are the ones sql/11_master_v3.sql runs under.
-- One Run All, one result: SECTION, ITEM, COLUMN_NAME, METRIC, VALUE (all text), ordered by section, then by the group's order.
-- The key column is never selected: only counts, ratios and quantiles come back. DISCLOSURE RULE: a group with fewer than MIN_N (10, set once below)
-- units (or values) returns its count n only. No sum or total of an amount or of a count of outcomes is returned: rates are ratios (decimals, 4 places),
-- and the account-value-weighted rate is a ratio of two sums that are not returned. The rule holds inside this result.
-- COMPLEMENTARY DISCLOSURE: a total and its parts, or two breakdowns of the same units, must not let a suppressed group be recovered by subtraction.
-- So a breakdown whose groups include one under MIN_N returns n only for every group of that breakdown, and a total of the same units (I6 'all') is
-- gated by the smallest group of every breakdown under it: I2 (overlaps I1) and each I6 breakdown and the I6 total. I1 and I5 are partitions with no
-- total in this result and keep the per-group rule; I0 returns counts and shares of counts only.
-- Units: percent points. NG2 = POLICY_RENEWAL_CREDITING_RATE - NM2_RATE, NG2_BAND = POLICY_RENEWAL_CREDITING_RATE - NM2_BAND_RATE, as sql/17_master_v5.sql
-- defines them; a value is null when a term is null. Bucket label = the lower bound of a 0.25 bucket ('0.25' = from 0.25 up to but not including 0.50),
-- the value rounded to 4 places first. A two-way ITEM is '<first>|<second>'. The label of an empty value is 'null'.
-- Metrics per group (I1, I2): n, lapse_90_count, lapse_90_rate, exchange_90_rate, cash_90_rate, death_90_rate, lapse_90_rate_av_weighted (sum of
-- OUT_OF_SURRENDER_ACCOUNT_VALUE of the units with LAPSE_90 = 1 over the sum for all units of the group; a unit with no account value is in neither sum),
-- the metric set of sql/16_new_money_eda.sql. Coverage metrics: n and share (a share only for a group with MIN_N or more units).
-- Sections:
--   I0A_LEVEL, I0B_LEVEL_BY_OOS_YEAR, I0C_LEVEL_BY_TERM   units by NM2_MATCH_LEVEL, by level and OOS year, by level and SURRENDER_CHARGE_PERIOD
--                                  (share = n over the population in I0A, over the OOS year in I0B, over the term in I0C)
--   I0D_ISSUE_N                    '<level>|<bucket>' of NM2_ISSUE_N, levels 1 and 2 (buckets 1, 2-4, 5-9, 10-49, 50+; share over the level's units)
--   I0E_BAND_LEVEL                 units by NM2_BAND_LEVEL
--   I1_NG2, I2_NG2_BY_OOS_YEAR     NG2 one-way (0.25 buckets) and by OOS year, with the metrics above (I2 only when every group of I2 has MIN_N or more)
--   I5_PCTL                        n, min, p10, p25, p50, p75, p90, max (continuous quantiles, 4 places; n counts the units with a value) by OOS year of
--                                  NM2_MINUS_TSY_1Y (NM2_RATE - TSY_1Y_AT_OOS), NM2_BAND_MINUS_TSY_1Y, NM2_MINUS_V4 (NM2_RATE - NEW_MONEY_RATE_AT_OOS)
--                                  and NM2_BAND_MINUS_V4 (NM2_BAND_RATE - NEW_MONEY_RATE_AT_OOS); ITEM = '<measure>|oos_year|<year>'
--   I6_EQUAL_TO_V4                 units with both NM2_RATE and NEW_MONEY_RATE_AT_OOS: n, and for a group with MIN_N or more (and no group under MIN_N in
--                                  its breakdown; for 'all', in any breakdown) equal_count and share_equal (the two rates equal after rounding to
--                                  4 places); groups: all, by OOS year, by NM2_MATCH_LEVEL
-- Not in this file (as in sql/16_new_money_eda.sql): the cohort block and the plan-linkage counts.

USE ROLE rl_ssdb_prod_life_annuities_analytics_pii_rw;
USE WAREHOUSE wh_ir_prod_xs;
USE DATABASE SSDB_PROD;
USE SCHEMA SSDB_PROD.LR_STRATEGY;

-- ====================================================================================================
-- PARAMETERS: the disclosure minimum.
-- ====================================================================================================
CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp18_param AS
SELECT 10 AS MIN_N;

-- ====================================================================================================
-- STEPS: one row per unit of the population (no key column), then the bucket of NG2 (lower bound, label, sort value, null last) and of NM2_ISSUE_N.
-- ====================================================================================================
CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp18_base AS
SELECT
    Q.*
    , CASE WHEN Q.B_NG2 IS NULL THEN 'null' ELSE CAST(CAST(Q.B_NG2 AS DECIMAL(10, 2)) AS VARCHAR) END AS LB_NG2
    , CAST(COALESCE(Q.B_NG2, 500) AS DOUBLE) AS K_NG2
FROM (
    SELECT
        V.LAPSE_90 AS L
        , V.EXCHANGE_90 AS X
        , V.CASH_90 AS C
        , V.DEATH_90 AS D
        , V.OUT_OF_SURRENDER_ACCOUNT_VALUE AS AV
        , V.NM2_RATE AS NM2
        , V.NM2_BAND_RATE AS NM2B
        , V.NEW_MONEY_RATE_AT_OOS AS NMR
        , V.NM2_RATE - V.TSY_1Y_AT_OOS AS NM2_T1
        , V.NM2_BAND_RATE - V.TSY_1Y_AT_OOS AS NM2B_T1
        , V.NM2_RATE - V.NEW_MONEY_RATE_AT_OOS AS NM2_D4
        , V.NM2_BAND_RATE - V.NEW_MONEY_RATE_AT_OOS AS NM2B_D4
        , V.NG2 AS NG2
        , V.NM2_MATCH_LEVEL AS LVL
        , V.NM2_BAND_LEVEL AS BLVL
        , V.NM2_ISSUE_N AS ISSN
        , CASE
            WHEN V.NM2_ISSUE_N >= 50 THEN 5
            WHEN V.NM2_ISSUE_N >= 10 THEN 4
            WHEN V.NM2_ISSUE_N >= 5 THEN 3
            WHEN V.NM2_ISSUE_N >= 2 THEN 2
            WHEN V.NM2_ISSUE_N >= 1 THEN 1
        END AS ISSN_K
        , V.SURRENDER_CHARGE_PERIOD AS TERM
        , YEAR(V.POLICY_OUT_OF_SURRENDER_DATE) AS OOS_Y
        , FLOOR(ROUND(V.NG2, 4) / 0.25) * 0.25 AS B_NG2
    FROM SSDB_PROD.LR_STRATEGY.nl_scratch_v5 V
    WHERE V.IN_FORCE_AT_OOS = 1
        AND V.OOS_BEFORE_2021 = 0
) Q;

-- ====================================================================================================
-- I1, I2. One row per unit per dimension: the section, the group label (ITEM), the group's order, the source column(s).
-- ====================================================================================================
CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp18_dim AS
SELECT 'I1_NG2' AS SECTION
    , LB_NG2 AS ITEM
    , K_NG2 AS SORT_KEY
    , 'POLICY_RENEWAL_CREDITING_RATE-NM2_RATE' AS COLUMN_NAME
    , 0 AS GATED
    , L, X, C, D, AV
FROM SSDB_PROD.LR_STRATEGY.tmp18_base
UNION ALL
SELECT 'I2_NG2_BY_OOS_YEAR'
    , LB_NG2 || '|' || COALESCE(CAST(OOS_Y AS VARCHAR), 'null')
    , K_NG2 * 100000 + COALESCE(OOS_Y, 99999)
    , 'NG2|POLICY_OUT_OF_SURRENDER_DATE'
    , 1
    , L, X, C, D, AV
FROM SSDB_PROD.LR_STRATEGY.tmp18_base;

CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp18_agg AS
SELECT
    SECTION
    , ITEM
    , COLUMN_NAME
    , MIN(SORT_KEY) AS SORT_KEY
    , MAX(GATED) AS GATED
    , COUNT(*) AS N
    , MIN(COUNT(*)) OVER (PARTITION BY SECTION) AS MIN_N_SECTION
    , SUM(L) AS NL
    , SUM(X) AS NX
    , SUM(C) AS NC
    , SUM(D) AS ND
    , SUM(CASE WHEN AV IS NOT NULL THEN AV * L END) AS AV_L
    , SUM(AV) AS AV_ALL
FROM SSDB_PROD.LR_STRATEGY.tmp18_dim
GROUP BY SECTION, ITEM, COLUMN_NAME;

-- The result rows of the dimensions: n always; the other metrics only for a group with MIN_N or more units, and for a gated section (I2) only when
-- every group of the section has MIN_N or more.
CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp18_out_d AS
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
FROM SSDB_PROD.LR_STRATEGY.tmp18_agg A
CROSS JOIN SSDB_PROD.LR_STRATEGY.tmp18_param P
CROSS JOIN (VALUES
    ('n', 1), ('lapse_90_count', 2), ('lapse_90_rate', 3), ('exchange_90_rate', 4), ('cash_90_rate', 5), ('death_90_rate', 6)
    , ('lapse_90_rate_av_weighted', 7)
) M(METRIC, ORD)
WHERE M.ORD = 1 OR (A.N >= P.MIN_N AND (A.GATED = 0 OR A.MIN_N_SECTION >= P.MIN_N));

-- ====================================================================================================
-- I0. Coverage. One row per group with its units (N) and the units of the group it is a share of (DEN); n always, share for N >= MIN_N.
-- ====================================================================================================
CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp18_cov AS
SELECT 'I0A_LEVEL' AS SECTION
    , COALESCE(CAST(LVL AS VARCHAR), 'null') AS ITEM
    , 'NM2_MATCH_LEVEL' AS COLUMN_NAME
    , CAST(COALESCE(LVL, 99999) AS DOUBLE) AS SORT_KEY
    , COUNT(*) AS N
    , SUM(COUNT(*)) OVER () AS DEN
FROM SSDB_PROD.LR_STRATEGY.tmp18_base
GROUP BY LVL
UNION ALL
SELECT 'I0B_LEVEL_BY_OOS_YEAR'
    , COALESCE(CAST(LVL AS VARCHAR), 'null') || '|' || COALESCE(CAST(OOS_Y AS VARCHAR), 'null')
    , 'NM2_MATCH_LEVEL|POLICY_OUT_OF_SURRENDER_DATE'
    , CAST(COALESCE(LVL, 99999) AS DOUBLE) * 100000 + COALESCE(OOS_Y, 99999)
    , COUNT(*)
    , SUM(COUNT(*)) OVER (PARTITION BY OOS_Y)
FROM SSDB_PROD.LR_STRATEGY.tmp18_base
GROUP BY LVL, OOS_Y
UNION ALL
SELECT 'I0C_LEVEL_BY_TERM'
    , COALESCE(CAST(LVL AS VARCHAR), 'null') || '|' || COALESCE(CAST(TERM AS VARCHAR), 'null')
    , 'NM2_MATCH_LEVEL|SURRENDER_CHARGE_PERIOD'
    , CAST(COALESCE(LVL, 99999) AS DOUBLE) * 100000 + COALESCE(TERM, 99999)
    , COUNT(*)
    , SUM(COUNT(*)) OVER (PARTITION BY TERM)
FROM SSDB_PROD.LR_STRATEGY.tmp18_base
GROUP BY LVL, TERM
UNION ALL
SELECT 'I0D_ISSUE_N'
    , CAST(LVL AS VARCHAR) || '|' || CASE ISSN_K WHEN 1 THEN '1' WHEN 2 THEN '2-4' WHEN 3 THEN '5-9' WHEN 4 THEN '10-49' ELSE '50+' END
    , 'NM2_MATCH_LEVEL|NM2_ISSUE_N'
    , CAST(LVL AS DOUBLE) * 100000 + ISSN_K
    , COUNT(*)
    , SUM(COUNT(*)) OVER (PARTITION BY LVL)
FROM SSDB_PROD.LR_STRATEGY.tmp18_base
WHERE LVL IN (1, 2)
    AND ISSN_K IS NOT NULL
GROUP BY LVL, ISSN_K
UNION ALL
SELECT 'I0E_BAND_LEVEL'
    , COALESCE(CAST(BLVL AS VARCHAR), 'null')
    , 'NM2_BAND_LEVEL'
    , CAST(COALESCE(BLVL, 99999) AS DOUBLE)
    , COUNT(*)
    , SUM(COUNT(*)) OVER ()
FROM SSDB_PROD.LR_STRATEGY.tmp18_base
GROUP BY BLVL;

CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp18_out_n0 AS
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
FROM SSDB_PROD.LR_STRATEGY.tmp18_cov A
CROSS JOIN SSDB_PROD.LR_STRATEGY.tmp18_param P
CROSS JOIN (VALUES ('n', 1), ('share', 2)) M(METRIC, ORD)
WHERE M.ORD = 1 OR A.N >= P.MIN_N;

-- ====================================================================================================
-- I5_PCTL. The four differences by OOS year: n (the units with a value) always; min, p10, p25, p50, p75, p90, max only for a group with MIN_N or more values.
-- ====================================================================================================
CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp18_meas AS
SELECT 'NM2_MINUS_TSY_1Y' AS MEAS, 1 AS MORD, 'NM2_RATE-TSY_1Y_AT_OOS' AS COLUMN_NAME, OOS_Y, NM2_T1 AS V
FROM SSDB_PROD.LR_STRATEGY.tmp18_base
UNION ALL
SELECT 'NM2_BAND_MINUS_TSY_1Y', 2, 'NM2_BAND_RATE-TSY_1Y_AT_OOS', OOS_Y, NM2B_T1
FROM SSDB_PROD.LR_STRATEGY.tmp18_base
UNION ALL
SELECT 'NM2_MINUS_V4', 3, 'NM2_RATE-NEW_MONEY_RATE_AT_OOS', OOS_Y, NM2_D4
FROM SSDB_PROD.LR_STRATEGY.tmp18_base
UNION ALL
SELECT 'NM2_BAND_MINUS_V4', 4, 'NM2_BAND_RATE-NEW_MONEY_RATE_AT_OOS', OOS_Y, NM2B_D4
FROM SSDB_PROD.LR_STRATEGY.tmp18_base;

CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp18_pc AS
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
FROM SSDB_PROD.LR_STRATEGY.tmp18_meas
GROUP BY MEAS, MORD, COLUMN_NAME, OOS_Y;

CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp18_out_p AS
SELECT
    'I5_PCTL' AS SECTION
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
FROM SSDB_PROD.LR_STRATEGY.tmp18_pc A
CROSS JOIN SSDB_PROD.LR_STRATEGY.tmp18_param P
CROSS JOIN (VALUES
    ('n', 1), ('min', 2), ('p10', 3), ('p25', 4), ('p50', 5), ('p75', 6), ('p90', 7), ('max', 8)
) M(METRIC, ORD)
WHERE M.ORD = 1 OR A.N >= P.MIN_N;

-- ====================================================================================================
-- I6_EQUAL_TO_V4. Units with both NM2_RATE and NEW_MONEY_RATE_AT_OOS; EQ = 1 when the two rates are equal after rounding to 4 places.
-- BRK = the breakdown of the group; the counts of a group are shown only when no group of its breakdown (for 'all': of any breakdown) is under MIN_N.
-- ====================================================================================================
CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp18_eq AS
SELECT 'all' AS ITEM, 'all' AS BRK, CAST(0 AS DOUBLE) AS SORT_KEY, COUNT(*) AS N, SUM(EQ) AS NEQ
FROM (
    SELECT CASE WHEN ROUND(NM2, 4) = ROUND(NMR, 4) THEN 1 ELSE 0 END AS EQ
    FROM SSDB_PROD.LR_STRATEGY.tmp18_base
    WHERE NM2 IS NOT NULL AND NMR IS NOT NULL
) T
UNION ALL
SELECT 'oos_year|' || COALESCE(CAST(OOS_Y AS VARCHAR), 'null'), 'oos_year', CAST(100000 + COALESCE(OOS_Y, 99999) AS DOUBLE), COUNT(*), SUM(EQ)
FROM (
    SELECT OOS_Y, CASE WHEN ROUND(NM2, 4) = ROUND(NMR, 4) THEN 1 ELSE 0 END AS EQ
    FROM SSDB_PROD.LR_STRATEGY.tmp18_base
    WHERE NM2 IS NOT NULL AND NMR IS NOT NULL
) T
GROUP BY OOS_Y
UNION ALL
SELECT 'level|' || CAST(LVL AS VARCHAR), 'level', CAST(200000 + LVL AS DOUBLE), COUNT(*), SUM(EQ)
FROM (
    SELECT LVL, CASE WHEN ROUND(NM2, 4) = ROUND(NMR, 4) THEN 1 ELSE 0 END AS EQ
    FROM SSDB_PROD.LR_STRATEGY.tmp18_base
    WHERE NM2 IS NOT NULL AND NMR IS NOT NULL
) T
GROUP BY LVL;

CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp18_out_e AS
SELECT
    'I6_EQUAL_TO_V4' AS SECTION
    , A.ITEM AS ITEM
    , 'NM2_RATE|NEW_MONEY_RATE_AT_OOS' AS COLUMN_NAME
    , M.METRIC AS METRIC
    , CASE M.METRIC
        WHEN 'n' THEN CAST(A.N AS VARCHAR)
        WHEN 'equal_count' THEN CAST(A.NEQ AS VARCHAR)
        WHEN 'share_equal' THEN CAST(CAST(ROUND(A.NEQ * 1.0 / A.N, 4) AS DECIMAL(10, 4)) AS VARCHAR)
    END AS VALUE
    , A.SORT_KEY AS SORT_KEY
    , M.ORD AS ORD
FROM (
    SELECT
        E.*
        , CASE WHEN E.BRK = 'all' THEN MIN(E.N) OVER () ELSE MIN(E.N) OVER (PARTITION BY E.BRK) END AS MIN_N_BRK
    FROM SSDB_PROD.LR_STRATEGY.tmp18_eq E
) A
CROSS JOIN SSDB_PROD.LR_STRATEGY.tmp18_param P
CROSS JOIN (VALUES ('n', 1), ('equal_count', 2), ('share_equal', 3)) M(METRIC, ORD)
WHERE M.ORD = 1 OR (A.N >= P.MIN_N AND A.MIN_N_BRK >= P.MIN_N);

-- ====================================================================================================
-- RESULT: everything, ordered by section then the group's order (the order columns are dropped).
-- ====================================================================================================
SELECT * EXCLUDE (SORT_KEY, ORD)
FROM (
    SELECT * FROM SSDB_PROD.LR_STRATEGY.tmp18_out_n0
    UNION ALL SELECT * FROM SSDB_PROD.LR_STRATEGY.tmp18_out_d
    UNION ALL SELECT * FROM SSDB_PROD.LR_STRATEGY.tmp18_out_p
    UNION ALL SELECT * FROM SSDB_PROD.LR_STRATEGY.tmp18_out_e
)
ORDER BY SECTION, SORT_KEY, ITEM, ORD;
