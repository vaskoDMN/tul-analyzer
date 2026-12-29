"""Athletes router: Coach sees own athletes (+ unassigned) and can assign them."""
from fastapi import APIRouter, Request
from fastapi.responses import RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy import select, func

from app.db import SessionLocal
from app.models import Спортсмен, Тренер, Сессия, Оценка
from app.deps import require_role

router = APIRouter()
templates = Jinja2Templates(directory="app/templates")


@router.get("/athletes")
async def athletes_page(request: Request):
    u = require_role("Тренер", "Администратор")(request)
    db = SessionLocal()
    try:
        coach = db.execute(select(Тренер).where(
            Тренер.id_пользователя == u["id"])).scalar_one_or_none()

        if "Администратор" in u["roles"]:
            athletes = db.execute(select(Спортсмен).order_by(Спортсмен.ФИО)).scalars().all()
            unassigned = []
        else:
            own = db.execute(select(Спортсмен).where(
                Спортсмен.id_тренера == coach.id_тренера
            ).order_by(Спортсмен.ФИО)).scalars().all() if coach else []
            unassigned = db.execute(select(Спортсмен).where(
                Спортсмен.id_тренера.is_(None)
            ).order_by(Спортсмен.ФИО)).scalars().all()
            athletes = own

        rows = []
        for a in athletes:
            cnt = db.execute(select(func.count(Сессия.id_сессии)).where(
                Сессия.id_спортсмена == a.id_спортсмена,
                Сессия.является_эталоном == False
            )).scalar() or 0
            avg = db.execute(select(func.avg(Оценка.итоговый_балл)).join(
                Сессия, Сессия.id_сессии == Оценка.id_сессии
            ).where(
                Сессия.id_спортсмена == a.id_спортсмена,
                Сессия.является_эталоном == False
            )).scalar()
            rows.append({
                "id": a.id_спортсмена,
                "fio": a.ФИО,
                "belt": a.пояс or "—",
                "height": a.рост_см or "—",
                "sessions": cnt,
                "avg": round(float(avg), 1) if avg is not None else "—",
            })

        return templates.TemplateResponse("athletes.html", {
            "request": request, "user": u,
            "rows": rows, "unassigned": unassigned,
            "is_admin": "Администратор" in u["roles"],
            "has_coach_profile": coach is not None or "Администратор" in u["roles"],
        })
    finally:
        db.close()


@router.post("/athletes/{aid}/assign")
async def assign_athlete(request: Request, aid: int):
    u = require_role("Тренер")(request)
    db = SessionLocal()
    try:
        coach = db.execute(select(Тренер).where(
            Тренер.id_пользователя == u["id"])).scalar_one_or_none()
        if coach:
            ath = db.execute(select(Спортсмен).where(
                Спортсмен.id_спортсмена == aid)).scalar_one_or_none()
            if ath and ath.id_тренера is None:
                ath.id_тренера = coach.id_тренера
                db.commit()
        return RedirectResponse("/athletes", status_code=302)
    finally:
        db.close()
