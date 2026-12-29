"""Резервное копирование pg_dump + обязательная загрузка в S3/MinIO."""
import os
import pathlib
import subprocess
import sys
import time

ROOT = pathlib.Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import boto3
from botocore.exceptions import ClientError
from dotenv import load_dotenv

load_dotenv(ROOT / ".env")

DUMP_DIR = ROOT / "data" / "backups"
DUMP_DIR.mkdir(parents=True, exist_ok=True)

DB = os.getenv("POSTGRES_DB", "tul_analyzer")
USER = os.getenv("POSTGRES_USER", "app_user")
PASSWORD = os.getenv("POSTGRES_PASSWORD", "")
HOST = os.getenv("POSTGRES_HOST", "localhost")
PORT = os.getenv("POSTGRES_PORT", "5432")

S3_ENDPOINT = os.getenv("S3_ENDPOINT", "")
S3_BUCKET = os.getenv("S3_BUCKET", "")
S3_ACCESS_KEY = os.getenv("S3_ACCESS_KEY", "")
S3_SECRET_KEY = os.getenv("S3_SECRET_KEY", "")

PG_DUMP = r"C:\Program Files\PostgreSQL\19\bin\pg_dump.exe"


def log_backup(filename, size, status, error, initiator="scheduler"):
    try:
        from sqlalchemy import text
        from app.db import engine
        with engine.connect() as conn:
            conn.execute(text("""
                INSERT INTO "журнал_бэкапа"
                    (имя_файла, размер_байт, статус, ошибка, инициатор, дата)
                VALUES (:f, :s, :st, :e, :i, now())
            """), {"f": filename, "s": size, "st": status, "e": error, "i": initiator})
            conn.commit()
    except Exception as e:
        print(f"[warn] не удалось записать в журнал_бэкапа: {e}")


def run_dump():
    name = f"backup_{time.strftime('%Y%m%d_%H%M%S')}.dump"
    path = DUMP_DIR / name
    env = os.environ.copy()
    env["PGPASSWORD"] = PASSWORD
    subprocess.run(
        [PG_DUMP, "-Fc", "-h", HOST, "-p", PORT, "-U", USER, "-f", str(path), DB],
        check=True,
        env=env,
    )
    return path


def ensure_bucket(client):
    try:
        client.head_bucket(Bucket=S3_BUCKET)
    except ClientError:
        client.create_bucket(Bucket=S3_BUCKET)


def upload(path: pathlib.Path):
    if not S3_BUCKET:
        raise RuntimeError("S3_BUCKET не задан: удалённое резервное копирование обязательно")
    client = boto3.client(
        "s3",
        endpoint_url=S3_ENDPOINT or None,
        aws_access_key_id=S3_ACCESS_KEY,
        aws_secret_access_key=S3_SECRET_KEY,
    )
    ensure_bucket(client)
    client.upload_file(str(path), S3_BUCKET, path.name)
    print(f"[backup] uploaded {path.name} -> s3://{S3_BUCKET}/")
    return f"s3://{S3_BUCKET}/{path.name}"


def rotate():
    now = time.time()
    for p in DUMP_DIR.glob("backup_*.dump"):
        if now - p.stat().st_mtime > 7 * 24 * 3600:
            p.unlink()
            print(f"[backup] rotated {p.name}")


def main():
    path = None
    try:
        path = run_dump()
        size = path.stat().st_size
        upload(path)
        rotate()
        log_backup(path.name, size, "OK", None)
        print(f"[backup] local: {path}")
    except Exception as e:
        size = path.stat().st_size if path and path.exists() else 0
        log_backup(path.name if path else "unknown", size, "ERROR", str(e))
        raise


if __name__ == "__main__":
    main()