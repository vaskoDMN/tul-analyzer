"""Dependencies: current user from session, role checks."""
from fastapi import Request, HTTPException
from sqlalchemy import select
from app.db import SessionLocal
from app.models import Пользователь, Пользователь_роль, Роль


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
            raise HTTPException(status_code=403,
                                detail="Недостаточно прав для доступа к этому разделу")
        return u
    return _check
