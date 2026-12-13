-- Checks of the third master build (SSDB_PROD.LR_STRATEGY.nl_scratch_v3) against the second (SSDB_PROD.LR_STRATEGY.nl_scratch_v2).
-- Read only: the only objects created are TEMPORARY tables. The USE lines are the ones sql/11_master_v3.sql runs under.
-- One Run All, one result: SECTION, ITEM, COLUMN_NAME, METRIC, VALUE (all text), ordered by section.
-- Only counts and dates come back. The key column is never selected into the result. DISCLOSURE RULE: a group with fewer than
-- MIN_N (10, set once below) policies returns its count only (no outcome counts); no sum of an amount is returned; the
-- table-wide 90-day totals are returned only when no OOS-year group is small, so a small group cannot be got back by
-- subtracting the other groups from a total. The rule holds inside this result; it does not cover a total in another file.
-- Sections: W1 reconciliation by key (in both / only v3 with its reason / only v2), W2 the pick of the units in both tables
--           (rates, band, dates, value: equal or not), W3 counts of every new column and flag, W4 Treasury (series facts,
--           nulls per column, lag of the matched series date, by surrender charge period), W5 the 90-day outcome counts by OOS year.
-- Result rows: W1 9, W2 51, W3 36, W4 about 50, W5 7 per OOS year; about 200 in all.
-- The steps read the two tables and the Treasury series (SSDB_PROD.LR_STRATEGY.TSR_YIELD_CURVE_DAILY) only. A table with 2+ rows
-- per key is reduced to one row per key (the ordering below), and the number of keys on 2+ rows is returned.
-- a = the second build's table (v2), b = the third build's table (v3). Numbers compare with tolerance 0.0001.

USE ROLE rl_ssdb_prod_life_annuities_analytics_pii_rw;
USE WAREHOUSE wh_ir_prod_xs;
USE DATABASE SSDB_PROD;
USE SCHEMA SSDB_PROD.LR_STRATEGY;

-- ====================================================================================================
-- PARAMETERS: the disclosure minimum.
-- ====================================================================================================
CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp12_param AS
SELECT 10 AS MIN_N;

-- ====================================================================================================
-- STEPS: one row per key of each table, the keys in both, the Treasury dates.
-- ====================================================================================================
CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp12_v2 AS
SELECT
    POLICY_NUM AS KEY_ID
    , COUNT(*) OVER (PARTITION BY POLICY_NUM) AS N_ROWS
    , POLICY_OUT_OF_SURRENDER_DATE AS OOS_DATE
    , PREMIUM_BAND_CD AS BAND_CD
    , MINIMUM_PREMIUM_AMT AS MIN_AMT
    , POLICY_INITIAL_CREDITING_RATE AS INIT_RATE
    , POLICY_RENEWAL_CREDITING_RATE AS REN_RATE
    , POLICY_RENEWAL_CREDITING_RATE_FIRST_HOP AS FH_RATE
    , POLICY_INITIAL_PREMIUM_AMT AS PREM_AMT
    , OUT_OF_SURRENDER_ACCOUNT_VALUE AS AV
    , IN_FORCE_AT_OOS AS IN_FORCE
    , FIRST_TERMINATION_ON_OR_AFTER_OOS_DATE AS T_DATE
FROM SSDB_PROD.LR_STRATEGY.nl_scratch_v2
QUALIFY ROW_NUMBER() OVER (
    PARTITION BY POLICY_NUM
    ORDER BY POLICY_OUT_OF_SURRENDER_DATE NULLS LAST, POLICY_RENEWAL_CREDITING_RATE NULLS LAST, POLICY_INITIAL_CREDITING_RATE NULLS LAST, POLICY_INITIAL_PREMIUM_AMT NULLS LAST, PREMIUM_BAND_CD NULLS LAST
) = 1;

CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp12_v3 AS
SELECT
    POLICY_NUM AS KEY_ID
    , COUNT(*) OVER (PARTITION BY POLICY_NUM) AS N_ROWS
    , POLICY_OUT_OF_SURRENDER_DATE AS OOS_DATE
    , POLICY_ISSUE_DATE AS ISSUE_DATE
    , SURRENDER_CHARGE_PERIOD AS TERM
    , PREMIUM_BAND_CD AS BAND_CD
    , MINIMUM_PREMIUM_AMT AS MIN_AMT
    , POLICY_INITIAL_CREDITING_RATE AS INIT_RATE
    , POLICY_RENEWAL_CREDITING_RATE AS REN_RATE
    , POLICY_RENEWAL_CREDITING_RATE_FIRST_HOP AS FH_RATE
    , POLICY_INITIAL_PREMIUM_AMT AS PREM_AMT
    , OUT_OF_SURRENDER_ACCOUNT_VALUE AS AV
    , IN_FORCE_AT_OOS AS IN_FORCE
    , FIRST_TERMINATION_ON_OR_AFTER_OOS_DATE AS T_DATE
    , INITIAL_ROW_NULL_CODE AS NULLCODE
    , OOS_BEFORE_2021 AS PRE21
    , DAYS_TO_FIRST_TERM_AFTER_OOS AS DAYS_T
    , LAPSE_90 AS L90
    , EXCHANGE_90 AS X90
    , CASH_90 AS C90
    , DEATH_90 AS D90
    , ANNUIT_90 AS A90
    , TSY_1Y_AT_OOS AS T1O
    , TSY_3Y_AT_OOS AS T3O
    , TSY_5Y_AT_OOS AS T5O
    , TSY_7Y_AT_OOS AS T7O
    , TSY_10Y_AT_OOS AS T10O
    , TSY_1Y_AT_ISSUE AS T1I
    , TSY_3Y_AT_ISSUE AS T3I
    , TSY_5Y_AT_ISSUE AS T5I
    , TSY_7Y_AT_ISSUE AS T7I
    , TSY_10Y_AT_ISSUE AS T10I
    , TSY_AT_TERM_AT_OOS AS TTERM
    , TSY_AT_TERM_INTERPOLATED AS TINT
