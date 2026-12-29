"""Add CHECK constraints for data integrity

Revision ID: 0005_constraints
Revises: 0004_matview_progress
"""
from alembic import op
import sqlalchemy as sa

revision = '0005_constraints'
down_revision = '0004_matview_progress'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE оценка ADD CONSTRAINT chk_оценка_балл CHECK (итоговый_балл >= 0 AND итоговый_балл <= 100);")
    op.execute("ALTER TABLE сессия ADD CONSTRAINT chk_сессия_дата CHECK (дата_записи IS NOT NULL);")


def downgrade() -> None:
    op.execute("ALTER TABLE оценка DROP CONSTRAINT IF EXISTS chk_оценка_балл;")
    op.execute("ALTER TABLE сессия DROP CONSTRAINT IF EXISTS chk_сессия_дата;")
