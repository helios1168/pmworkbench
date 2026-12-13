-- Master build, v2. Writes a NEW table (token T09); the table the first build wrote (token T07) is never touched.
-- One Run All, one result: SECTION, ITEM, COLUMN_NAME, METRIC, VALUE (all text): counts and dates only.
-- Same population, joins and columns as the first build, except the changes marked `-- v2:` (each with its reason).
-- The key column is never returned: only a count of it. OOS date = issue date plus the hold years of the product.

USE ROLE {{V25}};
USE WAREHOUSE {{V26}};
USE DATABASE {{D02}};

-- ====================================================================================================
-- STEPS (temporary tables): parameters, rate rows, the follow-on chain.
-- ====================================================================================================

-- v2: the cut date is computed from the data (feed end), not typed in; 90 is the follow-up window in days.
CREATE OR REPLACE TEMPORARY TABLE tmp10_param AS
SELECT
    MAX(TRY_TO_DATE({{C011}}::VARCHAR, 'YYYYMMDD')) AS FEED_DATE
    , 90 AS HORIZON_DAYS
FROM {{T03}}
WHERE {{C015}} = '{{V08}}';

-- Rate table rows. LINK_N = the consolidated-item link as a number once (null when blank or not a number).
-- v2: band minimums changed (code V11 now 0, code V13 100000, code V15 250000; code V09 removed, other codes stay 0):
--     the old minimum for V11 left out valid small deposits. Also carries the consolidation date and the band column.
CREATE OR REPLACE TEMPORARY TABLE tmp10_rr AS
SELECT
    TRY_TO_DATE({{C040}}::VARCHAR, 'YYYYMMDD') AS {{C040}}
    , TRY_TO_DATE({{C041}}::VARCHAR, 'YYYYMMDD') AS {{C041}}
    , {{C042}}
    , {{C043}}
    , {{C044}}
    , CASE
        WHEN {{C044}} = '{{V11}}' THEN 0
        WHEN {{C044}} = '{{V13}}' THEN {{V14}}
        WHEN {{C044}} = '{{V15}}' THEN {{V16}}
        ELSE 0
    END AS {{C045}}
    , {{C046}}
    , {{C047}}
    -- v2: TRY_TO_NUMBER replaces the original's implicit cast: an invalid link becomes NULL instead of failing the run.
    , TRY_TO_NUMBER({{C048}}::VARCHAR) AS LINK_N
    , TRY_TO_DATE({{C085}}::VARCHAR, 'YYYYMMDD') AS {{C085}}
    , {{C087}}
FROM {{T06}};

-- v2: follow-on chain. Seeds = follow-on rows linked from any initial row; each next hop = the row whose item equals
--     the previous row's link; depth cap 10 (also stops a loop). The first build read the first hop only.
CREATE OR REPLACE TEMPORARY TABLE tmp10_chain AS
WITH RECURSIVE CH (CO, CD, ROOT_LINK, HOP, ITEM, EFF_D, END_D, CUR, NEXT_LINK) AS (
    SELECT
        F.{{C042}}, F.{{C043}}, S.LINK_N, CAST(1 AS INTEGER), F.{{C047}}, F.{{C040}}, F.{{C041}}, F.{{C046}}, F.LINK_N
    FROM (
        SELECT DISTINCT {{C042}}, {{C043}}, LINK_N
        FROM tmp10_rr
        WHERE {{C044}} <> '{{V17}}' AND LINK_N IS NOT NULL
    ) S
    JOIN tmp10_rr F
        ON S.{{C042}} = F.{{C042}}
            AND S.{{C043}} = F.{{C043}}
            AND S.LINK_N = F.{{C047}}
            AND F.{{C044}} = '{{V17}}'
    UNION ALL
    SELECT
        C.CO, C.CD, C.ROOT_LINK, C.HOP + 1, F.{{C047}}, F.{{C040}}, F.{{C041}}, F.{{C046}}, F.LINK_N
    FROM CH C
    JOIN tmp10_rr F
        ON C.CO = F.{{C042}}
            AND C.CD = F.{{C043}}
            AND C.NEXT_LINK = F.{{C047}}
            AND F.{{C044}} = '{{V17}}'
    WHERE C.HOP < 10
)
SELECT * FROM CH;

