"""build_all.py — seeds, DB roles, FastAPI web app, backup scripts (v2 fixed)."""
import os, re, sys, shutil, pathlib, subprocess

ROOT = pathlib.Path(__file__).resolve().parent
os.chdir(ROOT)
VENV_PY = ROOT / ".venv" / "Scripts" / "python.exe"
PG_PSQL = r"C:\Program Files\PostgreSQL\19\bin\psql.exe"

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass


def ok(s): print(f"  OK: {s}")
def err(s): print(f"  ERR: {s}")
def section(s): print(f"\n{'=' * 15} {s} {'=' * 15}")


def write(path, content):
    p = ROOT / path
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(content, encoding="utf-8")


# ============================================================
# 0. PATCH config.py (silence pydantic warning)
# ============================================================
def patch_config():
    section("PATCH config.py")
    cfg = ROOT / "app" / "config.py"
    txt = cfg.read_text(encoding="utf-8")
    if "protected_namespaces" not in txt:
        txt = txt.replace(
            "model_config = SettingsConfigDict(env_file='.env', env_file_encoding='utf-8', extra='ignore')",
            "model_config = SettingsConfigDict(env_file='.env', env_file_encoding='utf-8', "
            "extra='ignore', protected_namespaces=())"
        )
        cfg.write_text(txt, encoding="utf-8")
        ok("protected_namespaces=() added")
    else:
        ok("already patched")


# ============================================================
# 1. SEED ROLES + USERS + ITF
# ============================================================
def seed_roles_and_users():
    section("SEED ROLES & USERS")
    code = r'''
import sys, pathlib
sys.path.insert(0, str(pathlib.Path.cwd()))
from app.db import SessionLocal
from app.models import (Пользователь, Роль, Пользователь_роль,
                        Тренер, Спортсмен, Группа, Спортсмен_в_группе,
                        Тип_движения, Тип_ошибки)
from sqlalchemy import select
from passlib.context import CryptContext
from datetime import date

pwd_ctx = CryptContext(schemes=["argon2"], deprecated="auto")
db = SessionLocal()

role_names = [
    ("Администратор", "Полный доступ: пользователи, справочники, бэкапы"),
    ("Тренер", "Спортсмены, группы, сессии, отчёты"),
    ("Спортсмен", "Просмотр своих сессий и оценок"),
]
roles = {}
for name, desc in role_names:
    r = db.execute(select(Роль).where(Роль.название_роли == name)).scalar_one_or_none()
    if not r:
        r = Роль(название_роли=name, описание=desc)
        db.add(r); db.flush()
        print("  + role:", name)
    roles[name] = r

def get_or_create_user(login, password, email, role_name):
    u = db.execute(select(Пользователь).where(Пользователь.логин == login)).scalar_one_or_none()
    if not u:
        u = Пользователь(логин=login, хеш_пароля=pwd_ctx.hash(password),
                         email=email, заблокирован=False)
        db.add(u); db.flush()
        print(f"  + user: {login}")
    else:
        u.хеш_пароля = pwd_ctx.hash(password)
    rl = db.execute(select(Пользователь_роль).where(
        Пользователь_роль.id_пользователя == u.id_пользователя,
        Пользователь_роль.id_роли == roles[role_name].id_роли
    )).scalar_one_or_none()
    if not rl:
        db.add(Пользователь_роль(id_пользователя=u.id_пользователя,
                                id_роли=roles[role_name].id_роли))
    return u

admin_u = get_or_create_user("admin", "admin123", "admin@itf.local", "Администратор")
coach_u = get_or_create_user("coach1", "coach123", "coach1@itf.local", "Тренер")
ath_u   = get_or_create_user("athlete1", "athlete123", "athlete1@itf.local", "Спортсмен")

coach = db.execute(select(Тренер).where(Тренер.id_пользователя == coach_u.id_пользователя)).scalar_one_or_none()
if not coach:
    coach = Тренер(id_пользователя=coach_u.id_пользователя,
                   ФИО="Тренер Иванов И.И.", квалификация="III дан")
    db.add(coach); db.flush()
    print("  + coach profile")

ath = db.execute(select(Спортсмен).where(Спортсмен.id_пользователя == ath_u.id_пользователя)).scalar_one_or_none()
if not ath:
    ath = Спортсмен(id_пользователя=ath_u.id_пользователя,
                    id_тренера=coach.id_тренера,
                    ФИО="Спортсмен Петров П.П.",
                    пояс="10 гып", рост_см=170.0)
    db.add(ath); db.flush()
    print("  + athlete profile")

grp = db.execute(select(Группа).where(Группа.название == "Группа 1")).scalar_one_or_none()
if not grp:
    grp = Группа(id_тренера=coach.id_тренера,
                 название="Группа 1", расписание="Пн, Ср 18:00")
    db.add(grp); db.flush()
    print("  + group: Группа 1")

link = db.execute(select(Спортсмен_в_группе).where(
    Спортсмен_в_группе.id_спортсмена == ath.id_спортсмена,
    Спортсмен_в_группе.id_группы == grp.id_группы
)).scalar_one_or_none()
if not link:
    db.add(Спортсмен_в_группе(id_спортсмена=ath.id_спортсмена,
                              id_группы=grp.id_группы,
                              дата_вступления=date.today()))
    print("  + athlete in group")

for name in ["Normal", "Fast", "Continuous"]:
    mt = db.execute(select(Тип_движения).where(Тип_движения.название == name)).scalar_one_or_none()
    if not mt:
        db.add(Тип_движения(название=name))
        print("  + movement type:", name)

err_types = [
    ("Недостаточный сгиб колена", "Угол колена ниже эталонного"),
    ("Недостаточный сгиб локтя", "Угол локтя ниже эталонного"),
    ("Неверный угол бедра", "Отклонение угла бедра"),
    ("Отклонение от эталона (DTW)", "Общее отклонение последовательности"),
]
for name, desc in err_types:
    et = db.execute(select(Тип_ошибки).where(Тип_ошибки.название == name)).scalar_one_or_none()
    if not et:
        db.add(Тип_ошибки(название=name, описание=desc))
        print("  + error type:", name)

db.commit()
print("  SEED USERS OK")
print("    admin / admin123     (Администратор)")
print("    coach1 / coach123    (Тренер)")
print("    athlete1 / athlete123 (Спортсмен)")
'''
    r = subprocess.run([str(VENV_PY), "-c", code], cwd=str(ROOT))
    if r.returncode != 0:
        err("seed_roles_and_users failed"); sys.exit(1)
    ok("roles + users + ITF reference seeded")