FROM SSDB_PROD.LR_STRATEGY.nl_scratch_v3
QUALIFY ROW_NUMBER() OVER (
    PARTITION BY POLICY_NUM
    ORDER BY POLICY_OUT_OF_SURRENDER_DATE NULLS LAST, POLICY_RENEWAL_CREDITING_RATE NULLS LAST, POLICY_INITIAL_CREDITING_RATE NULLS LAST, POLICY_INITIAL_PREMIUM_AMT NULLS LAST, PREMIUM_BAND_CD NULLS LAST
) = 1;

-- Keys in both tables, the second build's values (A_) beside the third's (B_).
CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp12_both AS
SELECT
    A.KEY_ID
    , A.OOS_DATE AS A_OOS, B.OOS_DATE AS B_OOS
    , A.BAND_CD AS A_BAND, B.BAND_CD AS B_BAND
    , A.MIN_AMT AS A_MIN, B.MIN_AMT AS B_MIN
    , A.INIT_RATE AS A_INIT, B.INIT_RATE AS B_INIT
    , A.REN_RATE AS A_REN, B.REN_RATE AS B_REN
    , A.FH_RATE AS A_FH, B.FH_RATE AS B_FH
    , A.PREM_AMT AS A_PREM, B.PREM_AMT AS B_PREM
    , A.AV AS A_AV, B.AV AS B_AV
    , A.IN_FORCE AS A_IF, B.IN_FORCE AS B_IF
    , A.T_DATE AS A_TD, B.T_DATE AS B_TD
    , B.NULLCODE AS B_NC
FROM SSDB_PROD.LR_STRATEGY.tmp12_v2 A
JOIN SSDB_PROD.LR_STRATEGY.tmp12_v3 B
    ON A.KEY_ID = B.KEY_ID;

-- One row per Treasury series date with the next series date, for the lag of the matched date.
CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp12_tsyd AS
SELECT SERIES_DATE, LEAD(SERIES_DATE) OVER (ORDER BY SERIES_DATE) AS NEXT_DATE
FROM (
    SELECT DISTINCT TIME_INDEX::DATE AS SERIES_DATE
    FROM SSDB_PROD.LR_STRATEGY.TSR_YIELD_CURVE_DAILY
    WHERE TIME_INDEX IS NOT NULL
) D;

