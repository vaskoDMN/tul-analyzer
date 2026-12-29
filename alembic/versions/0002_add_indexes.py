"""Add indexes on FK columns

Revision ID: 0002_add_indexes
Revises: 6df9106a37ff
"""
from alembic import op
import sqlalchemy as sa

revision = '0002_add_indexes'
down_revision = '6df9106a37ff'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_index('ix_сессия_id_спортсмена', 'сессия', ['id_спортсмена'])
    op.create_index('ix_сессия_id_туля', 'сессия', ['id_туля'])
    op.create_index('ix_кадр_сессии_id_сессии', 'кадр_сессии', ['id_сессии'])
    op.create_index('ix_найденная_ошибка_id_оценки', 'найденная_ошибка', ['id_оценки'])
    op.create_index('ix_оценка_id_сессии', 'оценка', ['id_сессии'])


def downgrade() -> None:
    op.drop_index('ix_оценка_id_сессии', 'оценка')
    op.drop_index('ix_найденная_ошибка_id_оценки', 'найденная_ошибка')
    op.drop_index('ix_кадр_сессии_id_сессии', 'кадр_сессии')
    op.drop_index('ix_сессия_id_туля', 'сессия')
    op.drop_index('ix_сессия_id_спортсмена', 'сессия')
