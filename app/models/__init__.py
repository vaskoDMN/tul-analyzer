from typing import Optional
from datetime import date, datetime
from decimal import Decimal
from sqlalchemy import (
    String, Integer, Float, Boolean, Date, DateTime, Text, ForeignKey,
    Numeric, UniqueConstraint, Index, CheckConstraint
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column
from app.db import Base


# ==================== БЛОК 1: ПОЛЬЗОВАТЕЛИ ====================

class Пользователь(Base):
    __tablename__ = 'пользователь'
    id_пользователя: Mapped[int] = mapped_column(primary_key=True)
    логин: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    хеш_пароля: Mapped[str] = mapped_column(String(255), nullable=False)
    email: Mapped[Optional[str]] = mapped_column(String(255))
    заблокирован: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    дата_блокировки: Mapped[Optional[datetime]] = mapped_column(DateTime)


class Роль(Base):
    __tablename__ = 'роль'
    id_роли: Mapped[int] = mapped_column(primary_key=True)
    название_роли: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    описание: Mapped[Optional[str]] = mapped_column(Text)


class Пользователь_роль(Base):
    __tablename__ = 'пользователь_роль'
    id_пользователя: Mapped[int] = mapped_column(
        ForeignKey('пользователь.id_пользователя', ondelete='CASCADE'), primary_key=True)
    id_роли: Mapped[int] = mapped_column(
        ForeignKey('роль.id_роли', ondelete='CASCADE'), primary_key=True)


class Тренер(Base):
    __tablename__ = 'тренер'
    id_тренера: Mapped[int] = mapped_column(primary_key=True)
    id_пользователя: Mapped[int] = mapped_column(
        ForeignKey('пользователь.id_пользователя', ondelete='CASCADE'), unique=True)
    ФИО: Mapped[str] = mapped_column(String(200), nullable=False)
    квалификация: Mapped[Optional[str]] = mapped_column(String(200))


class Спортсмен(Base):
    __tablename__ = 'спортсмен'
    id_спортсмена: Mapped[int] = mapped_column(primary_key=True)
    id_пользователя: Mapped[int] = mapped_column(
        ForeignKey('пользователь.id_пользователя', ondelete='CASCADE'), unique=True)
    id_тренера: Mapped[Optional[int]] = mapped_column(
        ForeignKey('тренер.id_тренера', ondelete='SET NULL'))
    ФИО: Mapped[str] = mapped_column(String(200), nullable=False)
    дата_рождения: Mapped[Optional[date]] = mapped_column(Date)
    пояс: Mapped[Optional[str]] = mapped_column(String(32))
    рост_см: Mapped[Optional[float]] = mapped_column(Float)


# ==================== БЛОК 2: ГРУППЫ ====================

class Группа(Base):
    __tablename__ = 'группа'
    id_группы: Mapped[int] = mapped_column(primary_key=True)
    id_тренера: Mapped[int] = mapped_column(
        ForeignKey('тренер.id_тренера', ondelete='RESTRICT'))
    название: Mapped[str] = mapped_column(String(200), nullable=False)
    расписание: Mapped[Optional[str]] = mapped_column(String(200))


class Спортсмен_в_группе(Base):
    __tablename__ = 'спортсмен_в_группе'
    id_спортсмена: Mapped[int] = mapped_column(
        ForeignKey('спортсмен.id_спортсмена', ondelete='CASCADE'), primary_key=True)
    id_группы: Mapped[int] = mapped_column(
        ForeignKey('группа.id_группы', ondelete='CASCADE'), primary_key=True)
    дата_вступления: Mapped[Optional[date]] = mapped_column(Date)


# ==================== БЛОК 3: СПРАВОЧНИКИ ITF ====================

class Туль(Base):
    __tablename__ = 'туль'
    id_туля: Mapped[int] = mapped_column(primary_key=True)
    название: Mapped[str] = mapped_column(String(100), nullable=False)
    номер_туля: Mapped[int] = mapped_column(Integer, nullable=False)
    требуемый_пояс: Mapped[Optional[str]] = mapped_column(String(32))


class Стойка(Base):
    __tablename__ = 'стойка'
    id_стойки: Mapped[int] = mapped_column(primary_key=True)
    название: Mapped[str] = mapped_column(String(100), unique=True, nullable=False)
    описание: Mapped[Optional[str]] = mapped_column(Text)


class Техника(Base):
    __tablename__ = 'техника'
    id_техники: Mapped[int] = mapped_column(primary_key=True)
    название: Mapped[str] = mapped_column(String(100), unique=True, nullable=False)
    описание: Mapped[Optional[str]] = mapped_column(Text)


class Тип_движения(Base):
    __tablename__ = 'тип_движения'
    id_типа: Mapped[int] = mapped_column(primary_key=True)
    название: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)


class Элемент_туля(Base):
    __tablename__ = 'элемент_туля'
    id_элемента: Mapped[int] = mapped_column(primary_key=True)
    id_туля: Mapped[int] = mapped_column(
        ForeignKey('туль.id_туля', ondelete='CASCADE'), nullable=False)
    id_стойки: Mapped[Optional[int]] = mapped_column(
        ForeignKey('стойка.id_стойки', ondelete='SET NULL'))
    id_техники: Mapped[Optional[int]] = mapped_column(
        ForeignKey('техника.id_техники', ondelete='SET NULL'))
    id_типа_движения: Mapped[Optional[int]] = mapped_column(
        ForeignKey('тип_движения.id_типа', ondelete='SET NULL'))
    номер_элемента: Mapped[int] = mapped_column(Integer, nullable=False)
    направление: Mapped[Optional[str]] = mapped_column(String(16))
    конечность: Mapped[Optional[str]] = mapped_column(String(32))
    full_text: Mapped[Optional[str]] = mapped_column(Text)
    page: Mapped[Optional[int]] = mapped_column(Integer)


