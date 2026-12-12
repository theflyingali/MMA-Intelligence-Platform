-- Grants for mma.serving. DRAFT (2026-12-12): nothing here has been run. Run as the owner, in order, after
-- the owner has approved creating the agent's service principal.
-- Replace <agent-sp> with the agent service principal's application id (a UUID, in backticks).

-- 1. Views (owner): python -m serving.build apply --source mma.silver --target mma.serving
--    The views run with the owner's rights on mma.silver, so readers need no grant on silver itself.

-- 2. The agent's principal: a new service principal, separate from the dashboard's, created in the UI
--    (Settings > Identity and access > Service principals) with an OAuth secret scoped to
--    sql:read:restricted-query, like the dashboard (docs/decisions.md, 2026-11-24 and 2026-11-25).
GRANT USE CATALOG ON CATALOG mma TO `<agent-sp>`;
GRANT USE SCHEMA ON SCHEMA mma.serving TO `<agent-sp>`;
GRANT SELECT ON SCHEMA mma.serving TO `<agent-sp>`;
--    Plus CAN USE on the 2X-Small SQL warehouse (warehouse Permissions in the UI).
--    Nothing on mma.silver, mma.bronze, mma.raw or any eval_ schema.

-- 3. Checks, as the agent principal (expected result in brackets):
--    SELECT count(*) FROM mma.serving.fights                [a number]
--    SELECT count(*) FROM mma.silver.bout                   [PERMISSION_DENIED]
--    DELETE FROM mma.serving.fights WHERE false             [rejected: no MODIFY, and a view]
--    CREATE TABLE mma.serving.x (a INT)                     [PERMISSION_DENIED]
--    And as the owner:
--    SHOW GRANTS `<agent-sp>` ON SCHEMA mma.silver          [no rows]
--    SHOW GRANTS ON SCHEMA workspace.default                [no CREATE for account users; revoked 2026-11-25]

-- 4. Evals: the same views over the pinned snapshot, created with the owner's credentials like the snapshot:
--    python -m serving.build apply --source mma.eval_20261129 --target mma.eval_20261129_serving
--    No grants: eval runs use the owner's credentials.

-- Rollback: DROP SCHEMA mma.serving CASCADE; and delete the service principal (removes its grants).
