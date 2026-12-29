"""Backup router."""
from fastapi import APIRouter, Request
from fastapi.responses import RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy import select
from datetime import datetime
import pathlib, subprocess, os, re
from app.db import SessionLocal
from app.models import Журнал_бэкапа
from app.deps import require_role

router = APIRouter()
templates = Jinja2Templates(directory="app/templates")

PG_DUMP = r"C:\Program Files\PostgreSQL\19\bin\pg_dump.exe"
BACKUP_DIR = pathlib.Path("data/backups")


@router.get("/backups")
async def backups_page(request: Request):
    u = require_role("Администратор")(request)
    db = SessionLocal()
    try:
        rows = db.execute(select(Журнал_бэкапа).order_by(
            Журнал_бэкапа.дата.desc()).limit(50)).scalars().all()
        return templates.TemplateResponse("backups.html",
                                          {"request": request, "user": u, "rows": rows})
    finally:
        db.close()


@router.post("/backups/run")
async def run_backup(request: Request):
    u = require_role("Администратор")(request)
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    fname = f"backup_{ts}.dump"
    fpath = BACKUP_DIR / fname

    env = os.environ.copy()
    env_txt = pathlib.Path(".env").read_text(encoding="utf-8")
    m = re.search(r"^POSTGRES_PASSWORD=(.+)$", env_txt, re.M)
    env["PGPASSWORD"] = m.group(1).strip() if m else ""
    env["PGCLIENTENCODING"] = "UTF8"

    cmd = [PG_DUMP, "-U", "app_user", "-h", "127.0.0.1", "-p", "5432",
           "-d", "tul_analyzer", "-Fc", "-f", str(fpath)]

    try:
        r = subprocess.run(cmd, env=env, capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=120)
        if r.returncode == 0 and fpath.exists():
            size = fpath.stat().st_size; status = "OK"; err = None
        else:
            size = 0; status = "FAIL"; err = (r.stderr or "")[:500]
    except Exception as e:
        size = 0; status = "FAIL"; err = str(e)

    cutoff = datetime.now().timestamp() - 7 * 86400
    for f in BACKUP_DIR.glob("backup_*.dump"):
        if f.stat().st_mtime < cutoff:
            try: f.unlink()
            except Exception: pass

    db = SessionLocal()
    try:
        db.add(Журнал_бэкапа(имя_файла=fname, размер_байт=size, статус=status,
                             ошибка=err, инициатор=u["логин"]))
        db.commit()
    finally:
        db.close()
    return RedirectResponse("/backups", status_code=302)
