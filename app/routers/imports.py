"""Import CSV router: Admin only."""
from fastapi import APIRouter, Request, UploadFile, File
from fastapi.responses import RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy import select
from datetime import datetime
import csv, io
from app.db import SessionLocal
from app.models import (Журнал_импорта, Туль, Стойка, Техника,
                        Элемент_туля, Тип_движения)
from app.deps import require_role

router = APIRouter()
templates = Jinja2Templates(directory="app/templates")

STANCE_MAP = {
    "гуннун соги": "Гуннун соги", "куннун соги": "Гуннун соги",
    "ниунджа соги": "Ньюнча соги", "ньюнча соги": "Ньюнча соги",
    "наранхи чунби соги": "Наранхи чунби соги",
}
TECH_MAP = {
    "пальмок наджундэ макки": "Пальмок наджундэ макки",
    "каундэ чируги": "Каундэ чируги",
    "ан пальмок каундэ макки": "Ан пальмок каундэ макки",
}
VALID_DIRS = {"A", "B", "C", "D"}


@router.get("/imports")
async def imports_page(request: Request):
    u = require_role("Администратор")(request)
    db = SessionLocal()
    try:
        logs = db.execute(select(Журнал_импорта).order_by(
            Журнал_импорта.дата.desc()).limit(20)).scalars().all()
        return templates.TemplateResponse("imports.html",
                                          {"request": request, "user": u, "logs": logs})
    finally:
        db.close()


@router.post("/imports/chon-ji")
async def import_chonji(request: Request, file: UploadFile = File(...)):
    u = require_role("Администратор")(request)
    content = (await file.read()).decode("utf-8-sig")
    first_line = content.splitlines()[0] if content.splitlines() else ""
    delim = ";" if (first_line.count(";") > first_line.count(",")) else ","
    reader = csv.DictReader(io.StringIO(content), delimiter=delim)
    if reader.fieldnames:
        reader.fieldnames = [(h or "").strip().lower().lstrip("\ufeff") for h in reader.fieldnames]

    db = SessionLocal()
    errors = []
    accepted = 0
    total = 0
    try:
        tul = db.execute(select(Туль).where(Туль.номер_туля == 1)).scalar_one_or_none()
        if not tul:
            tul = Туль(название="Чон-Джи", номер_туля=1, требуемый_пояс="10 гып")
            db.add(tul); db.flush()
        mt_normal = db.execute(select(Тип_движения).where(
            Тип_движения.название == "Normal")).scalar_one_or_none()
        if not mt_normal:
            mt_normal = Тип_движения(название="Normal"); db.add(mt_normal); db.flush()

        for row in reader:
            total += 1
            mv_raw = (row.get("movement") or "").strip()
            if not mv_raw.isdigit():
                errors.append(f"строка {total}: невалидный movement={mv_raw!r}")
                continue
            mv = int(mv_raw)
            stance_raw = (row.get("stance") or "").strip()
            tech_raw = (row.get("technique") or "").strip()
            direction = (row.get("direction") or "").strip()

            stance = None; tech = None
            if stance_raw and stance_raw != "-":
                canon = STANCE_MAP.get(stance_raw.lower(), stance_raw)
                stance = db.execute(select(Стойка).where(Стойка.название == canon)).scalar_one_or_none()
                if not stance:
                    stance = Стойка(название=canon); db.add(stance); db.flush()
            if tech_raw and tech_raw != "-":
                canon = TECH_MAP.get(tech_raw.lower(), tech_raw)
                tech = db.execute(select(Техника).where(Техника.название == canon)).scalar_one_or_none()
                if not tech:
                    tech = Техника(название=canon); db.add(tech); db.flush()
            if direction and direction.upper() not in VALID_DIRS:
                errors.append(f"строка {total} (movement={mv}): недопустимое направление {direction!r}")
                continue

            existing = db.execute(select(Элемент_туля).where(
                Элемент_туля.id_туля == tul.id_туля,
                Элемент_туля.номер_элемента == mv
            )).scalar_one_or_none()
            if existing:
                errors.append(f"строка {total} (movement={mv}): дубликат")
                continue

            el = Элемент_туля(
                id_туля=tul.id_туля,
                id_стойки=stance.id_стойки if stance else None,
                id_техники=tech.id_техники if tech else None,
                id_типа_движения=mt_normal.id_типа,
                номер_элемента=mv,
                направление=direction or None,
                конечность=(row.get("limb") or "").strip() or None,
                full_text=(row.get("full_text") or "").strip() or None,
                page=int(row["page"]) if (row.get("page") or "").isdigit() else None,
            )
            db.add(el); accepted += 1

        db.add(Журнал_импорта(
            имя_файла=file.filename or "upload.csv",
            id_пользователя=u["id"],
            дата=datetime.utcnow(),
            всего_строк=total, принято=accepted, отклонено=len(errors),
            протокол="\n".join(errors) if errors else "Все строки приняты",
        ))
        db.commit()
    except Exception as e:
        db.rollback()
        errors.append(f"Ошибка транзакции: {e}")
    finally:
        db.close()
    return RedirectResponse("/imports", status_code=302)
