import os, sys, pathlib, subprocess

ROOT = pathlib.Path.cwd()
VENV_PY = str(ROOT / ".venv" / "Scripts" / "python.exe")

# 1. Создаём 4 дополнительные миграции Alembic вручную (002..005)
versions = ROOT / "alembic" / "versions"
versions.mkdir(parents=True, exist_ok=True)

def write_rev(rev_id, down_rev, filename, up_sql, down_sql, doc):
    content = f'''"""{doc}

Revision ID: {rev_id}
Revises: {down_rev}
"""
from alembic import op
import sqlalchemy as sa

revision = '{rev_id}'
down_revision = '{down_rev}'
branch_labels = None
depends_on = None


def upgrade() -> None:
{up_sql}


def downgrade() -> None:
{down_sql}
'''
    (versions / filename).write_text(content, encoding="utf-8")

# Найдём текущий head (первую миграцию)
existing = sorted(versions.glob("*_init.py"))
if not existing:
    print("ERROR: init migration not found"); sys.exit(1)
init_rev = existing[0].name.split("_")[0]
print("init revision:", init_rev)

write_rev(
    "0002_add_indexes", init_rev, "0002_add_indexes.py",
    """    op.create_index('ix_сессия_id_спортсмена', 'сессия', ['id_спортсмена'])
    op.create_index('ix_сессия_id_туля', 'сессия', ['id_туля'])
    op.create_index('ix_кадр_сессии_id_сессии', 'кадр_сессии', ['id_сессии'])
    op.create_index('ix_найденная_ошибка_id_оценки', 'найденная_ошибка', ['id_оценки'])
    op.create_index('ix_оценка_id_сессии', 'оценка', ['id_сессии'])""",
    """    op.drop_index('ix_оценка_id_сессии', 'оценка')
    op.drop_index('ix_найденная_ошибка_id_оценки', 'найденная_ошибка')
    op.drop_index('ix_кадр_сессии_id_сессии', 'кадр_сессии')
    op.drop_index('ix_сессия_id_туля', 'сессия')
    op.drop_index('ix_сессия_id_спортсмена', 'сессия')""",
    "Add indexes on FK columns"
)

write_rev(
    "0003_seed_roles", "0002_add_indexes", "0003_seed_roles.py",
    """    op.execute(\"\"\"
        INSERT INTO роль (название_роли, описание)
        VALUES ('Администратор', 'Полный доступ'),
               ('Тренер', 'Работа со спортсменами и сессиями'),
               ('Спортсмен', 'Просмотр своих сессий')
        ON CONFLICT (название_роли) DO NOTHING;
    \"\"\")
    op.execute(\"\"\"
        INSERT INTO тип_движения (название)
        VALUES ('Normal'), ('Fast'), ('Continuous')
        ON CONFLICT (название) DO NOTHING;
    \"\"\")""",
    """    op.execute("DELETE FROM тип_движения WHERE название IN ('Normal','Fast','Continuous')")
    op.execute("DELETE FROM роль WHERE название_роли IN ('Администратор','Тренер','Спортсмен')")""",
    "Data migration: seed base roles and movement types"
)

write_rev(
    "0004_matview_progress", "0003_seed_roles", "0004_matview_progress.py",
    """    op.execute(\"\"\"
        CREATE MATERIALIZED VIEW IF NOT EXISTS mv_athlete_progress AS
        SELECT с.id_спортсмена,
               COUNT(*) AS sessions_count,
               ROUND(AVG(о.итоговый_балл)::numeric, 2) AS avg_score,
               MAX(с.дата_записи) AS last_session
        FROM сессия с
        JOIN оценка о ON о.id_сессии = с.id_сессии
        WHERE с.является_эталоном = FALSE
        GROUP BY с.id_спортсмена;
    \"\"\")
    op.execute("CREATE UNIQUE INDEX IF NOT EXISTS ix_mv_athlete_progress_id ON mv_athlete_progress (id_спортсмена);")""",
    """    op.execute("DROP MATERIALIZED VIEW IF EXISTS mv_athlete_progress;")""",
    "Materialized view for analytics dashboard (Task 10)"
)

