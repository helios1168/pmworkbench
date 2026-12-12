-- Follow-up checks of the master table. Read only: the only objects created are TEMPORARY tables.
-- One Run All, one result: SECTION, ITEM, COLUMN_NAME, METRIC, VALUE (all text), ordered by section.
-- Only counts, shares, dates, numeric min / percentiles / max and value counts come back. The key column is never
-- selected into the result. No row-level output anywhere.
-- Sections: A feed recency, B rate treatment, C outcome, D partial withdrawals, E selection, F band decoding,
--           G rate variation, H age under 18.
-- The master table is read one row per key (keys on 2+ rows are reduced to one). "Release date" is the master's
-- release date column; "end" is its end date column. The steps below recompute the build's pieces from the source tables:
-- the tables named tmp_<x> have the same text as in sql/02_master_checks.sql; the tmp3_<x> tables are new here.

-- ====================================================================================================
-- PARAMETER: the date the data were pulled (the one value to change).
-- ====================================================================================================
CREATE OR REPLACE TEMPORARY TABLE tmp3_param AS
SELECT CAST('2026-12-11' AS DATE) AS PULL_DATE;

-- Day buckets (days from the release date), used by B and C. date_null: the date is missing.
CREATE OR REPLACE TEMPORARY TABLE tmp3_bkt AS
SELECT LABEL, LO, HI, ORD
FROM (VALUES
    ('le_m31', -1000000, -31, 1), ('m30_m1', -30, -1, 2), ('0_30', 0, 30, 3), ('31_90', 31, 90, 4),
    ('91_180', 91, 180, 5), ('181_365', 181, 365, 6), ('366_plus', 366, 1000000, 7), ('date_null', NULL, NULL, 8)
) B(LABEL, LO, HI, ORD);

-- ====================================================================================================
-- STEPS: the build query's pieces, recomputed from the source tables as temporary tables (same logic as 02).
-- ====================================================================================================

-- Population: the units the build starts from.
CREATE OR REPLACE TEMPORARY TABLE tmp_pop AS
SELECT POL.{{C001}} AS KEY_ID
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
    AND POL.{{C009}} >= '2016-01-01';

-- Issue transaction, one row per unit (latest effective date, then latest item).
CREATE OR REPLACE TEMPORARY TABLE tmp_iss AS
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
    ORDER BY {{C011}} DESC, {{C016}} DESC
) = 1;

-- Details per unit.
CREATE OR REPLACE TEMPORARY TABLE tmp_details AS
SELECT {{C017}}, {{C018}}, {{C019}}
FROM {{T04}};

-- Hold period per product: the index of the first zero in the 17-step schedule.
CREATE OR REPLACE TEMPORARY TABLE tmp_prodd AS
SELECT
    {{C020}}
    , {{C021}}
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
FROM {{T05}};

-- Build chain before the join to the population: issue + details, + product.
CREATE OR REPLACE TEMPORARY TABLE tmp_oa3 AS
SELECT
    ISS.{{C010}} AS KEY_ID
    , ISS.{{C011}} AS ISS_DATE
    , ISS.{{C012}} AS RATE_DATE
    , ISS.{{C013}} AS ISS_RATE
    , ISS.{{C014}} AS DEPOSIT
    , DET.{{C018}} AS COMPANY
    , DET.{{C019}} AS PLAN_CODE
FROM tmp_iss ISS
JOIN tmp_details DET
    ON ISS.{{C010}} = DET.{{C017}};

CREATE OR REPLACE TEMPORARY TABLE tmp_oa4 AS
SELECT O.*, PD.{{C039}} AS HOLD_YEARS
FROM tmp_oa3 O
JOIN tmp_prodd PD
    ON O.COMPANY = PD.{{C020}}
        AND O.PLAN_CODE = PD.{{C021}};

-- Rate table rows (same as 02's, plus the consolidation date, the guarantee date and the separate projected band
-- column), the band minimum derived from the band code.
CREATE OR REPLACE TEMPORARY TABLE tmp3_rr AS
SELECT
    TRY_TO_DATE({{C040}}::VARCHAR, 'YYYYMMDD') AS {{C040}}
    , TRY_TO_DATE({{C041}}::VARCHAR, 'YYYYMMDD') AS {{C041}}
    , {{C042}}
    , {{C043}}
    , {{C044}}
    , CASE
        WHEN {{C044}} = '{{V09}}' THEN {{V10}}
        WHEN {{C044}} = '{{V11}}' THEN {{V12}}
        WHEN {{C044}} = '{{V13}}' THEN {{V14}}
        WHEN {{C044}} = '{{V15}}' THEN {{V16}}
        ELSE 0
    END AS {{C045}}
    , {{C046}}
    , {{C047}}
    , {{C048}}
    , TRY_TO_DATE({{C085}}::VARCHAR, 'YYYYMMDD') AS {{C085}}
    , TRY_TO_DATE({{C086}}::VARCHAR, 'YYYYMMDD') AS {{C086}}
    , {{C087}}
FROM {{T06}};

-- Initial rate rows (not the follow-on code) and follow-on rows.
CREATE OR REPLACE TEMPORARY TABLE tmp3_ri AS
SELECT * FROM tmp3_rr WHERE {{C044}} <> '{{V17}}';

CREATE OR REPLACE TEMPORARY TABLE tmp3_rf AS
SELECT * FROM tmp3_rr WHERE {{C044}} = '{{V17}}';

-- Master, one row per key.
CREATE OR REPLACE TEMPORARY TABLE tmp3_m AS
SELECT
    {{C001}} AS KEY_ID
    , {{C056}} AS RELEASE_DATE
    , {{C059}} AS DOB
    , {{C058}} AS ISS_AGE
    , {{C003}} AS PLAN_CD
    , {{C069}} AS FOLLOW_RATE
    , {{C072}} AS ACCT_VAL
FROM {{T07}}
QUALIFY ROW_NUMBER() OVER (PARTITION BY {{C001}} ORDER BY {{C056}}, {{C069}}, {{C072}}) = 1;

-- All transaction rows of master keys, with the reason and amount fields.
CREATE OR REPLACE TEMPORARY TABLE tmp3_tx AS
SELECT
    T.{{C010}} AS KEY_ID
    , M.RELEASE_DATE
    , M.DOB
    , TRY_TO_DATE(T.{{C011}}::VARCHAR, 'YYYYMMDD') AS D
    , T.{{C015}} AS FN
    , T.{{C016}} AS ITEM
    , T.{{C013}} AS RATE
    , T.{{C075}}
    , T.{{C076}}
    , T.{{C077}}
    , T.{{C078}}
    , T.{{C079}}
    , T.{{C080}}
    , T.{{C081}}
    , T.{{C082}}
    , T.{{C083}}
    , T.{{C084}}