-- ====================================================================================================
-- W1. Reconciliation by key. Questions: how many keys are in both tables, only in v3 (and why), only in v2?
--     Only in v3 with INITIAL_ROW_NULL_CODE = 1 = the null-code fallback linked the unit; any other unit only in v3 is
--     'other'. Only in v2 is not expected (v3 keeps every v2 row); its count is returned as it is.
-- ====================================================================================================
CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp12_out_w1 AS
SELECT 'W1_RECONCILE' AS SECTION, 'v2' AS ITEM, 'POLICY_NUM' AS COLUMN_NAME, 'unit_count' AS METRIC, COUNT(*)::VARCHAR AS VALUE, 10 AS SORT_KEY
FROM SSDB_PROD.LR_STRATEGY.tmp12_v2
UNION ALL
SELECT 'W1_RECONCILE', 'v2', 'POLICY_NUM', 'unit_count_on_2plus_rows', COUNT(CASE WHEN N_ROWS > 1 THEN 1 END)::VARCHAR, 11
FROM SSDB_PROD.LR_STRATEGY.tmp12_v2
UNION ALL
SELECT 'W1_RECONCILE', 'v3', 'POLICY_NUM', 'unit_count', COUNT(*)::VARCHAR, 20
FROM SSDB_PROD.LR_STRATEGY.tmp12_v3
UNION ALL
SELECT 'W1_RECONCILE', 'v3', 'POLICY_NUM', 'unit_count_on_2plus_rows', COUNT(CASE WHEN N_ROWS > 1 THEN 1 END)::VARCHAR, 21
FROM SSDB_PROD.LR_STRATEGY.tmp12_v3
UNION ALL
SELECT 'W1_RECONCILE', 'in_both', 'POLICY_NUM', 'unit_count', COUNT(*)::VARCHAR, 30
FROM SSDB_PROD.LR_STRATEGY.tmp12_both
UNION ALL
SELECT 'W1_RECONCILE', 'only_v3', 'POLICY_NUM', 'unit_count', COUNT(*)::VARCHAR, 40
FROM SSDB_PROD.LR_STRATEGY.tmp12_v3 B
LEFT JOIN SSDB_PROD.LR_STRATEGY.tmp12_v2 A ON B.KEY_ID = A.KEY_ID
WHERE A.KEY_ID IS NULL
UNION ALL
SELECT 'W1_RECONCILE', 'only_v3', 'INITIAL_ROW_NULL_CODE', 'unit_count_null_code_fallback', COUNT(*)::VARCHAR, 41
FROM SSDB_PROD.LR_STRATEGY.tmp12_v3 B
LEFT JOIN SSDB_PROD.LR_STRATEGY.tmp12_v2 A ON B.KEY_ID = A.KEY_ID
WHERE A.KEY_ID IS NULL AND B.NULLCODE = 1
UNION ALL
SELECT 'W1_RECONCILE', 'only_v3', 'INITIAL_ROW_NULL_CODE', 'unit_count_other', COUNT(*)::VARCHAR, 42
FROM SSDB_PROD.LR_STRATEGY.tmp12_v3 B
LEFT JOIN SSDB_PROD.LR_STRATEGY.tmp12_v2 A ON B.KEY_ID = A.KEY_ID
WHERE A.KEY_ID IS NULL AND (B.NULLCODE IS NULL OR B.NULLCODE <> 1)
UNION ALL
SELECT 'W1_RECONCILE', 'only_v2', 'POLICY_NUM', 'unit_count', COUNT(*)::VARCHAR, 50
FROM SSDB_PROD.LR_STRATEGY.tmp12_v2 A
LEFT JOIN SSDB_PROD.LR_STRATEGY.tmp12_v3 B ON A.KEY_ID = B.KEY_ID
WHERE B.KEY_ID IS NULL;

