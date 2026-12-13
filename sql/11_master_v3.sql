-- Master build, v3. Writes a NEW table (SSDB_PROD.LR_STRATEGY.nl_scratch_v3); the tables the earlier builds wrote
-- (SSDB_PROD.LR_STRATEGY.nl_scratch, SSDB_PROD.LR_STRATEGY.nl_scratch_v2) are never touched.
-- One Run All, one result: SECTION, ITEM, COLUMN_NAME, METRIC, VALUE (all text): counts and dates only.
-- Same population, filters, joins and columns as the second build (sql/10_master_build.sql), except the changes marked `-- v3:`
-- (each with its reason). v3 adds columns and flags only; no row is filtered out that v2 kept, and a unit with a coded initial
-- rate row gets exactly the row v2 picked. Lines marked `-- v2:` are carried over unchanged from the second build.
-- v3 changes: (a) initial rate rows with a NULL code are a fallback for units with no coded qualifying row; (b) outcome columns of
-- the first termination on or after the OOS date; (c) Treasury par yields as of the OOS date and the issue date; (d) a flag for OOS
-- before 2021-01-01.
-- The key column is never returned: only a count of it. OOS date = issue date plus the hold years of the product.

USE ROLE rl_ssdb_prod_life_annuities_analytics_pii_rw;
USE WAREHOUSE wh_ir_prod_xs;
USE DATABASE SSDB_PROD;
USE SCHEMA SSDB_PROD.LR_STRATEGY;

-- ====================================================================================================
-- STEPS (temporary tables): parameters, rate rows, the follow-on chain, the Treasury series.
-- ====================================================================================================

-- v2: the cut date is computed from the data (feed end), not typed in; 90 is the follow-up window in days.
CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp11_param AS
SELECT
    MAX(TRY_TO_DATE(DSHIR_EFFECTIVE_DATE::VARCHAR, 'YYYYMMDD')) AS FEED_DATE
    , 90 AS HORIZON_DAYS
FROM IR_PROD.OASYS.DATASHIR
WHERE DSHIR_FUNCTION = 'TRM';

-- Rate table rows. LINK_N = the consolidated-item link as a number once (null when blank or not a number).
-- v2: band minimums changed (code 'U' now 0, code 'O' 100000, code 'E' 250000; code 'D' removed, other codes stay 0):
--     the old minimum for 'U' left out valid small deposits. Also carries the consolidation date and the band column.
CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp11_rr AS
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
    -- v2: TRY_TO_NUMBER replaces the original's implicit cast: an invalid link becomes NULL instead of failing the run.
    , TRY_TO_NUMBER(DSPER_PROJ_CONSLD_ITEM::VARCHAR) AS LINK_N
    , TRY_TO_DATE(DSPER_PROJ_CONSLD_DATE::VARCHAR, 'YYYYMMDD') AS DSPER_PROJ_CONSLD_DATE
    , DSPER_PROJ_PREM_BAND
FROM IR_PROD.OASYS.DATASPER;

-- v2: follow-on chain. Seeds = follow-on rows linked from any initial row; each next hop = the row whose item equals
--     the previous row's link; depth cap 10 (also stops a loop). The first build read the first hop only.
CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp11_chain AS
WITH RECURSIVE CH (CO, CD, ROOT_LINK, HOP, ITEM, EFF_D, END_D, CUR, NEXT_LINK) AS (
    SELECT
        F.DSPER_REC_COMPANY, F.DSPER_REC_CODE, S.LINK_N, CAST(1 AS INTEGER), F.DSPER_REC_ITEM, F.DSPER_PROJ_EFF_DATE, F.DSPER_PROJ_END_DATE, F.DSPER_PROJ_CURRENT, F.LINK_N
    FROM (
        SELECT DISTINCT DSPER_REC_COMPANY, DSPER_REC_CODE, LINK_N
        FROM SSDB_PROD.LR_STRATEGY.tmp11_rr
        -- v3: NULL-code initial rows seed chains too (a unit that falls back to one needs its chain); a seed is a distinct
        --     (company, code, link), so the chains of units that already have a coded row are the same as in v2.
        WHERE DSPER_PROJ_CODE IS DISTINCT FROM 'C' AND LINK_N IS NOT NULL
    ) S
    JOIN SSDB_PROD.LR_STRATEGY.tmp11_rr F
        ON S.DSPER_REC_COMPANY = F.DSPER_REC_COMPANY
            AND S.DSPER_REC_CODE = F.DSPER_REC_CODE
            AND S.LINK_N = F.DSPER_REC_ITEM
            AND F.DSPER_PROJ_CODE = 'C'
    UNION ALL
    SELECT
        C.CO, C.CD, C.ROOT_LINK, C.HOP + 1, F.DSPER_REC_ITEM, F.DSPER_PROJ_EFF_DATE, F.DSPER_PROJ_END_DATE, F.DSPER_PROJ_CURRENT, F.LINK_N
    FROM CH C
    JOIN SSDB_PROD.LR_STRATEGY.tmp11_rr F
        ON C.CO = F.DSPER_REC_COMPANY
            AND C.CD = F.DSPER_REC_CODE
            AND C.NEXT_LINK = F.DSPER_REC_ITEM
            AND F.DSPER_PROJ_CODE = 'C'
    WHERE C.HOP < 10
)
SELECT * FROM CH;

