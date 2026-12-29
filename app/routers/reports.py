"""Reports: all roles, scoped by role, 5 parameterized queries + CSV/XLSX."""
from fastapi import APIRouter, Request
from fastapi.responses import StreamingResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy import text, select
from datetime import datetime
import io, csv
from app.db import SessionLocal
from app.models import Тренер, Спортсмен
from app.deps import require_login

router = APIRouter()
templates = Jinja2Templates(directory="app/templates")


def _scope_ids(db, user):
    roles = user["roles"]
    if "Администратор" in roles:
        return None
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


def _rows(db, sql, params):
    return [dict(r) for r in db.execute(text(sql), params).mappings().all()]


def _csv_response(rows, headers, filename, meta=None):
    m = meta or _LAST_META
    buf = io.StringIO()
    w = csv.writer(buf, delimiter=";", quoting=csv.QUOTE_MINIMAL)
    w.writerow([f"Отчёт: {m.get('report', '')}"])
    w.writerow([f"Пользователь: {m.get('operator_login', '')}"])
    w.writerow([f"Параметры: {m.get('params', '')}"])
    w.writerow([f"Дата: {m.get('date', '')}"])
    w.writerow([])
    w.writerow(headers)
    for row in rows:
        w.writerow([row.get(h, "") for h in headers])
    content = "\ufeff" + buf.getvalue()
    return StreamingResponse(
        iter([content.encode("utf-8")]),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )



def _xlsx_response(rows, headers, filename, meta=None):
    from openpyxl import Workbook
    m = meta or _LAST_META
    wb = Workbook()
    ws = wb.active
    ws.title = "Данные"
    ws.append(headers)
    for row in rows:
        ws.append([row.get(h, "") for h in headers])
    ws2 = wb.create_sheet("Метаданные")
    ws2.append(["Поле", "Значение"])
    ws2.append(["Отчёт", m.get("report", "")])
    ws2.append(["Пользователь", m.get("operator_login", "")])
    ws2.append(["Параметры", str(m.get("params", ""))])
    ws2.append(["Дата формирования", m.get("date", "")])
    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return StreamingResponse(
        buf,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )



_LAST_META = {}


def _meta(rows, headers, user, report, params):
    global _LAST_META
    _LAST_META = {
        "rows": rows,
        "headers": headers,
        "operator_login": user["логин"],
        "report": report,
        "params": params,
        "date": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    }
    return _LAST_META




@router.get("/reports")
async def reports_index(request: Request):
    u = require_login(request)
    return templates.TemplateResponse("reports.html", {"request": request, "user": u})


@router.get("/reports/r1")
async def r1(request: Request, athlete_id: int = 0,
             date_from: str = "2020-01-01", date_to: str = "2099-12-31",
             fmt: str = "html"):
    u = require_login(request)
    db = SessionLocal()
    try:
        ids = _scope_ids(db, u)
        if ids is not None:
            if not ids:
                rows = []
                return _render_r1(request, u, rows, {"aid": athlete_id, "df": date_from, "dt": date_to}, fmt)
            if athlete_id and athlete_id not in ids:
                athlete_id = 0
            if athlete_id == 0 and len(ids) == 1:
                athlete_id = ids[0]
        params = {"aid": athlete_id, "df": date_from, "dt": date_to}
        scope_sql = ""
        if ids is not None:
            scope_sql = f" AND сп.id_спортсмена IN ({','.join(str(int(i)) for i in ids)})"
        sql = f"""
        SELECT TO_CHAR(DATE_TRUNC('month', с.дата_записи), 'YYYY-MM') AS месяц,
               COUNT(*) AS сессий,
               ROUND(AVG(о.итоговый_балл)::numeric, 2) AS средний_балл
        FROM сессия с
        JOIN оценка о ON о.id_сессии = с.id_сессии
        JOIN спортсмен сп ON сп.id_спортсмена = с.id_спортсмена
        JOIN туль т ON т.id_туля = с.id_туля
        WHERE с.является_эталоном = FALSE
          AND (:aid = 0 OR сп.id_спортсмена = :aid)
          AND с.дата_записи::date BETWEEN CAST(:df AS date) AND CAST(:dt AS date)
          {scope_sql}
        GROUP BY DATE_TRUNC('month', с.дата_записи)
        HAVING COUNT(*) >= 1
        ORDER BY 1
        """
        rows = _rows(db, sql, params)
        return _render_r1(request, u, rows, params, fmt)
    finally:
        db.close()