-- ====================================================================================================
-- THE TABLE
-- ====================================================================================================
CREATE OR REPLACE TABLE {{T09}} AS
WITH
-- ============================================================
-- 1. POPULATION
-- ============================================================
POP AS (
    SELECT
        POL.{{C001}}
        , POL.{{C049}}
        , POL.{{C050}}
        , POL.{{C051}}
        , PROD.{{C004}}
        , CASE
            WHEN UPPER(POL.{{C090}}) LIKE '{{V21}}'
              OR UPPER(POL.{{C090}}) LIKE '{{V22}}'
              OR POL.{{C091}} IS NOT NULL THEN '{{V23}}'
            ELSE '{{V24}}'
          END AS {{C052}}
        , PROD.{{C008}}
    FROM {{T01}} POL
    INNER JOIN {{T02}} PROD
        ON POL.{{C002}} = PROD.{{C002}}
            AND PROD.{{C003}} = POL.{{C003}}
    WHERE PROD.{{C004}} = '{{V01}}'
        AND POL.{{C005}} = '{{V02}}'
        AND LENGTH(POL.{{C001}}) = 8
        AND UPPER(PROD.{{C006}}) NOT LIKE '{{V03}}'
        AND POL.{{C007}} NOT IN ('{{V04}}')
        AND PROD.{{C008}} NOT LIKE '{{V05}}'
        AND PROD.{{C008}} NOT LIKE '{{V06}}'
        AND POL.{{C009}} >= '2016-01-01'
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
            {{C010}}
            , TRY_TO_DATE({{C011}}::VARCHAR, 'YYYYMMDD') AS {{C011}}
            , CASE
                WHEN {{C012}} <> 0 THEN TRY_TO_DATE({{C012}}::VARCHAR, 'YYYYMMDD')
                ELSE TRY_TO_DATE({{C011}}::VARCHAR, 'YYYYMMDD')
            END AS {{C012}}
            , {{C013}}
            , {{C014}}
        FROM {{T03}}
        WHERE {{C015}} = '{{V07}}'
            AND LENGTH({{C010}}) = 8
        QUALIFY ROW_NUMBER() OVER (
            PARTITION BY {{C010}}
            ORDER BY {{C011}} DESC, {{C016}} DESC, {{C013}} DESC NULLS LAST, {{C014}} DESC NULLS LAST, {{C012}} DESC NULLS LAST
        ) = 1
    ),
    -- All termination rows, with the fields the outcome columns need.
    TRM_ALL AS (
        SELECT
            {{C010}} AS KEY_ID
            , TRY_TO_DATE({{C011}}::VARCHAR, 'YYYYMMDD') AS TRM_DATE
            , {{C016}} AS ITEM
            , {{C075}} AS TRAN_CD
            , {{C076}} AS DIST_CD
            , {{C089}} AS VAL_AFT
        FROM {{T03}}
        WHERE {{C015}} = '{{V08}}'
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
            {{C017}}
            , {{C094}}
            , {{C018}}
            , {{C019}}
            , {{C095}}
            , {{C096}}
            , TRY_TO_DATE({{C097}}::VARCHAR, 'YYYYMMDD') AS {{C097}}
        FROM {{T04}}
    ),
    -- Hold period per product: the index of the first zero in the 17-step schedule.
    PROD_DET AS (
        SELECT
            {{C020}}
            , {{C021}}
            , {{C098}}
            , CASE
                WHEN {{C022}} = 0 THEN 0
                WHEN {{C023}} = 0 THEN 1
                WHEN {{C024}} = 0 THEN 2
                WHEN {{C025}} = 0 THEN 3
                WHEN {{C026}} = 0 THEN 4
                WHEN {{C027}} = 0 THEN 5
                WHEN {{C028}} = 0 THEN 6
                WHEN {{C029}} = 0 THEN 7
                WHEN {{C030}} = 0 THEN 8
                WHEN {{C031}} = 0 THEN 9
                WHEN {{C032}} = 0 THEN 10
                WHEN {{C033}} = 0 THEN 11
                WHEN {{C034}} = 0 THEN 12
                WHEN {{C035}} = 0 THEN 13
                WHEN {{C036}} = 0 THEN 14
                WHEN {{C037}} = 0 THEN 15
                WHEN {{C038}} = 0 THEN 16
            END AS {{C039}}
        FROM {{T05}}
    ),
    -- One row per key: issue + details + product + the initial rate row.
    OA_BASE AS (
        SELECT
            ISS.{{C010}} AS {{C001}}
            , ISS.{{C011}} AS {{C055}}
            , DATEADD(YEAR, PROD_DET.{{C039}}, ISS.{{C011}}) AS {{C056}}
            -- v2: holds the first termination date (any); the name is kept so code reading it still works.
            , TRM.TRM_DATE AS {{C057}}
            , TRM.N_UNDATED
            , DET.{{C095}} AS {{C058}}
            , DET.{{C097}} AS {{C059}}
            , DET.{{C096}} AS {{C060}}
            , DET.{{C094}} AS {{C061}}
            , DET.{{C018}} AS {{C062}}
            , PROD_DET.{{C098}} AS {{C063}}
            , DET.{{C019}} AS {{C003}}
            , PROD_DET.{{C039}}
            , RATES.{{C044}} AS {{C064}}
            , RATES.{{C045}}
            , RATES.{{C040}} AS {{C065}}
            , RATES.{{C041}} AS {{C066}}
            , ISS.{{C012}} AS {{C067}}
            , ISS.{{C013}} AS {{C068}}
            , ISS.{{C014}} AS {{C070}}
            -- v2: carried from the chosen initial row.
            , RATES.{{C085}}
            , RATES.{{C087}}
            -- the chosen initial row's key into the chain
            , RATES.{{C042}} AS CO
            , RATES.{{C043}} AS CD
            , RATES.LINK_N
        FROM ISS
        LEFT JOIN TRM_FIRST TRM
            ON ISS.{{C010}} = TRM.KEY_ID
        JOIN DET
            ON ISS.{{C010}} = DET.{{C017}}
        JOIN PROD_DET
            ON DET.{{C018}} = PROD_DET.{{C020}}
            AND DET.{{C019}} = PROD_DET.{{C021}}
        JOIN tmp10_rr RATES
            ON DET.{{C018}} = RATES.{{C042}}
            AND DET.{{C019}} = RATES.{{C043}}
            AND RATES.{{C040}} IS NOT NULL
            AND ISS.{{C012}} BETWEEN RATES.{{C040}} AND RATES.{{C041}}
            AND ISS.{{C014}} >= RATES.{{C045}}
            -- v2: follow-on rows (code V17) never join as initial rates.
            AND RATES.{{C044}} <> '{{V17}}'
        -- Keep only the highest band the key qualifies for.
        -- v2: ties on band minimum and start date broken by end date, item, then link and every other carried field
        --     (last keys, fixed direction, nulls last), so the row is the same whatever the row order.
        QUALIFY ROW_NUMBER() OVER (
            PARTITION BY ISS.{{C010}}
            ORDER BY RATES.{{C045}} DESC, RATES.{{C040}} DESC, RATES.{{C041}} DESC NULLS LAST, RATES.{{C047}} DESC NULLS LAST
                , RATES.LINK_N DESC NULLS LAST, RATES.{{C044}} DESC NULLS LAST, RATES.{{C085}} DESC NULLS LAST, RATES.{{C087}} DESC NULLS LAST
        ) = 1
    ),
    -- v2: first termination row on or after the OOS date (same tie rule as TRM_FIRST).
    TRM_OOS AS (
        SELECT B.{{C001}} AS KEY_ID, T.TRM_DATE, T.TRAN_CD, T.DIST_CD, T.VAL_AFT
        FROM OA_BASE B
        JOIN TRM_ALL T
            ON B.{{C001}} = T.KEY_ID
            AND T.TRM_DATE >= B.{{C056}}
        QUALIFY ROW_NUMBER() OVER (
            PARTITION BY B.{{C001}}
            ORDER BY T.TRM_DATE ASC, T.ITEM ASC NULLS LAST, T.TRAN_CD ASC NULLS LAST, T.DIST_CD ASC NULLS LAST, T.VAL_AFT ASC NULLS LAST
        ) = 1
    ),
    -- v2: the chain rows of each key's chosen initial row; HOLDS = the OOS date is inside the row's
    --     window (a missing end date counts as open; a missing start date never holds).
    OA_CH AS (
        SELECT
            B.{{C001}} AS KEY_ID
            , CH.HOP
            , CH.ITEM
            , CH.EFF_D
            , CH.CUR
            , CASE
                WHEN CH.EFF_D IS NOT NULL AND CH.EFF_D <= B.{{C056}} AND (CH.END_D IS NULL OR B.{{C056}} <= CH.END_D) THEN 1
                ELSE 0
            END AS HOLDS
        FROM OA_BASE B
        JOIN tmp10_chain CH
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
        B.{{C001}}
        , B.{{C055}}
        , B.{{C056}}
        , B.{{C057}}
        , B.{{C058}}
        , B.{{C059}}
        , B.{{C060}}
        , B.{{C061}}
        , B.{{C062}}
        , B.{{C063}}
        , B.{{C003}}
        , B.{{C039}}
        , B.{{C064}}
        , B.{{C045}}
        , B.{{C065}}
        , B.{{C066}}
        , B.{{C067}}
        , B.{{C068}}
        -- v2: the rate on the chain row that holds the OOS date (its own NULL stays NULL); if no row holds it, the first hop (flag below).
        --     Divided by 100 to match the initial rate's units, as the first build did.
        , CASE WHEN H.KEY_ID IS NOT NULL THEN H.HOLD_CUR ELSE F.FIRST_CUR END / 100 AS {{C069}}
        -- v2: the first-hop rate alone, for comparison with the line above.
        , F.FIRST_CUR / 100 AS {{C099}}
        -- v2: rows in the chain (0 = no chain), hop number of the row used (null = fallback), and 1 = no chain row holds the date.
        , COALESCE(F.HOPS, 0) AS {{C100}}
        , H.HOLD_HOP AS {{C101}}
        , CASE WHEN H.KEY_ID IS NULL THEN 1 ELSE 0 END AS {{C102}}
        , B.{{C070}}
        , B.{{C085}}
        , B.{{C087}}
        , PARAM.FEED_DATE AS {{C103}}
        , PARAM.HORIZON_DAYS
        -- v2: first termination on or after the OOS date.
        , TOS.TRM_DATE AS {{C104}}
        , TOS.TRAN_CD AS {{C105}}
        , TOS.DIST_CD AS {{C106}}
        , TOS.VAL_AFT AS {{C107}}
        -- v2: 1 = no termination before the OOS date; 0 = one before; null = a termination row has no usable date.
        , CASE
            WHEN B.{{C057}} < B.{{C056}} THEN 0
            WHEN B.N_UNDATED > 0 THEN NULL
            ELSE 1
        END AS {{C108}}
    FROM OA_BASE B
    LEFT JOIN TRM_OOS TOS
        ON B.{{C001}} = TOS.KEY_ID
    LEFT JOIN CH_FIRST F
        ON B.{{C001}} = F.KEY_ID
    LEFT JOIN CH_HOLD H
        ON B.{{C001}} = H.KEY_ID
    CROSS JOIN tmp10_param PARAM
),

