"""Invalidate the initiating member's work when their workspace grant changes."""

from alembic import op

revision = "0070_workspace_revocation"
down_revision = "0069_direct_steps"


def upgrade():
    # Account suspension advances every affected membership, including the owner's
    # delegates. Operators can revoke a grant but cannot write or enqueue commands.
    op.execute("""
        CREATE FUNCTION web_revoke_work() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER
        SET search_path = pg_catalog, public, pg_temp AS $$
        BEGIN
            UPDATE web_commands SET status='interrupted', error_code='job_grant_revoked', finished_at=now()
            WHERE project_id=OLD.project_id AND initiator_id=OLD.account_id
              AND grant_revision=OLD.revision AND status IN ('queued','running');
            UPDATE web_auditions SET status='interrupted', error_code='job_grant_revoked',
                updated_at=now(),result=NULL,confirmation_version=confirmation_version+1
            WHERE project_id=OLD.project_id AND initiator_id=OLD.account_id
              AND grant_revision=OLD.revision AND status IN ('queued','running');
            RETURN NULL;
        END $$;
        REVOKE ALL ON FUNCTION web_revoke_work() FROM PUBLIC;
        CREATE TRIGGER web_revoke_work AFTER UPDATE OF revision ON web_memberships
        FOR EACH ROW WHEN (NEW.revision IS DISTINCT FROM OLD.revision)
        EXECUTE FUNCTION web_revoke_work();
    """)


def downgrade():
    op.execute("DROP TRIGGER web_revoke_work ON web_memberships")
    op.execute("DROP FUNCTION web_revoke_work()")
