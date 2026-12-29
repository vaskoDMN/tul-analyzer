"""CRUD спортсменов и групп: поиск, фильтр, сортировка, пагинация."""
import uuid
from fastapi import APIRouter, Request, Form, HTTPException
from fastapi.responses import RedirectResponse
from fastapi.templating import Jinja2Templates
from passlib.context import CryptContext
from sqlalchemy import select, func

from app.db import SessionLocal
from app.deps import require_role
from app.models import (Спортсмен, Группа, Тренер, Пользователь,
                        Пользователь_роль, Роль)

router = APIRouter()
templates = Jinja2Templates(directory="app/templates")
pwd_context = CryptContext(schemes=["argon2"], deprecated="auto")
PAGE_SIZE = 10


def _editor(request):
    return require_role("Администратор", "Тренер")(request)


@router.get("/crud/athletes")
async def athletes_list(request: Request, q: str = "", coach_id: int = 0,
                        sort: str = "ФИО", page: int = 1):
    u = _editor(request)
    db = SessionLocal()
    try:
        stmt = select(Спортсмен)
        if q:
            stmt = stmt.where(Спортсмен.ФИО.ilike(f"%{q}%"))
        if coach_id:
            stmt = stmt.where(Спортсмен.id_тренера == coach_id)
        sort_map = {
            "ФИО": Спортсмен.ФИО,
            "пояс": Спортсмен.пояс,
            "рост": Спортсмен.рост_см,
        }
        stmt = stmt.order_by(sort_map.get(sort, Спортсмен.ФИО))
        total = db.execute(select(func.count()).select_from(stmt.subquery())).scalar() or 0
        rows = db.execute(stmt.offset((page - 1) * PAGE_SIZE).limit(PAGE_SIZE)).scalars().all()
        coaches = db.execute(select(Тренер).order_by(Тренер.ФИО)).scalars().all()
        coach_map = {c.id_тренера: c.ФИО for c in coaches}
        items = [
            {
                "id": a.id_спортсмена,
                "cells": [
                    a.id_спортсмена,
                    a.ФИО,
                    a.пояс or "—",
                    a.рост_см or "—",
                    coach_map.get(a.id_тренера, "—"),
                ],
            }
            for a in rows
        ]
        return templates.TemplateResponse(
            "crud_table.html",
            {
                "request": request, "user": u,
                "title": "Спортсмены",
                "headers": ["ID", "ФИО", "Пояс", "Рост", "Тренер"],
                "items": items,
                "q": q, "coach_id": coach_id, "sort": sort,
                "page": page, "pages": max(1, (total + PAGE_SIZE - 1) // PAGE_SIZE),
                "base_url": "/crud/athletes",
                "new_url": "/crud/athletes/new",
                "coaches": coaches,
                "coach_filter": True,
            },
        )
    finally:
        db.close()


@router.get("/crud/athletes/new")
async def athlete_new_form(request: Request):
    u = _editor(request)
    return _athlete_form(request, u, None)


@router.post("/crud/athletes/new")
async def athlete_new(
    request: Request,
    fio: str = Form(...),
    belt: str = Form(""),
    height: float = Form(0),
    coach_id: int = Form(0),
    login: str = Form(""),
):
    u = _editor(request)
    db = SessionLocal()
    try:
        username = login.strip() or f"athlete_{uuid.uuid4().hex[:8]}"
        user = Пользователь(
            логин=username,
            хеш_пароля=pwd_context.hash("changeme123"),
            email=None,
            заблокирован=False,
        )
        db.add(user)
        db.flush()
        role = db.execute(
            select(Роль).where(Роль.название_роли == "Спортсмен")
        ).scalar_one_or_none()
        if role:
            db.add(Пользователь_роль(
                id_пользователя=user.id_пользователя,
                id_роли=role.id_роли,
            ))
        db.add(Спортсмен(
            id_пользователя=user.id_пользователя,
            id_тренера=coach_id or None,
            ФИО=fio,
            пояс=belt or None,
            рост_см=height or None,
        ))
        db.commit()
        return RedirectResponse("/crud/athletes", status_code=302)
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


@router.get("/crud/athletes/{aid}/edit")
async def athlete_edit_form(request: Request, aid: int):
    u = _editor(request)
    db = SessionLocal()
    try:
        ath = db.execute(select(Спортсмен).where(Спортсмен.id_спортсмена == aid)).scalar_one_or_none()
        if not ath:
            raise HTTPException(404, "Спортсмен не найден")
        return _athlete_form(request, u, ath)
    finally:
        db.close()


@router.post("/crud/athletes/{aid}/edit")
async def athlete_edit(
    request: Request, aid: int,
    fio: str = Form(...),
    belt: str = Form(""),
    height: float = Form(0),
    coach_id: int = Form(0),
):
    _editor(request)
    db = SessionLocal()
    try:
        ath = db.execute(select(Спортсмен).where(Спортсмен.id_спортсмена == aid)).scalar_one_or_none()
        if not ath:
            raise HTTPException(404, "Спортсмен не найден")
        ath.ФИО = fio
        ath.пояс = belt or None
        ath.рост_см = height or None
        ath.id_тренера = coach_id or None
        db.commit()
        return RedirectResponse("/crud/athletes", status_code=302)
    finally:
        db.close()


@router.post("/crud/athletes/{aid}/delete")
async def athlete_delete(request: Request, aid: int):
    _editor(request)
    db = SessionLocal()
    try:
        ath = db.execute(select(Спортсмен).where(Спортсмен.id_спортсмена == aid)).scalar_one_or_none()
        if ath:
            db.delete(ath)
            db.commit()
        return RedirectResponse("/crud/athletes", status_code=302)
    finally:
        db.close()


def _athlete_form(request, u, ath):
    db = SessionLocal()
    try:
        coaches = db.execute(select(Тренер).order_by(Тренер.ФИО)).scalars().all()
    finally:
        db.close()
    fields = [
        {"name": "fio", "label": "ФИО", "type": "text", "value": ath.ФИО if ath else ""},
        {"name": "belt", "label": "Пояс", "type": "text", "value": (ath.пояс or "") if ath else ""},
        {"name": "height", "label": "Рост, см", "type": "number", "value": (ath.рост_см or 0) if ath else 0},
        {"name": "coach_id", "label": "ID тренера (0 — без тренера)", "type": "number",
         "value": (ath.id_тренера or 0) if ath else 0},
    ]
    return templates.TemplateResponse(
        "crud_form.html",
        {
            "request": request, "user": u,
            "title": "Спортсмен",
            "fields": fields,
            "action": f"/crud/athletes/{ath.id_спортсмена}/edit" if ath else "/crud/athletes/new",
        },
    )


@router.get("/crud/groups")
async def groups_list(request: Request, q: str = "", coach_id: int = 0,
                      sort: str = "название", page: int = 1):
    u = _editor(request)
    db = SessionLocal()
    try:
        stmt = select(Группа)
        if q:
            stmt = stmt.where(Группа.название.ilike(f"%{q}%"))
        if coach_id:
            stmt = stmt.where(Группа.id_тренера == coach_id)
        sort_map = {"название": Группа.название, "расписание": Группа.расписание}
        stmt = stmt.order_by(sort_map.get(sort, Группа.название))
        total = db.execute(select(func.count()).select_from(stmt.subquery())).scalar() or 0
        rows = db.execute(stmt.offset((page - 1) * PAGE_SIZE).limit(PAGE_SIZE)).scalars().all()
        coaches = db.execute(select(Тренер).order_by(Тренер.ФИО)).scalars().all()
        coach_map = {c.id_тренера: c.ФИО for c in coaches}
        items = [
            {
                "id": g.id_группы,
                "cells": [g.id_группы, g.название, g.расписание or "—", coach_map.get(g.id_тренера, "—")],
            }
            for g in rows
        ]
        return templates.TemplateResponse(
            "crud_table.html",
            {
                "request": request, "user": u,
                "title": "Группы",
                "headers": ["ID", "Название", "Расписание", "Тренер"],
                "items": items,
                "q": q, "coach_id": coach_id, "sort": sort,
                "page": page, "pages": max(1, (total + PAGE_SIZE - 1) // PAGE_SIZE),
                "base_url": "/crud/groups",
                "new_url": "/crud/groups/new",
                "coaches": coaches,
                "coach_filter": True,
            },
        )
    finally:
        db.close()


@router.get("/crud/groups/new")
async def group_new_form(request: Request):
    u = _editor(request)
    return _group_form(request, u, None)


@router.post("/crud/groups/new")
async def group_new(
    request: Request,
    name: str = Form(...),
    schedule: str = Form(""),
    coach_id: int = Form(...),
):
    _editor(request)
    db = SessionLocal()
    try:
        db.add(Группа(название=name, расписание=schedule or None, id_тренера=coach_id))
        db.commit()
        return RedirectResponse("/crud/groups", status_code=302)
    finally:
        db.close()


@router.get("/crud/groups/{gid}/edit")
async def group_edit_form(request: Request, gid: int):
    u = _editor(request)
    db = SessionLocal()
    try:
        g = db.execute(select(Группа).where(Группа.id_группы == gid)).scalar_one_or_none()
        if not g:
            raise HTTPException(404, "Группа не найдена")
        return _group_form(request, u, g)
    finally:
        db.close()


@router.post("/crud/groups/{gid}/edit")
async def group_edit(
    request: Request, gid: int,
    name: str = Form(...),
    schedule: str = Form(""),
    coach_id: int = Form(...),
):
    _editor(request)
    db = SessionLocal()
    try:
        g = db.execute(select(Группа).where(Группа.id_группы == gid)).scalar_one_or_none()
        if not g:
            raise HTTPException(404, "Группа не найдена")
        g.название = name
        g.расписание = schedule or None
        g.id_тренера = coach_id
        db.commit()
        return RedirectResponse("/crud/groups", status_code=302)
    finally:
        db.close()


@router.post("/crud/groups/{gid}/delete")
async def group_delete(request: Request, gid: int):
    _editor(request)
    db = SessionLocal()
    try:
        g = db.execute(select(Группа).where(Группа.id_группы == gid)).scalar_one_or_none()
        if g:
            db.delete(g)
            db.commit()
        return RedirectResponse("/crud/groups", status_code=302)
    finally:
        db.close()


def _group_form(request, u, g):
    fields = [
        {"name": "name", "label": "Название", "type": "text", "value": g.название if g else ""},
        {"name": "schedule", "label": "Расписание", "type": "text", "value": (g.расписание or "") if g else ""},
        {"name": "coach_id", "label": "ID тренера", "type": "number", "value": g.id_тренера if g else 1},
    ]
    return templates.TemplateResponse(
        "crud_form.html",
        {
            "request": request, "user": u,
            "title": "Группа",
            "fields": fields,
            "action": f"/crud/groups/{g.id_группы}/edit" if g else "/crud/groups/new",
        },
    )
