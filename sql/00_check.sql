-- Checks the login: the role, warehouse, database, schema and version this session got.
-- Run with F5.
SELECT CURRENT_ROLE() AS role, CURRENT_WAREHOUSE() AS warehouse, CURRENT_DATABASE() AS database, CURRENT_SCHEMA() AS schema, CURRENT_VERSION() AS version;