-- v3: Treasury par yields (percent), one row per calendar date, with the last known value of each maturity on or before the
--     date (a maturity with no value that day carries the previous one forward, column by column) and the next series date,
--     so a date maps to exactly one row: SERIES_DATE <= date < NEXT_DATE (NEXT_DATE null on the last row).
--     G_<m> counts the non-null values up to the row: a row and the null rows after it share a group, and the group's
--     one value is the carried value. A date before the first series date matches no row (null yields).
--     If the series has two rows for one date, the larger value per maturity is kept (counted in sql/12_v3_checks.sql).
CREATE OR REPLACE TEMPORARY TABLE SSDB_PROD.LR_STRATEGY.tmp11_tsy AS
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
-- THE TABLE
-- ====================================================================================================
CREATE OR REPLACE TABLE SSDB_PROD.LR_STRATEGY.nl_scratch_v3 AS
WITH
-- ============================================================
-- 1. POPULATION
-- ============================================================
POP AS (
    SELECT
        POL.POLICY_NUM
        , POL.CMP_SHORT_NAME
        , POL.Q_NQ_IND
        , POL.REPLACEMENT_POLICY
        , PROD.PRODUCT_LINE_DESC
        , CASE
            WHEN UPPER(POL.GMWB_OPT_DESC) LIKE '%INC%'
              OR UPPER(POL.GMWB_OPT_DESC) LIKE '%LIP%'
              OR POL.GLWB_AVAIL_DATE IS NOT NULL THEN 'GLB'
            ELSE 'NO GLB'
          END AS GLB_IND
        , PROD.PROD_DESC_SHORT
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
),

