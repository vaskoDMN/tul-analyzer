import re, pathlib, sys

root = pathlib.Path.cwd()
changed = []

def fix_round(text):
    def repl(m):
        expr, digits = m.group(1), m.group(2)
        if "::numeric" in expr:
            return f"ROUND({expr}, {digits})"
        return f"ROUND(({expr})::numeric, {digits})"
    return re.sub(r"ROUND\(([^,]+),\s*(\d+)\)", repl, text)

for rel in ["app/routers/reports.py", "app/routers/analytics.py"]:
    p = root / rel
    t = p.read_text(encoding="utf-8-sig")
    t2 = fix_round(t)
    if rel == "app/routers/reports.py":
        t2 = t2.replace('"user": user["логин"]', '"user_login": user["логин"]')
    if t2 != t:
        p.write_text(t2, encoding="utf-8")
        changed.append(rel)

tp = root / "app/templates/report_view.html"
tt = tp.read_text(encoding="utf-8-sig")
tt2 = tt.replace("{{ user }}", "{{ user.логин }}").replace("{{ user_login }}", "{{ user.логин }}")
if tt2 != tt:
    tp.write_text(tt2, encoding="utf-8")
    changed.append("app/templates/report_view.html")

print("CHANGED:", changed)

# --- self-test all 5 report SQLs ---
sys.path.insert(0, str(root))
from app.db import SessionLocal
from sqlalchemy import text

db = SessionLocal()
queries = {
 "r1": """SELECT DATE_TRUNC('month', с.дата_записи) AS месяц, COUNT(*) AS сессий, ROUND(AVG(о.итоговый_балл)::numeric, 2) AS средний_балл FROM сессия с JOIN оценка о ON о.id_сессии = с.id_сессии JOIN спортсмен сп ON сп.id_спортсмена = с.id_спортсмена JOIN туль т ON т.id_туля = с.id_туля WHERE с.является_эталоном = FALSE AND (0 = 0 OR сп.id_спортсмена = 0) AND с.дата_записи::date BETWEEN '2020-01-01' AND '2099-12-31' GROUP BY DATE_TRUNC('month', с.дата_записи) HAVING COUNT(*) >= 1 ORDER BY 1""",
 "r2": """SELECT то.название AS тип_ошибки, COUNT(*) AS всего, ROUND(AVG(но.величина_отклонения)::numeric, 2) AS среднее_отклонение FROM найденная_ошибка но JOIN тип_ошибки то ON то.id_типа_ошибки = но.id_типа_ошибки JOIN оценка о ON о.id_оценки = но.id_оценки JOIN сессия с ON с.id_сессии = о.id_сессии JOIN спортсмен сп ON сп.id_спортсмена = с.id_спортсмена JOIN спортсмен_в_группе сг ON сг.id_спортсмена = сп.id_спортсмена JOIN группа г ON г.id_группы = сг.id_группы WHERE (0 = 0 OR г.id_группы = 0) AND с.дата_записи::date BETWEEN '2020-01-01' AND '2099-12-31' GROUP BY то.название ORDER BY всего DESC""",
 "r3": """SELECT т.название AS туль, COUNT(*) AS сессий, ROUND(AVG(о.итоговый_балл)::numeric, 2) AS средний_балл, ROUND(MIN(о.итоговый_балл)::numeric, 2) AS мин_балл, ROUND(MAX(о.итоговый_балл)::numeric, 2) AS макс_балл FROM оценка о JOIN сессия с ON с.id_сессии = о.id_сессии JOIN туль т ON т.id_туля = с.id_туля JOIN спортсмен_в_группе сг ON сг.id_спортсмена = с.id_спортсмена WHERE (0 = 0 OR сг.id_группы = 0) AND с.дата_записи::date BETWEEN '2020-01-01' AND '2099-12-31' GROUP BY т.название HAVING AVG(о.итоговый_балл) > 0 ORDER BY средний_балл DESC""",
 "r4": """SELECT сп.ФИО AS спортсмен, т.название AS туль, с.дата_записи AS дата, о.итоговый_балл AS балл, COUNT(но.id_ошибки) AS ошибок FROM сессия с JOIN оценка о ON о.id_сессии = с.id_сессии JOIN спортсмен сп ON сп.id_спортсмена = с.id_спортсмена JOIN туль т ON т.id_туля = с.id_туля LEFT JOIN найденная_ошибка но ON но.id_оценки = о.id_оценки WHERE о.итоговый_балл < 50 AND с.дата_записи::date BETWEEN '2020-01-01' AND '2099-12-31' GROUP BY сп.ФИО, т.название, с.дата_записи, о.итоговый_балл ORDER BY о.итоговый_балл ASC""",
 "r5": """SELECT т.название AS туль, э.номер_элемента AS "№", ст.название AS стойка, те.название AS техника, э.конечность, э.направление FROM элемент_туля э JOIN туль т ON т.id_туля = э.id_туля LEFT JOIN стойка ст ON ст.id_стойки = э.id_стойки LEFT JOIN техника те ON те.id_техники = э.id_техники WHERE (0 = 0 OR т.id_туля = 0) ORDER BY т.номер_туля, э.номер_элемента""",
}
for k, q in queries.items():
    try:
        n = len(db.execute(text(q)).fetchall())
        print(f"  {k}: OK ({n} rows)")
    except Exception as e:
        print(f"  {k}: FAIL -> {e}")
