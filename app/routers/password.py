"""Смена пароля пользователем."""
from fastapi import APIRouter, Request, Form
from fastapi.responses import RedirectResponse
from fastapi.templating import Jinja2Templates
from passlib.context import CryptContext
from sqlalchemy import select

from app.db import SessionLocal
from app.deps import require_login
from app.models import Пользователь

router = APIRouter()
templates = Jinja2Templates(directory="app/templates")
pwd_context = CryptContext(schemes=["argon2"], deprecated="auto")


@router.get("/change_password")
async def change_password_page(request: Request):
    u = require_login(request)
    return templates.TemplateResponse(
        "change_password.html",
        {"request": request, "user": u, "error": None},
    )


@router.post("/change_password")
async def change_password_post(
    request: Request,
    old_password: str = Form(...),
    new_password: str = Form(...),
    new_password2: str = Form(...),
):
    u = require_login(request)
    db = SessionLocal()
    error = None
    try:
        user = db.execute(
            select(Пользователь).where(Пользователь.id_пользователя == u["id"])
        ).scalar_one_or_none()
        if not user:
            error = "Пользователь не найден."
        elif new_password != new_password2:
            error = "Новый пароль и подтверждение не совпадают."
        elif len(new_password) < 6:
            error = "Новый пароль должен содержать не менее 6 символов."
        elif not pwd_context.verify(old_password, user.хеш_пароля):
            error = "Текущий пароль указан неверно."
        else:
            user.хеш_пароля = pwd_context.hash(new_password)
            db.commit()
            return RedirectResponse("/?pwd=ok", status_code=302)
    finally:
        db.close()
    return templates.TemplateResponse(
        "change_password.html",
        {"request": request, "user": u, "error": error},
    )
