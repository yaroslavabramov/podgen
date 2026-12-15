"""Maintain a sparse timeline for bounded episode-history pages."""

from pathlib import Path

from alembic import op

revision = "0046_episode_milestones"
down_revision = "0045_runtime_reference_walk"
branch_labels = None
depends_on = None


def upgrade():
    op.execute(Path(__file__).with_suffix(".sql").read_text())


def downgrade():
    op.execute("""
        DROP TRIGGER episode_activity ON episode_production_events;
        DROP FUNCTION project_episode_milestone();
        DROP FUNCTION podgen_episode_milestone(jsonb,text);
        DROP TABLE episode_milestones;
    """)
