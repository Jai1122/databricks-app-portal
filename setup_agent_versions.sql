-- One-time setup (run by an admin): where the portal stores Genie Agent versions.
-- The portal writes here as the APP identity; users never get direct access.

CREATE SCHEMA IF NOT EXISTS workspace.portal_admin
  COMMENT 'Internal tables owned by the observability portal';

CREATE TABLE IF NOT EXISTS workspace.portal_admin.agent_versions (
  space_id    STRING    NOT NULL COMMENT 'Genie Agent (space) ID',
  version     INT       NOT NULL COMMENT '1, 2, 3 ... per agent (never rewritten)',
  title       STRING             COMMENT 'Agent title at this version',
  description STRING             COMMENT 'Agent description at this version',
  config      STRING    NOT NULL COMMENT 'Full serialized_space JSON returned by the Genie API',
  author      STRING             COMMENT 'User who made the change (or "outside the portal")',
  comment     STRING             COMMENT 'Change note',
  source      STRING             COMMENT 'portal | external | restore',
  created_at  TIMESTAMP NOT NULL
) COMMENT 'Version history of Genie Agent configurations, written by the portal';

-- When deployed as a Databricks App, give the app's service principal access
-- (replace <app-sp-application-id>):
-- GRANT USE CATALOG ON CATALOG workspace TO `<app-sp-application-id>`;
-- GRANT USE SCHEMA, SELECT, MODIFY ON SCHEMA workspace.portal_admin TO `<app-sp-application-id>`;
