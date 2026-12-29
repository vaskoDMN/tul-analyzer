"""fix_db.py — switch to PG19 on 5432, disable PG16, complete setup."""
import os, re, sys, time, shutil, socket, pathlib, subprocess

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

ROOT = pathlib.Path(__file__).resolve().parent
os.chdir(ROOT)
VENV_PY = ROOT / ".venv" / "Scripts" / "python.exe"

PG_OLD_VER = "19"
PG_OLD_SVC = "postgresql-x64-19"
PG_OLD_DATA = r"C:\Program Files\PostgreSQL\19\data"
PG_OLD_PSQL = r"C:\Program Files\PostgreSQL\19\bin\psql.exe"
PG_NEW_SVC = "postgresql-x64-16"


def section(s): print(f"\n{'=' * 12} {s} {'=' * 12}")
def ok(s): print(f"  OK: {s}")
def err(s): print(f"  ERR: {s}")


def run(cmd, timeout=60):
    try:
        return subprocess.run(cmd, capture_output=True, text=True,
                              encoding="utf-8", errors="replace", timeout=timeout)
    except Exception as e:
        class R: pass
        R.returncode, R.stdout, R.stderr = 1, "", str(e)
        return R()


def port_open(port, timeout=2):
    try:
        with socket.create_connection(("localhost", port), timeout=timeout):
            return True
    except OSError:
        return False


def wait_port(port, tries=30, want_open=True):
    for _ in range(tries):
        if port_open(port, 2) == want_open:
            return True
        time.sleep(1)
    return False


def psql_env(pw):
    e = os.environ.copy()
    e["PGCLIENTENCODING"] = "UTF8"
    if pw is None: e.pop("PGPASSWORD", None)
    else: e["PGPASSWORD"] = pw
    return e


def psql(user, pw, db, sql, host="127.0.0.1", port=5432, timeout=20):
    return subprocess.run(
        [PG_OLD_PSQL, "-U", user, "-h", host, "-p", str(port), "-d", db,
         "-w", "-t", "-A", "-v", "ON_ERROR_STOP=1", "-c", sql],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
        env=psql_env(pw), timeout=timeout
    )


def try_connect(user, pw, db="postgres", port=5432):
    for host in ("127.0.0.1", "::1", "localhost"):
        r = psql(user, pw, db, "SELECT 1", host=host, port=port)
        if r.returncode == 0 and (r.stdout or "").strip() == "1":
            return True
    return False


def kill_postgres():
    for proc in ("postgres.exe", "pg_ctl.exe"):
        run(["taskkill", "/F", "/IM", proc], timeout=20)
        time.sleep(0.5)


def edit_hba_trust(orig):
    out = []
    for line in orig.splitlines():
        code, sep, comment = line.partition("#")
        parts = code.split()
        if parts and parts[0] in ("host", "hostssl", "hostnossl") and len(parts) >= 5:
            new = parts[:5]; new[4] = "trust"
            nl = " ".join(new)
            if sep: nl += "  #" + comment
            out.append(nl)
        else:
            out.append(line)
    return "\n".join(out) + "\n"