write_rev(
    "0005_constraints", "0004_matview_progress", "0005_constraints.py",
    """    op.execute("ALTER TABLE оценка ADD CONSTRAINT chk_оценка_балл CHECK (итоговый_балл >= 0 AND итоговый_балл <= 100);")
    op.execute("ALTER TABLE сессия ADD CONSTRAINT chk_сессия_дата CHECK (дата_записи IS NOT NULL);")""",
    """    op.execute("ALTER TABLE оценка DROP CONSTRAINT IF EXISTS chk_оценка_балл;")
    op.execute("ALTER TABLE сессия DROP CONSTRAINT IF EXISTS chk_сессия_дата;")""",
    "Add CHECK constraints for data integrity"
)

print("Created 4 additional migrations (total 5).")

# Применяем миграции
print("Running alembic upgrade head...")
r = subprocess.run([VENV_PY, "-m", "alembic", "upgrade", "head"], cwd=str(ROOT))
print("alembic upgrade rc:", r.returncode)
r2 = subprocess.run([VENV_PY, "-m", "alembic", "history"], cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8", errors="replace")
print(r2.stdout)

# 2. Бат-файл для планировщика Windows (Задание 3)
bat = ROOT / "scripts" / "scheduled_backup.bat"
bat.write_text(
    "@echo off\n"
    f"cd /d \"{ROOT}\"\n"
    f"\"{VENV_PY}\" scripts\\backup.py >> data\\backup_log.txt 2>&1\n",
    encoding="cp1251"
)
print("Created scripts/scheduled_backup.bat")

# 3. README для сдачи
readme = ROOT / "README.md"
readme.write_text("""# Tul Analyzer — курсовая работа

Система компьютерного зрения для анализа техники выполнения формальных комплексов (тулей) тхэквондо ITF.

## Запуск
1. PostgreSQL 19 (порт 5432, БД `tul_analyzer`, пользователь `app_user`).
2. `cd C:\\Users\\sereg\\OneDrive\\Desktop\\Kursach\\tul_analyzer`
3. `.venv\\Scripts\\python.exe -m uvicorn app.main:app`
4. Открыть http://localhost:8000

## Демо-аккаунты
- `admin / admin123` — Администратор
- `coach1 / coach123` — Тренер
- `athlete1 / athlete123` — Спортсмен

## Реализованные задания
### Базовые
1. **Аутентификация и разграничение доступа** — Argon2-хеши, сессии, роли (`Администратор`, `Тренер`, `Спортсмен`), блокировка пользователей (`/admin/users`), роли СУБД `app_admin`/`app_coach`/`app_athlete` с GRANT/REVOKE.
2. **Отчёты и выгрузка** — 5 параметризованных SQL-отчётов (`/reports/r1`–`r5`, JOIN 3+ таблиц, GROUP BY/HAVING), выгрузка CSV и XLSX с метаданными и UTF-8.
3. **Резервное копирование** — кнопка `/backups`, `scripts/backup.py` (pg_dump + ротация 7 дней + S3), `scripts/restore.py` (восстановление в `tul_analyzer_restore`), `scripts/scheduled_backup.bat` для планировщика Windows.
### Вариативные
4. **Импорт CSV** — `/imports`, загрузка `Chon-ji_rules.csv` с валидацией, нормализацией справочников, транзакцией и журналом `журнал_импорта`.
10. **Аналитика** — `/dashboard` (средний балл, топ ошибок, рейтинг через `RANK() OVER`), материализованное представление `mv_athlete_progress`.
11. **Миграции Alembic** — 5 последовательных миграций (`alembic history`), включая миграцию данных и материализованное представление; поддержан откат (`alembic downgrade`).
""", encoding="utf-8")
print("Updated README.md")
print("DONE")
