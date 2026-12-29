import pathlib, sys, traceback

root = pathlib.Path.cwd()

REPORTS_PY = r'''"""Reports: 5 parameterized queries + CSV/XLSX (fixed)."""
from fastapi import APIRouter, Request
from fastapi.responses import StreamingResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy import text
from datetime import datetime
import io, csv
from app.db import SessionLocal
from app.deps import require_login

router = APIRouter()
templates = Jinja2Templates(directory="app/templates")


def _rows(db, sql, params):
    return [dict(r) for r in db.execute(text(sql), params).mappings().all()]


def _csv_response(rows, headers, filename):
    buf = io.StringIO()
    w = csv.writer(buf, delimiter=";", quoting=csv.QUOTE_MINIMAL)
    w.writerow(headers)
    for row in rows:
        w.writerow([row.get(h, "") for h in headers])
    content = "\ufeff" + buf.getvalue()
    return StreamingResponse(
        iter([content.encode("utf-8")]),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'}
    )


def _xlsx_response(rows, headers, filename):
    from openpyxl import Workbook
    wb = Workbook()
    ws = wb.active
    ws.append(headers)
    for row in rows:
        ws.append([row.get(h, "") for h in headers])
    buf = io.BytesIO()
    wb.save(buf); buf.seek(0)
    return StreamingResponse(
        buf,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'}
    )


def _meta(rows, headers, user, report, params):
    return {
        "rows": rows,
        "headers": headers,
        "operator_login": user["логин"],
        "report": report,
        "params": params,
        "date": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    }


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
        params = {"aid": athlete_id, "df": date_from, "dt": date_to}
        sql = """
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
        GROUP BY DATE_TRUNC('month', с.дата_записи)
        HAVING COUNT(*) >= 1
        ORDER BY 1
        """
        rows = _rows(db, sql, params)
        headers = ["месяц", "сессий", "средний_балл"]
        meta = _meta(rows, headers, u, "Динамика среднего балла спортсмена по месяцам", params)
        if fmt == "csv": return _csv_response(rows, headers, "report1.csv")
        if fmt == "xlsx": return _xlsx_response(rows, headers, "report1.xlsx")
        return templates.TemplateResponse("report_view.html", {"request": request, "user": u, **meta})
    finally:
        db.close()


@router.get("/reports/r2")
async def r2(request: Request, group_id: int = 0,
             date_from: str = "2020-01-01", date_to: str = "2099-12-31",
             fmt: str = "html"):
    u = require_login(request)
    db = SessionLocal()
    try:
        params = {"gid": group_id, "df": date_from, "dt": date_to}
        sql = """
        SELECT то.название AS тип_ошибки,
               COUNT(*) AS всего,
               ROUND(AVG(но.величина_отклонения)::numeric, 2) AS среднее_отклонение
        FROM найденная_ошибка но
        JOIN тип_ошибки то ON то.id_типа_ошибки = но.id_типа_ошибки
        JOIN оценка о ON о.id_оценки = но.id_оценки
        JOIN сессия с ON с.id_сессии = о.id_сессии
        JOIN спортсмен сп ON сп.id_спортсмена = с.id_спортсмена
        JOIN спортсмен_в_группе сг ON сг.id_спортсмена = сп.id_спортсмена
        JOIN группа г ON г.id_группы = сг.id_группы
        WHERE (:gid = 0 OR г.id_группы = :gid)
          AND с.дата_записи::date BETWEEN CAST(:df AS date) AND CAST(:dt AS date)
        GROUP BY то.название
        ORDER BY всего DESC
        """
        rows = _rows(db, sql, params)
        headers = ["тип_ошибки", "всего", "среднее_отклонение"]
        meta = _meta(rows, headers, u, "Топ частых ошибок в группе за период", params)
        if fmt == "csv": return _csv_response(rows, headers, "report2.csv")
        if fmt == "xlsx": return _xlsx_response(rows, headers, "report2.xlsx")
        return templates.TemplateResponse("report_view.html", {"request": request, "user": u, **meta})
    finally:
        db.close()


@router.get("/reports/r3")
async def r3(request: Request, group_id: int = 0,
             date_from: str = "2020-01-01", date_to: str = "2099-12-31",
             fmt: str = "html"):
    u = require_login(request)
    db = SessionLocal()
    try:
        params = {"gid": group_id, "df": date_from, "dt": date_to}
        sql = """
        SELECT т.название AS туль,
               COUNT(*) AS сессий,
               ROUND(AVG(о.итоговый_балл)::numeric, 2) AS средний_балл,
               ROUND(MIN(о.итоговый_балл)::numeric, 2) AS мин_балл,
               ROUND(MAX(о.итоговый_балл)::numeric, 2) AS макс_балл
        FROM оценка о
        JOIN сессия с ON с.id_сессии = о.id_сессии
        JOIN туль т ON т.id_туля = с.id_туля
        JOIN спортсмен_в_группе сг ON сг.id_спортсмена = с.id_спортсмена
        WHERE (:gid = 0 OR сг.id_группы = :gid)
          AND с.дата_записи::date BETWEEN CAST(:df AS date) AND CAST(:dt AS date)
        GROUP BY т.название
        HAVING AVG(о.итоговый_балл) > 0
        ORDER BY средний_балл DESC
        """
        rows = _rows(db, sql, params)
        headers = ["туль", "сессий", "средний_балл", "мин_балл", "макс_балл"]
        meta = _meta(rows, headers, u, "Средний балл по тулю в группе", params)
        if fmt == "csv": return _csv_response(rows, headers, "report3.csv")
        if fmt == "xlsx": return _xlsx_response(rows, headers, "report3.xlsx")
        return templates.TemplateResponse("report_view.html", {"request": request, "user": u, **meta})
    finally:
        db.close()


@router.get("/reports/r4")
async def r4(request: Request, min_score: float = 50,
             date_from: str = "2020-01-01", date_to: str = "2099-12-31",
             fmt: str = "html"):
    u = require_login(request)
    db = SessionLocal()
    try:
        params = {"min": min_score, "df": date_from, "dt": date_to}
        sql = """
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
        GROUP BY сп.ФИО, т.название, с.дата_записи, о.итоговый_балл
        ORDER BY о.итоговый_балл ASC
        """
        rows = _rows(db, sql, params)
        headers = ["спортсмен", "туль", "дата", "балл", "ошибок"]
        meta = _meta(rows, headers, u, "Сессии с низким баллом", params)
        if fmt == "csv": return _csv_response(rows, headers, "report4.csv")
        if fmt == "xlsx": return _xlsx_response(rows, headers, "report4.xlsx")
        return templates.TemplateResponse("report_view.html", {"request": request, "user": u, **meta})
    finally:
        db.close()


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
'''

