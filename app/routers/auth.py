"""Auth router: login, logout, register (Coach/Athlete), change password."""
from fastapi import APIRouter, Request, Form
from fastapi.responses import RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy import select
from app.db import SessionLocal
from app.models import (Пользователь, Роль, Пользователь_роль,
                        Тренер, Спортсмен)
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
        u = db.execute(select(Пользователь).where(Пользователь.логин == login.strip())).scalar_one_or_none()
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


@router.get("/register")
async def register_page(request: Request):
    if get_user_from_session(request):
        return RedirectResponse("/", status_code=302)
    return templates.TemplateResponse("register.html", {"request": request, "error": None})


@router.post("/register")
async def register_post(
    request: Request,
    login: str = Form(...),
    email: str = Form(""),
    password: str = Form(...),
    password2: str = Form(...),
    full_name: str = Form(""),
    role: str = Form(...),
    qualification: str = Form(""),
    belt: str = Form(""),
    height_cm: str = Form(""),
):
    error = None
    login = login.strip()
    email = email.strip()
    full_name = full_name.strip()

    if len(login) < 3:
        error = "Логин должен содержать минимум 3 символа"
    elif len(password) < 6:
        error = "Пароль должен содержать минимум 6 символов"
    elif password != password2:
        error = "Пароли не совпадают"
    elif role not in ("Тренер", "Спортсмен"):
        error = "Недопустимая роль (доступны: Тренер, Спортсмен)"

    db = SessionLocal()
    try:
        if not error:
            exists = db.execute(select(Пользователь).where(Пользователь.логин == login)).scalar_one_or_none()
            if exists:
                error = f"Логин «{login}» уже занят"
        if not error:
            role_obj = db.execute(select(Роль).where(Роль.название_роли == role)).scalar_one_or_none()
            if not role_obj:
                role_obj = Роль(название_роли=role, описание=f"Роль {role}")
                db.add(role_obj); db.flush()

            user = Пользователь(
                логин=login,
                хеш_пароля=hash_password(password),
                email=email or None,
                заблокирован=False,
            )
            db.add(user); db.flush()

            db.add(Пользователь_роль(id_пользователя=user.id_пользователя,
                                    id_роли=role_obj.id_роли))

            fio = full_name or login
            if role == "Тренер":
                db.add(Тренер(id_пользователя=user.id_пользователя,
                              ФИО=fio,
                              квалификация=qualification.strip() or None))
            else:
                height_val = None
                if height_cm.strip():
                    try:
                        height_val = float(height_cm.replace(",", "."))
                    except ValueError:
                        height_val = None
                db.add(Спортсмен(id_пользователя=user.id_пользователя,
                                 ФИО=fio,
                                 пояс=belt.strip() or None,
                                 рост_см=height_val))

            db.commit()
            request.session["user_id"] = user.id_пользователя
            return RedirectResponse("/", status_code=302)
        db.rollback()
    except Exception as e:
        db.rollback()
        error = f"Ошибка регистрации: {e}"
    finally:
        db.close()

    return templates.TemplateResponse("register.html", {
        "request": request, "error": error,
        "form": {"login": login, "email": email, "full_name": full_name,
                 "role": role, "qualification": qualification,
                 "belt": belt, "height_cm": height_cm}
    })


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