FROM {{T03}} T
JOIN tmp3_m M
    ON T.{{C010}} = M.KEY_ID;

-- First termination row per master key (earliest date with a date, then lowest item).
CREATE OR REPLACE TEMPORARY TABLE tmp3_t1 AS
SELECT KEY_ID, RELEASE_DATE, D, RATE
FROM tmp3_tx
WHERE FN = '{{V08}}'
QUALIFY ROW_NUMBER() OVER (PARTITION BY KEY_ID ORDER BY D NULLS LAST, ITEM) = 1;

-- The initial rate row the build keeps per master key (highest band minimum, latest rate start, then highest item:
-- the last tie-break is made up here, the build has none), with the build's own predicates.
CREATE OR REPLACE TEMPORARY TABLE tmp3_ch AS
SELECT
    O.KEY_ID
    , M.RELEASE_DATE
    , M.FOLLOW_RATE
    , R.{{C042}} AS CO
    , R.{{C043}} AS CD
    , R.{{C048}} AS CONSLD_ITEM
    , R.{{C085}} AS CONSLD_DATE
    , R.{{C086}} AS GUAR_DATE
FROM tmp_oa4 O
JOIN tmp3_m M
    ON O.KEY_ID = M.KEY_ID
JOIN tmp3_ri R
    ON O.COMPANY = R.{{C042}}
        AND O.PLAN_CODE = R.{{C043}}
        AND R.{{C040}} IS NOT NULL
        AND O.RATE_DATE BETWEEN R.{{C040}} AND R.{{C041}}
        AND O.DEPOSIT >= R.{{C045}}
QUALIFY ROW_NUMBER() OVER (PARTITION BY O.KEY_ID ORDER BY R.{{C045}} DESC, R.{{C040}} DESC, R.{{C047}} DESC) = 1;

-- Candidate follow-on rows of that initial row: one row each.
CREATE OR REPLACE TEMPORARY TABLE tmp3_cand AS
SELECT
    C.KEY_ID
    , C.RELEASE_DATE
    , C.FOLLOW_RATE
    , F.{{C046}} AS FO_RATE
    , F.{{C040}} AS FO_EFF
    , F.{{C041}} AS FO_END
FROM tmp3_ch C
JOIN tmp3_rf F
    ON C.CO = F.{{C042}}
        AND C.CD = F.{{C043}}
        AND C.CONSLD_ITEM = F.{{C047}};

-- ====================================================================================================
-- A. Feed recency. Question: how far back is the transaction table filled? Rows per ISO week (Monday start) of the
--    effective date, the 12 weeks up to and including the week of the pull date (that week is partial), for
--    termination rows and for all rows, over the whole table (not the master). after_pull_date = effective date
--    later than the pull date; date_unparsed = effective date that does not parse.
-- ====================================================================================================
CREATE OR REPLACE TEMPORARY TABLE tmp3_feed_d AS
SELECT
    TRY_TO_DATE({{C011}}::VARCHAR, 'YYYYMMDD') AS D
    , COUNT(*) AS N_ALL
    , SUM(CASE WHEN {{C015}} = '{{V08}}' THEN 1 ELSE 0 END) AS N_TRM
FROM {{T03}}
GROUP BY 1;

CREATE OR REPLACE TEMPORARY TABLE tmp3_wk AS
SELECT K, WK, LEAST(DATEADD('day', 6, WK), PULL_DATE) AS WK_END
FROM (
    SELECT N.K, P.PULL_DATE, DATEADD('day', -7 * N.K, CAST(DATE_TRUNC('week', P.PULL_DATE) AS DATE)) AS WK
    FROM tmp3_param P
    CROSS JOIN (VALUES (0), (1), (2), (3), (4), (5), (6), (7), (8), (9), (10), (11)) N(K)
);

CREATE OR REPLACE TEMPORARY TABLE tmp3_wkn AS
SELECT W.K, W.WK, COALESCE(SUM(F.N_TRM), 0) AS N_TRM, COALESCE(SUM(F.N_ALL), 0) AS N_ALL
FROM tmp3_wk W
LEFT JOIN tmp3_feed_d F
    ON F.D >= W.WK AND F.D <= W.WK_END
GROUP BY W.K, W.WK;

CREATE OR REPLACE TEMPORARY TABLE tmp3_out_a AS
SELECT 'A_FEED' AS SECTION, 'week_' || CAST(WK AS VARCHAR) AS ITEM, '{{C011}}' AS COLUMN_NAME, 'rows_termination' AS METRIC, N_TRM::VARCHAR AS VALUE, (11 - K) * 10 + 1 AS SORT_KEY
FROM tmp3_wkn
UNION ALL
SELECT 'A_FEED', 'week_' || CAST(WK AS VARCHAR), '{{C011}}', 'rows_all', N_ALL::VARCHAR, (11 - K) * 10 + 2
FROM tmp3_wkn
UNION ALL
SELECT 'A_FEED', 'after_pull_date', '{{C011}}', 'rows_termination', COALESCE(SUM(F.N_TRM), 0)::VARCHAR, 201
FROM tmp3_feed_d F CROSS JOIN tmp3_param P WHERE F.D > P.PULL_DATE
UNION ALL
SELECT 'A_FEED', 'after_pull_date', '{{C011}}', 'rows_all', COALESCE(SUM(F.N_ALL), 0)::VARCHAR, 202
FROM tmp3_feed_d F CROSS JOIN tmp3_param P WHERE F.D > P.PULL_DATE
UNION ALL
SELECT 'A_FEED', 'date_unparsed', '{{C011}}', 'rows_termination', COALESCE(SUM(N_TRM), 0)::VARCHAR, 211
FROM tmp3_feed_d WHERE D IS NULL
UNION ALL
SELECT 'A_FEED', 'date_unparsed', '{{C011}}', 'rows_all', COALESCE(SUM(N_ALL), 0)::VARCHAR, 212
FROM tmp3_feed_d WHERE D IS NULL;

-- ====================================================================================================
-- B. Rate treatment. Questions: (1) for master keys whose first termination row is on or after the release date, does
--    that row's rate x100 equal the master's follow-on rate (tolerance 0.0001; null = either rate missing)?
--    The rest of B is over all master keys, on the initial rate row the build keeps (see tmp3_ch):
--    (2) window: the release date against the effective..end window of the candidate follow-on row whose rate equals
--    the master's follow-on rate (inside / before / after; null = no such row or no effective date; a missing end
--    date counts as open); (3) chain hops: follow-on rows reached by following the consolidated item (0 = none,
--    1, 2, 3plus); (4) candidate rows (rows linked to the initial row) and whether 2+ of them carry different rates
--    (rounded to 4 decimals); (5) consolidation date and guarantee date of the initial row minus the release date,
--    in day buckets. chain_not_rebuilt = master keys with no initial row in the recomputation.
-- ====================================================================================================
CREATE OR REPLACE TEMPORARY TABLE tmp3_win AS
SELECT
    C.KEY_ID
    , COALESCE(MIN(CASE
        WHEN K.FO_EFF IS NULL THEN 4
        WHEN C.RELEASE_DATE < K.FO_EFF THEN 2
        WHEN K.FO_END IS NOT NULL AND C.RELEASE_DATE > K.FO_END THEN 3
        ELSE 1
    END), 4) AS CLS