-- ====================================================================================================
-- W2. The pick of the units in both tables. Per field: equal / different / both_null / a_null_only / b_null_only
--     (a = v2, b = v3). Expected: every field equal or both_null for every unit; 'different' is a changed pick.
--     in_both_null_code_pick = units in both whose v3 initial row has a NULL code (expected 0: they keep v2's coded row).
-- ====================================================================================================
CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp12_cmp AS
SELECT 'POLICY_INITIAL_CREDITING_RATE' AS FIELD, CASE WHEN A_INIT IS NULL AND B_INIT IS NULL THEN 'both_null' WHEN A_INIT IS NULL THEN 'a_null_only' WHEN B_INIT IS NULL THEN 'b_null_only' WHEN ABS(A_INIT - B_INIT) < 0.0001 THEN 'equal' ELSE 'different' END AS CLS
FROM SSDB_PROD.LR_STRATEGY.tmp12_both
UNION ALL
SELECT 'POLICY_RENEWAL_CREDITING_RATE', CASE WHEN A_REN IS NULL AND B_REN IS NULL THEN 'both_null' WHEN A_REN IS NULL THEN 'a_null_only' WHEN B_REN IS NULL THEN 'b_null_only' WHEN ABS(A_REN - B_REN) < 0.0001 THEN 'equal' ELSE 'different' END
FROM SSDB_PROD.LR_STRATEGY.tmp12_both
UNION ALL
SELECT 'POLICY_RENEWAL_CREDITING_RATE_FIRST_HOP', CASE WHEN A_FH IS NULL AND B_FH IS NULL THEN 'both_null' WHEN A_FH IS NULL THEN 'a_null_only' WHEN B_FH IS NULL THEN 'b_null_only' WHEN ABS(A_FH - B_FH) < 0.0001 THEN 'equal' ELSE 'different' END
FROM SSDB_PROD.LR_STRATEGY.tmp12_both
UNION ALL
SELECT 'PREMIUM_BAND_CD', CASE WHEN A_BAND IS NULL AND B_BAND IS NULL THEN 'both_null' WHEN A_BAND IS NULL THEN 'a_null_only' WHEN B_BAND IS NULL THEN 'b_null_only' WHEN A_BAND = B_BAND THEN 'equal' ELSE 'different' END
FROM SSDB_PROD.LR_STRATEGY.tmp12_both
UNION ALL
SELECT 'MINIMUM_PREMIUM_AMT', CASE WHEN A_MIN IS NULL AND B_MIN IS NULL THEN 'both_null' WHEN A_MIN IS NULL THEN 'a_null_only' WHEN B_MIN IS NULL THEN 'b_null_only' WHEN ABS(A_MIN - B_MIN) < 0.0001 THEN 'equal' ELSE 'different' END
FROM SSDB_PROD.LR_STRATEGY.tmp12_both
UNION ALL
SELECT 'POLICY_INITIAL_PREMIUM_AMT', CASE WHEN A_PREM IS NULL AND B_PREM IS NULL THEN 'both_null' WHEN A_PREM IS NULL THEN 'a_null_only' WHEN B_PREM IS NULL THEN 'b_null_only' WHEN ABS(A_PREM - B_PREM) < 0.0001 THEN 'equal' ELSE 'different' END
FROM SSDB_PROD.LR_STRATEGY.tmp12_both
UNION ALL
SELECT 'POLICY_OUT_OF_SURRENDER_DATE', CASE WHEN A_OOS IS NULL AND B_OOS IS NULL THEN 'both_null' WHEN A_OOS IS NULL THEN 'a_null_only' WHEN B_OOS IS NULL THEN 'b_null_only' WHEN A_OOS = B_OOS THEN 'equal' ELSE 'different' END
FROM SSDB_PROD.LR_STRATEGY.tmp12_both
UNION ALL
SELECT 'OUT_OF_SURRENDER_ACCOUNT_VALUE', CASE WHEN A_AV IS NULL AND B_AV IS NULL THEN 'both_null' WHEN A_AV IS NULL THEN 'a_null_only' WHEN B_AV IS NULL THEN 'b_null_only' WHEN ABS(A_AV - B_AV) < 0.0001 THEN 'equal' ELSE 'different' END
FROM SSDB_PROD.LR_STRATEGY.tmp12_both
UNION ALL
SELECT 'IN_FORCE_AT_OOS', CASE WHEN A_IF IS NULL AND B_IF IS NULL THEN 'both_null' WHEN A_IF IS NULL THEN 'a_null_only' WHEN B_IF IS NULL THEN 'b_null_only' WHEN A_IF = B_IF THEN 'equal' ELSE 'different' END
FROM SSDB_PROD.LR_STRATEGY.tmp12_both
UNION ALL
SELECT 'FIRST_TERMINATION_ON_OR_AFTER_OOS_DATE', CASE WHEN A_TD IS NULL AND B_TD IS NULL THEN 'both_null' WHEN A_TD IS NULL THEN 'a_null_only' WHEN B_TD IS NULL THEN 'b_null_only' WHEN A_TD = B_TD THEN 'equal' ELSE 'different' END
FROM SSDB_PROD.LR_STRATEGY.tmp12_both;

CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp12_out_w2 AS
SELECT 'W2_PICKS' AS SECTION, F.FIELD AS ITEM, F.FIELD AS COLUMN_NAME, 'unit_count_' || C.CLS AS METRIC, COALESCE(H.N, 0)::VARCHAR AS VALUE, F.ORD * 10 + C.ORD AS SORT_KEY
FROM (VALUES
    ('POLICY_INITIAL_CREDITING_RATE', 1), ('POLICY_RENEWAL_CREDITING_RATE', 2), ('POLICY_RENEWAL_CREDITING_RATE_FIRST_HOP', 3)
    , ('PREMIUM_BAND_CD', 4), ('MINIMUM_PREMIUM_AMT', 5), ('POLICY_INITIAL_PREMIUM_AMT', 6), ('POLICY_OUT_OF_SURRENDER_DATE', 7)
    , ('OUT_OF_SURRENDER_ACCOUNT_VALUE', 8), ('IN_FORCE_AT_OOS', 9), ('FIRST_TERMINATION_ON_OR_AFTER_OOS_DATE', 10)
) F(FIELD, ORD)
CROSS JOIN (VALUES ('equal', 1), ('different', 2), ('both_null', 3), ('a_null_only', 4), ('b_null_only', 5)) C(CLS, ORD)
LEFT JOIN (SELECT FIELD, CLS, COUNT(*) AS N FROM SSDB_PROD.LR_STRATEGY.tmp12_cmp GROUP BY FIELD, CLS) H
    ON F.FIELD = H.FIELD AND C.CLS = H.CLS
UNION ALL
SELECT 'W2_PICKS', 'in_both_null_code_pick', 'INITIAL_ROW_NULL_CODE', 'unit_count', COUNT(*)::VARCHAR, 1
FROM SSDB_PROD.LR_STRATEGY.tmp12_both
WHERE B_NC = 1;

-- ====================================================================================================
-- W3. Counts of every new column and flag in the third table (one row per key): the flag values 1 / 0 / null; the days column;
--     consistency counts. The 90-day flags are returned only when every OOS year has MIN_N or more units in force (see W5).
--     lapse_not_exchange_or_cash = a lapse that is neither flag (tran code R with distribution code 6); exchange_and_cash = both flags 1 (expected 0); outcome_set_not_in_force = an outcome column not null
--     although the unit is not in force at OOS (expected 0); outcome_null_in_force = a 90-day flag null for a unit in force
--     (expected 0); days_negative = days to the first termination below 0 (expected 0).
-- ====================================================================================================
CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp12_year AS
SELECT
    YEAR(OOS_DATE) AS YR
    , COUNT(*) AS N_ALL
    , COUNT(CASE WHEN IN_FORCE = 1 THEN 1 END) AS N_IF
    , COUNT(CASE WHEN IN_FORCE = 1 AND L90 = 1 THEN 1 END) AS N_L90
    , COUNT(CASE WHEN IN_FORCE = 1 AND X90 = 1 THEN 1 END) AS N_X90
    , COUNT(CASE WHEN IN_FORCE = 1 AND C90 = 1 THEN 1 END) AS N_C90
    , COUNT(CASE WHEN IN_FORCE = 1 AND D90 = 1 THEN 1 END) AS N_D90
    , COUNT(CASE WHEN IN_FORCE = 1 AND A90 = 1 THEN 1 END) AS N_A90
FROM SSDB_PROD.LR_STRATEGY.tmp12_v3
GROUP BY YEAR(OOS_DATE);

CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp12_flags AS
SELECT 'INITIAL_ROW_NULL_CODE' AS FLAG, COALESCE(NULLCODE::VARCHAR, 'null') AS LBL FROM SSDB_PROD.LR_STRATEGY.tmp12_v3
UNION ALL SELECT 'OOS_BEFORE_2021', COALESCE(PRE21::VARCHAR, 'null') FROM SSDB_PROD.LR_STRATEGY.tmp12_v3
UNION ALL SELECT 'IN_FORCE_AT_OOS', COALESCE(IN_FORCE::VARCHAR, 'null') FROM SSDB_PROD.LR_STRATEGY.tmp12_v3
UNION ALL SELECT 'TSY_AT_TERM_INTERPOLATED', COALESCE(TINT::VARCHAR, 'null') FROM SSDB_PROD.LR_STRATEGY.tmp12_v3
UNION ALL SELECT 'LAPSE_90', COALESCE(L90::VARCHAR, 'null') FROM SSDB_PROD.LR_STRATEGY.tmp12_v3
UNION ALL SELECT 'EXCHANGE_90', COALESCE(X90::VARCHAR, 'null') FROM SSDB_PROD.LR_STRATEGY.tmp12_v3
UNION ALL SELECT 'CASH_90', COALESCE(C90::VARCHAR, 'null') FROM SSDB_PROD.LR_STRATEGY.tmp12_v3
UNION ALL SELECT 'DEATH_90', COALESCE(D90::VARCHAR, 'null') FROM SSDB_PROD.LR_STRATEGY.tmp12_v3
UNION ALL SELECT 'ANNUIT_90', COALESCE(A90::VARCHAR, 'null') FROM SSDB_PROD.LR_STRATEGY.tmp12_v3;

CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp12_out_w3 AS
SELECT 'W3_NEW_COLUMNS' AS SECTION, F.FLAG AS ITEM, F.FLAG AS COLUMN_NAME, 'unit_count_' || C.LBL AS METRIC, COALESCE(H.N, 0)::VARCHAR AS VALUE, 100 + F.ORD * 10 + C.ORD AS SORT_KEY
FROM (VALUES
    ('INITIAL_ROW_NULL_CODE', 0, 1), ('OOS_BEFORE_2021', 0, 2), ('IN_FORCE_AT_OOS', 0, 3), ('TSY_AT_TERM_INTERPOLATED', 0, 4)
    , ('LAPSE_90', 1, 5), ('EXCHANGE_90', 1, 6), ('CASH_90', 1, 7), ('DEATH_90', 1, 8), ('ANNUIT_90', 1, 9)
) F(FLAG, GATED, ORD)
CROSS JOIN (VALUES ('1', 1), ('0', 2), ('null', 3)) C(LBL, ORD)
CROSS JOIN SSDB_PROD.LR_STRATEGY.tmp12_param P
LEFT JOIN (SELECT FLAG, LBL, COUNT(*) AS N FROM SSDB_PROD.LR_STRATEGY.tmp12_flags GROUP BY FLAG, LBL) H
    ON F.FLAG = H.FLAG AND C.LBL = H.LBL
WHERE F.GATED = 0 OR (SELECT MIN(N_IF) FROM SSDB_PROD.LR_STRATEGY.tmp12_year) >= P.MIN_N
UNION ALL
SELECT 'W3_NEW_COLUMNS', 'DAYS_TO_FIRST_TERM_AFTER_OOS', 'DAYS_TO_FIRST_TERM_AFTER_OOS', 'unit_count_' || C.LBL, COALESCE(H.N, 0)::VARCHAR, 200 + C.ORD
FROM (VALUES ('null', 1), ('negative', 2), ('0_to_90', 3), ('91_plus', 4)) C(LBL, ORD)
LEFT JOIN (
    SELECT
        CASE
            WHEN DAYS_T IS NULL THEN 'null'
            WHEN DAYS_T < 0 THEN 'negative'
            WHEN DAYS_T <= 90 THEN '0_to_90'
            ELSE '91_plus'
        END AS LBL
        , COUNT(*) AS N
    FROM SSDB_PROD.LR_STRATEGY.tmp12_v3
    GROUP BY 1
) H ON C.LBL = H.LBL
UNION ALL
SELECT 'W3_NEW_COLUMNS', 'consistency', 'LAPSE_90|EXCHANGE_90|CASH_90', 'unit_count_lapse_not_exchange_or_cash', COUNT(*)::VARCHAR, 300
FROM SSDB_PROD.LR_STRATEGY.tmp12_v3
WHERE L90 = 1 AND X90 = 0 AND C90 = 0
UNION ALL
SELECT 'W3_NEW_COLUMNS', 'consistency', 'EXCHANGE_90|CASH_90', 'unit_count_exchange_and_cash', COUNT(*)::VARCHAR, 301
FROM SSDB_PROD.LR_STRATEGY.tmp12_v3
WHERE X90 = 1 AND C90 = 1
UNION ALL
SELECT 'W3_NEW_COLUMNS', 'consistency', 'IN_FORCE_AT_OOS', 'unit_count_outcome_set_not_in_force', COUNT(*)::VARCHAR, 302
FROM SSDB_PROD.LR_STRATEGY.tmp12_v3
WHERE (IN_FORCE IS NULL OR IN_FORCE <> 1)
    AND (DAYS_T IS NOT NULL OR L90 IS NOT NULL OR X90 IS NOT NULL OR C90 IS NOT NULL OR D90 IS NOT NULL OR A90 IS NOT NULL)
UNION ALL
SELECT 'W3_NEW_COLUMNS', 'consistency', 'IN_FORCE_AT_OOS', 'unit_count_outcome_null_in_force', COUNT(*)::VARCHAR, 303
FROM SSDB_PROD.LR_STRATEGY.tmp12_v3
WHERE IN_FORCE = 1 AND (L90 IS NULL OR X90 IS NULL OR C90 IS NULL OR D90 IS NULL OR A90 IS NULL)
UNION ALL
SELECT 'W3_NEW_COLUMNS', 'consistency', 'DAYS_TO_FIRST_TERM_AFTER_OOS', 'unit_count_days_negative', COUNT(*)::VARCHAR, 304
FROM SSDB_PROD.LR_STRATEGY.tmp12_v3
WHERE DAYS_T < 0;

-- ====================================================================================================
-- W4. Treasury. series: rows, distinct dates, first and last date, dates on 2+ rows, null rows per maturity.
--     nulls: units with a null value per Treasury column of the third table. lag: days from the matched series date to the OOS
--     date / the issue date (no_series_row = no series date on or before it). by_term: units per surrender charge period
--     and how many of them have no yield at the term.
-- ====================================================================================================
CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp12_lag AS
SELECT 'oos_date' AS WHICH, CASE
        WHEN S.SERIES_DATE IS NULL THEN 'no_series_row'
        WHEN DATEDIFF('day', S.SERIES_DATE, V.OOS_DATE) = 0 THEN '0'
        WHEN DATEDIFF('day', S.SERIES_DATE, V.OOS_DATE) <= 3 THEN '1_3'
        WHEN DATEDIFF('day', S.SERIES_DATE, V.OOS_DATE) <= 7 THEN '4_7'
        ELSE '8_plus'
    END AS BKT
FROM SSDB_PROD.LR_STRATEGY.tmp12_v3 V
LEFT JOIN SSDB_PROD.LR_STRATEGY.tmp12_tsyd S
    ON V.OOS_DATE >= S.SERIES_DATE AND (S.NEXT_DATE IS NULL OR V.OOS_DATE < S.NEXT_DATE)
UNION ALL
SELECT 'issue_date', CASE
        WHEN S.SERIES_DATE IS NULL THEN 'no_series_row'
        WHEN DATEDIFF('day', S.SERIES_DATE, V.ISSUE_DATE) = 0 THEN '0'
        WHEN DATEDIFF('day', S.SERIES_DATE, V.ISSUE_DATE) <= 3 THEN '1_3'
        WHEN DATEDIFF('day', S.SERIES_DATE, V.ISSUE_DATE) <= 7 THEN '4_7'
        ELSE '8_plus'
    END
FROM SSDB_PROD.LR_STRATEGY.tmp12_v3 V
LEFT JOIN SSDB_PROD.LR_STRATEGY.tmp12_tsyd S
    ON V.ISSUE_DATE >= S.SERIES_DATE AND (S.NEXT_DATE IS NULL OR V.ISSUE_DATE < S.NEXT_DATE);

CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp12_out_w4 AS
SELECT 'W4_TREASURY' AS SECTION, 'series' AS ITEM, 'TIME_INDEX' AS COLUMN_NAME, 'row_count' AS METRIC, COUNT(*)::VARCHAR AS VALUE, 10 AS SORT_KEY
FROM SSDB_PROD.LR_STRATEGY.TSR_YIELD_CURVE_DAILY
UNION ALL
SELECT 'W4_TREASURY', 'series', 'TIME_INDEX', 'row_count_null', COUNT(CASE WHEN TIME_INDEX IS NULL THEN 1 END)::VARCHAR, 11
FROM SSDB_PROD.LR_STRATEGY.TSR_YIELD_CURVE_DAILY
UNION ALL
SELECT 'W4_TREASURY', 'series', 'TIME_INDEX', 'distinct_count', COUNT(*)::VARCHAR, 12
FROM SSDB_PROD.LR_STRATEGY.tmp12_tsyd
UNION ALL
SELECT 'W4_TREASURY', 'series', 'TIME_INDEX', 'min_date', MIN(SERIES_DATE)::VARCHAR, 13
FROM SSDB_PROD.LR_STRATEGY.tmp12_tsyd
UNION ALL
SELECT 'W4_TREASURY', 'series', 'TIME_INDEX', 'max_date', MAX(SERIES_DATE)::VARCHAR, 14
FROM SSDB_PROD.LR_STRATEGY.tmp12_tsyd
UNION ALL
SELECT 'W4_TREASURY', 'series', 'TIME_INDEX', 'date_count_on_2plus_rows', COUNT(*)::VARCHAR, 15
FROM (
    SELECT TIME_INDEX::DATE AS SERIES_DATE
    FROM SSDB_PROD.LR_STRATEGY.TSR_YIELD_CURVE_DAILY
    WHERE TIME_INDEX IS NOT NULL
    GROUP BY TIME_INDEX::DATE
    HAVING COUNT(*) > 1
) DUP
UNION ALL
SELECT 'W4_TREASURY', 'series', 'MATURITY_1Y', 'row_count_null', COUNT(CASE WHEN MATURITY_1Y IS NULL THEN 1 END)::VARCHAR, 21
FROM SSDB_PROD.LR_STRATEGY.TSR_YIELD_CURVE_DAILY
UNION ALL
SELECT 'W4_TREASURY', 'series', 'MATURITY_3Y', 'row_count_null', COUNT(CASE WHEN MATURITY_3Y IS NULL THEN 1 END)::VARCHAR, 22
FROM SSDB_PROD.LR_STRATEGY.TSR_YIELD_CURVE_DAILY
UNION ALL
SELECT 'W4_TREASURY', 'series', 'MATURITY_5Y', 'row_count_null', COUNT(CASE WHEN MATURITY_5Y IS NULL THEN 1 END)::VARCHAR, 23
FROM SSDB_PROD.LR_STRATEGY.TSR_YIELD_CURVE_DAILY
UNION ALL
SELECT 'W4_TREASURY', 'series', 'MATURITY_7Y', 'row_count_null', COUNT(CASE WHEN MATURITY_7Y IS NULL THEN 1 END)::VARCHAR, 24
FROM SSDB_PROD.LR_STRATEGY.TSR_YIELD_CURVE_DAILY
UNION ALL
SELECT 'W4_TREASURY', 'series', 'MATURITY_10Y', 'row_count_null', COUNT(CASE WHEN MATURITY_10Y IS NULL THEN 1 END)::VARCHAR, 25
FROM SSDB_PROD.LR_STRATEGY.TSR_YIELD_CURVE_DAILY
UNION ALL
SELECT 'W4_TREASURY', 'nulls', 'TSY_1Y_AT_OOS', 'unit_count_null', COUNT(CASE WHEN T1O IS NULL THEN 1 END)::VARCHAR, 101 FROM SSDB_PROD.LR_STRATEGY.tmp12_v3
UNION ALL
SELECT 'W4_TREASURY', 'nulls', 'TSY_3Y_AT_OOS', 'unit_count_null', COUNT(CASE WHEN T3O IS NULL THEN 1 END)::VARCHAR, 102 FROM SSDB_PROD.LR_STRATEGY.tmp12_v3
UNION ALL
SELECT 'W4_TREASURY', 'nulls', 'TSY_5Y_AT_OOS', 'unit_count_null', COUNT(CASE WHEN T5O IS NULL THEN 1 END)::VARCHAR, 103 FROM SSDB_PROD.LR_STRATEGY.tmp12_v3
UNION ALL
SELECT 'W4_TREASURY', 'nulls', 'TSY_7Y_AT_OOS', 'unit_count_null', COUNT(CASE WHEN T7O IS NULL THEN 1 END)::VARCHAR, 104 FROM SSDB_PROD.LR_STRATEGY.tmp12_v3
UNION ALL
SELECT 'W4_TREASURY', 'nulls', 'TSY_10Y_AT_OOS', 'unit_count_null', COUNT(CASE WHEN T10O IS NULL THEN 1 END)::VARCHAR, 105 FROM SSDB_PROD.LR_STRATEGY.tmp12_v3
UNION ALL
SELECT 'W4_TREASURY', 'nulls', 'TSY_1Y_AT_ISSUE', 'unit_count_null', COUNT(CASE WHEN T1I IS NULL THEN 1 END)::VARCHAR, 106 FROM SSDB_PROD.LR_STRATEGY.tmp12_v3
UNION ALL
SELECT 'W4_TREASURY', 'nulls', 'TSY_3Y_AT_ISSUE', 'unit_count_null', COUNT(CASE WHEN T3I IS NULL THEN 1 END)::VARCHAR, 107 FROM SSDB_PROD.LR_STRATEGY.tmp12_v3
UNION ALL
SELECT 'W4_TREASURY', 'nulls', 'TSY_5Y_AT_ISSUE', 'unit_count_null', COUNT(CASE WHEN T5I IS NULL THEN 1 END)::VARCHAR, 108 FROM SSDB_PROD.LR_STRATEGY.tmp12_v3
UNION ALL
SELECT 'W4_TREASURY', 'nulls', 'TSY_7Y_AT_ISSUE', 'unit_count_null', COUNT(CASE WHEN T7I IS NULL THEN 1 END)::VARCHAR, 109 FROM SSDB_PROD.LR_STRATEGY.tmp12_v3
UNION ALL
SELECT 'W4_TREASURY', 'nulls', 'TSY_10Y_AT_ISSUE', 'unit_count_null', COUNT(CASE WHEN T10I IS NULL THEN 1 END)::VARCHAR, 110 FROM SSDB_PROD.LR_STRATEGY.tmp12_v3
UNION ALL
SELECT 'W4_TREASURY', 'nulls', 'TSY_AT_TERM_AT_OOS', 'unit_count_null', COUNT(CASE WHEN TTERM IS NULL THEN 1 END)::VARCHAR, 111 FROM SSDB_PROD.LR_STRATEGY.tmp12_v3
UNION ALL
SELECT 'W4_TREASURY', 'lag_' || W.WHICH, CASE WHEN W.WHICH = 'oos_date' THEN 'POLICY_OUT_OF_SURRENDER_DATE' ELSE 'POLICY_ISSUE_DATE' END, 'unit_count_days_' || B.BKT, COALESCE(H.N, 0)::VARCHAR, 200 + W.ORD * 10 + B.ORD
FROM (VALUES ('oos_date', 1), ('issue_date', 2)) W(WHICH, ORD)
CROSS JOIN (VALUES ('0', 1), ('1_3', 2), ('4_7', 3), ('8_plus', 4), ('no_series_row', 5)) B(BKT, ORD)
LEFT JOIN (SELECT WHICH, BKT, COUNT(*) AS N FROM SSDB_PROD.LR_STRATEGY.tmp12_lag GROUP BY WHICH, BKT) H
    ON W.WHICH = H.WHICH AND B.BKT = H.BKT
UNION ALL
SELECT 'W4_TREASURY', 'by_term', 'SURRENDER_CHARGE_PERIOD', 'unit_count_term_' || COALESCE(TERM::VARCHAR, 'null'), COUNT(*)::VARCHAR, 300 + COALESCE(TERM, 99) * 2
FROM SSDB_PROD.LR_STRATEGY.tmp12_v3
GROUP BY TERM
UNION ALL
SELECT 'W4_TREASURY', 'by_term', 'TSY_AT_TERM_AT_OOS', 'unit_count_term_' || COALESCE(TERM::VARCHAR, 'null') || '_yield_null', COUNT(CASE WHEN TTERM IS NULL THEN 1 END)::VARCHAR, 301 + COALESCE(TERM, 99) * 2
FROM SSDB_PROD.LR_STRATEGY.tmp12_v3
GROUP BY TERM;

-- ====================================================================================================
-- W5. The 90-day outcome counts by OOS year (units in force at OOS). A year with fewer than MIN_N units in force returns
--     its two counts only. unit_count = all units of the year; in_force_unit_count = those in force at OOS.
-- ====================================================================================================
CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp12_out_w5 AS
SELECT 'W5_OUTCOME_BY_YEAR' AS SECTION, CAST(YR AS VARCHAR) AS ITEM, 'POLICY_OUT_OF_SURRENDER_DATE' AS COLUMN_NAME, M.METRIC AS METRIC
    , CAST(CASE M.METRIC
        WHEN 'unit_count' THEN N_ALL
        WHEN 'in_force_unit_count' THEN N_IF
        WHEN 'lapse_90_count' THEN N_L90
        WHEN 'exchange_90_count' THEN N_X90
        WHEN 'cash_90_count' THEN N_C90
        WHEN 'death_90_count' THEN N_D90
        WHEN 'annuit_90_count' THEN N_A90
    END AS VARCHAR) AS VALUE
    , YR * 10 + M.ORD AS SORT_KEY
FROM SSDB_PROD.LR_STRATEGY.tmp12_year
CROSS JOIN SSDB_PROD.LR_STRATEGY.tmp12_param P
CROSS JOIN (VALUES ('unit_count', 1), ('in_force_unit_count', 2), ('lapse_90_count', 3), ('exchange_90_count', 4), ('cash_90_count', 5), ('death_90_count', 6), ('annuit_90_count', 7)) M(METRIC, ORD)
WHERE M.ORD <= 2 OR N_IF >= P.MIN_N;

-- ====================================================================================================
-- RESULT: everything, ordered by section then sort key (the sort key is dropped).
-- ====================================================================================================
SELECT * EXCLUDE (SORT_KEY)
FROM (
    SELECT * FROM SSDB_PROD.LR_STRATEGY.tmp12_out_w1
    UNION ALL SELECT * FROM SSDB_PROD.LR_STRATEGY.tmp12_out_w2
    UNION ALL SELECT * FROM SSDB_PROD.LR_STRATEGY.tmp12_out_w3
    UNION ALL SELECT * FROM SSDB_PROD.LR_STRATEGY.tmp12_out_w4
    UNION ALL SELECT * FROM SSDB_PROD.LR_STRATEGY.tmp12_out_w5
)
ORDER BY SECTION, SORT_KEY, ITEM, COLUMN_NAME, METRIC;
