# 3_complete_setup.ps1

$ErrorActionPreference = "Continue"
$utf8 = New-Object System.Text.UTF8Encoding($false)
$venvPython = ".\.venv\Scripts\python.exe"

function Section($msg) { Write-Host "`n=== $msg ===" -ForegroundColor Cyan }
function Step($n, $msg) { Write-Host "[$n] $msg" -ForegroundColor Yellow }
function Ok($msg) { Write-Host "  OK: $msg" -ForegroundColor Green }
function Err($msg) { Write-Host "  ERR: $msg" -ForegroundColor Red }

Section "TUL ANALYZER - COMPLETE SETUP"

# --- 1. mediapipe version fix ---
Step 1 "Fixing mediapipe version in requirements.txt"
if (Test-Path ".\requirements.txt") {
    $req = Get-Content ".\requirements.txt" -Raw
    $req = $req -replace 'mediapipe==0\.10\.14', 'mediapipe==0.10.18'
    [System.IO.File]::WriteAllText((Join-Path $PWD "requirements.txt"), $req, $utf8)
    Ok "mediapipe -> 0.10.18"
}

# --- 2. pip install ---
Step 2 "Installing packages (~2-4 min)"
& $venvPython -m pip install -r requirements.txt
if ($LASTEXITCODE -ne 0) { Err "pip install failed"; exit 1 }
Ok "packages installed"

# --- 3. verify ---
Step 3 "Verifying imports"
$out = & $venvPython -c "import alembic, fastapi, sqlalchemy, mediapipe, cv2, scipy, fastdtw, pandas, matplotlib, openpyxl, passlib, psycopg, pydantic_settings; print('mediapipe=' + mediapipe.__version__ + ' alembic=' + alembic.__version__)"
if ($LASTEXITCODE -ne 0) { Err "verify failed"; exit 1 }
Ok $out

# --- 4. alembic init ---
Step 4 "Alembic init"
if (-not (Test-Path ".\alembic")) {
    & $venvPython -m alembic init alembic
    if ($LASTEXITCODE -ne 0) { Err "alembic init failed"; exit 1 }
}
Ok "alembic initialized"

# --- 5. alembic/env.py ---
Step 5 "Writing alembic/env.py"
$envPy = @'
from logging.config import fileConfig
import sys
from pathlib import Path
from sqlalchemy import engine_from_config, pool
from alembic import context

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.config import settings
from app.db import Base
try:
    from app import models  # noqa: F401
except Exception as e:
    print('WARN: models not imported:', e)

config = context.config
config.set_main_option('sqlalchemy.url', settings.database_url)

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata


def run_migrations_offline() -> None:
    url = config.get_main_option('sqlalchemy.url')
    context.configure(url=url, target_metadata=target_metadata,
                      literal_binds=True, dialect_opts={'paramstyle': 'named'})
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    connectable = engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix='sqlalchemy.', poolclass=pool.NullPool)
    with connectable.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata)
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
'@
[System.IO.File]::WriteAllText((Join-Path $PWD "alembic\env.py"), $envPy, $utf8)
Ok "env.py written"

# --- 6. PostgreSQL ---
Step 6 "Checking PostgreSQL"
$psql = $null
foreach ($cand in @(
    "psql",
    "C:\Program Files\PostgreSQL\17\bin\psql.exe",
    "C:\Program Files\PostgreSQL\16\bin\psql.exe",
    "C:\Program Files\PostgreSQL\15\bin\psql.exe",
    "C:\Program Files\PostgreSQL\14\bin\psql.exe"
)) {
    $cmd = Get-Command $cand -ErrorAction SilentlyContinue
    if ($cmd) { $psql = $cmd.Source; break }
    if (Test-Path $cand) { $psql = $cand; break }
}

if (-not $psql) {
    Err "PostgreSQL not found"
    $winget = Get-Command winget -ErrorAction SilentlyContinue
    if ($winget) {
        Write-Host "`nInstalling PostgreSQL via winget..." -ForegroundColor Yellow
        & winget install --id PostgreSQL.PostgreSQL.16 --accept-package-agreements --accept-source-agreements
        Write-Host "`nВ инсталляторе PostgreSQL задай пароль для 'postgres' (ЗАПОМНИ ЕГО!)" -ForegroundColor Cyan
        Read-Host "Нажми Enter, когда установка завершится"
        foreach ($cand in @(
            "C:\Program Files\PostgreSQL\16\bin\psql.exe",
            "C:\Program Files\PostgreSQL\17\bin\psql.exe"
        )) {
            if (Test-Path $cand) { $psql = $cand; break }
        }
    } else {
        Err "winget not available. Скачай вручную:"
        Write-Host "  https://www.enterprisedb.com/downloads/postgres-postgresql-downloads" -ForegroundColor Cyan
        Read-Host "Нажми Enter после установки PostgreSQL"
        foreach ($cand in @(
            "C:\Program Files\PostgreSQL\16\bin\psql.exe",
            "C:\Program Files\PostgreSQL\17\bin\psql.exe"
        )) {
            if (Test-Path $cand) { $psql = $cand; break }
        }
    }
}

