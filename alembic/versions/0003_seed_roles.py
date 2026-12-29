"""Data migration: seed base roles and movement types

Revision ID: 0003_seed_roles
Revises: 0002_add_indexes
"""
from alembic import op
import sqlalchemy as sa

revision = '0003_seed_roles'
down_revision = '0002_add_indexes'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        INSERT INTO роль (название_роли, описание)
        VALUES ('Администратор', 'Полный доступ'),
               ('Тренер', 'Работа со спортсменами и сессиями'),
               ('Спортсмен', 'Просмотр своих сессий')
        ON CONFLICT (название_роли) DO NOTHING;
    """)
    op.execute("""
        INSERT INTO тип_движения (название)
        VALUES ('Normal'), ('Fast'), ('Continuous')
        ON CONFLICT (название) DO NOTHING;
    """)


def downgrade() -> None:
    op.execute("DELETE FROM тип_движения WHERE название IN ('Normal','Fast','Continuous')")
    op.execute("DELETE FROM роль WHERE название_роли IN ('Администратор','Тренер','Спортсмен')")