FROM tmp3_ch C
LEFT JOIN tmp3_cand K
    ON C.KEY_ID = K.KEY_ID
        AND ABS(K.FO_RATE - C.FOLLOW_RATE) < 0.0001
GROUP BY C.KEY_ID;

CREATE OR REPLACE TEMPORARY TABLE tmp3_hops AS
SELECT
    C.KEY_ID
    , MAX(CASE
        WHEN F3.{{C047}} IS NOT NULL THEN 3
        WHEN F2.{{C047}} IS NOT NULL THEN 2
        WHEN F1.{{C047}} IS NOT NULL THEN 1
        ELSE 0
    END) AS HOPS
FROM tmp3_ch C
LEFT JOIN tmp3_rf F1
    ON C.CO = F1.{{C042}} AND C.CD = F1.{{C043}} AND C.CONSLD_ITEM = F1.{{C047}}
LEFT JOIN tmp3_rf F2
    ON F1.{{C042}} = F2.{{C042}} AND F1.{{C043}} = F2.{{C043}} AND F1.{{C048}} = F2.{{C047}}
LEFT JOIN tmp3_rf F3
    ON F2.{{C042}} = F3.{{C042}} AND F2.{{C043}} = F3.{{C043}} AND F2.{{C048}} = F3.{{C047}}
GROUP BY C.KEY_ID;

CREATE OR REPLACE TEMPORARY TABLE tmp3_candn AS
SELECT C.KEY_ID, COUNT(K.KEY_ID) AS N_CAND, COUNT(DISTINCT ROUND(K.FO_RATE, 4)) AS N_RATES
FROM tmp3_ch C
LEFT JOIN tmp3_cand K
    ON C.KEY_ID = K.KEY_ID
GROUP BY C.KEY_ID;

CREATE OR REPLACE TEMPORARY TABLE tmp3_out_b AS
SELECT 'B_TREATMENT' AS SECTION, L.ITEM, '{{C013}}' AS COLUMN_NAME, 'unit_count' AS METRIC, COALESCE(H.N, 0)::VARCHAR AS VALUE, L.SORT_KEY
FROM (VALUES ('trm_rate_equal', 10), ('trm_rate_other', 20), ('trm_rate_null', 30)) L(ITEM, SORT_KEY)
LEFT JOIN (
    SELECT
        CASE
            WHEN T.RATE IS NULL OR M.FOLLOW_RATE IS NULL THEN 'trm_rate_null'
            WHEN ABS(T.RATE * 100 - M.FOLLOW_RATE) < 0.0001 THEN 'trm_rate_equal'
            ELSE 'trm_rate_other'
        END AS ITEM
        , COUNT(*) AS N
    FROM tmp3_t1 T
    JOIN tmp3_m M ON T.KEY_ID = M.KEY_ID
    WHERE T.D >= M.RELEASE_DATE
    GROUP BY 1
) H ON L.ITEM = H.ITEM
UNION ALL
SELECT 'B_TREATMENT', L.ITEM, CAST(NULL AS VARCHAR), 'unit_count', COALESCE(H.N, 0)::VARCHAR, L.SORT_KEY
FROM (VALUES ('window_inside', 1, 110), ('window_before', 2, 120), ('window_after', 3, 130), ('window_null', 4, 140)) L(ITEM, CLS, SORT_KEY)
LEFT JOIN (SELECT CLS, COUNT(*) AS N FROM tmp3_win GROUP BY CLS) H ON L.CLS = H.CLS
UNION ALL
SELECT 'B_TREATMENT', L.ITEM, CAST(NULL AS VARCHAR), 'unit_count', COALESCE(H.N, 0)::VARCHAR, L.SORT_KEY
FROM (VALUES ('hops_0', 0, 210), ('hops_1', 1, 220), ('hops_2', 2, 230), ('hops_3plus', 3, 240)) L(ITEM, HOPS, SORT_KEY)
LEFT JOIN (SELECT HOPS, COUNT(*) AS N FROM tmp3_hops GROUP BY HOPS) H ON L.HOPS = H.HOPS
UNION ALL
SELECT 'B_TREATMENT', 'chain_not_rebuilt', CAST(NULL AS VARCHAR), 'unit_count',
    ((SELECT COUNT(*) FROM tmp3_m) - (SELECT COUNT(*) FROM tmp3_ch))::VARCHAR, 250
UNION ALL
SELECT 'B_TREATMENT', L.ITEM, CAST(NULL AS VARCHAR), 'unit_count', COALESCE(H.N, 0)::VARCHAR, L.SORT_KEY
FROM (VALUES ('cand_rows_0', 310), ('cand_rows_1', 320), ('cand_rows_2plus', 330),
             ('cand_2plus_rates_differ', 340), ('cand_2plus_rates_same', 350)) L(ITEM, SORT_KEY)
LEFT JOIN (
    SELECT CASE WHEN N_CAND = 0 THEN 'cand_rows_0' WHEN N_CAND = 1 THEN 'cand_rows_1' ELSE 'cand_rows_2plus' END AS ITEM, COUNT(*) AS N
    FROM tmp3_candn
    GROUP BY 1
    UNION ALL
    SELECT CASE WHEN N_RATES > 1 THEN 'cand_2plus_rates_differ' ELSE 'cand_2plus_rates_same' END, COUNT(*)
    FROM tmp3_candn
    WHERE N_CAND >= 2
    GROUP BY 1
) H ON L.ITEM = H.ITEM
UNION ALL
SELECT 'B_TREATMENT', L.LABEL, '{{C085}}', 'unit_count', COALESCE(H.N, 0)::VARCHAR, 400 + L.ORD
FROM tmp3_bkt L
LEFT JOIN (
    SELECT COALESCE(BK.LABEL, 'date_null') AS LABEL, COUNT(*) AS N
    FROM tmp3_ch C
    LEFT JOIN tmp3_bkt BK ON DATEDIFF('day', C.RELEASE_DATE, C.CONSLD_DATE) BETWEEN BK.LO AND BK.HI
    GROUP BY 1
) H ON L.LABEL = H.LABEL
UNION ALL
SELECT 'B_TREATMENT', L.LABEL, '{{C086}}', 'unit_count', COALESCE(H.N, 0)::VARCHAR, 500 + L.ORD
FROM tmp3_bkt L
LEFT JOIN (
    SELECT COALESCE(BK.LABEL, 'date_null') AS LABEL, COUNT(*) AS N
    FROM tmp3_ch C
    LEFT JOIN tmp3_bkt BK ON DATEDIFF('day', C.RELEASE_DATE, C.GUAR_DATE) BETWEEN BK.LO AND BK.HI
    GROUP BY 1
) H ON L.LABEL = H.LABEL;