-- ============================================================
-- 2. SOURCE TABLES: ONE ROW PER KEY
-- ============================================================
OA_SRC AS (
    WITH
    -- Issue transaction, one row per key.
    -- v2: ties on date and item broken by the remaining columns, so the pick is the same every run.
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
    -- All termination rows, with the fields the outcome columns need.
    TRM_ALL AS (
        SELECT
            DSHIR_REC_POL_NUMB AS KEY_ID
            , TRY_TO_DATE(DSHIR_EFFECTIVE_DATE::VARCHAR, 'YYYYMMDD') AS TRM_DATE
            , DSHIR_REC_ITEM AS ITEM
            , DSHIR_TRAN_CODE AS TRAN_CD
            , DSHIR_DISTRIBUTION_CODE AS DIST_CD
            , DSHIR_ACCUM_VAL_AFT AS VAL_AFT
        FROM IR_PROD.OASYS.DATASHIR
        WHERE DSHIR_FUNCTION = 'TRM'
    ),
    -- v2: the first termination row per key: earliest date, then lowest item (then the code fields), so ties cannot
    --     change the pick. The first build joined every termination row and kept an arbitrary one.
    --     N_UNDATED = termination rows of the key whose date does not parse.
    TRM_FIRST AS (
        SELECT
            KEY_ID
            , TRM_DATE
            , SUM(CASE WHEN TRM_DATE IS NULL THEN 1 ELSE 0 END) OVER (PARTITION BY KEY_ID) AS N_UNDATED
        FROM TRM_ALL
        QUALIFY ROW_NUMBER() OVER (
            PARTITION BY KEY_ID
            ORDER BY TRM_DATE ASC NULLS LAST, ITEM ASC NULLS LAST, TRAN_CD ASC NULLS LAST, DIST_CD ASC NULLS LAST, VAL_AFT ASC NULLS LAST
        ) = 1
    ),
    DET AS (
        SELECT
            DSMAR_REC_POL_NUMB
            , DSMAR_SYSTEM_ID
            , DSMAR_REC_COMPANY
            , DSMAR_PLAN
            , DSMAR_ISSUE_AGE
            , DSMAR_STATE
            , TRY_TO_DATE(DSMAR_DATE_OF_BIRTH::VARCHAR, 'YYYYMMDD') AS DSMAR_DATE_OF_BIRTH
        FROM IR_PROD.OASYS.DATASMAR
    ),
    -- Hold period per product: the index of the first zero in the 17-step schedule.
    PROD_DET AS (
        SELECT
            DSPLR_REC_COMPANY
            , DSPLR_REC_PLAN
            , DSPLR_PLAN_TITLE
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
    ),
    -- One row per key: issue + details + product + the initial rate row.
    OA_BASE AS (
        SELECT
            ISS.DSHIR_REC_POL_NUMB AS POLICY_NUM
            , ISS.DSHIR_EFFECTIVE_DATE AS POLICY_ISSUE_DATE
            , DATEADD(YEAR, PROD_DET.SURRENDER_CHARGE_PERIOD, ISS.DSHIR_EFFECTIVE_DATE) AS POLICY_OUT_OF_SURRENDER_DATE
            -- v2: holds the first termination date (any); the name is kept so code reading it still works.
            , TRM.TRM_DATE AS POLICY_LAPSE_DATE
            , TRM.N_UNDATED
            , DET.DSMAR_ISSUE_AGE AS OWNER_ISSUE_AGE
            , DET.DSMAR_DATE_OF_BIRTH AS OWNER_DATE_OF_BIRTH
            , DET.DSMAR_STATE AS OWNER_STATE
            , DET.DSMAR_SYSTEM_ID AS ADMIN_SYS
            , DET.DSMAR_REC_COMPANY AS ISSUING_COMPANY
            , PROD_DET.DSPLR_PLAN_TITLE AS PLAN_NAME
            , DET.DSMAR_PLAN AS PLAN_CD
            , PROD_DET.SURRENDER_CHARGE_PERIOD
            , RATES.DSPER_PROJ_CODE AS PREMIUM_BAND_CD
            -- v3: 1 = the chosen initial row has a NULL code (the fallback), 0 = a coded row.
            , CASE WHEN RATES.DSPER_PROJ_CODE IS NULL THEN 1 ELSE 0 END AS INITIAL_ROW_NULL_CODE
            , RATES.MINIMUM_PREMIUM_AMT
            , RATES.DSPER_PROJ_EFF_DATE AS PLAN_RATE_START_DATE
            , RATES.DSPER_PROJ_END_DATE AS PLAN_RATE_END_DATE
            , ISS.DSHIR_RATE_EFF_DATE AS POLICY_RATE_EFFECTIVE_DATE
            , ISS.DSHIR_INT_RATE AS POLICY_INITIAL_CREDITING_RATE
            , ISS.DSHIR_PRN_DEPOSIT AS POLICY_INITIAL_PREMIUM_AMT
            -- v2: carried from the chosen initial row.
            , RATES.DSPER_PROJ_CONSLD_DATE
            , RATES.DSPER_PROJ_PREM_BAND
            -- the chosen initial row's key into the chain
            , RATES.DSPER_REC_COMPANY AS CO
            , RATES.DSPER_REC_CODE AS CD
            , RATES.LINK_N
        FROM ISS
        LEFT JOIN TRM_FIRST TRM
            ON ISS.DSHIR_REC_POL_NUMB = TRM.KEY_ID
        JOIN DET
            ON ISS.DSHIR_REC_POL_NUMB = DET.DSMAR_REC_POL_NUMB
        JOIN PROD_DET
            ON DET.DSMAR_REC_COMPANY = PROD_DET.DSPLR_REC_COMPANY
            AND DET.DSMAR_PLAN = PROD_DET.DSPLR_REC_PLAN
        JOIN SSDB_PROD.LR_STRATEGY.tmp11_rr RATES
            ON DET.DSMAR_REC_COMPANY = RATES.DSPER_REC_COMPANY
            AND DET.DSMAR_PLAN = RATES.DSPER_REC_CODE
            AND RATES.DSPER_PROJ_EFF_DATE IS NOT NULL
            AND ISS.DSHIR_RATE_EFF_DATE BETWEEN RATES.DSPER_PROJ_EFF_DATE AND RATES.DSPER_PROJ_END_DATE
            AND ISS.DSHIR_PRN_DEPOSIT >= RATES.MINIMUM_PREMIUM_AMT
            -- v2: follow-on rows (code 'C') never join as initial rates.
            -- v3: rows with a NULL code join as candidates (`<> 'C'` is not true for a NULL); the pick below prefers a coded row.
            AND RATES.DSPER_PROJ_CODE IS DISTINCT FROM 'C'
        -- Keep only the highest band the key qualifies for.
        -- v2: ties on band minimum and start date broken by end date, item, then link and every other carried field
        --     (last keys, fixed direction, nulls last), so the row is the same whatever the row order.
        -- v3: first key = coded rows before NULL-code rows, so a NULL-code row is picked only when the unit has no coded
        --     qualifying row; among coded rows the order below is v2's, so those units get v2's pick.
        QUALIFY ROW_NUMBER() OVER (
            PARTITION BY ISS.DSHIR_REC_POL_NUMB
            ORDER BY CASE WHEN RATES.DSPER_PROJ_CODE IS NULL THEN 1 ELSE 0 END ASC
                , RATES.MINIMUM_PREMIUM_AMT DESC, RATES.DSPER_PROJ_EFF_DATE DESC, RATES.DSPER_PROJ_END_DATE DESC NULLS LAST, RATES.DSPER_REC_ITEM DESC NULLS LAST
                , RATES.LINK_N DESC NULLS LAST, RATES.DSPER_PROJ_CODE DESC NULLS LAST, RATES.DSPER_PROJ_CONSLD_DATE DESC NULLS LAST, RATES.DSPER_PROJ_PREM_BAND DESC NULLS LAST
        ) = 1
    ),
    -- v2: first termination row on or after the OOS date (same tie rule as TRM_FIRST).
    TRM_OOS AS (
        SELECT B.POLICY_NUM AS KEY_ID, T.TRM_DATE, T.TRAN_CD, T.DIST_CD, T.VAL_AFT
        FROM OA_BASE B
        JOIN TRM_ALL T
            ON B.POLICY_NUM = T.KEY_ID
            AND T.TRM_DATE >= B.POLICY_OUT_OF_SURRENDER_DATE
        QUALIFY ROW_NUMBER() OVER (
            PARTITION BY B.POLICY_NUM
            ORDER BY T.TRM_DATE ASC, T.ITEM ASC NULLS LAST, T.TRAN_CD ASC NULLS LAST, T.DIST_CD ASC NULLS LAST, T.VAL_AFT ASC NULLS LAST
        ) = 1
    ),
    -- v2: the chain rows of each key's chosen initial row; HOLDS = the OOS date is inside the row's
    --     window (a missing end date counts as open; a missing start date never holds).
    OA_CH AS (
        SELECT
            B.POLICY_NUM AS KEY_ID
            , CH.HOP
            , CH.ITEM
            , CH.EFF_D
            , CH.CUR
            , CASE
                WHEN CH.EFF_D IS NOT NULL AND CH.EFF_D <= B.POLICY_OUT_OF_SURRENDER_DATE AND (CH.END_D IS NULL OR B.POLICY_OUT_OF_SURRENDER_DATE <= CH.END_D) THEN 1
                ELSE 0
            END AS HOLDS
        FROM OA_BASE B
        JOIN SSDB_PROD.LR_STRATEGY.tmp11_chain CH
            ON B.CO = CH.CO
            AND B.CD = CH.CD
            AND B.LINK_N = CH.ROOT_LINK
    ),
    -- v2: first hop (rate and chain length) and the lowest hop that holds the date; ties broken by later start, then item.
    CH_FIRST AS (
        SELECT KEY_ID, CUR AS FIRST_CUR, MAX(HOP) OVER (PARTITION BY KEY_ID) AS HOPS
        FROM OA_CH
        QUALIFY ROW_NUMBER() OVER (
            PARTITION BY KEY_ID ORDER BY HOP ASC, EFF_D DESC NULLS LAST, ITEM ASC NULLS LAST, CUR ASC NULLS LAST
        ) = 1
    ),
    CH_HOLD AS (
        SELECT KEY_ID, HOP AS HOLD_HOP, CUR AS HOLD_CUR
        FROM OA_CH
        WHERE HOLDS = 1
        QUALIFY ROW_NUMBER() OVER (
            PARTITION BY KEY_ID ORDER BY HOP ASC, EFF_D DESC NULLS LAST, ITEM ASC NULLS LAST, CUR ASC NULLS LAST
        ) = 1
    )
    SELECT
        B.POLICY_NUM
        , B.POLICY_ISSUE_DATE
        , B.POLICY_OUT_OF_SURRENDER_DATE
        , B.POLICY_LAPSE_DATE
        , B.OWNER_ISSUE_AGE
        , B.OWNER_DATE_OF_BIRTH
        , B.OWNER_STATE
        , B.ADMIN_SYS
        , B.ISSUING_COMPANY
        , B.PLAN_NAME
        , B.PLAN_CD
        , B.SURRENDER_CHARGE_PERIOD
        , B.PREMIUM_BAND_CD
        , B.INITIAL_ROW_NULL_CODE
        , B.MINIMUM_PREMIUM_AMT
        , B.PLAN_RATE_START_DATE
        , B.PLAN_RATE_END_DATE
        , B.POLICY_RATE_EFFECTIVE_DATE
        , B.POLICY_INITIAL_CREDITING_RATE
        -- v2: the rate on the chain row that holds the OOS date (its own NULL stays NULL); if no row holds it, the first hop (flag below).
        --     Divided by 100 to match the initial rate's units, as the first build did.
        , CASE WHEN H.KEY_ID IS NOT NULL THEN H.HOLD_CUR ELSE F.FIRST_CUR END / 100 AS POLICY_RENEWAL_CREDITING_RATE
        -- v2: the first-hop rate alone, for comparison with the line above.
        , F.FIRST_CUR / 100 AS POLICY_RENEWAL_CREDITING_RATE_FIRST_HOP
        -- v2: rows in the chain (0 = no chain), hop number of the row used (null = fallback), and 1 = no chain row holds the date.
        , COALESCE(F.HOPS, 0) AS RENEWAL_CHAIN_HOPS
        , H.HOLD_HOP AS RENEWAL_HOP_USED
        , CASE WHEN H.KEY_ID IS NULL THEN 1 ELSE 0 END AS RENEWAL_NO_OOS_ROW_FLAG
        , B.POLICY_INITIAL_PREMIUM_AMT
        , B.DSPER_PROJ_CONSLD_DATE
        , B.DSPER_PROJ_PREM_BAND
        , PARAM.FEED_DATE AS TRANSACTION_FEED_DATE
        , PARAM.HORIZON_DAYS
        -- v2: first termination on or after the OOS date.
        , TOS.TRM_DATE AS FIRST_TERMINATION_ON_OR_AFTER_OOS_DATE
        , TOS.TRAN_CD AS FIRST_TERMINATION_ON_OR_AFTER_OOS_TRAN_CODE
        , TOS.DIST_CD AS FIRST_TERMINATION_ON_OR_AFTER_OOS_DIST_CODE
        , TOS.VAL_AFT AS FIRST_TERMINATION_ON_OR_AFTER_OOS_ACCUM_VAL_AFT
        -- v2: 1 = no termination before the OOS date; 0 = one before; null = a termination row has no usable date.
        , CASE
            WHEN B.POLICY_LAPSE_DATE < B.POLICY_OUT_OF_SURRENDER_DATE THEN 0
            WHEN B.N_UNDATED > 0 THEN NULL
            ELSE 1
        END AS IN_FORCE_AT_OOS
        -- v3: whole days from the OOS date to the first termination on or after it (null when there is none); the outcome
        --     columns in the final select blank it unless the unit is in force at OOS.
        , DATEDIFF('day', B.POLICY_OUT_OF_SURRENDER_DATE, TOS.TRM_DATE) AS DAYS_FIRST_TERM_RAW
        -- v3: Treasury par yields (percent), last known value on or before the date, at the OOS date and at the issue date.
        , TSO.Y1 AS TSY_1Y_AT_OOS
        , TSO.Y3 AS TSY_3Y_AT_OOS
        , TSO.Y5 AS TSY_5Y_AT_OOS
        , TSO.Y7 AS TSY_7Y_AT_OOS
        , TSO.Y10 AS TSY_10Y_AT_OOS
        , TSI.Y1 AS TSY_1Y_AT_ISSUE
        , TSI.Y3 AS TSY_3Y_AT_ISSUE
        , TSI.Y5 AS TSY_5Y_AT_ISSUE
        , TSI.Y7 AS TSY_7Y_AT_ISSUE
        , TSI.Y10 AS TSY_10Y_AT_ISSUE
        -- v3: the yield at the OOS date for the maturity equal to the surrender charge period: 3, 5, 7 and 10 as they are;
        --     4 = the middle of the 3 and 5 year yields, 6 = the middle of the 5 and 7 year yields; any other period is null.
        , CASE B.SURRENDER_CHARGE_PERIOD
            WHEN 3 THEN TSO.Y3
            WHEN 5 THEN TSO.Y5
            WHEN 7 THEN TSO.Y7
            WHEN 10 THEN TSO.Y10
            WHEN 4 THEN (TSO.Y3 + TSO.Y5) / 2
            WHEN 6 THEN (TSO.Y5 + TSO.Y7) / 2
        END AS TSY_AT_TERM_AT_OOS
        -- v3: 1 = the line above is a middle value (period 4 or 6), 0 = a yield of the matching maturity, null = no value for the period.
        , CASE
            WHEN B.SURRENDER_CHARGE_PERIOD IN (4, 6) THEN 1
            WHEN B.SURRENDER_CHARGE_PERIOD IN (3, 5, 7, 10) THEN 0
        END AS TSY_AT_TERM_INTERPOLATED
    FROM OA_BASE B
    LEFT JOIN TRM_OOS TOS
        ON B.POLICY_NUM = TOS.KEY_ID
    LEFT JOIN CH_FIRST F
        ON B.POLICY_NUM = F.KEY_ID
    LEFT JOIN CH_HOLD H
        ON B.POLICY_NUM = H.KEY_ID
    -- v3: one Treasury row per date (SERIES_DATE <= date < NEXT_DATE), for the OOS date and for the issue date.
    LEFT JOIN SSDB_PROD.LR_STRATEGY.tmp11_tsy TSO
        ON B.POLICY_OUT_OF_SURRENDER_DATE >= TSO.SERIES_DATE
        AND (TSO.NEXT_DATE IS NULL OR B.POLICY_OUT_OF_SURRENDER_DATE < TSO.NEXT_DATE)
    LEFT JOIN SSDB_PROD.LR_STRATEGY.tmp11_tsy TSI
        ON B.POLICY_ISSUE_DATE >= TSI.SERIES_DATE
        AND (TSI.NEXT_DATE IS NULL OR B.POLICY_ISSUE_DATE < TSI.NEXT_DATE)
    CROSS JOIN SSDB_PROD.LR_STRATEGY.tmp11_param PARAM
),