REPORT_VIEW_HTML = r'''{% extends "base.html" %}
{% block content %}
<h1>{{ report }}</h1>
<p><strong>Пользователь:</strong> {{ operator_login }} | <strong>Дата:</strong> {{ date }}</p>
<p><strong>Параметры:</strong> {{ params }}</p>
<p>
  <a class="btn btn-sm btn-outline-primary" href="?fmt=csv">Скачать CSV</a>
  <a class="btn btn-sm btn-outline-primary" href="?fmt=xlsx">Скачать XLSX</a>
</p>
<table class="table table-striped table-sm">
  <thead><tr>{% for h in headers %}<th>{{ h }}</th>{% endfor %}</tr></thead>
  <tbody>{% for r in rows %}<tr>{% for h in headers %}<td>{{ r[h] }}</td>{% endfor %}</tr>{% endfor %}</tbody>
</table>
<p>Всего строк: {{ rows|length }}</p>
{% endblock %}'''

(root / "app" / "routers" / "reports.py").write_text(REPORTS_PY, encoding="utf-8")
(root / "app" / "templates" / "report_view.html").write_text(REPORT_VIEW_HTML, encoding="utf-8")
print("FILES WRITTEN")

# --- full stack self-test ---
sys.path.insert(0, str(root))
try:
    from fastapi.testclient import TestClient
    from app.main import app
    client = TestClient(app)
    r = client.post("/login", data={"login": "admin", "password": "admin123"}, follow_redirects=False)
    print("login:", r.status_code)
    paths = [
        "/reports/r1", "/reports/r1?fmt=csv", "/reports/r1?fmt=xlsx",
        "/reports/r2", "/reports/r2?fmt=csv",
        "/reports/r3", "/reports/r3?fmt=xlsx",
        "/reports/r4?min_score=85",
        "/reports/r5", "/reports/r5?fmt=csv",
    ]
    ok = True
    for p in paths:
        try:
            resp = client.get(p)
            print(f"  {p}: {resp.status_code}")
            if resp.status_code >= 400:
                ok = False
        except Exception:
            print(f"  {p}: EXCEPTION")
            traceback.print_exc()
            ok = False
    print("ALL OK" if ok else "SOME FAILED")
except Exception:
    traceback.print_exc()