-- ====================================================================================================
-- C. Outcome. Questions: what do the termination rows' reason fields hold, by timing (days from the release date to
--    the row's effective date)? Rows = all termination rows of master keys. Value counts per field: top 30 values by
--    row count, the rest as 'other' ((null) = null). Each metric is rows_<bucket>. all_rows = rows per bucket.
--    fill_share = share of rows with the field filled (not null, not blank). gt_0_share = share with the amount > 0.
--    Then, per top-30 transaction code: rows by owner age at the row's date (floor of days from the birth date / 365.25;
--    age_null = no birth date or no row date) and by the charge amount (gt_0, eq_0, null).
-- ====================================================================================================
CREATE OR REPLACE TEMPORARY TABLE tmp3_trb AS
SELECT
    Z.*
    , COALESCE(BK.LABEL, 'date_null') AS BUCKET
    , COALESCE(BK.ORD, 8) AS BUCKET_ORD
    , CASE
        WHEN Z.AGE_N IS NULL THEN 'age_null'
        WHEN Z.AGE_N < 60 THEN 'age_lt60'
        WHEN Z.AGE_N < 70 THEN 'age_60_69'
        WHEN Z.AGE_N < 80 THEN 'age_70_79'
        ELSE 'age_80_plus'
    END AS AGE_B
    , CASE
        WHEN Z.AGE_N IS NULL THEN 5
        WHEN Z.AGE_N < 60 THEN 1
        WHEN Z.AGE_N < 70 THEN 2
        WHEN Z.AGE_N < 80 THEN 3
        ELSE 4
    END AS AGE_O
    , CASE WHEN Z.{{C083}} IS NULL THEN 'surr_null' WHEN Z.{{C083}} > 0 THEN 'surr_gt_0' ELSE 'surr_eq_0' END AS SURR_B
    , CASE WHEN Z.{{C083}} IS NULL THEN 3 WHEN Z.{{C083}} > 0 THEN 1 ELSE 2 END AS SURR_O
FROM (
    SELECT X.*, FLOOR(DATEDIFF('day', X.DOB, X.D) / 365.25) AS AGE_N
    FROM tmp3_tx X
    WHERE X.FN = '{{V08}}'
) Z
LEFT JOIN tmp3_bkt BK
    ON DATEDIFF('day', Z.RELEASE_DATE, Z.D) BETWEEN BK.LO AND BK.HI;

CREATE OR REPLACE TEMPORARY TABLE tmp3_cv AS
SELECT 1 AS ORD, '{{C075}}' AS COL, COALESCE(CAST({{C075}} AS VARCHAR), '(null)') AS V, BUCKET, BUCKET_ORD FROM tmp3_trb
UNION ALL SELECT 2, '{{C076}}', COALESCE(CAST({{C076}} AS VARCHAR), '(null)'), BUCKET, BUCKET_ORD FROM tmp3_trb
UNION ALL SELECT 3, '{{C077}}', COALESCE(CAST({{C077}} AS VARCHAR), '(null)'), BUCKET, BUCKET_ORD FROM tmp3_trb
UNION ALL SELECT 4, '{{C078}}', COALESCE(CAST({{C078}} AS VARCHAR), '(null)'), BUCKET, BUCKET_ORD FROM tmp3_trb
UNION ALL SELECT 5, '{{C079}}', COALESCE(CAST({{C079}} AS VARCHAR), '(null)'), BUCKET, BUCKET_ORD FROM tmp3_trb
UNION ALL SELECT 6, '{{C080}}', COALESCE(CAST({{C080}} AS VARCHAR), '(null)'), BUCKET, BUCKET_ORD FROM tmp3_trb;

CREATE OR REPLACE TEMPORARY TABLE tmp3_cvr AS
SELECT ORD, COL, V, N, ROW_NUMBER() OVER (PARTITION BY ORD ORDER BY N DESC, V) AS RK
FROM (SELECT ORD, COL, V, COUNT(*) AS N FROM tmp3_cv GROUP BY ORD, COL, V);

-- Each field row with its top-30 label.
CREATE OR REPLACE TEMPORARY TABLE tmp3_cvl AS
SELECT
    CV.ORD
    , R.COL
    , CASE WHEN R.RK <= 30 THEN R.V ELSE 'other' END AS LBL
    , LEAST(R.RK, 31) AS RKL
    , CV.BUCKET
    , CV.BUCKET_ORD
FROM tmp3_cv CV
JOIN tmp3_cvr R
    ON CV.ORD = R.ORD AND CV.V = R.V;

-- Transaction-code rows with their top-30 label, for the age and charge cross-tabs.
CREATE OR REPLACE TEMPORARY TABLE tmp3_tc AS
SELECT
    CASE WHEN R.RK <= 30 THEN R.V ELSE 'other' END AS LBL
    , LEAST(R.RK, 31) AS RKL
    , X.AGE_B
    , X.AGE_O
    , X.SURR_B
    , X.SURR_O
FROM tmp3_trb X
JOIN tmp3_cvr R
    ON R.ORD = 1 AND R.V = COALESCE(CAST(X.{{C075}} AS VARCHAR), '(null)');

CREATE OR REPLACE TEMPORARY TABLE tmp3_cs AS
SELECT
    BUCKET
    , BUCKET_ORD
    , AVG(CASE WHEN {{C081}} IS NOT NULL AND TRIM({{C081}}) <> '' THEN 1.0 ELSE 0.0 END) AS FILL_1
    , AVG(CASE WHEN {{C082}} IS NOT NULL AND TRIM({{C082}}) <> '' THEN 1.0 ELSE 0.0 END) AS FILL_2
    , AVG(CASE WHEN {{C083}} > 0 THEN 1.0 ELSE 0.0 END) AS GT0_1
    , AVG(CASE WHEN {{C084}} > 0 THEN 1.0 ELSE 0.0 END) AS GT0_2
FROM tmp3_trb
GROUP BY BUCKET, BUCKET_ORD;