# ============================================================
# 2. IMPORT CHON-JI (utf-8-sig, auto-delimiter)
# ============================================================
def seed_chonji_from_csv():
    section("IMPORT CHON-JI FROM CSV")
    csv_path = ROOT / "data" / "Chon-ji_rules.csv"
    if not csv_path.exists():
        err("data/Chon-ji_rules.csv not found — скопируй файл в data/")
        return

    raw = csv_path.read_text(encoding="utf-8-sig", errors="replace")
    first_line = raw.splitlines()[0] if raw.splitlines() else ""
    delim = ";" if (first_line.count(";") > first_line.count(",")) else ","
    print(f"  delimiter: {delim!r}")

    code = r'''
import sys, pathlib, csv
sys.path.insert(0, str(pathlib.Path.cwd()))
from app.db import SessionLocal
from app.models import Туль, Стойка, Техника, Тип_движения, Элемент_туля
from sqlalchemy import select

STANCE_MAP = {
    "гуннун соги": "Гуннун соги",
    "гуннун": "Гуннун соги",
    "куннун соги": "Гуннун соги",
    "ниунджа соги": "Ньюнча соги",
    "ньюнча соги": "Ньюнча соги",
    "наранхи чунби соги": "Наранхи чунби соги",
}
TECH_MAP = {
    "пальмок наджундэ макки": "Пальмок наджундэ макки",
    "каундэ чируги": "Каундэ чируги",
    "ан пальмок каундэ макки": "Ан пальмок каундэ макки",
}

def norm(mapping, s):
    s2 = (s or "").strip().lower()
    if s2 in ("", "-", "—"): return None
    return mapping.get(s2, (s or "").strip())

db = SessionLocal()
tul = db.execute(select(Туль).where(Туль.номер_туля == 1)).scalar_one_or_none()
if not tul:
    tul = Туль(название="Чон-Джи", номер_туля=1, требуемый_пояс="10 гып")
    db.add(tul); db.flush()
    print("  + tul created")
else:
    print("  tul exists:", tul.название)

mt_normal = db.execute(select(Тип_движения).where(Тип_движения.название == "Normal")).scalar_one_or_none()
if not mt_normal:
    mt_normal = Тип_движения(название="Normal")
    db.add(mt_normal); db.flush()

def get_stance(name):
    if not name: return None
    s = db.execute(select(Стойка).where(Стойка.название == name)).scalar_one_or_none()
    if not s:
        s = Стойка(название=name); db.add(s); db.flush()
    return s

def get_tech(name):
    if not name: return None
    t = db.execute(select(Техника).where(Техника.название == name)).scalar_one_or_none()
    if not t:
        t = Техника(название=name); db.add(t); db.flush()
    return t

DELIM = %s
with open("data/Chon-ji_rules.csv", encoding="utf-8-sig", newline="") as f:
    reader = csv.DictReader(f, delimiter=DELIM)
    reader.fieldnames = [(h or "").strip().lower().lstrip("\ufeff") for h in reader.fieldnames]
    print("  headers:", reader.fieldnames)
    added = 0
    skipped = 0
    for row in reader:
        mv_raw = (row.get("movement") or "").strip()
        if not mv_raw.isdigit():
            print("  skip bad movement:", repr(mv_raw)); skipped += 1; continue
        mv = int(mv_raw)
        el_num = mv

        existing = db.execute(select(Элемент_туля).where(
            Элемент_туля.id_туля == tul.id_туля,
            Элемент_туля.номер_элемента == el_num
        )).scalar_one_or_none()
        if existing:
            skipped += 1; continue

        stance = get_stance(norm(STANCE_MAP, row.get("stance")))
        tech = get_tech(norm(TECH_MAP, row.get("technique")))
        limb = (row.get("limb") or "").strip()
        limb = None if limb in ("", "-", "—") else limb
        direction = (row.get("direction") or "").strip().upper() or None
        page_raw = (row.get("page") or "").strip()

        el = Элемент_туля(
            id_туля=tul.id_туля,
            id_стойки=stance.id_стойки if stance else None,
            id_техники=tech.id_техники if tech else None,
            id_типа_движения=mt_normal.id_типа,
            номер_элемента=el_num,
            направление=direction,
            конечность=limb,
            full_text=(row.get("full_text") or "").strip() or None,
            page=int(page_raw) if page_raw.isdigit() else None,
        )
        db.add(el); added += 1
        print(f"  + element {el_num}: {row.get('stance')} / {row.get('technique')}")
    db.commit()
    print(f"  ADDED: {added}  SKIPPED: {skipped}")
''' % repr(delim)

    r = subprocess.run([str(VENV_PY), "-c", code], cwd=str(ROOT))
    if r.returncode != 0:
        err("chon-ji import failed")
    else:
        ok("Chon-ji elements imported")


# ============================================================
# 3. DB ROLES (GRANT/REVOKE via stdin!)
# ============================================================
def setup_db_roles():
    section("DB ROLES (GRANT/REVOKE via stdin)")
    env_txt = (ROOT / ".env").read_text(encoding="utf-8")
    app_pw = re.search(r"^POSTGRES_PASSWORD=(.+)$", env_txt, re.M).group(1).strip()

    def psql_stdin(sql, db="postgres", user="postgres", pw="postgres"):
        env = os.environ.copy()
        env["PGPASSWORD"] = pw
        env["PGCLIENTENCODING"] = "UTF8"
        return subprocess.run(
            [PG_PSQL, "-U", user, "-h", "127.0.0.1", "-p", "5432", "-d", db,
             "-w", "-v", "ON_ERROR_STOP=1"],
            input=sql, capture_output=True, text=True,
            encoding="utf-8", errors="replace",
            env=env, timeout=30
        )

    # create/update roles
    role_sql = []
    for rname, pw in [("app_admin", app_pw), ("app_coach", app_pw), ("app_athlete", app_pw)]:
        role_sql.append(
            f"DO $$ BEGIN "
            f"IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='{rname}') "
            f"THEN CREATE ROLE {rname} LOGIN PASSWORD '{pw}'; "
            f"ELSE ALTER ROLE {rname} WITH LOGIN PASSWORD '{pw}'; "
            f"END IF; END $$;"
        )
    r = psql_stdin("\n".join(role_sql), db="postgres")
    if r.returncode != 0:
        err("roles: " + (r.stderr or "")[:300])
    else:
        ok("roles app_admin/app_coach/app_athlete")

    # grants
    grants = """
REVOKE ALL ON ALL TABLES IN SCHEMA public FROM PUBLIC;

GRANT USAGE ON SCHEMA public TO app_admin;
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO app_admin;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO app_admin;

GRANT USAGE ON SCHEMA public TO app_coach;
GRANT SELECT, INSERT, UPDATE, DELETE ON "спортсмен","спортсмен_в_группе","группа","сессия","кадр_сессии","оценка","найденная_ошибка","рекомендация" TO app_coach;
GRANT SELECT ON "туль","элемент_туля","стойка","техника","тип_движения","тип_ошибки","тренер","пользователь","роль","пользователь_роль","журнал_импорта","журнал_бэкапа" TO app_coach;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO app_coach;

GRANT USAGE ON SCHEMA public TO app_athlete;
GRANT SELECT ON "сессия","кадр_сессии","оценка","найденная_ошибка","рекомендация","туль","элемент_туля","спортсмен" TO app_athlete;
"""
    r = psql_stdin(grants, db="tul_analyzer")
    if r.returncode != 0:
        err("grants: " + (r.stderr or "")[:400])
    else:
        ok("GRANT/REVOKE applied")