# ==================== БЛОК 4: СЕССИИ И КАДРЫ ====================

class Сессия(Base):
    __tablename__ = 'сессия'
    id_сессии: Mapped[int] = mapped_column(primary_key=True)
    id_туля: Mapped[int] = mapped_column(
        ForeignKey('туль.id_туля', ondelete='RESTRICT'))
    id_спортсмена: Mapped[Optional[int]] = mapped_column(
        ForeignKey('спортсмен.id_спортсмена', ondelete='SET NULL'))
    является_эталоном: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    путь_к_видео: Mapped[Optional[str]] = mapped_column(String(500))
    дата_записи: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class Кадр_сессии(Base):
    __tablename__ = 'кадр_сессии'
    id_кадра: Mapped[int] = mapped_column(primary_key=True)
    id_сессии: Mapped[int] = mapped_column(
        ForeignKey('сессия.id_сессии', ondelete='CASCADE'), nullable=False)
    номер_кадра: Mapped[int] = mapped_column(Integer, nullable=False)
    координаты_скелета: Mapped[Optional[dict]] = mapped_column(JSONB)
    левое_колено: Mapped[Optional[float]] = mapped_column(Float)
    правое_колено: Mapped[Optional[float]] = mapped_column(Float)
    левый_локоть: Mapped[Optional[float]] = mapped_column(Float)
    правый_локоть: Mapped[Optional[float]] = mapped_column(Float)
    левое_бедро: Mapped[Optional[float]] = mapped_column(Float)
    правое_бедро: Mapped[Optional[float]] = mapped_column(Float)


# ==================== БЛОК 5: ОЦЕНКА И ОШИБКИ ====================

class Оценка(Base):
    __tablename__ = 'оценка'
    id_оценки: Mapped[int] = mapped_column(primary_key=True)
    id_сессии: Mapped[int] = mapped_column(
        ForeignKey('сессия.id_сессии', ondelete='CASCADE'), unique=True, nullable=False)
    итоговый_балл: Mapped[Optional[float]] = mapped_column(Float)
    статус: Mapped[Optional[str]] = mapped_column(String(32))


class Тип_ошибки(Base):
    __tablename__ = 'тип_ошибки'
    id_типа_ошибки: Mapped[int] = mapped_column(primary_key=True)
    название: Mapped[str] = mapped_column(String(200), unique=True, nullable=False)
    описание: Mapped[Optional[str]] = mapped_column(Text)


class Найденная_ошибка(Base):
    __tablename__ = 'найденная_ошибка'
    id_ошибки: Mapped[int] = mapped_column(primary_key=True)
    id_оценки: Mapped[int] = mapped_column(
        ForeignKey('оценка.id_оценки', ondelete='CASCADE'), nullable=False)
    id_типа_ошибки: Mapped[int] = mapped_column(
        ForeignKey('тип_ошибки.id_типа_ошибки', ondelete='RESTRICT'))
    номер_кадра: Mapped[Optional[int]] = mapped_column(Integer)
    величина_отклонения: Mapped[Optional[float]] = mapped_column(Float)
    важность: Mapped[Optional[str]] = mapped_column(String(32))


class Рекомендация(Base):
    __tablename__ = 'рекомендация'
    id_рекомендации: Mapped[int] = mapped_column(primary_key=True)
    id_оценки: Mapped[int] = mapped_column(
        ForeignKey('оценка.id_оценки', ondelete='CASCADE'), nullable=False)
    текст: Mapped[str] = mapped_column(Text, nullable=False)
    дата_создания: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


# ==================== ЖУРНАЛЫ (для заданий 3, 4) ====================

class Журнал_импорта(Base):
    __tablename__ = 'журнал_импорта'
    id_записи: Mapped[int] = mapped_column(primary_key=True)
    имя_файла: Mapped[str] = mapped_column(String(255))
    id_пользователя: Mapped[Optional[int]] = mapped_column(
        ForeignKey('пользователь.id_пользователя', ondelete='SET NULL'))
    дата: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    всего_строк: Mapped[int] = mapped_column(Integer, default=0)
    принято: Mapped[int] = mapped_column(Integer, default=0)
    отклонено: Mapped[int] = mapped_column(Integer, default=0)
    протокол: Mapped[Optional[str]] = mapped_column(Text)


class Журнал_бэкапа(Base):
    __tablename__ = 'журнал_бэкапа'
    id_записи: Mapped[int] = mapped_column(primary_key=True)
    имя_файла: Mapped[str] = mapped_column(String(255))
    размер_байт: Mapped[Optional[int]] = mapped_column(Integer)
    статус: Mapped[str] = mapped_column(String(32))
    ошибка: Mapped[Optional[str]] = mapped_column(Text)
    инициатор: Mapped[Optional[str]] = mapped_column(String(64))
    дата: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


__all__ = [
    'Пользователь', 'Роль', 'Пользователь_роль', 'Тренер', 'Спортсмен',
    'Группа', 'Спортсмен_в_группе', 'Туль', 'Стойка', 'Техника',
    'Тип_движения', 'Элемент_туля', 'Сессия', 'Кадр_сессии', 'Оценка',
    'Тип_ошибки', 'Найденная_ошибка', 'Рекомендация',
    'Журнал_импорта', 'Журнал_бэкапа',
]