"""Complete setup for Tul Analyzer.
Run: python setup.py
"""
import os
import sys
import re
import shutil
import pathlib
import getpass
import subprocess

ROOT = pathlib.Path(__file__).resolve().parent
os.chdir(ROOT)


def section(s):
    print(f"\n{'=' * 20} {s} {'=' * 20}")


def step(n, s):
    print(f"\n[{n}] {s}")


def ok(s):
    print(f"  OK: {s}")


def err(s):
    print(f"  ERR: {s}")


def run(cmd):
    print(f"  $ {' '.join(str(c) for c in cmd)}")
    return subprocess.run(cmd)


def main():
    section("TUL ANALYZER SETUP")

    # 1. Fix mediapipe version
    step(1, "Fix mediapipe version in requirements.txt")
    req = ROOT / "requirements.txt"
    txt = req.read_text(encoding="utf-8")
    if "mediapipe==0.10.14" in txt:
        txt = txt.replace("mediapipe==0.10.14", "mediapipe==0.10.18")
        req.write_text(txt, encoding="utf-8")
        ok("mediapipe -> 0.10.18")
    else:
        ok("requirements.txt already OK")

    # 2. Venv
    step(2, "Find or create venv")
    venv_py = ROOT / ".venv" / "Scripts" / "python.exe"
    if not venv_py.exists():
        print("  Creating venv...")
        if run([sys.executable, "-m", "venv", ".venv"]).returncode != 0:
            err("venv creation failed"); sys.exit(1)
    ok(f"venv python: {venv_py}")

    # 3. pip install
    step(3, "Install packages (2-4 min)")
    run([str(venv_py), "-m", "pip", "install", "--upgrade", "pip", "--quiet"])
    if run([str(venv_py), "-m", "pip", "install", "-r", "requirements.txt"]).returncode != 0:
        err("pip install failed"); sys.exit(1)
    ok("all packages installed")

    # 4. Verify imports
    step(4, "Verify imports")
    r = subprocess.run([str(venv_py), "-c",
        "import alembic, fastapi, sqlalchemy, mediapipe, cv2, scipy, fastdtw, pandas, matplotlib, openpyxl, passlib, psycopg, pydantic_settings; "
        "print(f'mediapipe={mediapipe.__version__} alembic={alembic.__version__}')"],
        capture_output=True, text=True)
    if r.returncode != 0:
        err("verify failed: " + r.stderr); sys.exit(1)
    ok(r.stdout.strip())

    # 5. Alembic init
    step(5, "Alembic init")
    alembic_dir = ROOT / "alembic"
    if not alembic_dir.exists():
        if run([str(venv_py), "-m", "alembic", "init", "alembic"]).returncode != 0:
            err("alembic init failed"); sys.exit(1)
    ok("alembic initialized")

    # 6. Alembic env.py
    step(6, "Write alembic/env.py")
    env_py = '''from logging.config import fileConfig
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
    print("WARN: models import failed:", e)

config = context.config
config.set_main_option("sqlalchemy.url", settings.database_url)

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata


def run_migrations_offline() -> None:
    url = config.get_main_option("sqlalchemy.url")
    context.configure(url=url, target_metadata=target_metadata,
                      literal_binds=True, dialect_opts={"paramstyle": "named"})
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    connectable = engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.", poolclass=pool.NullPool)
    with connectable.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata)
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
'''
    (alembic_dir / "env.py").write_text(env_py, encoding="utf-8")
    ok("env.py written")

    # 7. Find psql
    step(7, "Find PostgreSQL")
    psql = shutil.which("psql")
    if not psql:
        for ver in ("17", "16", "15", "14", "13"):
            p = pathlib.Path(f"C:/Program Files/PostgreSQL/{ver}/bin/psql.exe")
            if p.exists():
                psql = str(p)
                break
    if not psql:
        err("PostgreSQL not found")
        if shutil.which("winget"):
            print("  Trying winget (may open installer UI)...")
            run(["winget", "install", "--id", "PostgreSQL.PostgreSQL.16",
                 "--accept-package-agreements", "--accept-source-agreements"])
            input("  Press Enter after PostgreSQL installer finishes...")
            for ver in ("17", "16", "15", "14"):
                p = pathlib.Path(f"C:/Program Files/PostgreSQL/{ver}/bin/psql.exe")
                if p.exists():
                    psql = str(p); break
        if not psql:
            err("Install PostgreSQL manually:")
            print("  https://www.enterprisedb.com/downloads/postgres-postgresql-downloads")
            sys.exit(1)
    ok(f"psql: {psql}")

    # 8. Read .env
    step(8, "Read .env")
    env_file = ROOT / ".env"
    if not env_file.exists():
        err(".env not found — run 1_setup_env first"); sys.exit(1)
    env_txt = env_file.read_text(encoding="utf-8")
    m = re.search(r"^POSTGRES_PASSWORD=(.+)$", env_txt, re.M)
    if not m:
        err("POSTGRES_PASSWORD not found in .env"); sys.exit(1)
    app_pw = m.group(1).strip()
    ok(f"app_user password: {app_pw}")

    # 9. Create role + DB
    step(9, "Create role and database")
    super_pw = getpass.getpass("  Enter postgres superuser password: ")
    pg_env = os.environ.copy()
    pg_env["PGPASSWORD"] = super_pw

    def psql_exec(sql, db="postgres"):
        return subprocess.run(
            [psql, "-U", "postgres", "-h", "localhost", "-d", db, "-c", sql],
            env=pg_env, capture_output=True, text=True
        )

    r = psql_exec("SELECT 1")
    if r.returncode != 0:
        err("Cannot connect to PostgreSQL: " + r.stderr.strip())
        sys.exit(1)
    ok("connected as postgres")

    r = psql_exec("SELECT 1 FROM pg_roles WHERE rolname='app_user'")
    if "1" not in r.stdout:
        r = psql_exec(f"CREATE ROLE app_user LOGIN PASSWORD '{app_pw}'")
        if r.returncode != 0:
            err("create role: " + r.stderr.strip()); sys.exit(1)
        ok("role app_user created")
    else:
        psql_exec(f"ALTER ROLE app_user WITH PASSWORD '{app_pw}'")
        ok("role app_user exists, password synced")

    r = psql_exec("SELECT 1 FROM pg_database WHERE datname='tul_analyzer'")
    if "1" not in r.stdout:
        r = psql_exec("CREATE DATABASE tul_analyzer OWNER app_user")
        if r.returncode != 0:
            err("create db: " + r.stderr.strip()); sys.exit(1)
        ok("database tul_analyzer created")
    else:
        ok("database tul_analyzer exists")

    psql_exec("ALTER SCHEMA public OWNER TO app_user; GRANT ALL ON SCHEMA public TO app_user;",
              db="tul_analyzer")
    ok("grants applied")

    # Verify app_user can connect
    pg_app = os.environ.copy()
    pg_app["PGPASSWORD"] = app_pw
    r = subprocess.run([psql, "-U", "app_user", "-h", "localhost", "-d", "tul_analyzer", "-c", "SELECT 1"],
                       env=pg_app, capture_output=True, text=True)
    if r.returncode != 0:
        err("app_user cannot connect: " + r.stderr.strip()); sys.exit(1)
    ok("app_user connection works")

    # 10. Migration
    step(10, "Generate migration")
    if run([str(venv_py), "-m", "alembic", "revision", "--autogenerate", "-m", "init"]).returncode != 0:
        err("revision failed"); sys.exit(1)
    ok("migration generated")

    step(11, "Apply migration")
    if run([str(venv_py), "-m", "alembic", "upgrade", "head"]).returncode != 0:
        err("upgrade failed"); sys.exit(1)
    ok("migration applied")

    # 12. Verify
    step(12, "Verify tables")
    verify = '''
from app.db import SessionLocal
from sqlalchemy import text
db = SessionLocal()
rows = db.execute(text("SELECT tablename FROM pg_tables WHERE schemaname='public' ORDER BY tablename")).fetchall()
print(f"Tables: {len(rows)}")
for r in rows:
    print(f"  - {r[0]}")
'''
    if subprocess.run([str(venv_py), "-c", verify]).returncode != 0:
        err("verify failed"); sys.exit(1)

    section("COMPLETE")
    print("Next: copy data files into data/ and data/models/")
    print("  - Chon-ji_rules.csv")
    print("  - chon-ji_reference_angles.csv")
    print("  - chon-ji_reference_keypoints.csv")
    print("  - chon-ji_reference_rotations.csv")
    print("  - chon-ji_reference.mp4")
    print("  - data/models/pose_landmarker_full.task")
    print("\nThen reply 'gotovo' for the next script.")


if __name__ == "__main__":
    main()