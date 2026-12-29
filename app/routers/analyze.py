"""Analyze router: upload video/CSV and evaluate tul safely."""
import pathlib
import traceback
import uuid
from fastapi import APIRouter, Request, UploadFile, File, Form
from fastapi.responses import RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy import select

from app.db import SessionLocal
from app.models import Сессия, Туль, Спортсмен, Тренер
from app.deps import require_login
from app.services.analysis import run_analysis

router = APIRouter()
templates = Jinja2Templates(directory="app/templates")
UPLOAD_DIR = pathlib.Path("data/uploads")
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)


def _coach_athletes(db, user):
    roles = user["roles"]
    if "Администратор" in roles:
        return db.execute(select(Спортсмен).order_by(Спортсмен.ФИО)).scalars().all()
    if "Тренер" in roles:
        coach = db.execute(select(Тренер).where(
            Тренер.id_пользователя == user["id"])).scalar_one_or_none()
        if coach:
            return db.execute(select(Спортсмен).where(
                (Спортсмен.id_тренера == coach.id_тренера) |
                (Спортсмен.id_тренера.is_(None))
            ).order_by(Спортсмен.ФИО)).scalars().all()
        return db.execute(select(Спортсмен).order_by(Спортсмен.ФИО)).scalars().all()
    if "Спортсмен" in roles:
        ath = db.execute(select(Спортсмен).where(
            Спортсмен.id_пользователя == user["id"])).scalar_one_or_none()
        return [ath] if ath else []
    return []


@router.get("/analyze")
async def analyze_page(request: Request, athlete_id: int = 0):
    u = require_login(request)
    db = SessionLocal()
    try:
        athletes = _coach_athletes(db, u)
        tuls = db.execute(select(Туль).order_by(Туль.номер_туля)).scalars().all()
        is_athlete = ("Спортсмен" in u["roles"]) and not any(
            r in u["roles"] for r in ("Администратор", "Тренер"))
        return templates.TemplateResponse("analyze.html", {
            "request": request, "user": u,
            "athletes": athletes, "tuls": tuls,
            "is_athlete": is_athlete,
            "selected_athlete": athlete_id,
            "error": None,
        })
    finally:
        db.close()


@router.post("/analyze")
def analyze_post(
    request: Request,
    tul_id: int = Form(...),
    athlete_id: int = Form(0),
    file: UploadFile = File(...),
):
    u = require_login(request)
    db = SessionLocal()
    saved_path = None
    try:
        athletes = _coach_athletes(db, u)
        allowed_ids = {a.id_спортсмена for a in athletes}
        is_athlete = ("Спортсмен" in u["roles"]) and not any(
            r in u["roles"] for r in ("Администратор", "Тренер"))

        if is_athlete:
            if not athletes:
                raise ValueError("У вашего аккаунта нет профиля спортсмена.")
            chosen_athlete = athletes[0]
        else:
            if athlete_id == 0 and len(athletes) == 1:
                chosen_athlete = athletes[0]
            else:
                chosen_athlete = next((a for a in athletes if a.id_спортсмена == athlete_id), None)
            if not chosen_athlete or chosen_athlete.id_спортсмена not in allowed_ids:
                raise ValueError("Выберите спортсмена из списка.")

        tul = db.execute(select(Туль).where(Туль.id_туля == tul_id)).scalar_one_or_none()
        if not tul:
            raise ValueError("Туль не найден.")

        original_name = file.filename or "upload.bin"
        ext = pathlib.Path(original_name).suffix.lower()
        if ext not in (".mp4", ".mov", ".avi", ".csv"):
            raise ValueError("Поддерживаются только видео (.mp4/.mov/.avi) и CSV (.csv).")

        saved_name = f"{uuid.uuid4().hex}_{pathlib.Path(original_name).name}"
        saved_path = UPLOAD_DIR / saved_name
        content = file.file.read()
        if not content:
            raise ValueError("Загруженный файл пустой.")
        saved_path.write_bytes(content)

        session = Сессия(
            id_туля=tul.id_туля,
            id_спортсмена=chosen_athlete.id_спортсмена,
            является_эталоном=False,
            путь_к_видео=str(saved_path),
            дата_записи=__import__("datetime").datetime.utcnow(),
        )
        db.add(session)
        db.flush()

        run_analysis(db, session, str(saved_path))
        return RedirectResponse(f"/sessions/{session.id_сессии}?new=1", status_code=302)

    except ValueError as ve:
        # Понятная пользовательская ошибка (без SQL)
        db.rollback()
        if saved_path and saved_path.exists():
            try: saved_path.unlink()
            except Exception: pass
        friendly = str(ve)
    except Exception as e:
        # Внутренняя ошибка — пишем полный traceback только в консоль сервера
        db.rollback()
        if saved_path and saved_path.exists():
            try: saved_path.unlink()
            except Exception: pass
        print("[analyze] INTERNAL ERROR:", flush=True)
        traceback.print_exc()
        friendly = ("Не удалось обработать файл. Проверьте, что видео в полный рост "
                    "и хорошего качества, либо загрузите CSV с углами.")
    finally:
        db.close()

    # Показываем форму с понятным сообщением (без технических деталей БД)
    db2 = SessionLocal()
    try:
        athletes = _coach_athletes(db2, u)
        tuls = db2.execute(select(Туль).order_by(Туль.номер_туля)).scalars().all()
        is_athlete = ("Спортсмен" in u["roles"]) and not any(
            r in u["roles"] for r in ("Администратор", "Тренер"))
        return templates.TemplateResponse("analyze.html", {
            "request": request, "user": u,
            "athletes": athletes, "tuls": tuls,
            "is_athlete": is_athlete,
            "selected_athlete": athlete_id,
            "error": friendly,
        })
    finally:
        db2.close()