def main():
    section("SWITCH TO PG19 ON 5432")
    if not pathlib.Path(PG_OLD_PSQL).exists():
        err("PG19 psql not found"); sys.exit(1)
    if not pathlib.Path(PG_OLD_DATA).exists():
        err("PG19 data not found"); sys.exit(1)
    print(f"  psql: {PG_OLD_PSQL}")
    print(f"  data: {PG_OLD_DATA}")

    print("\n  [1] Kill all postgres processes (PG16 detached)...")
    kill_postgres()
    if port_open(5433, 2) or port_open(5432, 2):
        err("port still open after kill"); sys.exit(1)
    ok("ports free")

    print("\n  [2] Disable PG16 service (no autostart on boot)...")
    r = run(["sc", "config", PG_NEW_SVC, "start=", "disabled"], timeout=15)
    ok(f"{PG_NEW_SVC} disabled") if r.returncode == 0 else print("  warn")

    print("\n  [3] Stop PG19 service cleanly...")
    run(["net", "stop", PG_OLD_SVC], timeout=60)
    time.sleep(2)
    if port_open(5432, 2):
        err("5432 still open"); sys.exit(1)
    ok("PG19 stopped")

    print("\n  [4] Set PG19 hba -> trust...")
    hba = pathlib.Path(PG_OLD_DATA) / "pg_hba.conf"
    bak = pathlib.Path(PG_OLD_DATA) / "pg_hba.conf.fixdb.bak"
    orig = hba.read_text(encoding="utf-8", errors="replace")
    if not bak.exists():
        bak.write_text(orig, encoding="utf-8")
        ok("hba backup: " + str(bak))
    hba.write_text(edit_hba_trust(orig), encoding="utf-8")
    ok("hba -> trust")

    print("\n  [5] Start PG19 service...")
    r = run(["net", "start", PG_OLD_SVC], timeout=120)
    print(f"  net start rc={r.returncode}")
    if r.stderr and r.stderr.strip():
        print(f"  stderr: {r.stderr.strip()[:200]}")
    if not wait_port(5432, 30, True):
        err("5432 did not open"); sys.exit(1)
    ok("5432 open")

    print("\n  [6] Connect via trust...")
    if not try_connect("postgres", None, "postgres", 5432):
        r = psql("postgres", None, "postgres", "SELECT 1")
        err("trust failed: " + (r.stderr or "")[:200])
        hba.write_text(orig, encoding="utf-8")
        sys.exit(1)
    ok("trust connect OK")

    print("\n  [7] Set postgres password = 'postgres'...")
    r = psql("postgres", None, "postgres",
             "ALTER USER postgres WITH PASSWORD 'postgres';")
    if r.returncode != 0:
        err("ALTER USER: " + (r.stderr or "")); sys.exit(1)
    ok("postgres password set")

    print("\n  [8] Restore hba (scram) + restart PG19...")
    hba.write_text(orig, encoding="utf-8")
    run(["net", "stop", PG_OLD_SVC], timeout=60)
    time.sleep(2)
    run(["net", "start", PG_OLD_SVC], timeout=120)
    if not wait_port(5432, 30, True):
        err("5432 did not reopen"); sys.exit(1)
    ok("PG19 restarted with scram")

    print("\n  [9] Verify postgres/postgres...")
    if not try_connect("postgres", "postgres", "postgres", 5432):
        r = psql("postgres", "postgres", "postgres", "SELECT 1")
        err("password connect: " + (r.stderr or "")[:200]); sys.exit(1)
    ok("postgres/postgres works")

    print("\n  [10] Create app_user + db...")
    env_file = ROOT / ".env"
    env_txt = env_file.read_text(encoding="utf-8")
    m = re.search(r"^POSTGRES_PASSWORD=(.+)$", env_txt, re.M)
    if not m:
        err("no POSTGRES_PASSWORD"); sys.exit(1)
    app_pw = m.group(1).strip()
    ok(f"app_user pw: {app_pw}")

    if re.search(r"^POSTGRES_PORT=", env_txt, re.M):
        env_txt = re.sub(r"^POSTGRES_PORT=\d+", "POSTGRES_PORT=5432",
                         env_txt, flags=re.M)
    else:
        env_txt += "\nPOSTGRES_PORT=5432\n"
    env_file.write_text(env_txt, encoding="utf-8")
    ok(".env: POSTGRES_PORT=5432")

    r = psql("postgres", "postgres", "postgres",
             "SELECT 1 FROM pg_roles WHERE rolname='app_user';")
    if (r.stdout or "").strip() == "1":
        rr = psql("postgres", "postgres", "postgres",
                  f"ALTER ROLE app_user WITH LOGIN PASSWORD '{app_pw}';")
    else:
        rr = psql("postgres", "postgres", "postgres",
                  f"CREATE ROLE app_user LOGIN PASSWORD '{app_pw}';")
    if rr.returncode != 0:
        err("role: " + (rr.stderr or "")); sys.exit(1)
    ok("role app_user ready")

    r = psql("postgres", "postgres", "postgres",
             "SELECT 1 FROM pg_database WHERE datname='tul_analyzer';")
    if (r.stdout or "").strip() != "1":
        rr = psql("postgres", "postgres", "postgres",
                  "CREATE DATABASE tul_analyzer OWNER app_user;")
        if rr.returncode != 0:
            err("CREATE DATABASE: " + (rr.stderr or "")); sys.exit(1)
    ok("db tul_analyzer ready")

    psql("postgres", "postgres", "tul_analyzer",
         "ALTER SCHEMA public OWNER TO app_user; GRANT ALL ON SCHEMA public TO app_user;")
    ok("grants")

    if not try_connect("app_user", app_pw, "tul_analyzer", 5432):
        err("app_user cannot connect"); sys.exit(1)
    ok("app_user connect OK")

    print("\n  [11] Alembic migration...")
    versions = ROOT / "alembic" / "versions"
    if not list(versions.glob("*.py")):
        r = subprocess.run([str(VENV_PY), "-m", "alembic", "revision",
                            "--autogenerate", "-m", "init"], cwd=str(ROOT))
        if r.returncode != 0:
            err("alembic revision failed"); sys.exit(1)
        ok("migration generated")
    r = subprocess.run([str(VENV_PY), "-m", "alembic", "upgrade", "head"],
                       cwd=str(ROOT))
    if r.returncode != 0:
        err("alembic upgrade failed"); sys.exit(1)
    ok("migration applied")

    code = (
        "from app.db import SessionLocal\n"
        "from sqlalchemy import text\n"
        "db = SessionLocal()\n"
        "rows = db.execute(text(\"SELECT tablename FROM pg_tables WHERE schemaname='public' ORDER BY tablename\")).fetchall()\n"
        "print('Tables:', len(rows))\n"
        "for r in rows: print('  -', r[0])\n"
    )
    r = subprocess.run([str(VENV_PY), "-c", code], cwd=str(ROOT),
                       capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
    print(r.stdout)
    if r.returncode != 0:
        err("verify: " + (r.stderr or "")); sys.exit(1)

    section("COPY DATA FILES")
    ddata = ROOT / "data"; dmodels = ddata / "models"
    dmodels.mkdir(parents=True, exist_ok=True)
    files = ["Chon-ji_rules.csv", "chon-ji_reference_angles.csv",
             "chon-ji_reference_keypoints.csv", "chon-ji_reference_rotations.csv",
             "chon-ji_reference.mp4"]
    skip = {".venv", "node_modules", ".git", "__pycache__"}

    def find_file(name):
        cand = [ROOT.parent / name, ROOT / name,
                ROOT.parent / "models" / name, ROOT.parent / "data" / name,
                ROOT / "data" / name, ROOT / "data" / "models" / name]
        for p in cand:
            if p.exists(): return p
        for base, dirs, fls in os.walk(ROOT.parent):
            dirs[:] = [d for d in dirs if d not in skip]
            if name in fls: return pathlib.Path(base) / name
        return None

    for n in files:
        dst = ddata / n
        if dst.exists():
            ok(f"already: {n}"); continue
        src = find_file(n)
        if src and src.resolve() != dst.resolve():
            shutil.copy2(src, dst); ok(f"copied: {n}")
        else:
            print(f"  missing: {n}")

    model = "pose_landmarker_full.task"
    dst_m = dmodels / model
    if dst_m.exists():
        ok("model present")
    else:
        src = find_file(model)
        if src and src.resolve() != dst_m.resolve():
            shutil.copy2(src, dst_m); ok("model copied")
        else:
            print(f"  missing model: {model}")

    section("DONE")
    print("  PG19 now serving on 5432 (scram auth).")
    print("  PG16 service disabled (won't start on boot).")
    print("  You can uninstall it later:")
    print("    winget uninstall PostgreSQL.PostgreSQL.16")
    print("  Say 'gotovo' for seed + web UI.")


if __name__ == "__main__":
    main()