```markdown
# Tul Analyzer — курсовая работа

Система компьютерного зрения для анализа техники выполнения формальных комплексов (тулей) тхэквондо ITF.

## Стек

Python 3.11, FastAPI, SQLAlchemy 2.0, Alembic, PostgreSQL 19, Jinja2, Bootstrap 5, MediaPipe Pose Landmarker, FastDTW, OpenCV, passlib[argon2], openpyxl, boto3, Faker.

## Запуск

1. PostgreSQL 19 (порт 5432, БД `tul_analyzer`, владелец `app_user`, рабочая роль приложения `app_runtime`).
2. Создать `.env` по образцу `.env.example` (`POSTGRES_USER=app_runtime`, `POSTGRES_PASSWORD`, `S3_*` для MinIO).
3. Создать роль `app_runtime`: выполнить `scripts/setup_runtime_user.sql` (заменив пароль `change_me`).
4. Применить миграции (6 шт.):
   ```powershell
   .\.venv\Scripts\python.exe -m alembic upgrade head
   ```
5. Сгенерировать тестовые данные (Faker, ≥1000 записей в операционных таблицах):
   ```powershell
   .\.venv\Scripts\python.exe scripts\seed_fake_data.py
   ```
6. Запуск:
   ```powershell
   .\.venv\Scripts\python.exe -m uvicorn app.main:app
   ```
7. Открыть `http://localhost:8000`.
8. Для резервного копирования: запустить MinIO (`C:\minio.exe server C:\minio-data --console-address ":9001"`) и выполнить `scripts/backup_remote.py`.

## Демо-аккаунты

- `admin` / `admin123` — Администратор
- `coach1` / `coach123` — Тренер
- `athlete1` / `athlete123` — Спортсмен

## Реализованные задания

### Базовые

1. **Аутентификация и разграничение доступа** — Argon2-хеши, сессии, роли (`Администратор`, `Тренер`, `Спортсмен`), смена пароля (`/change_password`), блокировка пользователей (`/admin/users`), роли СУБД `app_admin` / `app_coach` / `app_athlete` с GRANT/REVOKE, подключение приложения от `app_runtime` (не суперпользователь и не владелец БД).
2. **Отчёты и выгрузка** — 5 параметризованных SQL-отчётов (`/reports/r1`–`r5`, JOIN 3+ таблиц, GROUP BY/HAVING), выгрузка CSV и XLSX с метаданными (наименование отчёта, параметры, пользователь, дата) и UTF-8.
3. **Резервное копирование** — кнопка `/backups`, `scripts/backup_remote.py` (`pg_dump -Fc`, ротация 7 дней, обязательная загрузка в S3/MinIO, журнал `журнал_бэкапа`), проверка восстановления `pg_restore` в `tul_analyzer_restore`.

### Вариативные

4. **Импорт данных** — загрузка `Chon-ji_rules.csv` через `/imports` в транзакции с валидацией, нормализацией стоек и протоколом в `журнал_импорта`.
10. **Аналитическая отчётность и визуализация** — дашборд `/dashboard` (`RANK() OVER`, материализованное представление `mv_athlete_progress`), страница `/charts` (диаграммы Chart.js, рекурсивный запрос `WITH RECURSIVE`, обновление материализованного представления).
11. **Управление версиями схемы БД** — 6 последовательных миграций Alembic (`6df9106a37ff_init` → `0002_add_indexes` → `0003_seed_roles` → `0004_matview_progress` → `0005_constraints` → `0006_search_indexes`), включая миграцию данных, материализованное представление и индексы поиска, с поддержкой отката.

### Дополнительно

- CRUD спортсменов и групп (`/crud/athletes`, `/crud/groups`): поиск, фильтрация, сортировка, пагинация, создание/изменение/удаление.
- Индексы по внешним ключам и полям поиска/фильтрации (`0006_search_indexes`).
- Генератор тестовых данных `scripts/seed_fake_data.py` (Faker): ≥1000 записей в `сессия`, `кадр_сессии`, `оценка`, `найденная_ошибка`.
```