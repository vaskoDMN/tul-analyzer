"""Restore latest backup into tul_analyzer_restore."""
import os, pathlib, subprocess, re, sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
os.chdir(ROOT)
PG_RESTORE = r"C:\Program Files\PostgreSQL\19\bin\pg_restore.exe"
PG_PSQL = r"C:\Program Files\PostgreSQL\19\bin\psql.exe"
BACKUP_DIR = ROOT / "data" / "backups"

dump_files = sorted(BACKUP_DIR.glob("backup_*.dump"), key=lambda p: p.stat().st_mtime)
if not dump_files:
    sys.exit("No backups")
latest = dump_files[-1]
env = os.environ.copy()
env["PGPASSWORD"] = "postgres"
env["PGCLIENTENCODING"] = "UTF8"
subprocess.run([PG_PSQL, "-U", "postgres", "-h", "127.0.0.1", "-p", "5432",
                "-d", "postgres", "-c", "DROP DATABASE IF EXISTS tul_analyzer_restore;"], env=env)
subprocess.run([PG_PSQL, "-U", "postgres", "-h", "127.0.0.1", "-p", "5432",
                "-d", "postgres", "-c", "CREATE DATABASE tul_analyzer_restore OWNER app_user;"], env=env)
r = subprocess.run([PG_RESTORE, "-U", "postgres", "-h", "127.0.0.1", "-p", "5432",
                    "-d", "tul_analyzer_restore", "--no-owner", "--role=app_user",
                    str(latest)], env=env)
print("pg_restore rc:", r.returncode)