def _render_r1(request, u, rows, params, fmt):
    headers = ["месяц", "сессий", "средний_балл"]
    meta = _meta(rows, headers, u, "Динамика среднего балла спортсмена по месяцам", params)
    if fmt == "csv": return _csv_response(rows, headers, "report1.csv")
    if fmt == "xlsx": return _xlsx_response(rows, headers, "report1.xlsx")
    return templates.TemplateResponse("report_view.html", {"request": request, "user": u, **meta})


@router.get("/reports/r2")
async def r2(request: Request, group_id: int = 0,
             date_from: str = "2020-01-01", date_to: str = "2099-12-31",
             fmt: str = "html"):
    u = require_login(request)
    db = SessionLocal()
    try:
        ids = _scope_ids(db, u)
        params = {"gid": group_id, "df": date_from, "dt": date_to}
        scope_sql = ""
        if ids is not None:
            if not ids:
                return _render_r2(request, u, [], params, fmt)
            scope_sql = f" AND сп.id_спортсмена IN ({','.join(str(int(i)) for i in ids)})"
        sql = f"""
        SELECT то.название AS тип_ошибки,
               COUNT(*) AS всего,
               ROUND(AVG(но.величина_отклонения)::numeric, 2) AS среднее_отклонение
        FROM найденная_ошибка но
        JOIN тип_ошибки то ON то.id_типа_ошибки = но.id_типа_ошибки
        JOIN оценка о ON о.id_оценки = но.id_оценки
        JOIN сессия с ON с.id_сессии = о.id_сессии
        JOIN спортсмен сп ON сп.id_спортсмена = с.id_спортсмена
        LEFT JOIN спортсмен_в_группе сг ON сг.id_спортсмена = сп.id_спортсмена
        LEFT JOIN группа г ON г.id_группы = сг.id_группы
        WHERE (:gid = 0 OR г.id_группы = :gid)
          AND с.дата_записи::date BETWEEN CAST(:df AS date) AND CAST(:dt AS date)
          {scope_sql}
        GROUP BY то.название
        ORDER BY всего DESC
        """
        rows = _rows(db, sql, params)
        return _render_r2(request, u, rows, params, fmt)
    finally:
        db.close()


def _render_r2(request, u, rows, params, fmt):
    headers = ["тип_ошибки", "всего", "среднее_отклонение"]
    meta = _meta(rows, headers, u, "Топ частых ошибок в группе за период", params)
    if fmt == "csv": return _csv_response(rows, headers, "report2.csv")
    if fmt == "xlsx": return _xlsx_response(rows, headers, "report2.xlsx")
    return templates.TemplateResponse("report_view.html", {"request": request, "user": u, **meta})


@router.get("/reports/r3")
async def r3(request: Request, group_id: int = 0,
             date_from: str = "2020-01-01", date_to: str = "2099-12-31",
             fmt: str = "html"):
    u = require_login(request)
    db = SessionLocal()
    try:
        ids = _scope_ids(db, u)
        params = {"gid": group_id, "df": date_from, "dt": date_to}
        scope_sql = ""
        if ids is not None:
            if not ids:
                return _render_r3(request, u, [], params, fmt)
            scope_sql = f" AND с.id_спортсмена IN ({','.join(str(int(i)) for i in ids)})"
        sql = f"""
        SELECT т.название AS туль,
               COUNT(*) AS сессий,
               ROUND(AVG(о.итоговый_балл)::numeric, 2) AS средний_балл,
               ROUND(MIN(о.итоговый_балл)::numeric, 2) AS мин_балл,
               ROUND(MAX(о.итоговый_балл)::numeric, 2) AS макс_балл
        FROM оценка о
        JOIN сессия с ON с.id_сессии = о.id_сессии
        JOIN туль т ON т.id_туля = с.id_туля
        LEFT JOIN спортсмен_в_группе сг ON сг.id_спортсмена = с.id_спортсмена
        WHERE (:gid = 0 OR сг.id_группы = :gid)
          AND с.дата_записи::date BETWEEN CAST(:df AS date) AND CAST(:dt AS date)
          {scope_sql}
        GROUP BY т.название
        HAVING AVG(о.итоговый_балл) > 0
        ORDER BY средний_балл DESC
        """
        rows = _rows(db, sql, params)
        return _render_r3(request, u, rows, params, fmt)
    finally:
        db.close()


