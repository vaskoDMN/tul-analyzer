-- Создание пользователя приложения с минимальными привилегиями (не суперпользователь и не владелец БД)
-- Пароль замените перед выполнением.
CREATE ROLE app_runtime LOGIN PASSWORD 'AppRuntime_2026';
GRANT CONNECT ON DATABASE tul_analyzer TO app_runtime;
GRANT USAGE ON SCHEMA public TO app_runtime;
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO app_runtime;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO app_runtime;
