"""Tul Analyzer — FastAPI main."""
from fastapi import FastAPI, Request
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from fastapi.responses import RedirectResponse, HTMLResponse
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.middleware.sessions import SessionMiddleware
import traceback

from app.config import settings
from app.deps import get_user_from_session
from app.routers import (auth, admin, reports, analytics, imports,
                         backup, sessions, analyze, athletes, password, charts, crud)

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
app.include_router(analyze.router)
app.include_router(athletes.router)
app.include_router(password.router)
app.include_router(charts.router)
app.include_router(crud.router)


@app.exception_handler(StarletteHTTPException)
async def http_exception_handler(request: Request, exc: StarletteHTTPException):
    if exc.status_code in (301, 302, 303, 307, 308) and exc.headers and "Location" in exc.headers:
        return RedirectResponse(exc.headers["Location"], status_code=302)
    if exc.status_code == 403:
        u = get_user_from_session(request)
        return templates.TemplateResponse(
            "403.html", {"request": request, "user": u, "detail": exc.detail},
            status_code=403
        )
    u = get_user_from_session(request)
    return HTMLResponse(
        f"<div style='font-family:Inter,sans-serif;max-width:520px;margin:60px auto;padding:24px;"
        f"border:1px solid #e2e8f0;border-radius:16px;background:#fff;text-align:center;'>"
        f"<h2 style='margin:0 0 8px;'>Ошибка {exc.status_code}</h2>"
        f"<p style='color:#64748b;'>{exc.detail}</p>"
        f"<p><a href='/'>На главную</a></p></div>",
        status_code=exc.status_code
    )


@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception):
    print("[GLOBAL] unhandled exception on", request.url.path, flush=True)
    traceback.print_exc()
    u = get_user_from_session(request)
    try:
        return templates.TemplateResponse(
            "error.html",
            {"request": request, "user": u,
             "message": "Произошла непредвиденная ошибка. Попробуйте повторить действие."},
            status_code=500
        )
    except Exception:
        return HTMLResponse(
            "<div style='font-family:Inter,sans-serif;text-align:center;margin-top:80px;'>"
            "<h2>Что-то пошло не так</h2><p>Попробуйте обновить страницу.</p>"
            "<p><a href='/'>На главную</a></p></div>",
            status_code=500
        )


@app.get("/")
async def index(request: Request):
    u = get_user_from_session(request)
    if not u:
        return RedirectResponse("/login", status_code=302)
    return templates.TemplateResponse("index.html", {"request": request, "user": u})


@app.get("/health")
async def health():
    return {"status": "ok"}
