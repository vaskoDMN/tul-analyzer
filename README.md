# Tul Analyzer — курсовая работа

Система компьютерного зрения для анализа техники выполнения формальных комплексов (тулей) тхэквондо ITF.

## Запуск
1. PostgreSQL 19 (порт 5432, БД `tul_analyzer`, пользователь `app_user`).
2. `cd C:\Users\sereg\OneDrive\Desktop\Kursach\tul_analyzer`
3. `.venv\Scripts\python.exe -m uvicorn app.main:app`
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