CREATE OR REPLACE TEMPORARY TABLE tmp3_out_c AS
SELECT 'C_OUTCOME' AS SECTION, 'all_rows' AS ITEM, CAST(NULL AS VARCHAR) AS COLUMN_NAME, 'rows_' || BUCKET AS METRIC, COUNT(*)::VARCHAR AS VALUE, 100 + BUCKET_ORD AS SORT_KEY
FROM tmp3_trb
GROUP BY BUCKET, BUCKET_ORD
UNION ALL
SELECT 'C_OUTCOME', 'fill_share', '{{C081}}', 'rows_' || BUCKET, ROUND(FILL_1, 4)::VARCHAR, 1100 + BUCKET_ORD FROM tmp3_cs
UNION ALL
SELECT 'C_OUTCOME', 'fill_share', '{{C082}}', 'rows_' || BUCKET, ROUND(FILL_2, 4)::VARCHAR, 1200 + BUCKET_ORD FROM tmp3_cs
UNION ALL
SELECT 'C_OUTCOME', 'gt_0_share', '{{C083}}', 'rows_' || BUCKET, ROUND(GT0_1, 4)::VARCHAR, 1300 + BUCKET_ORD FROM tmp3_cs
UNION ALL
SELECT 'C_OUTCOME', 'gt_0_share', '{{C084}}', 'rows_' || BUCKET, ROUND(GT0_2, 4)::VARCHAR, 1400 + BUCKET_ORD FROM tmp3_cs
UNION ALL
SELECT 'C_OUTCOME', LBL, COL, 'rows_' || BUCKET, COUNT(*)::VARCHAR, ORD * 100000 + RKL * 100 + BUCKET_ORD
FROM tmp3_cvl
GROUP BY ORD, COL, LBL, RKL, BUCKET, BUCKET_ORD
UNION ALL
SELECT 'C_OUTCOME', LBL, '{{C075}}', 'rows_' || AGE_B, COUNT(*)::VARCHAR, 700000 + RKL * 100 + AGE_O
FROM tmp3_tc
GROUP BY LBL, RKL, AGE_B, AGE_O
UNION ALL
SELECT 'C_OUTCOME', LBL, '{{C075}}', 'rows_' || SURR_B, COUNT(*)::VARCHAR, 700000 + RKL * 100 + 10 + SURR_O
FROM tmp3_tc
GROUP BY LBL, RKL, SURR_B, SURR_O;

-- ====================================================================================================
-- D. Partial withdrawals. Population: master keys in force at the release date (no termination row dated before it).
--    Rows: their non-termination transactions dated 0 to 90 days after the release date. By function code: rows and
--    units (top 30, rest 'other'). units_with_txn / units_with_withdrawal (withdrawal amount > 0). The withdrawal
--    total (sum of the amounts > 0 in the window) as a share of the master's account value at the release date:
--    wd_share_0_10 (< 10%), wd_share_10_50, wd_share_50_90, wd_share_90_plus; wd_av_null_or_0 = no usable account
--    value; wd_none = no withdrawal. Per group: units, and those whose first termination row is within 0..90 days
--    after the release date or later than that.
-- ====================================================================================================
CREATE OR REPLACE TEMPORARY TABLE tmp3_inf AS
SELECT M.KEY_ID, M.RELEASE_DATE, M.ACCT_VAL, T.FIRST_TRM
FROM tmp3_m M
LEFT JOIN (
    SELECT KEY_ID, MIN(D) AS FIRST_TRM
    FROM tmp3_tx
    WHERE FN = '{{V08}}'
    GROUP BY KEY_ID
) T ON M.KEY_ID = T.KEY_ID
WHERE T.FIRST_TRM IS NULL OR T.FIRST_TRM >= M.RELEASE_DATE;

CREATE OR REPLACE TEMPORARY TABLE tmp3_pw AS
SELECT X.KEY_ID, COALESCE(X.FN, '(null)') AS FN, X.{{C084}} AS WDL
FROM tmp3_tx X
JOIN tmp3_inf I
    ON X.KEY_ID = I.KEY_ID
WHERE COALESCE(X.FN, '') <> '{{V08}}'
    AND DATEDIFF('day', I.RELEASE_DATE, X.D) BETWEEN 0 AND 90;

CREATE OR REPLACE TEMPORARY TABLE tmp3_pwr AS
SELECT FN, ROW_NUMBER() OVER (ORDER BY COUNT(*) DESC, FN) AS RK
FROM tmp3_pw
GROUP BY FN;

CREATE OR REPLACE TEMPORARY TABLE tmp3_pp AS
SELECT
    I.KEY_ID
    , CASE
        WHEN COALESCE(W.TOT, 0) <= 0 THEN 'wd_none'
        WHEN I.ACCT_VAL IS NULL OR I.ACCT_VAL <= 0 THEN 'wd_av_null_or_0'
        WHEN W.TOT / I.ACCT_VAL < 0.1 THEN 'wd_share_0_10'
        WHEN W.TOT / I.ACCT_VAL < 0.5 THEN 'wd_share_10_50'
        WHEN W.TOT / I.ACCT_VAL < 0.9 THEN 'wd_share_50_90'
        ELSE 'wd_share_90_plus'
    END AS GRP
    , CASE
        WHEN I.FIRST_TRM IS NULL THEN 'none'
        WHEN DATEDIFF('day', I.RELEASE_DATE, I.FIRST_TRM) <= 90 THEN 'in_window'
        ELSE 'after_window'
    END AS TRM_G
FROM tmp3_inf I
LEFT JOIN (
    SELECT KEY_ID, SUM(CASE WHEN WDL > 0 THEN WDL END) AS TOT
    FROM tmp3_pw
    GROUP BY KEY_ID
) W ON I.KEY_ID = W.KEY_ID;

CREATE OR REPLACE TEMPORARY TABLE tmp3_out_d AS
SELECT 'D_PARTIAL_WD' AS SECTION, 'in_force_at_release' AS ITEM, CAST(NULL AS VARCHAR) AS COLUMN_NAME, 'unit_count' AS METRIC, COUNT(*)::VARCHAR AS VALUE, 10 AS SORT_KEY
FROM tmp3_inf
UNION ALL
SELECT 'D_PARTIAL_WD', 'units_with_txn', CAST(NULL AS VARCHAR), 'unit_count', COUNT(DISTINCT KEY_ID)::VARCHAR, 20
FROM tmp3_pw
UNION ALL
SELECT 'D_PARTIAL_WD', 'units_with_withdrawal', '{{C084}}', 'unit_count', COUNT(DISTINCT KEY_ID)::VARCHAR, 30
FROM tmp3_pw
WHERE WDL > 0
UNION ALL
SELECT 'D_PARTIAL_WD', Z.LBL, '{{C015}}', 'row_count', COUNT(*)::VARCHAR, 1000 + Z.RKL
FROM (SELECT CASE WHEN R.RK <= 30 THEN R.FN ELSE 'other' END AS LBL, LEAST(R.RK, 31) AS RKL
      FROM tmp3_pw W JOIN tmp3_pwr R ON W.FN = R.FN) Z