-- ============================================================
-- 3. MONTHLY SNAPSHOTS FOR THE POPULATION, ONE ROW PER KEY PER SNAPSHOT DATE
-- ============================================================
ASSET_M AS (
    SELECT
        ASSET.{{C001}}
        , ASSET.{{C092}} AS SNAP_DATE
        , SUM(ASSET.{{C093}}) AS CASH_VAL
    FROM {{T10}} ASSET
    WHERE EXISTS (
        SELECT 1
        FROM POP PH
        WHERE PH.{{C001}} = ASSET.{{C001}}
    )
    GROUP BY
        ASSET.{{C001}}
        , ASSET.{{C092}}
),

-- ============================================================
-- 4. SALES: ONE ROW PER KEY
-- ============================================================
-- v2: no change to the pick: rows that tie on both ordering columns have identical selected values.
DIST AS (
    SELECT
        {{C074}}
        , {{C053}}
        , {{C054}}
    FROM {{T08}}
    QUALIFY ROW_NUMBER() OVER (PARTITION BY {{C074}} ORDER BY {{C053}}, {{C054}}) = 1
)

-- ============================================================
-- FINAL: POPULATION -> SOURCE TABLES -> VALUE AT THE LATEST SNAPSHOT ON OR BEFORE THE OOS DATE
-- ============================================================
SELECT
    PH.{{C001}}
    , PH.{{C049}}
    , PH.{{C050}}
    , PH.{{C051}}
    , PH.{{C004}}
    , PH.{{C008}}
    , PH.{{C052}}
    , DIST.{{C053}}
    , DIST.{{C054}}
    , OA.{{C055}}
    , OA.{{C056}}
    , OA.{{C057}}
    , OA.{{C058}}
    , OA.{{C059}}
    , OA.{{C060}}
    , OA.{{C061}}
    , OA.{{C062}}
    , OA.{{C063}}
    , OA.{{C003}}
    , OA.{{C039}}
    , OA.{{C064}}
    , OA.{{C045}}
    , OA.{{C065}}
    , OA.{{C066}}
    , OA.{{C067}}
    , OA.{{C068}}*100 {{C068}}
    , OA.{{C069}}*100 {{C069}}
    , OA.{{C099}}*100 {{C099}}
    , OA.{{C100}}
    , OA.{{C101}}
    , OA.{{C102}}
    , OA.{{C070}}
    , OA.{{C085}}
    , OA.{{C087}}
    , OA.{{C103}}
    , OA.{{C104}}
    , OA.{{C105}}
    , OA.{{C106}}
    , OA.{{C107}}
    , OA.{{C108}}
    , AV.SNAP_DATE AS {{C071}}
    , AV.CASH_VAL AS {{C072}}
    , {{C008}} || '-' || {{C049}} || '-' || last_day({{C067}}) || '-' || {{C068}}*100 as {{C073}}