# ============================================================
# 4. WEB APP
# ============================================================
def build_web_app():
    section("BUILD WEB APP")

    write("app/auth.py", r'''"""Auth: argon2 password hashing."""
from passlib.context import CryptContext

pwd_ctx = CryptContext(schemes=["argon2"], deprecated="auto")


def hash_password(plain: str) -> str:
    return pwd_ctx.hash(plain)


def verify_password(plain: str, hashed: str) -> bool:
    try:
        return pwd_ctx.verify(plain, hashed)
    except Exception:
        return False
''')

    write("app/deps.py", r'''"""Dependencies: current user from session."""
from fastapi import Request, HTTPException
from app.db import SessionLocal
from app.models import Пользователь, Пользователь_роль, Роль
from sqlalchemy import select


def get_user_from_session(request: Request):
    uid = request.session.get("user_id")
    if not uid:
        return None
    db = SessionLocal()
    try:
        u = db.execute(select(Пользователь).where(
            Пользователь.id_пользователя == uid)).scalar_one_or_none()
        if not u or u.заблокирован:
            return None
        rows = db.execute(
            select(Роль.название_роли)
            .join(Пользователь_роль, Пользователь_роль.id_роли == Роль.id_роли)
            .where(Пользователь_роль.id_пользователя == uid)
        ).fetchall()
        roles = [r[0] for r in rows]
        return {"id": u.id_пользователя, "логин": u.логин,
                "email": u.email, "roles": roles, "obj": u}
    finally:
        db.close()


def require_login(request: Request):
    u = get_user_from_session(request)
    if not u:
        raise HTTPException(status_code=302, headers={"Location": "/login"})
    return u


def require_role(*allowed):
    def _check(request: Request):
        u = get_user_from_session(request)
        if not u:
            raise HTTPException(status_code=302, headers={"Location": "/login"})
        if not any(r in allowed for r in u["roles"]):
            raise HTTPException(status_code=403, detail="Доступ запрещён")
        return u
    return _check
''')

    write("app/routers/auth.py", r'''"""Auth router."""
from fastapi import APIRouter, Request, Form
from fastapi.responses import RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy import select
from app.db import SessionLocal
from app.models import Пользователь
from app.auth import verify_password, hash_password
from app.deps import get_user_from_session

router = APIRouter()
templates = Jinja2Templates(directory="app/templates")


@router.get("/login")
async def login_page(request: Request):
    if get_user_from_session(request):
        return RedirectResponse("/", status_code=302)
    return templates.TemplateResponse("login.html", {"request": request, "error": None})


@router.post("/login")
async def login_post(request: Request, login: str = Form(...), password: str = Form(...)):
    db = SessionLocal()
    try:
        u = db.execute(select(Пользователь).where(Пользователь.логин == login)).scalar_one_or_none()
        if not u or not verify_password(password, u.хеш_пароля):
            return templates.TemplateResponse("login.html",
                                              {"request": request, "error": "Неверный логин или пароль"})
        if u.заблокирован:
            return templates.TemplateResponse("login.html",
                                              {"request": request, "error": "Учётная запись заблокирована"})
        request.session["user_id"] = u.id_пользователя
        return RedirectResponse("/", status_code=302)
    finally:
        db.close()


@router.get("/logout")
async def logout(request: Request):
    request.session.clear()
    return RedirectResponse("/login", status_code=302)


@router.post("/change_password")
async def change_password(request: Request, old: str = Form(...), new: str = Form(...)):
    u = get_user_from_session(request)
    if not u:
        return RedirectResponse("/login", status_code=302)
    db = SessionLocal()
    try:
        obj = db.execute(select(Пользователь).where(
            Пользователь.id_пользователя == u["id"])).scalar_one()
        if not verify_password(old, obj.хеш_пароля):
            return RedirectResponse("/?err=old_password", status_code=302)
        obj.хеш_пароля = hash_password(new)
        db.commit()
        return RedirectResponse("/?msg=password_changed", status_code=302)
    finally:
        db.close()
''')

    write("app/routers/admin.py", r'''"""Admin: user management."""
from fastapi import APIRouter, Request
from fastapi.responses import RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy import select
from datetime import datetime
from app.db import SessionLocal
from app.models import Пользователь, Роль, Пользователь_роль
from app.deps import require_role

router = APIRouter()
templates = Jinja2Templates(directory="app/templates")


@router.get("/admin/users")
async def users_list(request: Request):
    u = require_role("Администратор")(request)
    db = SessionLocal()
    try:
        users = db.execute(select(Пользователь).order_by(Пользователь.id_пользователя)).scalars().all()
        rows = []
        for x in users:
            role_names = [r[0] for r in db.execute(
                select(Роль.название_роли)
                .join(Пользователь_роль, Пользователь_роль.id_роли == Роль.id_роли)
                .where(Пользователь_роль.id_пользователя == x.id_пользователя)).fetchall()]
            rows.append({"id": x.id_пользователя, "логин": x.логин, "email": x.email,
                         "заблокирован": x.заблокирован, "roles": ", ".join(role_names)})
        return templates.TemplateResponse("admin_users.html",
                                          {"request": request, "user": u, "users": rows})
    finally:
        db.close()


@router.post("/admin/users/{uid}/block")
async def block_user(request: Request, uid: int):
    require_role("Администратор")(request)
    db = SessionLocal()
    try:
        u = db.execute(select(Пользователь).where(Пользователь.id_пользователя == uid)).scalar_one()
        u.заблокирован = True
        u.дата_блокировки = datetime.utcnow()
        db.commit()
        return RedirectResponse("/admin/users", status_code=302)
    finally:
        db.close()


@router.post("/admin/users/{uid}/unblock")
async def unblock_user(request: Request, uid: int):
    require_role("Администратор")(request)
    db = SessionLocal()
    try:
        u = db.execute(select(Пользователь).where(Пользователь.id_пользователя == uid)).scalar_one()
        u.заблокирован = False
        u.дата_блокировки = None
        db.commit()
        return RedirectResponse("/admin/users", status_code=302)
    finally:
        db.close()
''')

    write("app/routers/reports.py", r'''"""Reports: 5 parameterized queries + CSV/XLSX."""
from fastapi import APIRouter, Request
from fastapi.responses import StreamingResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy import text
from datetime import datetime
import io, csv
from app.db import SessionLocal
from app.deps import require_login

router = APIRouter()
templates = Jinja2Templates(directory="app/templates")


def _rows(db, sql, params):
    return [dict(r) for r in db.execute(text(sql), params).mappings().all()]


def _csv_response(rows, headers, filename):
    buf = io.StringIO()
    w = csv.writer(buf, delimiter=";", quoting=csv.QUOTE_MINIMAL)
    w.writerow(headers)
    for row in rows:
        w.writerow([row.get(h, "") for h in headers])
    content = "\ufeff" + buf.getvalue()
    return StreamingResponse(
        iter([content.encode("utf-8")]),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'}
    )


def _xlsx_response(rows, headers, filename):
    from openpyxl import Workbook
    wb = Workbook()
    ws = wb.active
    ws.append(headers)
    for row in rows:
        ws.append([row.get(h, "") for h in headers])
    buf = io.BytesIO()
    wb.save(buf); buf.seek(0)
    return StreamingResponse(
        buf,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'}
    )


def _meta(rows, headers, user, report, params):
    return {"rows": rows, "headers": headers, "user": user["логин"],
            "report": report, "params": params,
            "date": datetime.now().strftime("%Y-%m-%d %H:%M:%S")}


@router.get("/reports")
async def reports_index(request: Request):
    u = require_login(request)
    return templates.TemplateResponse("reports.html", {"request": request, "user": u})


@router.get("/reports/r1")
async def r1(request: Request, athlete_id: int = 0,
             date_from: str = "2020-01-01", date_to: str = "2099-12-31",
             fmt: str = "html"):
    u = require_login(request)
    db = SessionLocal()
    try:
        params = {"aid": athlete_id, "df": date_from, "dt": date_to}
        sql = """
        SELECT DATE_TRUNC('month', с.дата_записи) AS месяц,
               COUNT(*) AS сессий,
               ROUND(AVG(о.итоговый_балл), 2) AS средний_балл
        FROM сессия с
        JOIN оценка о ON о.id_сессии = с.id_сессии
        JOIN спортсмен сп ON сп.id_спортсмена = с.id_спортсмена
        JOIN туль т ON т.id_туля = с.id_туля
        WHERE с.является_эталоном = FALSE
          AND (:aid = 0 OR сп.id_спортсмена = :aid)
          AND с.дата_записи::date BETWEEN :df AND :dt
        GROUP BY DATE_TRUNC('month', с.дата_записи)
        HAVING COUNT(*) >= 1
        ORDER BY 1
        """
        rows = _rows(db, sql, params)
        headers = ["месяц", "сессий", "средний_балл"]
        meta = _meta(rows, headers, u, "Динамика среднего балла спортсмена по месяцам", params)
        if fmt == "csv": return _csv_response(rows, headers, "report1.csv")
        if fmt == "xlsx": return _xlsx_response(rows, headers, "report1.xlsx")
        return templates.TemplateResponse("report_view.html", {"request": request, "user": u, **meta})
    finally:
        db.close()


@router.get("/reports/r2")
async def r2(request: Request, group_id: int = 0,
             date_from: str = "2020-01-01", date_to: str = "2099-12-31",
             fmt: str = "html"):
    u = require_login(request)
    db = SessionLocal()
    try:
        params = {"gid": group_id, "df": date_from, "dt": date_to}
        sql = """
        SELECT то.название AS тип_ошибки,
               COUNT(*) AS всего,
               ROUND(AVG(но.величина_отклонения), 2) AS среднее_отклонение
        FROM найденная_ошибка но
        JOIN тип_ошибки то ON то.id_типа_ошибки = но.id_типа_ошибки
        JOIN оценка о ON о.id_оценки = но.id_оценки
        JOIN сессия с ON с.id_сессии = о.id_сессии
        JOIN спортсмен сп ON сп.id_спортсмена = с.id_спортсмена
        JOIN спортсмен_в_группе сг ON сг.id_спортсмена = сп.id_спортсмена
        JOIN группа г ON г.id_группы = сг.id_группы
        WHERE (:gid = 0 OR г.id_группы = :gid)
          AND с.дата_записи::date BETWEEN :df AND :dt
        GROUP BY то.название
        ORDER BY всего DESC
        """
        rows = _rows(db, sql, params)
        headers = ["тип_ошибки", "всего", "среднее_отклонение"]
        meta = _meta(rows, headers, u, "Топ частых ошибок в группе за период", params)
        if fmt == "csv": return _csv_response(rows, headers, "report2.csv")
        if fmt == "xlsx": return _xlsx_response(rows, headers, "report2.xlsx")
        return templates.TemplateResponse("report_view.html", {"request": request, "user": u, **meta})
    finally:
        db.close()


@router.get("/reports/r3")
async def r3(request: Request, group_id: int = 0,
             date_from: str = "2020-01-01", date_to: str = "2099-12-31",
             fmt: str = "html"):
    u = require_login(request)
    db = SessionLocal()
    try:
        params = {"gid": group_id, "df": date_from, "dt": date_to}
        sql = """
        SELECT т.название AS туль,
               COUNT(*) AS сессий,
               ROUND(AVG(о.итоговый_балл), 2) AS средний_балл,
               ROUND(MIN(о.итоговый_балл), 2) AS мин_балл,
               ROUND(MAX(о.итоговый_балл), 2) AS макс_балл
        FROM оценка о
        JOIN сессия с ON с.id_сессии = о.id_сессии
        JOIN туль т ON т.id_туля = с.id_туля
        JOIN спортсмен_в_группе сг ON сг.id_спортсмена = с.id_спортсмена
        WHERE (:gid = 0 OR сг.id_группы = :gid)
          AND с.дата_записи::date BETWEEN :df AND :dt
        GROUP BY т.название
        HAVING AVG(о.итоговый_балл) > 0
        ORDER BY средний_балл DESC
        """
        rows = _rows(db, sql, params)
        headers = ["туль", "сессий", "средний_балл", "мин_балл", "макс_балл"]
        meta = _meta(rows, headers, u, "Средний балл по тулю в группе", params)
        if fmt == "csv": return _csv_response(rows, headers, "report3.csv")
        if fmt == "xlsx": return _xlsx_response(rows, headers, "report3.xlsx")
        return templates.TemplateResponse("report_view.html", {"request": request, "user": u, **meta})
    finally:
        db.close()


@router.get("/reports/r4")
async def r4(request: Request, min_score: float = 50,
             date_from: str = "2020-01-01", date_to: str = "2099-12-31",
             fmt: str = "html"):
    u = require_login(request)
    db = SessionLocal()
    try:
        params = {"min": min_score, "df": date_from, "dt": date_to}
        sql = """
        SELECT сп.ФИО AS спортсмен, т.название AS туль,
               с.дата_записи AS дата, о.итоговый_балл AS балл,
               COUNT(но.id_ошибки) AS ошибок
        FROM сессия с
        JOIN оценка о ON о.id_сессии = с.id_сессии
        JOIN спортсмен сп ON сп.id_спортсмена = с.id_спортсмена
        JOIN туль т ON т.id_туля = с.id_туля
        LEFT JOIN найденная_ошибка но ON но.id_оценки = о.id_оценки
        WHERE о.итоговый_балл < :min
          AND с.дата_записи::date BETWEEN :df AND :dt
        GROUP BY сп.ФИО, т.название, с.дата_записи, о.итоговый_балл
        ORDER BY о.итоговый_балл ASC
        """
        rows = _rows(db, sql, params)
        headers = ["спортсмен", "туль", "дата", "балл", "ошибок"]
        meta = _meta(rows, headers, u, "Сессии с низким баллом", params)
        if fmt == "csv": return _csv_response(rows, headers, "report4.csv")
        if fmt == "xlsx": return _xlsx_response(rows, headers, "report4.xlsx")
        return templates.TemplateResponse("report_view.html", {"request": request, "user": u, **meta})
    finally:
        db.close()


@router.get("/reports/r5")
async def r5(request: Request, tul_id: int = 0, fmt: str = "html"):
    u = require_login(request)
    db = SessionLocal()
    try:
        params = {"tid": tul_id}
        sql = """
        SELECT т.название AS туль, э.номер_элемента AS "№",
               ст.название AS стойка, те.название AS техника,
               э.конечность, э.направление
        FROM элемент_туля э
        JOIN туль т ON т.id_туля = э.id_туля
        LEFT JOIN стойка ст ON ст.id_стойки = э.id_стойки
        LEFT JOIN техника те ON те.id_техники = э.id_техники
        WHERE (:tid = 0 OR т.id_туля = :tid)
        ORDER BY т.номер_туля, э.номер_элемента
        """
        rows = _rows(db, sql, params)
        headers = ["туль", "№", "стойка", "техника", "конечность", "направление"]
        meta = _meta(rows, headers, u, "Использование техник и стоек по элементам туля", params)
        if fmt == "csv": return _csv_response(rows, headers, "report5.csv")
        if fmt == "xlsx": return _xlsx_response(rows, headers, "report5.xlsx")
        return templates.TemplateResponse("report_view.html", {"request": request, "user": u, **meta})
    finally:
        db.close()
''')

    write("app/routers/analytics.py", r'''"""Analytics dashboard."""
from fastapi import APIRouter, Request
from fastapi.templating import Jinja2Templates
from sqlalchemy import text
from app.db import SessionLocal
from app.deps import require_login

router = APIRouter()
templates = Jinja2Templates(directory="app/templates")


@router.get("/dashboard")
async def dashboard(request: Request):
    u = require_login(request)
    db = SessionLocal()
    try:
        total = db.execute(text("""
            SELECT COUNT(*) AS n,
                   COALESCE(ROUND(AVG(итоговый_балл), 1), 0) AS avg
            FROM сессия с JOIN оценка о ON о.id_сессии = с.id_сессии
            WHERE с.является_эталоном = FALSE
        """)).mappings().first()

        top_errors = db.execute(text("""
            SELECT то.название AS name, COUNT(*) AS cnt
            FROM найденная_ошибка но
            JOIN тип_ошибки то ON то.id_типа_ошибки = но.id_типа_ошибки
            GROUP BY то.название ORDER BY cnt DESC LIMIT 5
        """)).mappings().all()

        ranking = db.execute(text("""
            SELECT сп.ФИО AS name,
                   ROUND(AVG(о.итоговый_балл), 1) AS avg_score,
                   RANK() OVER (ORDER BY AVG(о.итоговый_балл) DESC) AS rk
            FROM оценка о
            JOIN сессия с ON с.id_сессии = о.id_сессии
            JOIN спортсмен сп ON сп.id_спортсмена = с.id_спортсмена
            WHERE с.является_эталоном = FALSE
            GROUP BY сп.ФИО
            ORDER BY rk
            LIMIT 10
        """)).mappings().all()

        return templates.TemplateResponse("dashboard.html", {
            "request": request, "user": u,
            "total": total, "top_errors": list(top_errors),
            "ranking": list(ranking),
        })
    finally:
        db.close()
''')

    write("app/routers/imports.py", r'''"""Import CSV router."""
from fastapi import APIRouter, Request, UploadFile, File
from fastapi.responses import RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy import select
from datetime import datetime
import csv, io
from app.db import SessionLocal
from app.models import (Журнал_импорта, Туль, Стойка, Техника,
                        Элемент_туля, Тип_движения)
from app.deps import require_login, get_user_from_session

router = APIRouter()
templates = Jinja2Templates(directory="app/templates")

STANCE_MAP = {
    "гуннун соги": "Гуннун соги", "куннун соги": "Гуннун соги",
    "ниунджа соги": "Ньюнча соги", "ньюнча соги": "Ньюнча соги",
    "наранхи чунби соги": "Наранхи чунби соги",
}
TECH_MAP = {
    "пальмок наджундэ макки": "Пальмок наджундэ макки",
    "каундэ чируги": "Каундэ чируги",
    "ан пальмок каундэ макки": "Ан пальмок каундэ макки",
}
VALID_DIRS = {"A", "B", "C", "D"}


@router.get("/imports")
async def imports_page(request: Request):
    u = require_login(request)
    db = SessionLocal()
    try:
        logs = db.execute(select(Журнал_импорта).order_by(
            Журнал_импорта.дата.desc()).limit(20)).scalars().all()
        return templates.TemplateResponse("imports.html",
                                          {"request": request, "user": u, "logs": logs})
    finally:
        db.close()


@router.post("/imports/chon-ji")
async def import_chonji(request: Request, file: UploadFile = File(...)):
    u = get_user_from_session(request)
    if not u:
        return RedirectResponse("/login", status_code=302)
    content = (await file.read()).decode("utf-8-sig")
    first_line = content.splitlines()[0] if content.splitlines() else ""
    delim = ";" if (first_line.count(";") > first_line.count(",")) else ","
    reader = csv.DictReader(io.StringIO(content), delimiter=delim)
    if reader.fieldnames:
        reader.fieldnames = [(h or "").strip().lower().lstrip("\ufeff") for h in reader.fieldnames]

    db = SessionLocal()
    errors = []
    accepted = 0
    total = 0
    try:
        tul = db.execute(select(Туль).where(Туль.номер_туля == 1)).scalar_one_or_none()
        if not tul:
            tul = Туль(название="Чон-Джи", номер_туля=1, требуемый_пояс="10 гып")
            db.add(tul); db.flush()
        mt_normal = db.execute(select(Тип_движения).where(
            Тип_движения.название == "Normal")).scalar_one_or_none()
        if not mt_normal:
            mt_normal = Тип_движения(название="Normal"); db.add(mt_normal); db.flush()

        for row in reader:
            total += 1
            mv_raw = (row.get("movement") or "").strip()
            if not mv_raw.isdigit():
                errors.append(f"строка {total}: невалидный movement={mv_raw!r}")
                continue
            mv = int(mv_raw)
            stance_raw = (row.get("stance") or "").strip()
            tech_raw = (row.get("technique") or "").strip()
            direction = (row.get("direction") or "").strip()

            stance = None; tech = None
            if stance_raw and stance_raw != "-":
                canon = STANCE_MAP.get(stance_raw.lower(), stance_raw)
                stance = db.execute(select(Стойка).where(Стойка.название == canon)).scalar_one_or_none()
                if not stance:
                    stance = Стойка(название=canon); db.add(stance); db.flush()
            if tech_raw and tech_raw != "-":
                canon = TECH_MAP.get(tech_raw.lower(), tech_raw)
                tech = db.execute(select(Техника).where(Техника.название == canon)).scalar_one_or_none()
                if not tech:
                    tech = Техника(название=canon); db.add(tech); db.flush()
            if direction and direction.upper() not in VALID_DIRS:
                errors.append(f"строка {total} (movement={mv}): недопустимое направление {direction!r}")
                continue

            existing = db.execute(select(Элемент_туля).where(
                Элемент_туля.id_туля == tul.id_туля,
                Элемент_туля.номер_элемента == mv
            )).scalar_one_or_none()
            if existing:
                errors.append(f"строка {total} (movement={mv}): дубликат")
                continue

            el = Элемент_туля(
                id_туля=tul.id_туля,
                id_стойки=stance.id_стойки if stance else None,
                id_техники=tech.id_техники if tech else None,
                id_типа_движения=mt_normal.id_типа,
                номер_элемента=mv,
                направление=direction or None,
                конечность=(row.get("limb") or "").strip() or None,
                full_text=(row.get("full_text") or "").strip() or None,
                page=int(row["page"]) if (row.get("page") or "").isdigit() else None,
            )
            db.add(el); accepted += 1

        db.add(Журнал_импорта(
            имя_файла=file.filename or "upload.csv",
            id_пользователя=u["id"],
            дата=datetime.utcnow(),
            всего_строк=total, принято=accepted, отклонено=len(errors),
            протокол="\n".join(errors) if errors else "Все строки приняты",
        ))
        db.commit()
    except Exception as e:
        db.rollback()
        errors.append(f"Ошибка транзакции: {e}")
    finally:
        db.close()
    return RedirectResponse("/imports", status_code=302)
''')

    write("app/routers/backup.py", r'''"""Backup router."""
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
''')

    write("app/routers/sessions.py", r'''"""Sessions list + detail."""
from fastapi import APIRouter, Request
from fastapi.templating import Jinja2Templates
from sqlalchemy import select
from app.db import SessionLocal
from app.models import Сессия, Оценка, Туль, Спортсмен, Найденная_ошибка, Рекомендация
from app.deps import require_login

router = APIRouter()
templates = Jinja2Templates(directory="app/templates")


@router.get("/sessions")
async def sessions_list(request: Request):
    u = require_login(request)
    db = SessionLocal()
    try:
        rows = db.execute(select(Сессия).order_by(Сессия.дата_записи.desc()).limit(100)).scalars().all()
        items = []
        for s in rows:
            sp = db.execute(select(Спортсмен).where(Спортсмен.id_спортсмена == s.id_спортсмена)).scalar_one_or_none()
            tu = db.execute(select(Туль).where(Туль.id_туля == s.id_туля)).scalar_one_or_none()
            oc = db.execute(select(Оценка).where(Оценка.id_сессии == s.id_сессии)).scalar_one_or_none()
            items.append({
                "id": s.id_сессии,
                "sport": sp.ФИО if sp else "—",
                "tul": tu.название if tu else "—",
                "date": s.дата_записи.strftime("%Y-%m-%d %H:%M") if s.дата_записи else "—",
                "score": round(oc.итоговый_балл, 1) if (oc and oc.итоговый_балл) else "—",
                "эталон": "ДА" if s.является_эталоном else "нет",
            })
        return templates.TemplateResponse("sessions.html",
                                          {"request": request, "user": u, "items": items})
    finally:
        db.close()


@router.get("/sessions/{sid}")
async def session_detail(request: Request, sid: int):
    u = require_login(request)
    db = SessionLocal()
    try:
        s = db.execute(select(Сессия).where(Сессия.id_сессии == sid)).scalar_one_or_none()
        if not s:
            return templates.TemplateResponse("sessions.html",
                                              {"request": request, "user": u, "items": []})
        oc = db.execute(select(Оценка).where(Оценка.id_сессии == sid)).scalar_one_or_none()
        errs = []; recs = []
        if oc:
            errs = db.execute(select(Найденная_ошибка).where(
                Найденная_ошибка.id_оценки == oc.id_оценки)).scalars().all()
            recs = db.execute(select(Рекомендация).where(
                Рекомендация.id_оценки == oc.id_оценки)).scalars().all()
        return templates.TemplateResponse("session_detail.html",
                                          {"request": request, "user": u,
                                           "s": s, "o": oc, "errs": errs, "recs": recs})
    finally:
        db.close()
''')

    write("app/main.py", r'''"""Tul Analyzer — FastAPI main."""
from fastapi import FastAPI, Request
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from fastapi.responses import RedirectResponse
from starlette.middleware.sessions import SessionMiddleware

from app.config import settings
from app.deps import get_user_from_session
from app.routers import auth, admin, reports, analytics, imports, backup, sessions

app = FastAPI(title="Tul Analyzer — ITF Tul Analysis")

app.add_middleware(SessionMiddleware, secret_key=settings.app_secret_key)

app.mount("/static", StaticFiles(directory="app/static"), name="static")
templates = Jinja2Templates(directory="app/templates")

app.include_router(auth.router)
app.include_router(admin.router)
app.include_router(reports.router)
app.include_router(analytics.router)
app.include_router(imports.router)
app.include_router(backup.router)
app.include_router(sessions.router)


@app.get("/")
async def index(request: Request):
    u = get_user_from_session(request)
    if not u:
        return RedirectResponse("/login", status_code=302)
    return templates.TemplateResponse("index.html",
                                      {"request": request, "user": u})


@app.get("/health")
async def health():
    return {"status": "ok"}
''')

    ok("FastAPI routers + main.py written")


