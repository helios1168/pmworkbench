"""The data pull of the historical renewal-offer backtest: SQL_DATA, one SELECT (CTEs only, no DDL, no `;`) for one Snowflake cursor.

One row per historical eligible policy: in force at the out-of-surrender (OOS) date, OOS in 2021 or later, term 10 excluded, outcome window
(days 0 to 90) mature. The rows are those of fit_e.SQL_DATA's population (SSDB_PROD.LR_STRATEGY.nl_scratch_v5); every eligible row is kept
whether or not a match or a feature exists (missing = NULL, never zero). The record key is used inside the query only; it is not a column of the result.

Decision date = the pricing cutoff = the 14th of the calendar month before the OOS month (OOS in January 2026 -> 2025-12-14); not a client date. Everything priced from it uses only
rows known by that day:
  T1 / TK / TSY_DATE   last Treasury par yields on or before the decision date (the series of sql/15_master_v4.sql, a maturity with no value
                       that day carries its previous one forward): 1 year, and the term's maturity (3, 5, 7; 4 and 6 = the middle of their
                       neighbours; any other term NULL). TSY_DATE = the date of the series row used.
  AV_ASOF / AV_DATE    cash value (sum over the policy's asset rows, as sql/11_master_v3.sql) at the latest snapshot on or before the decision date
  NB, MATCH_LEVEL ...  median actual initial rate (DSHIR_INT_RATE * 100) of the issues effective in days 1-14 of the decision month AND processed on
                       or before the decision date, in the premium tier of AV_ASOF (minimums 0, 100000, 250000; no AV or a negative one = no tier).
                       Level 1 = the policy's own company and plan; if none, level 2 = other plans of the same company, term, first word of the
                       description and MVA flag (sql/17_master_v5.sql); else level 0 and NB NULL.
                       N_ISSUE = issues the median is over (0 at level 0); LAST_ISSUE_DATE / LAST_PROCESS_DATE = latest effective / process date among them.
OUT_OF_SURRENDER_ACCOUNT_VALUE is the opening value at the OOS date (evaluation only, never a feature). Rates are percent points.
"""
import os

from fit_e import AGE_EXPR  # one definition of age at the OOS date

V5_SQL = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "sql", "17_master_v5.sql")


def _writer_predicate():
    """The writer exclusion of the description population, read from the checked-in sql/17_master_v5.sql (exactly one such line, else a loud error)."""
    with open(V5_SQL, encoding="utf-8") as f:
        hits = [x.strip() for x in f if "POL.ORIG_WRITING_CBD_NAME NOT IN" in x]
    if len(hits) != 1:
        raise RuntimeError(f"expected exactly one writer predicate line in {V5_SQL}, found {len(hits)}")
    return hits[0].removeprefix("AND ")


WRITER_PREDICATE = _writer_predicate()

