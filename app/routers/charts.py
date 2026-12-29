"""Диаграммы + рекурсивный запрос + обновление материализованного представления."""
from fastapi import APIRouter, Request
from fastapi.responses import RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy import text, select

from app.db import SessionLocal
from app.deps import require_login, require_role
from app.models import Тренер, Спортсмен

router = APIRouter()
templates = Jinja2Templates(directory="app/templates")


def _scope_ids(db, user):
    roles = user["roles"]
    if "Администратор" in roles:
        return None
    if "Тренер" in roles:
        coach = db.execute(
            select(Тренер).where(Тренер.id_пользователя == user["id"])
        ).scalar_one_or_none()
        if coach:
            return [
                r[0]
                for r in db.execute(
                    select(Спортсмен.id_спортсмена).where(
                        (Спортсмен.id_тренера == coach.id_тренера)
                        | (Спортсмен.id_тренера.is_(None))
                    )
                ).fetchall()
            ]
        return []
    if "Спортсмен" in roles:
        ath = db.execute(
            select(Спортсмен).where(Спортсмен.id_пользователя == user["id"])
        ).scalar_one_or_none()
        return [ath.id_спортсмена] if ath else []
    return []


@router.get("/charts")
async def charts_page(request: Request):
    u = require_login(request)
    db = SessionLocal()
    try:
        ids = _scope_ids(db, u)
        if ids is None:
            scope = ""
        elif not ids:
            scope = " AND FALSE"
        else:
            scope = " AND с.id_спортсмена IN (" + ",".join(str(int(i)) for i in ids) + ")"

        monthly = db.execute(
            text(
                f"""
                WITH RECURSIVE months AS (
                    SELECT DATE_TRUNC('month',
                        COALESCE((SELECT MIN(с.дата_записи) FROM сессия с
                                  WHERE с.является_эталоном = FALSE), now()))::date AS m
                    UNION ALL
                    SELECT (m + interval '1 month')::date
                    FROM months
                    WHERE m < DATE_TRUNC('month', now())::date
                )
                SELECT TO_CHAR(months.m, 'YYYY-MM') AS month,
                       COALESCE(ROUND(AVG(о.итоговый_балл)::numeric, 1), 0) AS avg_score
                FROM months
                LEFT JOIN сессия с
                    ON DATE_TRUNC('month', с.дата_записи)::date = months.m
                    AND с.является_эталоном = FALSE {scope}
                LEFT JOIN оценка о ON о.id_сессии = с.id_сессии
                GROUP BY months.m
                ORDER BY months.m
                """
            )
        ).mappings().all()

        errors = db.execute(
            text(
                f"""
                SELECT то.название AS name, COUNT(*) AS cnt
                FROM найденная_ошибка но
                JOIN тип_ошибки то ON то.id_типа_ошибки = но.id_типа_ошибки
                JOIN оценка о ON о.id_оценки = но.id_оценки
                JOIN сессия с ON с.id_сессии = о.id_сессии
                WHERE с.является_эталоном = FALSE {scope}
                GROUP BY то.название
                ORDER BY cnt DESC
                LIMIT 8
                """
            )
        ).mappings().all()

        return templates.TemplateResponse(
            "charts.html",
            {
                "request": request,
                "user": u,
                "month_labels": [r["month"] for r in monthly],
                "month_values": [float(r["avg_score"] or 0) for r in monthly],
                "error_labels": [r["name"] for r in errors],
                "error_values": [int(r["cnt"]) for r in errors],
            },
        )
    finally:
        db.close()


@router.post("/admin/refresh_matview")
async def refresh_matview(request: Request):
    require_role("Администратор")(request)
    db = SessionLocal()
    try:
        try:
            db.execute(text("REFRESH MATERIALIZED VIEW CONCURRENTLY mv_athlete_progress"))
            db.commit()
        except Exception:
            db.rollback()
            db.execute(text("REFRESH MATERIALIZED VIEW mv_athlete_progress"))
            db.commit()
    finally:
        db.close()
    return RedirectResponse("/charts", status_code=302)