GROUP BY Z.LBL, Z.RKL
UNION ALL
SELECT 'D_PARTIAL_WD', Z.LBL, '{{C015}}', 'unit_count', COUNT(DISTINCT Z.KEY_ID)::VARCHAR, 2000 + Z.RKL
FROM (SELECT W.KEY_ID, CASE WHEN R.RK <= 30 THEN R.FN ELSE 'other' END AS LBL, LEAST(R.RK, 31) AS RKL
      FROM tmp3_pw W JOIN tmp3_pwr R ON W.FN = R.FN) Z
GROUP BY Z.LBL, Z.RKL
UNION ALL
SELECT 'D_PARTIAL_WD', L.GRP, CAST(NULL AS VARCHAR), M.METRIC, COALESCE(H.N, 0)::VARCHAR, 3000 + L.ORD * 10 + M.ORD
FROM (VALUES ('wd_none', 1), ('wd_share_0_10', 2), ('wd_share_10_50', 3), ('wd_share_50_90', 4), ('wd_share_90_plus', 5), ('wd_av_null_or_0', 6)) L(GRP, ORD)
CROSS JOIN (VALUES ('unit_count', 1), ('terminated_0_90', 2), ('terminated_after_90', 3)) M(METRIC, ORD)
LEFT JOIN (
    SELECT GRP, 'unit_count' AS METRIC, COUNT(*) AS N FROM tmp3_pp GROUP BY GRP
    UNION ALL
    SELECT GRP, 'terminated_0_90', COUNT(*) FROM tmp3_pp WHERE TRM_G = 'in_window' GROUP BY GRP
    UNION ALL
    SELECT GRP, 'terminated_after_90', COUNT(*) FROM tmp3_pp WHERE TRM_G = 'after_window' GROUP BY GRP
) H ON L.GRP = H.GRP AND M.METRIC = H.METRIC;

