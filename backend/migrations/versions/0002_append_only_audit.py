"""Make audit_events append-only at the database level (PostgreSQL)."""
import os
import re

from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade():
    if op.get_bind().dialect.name != "postgresql":
        return
    op.execute("""
        CREATE FUNCTION audit_append_only() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN RAISE EXCEPTION 'audit_events is append-only'; END $$""")
    op.execute("""CREATE TRIGGER audit_no_change BEFORE UPDATE OR DELETE ON audit_events
                  FOR EACH ROW EXECUTE FUNCTION audit_append_only()""")
    op.execute("""CREATE TRIGGER audit_no_truncate BEFORE TRUNCATE ON audit_events
                  FOR EACH STATEMENT EXECUTE FUNCTION audit_append_only()""")
    role = os.environ.get("APP_DB_ROLE", "")
    if role:
        if not re.fullmatch(r"[a-z_][a-z0-9_]*", role):
            raise ValueError("invalid APP_DB_ROLE")
        op.execute(f"GRANT USAGE ON SCHEMA public TO {role}")
        op.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO {role}")
        op.execute(f"GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO {role}")
        op.execute(f"REVOKE UPDATE, DELETE, TRUNCATE ON audit_events FROM {role}")


def downgrade():
    if op.get_bind().dialect.name != "postgresql":
        return
    op.execute("DROP TRIGGER audit_no_change ON audit_events")
    op.execute("DROP TRIGGER audit_no_truncate ON audit_events")
    op.execute("DROP FUNCTION audit_append_only()")