if (-not $psql) { Err "PostgreSQL still not found. Install and rerun."; exit 1 }
Ok "psql: $psql"
& $psql --version

# --- 7. DB + user setup ---
Step 7 "Creating app_user and database"
$envText = Get-Content ".\.env" -Raw
$appPw = ""
foreach ($line in ($envText -split "`n")) {
    if ($line -match '^POSTGRES_PASSWORD=') {
        $appPw = ($line -replace '^POSTGRES_PASSWORD=', '').Trim()
    }
}
if (-not $appPw) { Err "No POSTGRES_PASSWORD in .env"; exit 1 }
Write-Host "  App user password: $appPw" -ForegroundColor DarkGray

$superSec = Read-Host "Введи пароль суперпользователя 'postgres'" -AsSecureString
$superPw = [Runtime.InteropServices.Marshal]::PtrToStringAuto([Runtime.InteropServices.Marshal]::SecureStringToBSTR($superSec))
$env:PGPASSWORD = $superPw

& $psql -U postgres -h localhost -c "SELECT 1" | Out-Null
if ($LASTEXITCODE -ne 0) { Err "Cannot connect as postgres"; $env:PGPASSWORD = $null; exit 1 }
Ok "connected as postgres"

$exists = & $psql -U postgres -h localhost -tAc "SELECT 1 FROM pg_roles WHERE rolname='app_user'"
$exists = "$exists".Trim()
if ($exists -ne "1") {
    & $psql -U postgres -h localhost -c "CREATE ROLE app_user LOGIN PASSWORD '$appPw'"
    if ($LASTEXITCODE -ne 0) { Err "role failed"; $env:PGPASSWORD = $null; exit 1 }
}
Ok "role app_user"

$dbExists = & $psql -U postgres -h localhost -tAc "SELECT 1 FROM pg_database WHERE datname='tul_analyzer'"
$dbExists = "$dbExists".Trim()
if ($dbExists -ne "1") {
    & $psql -U postgres -h localhost -c "CREATE DATABASE tul_analyzer OWNER app_user"
    if ($LASTEXITCODE -ne 0) { Err "db failed"; $env:PGPASSWORD = $null; exit 1 }
}
Ok "database tul_analyzer"

& $psql -U postgres -h localhost -d tul_analyzer -c "ALTER SCHEMA public OWNER TO app_user; GRANT ALL ON SCHEMA public TO app_user;"
$env:PGPASSWORD = $null
Ok "grants applied"

# --- 8. Migration ---
Step 8 "Generating and applying migration"
& $venvPython -m alembic revision --autogenerate -m "init"
if ($LASTEXITCODE -ne 0) { Err "revision failed"; exit 1 }
Ok "migration generated"

& $venvPython -m alembic upgrade head
if ($LASTEXITCODE -ne 0) { Err "upgrade failed"; exit 1 }
Ok "migration applied"

# --- 9. Verify ---
Step 9 "Verifying tables"
$verifyPy = @"
from app.db import SessionLocal
from sqlalchemy import text
db = SessionLocal()
rows = db.execute(text("SELECT tablename FROM pg_tables WHERE schemaname='public' ORDER BY tablename")).fetchall()
print(f'Tables created: {len(rows)}')
for r in rows:
    print(f'  - {r[0]}')
"@
& $venvPython -c $verifyPy

Section "COMPLETE"
Write-Host "Скопируй свои файлы в data\:" -ForegroundColor Yellow
Write-Host "  Chon-ji_rules.csv, chon-ji_reference_angles.csv, chon-ji_reference.mp4 и т.д." -ForegroundColor Cyan
Write-Host "  pose_landmarker_full.task -> data\models\" -ForegroundColor Cyan
Write-Host "`nНапиши 'готово' - дам следующий скрипт (сиды + FastAPI-роутеры)" -ForegroundColor Yellow