-- ============================================================
-- 3. MONTHLY SNAPSHOTS FOR THE POPULATION, ONE ROW PER KEY PER SNAPSHOT DATE
-- ============================================================
ASSET_M AS (
    SELECT
        ASSET.POLICY_NUM
        , ASSET.RESERVE_VALUATION_DTE AS SNAP_DATE
        , SUM(ASSET.TOTAL_CASH_VALUE) AS CASH_VAL
    FROM LIFE_PROD.LIF_MURKYLAKE.ASSET_INFO ASSET
    WHERE EXISTS (
        SELECT 1
        FROM POP PH
        WHERE PH.POLICY_NUM = ASSET.POLICY_NUM
    )
    GROUP BY
        ASSET.POLICY_NUM
        , ASSET.RESERVE_VALUATION_DTE
),

-- ============================================================
-- 4. SALES: ONE ROW PER KEY
-- ============================================================
-- v2: no change to the pick: rows that tie on both ordering columns have identical selected values.
DIST AS (
    SELECT
        POLICY_NO
        , DIST_CH
        , CONSOL_BROKER_NM
    FROM SSDB_PROD.LR_STRATEGY.CRBG_BASE_SALES_POLICYLEVEL
    QUALIFY ROW_NUMBER() OVER (PARTITION BY POLICY_NO ORDER BY DIST_CH, CONSOL_BROKER_NM) = 1
)

