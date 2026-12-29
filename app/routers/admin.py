"""Admin: user management."""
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