-- ====================================================================================================
-- E. Selection. Questions: of the population units with an issue transaction, details and product (02's step 4),
--    which predicate of the rate join fails first, in build order: no initial rate rows for the company and plan /
--    rows but the rate date is in no window (or a date is missing) / a window but the deposit is below every
--    band minimum there. Per unit the best of its attempts is used. linked = all predicates hold.
--    agree_nodep_*: 02's section F (issue rate against the linked initial rate, tolerance 0.000001) with the deposit
--    predicate dropped, the highest band minimum then latest rate start then highest item kept per unit.
--    Units lost at the issue-transaction join (population minus 02's step 2): lost_no_txn_rows = no transaction row of
--    any function; lost_rows_none_issue_function = rows, none with the issue function; lost_issue_rows_present = an
--    issue row exists (should be 0: a date that does not parse does not drop a unit at that join).
--    issue_eff_date_unparsed = units with an issue row whose effective date does not parse (they stay in the join and
--    fail later at the date window).
-- ====================================================================================================
CREATE OR REPLACE TEMPORARY TABLE tmp3_sel AS
SELECT
    O.KEY_ID
    , MAX(CASE
        WHEN R.{{C042}} IS NULL THEN 0
        WHEN R.{{C040}} IS NOT NULL AND O.RATE_DATE BETWEEN R.{{C040}} AND R.{{C041}} THEN
            CASE WHEN O.DEPOSIT >= R.{{C045}} THEN 3 ELSE 2 END
        ELSE 1
    END) AS LVL
FROM tmp_oa4 O
LEFT JOIN tmp3_ri R
    ON O.COMPANY = R.{{C042}}
        AND O.PLAN_CODE = R.{{C043}}
WHERE O.KEY_ID IN (SELECT KEY_ID FROM tmp_pop)
GROUP BY O.KEY_ID;

CREATE OR REPLACE TEMPORARY TABLE tmp3_agree AS
SELECT
    B.KEY_ID
    , CASE
        WHEN Q.QKEY IS NULL THEN 'no_link'
        WHEN Q.ISS_RATE IS NULL OR Q.INIT_CURRENT IS NULL THEN 'null_rate'
        WHEN ABS(Q.ISS_RATE - Q.INIT_CURRENT) < 0.000001 THEN 'equal'
        WHEN ABS(Q.ISS_RATE * 100 - Q.INIT_CURRENT) < 0.000001 THEN 'equal_x100'
        WHEN ABS(Q.ISS_RATE / 100 - Q.INIT_CURRENT) < 0.000001 THEN 'equal_div100'
        ELSE 'other'
    END AS ITEM
FROM (SELECT DISTINCT KEY_ID FROM tmp_oa4 WHERE KEY_ID IN (SELECT KEY_ID FROM tmp_pop)) B
LEFT JOIN (
    SELECT O.KEY_ID AS QKEY, O.ISS_RATE, R.{{C046}} AS INIT_CURRENT
    FROM tmp_oa4 O
    JOIN tmp3_ri R
        ON O.COMPANY = R.{{C042}}
            AND O.PLAN_CODE = R.{{C043}}
            AND R.{{C040}} IS NOT NULL
            AND O.RATE_DATE BETWEEN R.{{C040}} AND R.{{C041}}
    QUALIFY ROW_NUMBER() OVER (PARTITION BY O.KEY_ID ORDER BY R.{{C045}} DESC, R.{{C040}} DESC, R.{{C047}} DESC) = 1
) Q ON B.KEY_ID = Q.QKEY;

CREATE OR REPLACE TEMPORARY TABLE tmp3_lost AS
SELECT
    L.KEY_ID
    , CASE
        WHEN COUNT(T.{{C010}}) = 0 THEN 'lost_no_txn_rows'
        WHEN SUM(CASE WHEN T.{{C015}} = '{{V07}}' THEN 1 ELSE 0 END) = 0 THEN 'lost_rows_none_issue_function'
        ELSE 'lost_issue_rows_present'
    END AS ITEM
FROM (
    SELECT P.KEY_ID
    FROM (SELECT DISTINCT KEY_ID FROM tmp_pop) P
    LEFT JOIN tmp_iss I ON P.KEY_ID = I.{{C010}}
    WHERE I.{{C010}} IS NULL
) L
LEFT JOIN {{T03}} T
    ON L.KEY_ID = T.{{C010}}
GROUP BY L.KEY_ID;

CREATE OR REPLACE TEMPORARY TABLE tmp3_out_e AS
SELECT 'E_SELECTION' AS SECTION, 'base_units' AS ITEM, CAST(NULL AS VARCHAR) AS COLUMN_NAME, 'unit_count' AS METRIC, COUNT(*)::VARCHAR AS VALUE, 10 AS SORT_KEY
FROM tmp3_sel
UNION ALL
SELECT 'E_SELECTION', L.ITEM, CAST(NULL AS VARCHAR), 'unit_count', COALESCE(H.N, 0)::VARCHAR, L.SORT_KEY
FROM (VALUES ('linked', 3, 20), ('deposit_below_minimum', 2, 30), ('no_date_window', 1, 40), ('no_rate_rows_for_plan', 0, 50)) L(ITEM, LVL, SORT_KEY)
LEFT JOIN (SELECT LVL, COUNT(*) AS N FROM tmp3_sel GROUP BY LVL) H ON L.LVL = H.LVL
UNION ALL
SELECT 'E_SELECTION', 'agree_nodep_' || L.ITEM, CAST(NULL AS VARCHAR), 'unit_count', COALESCE(H.N, 0)::VARCHAR, L.SORT_KEY
FROM (VALUES ('equal', 110), ('equal_x100', 120), ('equal_div100', 130), ('other', 140), ('null_rate', 150), ('no_link', 160)) L(ITEM, SORT_KEY)
LEFT JOIN (SELECT ITEM, COUNT(*) AS N FROM tmp3_agree GROUP BY ITEM) H ON L.ITEM = H.ITEM
UNION ALL
SELECT 'E_SELECTION', 'lost_issue_join_total', CAST(NULL AS VARCHAR), 'unit_count', COUNT(*)::VARCHAR, 210
FROM tmp3_lost
UNION ALL
SELECT 'E_SELECTION', L.ITEM, CAST(NULL AS VARCHAR), 'unit_count', COALESCE(H.N, 0)::VARCHAR, L.SORT_KEY
FROM (VALUES ('lost_no_txn_rows', 220), ('lost_rows_none_issue_function', 230), ('lost_issue_rows_present', 240)) L(ITEM, SORT_KEY)
LEFT JOIN (SELECT ITEM, COUNT(*) AS N FROM tmp3_lost GROUP BY ITEM) H ON L.ITEM = H.ITEM
UNION ALL
SELECT 'E_SELECTION', 'issue_eff_date_unparsed', '{{C011}}', 'unit_count', COUNT(DISTINCT P.KEY_ID)::VARCHAR, 250
FROM (SELECT DISTINCT KEY_ID FROM tmp_pop) P
JOIN tmp_iss I ON P.KEY_ID = I.{{C010}}
WHERE I.{{C011}} IS NULL;

-- ====================================================================================================
-- F. Band decoding. Questions: what do the band code values (the code column the build's CASE reads) and the rate
--    table's separate projected band column look like? rate_row_count per value of each (all rate rows, top 30,
--    rest 'other'), and per pair code|band (top 60). Then, for population units (as in E) whose issue rate x100
--    equals the current rate of an initial rate row whose date window holds the rate date (no deposit predicate):
--    per code value of the matching rows, units and the deposit min / p10 / p50 / p90 / max. all_* = every unit
--    matching that code (a unit matching 2+ codes counts under each); unique_* = only units matching one code.
--    matched_units / matched_units_2plus_codes count the units themselves.
-- ====================================================================================================
CREATE OR REPLACE TEMPORARY TABLE tmp3_rv AS
SELECT COALESCE(CAST({{C044}} AS VARCHAR), '(null)') AS CODE_V, COALESCE(CAST({{C087}} AS VARCHAR), '(null)') AS BAND_V
FROM tmp3_rr;

CREATE OR REPLACE TEMPORARY TABLE tmp3_fm AS
SELECT KEY_ID, CODE_V, DEPOSIT, COUNT(*) OVER (PARTITION BY KEY_ID) AS N_CODES
FROM (
    SELECT O.KEY_ID, COALESCE(CAST(R.{{C044}} AS VARCHAR), '(null)') AS CODE_V, MAX(O.DEPOSIT) AS DEPOSIT
    FROM tmp_oa4 O
    JOIN tmp3_ri R
        ON O.COMPANY = R.{{C042}}
            AND O.PLAN_CODE = R.{{C043}}
            AND R.{{C040}} IS NOT NULL
            AND O.RATE_DATE BETWEEN R.{{C040}} AND R.{{C041}}
            AND ABS(O.ISS_RATE * 100 - R.{{C046}}) < 0.000001
    WHERE O.KEY_ID IN (SELECT KEY_ID FROM tmp_pop)
    GROUP BY O.KEY_ID, COALESCE(CAST(R.{{C044}} AS VARCHAR), '(null)')
);

CREATE OR REPLACE TEMPORARY TABLE tmp3_fs AS
SELECT
    U.*
    , ROW_NUMBER() OVER (PARTITION BY U.SCOPE ORDER BY U.CODE_V) * 10 + CASE WHEN U.SCOPE = 'all' THEN 5000 ELSE 6000 END AS SK
FROM (
    SELECT
        'all' AS SCOPE, CODE_V, COUNT(*) AS N, MIN(DEPOSIT) AS D_MIN
        , PERCENTILE_CONT(0.1) WITHIN GROUP (ORDER BY DEPOSIT) AS D_P10
        , PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY DEPOSIT) AS D_P50
        , PERCENTILE_CONT(0.9) WITHIN GROUP (ORDER BY DEPOSIT) AS D_P90
        , MAX(DEPOSIT) AS D_MAX
    FROM tmp3_fm
    GROUP BY CODE_V
    UNION ALL
    SELECT
        'unique', CODE_V, COUNT(*), MIN(DEPOSIT)
        , PERCENTILE_CONT(0.1) WITHIN GROUP (ORDER BY DEPOSIT)
        , PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY DEPOSIT)
        , PERCENTILE_CONT(0.9) WITHIN GROUP (ORDER BY DEPOSIT)
        , MAX(DEPOSIT)
    FROM tmp3_fm
    WHERE N_CODES = 1
    GROUP BY CODE_V
) U;

CREATE OR REPLACE TEMPORARY TABLE tmp3_out_f AS
SELECT 'F_BANDS' AS SECTION, Z.LBL AS ITEM, '{{C044}}' AS COLUMN_NAME, 'rate_row_count' AS METRIC, SUM(Z.N)::VARCHAR AS VALUE, 1000 + Z.RKL AS SORT_KEY
FROM (SELECT CASE WHEN RK <= 30 THEN CODE_V ELSE 'other' END AS LBL, LEAST(RK, 31) AS RKL, N
      FROM (SELECT CODE_V, COUNT(*) AS N, ROW_NUMBER() OVER (ORDER BY COUNT(*) DESC, CODE_V) AS RK FROM tmp3_rv GROUP BY CODE_V)) Z
