"""Индексы по полям поиска и фильтрации."""
from alembic import op

revision = "0006_search_indexes"
down_revision = "0005_constraints"
branch_labels = None
depends_on = None


def upgrade():
    op.create_index("ix_сессия_дата_записи", "сессия", ["дата_записи"], if_not_exists=True)
    op.create_index("ix_оценка_итоговый_балл", "оценка", ["итоговый_балл"], if_not_exists=True)
    op.create_index("ix_спортсмен_фио", "спортсмен", ["ФИО"], if_not_exists=True)
    op.create_index("ix_найденная_ошибка_важность", "найденная_ошибка", ["важность"], if_not_exists=True)


def downgrade():
    op.drop_index("ix_найденная_ошибка_важность", table_name="найденная_ошибка")
    op.drop_index("ix_спортсмен_фио", table_name="спортсмен")
    op.drop_index("ix_оценка_итоговый_балл", table_name="оценка")
    op.drop_index("ix_сессия_дата_записи", table_name="сессия")
