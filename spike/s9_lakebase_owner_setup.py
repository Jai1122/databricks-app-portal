"""S9 — create the owner-separated schema `spike_gf` and grant the app role limited rights.
Run as the Lakebase project OWNER (your CLI login), AFTER the app's postgres resource exists (that creates the app role).

Usage:  python s9_lakebase_owner_setup.py --app-role <app service principal client id>          # setup
        python s9_lakebase_owner_setup.py --app-role <id> --drop                                   # cleanup
Endpoint from SPIKE_LAKEBASE_ENDPOINT; database from SPIKE_LAKEBASE_DATABASE (default databricks_postgres).
"""
import argparse
import os

import psycopg
from databricks.sdk import WorkspaceClient
from psycopg import sql

ap = argparse.ArgumentParser()
ap.add_argument("--app-role", required=True)
ap.add_argument("--drop", action="store_true")
args = ap.parse_args()

w = WorkspaceClient(profile=os.environ["DATABRICKS_CONFIG_PROFILE"])
endpoint = os.environ["SPIKE_LAKEBASE_ENDPOINT"]
ep = w.postgres.get_endpoint(name=endpoint)
cred = w.postgres.generate_database_credential(endpoint=endpoint)
me = w.current_user.me().user_name
dbname = os.getenv("SPIKE_LAKEBASE_DATABASE", "databricks_postgres")

with psycopg.connect(host=ep.status.hosts.host, dbname=dbname, user=me, password=cred.token,
                     sslmode="require", autocommit=True) as c:
    if args.drop:
        c.execute("DROP SCHEMA IF EXISTS spike_gf CASCADE")
        print("dropped schema spike_gf (the app-owned schema spike_gf_app must be dropped by its owner, the app role)")
        raise SystemExit(0)
    exists = c.execute("SELECT count(*) FROM pg_roles WHERE rolname = %s", (args.app_role,)).fetchone()[0]
    if not exists:
        raise SystemExit("App role not found: add the postgres resource to the app first (that creates the role).")
    r = sql.Identifier(args.app_role)
    for stmt in [
        sql.SQL("CREATE SCHEMA IF NOT EXISTS spike_gf"),
        sql.SQL("CREATE TABLE IF NOT EXISTS spike_gf.t_mutable (id text PRIMARY KEY, v jsonb)"),
        sql.SQL("CREATE TABLE IF NOT EXISTS spike_gf.t_append (id bigserial PRIMARY KEY, v jsonb)"),
        sql.SQL("CREATE OR REPLACE FUNCTION spike_gf.block_changes() RETURNS trigger LANGUAGE plpgsql AS "
                "$$ BEGIN RAISE EXCEPTION 'append-only table'; END $$"),
        sql.SQL("DROP TRIGGER IF EXISTS t_append_block ON spike_gf.t_append"),
        sql.SQL("CREATE TRIGGER t_append_block BEFORE UPDATE OR DELETE ON spike_gf.t_append "
                "FOR EACH ROW EXECUTE FUNCTION spike_gf.block_changes()"),
        sql.SQL("GRANT USAGE ON SCHEMA spike_gf TO {}").format(r),
        sql.SQL("GRANT SELECT, INSERT, UPDATE ON spike_gf.t_mutable TO {}").format(r),
        sql.SQL("GRANT SELECT, INSERT ON spike_gf.t_append TO {}").format(r),
        sql.SQL("GRANT USAGE ON SEQUENCE spike_gf.t_append_id_seq TO {}").format(r),
    ]:
        c.execute(stmt)
    owner_ok = c.execute("SELECT tableowner = %s FROM pg_tables WHERE schemaname='spike_gf' AND tablename='t_append'",
                         (me,)).fetchone()[0]
    print({"schema": "spike_gf", "owned_by_you": owner_ok, "app_role_granted": True,
           "server_version": c.execute("SHOW server_version").fetchone()[0]})