def _render_r3(request, u, rows, params, fmt):
    headers = ["туль", "сессий", "средний_балл", "мин_балл", "макс_балл"]
    meta = _meta(rows, headers, u, "Средний балл по тулю в группе", params)
    if fmt == "csv": return _csv_response(rows, headers, "report3.csv")
    if fmt == "xlsx": return _xlsx_response(rows, headers, "report3.xlsx")
    return templates.TemplateResponse("report_view.html", {"request": request, "user": u, **meta})


@router.get("/reports/r4")
async def r4(request: Request, min_score: float = 50,
             date_from: str = "2020-01-01", date_to: str = "2099-12-31",
             fmt: str = "html"):
    u = require_login(request)
    db = SessionLocal()
    try:
        ids = _scope_ids(db, u)
        params = {"min": min_score, "df": date_from, "dt": date_to}
        scope_sql = ""
        if ids is not None:
            if not ids:
                return _render_r4(request, u, [], params, fmt)
            scope_sql = f" AND сп.id_спортсмена IN ({','.join(str(int(i)) for i in ids)})"
        sql = f"""
        SELECT сп.ФИО AS спортсмен, т.название AS туль,
               с.дата_записи AS дата, о.итоговый_балл AS балл,
               COUNT(но.id_ошибки) AS ошибок
        FROM сессия с
        JOIN оценка о ON о.id_сессии = с.id_сессии
        JOIN спортсмен сп ON сп.id_спортсмена = с.id_спортсмена
        JOIN туль т ON т.id_туля = с.id_туля
        LEFT JOIN найденная_ошибка но ON но.id_оценки = о.id_оценки
        WHERE о.итоговый_балл < :min
          AND с.дата_записи::date BETWEEN CAST(:df AS date) AND CAST(:dt AS date)
          {scope_sql}
        GROUP BY сп.ФИО, т.название, с.дата_записи, о.итоговый_балл
        ORDER BY о.итоговый_балл ASC
        """
        rows = _rows(db, sql, params)
        return _render_r4(request, u, rows, params, fmt)
    finally:
        db.close()


def _render_r4(request, u, rows, params, fmt):
    headers = ["спортсмен", "туль", "дата", "балл", "ошибок"]
    meta = _meta(rows, headers, u, "Сессии с низким баллом", params)
    if fmt == "csv": return _csv_response(rows, headers, "report4.csv")
    if fmt == "xlsx": return _xlsx_response(rows, headers, "report4.xlsx")
    return templates.TemplateResponse("report_view.html", {"request": request, "user": u, **meta})


@router.get("/reports/r5")
async def r5(request: Request, tul_id: int = 0, fmt: str = "html"):
    u = require_login(request)
    db = SessionLocal()
    try:
        params = {"tid": tul_id}
        sql = """
        SELECT т.название AS туль, э.номер_элемента AS "№",
               ст.название AS стойка, те.название AS техника,
               э.конечность, э.направление
        FROM элемент_туля э
        JOIN туль т ON т.id_туля = э.id_туля
        LEFT JOIN стойка ст ON ст.id_стойки = э.id_стойки
        LEFT JOIN техника те ON те.id_техники = э.id_техники
        WHERE (:tid = 0 OR т.id_туля = :tid)
        ORDER BY т.номер_туля, э.номер_элемента
        """
        rows = _rows(db, sql, params)
        headers = ["туль", "№", "стойка", "техника", "конечность", "направление"]
        meta = _meta(rows, headers, u, "Использование техник и стоек по элементам туля", params)
        if fmt == "csv": return _csv_response(rows, headers, "report5.csv")
        if fmt == "xlsx": return _xlsx_response(rows, headers, "report5.xlsx")
        return templates.TemplateResponse("report_view.html", {"request": request, "user": u, **meta})
    finally:
        db.close()
