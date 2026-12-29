"""Генерация тестовых данных (Faker) до >=1000 записей в операционных таблицах."""
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import random
import uuid
from datetime import datetime, timedelta

from faker import Faker
from sqlalchemy import select, func

from app.db import SessionLocal
from app.models import (Сессия, Кадр_сессии, Оценка, Тип_ошибки,
                        Найденная_ошибка, Туль, Спортсмен, Пользователь)

fake = Faker("ru_RU")


def ensure_tul(db):
    tul = db.execute(select(Туль).order_by(Туль.id_туля)).scalars().first()
    if not tul:
        tul = Туль(название="Чон-Джи", номер_туля=1, требуемый_пояс="10 гып")
        db.add(tul)
        db.flush()
    return tul


def ensure_athlete(db):
    ath = db.execute(select(Спортсмен).order_by(Спортсмен.id_спортсмена)).scalars().first()
    if ath:
        return ath
    user = Пользователь(
        логин=f"fake_{uuid.uuid4().hex[:8]}",
        хеш_пароля="x",
        email=None,
        заблокирован=False,
    )
    db.add(user)
    db.flush()
    ath = Спортсмен(
        id_пользователя=user.id_пользователя,
        ФИО=fake.name(),
        пояс="10 гып",
        рост_см=random.randint(150, 190),
    )
    db.add(ath)
    db.flush()
    return ath


def ensure_error_types(db):
    names = [
        "Недостаточный сгиб колена",
        "Недостаточный сгиб локтя",
        "Неверный угол бедра",
        "Неверная стойка",
        "Неверная техника",
    ]
    out = []
    for n in names:
        et = db.execute(select(Тип_ошибки).where(Тип_ошибки.название == n)).scalar_one_or_none()
        if not et:
            et = Тип_ошибки(название=n, описание="Тестовая ошибка")
            db.add(et)
            db.flush()
        out.append(et)
    return out


def count(db, model):
    return db.execute(select(func.count()).select_from(model)).scalar() or 0


def main():
    db = SessionLocal()
    try:
        tul = ensure_tul(db)
        ath = ensure_athlete(db)
        etypes = ensure_error_types(db)

        need = max(0, 1000 - count(db, Сессия))
        for i in range(need):
            s = Сессия(
                id_туля=tul.id_туля,
                id_спортсмена=ath.id_спортсмена,
                является_эталоном=False,
                путь_к_видео="",
                дата_записи=datetime.now() - timedelta(days=random.randint(0, 180)),
            )
            db.add(s)
            db.flush()
            db.add(Кадр_сессии(
                id_сессии=s.id_сессии,
                номер_кадра=0,
                левое_колено=random.uniform(90, 175),
                правое_колено=random.uniform(90, 175),
                левый_локоть=random.uniform(60, 175),
                правый_локоть=random.uniform(60, 175),
                левое_бедро=random.uniform(90, 175),
                правое_бедро=random.uniform(90, 175),
            ))
            oc = Оценка(
                id_сессии=s.id_сессии,
                итоговый_балл=round(random.uniform(45, 95), 1),
                статус="Хорошо",
            )
            db.add(oc)
            db.flush()
            db.add(Найденная_ошибка(
                id_оценки=oc.id_оценки,
                id_типа_ошибки=random.choice(etypes).id_типа_ошибки,
                номер_кадра=0,
                величина_отклонения=round(random.uniform(10, 60), 1),
                важность=random.choice(["низкая", "средняя", "высокая"]),
            ))
            if i % 100 == 0:
                db.commit()

        sessions = db.execute(select(Сессия).limit(1000)).scalars().all()
        need = max(0, 1000 - count(db, Кадр_сессии))
        for i in range(need):
            s = sessions[i % len(sessions)]
            db.add(Кадр_сессии(
                id_сессии=s.id_сессии, номер_кадра=1,
                левое_колено=170, правое_колено=170,
                левый_локоть=150, правый_локоть=150,
                левое_бедро=170, правое_бедро=170,
            ))
        db.commit()

        need = max(0, 1000 - count(db, Оценка))
        used_sessions = {r[0] for r in db.execute(select(Оценка.id_сессии)).fetchall()}
        free = [s for s in sessions if s.id_сессии not in used_sessions]
        for i in range(need):
            if not free:
                break
            s = free.pop()
            oc = Оценка(id_сессии=s.id_сессии, итоговый_балл=round(random.uniform(45, 95), 1), статус="Хорошо")
            db.add(oc)
            db.flush()
            db.add(Найденная_ошибка(
                id_оценки=oc.id_оценки,
                id_типа_ошибки=random.choice(etypes).id_типа_ошибки,
                номер_кадра=0,
                величина_отклонения=round(random.uniform(10, 60), 1),
                важность="средняя",
            ))
        db.commit()

        need = max(0, 1000 - count(db, Найденная_ошибка))
        evals = db.execute(select(Оценка).limit(1000)).scalars().all()
        for i in range(need):
            oc = evals[i % len(evals)]
            db.add(Найденная_ошибка(
                id_оценки=oc.id_оценки,
                id_типа_ошибки=random.choice(etypes).id_типа_ошибки,
                номер_кадра=0,
                величина_отклонения=round(random.uniform(10, 60), 1),
                важность=random.choice(["низкая", "средняя", "высокая"]),
            ))
        db.commit()

        print("Готово. Количество записей:")
        for m in (Сессия, Кадр_сессии, Оценка, Найденная_ошибка):
            print(f"  {m.__tablename__}: {count(db, m)}")
    finally:
        db.close()


if __name__ == "__main__":
    main()