def build_templates():
    section("BUILD TEMPLATES")

    write("app/templates/base.html", r'''<!doctype html>
<html lang="ru">
<head>
<meta charset="utf-8">
<title>{% block title %}Tul Analyzer{% endblock %}</title>
<link href="https://cdn.jsdelivr.net/npm/bootstrap@5.3.2/dist/css/bootstrap.min.css" rel="stylesheet">
</head>
<body class="bg-light">
<nav class="navbar navbar-expand-lg navbar-dark bg-dark mb-4">
  <div class="container-fluid">
    <a class="navbar-brand" href="/">Tul Analyzer</a>
    {% if user %}
    <div class="navbar-nav">
      <a class="nav-link" href="/dashboard">Дашборд</a>
      <a class="nav-link" href="/sessions">Сессии</a>
      <a class="nav-link" href="/reports">Отчёты</a>
      <a class="nav-link" href="/imports">Импорт</a>
      {% if 'Администратор' in user.roles %}
      <a class="nav-link" href="/admin/users">Пользователи</a>
      <a class="nav-link" href="/backups">Бэкапы</a>
      {% endif %}
    </div>
    <div class="ms-auto text-light">
      <span class="me-3">{{ user.логин }} ({{ user.roles|join(', ') }})</span>
      <a href="/logout" class="btn btn-sm btn-outline-light">Выйти</a>
    </div>
    {% endif %}
  </div>
</nav>
<div class="container">
  {% block content %}{% endblock %}
</div>
</body>
</html>''')

    write("app/templates/login.html", r'''{% extends "base.html" %}
{% block content %}
<div class="row justify-content-center">
  <div class="col-md-4">
    <h2 class="mb-3">Вход в систему</h2>
    {% if error %}<div class="alert alert-danger">{{ error }}</div>{% endif %}
    <form method="post" action="/login">
      <div class="mb-2">
        <label>Логин</label>
        <input name="login" class="form-control" required autofocus>
      </div>
      <div class="mb-2">
        <label>Пароль</label>
        <input type="password" name="password" class="form-control" required>
      </div>
      <button class="btn btn-primary">Войти</button>
    </form>
    <hr>
    <small class="text-muted">
      admin / admin123<br>coach1 / coach123<br>athlete1 / athlete123
    </small>
  </div>
</div>
{% endblock %}''')

    write("app/templates/index.html", r'''{% extends "base.html" %}
{% block content %}
<h1>Добро пожаловать, {{ user.логин }}!</h1>
<p>Система анализа техники выполнения тулей ITF.</p>
<div class="row">
  <div class="col-md-4"><a href="/dashboard" class="btn btn-primary w-100 mb-2">Дашборд</a></div>
  <div class="col-md-4"><a href="/sessions" class="btn btn-secondary w-100 mb-2">Сессии</a></div>
  <div class="col-md-4"><a href="/reports" class="btn btn-info w-100 mb-2">Отчёты</a></div>
</div>
{% endblock %}''')

    write("app/templates/dashboard.html", r'''{% extends "base.html" %}
{% block content %}
<h1>Дашборд аналитики</h1>
<div class="row mb-4">
  <div class="col-md-4"><div class="card text-center"><div class="card-body">
    <h5>Всего сессий</h5><h2>{{ total.n }}</h2></div></div></div>
  <div class="col-md-4"><div class="card text-center"><div class="card-body">
    <h5>Средний балл</h5><h2>{{ total.avg }}</h2></div></div></div>
  <div class="col-md-4"><div class="card text-center"><div class="card-body">
    <h5>Типов ошибок</h5><h2>{{ top_errors|length }}</h2></div></div></div>
</div>
<div class="row">
  <div class="col-md-6">
    <h3>Топ ошибок</h3>
    <table class="table table-sm">
      <thead><tr><th>Тип</th><th>Кол-во</th></tr></thead>
      <tbody>{% for e in top_errors %}<tr><td>{{ e.name }}</td><td>{{ e.cnt }}</td></tr>{% endfor %}</tbody>
    </table>
  </div>
  <div class="col-md-6">
    <h3>Рейтинг спортсменов</h3>
    <table class="table table-sm">
      <thead><tr><th>#</th><th>Спортсмен</th><th>Средний балл</th></tr></thead>
      <tbody>{% for r in ranking %}<tr><td>{{ r.rk }}</td><td>{{ r.name }}</td><td>{{ r.avg_score }}</td></tr>{% endfor %}</tbody>
    </table>
  </div>
</div>
{% endblock %}''')

    write("app/templates/reports.html", r'''{% extends "base.html" %}
{% block content %}
<h1>Отчёты</h1>
<div class="list-group">
  <a class="list-group-item" href="/reports/r1">1. Динамика среднего балла спортсмена по месяцам</a>
  <a class="list-group-item" href="/reports/r2">2. Топ частых ошибок в группе за период</a>
  <a class="list-group-item" href="/reports/r3">3. Средний балл по тулю в группе</a>
  <a class="list-group-item" href="/reports/r4">4. Сессии с низким баллом</a>
  <a class="list-group-item" href="/reports/r5">5. Техники и стойки по элементам туля</a>
</div>
{% endblock %}''')

    write("app/templates/report_view.html", r'''{% extends "base.html" %}
{% block content %}
<h1>{{ report }}</h1>
<p><strong>Пользователь:</strong> {{ user }} | <strong>Дата:</strong> {{ date }}</p>
<p><strong>Параметры:</strong> {{ params }}</p>
<p>
  <a class="btn btn-sm btn-outline-primary" href="?fmt=csv">Скачать CSV</a>
  <a class="btn btn-sm btn-outline-primary" href="?fmt=xlsx">Скачать XLSX</a>
</p>
<table class="table table-striped table-sm">
  <thead><tr>{% for h in headers %}<th>{{ h }}</th>{% endfor %}</tr></thead>
  <tbody>{% for r in rows %}<tr>{% for h in headers %}<td>{{ r[h] }}</td>{% endfor %}</tr>{% endfor %}</tbody>
</table>
<p>Всего строк: {{ rows|length }}</p>
{% endblock %}''')

    write("app/templates/admin_users.html", r'''{% extends "base.html" %}
{% block content %}
<h1>Пользователи</h1>
<table class="table">
<thead><tr><th>ID</th><th>Логин</th><th>Email</th><th>Роли</th><th>Статус</th><th></th></tr></thead>
<tbody>
{% for u in users %}
<tr>
  <td>{{ u.id }}</td><td>{{ u.логин }}</td><td>{{ u.email }}</td><td>{{ u.roles }}</td>
  <td>{% if u.заблокирован %}<span class="badge bg-danger">заблокирован</span>{% else %}<span class="badge bg-success">активен</span>{% endif %}</td>
  <td>
  {% if u.заблокирован %}
    <form method="post" action="/admin/users/{{ u.id }}/unblock" style="display:inline">
      <button class="btn btn-sm btn-outline-success">Разблокировать</button></form>
  {% else %}
    <form method="post" action="/admin/users/{{ u.id }}/block" style="display:inline">
      <button class="btn btn-sm btn-outline-danger">Блокировать</button></form>
  {% endif %}
  </td>
</tr>
{% endfor %}
</tbody></table>
{% endblock %}''')

    write("app/templates/sessions.html", r'''{% extends "base.html" %}
{% block content %}
<h1>Сессии</h1>
<table class="table table-sm">
<thead><tr><th>ID</th><th>Спортсмен</th><th>Туль</th><th>Дата</th><th>Балл</th><th>Эталон</th><th></th></tr></thead>
<tbody>{% for i in items %}
<tr><td>{{ i.id }}</td><td>{{ i.sport }}</td><td>{{ i.tul }}</td><td>{{ i.date }}</td>
<td>{{ i.score }}</td><td>{{ i.эталон }}</td>
<td><a href="/sessions/{{ i.id }}" class="btn btn-sm btn-outline-primary">Открыть</a></td></tr>
{% endfor %}</tbody></table>
{% endblock %}''')

    write("app/templates/session_detail.html", r'''{% extends "base.html" %}
{% block content %}
<h1>Сессия #{{ s.id_сессии }}</h1>
<p>Эталон: <strong>{{ 'да' if s.является_эталоном else 'нет' }}</strong></p>
{% if o %}
<h3>Оценка: {{ o.итоговый_балл }} ({{ o.статус or '—' }})</h3>
<h4>Найденные ошибки ({{ errs|length }})</h4>
<table class="table table-sm">
<thead><tr><th>Тип</th><th>Кадр</th><th>Отклонение</th><th>Важность</th></tr></thead>
<tbody>{% for e in errs %}<tr><td>{{ e.id_типа_ошибки }}</td><td>{{ e.номер_кадра }}</td><td>{{ e.величина_отклонения }}</td><td>{{ e.важность }}</td></tr>{% endfor %}</tbody>
</table>
<h4>Рекомендации ({{ recs|length }})</h4>
<ul>{% for r in recs %}<li>{{ r.текст }}</li>{% endfor %}</ul>
{% else %}<p>Оценки пока нет.</p>{% endif %}
{% endblock %}''')

    write("app/templates/imports.html", r'''{% extends "base.html" %}
{% block content %}
<h1>Импорт данных</h1>
<h3>Загрузка правил Чон-Джи</h3>
<form method="post" action="/imports/chon-ji" enctype="multipart/form-data" class="mb-4">
  <input type="file" name="file" accept=".csv" class="form-control mb-2" required>
  <button class="btn btn-primary">Импортировать CSV</button>
</form>
<h3>Журнал импорта</h3>
<table class="table table-sm">
<thead><tr><th>Дата</th><th>Файл</th><th>Всего</th><th>Принято</th><th>Отклонено</th></tr></thead>
<tbody>{% for l in logs %}
<tr><td>{{ l.дата.strftime('%Y-%m-%d %H:%M') if l.дата else '—' }}</td>
<td>{{ l.имя_файла }}</td><td>{{ l.всего_строк }}</td><td>{{ l.принято }}</td><td>{{ l.отклонено }}</td></tr>
{% endfor %}</tbody></table>
{% endblock %}''')

    write("app/templates/backups.html", r'''{% extends "base.html" %}
{% block content %}
<h1>Резервное копирование</h1>
<form method="post" action="/backups/run" class="mb-4">
  <button class="btn btn-success">Создать резервную копию</button>
</form>
<table class="table table-sm">
<thead><tr><th>Дата</th><th>Файл</th><th>Размер</th><th>Статус</th><th>Ошибка</th><th>Инициатор</th></tr></thead>
<tbody>{% for r in rows %}
<tr><td>{{ r.дата.strftime('%Y-%m-%d %H:%M') if r.дата else '—' }}</td>
<td>{{ r.имя_файла }}</td><td>{{ r.размер_байт or 0 }}</td>
<td><span class="badge bg-{{ 'success' if r.статус == 'OK' else 'danger' }}">{{ r.статус }}</span></td>
<td>{{ r.ошибка or '' }}</td><td>{{ r.инициатор }}</td></tr>
{% endfor %}</tbody></table>
{% endblock %}''')

    ok("templates built")


def build_backup_scripts():
    section("BACKUP SCRIPTS")
    write("scripts/backup.py", r'''"""Standalone backup script."""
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
''')

    write("scripts/restore.py", r'''"""Restore latest backup into tul_analyzer_restore."""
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
''')
    ok("scripts written")


def main():
    section("BUILD ALL")
    patch_config()
    seed_roles_and_users()
    seed_chonji_from_csv()
    setup_db_roles()
    build_web_app()
    build_templates()
    build_backup_scripts()

    section("DONE")
    print("""
Запуск:
  cd C:\\Users\\sereg\\OneDrive\\Desktop\\Kursach\\tul_analyzer
  .\\.venv\\Scripts\\Activate.ps1
  uvicorn app.main:app --reload

Открой: http://localhost:8000

Логины:
  admin / admin123      (Администратор)
  coach1 / coach123     (Тренер)
  athlete1 / athlete123 (Спортсмен)

Страницы:
  /login         вход
  /dashboard     дашборд (задание 10)
  /sessions      сессии
  /reports       5 отчётов с CSV/XLSX (задание 2)
  /imports       импорт CSV (задание 4)
  /admin/users   управление пользователями (задание 1)
  /backups       резервное копирование (задание 3)
""")


if __name__ == "__main__":
    main()