-- ============================================================
-- FINAL: POPULATION -> SOURCE TABLES -> VALUE AT THE LATEST SNAPSHOT ON OR BEFORE THE OOS DATE
-- ============================================================
SELECT
    PH.POLICY_NUM
    , PH.CMP_SHORT_NAME
    , PH.Q_NQ_IND
    , PH.REPLACEMENT_POLICY
    , PH.PRODUCT_LINE_DESC
    , PH.PROD_DESC_SHORT
    , PH.GLB_IND
    , DIST.DIST_CH
    , DIST.CONSOL_BROKER_NM
    , OA.POLICY_ISSUE_DATE
    , OA.POLICY_OUT_OF_SURRENDER_DATE
    , OA.POLICY_LAPSE_DATE
    , OA.OWNER_ISSUE_AGE
    , OA.OWNER_DATE_OF_BIRTH
    , OA.OWNER_STATE
    , OA.ADMIN_SYS
    , OA.ISSUING_COMPANY
    , OA.PLAN_NAME
    , OA.PLAN_CD
    , OA.SURRENDER_CHARGE_PERIOD
    , OA.PREMIUM_BAND_CD
    , OA.INITIAL_ROW_NULL_CODE
    , OA.MINIMUM_PREMIUM_AMT
    , OA.PLAN_RATE_START_DATE
    , OA.PLAN_RATE_END_DATE
    , OA.POLICY_RATE_EFFECTIVE_DATE
    , OA.POLICY_INITIAL_CREDITING_RATE*100 POLICY_INITIAL_CREDITING_RATE
    , OA.POLICY_RENEWAL_CREDITING_RATE*100 POLICY_RENEWAL_CREDITING_RATE
    , OA.POLICY_RENEWAL_CREDITING_RATE_FIRST_HOP*100 POLICY_RENEWAL_CREDITING_RATE_FIRST_HOP
    , OA.RENEWAL_CHAIN_HOPS
    , OA.RENEWAL_HOP_USED
    , OA.RENEWAL_NO_OOS_ROW_FLAG
    , OA.POLICY_INITIAL_PREMIUM_AMT
    , OA.DSPER_PROJ_CONSLD_DATE
    , OA.DSPER_PROJ_PREM_BAND
    , OA.TRANSACTION_FEED_DATE
    , OA.FIRST_TERMINATION_ON_OR_AFTER_OOS_DATE
    , OA.FIRST_TERMINATION_ON_OR_AFTER_OOS_TRAN_CODE
    , OA.FIRST_TERMINATION_ON_OR_AFTER_OOS_DIST_CODE
    , OA.FIRST_TERMINATION_ON_OR_AFTER_OOS_ACCUM_VAL_AFT
    , OA.IN_FORCE_AT_OOS
    -- v3: 1 = the OOS date is before 2021-01-01; the termination history starts in 2021, so earlier OOS dates miss terminations.
    , CASE WHEN OA.POLICY_OUT_OF_SURRENDER_DATE < CAST('2021-01-01' AS DATE) THEN 1 ELSE 0 END AS OOS_BEFORE_2021
    -- v3: outcome columns of the first termination on or after the OOS date. All null unless IN_FORCE_AT_OOS = 1; for a unit
    --     in force, 1 / 0 (0 when there is no termination, or the first one is later than 90 days or is another kind).
    --     90 = the follow-up window in days (the build's HORIZON_DAYS); days 0 to 90 count, day 91 does not.
    --     Tran code S or R = lapse; distribution code 6 = exchange (S only); cash = lapse with any other distribution code or none.
    , CASE WHEN OA.IN_FORCE_AT_OOS = 1 THEN OA.DAYS_FIRST_TERM_RAW END AS DAYS_TO_FIRST_TERM_AFTER_OOS
    , CASE WHEN OA.IN_FORCE_AT_OOS = 1 THEN
        CASE WHEN OA.FIRST_TERMINATION_ON_OR_AFTER_OOS_TRAN_CODE IN ('S', 'R') AND OA.DAYS_FIRST_TERM_RAW BETWEEN 0 AND 90 THEN 1 ELSE 0 END
    END AS LAPSE_90
    , CASE WHEN OA.IN_FORCE_AT_OOS = 1 THEN
        CASE WHEN OA.FIRST_TERMINATION_ON_OR_AFTER_OOS_TRAN_CODE = 'S' AND OA.FIRST_TERMINATION_ON_OR_AFTER_OOS_DIST_CODE = '6'
            AND OA.DAYS_FIRST_TERM_RAW BETWEEN 0 AND 90 THEN 1 ELSE 0 END
    END AS EXCHANGE_90
    , CASE WHEN OA.IN_FORCE_AT_OOS = 1 THEN
        CASE WHEN OA.FIRST_TERMINATION_ON_OR_AFTER_OOS_TRAN_CODE IN ('S', 'R')
            AND (OA.FIRST_TERMINATION_ON_OR_AFTER_OOS_DIST_CODE IS NULL OR OA.FIRST_TERMINATION_ON_OR_AFTER_OOS_DIST_CODE <> '6')
            AND OA.DAYS_FIRST_TERM_RAW BETWEEN 0 AND 90 THEN 1 ELSE 0 END
    END AS CASH_90
    , CASE WHEN OA.IN_FORCE_AT_OOS = 1 THEN
        CASE WHEN OA.FIRST_TERMINATION_ON_OR_AFTER_OOS_TRAN_CODE = 'D' AND OA.DAYS_FIRST_TERM_RAW BETWEEN 0 AND 90 THEN 1 ELSE 0 END
    END AS DEATH_90
    , CASE WHEN OA.IN_FORCE_AT_OOS = 1 THEN
        CASE WHEN OA.FIRST_TERMINATION_ON_OR_AFTER_OOS_TRAN_CODE = 'A' AND OA.DAYS_FIRST_TERM_RAW BETWEEN 0 AND 90 THEN 1 ELSE 0 END
    END AS ANNUIT_90
    -- v3: Treasury par yields (percent), see the steps.
    , OA.TSY_1Y_AT_OOS
    , OA.TSY_3Y_AT_OOS
    , OA.TSY_5Y_AT_OOS
    , OA.TSY_7Y_AT_OOS
    , OA.TSY_10Y_AT_OOS
    , OA.TSY_1Y_AT_ISSUE
    , OA.TSY_3Y_AT_ISSUE
    , OA.TSY_5Y_AT_ISSUE
    , OA.TSY_7Y_AT_ISSUE
    , OA.TSY_10Y_AT_ISSUE
    , OA.TSY_AT_TERM_AT_OOS
    , OA.TSY_AT_TERM_INTERPOLATED
    , AV.SNAP_DATE AS OUT_OF_SURRENDER_SNAPSHOT_DATE
    , AV.CASH_VAL AS OUT_OF_SURRENDER_ACCOUNT_VALUE
    , PROD_DESC_SHORT || '-' || CMP_SHORT_NAME || '-' || last_day(POLICY_RATE_EFFECTIVE_DATE) || '-' || POLICY_INITIAL_CREDITING_RATE*100 as cohort_test
FROM POP PH
INNER JOIN OA_SRC OA
    ON PH.POLICY_NUM = OA.POLICY_NUM
LEFT JOIN DIST
    ON PH.POLICY_NUM = DIST.POLICY_NO
ASOF JOIN ASSET_M AV
    MATCH_CONDITION (OA.POLICY_OUT_OF_SURRENDER_DATE >= AV.SNAP_DATE)
    ON PH.POLICY_NUM = AV.POLICY_NUM
-- v2: the old fixed cut date is replaced by the feed end date minus the window, so every row has the full window.
WHERE OA.POLICY_OUT_OF_SURRENDER_DATE <= DATEADD('day', -OA.HORIZON_DAYS, OA.TRANSACTION_FEED_DATE)
ORDER BY PH.POLICY_NUM;

-- ====================================================================================================
-- RESULT: counts and dates of the new table only (v2: the first build ended by returning every row; v3: the same four rows
-- and the count of units whose initial row has a NULL code).
-- ====================================================================================================
SELECT 'V3_TABLE' AS SECTION, 'master_v3' AS ITEM, CAST(NULL AS VARCHAR) AS COLUMN_NAME, 'row_count' AS METRIC, COUNT(*)::VARCHAR AS VALUE
FROM SSDB_PROD.LR_STRATEGY.nl_scratch_v3
UNION ALL
SELECT 'V3_TABLE', 'master_v3', 'POLICY_NUM', 'distinct_count', COUNT(DISTINCT POLICY_NUM)::VARCHAR
FROM SSDB_PROD.LR_STRATEGY.nl_scratch_v3
UNION ALL
SELECT 'V3_TABLE', 'master_v3', 'TRANSACTION_FEED_DATE', 'max_date', MAX(TRANSACTION_FEED_DATE)::VARCHAR
FROM SSDB_PROD.LR_STRATEGY.nl_scratch_v3
UNION ALL
SELECT 'V3_TABLE', 'master_v3', 'POLICY_OUT_OF_SURRENDER_DATE', 'max_date', MAX(POLICY_OUT_OF_SURRENDER_DATE)::VARCHAR
FROM SSDB_PROD.LR_STRATEGY.nl_scratch_v3
UNION ALL
SELECT 'V3_TABLE', 'master_v3', 'INITIAL_ROW_NULL_CODE', 'unit_count_1', COUNT(CASE WHEN INITIAL_ROW_NULL_CODE = 1 THEN 1 END)::VARCHAR
FROM SSDB_PROD.LR_STRATEGY.nl_scratch_v3;