GROUP BY Z.LBL, Z.RKL
UNION ALL
SELECT 'F_BANDS', Z.LBL, '{{C087}}', 'rate_row_count', SUM(Z.N)::VARCHAR, 2000 + Z.RKL
FROM (SELECT CASE WHEN RK <= 30 THEN BAND_V ELSE 'other' END AS LBL, LEAST(RK, 31) AS RKL, N
      FROM (SELECT BAND_V, COUNT(*) AS N, ROW_NUMBER() OVER (ORDER BY COUNT(*) DESC, BAND_V) AS RK FROM tmp3_rv GROUP BY BAND_V)) Z
GROUP BY Z.LBL, Z.RKL
UNION ALL
SELECT 'F_BANDS', Z.LBL, '{{C044}}|{{C087}}', 'rate_row_count', SUM(Z.N)::VARCHAR, 3000 + Z.RKL
FROM (SELECT CASE WHEN RK <= 60 THEN CODE_V || '|' || BAND_V ELSE 'other' END AS LBL, LEAST(RK, 61) AS RKL, N
      FROM (SELECT CODE_V, BAND_V, COUNT(*) AS N, ROW_NUMBER() OVER (ORDER BY COUNT(*) DESC, CODE_V, BAND_V) AS RK
            FROM tmp3_rv GROUP BY CODE_V, BAND_V)) Z
GROUP BY Z.LBL, Z.RKL
UNION ALL
SELECT 'F_BANDS', 'matched_units', CAST(NULL AS VARCHAR), 'unit_count', COUNT(DISTINCT KEY_ID)::VARCHAR, 4010
FROM tmp3_fm
UNION ALL
SELECT 'F_BANDS', 'matched_units_2plus_codes', CAST(NULL AS VARCHAR), 'unit_count', COUNT(DISTINCT KEY_ID)::VARCHAR, 4020
FROM tmp3_fm
WHERE N_CODES > 1
UNION ALL
SELECT 'F_BANDS', CODE_V, '{{C044}}', SCOPE || '_unit_count', N::VARCHAR, SK + 1
FROM tmp3_fs
UNION ALL
SELECT 'F_BANDS', CODE_V, '{{C014}}', SCOPE || '_deposit_min', D_MIN::VARCHAR, SK + 2
FROM tmp3_fs
UNION ALL
SELECT 'F_BANDS', CODE_V, '{{C014}}', SCOPE || '_deposit_p10', D_P10::VARCHAR, SK + 3
FROM tmp3_fs
UNION ALL
SELECT 'F_BANDS', CODE_V, '{{C014}}', SCOPE || '_deposit_p50', D_P50::VARCHAR, SK + 4
FROM tmp3_fs
UNION ALL
SELECT 'F_BANDS', CODE_V, '{{C014}}', SCOPE || '_deposit_p90', D_P90::VARCHAR, SK + 5
FROM tmp3_fs
UNION ALL
SELECT 'F_BANDS', CODE_V, '{{C014}}', SCOPE || '_deposit_max', D_MAX::VARCHAR, SK + 6
FROM tmp3_fs;

-- ====================================================================================================
-- G. Rate variation. Question: how much do the follow-on rates vary within a release-month x plan cell?
--    cells; cells by number of distinct follow-on rates (rounded to 4 decimals; 0 = all null; 3plus = 3 or more);
--    master keys per cell: p50 and max.
-- ====================================================================================================
CREATE OR REPLACE TEMPORARY TABLE tmp3_cell AS
SELECT
    DATE_TRUNC('month', RELEASE_DATE) AS MO
    , PLAN_CD
    , COUNT(*) AS N_POL
    , COUNT(DISTINCT ROUND(FOLLOW_RATE, 4)) AS N_RATES
FROM tmp3_m
GROUP BY 1, 2;

CREATE OR REPLACE TEMPORARY TABLE tmp3_out_g AS
SELECT 'G_VARIATION' AS SECTION, 'cells' AS ITEM, CAST(NULL AS VARCHAR) AS COLUMN_NAME, 'cell_count' AS METRIC, COUNT(*)::VARCHAR AS VALUE, 10 AS SORT_KEY
FROM tmp3_cell
UNION ALL
SELECT 'G_VARIATION', L.ITEM, CAST(NULL AS VARCHAR), 'cell_count', COALESCE(H.N, 0)::VARCHAR, L.SORT_KEY
FROM (VALUES ('cells_rates_0', 20), ('cells_rates_1', 30), ('cells_rates_2', 40), ('cells_rates_3plus', 50)) L(ITEM, SORT_KEY)
LEFT JOIN (
    SELECT CASE WHEN N_RATES = 0 THEN 'cells_rates_0' WHEN N_RATES = 1 THEN 'cells_rates_1'
                WHEN N_RATES = 2 THEN 'cells_rates_2' ELSE 'cells_rates_3plus' END AS ITEM, COUNT(*) AS N
    FROM tmp3_cell
    GROUP BY 1
) H ON L.ITEM = H.ITEM
UNION ALL
SELECT 'G_VARIATION', 'units_per_cell', CAST(NULL AS VARCHAR), 'p50', MEDIAN(N_POL)::VARCHAR, 60
FROM tmp3_cell
UNION ALL
SELECT 'G_VARIATION', 'units_per_cell', CAST(NULL AS VARCHAR), 'max', MAX(N_POL)::VARCHAR, 70
FROM tmp3_cell;

-- ====================================================================================================
-- H. Owner age under 18 at issue. Question: how many master keys have an issue age below 18?
-- ====================================================================================================
CREATE OR REPLACE TEMPORARY TABLE tmp3_out_h AS
SELECT 'H_AGE' AS SECTION, 'issue_age_lt_18' AS ITEM, '{{C058}}' AS COLUMN_NAME, 'unit_count' AS METRIC, COUNT(*)::VARCHAR AS VALUE, 10 AS SORT_KEY
FROM tmp3_m
WHERE ISS_AGE < 18;

-- ====================================================================================================
-- RESULT: everything, ordered by section then sort key (the sort key is dropped).
-- ====================================================================================================
SELECT * EXCLUDE (SORT_KEY)
FROM (
    SELECT * FROM tmp3_out_a
    UNION ALL SELECT * FROM tmp3_out_b
    UNION ALL SELECT * FROM tmp3_out_c
    UNION ALL SELECT * FROM tmp3_out_d
    UNION ALL SELECT * FROM tmp3_out_e
    UNION ALL SELECT * FROM tmp3_out_f
    UNION ALL SELECT * FROM tmp3_out_g
    UNION ALL SELECT * FROM tmp3_out_h
)
ORDER BY SECTION, SORT_KEY, ITEM, COLUMN_NAME, METRIC;