SQL_DATA = f"""WITH
-- description of a policy: the population join of sql/17_master_v5.sql (lowest description per policy)
PD AS (
    SELECT
        POL.POLICY_NUM
        , MIN(PROD.PROD_DESC_SHORT) AS PD
    FROM LIFE_PROD.LIF_MURKYLAKE.POLICY_INFO POL
    INNER JOIN LIFE_PROD.LIF_MURKYLAKE.PRODUCT_INFO PROD
        ON POL.PROD_DESC_CD = PROD.PROD_DESC_CD
            AND PROD.PLAN_CD = POL.PLAN_CD
    WHERE PROD.PRODUCT_LINE_DESC = 'FIXED'
        AND POL.SOURCE_ID = 'OASYS'
        AND LENGTH(POL.POLICY_NUM) = 8
        AND UPPER(PROD.PROD_DESC) NOT LIKE '%ELITE%'
        AND {WRITER_PREDICATE}
        AND PROD.PROD_DESC_SHORT NOT LIKE '%CERTAIN%'
        AND PROD.PROD_DESC_SHORT NOT LIKE '%DEFAULT%'
        AND POL.POLICY_ISSUE_DTE >= '2016-01-01'
    GROUP BY POL.POLICY_NUM
),
-- issue transactions with the dates parsed (the new columns are named so that no alias is a column of the source)
ISS0 AS (
    SELECT
        DSHIR_REC_POL_NUMB AS ISS_NUM
        , DSHIR_REC_ITEM AS ITEM
        , TRY_TO_DATE(DSHIR_EFFECTIVE_DATE::VARCHAR, 'YYYYMMDD') AS EFF_D
        , TRY_TO_DATE(DSHIR_PROCESS_DATE::VARCHAR, 'YYYYMMDD') AS PROC_D
        , CASE
            WHEN DSHIR_RATE_EFF_DATE <> 0 THEN TRY_TO_DATE(DSHIR_RATE_EFF_DATE::VARCHAR, 'YYYYMMDD')
            ELSE TRY_TO_DATE(DSHIR_EFFECTIVE_DATE::VARCHAR, 'YYYYMMDD')
        END AS RATE_EFF_D
        , DSHIR_INT_RATE
        , DSHIR_PRN_DEPOSIT
    FROM IR_PROD.OASYS.DATASHIR
    WHERE DSHIR_FUNCTION = 'ISS'
        AND LENGTH(DSHIR_REC_POL_NUMB) = 8
),
-- date filter first, then one row per month and policy (the tie rule of sql/11_master_v3.sql): effective in days 1-14 of its month and processed by the 14th
ISS AS (
    SELECT
        ISS_NUM
        , CAST(DATE_TRUNC('MONTH', EFF_D) AS DATE) AS MS
        , EFF_D
        , PROC_D
        , DSHIR_INT_RATE * 100 AS RATE
        , DSHIR_PRN_DEPOSIT AS PREM
    FROM ISS0
    WHERE EFF_D IS NOT NULL
        AND PROC_D IS NOT NULL
        AND EFF_D <= DATEADD('day', 13, CAST(DATE_TRUNC('MONTH', EFF_D) AS DATE))
        AND PROC_D <= DATEADD('day', 13, CAST(DATE_TRUNC('MONTH', EFF_D) AS DATE))
    QUALIFY ROW_NUMBER() OVER (
        PARTITION BY CAST(DATE_TRUNC('MONTH', EFF_D) AS DATE), ISS_NUM
        ORDER BY EFF_D DESC, ITEM DESC, DSHIR_INT_RATE DESC NULLS LAST, DSHIR_PRN_DEPOSIT DESC NULLS LAST, RATE_EFF_D DESC NULLS LAST
    ) = 1
),
DET AS (
    SELECT DSMAR_REC_POL_NUMB, DSMAR_REC_COMPANY, DSMAR_PLAN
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
        END AS TERM
    FROM IR_PROD.OASYS.DATASPLR
),
-- the issue set: one row per month and issue after the metadata joins (lowest company, plan, term, a null term last), the tier of its premium
ISSUES AS (
    SELECT
        I.MS
        , I.EFF_D
        , I.PROC_D
        , I.RATE
        , DET.DSMAR_REC_COMPANY AS CO
        , DET.DSMAR_PLAN AS PLN
        , PROD_DET.TERM
        , CASE
            WHEN I.PREM >= 250000 THEN 250000
            WHEN I.PREM >= 100000 THEN 100000
            WHEN I.PREM >= 0 THEN 0
        END AS TIER
        , SPLIT_PART(PD.PD, ' ', 1) AS W1
        , CASE WHEN PD.PD LIKE '%MVA%' THEN 1 ELSE 0 END AS MVA
    FROM ISS I
    JOIN DET
        ON I.ISS_NUM = DET.DSMAR_REC_POL_NUMB
    JOIN PROD_DET
        ON DET.DSMAR_REC_COMPANY = PROD_DET.DSPLR_REC_COMPANY
        AND DET.DSMAR_PLAN = PROD_DET.DSPLR_REC_PLAN
    LEFT JOIN PD
        ON I.ISS_NUM = PD.POLICY_NUM
    WHERE I.RATE IS NOT NULL
    QUALIFY ROW_NUMBER() OVER (
        PARTITION BY I.MS, I.ISS_NUM
        ORDER BY DET.DSMAR_REC_COMPANY ASC NULLS LAST, DET.DSMAR_PLAN ASC NULLS LAST, PROD_DET.TERM ASC NULLS LAST
    ) = 1
),
-- the eligible policies of v5 with the decision date and the age band (the bands of fit_e.SQL_DATA), the birth date does not leave this step
ELIG AS (
    SELECT
        T.*
        , DATEADD('day', 13, T.MS) AS DECISION_DATE
        , CASE WHEN T.AGE_Y IS NULL THEN 'missing' WHEN T.AGE_Y < 60 THEN '1_lt_60' WHEN T.AGE_Y < 65 THEN '2_60_to_64' WHEN T.AGE_Y < 70 THEN '3_65_to_69'
            WHEN T.AGE_Y < 75 THEN '4_70_to_74' WHEN T.AGE_Y < 80 THEN '5_75_to_79' ELSE '6_80_plus' END AS AGEBAND
        , SPLIT_PART(T.PROD_DESC_SHORT, ' ', 1) AS W1
        , CASE WHEN T.PROD_DESC_SHORT LIKE '%MVA%' THEN 1 ELSE 0 END AS MVA
    FROM (
        SELECT
            V.POLICY_NUM
            , V.POLICY_OUT_OF_SURRENDER_DATE
            , V.TRANSACTION_FEED_DATE
            , V.LAPSE_90
            , V.SURRENDER_CHARGE_PERIOD
            , V.POLICY_RENEWAL_CREDITING_RATE
            , V.IG_EFF
            , V.CMP_SHORT_NAME
            , V.Q_NQ_IND
            , V.INITIAL_ROW_NULL_CODE
            , V.DIST_CH
            , V.PROD_DESC_SHORT
            , V.cohort_test AS COHORT
            , V.OUT_OF_SURRENDER_ACCOUNT_VALUE
            , V.ISSUING_COMPANY AS CO
            , V.PLAN_CD AS PLN
            , DATEADD('month', -1, CAST(DATE_TRUNC('MONTH', V.POLICY_OUT_OF_SURRENDER_DATE) AS DATE)) AS MS
            , CASE WHEN V.OWNER_DATE_OF_BIRTH IS NULL THEN NULL ELSE {AGE_EXPR} END AS AGE_Y
        FROM SSDB_PROD.LR_STRATEGY.nl_scratch_v5 V
        WHERE V.IN_FORCE_AT_OOS = 1 AND V.OOS_BEFORE_2021 = 0 AND V.SURRENDER_CHARGE_PERIOD <> 10
    ) T
),
-- cash value per policy and snapshot (sql/11_master_v3.sql ASSET_M), the latest one with a value on or before the decision date
ASSET_M AS (
    SELECT
        A.POLICY_NUM
        , A.RESERVE_VALUATION_DTE AS SNAP_DATE
        , SUM(A.TOTAL_CASH_VALUE) AS CASH_VAL
    FROM LIFE_PROD.LIF_MURKYLAKE.ASSET_INFO A
    WHERE EXISTS (SELECT 1 FROM ELIG E WHERE E.POLICY_NUM = A.POLICY_NUM)
    GROUP BY A.POLICY_NUM, A.RESERVE_VALUATION_DTE
),
AV AS (
    SELECT
        E.POLICY_NUM
        , M.SNAP_DATE AS AV_DATE
        , M.CASH_VAL AS AV_ASOF
        , CASE
            WHEN M.CASH_VAL >= 250000 THEN 250000
            WHEN M.CASH_VAL >= 100000 THEN 100000
            WHEN M.CASH_VAL >= 0 THEN 0
        END AS TIER
    FROM ELIG E
    JOIN ASSET_M M
        ON E.POLICY_NUM = M.POLICY_NUM
        AND M.SNAP_DATE <= E.DECISION_DATE
    WHERE M.CASH_VAL IS NOT NULL
    QUALIFY ROW_NUMBER() OVER (PARTITION BY E.POLICY_NUM ORDER BY M.SNAP_DATE DESC) = 1
),
-- Treasury par yields (percent): the series of sql/15_master_v4.sql (maturities 1, 3, 5, 7), one row per date, SERIES_DATE <= date < NEXT_DATE
TSY AS (
    SELECT
        SERIES_DATE
        , LEAD(SERIES_DATE) OVER (ORDER BY SERIES_DATE) AS NEXT_DATE
        , MAX(Y1) OVER (PARTITION BY G1) AS Y1
        , MAX(Y3) OVER (PARTITION BY G3) AS Y3
        , MAX(Y5) OVER (PARTITION BY G5) AS Y5
        , MAX(Y7) OVER (PARTITION BY G7) AS Y7
    FROM (
        SELECT
            SERIES_DATE
            , Y1, Y3, Y5, Y7
            , COUNT(Y1) OVER (ORDER BY SERIES_DATE ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW) AS G1
            , COUNT(Y3) OVER (ORDER BY SERIES_DATE ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW) AS G3
            , COUNT(Y5) OVER (ORDER BY SERIES_DATE ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW) AS G5
            , COUNT(Y7) OVER (ORDER BY SERIES_DATE ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW) AS G7
        FROM (
            SELECT
                TIME_INDEX::DATE AS SERIES_DATE
                , MAX(MATURITY_1Y) AS Y1
                , MAX(MATURITY_3Y) AS Y3
                , MAX(MATURITY_5Y) AS Y5
                , MAX(MATURITY_7Y) AS Y7
            FROM SSDB_PROD.LR_STRATEGY.TSR_YIELD_CURVE_DAILY
            WHERE TIME_INDEX IS NOT NULL
            GROUP BY TIME_INDEX::DATE
        ) D
    ) E
),
-- level 1: own company and plan, per decision month and tier (aggregated once per group, never per policy)
A1 AS (
    SELECT MS, CO, PLN, TIER, MEDIAN(RATE) AS R, COUNT(*) AS N, MAX(EFF_D) AS LAST_ISS, MAX(PROC_D) AS LAST_PROC
    FROM ISSUES
    WHERE TIER IS NOT NULL
    GROUP BY MS, CO, PLN, TIER
),
-- level 2: one pooled median per distinct (decision month, company, plan, term, description word, MVA flag, tier) of the policies without a level-1 match
DIMS AS (
    SELECT DISTINCT E.MS, E.CO, E.PLN, E.SURRENDER_CHARGE_PERIOD AS TERM, E.W1, E.MVA, AV.TIER
    FROM ELIG E
    JOIN AV
        ON E.POLICY_NUM = AV.POLICY_NUM
    LEFT JOIN A1
        ON E.MS = A1.MS AND E.CO = A1.CO AND E.PLN = A1.PLN AND AV.TIER = A1.TIER
    WHERE AV.TIER IS NOT NULL
        AND A1.MS IS NULL
),
A2 AS (
    SELECT
        D.MS, D.CO, D.PLN, D.TERM, D.W1, D.MVA, D.TIER
        , MEDIAN(I.RATE) AS R, COUNT(*) AS N, MAX(I.EFF_D) AS LAST_ISS, MAX(I.PROC_D) AS LAST_PROC
    FROM DIMS D
    JOIN ISSUES I
        ON D.MS = I.MS
        AND D.CO = I.CO
        AND D.PLN <> I.PLN
        AND D.TERM = I.TERM
        AND D.W1 = I.W1
        AND D.MVA = I.MVA
        AND D.TIER = I.TIER
    GROUP BY D.MS, D.CO, D.PLN, D.TERM, D.W1, D.MVA, D.TIER
)
SELECT
    E.POLICY_OUT_OF_SURRENDER_DATE
    , E.DECISION_DATE
    , E.TRANSACTION_FEED_DATE
    , E.LAPSE_90
    , E.SURRENDER_CHARGE_PERIOD
    , E.POLICY_RENEWAL_CREDITING_RATE
    , E.IG_EFF
    , E.CMP_SHORT_NAME
    , E.Q_NQ_IND
    , E.INITIAL_ROW_NULL_CODE
    , E.DIST_CH
    , E.PROD_DESC_SHORT
    , E.AGEBAND
    , E.COHORT
    , AV.AV_ASOF
    , AV.AV_DATE
    , E.OUT_OF_SURRENDER_ACCOUNT_VALUE
    , TS.Y1 AS T1
    , CASE E.SURRENDER_CHARGE_PERIOD
        WHEN 3 THEN TS.Y3
        WHEN 5 THEN TS.Y5
        WHEN 7 THEN TS.Y7
        WHEN 4 THEN (TS.Y3 + TS.Y5) / 2
        WHEN 6 THEN (TS.Y5 + TS.Y7) / 2
    END AS TK
    , TS.SERIES_DATE AS TSY_DATE
    , COALESCE(A1.R, A2.R) AS NB
    , CASE WHEN A1.MS IS NOT NULL THEN 1 WHEN A2.MS IS NOT NULL THEN 2 ELSE 0 END AS MATCH_LEVEL
    , CASE WHEN A1.MS IS NOT NULL THEN A1.N WHEN A2.MS IS NOT NULL THEN A2.N ELSE 0 END AS N_ISSUE
    , COALESCE(A1.LAST_ISS, A2.LAST_ISS) AS LAST_ISSUE_DATE
    , COALESCE(A1.LAST_PROC, A2.LAST_PROC) AS LAST_PROCESS_DATE
FROM ELIG E
LEFT JOIN AV
    ON E.POLICY_NUM = AV.POLICY_NUM
LEFT JOIN TSY TS
    ON E.DECISION_DATE >= TS.SERIES_DATE
    AND (TS.NEXT_DATE IS NULL OR E.DECISION_DATE < TS.NEXT_DATE)
LEFT JOIN A1
    ON E.MS = A1.MS AND E.CO = A1.CO AND E.PLN = A1.PLN AND AV.TIER = A1.TIER
LEFT JOIN A2
    ON E.MS = A2.MS AND E.CO = A2.CO AND E.PLN = A2.PLN AND E.SURRENDER_CHARGE_PERIOD = A2.TERM
        AND E.W1 = A2.W1 AND E.MVA = A2.MVA AND AV.TIER = A2.TIER"""
