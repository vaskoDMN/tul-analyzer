"""Sessions list + detail with role scoping and athlete filter."""
from fastapi import APIRouter, Request, HTTPException
from fastapi.templating import Jinja2Templates
from sqlalchemy import select
from app.db import SessionLocal
from app.models import (Сессия, Оценка, Туль, Спортсмен, Тренер,
                        Найденная_ошибка, Рекомендация)
from app.deps import require_login

router = APIRouter()
templates = Jinja2Templates(directory="app/templates")


def _scope_filter(db, user):
    """Return (sqlalchemy condition, set of allowed athlete ids or None for all)."""
    roles = user["roles"]
    if "Администратор" in roles:
        return None, None
    if "Тренер" in roles:
        coach = db.execute(select(Тренер).where(
            Тренер.id_пользователя == user["id"])).scalar_one_or_none()
        if coach:
            ids = [r[0] for r in db.execute(select(Спортсмен.id_спортсмена).where(
                (Спортсмен.id_тренера == coach.id_тренера) |
                (Спортсмен.id_тренера.is_(None))
            )).fetchall()]
            if ids:
                cond = (Сессия.является_эталоном == True) | (Сессия.id_спортсмена.in_(ids))
            else:
                cond = (Сессия.является_эталоном == True)
            return cond, set(ids)
        return (Сессия.является_эталоном == True), set()
    if "Спортсмен" in roles:
        ath = db.execute(select(Спортсмен).where(
            Спортсмен.id_пользователя == user["id"])).scalar_one_or_none()
        if ath:
            return ((Сессия.является_эталоном == True) |
                    (Сессия.id_спортсмена == ath.id_спортсмена)), {ath.id_спортсмена}
        return (Сессия.является_эталоном == True), set()
    return (Сессия.id_сессии == -1), set()


@router.get("/sessions")
async def sessions_list(request: Request, athlete_id: int = 0):
    u = require_login(request)
    db = SessionLocal()
    try:
        cond, allowed_ids = _scope_filter(db, u)
        q = select(Сессия)
        if cond is not None:
            q = q.where(cond)
        if athlete_id and (allowed_ids is None or athlete_id in allowed_ids):
            q = q.where(Сессия.id_спортсмена == athlete_id)
        rows = db.execute(q.order_by(Сессия.дата_записи.desc()).limit(200)).scalars().all()

        items = []
        for s in rows:
            sp = db.execute(select(Спортсмен).where(
                Спортсмен.id_спортсмена == s.id_спортсмена)).scalar_one_or_none()
            tu = db.execute(select(Туль).where(
                Туль.id_туля == s.id_туля)).scalar_one_or_none()
            oc = db.execute(select(Оценка).where(
                Оценка.id_сессии == s.id_сессии)).scalar_one_or_none()
            items.append({
                "id": s.id_сессии,
                "sport": sp.ФИО if sp else "—",
                "tul": tu.название if tu else "—",
                "date": s.дата_записи.strftime("%Y-%m-%d %H:%M") if s.дата_записи else "—",
                "score": round(oc.итоговый_балл, 1) if (oc and oc.итоговый_балл is not None) else "—",
                "эталон": "ДА" if s.является_эталоном else "нет",
            })
        return templates.TemplateResponse("sessions.html",
                                          {"request": request, "user": u,
                                           "items": items, "athlete_id": athlete_id})
    finally:
        db.close()


@router.get("/sessions/{sid}")
async def session_detail(request: Request, sid: int, new: int = 0):
    u = require_login(request)
    db = SessionLocal()
    try:
        cond, _ = _scope_filter(db, u)
        q = select(Сессия).where(Сессия.id_сессии == sid)
        if cond is not None:
            q = q.where(cond)
        s = db.execute(q).scalar_one_or_none()
        if not s:
            raise HTTPException(status_code=403,
                                detail="Сессия не найдена или недоступна для вашей роли")
        sp = db.execute(select(Спортсмен).where(
            Спортсмен.id_спортсмена == s.id_спортсмена)).scalar_one_or_none()
        tu = db.execute(select(Туль).where(
            Туль.id_туля == s.id_туля)).scalar_one_or_none()
        oc = db.execute(select(Оценка).where(Оценка.id_сессии == sid)).scalar_one_or_none()
        errs = []; recs = []
        if oc:
            errs = db.execute(select(Найденная_ошибка).where(
                Найденная_ошибка.id_оценки == oc.id_оценки)).scalars().all()
            recs = db.execute(select(Рекомендация).where(
                Рекомендация.id_оценки == oc.id_оценки)).scalars().all()
        # map error type names
        err_rows = []
        from app.models import Тип_ошибки
        for e in errs:
            et = db.execute(select(Тип_ошибки).where(
                Тип_ошибки.id_типа_ошибки == e.id_типа_ошибки)).scalar_one_or_none()
            err_rows.append({"name": et.название if et else e.id_типа_ошибки,
                             "frame": e.номер_кадра, "dev": e.величина_отклонения,
                             "imp": e.важность})
        return templates.TemplateResponse("session_detail.html",
                                          {"request": request, "user": u,
                                           "s": s, "sport": sp, "tul": tu,
                                           "o": oc, "errs": err_rows, "recs": recs,
                                           "just_uploaded": bool(new)})
    finally:
        db.close()
