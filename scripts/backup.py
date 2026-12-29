"""Standalone backup script."""
import os, pathlib, subprocess, re, sys, datetime

ROOT = pathlib.Path(__file__).resolve().parents[1]
os.chdir(ROOT)
PG_DUMP = r"C:\Program Files\PostgreSQL\19\bin\pg_dump.exe"
BACKUP_DIR = ROOT / "data" / "backups"
BACKUP_DIR.mkdir(parents=True, exist_ok=True)


def main():
    ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    fname = f"backup_{ts}.dump"
    fpath = BACKUP_DIR / fname
    env_txt = (ROOT / ".env").read_text(encoding="utf-8")
    m = re.search(r"^POSTGRES_PASSWORD=(.+)$", env_txt, re.M)
    env = os.environ.copy()
    env["PGPASSWORD"] = m.group(1).strip() if m else ""
    env["PGCLIENTENCODING"] = "UTF8"
    cmd = [PG_DUMP, "-U", "app_user", "-h", "127.0.0.1", "-p", "5432",
           "-d", "tul_analyzer", "-Fc", "-f", str(fpath)]
    r = subprocess.run(cmd, env=env)
    if r.returncode != 0:
        sys.exit(1)
    print("Backup OK:", fpath)
    cutoff = datetime.datetime.now().timestamp() - 7 * 86400
    for f in BACKUP_DIR.glob("backup_*.dump"):
        if f.stat().st_mtime < cutoff:
            try: f.unlink()
            except Exception: pass


if __name__ == "__main__":
    main()
