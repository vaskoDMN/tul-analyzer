"""Materialized view for analytics dashboard (Task 10)

Revision ID: 0004_matview_progress
Revises: 0003_seed_roles
"""
from alembic import op
import sqlalchemy as sa

revision = '0004_matview_progress'
down_revision = '0003_seed_roles'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE MATERIALIZED VIEW IF NOT EXISTS mv_athlete_progress AS
        SELECT с.id_спортсмена,
               COUNT(*) AS sessions_count,
               ROUND(AVG(о.итоговый_балл)::numeric, 2) AS avg_score,
               MAX(с.дата_записи) AS last_session
        FROM сессия с
        JOIN оценка о ON о.id_сессии = с.id_сессии
        WHERE с.является_эталоном = FALSE
        GROUP BY с.id_спортсмена;
    """)
    op.execute("CREATE UNIQUE INDEX IF NOT EXISTS ix_mv_athlete_progress_id ON mv_athlete_progress (id_спортсмена);")


def downgrade() -> None:
    op.execute("DROP MATERIALIZED VIEW IF EXISTS mv_athlete_progress;")
