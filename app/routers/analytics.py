"""Analytics dashboard: scoped by role (Admin all, Coach own/unassigned, Athlete self)."""
from fastapi import APIRouter, Request
from fastapi.templating import Jinja2Templates
from sqlalchemy import text, select
from app.db import SessionLocal
from app.models import Тренер, Спортсмен
from app.deps import require_login

router = APIRouter()
templates = Jinja2Templates(directory="app/templates")


def _scope_ids(db, user):
    roles = user["roles"]
    if "Администратор" in roles:
        return None  # all
    if "Тренер" in roles:
        coach = db.execute(select(Тренер).where(
            Тренер.id_пользователя == user["id"])).scalar_one_or_none()
        if coach:
            return [r[0] for r in db.execute(select(Спортсмен.id_спортсмена).where(
                (Спортсмен.id_тренера == coach.id_тренера) |
                (Спортсмен.id_тренера.is_(None))
            )).fetchall()]
        return []
    if "Спортсмен" in roles:
        ath = db.execute(select(Спортсмен).where(
            Спортсмен.id_пользователя == user["id"])).scalar_one_or_none()
        return [ath.id_спортсмена] if ath else []
    return []


@router.get("/dashboard")
async def dashboard(request: Request):
    u = require_login(request)
    db = SessionLocal()
    try:
        ids = _scope_ids(db, u)
        if ids is None:
            where = "TRUE"
            params = {}
        elif not ids:
            where = "FALSE"
            params = {}
        else:
            where = "с.id_спортсмена IN (" + ",".join(str(int(i)) for i in ids) + ")"
            params = {}

        total = db.execute(text(f"""
            SELECT COUNT(*) AS n,
                   COALESCE(ROUND(AVG(итоговый_балл)::numeric, 1), 0) AS avg
            FROM сессия с JOIN оценка о ON о.id_сессии = с.id_сессии
            WHERE с.является_эталоном = FALSE AND {where}
        """), params).mappings().first()

        top_errors = db.execute(text(f"""
            SELECT то.название AS name, COUNT(*) AS cnt
            FROM найденная_ошибка но
            JOIN тип_ошибки то ON то.id_типа_ошибки = но.id_типа_ошибки
            JOIN оценка о ON о.id_оценки = но.id_оценки
            JOIN сессия с ON с.id_сессии = о.id_сессии
            WHERE {where}
            GROUP BY то.название ORDER BY cnt DESC LIMIT 5
        """), params).mappings().all()

        ranking = db.execute(text(f"""
            SELECT сп.ФИО AS name,
                   ROUND(AVG(о.итоговый_балл)::numeric, 1) AS avg_score,
                   RANK() OVER (ORDER BY AVG(о.итоговый_балл) DESC) AS rk
            FROM оценка о
            JOIN сессия с ON с.id_сессии = о.id_сессии
            JOIN спортсмен сп ON сп.id_спортсмена = с.id_спортсмена
            WHERE с.является_эталоном = FALSE AND {where}
            GROUP BY сп.ФИО
            ORDER BY rk
            LIMIT 10
        """), params).mappings().all()

        scope_label = "Все спортсмены" if ids is None else (
            "Ваши сессии" if ("Спортсмен" in u["roles"] and not any(
                r in u["roles"] for r in ("Администратор", "Тренер"))) else "Ваши спортсмены и незакреплённые")
        return templates.TemplateResponse("dashboard.html", {
            "request": request, "user": u,
            "total": total, "top_errors": list(top_errors),
            "ranking": list(ranking), "scope_label": scope_label,
        })
    finally:
        db.close()