FROM POP PH
INNER JOIN OA_SRC OA
    ON PH.{{C001}} = OA.{{C001}}
LEFT JOIN DIST
    ON PH.{{C001}} = DIST.{{C074}}
ASOF JOIN ASSET_M AV
    MATCH_CONDITION (OA.{{C056}} >= AV.SNAP_DATE)
    ON PH.{{C001}} = AV.{{C001}}
-- v2: the old fixed cut date is replaced by the feed end date minus the window, so every row has the full window.
WHERE OA.{{C056}} <= DATEADD('day', -OA.HORIZON_DAYS, OA.{{C103}})
ORDER BY PH.{{C001}};

-- ====================================================================================================
-- RESULT: counts and dates of the new table only (v2: the first build ended by returning every row).
-- ====================================================================================================
SELECT 'V2_TABLE' AS SECTION, 'master_v2' AS ITEM, CAST(NULL AS VARCHAR) AS COLUMN_NAME, 'row_count' AS METRIC, COUNT(*)::VARCHAR AS VALUE
FROM {{T09}}
UNION ALL
SELECT 'V2_TABLE', 'master_v2', '{{C001}}', 'distinct_count', COUNT(DISTINCT {{C001}})::VARCHAR
FROM {{T09}}
UNION ALL
SELECT 'V2_TABLE', 'master_v2', '{{C103}}', 'max_date', MAX({{C103}})::VARCHAR
FROM {{T09}}
UNION ALL
SELECT 'V2_TABLE', 'master_v2', '{{C056}}', 'max_date', MAX({{C056}})::VARCHAR
FROM {{T09}};
