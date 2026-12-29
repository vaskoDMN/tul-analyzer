import sys, pathlib, random, datetime
sys.path.insert(0, str(pathlib.Path.cwd()))
from app.db import SessionLocal
from app.models import (Сессия, Оценка, Найденная_ошибка, Рекомендация,
                        Тип_ошибки, Спортсмен, Туль, Спортсмен_в_группе, Группа)
from sqlalchemy import select

random.seed(42)
db = SessionLocal()
tul = db.execute(select(Туль).where(Туль.номер_туля == 1)).scalar_one_or_none()
if not tul:
    tul = Туль(название="Чон-Джи", номер_туля=1, требуемый_пояс="10 гып")
    db.add(tul); db.flush()

ath = db.execute(select(Спортсмен)).scalars().first()
if not ath:
    print("No athlete — run build_all.py first"); sys.exit(1)

err_types = db.execute(select(Тип_ошибки)).scalars().all()
if not err_types:
    err_types = [
        Тип_ошибки(название="Недостаточный сгиб колена", описание="Угол колена ниже эталона"),
        Тип_ошибки(название="Недостаточный сгиб локтя", описание="Угол локтя ниже эталона"),
        Тип_ошибки(название="Неверный угол бедра", описание="Отклонение угла бедра"),
        Тип_ошибки(название="Отклонение от эталона (DTW)", описание="Общее отклонение"),
    ]
    for et in err_types: db.add(et)
    db.flush()

# Reference session
ref = db.execute(select(Сессия).where(Сессия.является_эталоном == True)).scalars().first()
if not ref:
    ref = Сессия(id_туля=tul.id_туля, id_спортсмена=None,
                 является_эталоном=True,
                 путь_к_видео="data/chon-ji_reference.mp4",
                 дата_записи=datetime.datetime.now() - datetime.timedelta(days=60))
    db.add(ref); db.flush()
    oc = Оценка(id_сессии=ref.id_сессии, итоговый_балл=100.0, статус="ЭТАЛОН")
    db.add(oc); db.flush()
    print(" + reference session")

# Demo athlete sessions over last 5 months
now = datetime.datetime.now()
months = [5, 4, 3, 2, 1, 0]
for i, m in enumerate(months):
    d = (now.replace(day=15) - datetime.timedelta(days=30 * m))
    # 2 sessions per month
    for k in range(2):
        dt = d - datetime.timedelta(days=7 * k)
        s = Сессия(id_туля=tul.id_туля, id_спортсмена=ath.id_спортсмена,
                   является_эталоном=False,
                   путь_к_видео=f"data/demo_{m}_{k}.mp4",
                   дата_записи=dt)
        db.add(s); db.flush()
        # improving score over time
        base = 55 + (5 - m) * 6
        score = round(min(98, base + random.uniform(-7, 7)), 1)
        status = "Отлично" if score >= 85 else ("Хорошо" if score >= 70 else "Требует доработки")
        oc = Оценка(id_сессии=s.id_сессии, итоговый_балл=score, статус=status)
        db.add(oc); db.flush()
        # 1-3 errors
        n_err = random.randint(1, 3)
        chosen = random.sample(err_types, k=min(n_err, len(err_types)))
        for et in chosen:
            dev = round(random.uniform(5, 25), 1)
            db.add(Найденная_ошибка(
                id_оценки=oc.id_оценки,
                id_типа_ошибки=et.id_типа_ошибки,
                номер_кадра=random.randint(10, 800),
                величина_отклонения=dev,
                важность=("высокая" if dev > 18 else "средняя" if dev > 10 else "низкая"),
            ))
        db.add(Рекомендация(
            id_оценки=oc.id_оценки,
            текст=f"Обратить внимание: {chosen[0].название.lower()}. "
                  f"Рекомендуется повторить элемент медленно и следить за углом.",
        ))
        print(f" + session {dt.strftime('%Y-%m-%d')} score={score}")

db.commit()
print("DEMO DATA OK")
