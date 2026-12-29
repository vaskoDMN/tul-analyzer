"""upgrade_ui.py — upload+DTW analysis for Coach/Athlete/Admin, Coach's athletes list, role scoping."""
import pathlib, sys

ROOT = pathlib.Path(__file__).resolve().parent


def write(rel, content):
    p = ROOT / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(content, encoding="utf-8")


# ============================================================
# 1. app/services/analysis.py — real DTW + MediaPipe/CSV pipeline
# ============================================================
write("app/services/analysis.py", r'''"""Analysis service: MediaPipe/CSV -> angles -> DTW vs reference -> DB records."""
import csv
import math
import pathlib
import uuid
from datetime import datetime

import numpy as np

from app.db import SessionLocal
from app.models import (Сессия, Кадр_сессии, Оценка, Тип_ошибки,
                        Найденная_ошибка, Рекомендация, Туль)

# MediaPipe pose landmark indices
L_SHOULDER, R_SHOULDER = 11, 12
L_ELBOW, R_ELBOW = 13, 14
L_WRIST, R_WRIST = 15, 16
L_HIP, R_HIP = 23, 24
L_KNEE, R_KNEE = 25, 26
L_ANKLE, R_ANKLE = 27, 28

VIS_THRESHOLD = 0.3
ANGLE_COLS = ["left_knee", "right_knee", "left_elbow", "right_elbow",
              "left_hip", "right_hip"]


def _calc_angle(p1, p2, p3):
    v1 = (p1[0] - p2[0], p1[1] - p2[1])
    v2 = (p3[0] - p2[0], p3[1] - p2[1])
    dot = v1[0] * v2[0] + v1[1] * v2[1]
    m1 = math.hypot(*v1)
    m2 = math.hypot(*v2)
    if m1 == 0 or m2 == 0:
        return None
    cos = max(-1.0, min(1.0, dot / (m1 * m2)))
    return math.degrees(math.acos(cos))


def _angle_if_visible(a, b, c):
    if a[2] >= VIS_THRESHOLD and b[2] >= VIS_THRESHOLD and c[2] >= VIS_THRESHOLD:
        return _calc_angle(a, b, c)
    return None


def video_to_angles(video_path: str, model_path: str = "data/models/pose_landmarker_full.task"):
    """Extract 6 joint angles per frame from video using MediaPipe PoseLandmarker."""
    import cv2
    import mediapipe as mp

    BaseOptions = mp.tasks.BaseOptions
    PoseLandmarker = mp.tasks.vision.PoseLandmarker
    PoseLandmarkerOptions = mp.tasks.vision.PoseLandmarkerOptions
    VisionRunningMode = mp.tasks.vision.RunningMode

    if not pathlib.Path(model_path).exists():
        raise FileNotFoundError(f"Модель MediaPipe не найдена: {model_path}")

    options = PoseLandmarkerOptions(
        base_options=BaseOptions(model_asset_path=model_path),
        running_mode=VisionRunningMode.VIDEO,
        num_poses=1,
        min_pose_detection_confidence=0.3,
        min_pose_presence_confidence=0.3,
        min_tracking_confidence=0.3,
    )

    cap = cv2.VideoCapture(video_path)
    if not cap.isOpened():
        raise IOError(f"Не удалось открыть видео: {video_path}")

    fps = cap.get(cv2.CAP_PROP_FPS)
    if not fps or fps <= 0:
        fps = 25.0

    angles_list = []
    frame_idx = 0

    with PoseLandmarker.create_from_options(options) as landmarker:
        while True:
            ok, frame = cap.read()
            if not ok:
                break
            ts_ms = int(frame_idx * 1000 / fps)
            rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
            mp_img = mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb)
            res = landmarker.detect_for_video(mp_img, ts_ms)

            if res.pose_landmarks and len(res.pose_landmarks) > 0:
                lm = res.pose_landmarks[0]
                def pt(i):
                    return (lm[i].x, lm[i].y, lm[i].visibility)

                lk = _angle_if_visible(pt(L_HIP), pt(L_KNEE), pt(L_ANKLE))
                rk = _angle_if_visible(pt(R_HIP), pt(R_KNEE), pt(R_ANKLE))
                le = _angle_if_visible(pt(L_SHOULDER), pt(L_ELBOW), pt(L_WRIST))
                re = _angle_if_visible(pt(R_SHOULDER), pt(R_ELBOW), pt(R_WRIST))
                lh = _angle_if_visible(pt(L_SHOULDER), pt(L_HIP), pt(L_KNEE))
                rh = _angle_if_visible(pt(R_SHOULDER), pt(R_HIP), pt(R_KNEE))
                angles_list.append({
                    "frame": frame_idx,
                    "left_knee": lk, "right_knee": rk,
                    "left_elbow": le, "right_elbow": re,
                    "left_hip": lh, "right_hip": rh,
                })
            else:
                angles_list.append({
                    "frame": frame_idx,
                    "left_knee": None, "right_knee": None,
                    "left_elbow": None, "right_elbow": None,
                    "left_hip": None, "right_hip": None,
                })
            frame_idx += 1
    cap.release()
    return angles_list


def csv_to_angles(csv_path: str):
    """Parse CSV with angles (or keypoints) into list of dict rows."""
    with open(csv_path, "r", encoding="utf-8-sig", newline="") as f:
        sample = f.read(4096)
    delim = ";" if sample.count(";") > sample.count(",") else ","
    with open(csv_path, "r", encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f, delimiter=delim)
        if reader.fieldnames:
            reader.fieldnames = [(h or "").strip().lower().lstrip("\ufeff") for h in reader.fieldnames]
        fields = set(reader.fieldnames or [])
        rows = list(reader)

    # Case A: already angles
    if {"left_knee", "right_knee"}.issubset(fields):
        out = []
        for i, r in enumerate(rows):
            def fl(k):
                v = (r.get(k) or "").strip()
                try:
                    return float(v) if v else None
                except ValueError:
                    return None
            out.append({
                "frame": i,
                "left_knee": fl("left_knee"), "right_knee": fl("right_knee"),
                "left_elbow": fl("left_elbow"), "right_elbow": fl("right_elbow"),
                "left_hip": fl("left_hip"), "right_hip": fl("right_hip"),
            })
        return out

    # Case B: keypoints CSV (Landmark_11_x etc.)
    if any(k.startswith("landmark_11_x") for k in fields):
        out = []
        for i, r in enumerate(rows):
            def gp(idx):
                base = f"landmark_{idx}_"
                try:
                    x = float(r.get(base + "x") or "")
                    y = float(r.get(base + "y") or "")
                    v = float(r.get(base + "visibility") or 0.0)
                    return (x, y, v)
                except Exception:
                    return (0.0, 0.0, 0.0)
            lk = _angle_if_visible(gp(L_HIP), gp(L_KNEE), gp(L_ANKLE))
            rk = _angle_if_visible(gp(R_HIP), gp(R_KNEE), gp(R_ANKLE))
            le = _angle_if_visible(gp(L_SHOULDER), gp(L_ELBOW), gp(L_WRIST))
            re = _angle_if_visible(gp(R_SHOULDER), gp(R_ELBOW), gp(R_WRIST))
            lh = _angle_if_visible(gp(L_SHOULDER), gp(L_HIP), gp(L_KNEE))
            rh = _angle_if_visible(gp(R_SHOULDER), gp(R_HIP), gp(R_KNEE))
            out.append({
                "frame": i,
                "left_knee": lk, "right_knee": rk,
                "left_elbow": le, "right_elbow": re,
                "left_hip": lh, "right_hip": rh,
            })
        return out

    raise ValueError("CSV не распознан: нужны колонки left_knee/right_knee или Landmark_*_x")


def _to_array(angles_list):
    arr = np.full((len(angles_list), 6), np.nan, dtype=float)
    for i, row in enumerate(angles_list):
        for j, c in enumerate(ANGLE_COLS):
            v = row.get(c)
            if v is not None:
                arr[i, j] = float(v)
    return arr


def _fill_nan(arr):
    res = arr.copy()
    for j in range(arr.shape[1]):
        col = arr[:, j]
        mask = ~np.isnan(col)
        if mask.sum() >= 2:
            idx = np.arange(len(col))
            res[:, j] = np.interp(idx, idx[mask], col[mask])
        elif mask.sum() == 1:
            res[:, j] = col[mask][0]
        else:
            res[:, j] = 170.0  # нейтральное прямое положение
    return res


def load_reference_angles():
    ref_path = pathlib.Path("data/chon-ji_reference_angles.csv")
    if ref_path.exists():
        rows = csv_to_angles(str(ref_path))
        arr = _to_array(rows)
        return _fill_nan(arr)
    # fallback: typical Chon-Ji profile
    n = 400
    arr = np.full((n, 6), 170.0)
    arr[:, 0] = np.linspace(170, 130, n)  # knee
    arr[:, 1] = np.linspace(170, 160, n)
    arr[:, 2] = 140.0  # elbow
    arr[:, 3] = 130.0
    return arr


def evaluate_and_save(db, session: Сессия, angles_list):
    """Compare angles to reference via DTW, create Оценка/ошибки/рекомендации."""
    from fastdtw import fastdtw
    from scipy.spatial.distance import euclidean

    # 1. Save frames
    for row in angles_list:
        db.add(Кадр_сессии(
            id_сессии=session.id_сессии,
            номер_кадра=row["frame"],
            левое_колено=row.get("left_knee"),
            правое_колено=row.get("right_knee"),
            левый_локоть=row.get("left_elbow"),
            правый_локоть=row.get("right_elbow"),
            левое_бедро=row.get("left_hip"),
            правое_бедро=row.get("right_hip"),
        ))

    ref = load_reference_angles()
    stud_raw = _to_array(angles_list)
    stud = _fill_nan(stud_raw)

    # нормализуем в [0,1] делением на 180
    ref_n = ref / 180.0
    stud_n = stud / 180.0

    dist, path = fastdtw(ref_n, stud_n, dist=euclidean)
    avg_dist = dist / max(len(path), 1)
    similarity = max(0.0, min(100.0, 100.0 * (1.0 - avg_dist / 0.45)))
    similarity = round(similarity, 1)

    status = "Отлично" if similarity >= 85 else ("Хорошо" if similarity >= 70 else
             ("Удовлетворительно" if similarity >= 50 else "Требует доработки"))

    oc = Оценка(id_сессии=session.id_сессии, итоговый_балл=similarity, статус=status)
    db.add(oc)
    db.flush()

    # ensure error types exist
    def get_et(name, desc):
        from sqlalchemy import select
        et = db.execute(select(Тип_ошибки).where(Тип_ошибки.название == name)).scalar_one_or_none()
        if not et:
            et = Тип_ошибки(название=name, описание=desc)
            db.add(et); db.flush()
        return et

    # 2. Joint deviations along DTW path (in degrees)
    # Map each path pair (i, j) where i=ref index, j=student index
    joint_names = [
        ("Недостаточный сгиб колена", 0, "левое колено"),
        ("Недостаточный сгиб колена", 1, "правое колено"),
        ("Недостаточный сгиб локтя", 2, "левый локоть"),
        ("Недостаточный сгиб локтя", 3, "правый локоть"),
        ("Неверный угол бедра", 4, "левое бедро"),
        ("Неверный угол бедра", 5, "правое бедро"),
    ]
    # Простая и понятная проверка по средним/максимальным отклонениям сопоставленных кадров
    diffs_by_joint = {j: [] for j in range(6)}
    frames_by_joint = {j: [] for j in range(6)}
    for ri, si in path:
        if ri >= len(ref) or si >= len(stud):
            continue
        for j in range(6):
            d = abs(float(ref[ri, j]) - float(stud[si, j]))
            diffs_by_joint[j].append(d)
            frames_by_joint[j].append(int(angles_list[si]["frame"]) if si < len(angles_list) else si)

    errors_created = []
    for err_name, j, label in joint_names:
        vals = diffs_by_joint[j]
        if not vals:
            continue
        avg_dev = float(np.mean(vals))
        max_idx = int(np.argmax(vals))
        max_dev = vals[max_idx]
        frame_no = frames_by_joint[j][max_idx]
        # порог 12 градусов среднего отклонения
        if avg_dev > 12.0:
            et = get_et(err_name, "Отклонение угла сустава от эталона")
            db.add(Найденная_ошибка(
                id_оценки=oc.id_оценки,
                id_типа_ошибки=et.id_типа_ошибки,
                номер_кадра=frame_no,
                величина_отклонения=round(avg_dev, 1),
                важность="высокая" if avg_dev > 25 else ("средняя" if avg_dev > 16 else "низкая"),
            ))
            errors_created.append((err_name, label, avg_dev, frame_no))

    if similarity < 75.0:
        et = get_et("Отклонение от эталона (DTW)", "Общее отклонение последовательности по DTW")
        db.add(Найденная_ошибка(
            id_оценки=oc.id_оценки,
            id_типа_ошибки=et.id_типа_ошибки,
            номер_кадра=0,
            величина_отклонения=round(100.0 - similarity, 1),
            важность="высокая" if similarity < 55 else "средняя",
        ))

    # 3. Recommendations
    if errors_created:
        for err_name, label, dev, fr in errors_created[:3]:
            db.add(Рекомендация(
                id_оценки=oc.id_оценки,
                текст=f"{err_name}: {label} отклоняется от эталона в среднем на {dev:.1f}° "
                      f"(кадр ~{fr}). Рекомендуется отработать элемент перед зеркалом, "
                      f"контролируя угол и темп.",
            ))
    else:
        db.add(Рекомендация(
            id_оценки=oc.id_оценки,
            текст=f"Хорошее выполнение! Схожесть с эталоном {similarity}%. "
                  f"Продолжайте поддерживать точность углов и динамику.",
        ))

    db.commit()
    return oc


def run_analysis(db, session: Сессия, file_path: str):
    """Detect file type and run pipeline."""
    ext = pathlib.Path(file_path).suffix.lower()
    if ext == ".csv":
        angles = csv_to_angles(file_path)
    else:
        angles = video_to_angles(file_path)
    if not angles:
        raise ValueError("Не удалось извлечь данные позы из файла")
    return evaluate_and_save(db, session, angles)
''')


# ============================================================
# 2. app/routers/analyze.py — upload + evaluate
# ============================================================
write("app/routers/analyze.py", r'''"""Analyze router: upload video/CSV and evaluate tul."""
import pathlib
import uuid
from fastapi import APIRouter, Request, UploadFile, File, Form
from fastapi.responses import RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy import select

from app.db import SessionLocal
from app.models import (Сессия, Туль, Спортсмен, Тренер)
from app.deps import require_login
from app.services.analysis import run_analysis

router = APIRouter()
templates = Jinja2Templates(directory="app/templates")
UPLOAD_DIR = pathlib.Path("data/uploads")
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)


def _coach_athletes(db, user):
    """Athletes visible to this user for upload."""
    roles = user["roles"]
    if "Администратор" in roles:
        return db.execute(select(Спортсмен).order_by(Спортсмен.ФИО)).scalars().all()
    if "Тренер" in roles:
        coach = db.execute(select(Тренер).where(
            Тренер.id_пользователя == user["id"])).scalar_one_or_none()
        if coach:
            own = db.execute(select(Спортсмен).where(
                (Спортсмен.id_тренера == coach.id_тренера) |
                (Спортсмен.id_тренера.is_(None))
            ).order_by(Спортсмен.ФИО)).scalars().all()
            return own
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
    try:
        athletes = _coach_athletes(db, u)
        allowed_ids = {a.id_спортсмена for a in athletes}
        is_athlete = ("Спортсмен" in u["roles"]) and not any(
            r in u["roles"] for r in ("Администратор", "Тренер"))

        if is_athlete:
            if not athletes:
                raise ValueError("У вашего аккаунта нет профиля спортсмена")
            chosen_athlete = athletes[0]
        else:
            if athlete_id == 0 and len(athletes) == 1:
                chosen_athlete = athletes[0]
            else:
                chosen_athlete = next((a for a in athletes if a.id_спортсмена == athlete_id), None)
            if not chosen_athlete or chosen_athlete.id_спортсмена not in allowed_ids:
                raise ValueError("Выберите корректного спортсмена из списка")

        tul = db.execute(select(Туль).where(Туль.id_туля == tul_id)).scalar_one_or_none()
        if not tul:
            raise ValueError("Туль не найден")

        original_name = file.filename or "upload.bin"
        ext = pathlib.Path(original_name).suffix.lower()
        if ext not in (".mp4", ".mov", ".avi", ".csv"):
            raise ValueError("Поддерживаются только видео (.mp4/.mov/.avi) и CSV (.csv)")

        saved_name = f"{uuid.uuid4().hex}_{pathlib.Path(original_name).name}"
        saved_path = UPLOAD_DIR / saved_name
        content = file.file.read()
        if not content:
            raise ValueError("Файл пустой")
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

        oc = run_analysis(db, session, str(saved_path))
        return RedirectResponse(f"/sessions/{session.id_сессии}?new=1", status_code=302)

    except Exception as e:
        db.rollback()
        athletes = _coach_athletes(db, u)
        tuls = db.execute(select(Туль).order_by(Туль.номер_туля)).scalars().all()
        is_athlete = ("Спортсмен" in u["roles"]) and not any(
            r in u["roles"] for r in ("Администратор", "Тренер"))
        return templates.TemplateResponse("analyze.html", {
            "request": request, "user": u,
            "athletes": athletes, "tuls": tuls,
            "is_athlete": is_athlete,
            "selected_athlete": athlete_id,
            "error": f"Ошибка анализа: {e}",
        })
    finally:
        db.close()
''')


# ============================================================
# 3. app/routers/athletes.py — Coach's athletes list + assign
# ============================================================
write("app/routers/athletes.py", r'''"""Athletes router: Coach sees own athletes (+ unassigned) and can assign them."""
from fastapi import APIRouter, Request
from fastapi.responses import RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy import select, func

from app.db import SessionLocal
from app.models import Спортсмен, Тренер, Сессия, Оценка
from app.deps import require_role

router = APIRouter()
templates = Jinja2Templates(directory="app/templates")


@router.get("/athletes")
async def athletes_page(request: Request):
    u = require_role("Тренер", "Администратор")(request)
    db = SessionLocal()
    try:
        coach = db.execute(select(Тренер).where(
            Тренер.id_пользователя == u["id"])).scalar_one_or_none()

        if "Администратор" in u["roles"]:
            athletes = db.execute(select(Спортсмен).order_by(Спортсмен.ФИО)).scalars().all()
            unassigned = []
        else:
            own = db.execute(select(Спортсмен).where(
                Спортсмен.id_тренера == coach.id_тренера
            ).order_by(Спортсмен.ФИО)).scalars().all() if coach else []
            unassigned = db.execute(select(Спортсмен).where(
                Спортсмен.id_тренера.is_(None)
            ).order_by(Спортсмен.ФИО)).scalars().all()
            athletes = own

        rows = []
        for a in athletes:
            cnt = db.execute(select(func.count(Сессия.id_сессии)).where(
                Сессия.id_спортсмена == a.id_спортсмена,
                Сессия.является_эталоном == False
            )).scalar() or 0
            avg = db.execute(select(func.avg(Оценка.итоговый_балл)).join(
                Сессия, Сессия.id_сессии == Оценка.id_сессии
            ).where(
                Сессия.id_спортсмена == a.id_спортсмена,
                Сессия.является_эталоном == False
            )).scalar()
            rows.append({
                "id": a.id_спортсмена,
                "fio": a.ФИО,
                "belt": a.пояс or "—",
                "height": a.рост_см or "—",
                "sessions": cnt,
                "avg": round(float(avg), 1) if avg is not None else "—",
            })

        return templates.TemplateResponse("athletes.html", {
            "request": request, "user": u,
            "rows": rows, "unassigned": unassigned,
            "is_admin": "Администратор" in u["roles"],
            "has_coach_profile": coach is not None or "Администратор" in u["roles"],
        })
    finally:
        db.close()


@router.post("/athletes/{aid}/assign")
async def assign_athlete(request: Request, aid: int):
    u = require_role("Тренер")(request)
    db = SessionLocal()
    try:
        coach = db.execute(select(Тренер).where(
            Тренер.id_пользователя == u["id"])).scalar_one_or_none()
        if coach:
            ath = db.execute(select(Спортсмен).where(
                Спортсмен.id_спортсмена == aid)).scalar_one_or_none()
            if ath and ath.id_тренера is None:
                ath.id_тренера = coach.id_тренера
                db.commit()
        return RedirectResponse("/athletes", status_code=302)
    finally:
        db.close()
''')


# ============================================================
# 4. app/routers/sessions.py — scoped by role + athlete filter
# ============================================================
write("app/routers/sessions.py", r'''"""Sessions list + detail with role scoping and athlete filter."""
from fastapi import APIRouter, Request, HTTPException
from fastapi.templating import Jinja2Templates
from sqlalchemy import select
from app.db import SessionLocal
from app.models import (Сессия, Оценка, Туль, Спортсмен, Тренер,
                        Найденная_ошибка, Рекомендация)
from app.deps import require_login

router = APIRouter()
templates = Jinja2Templates(directory="app/templates")


def _scope_filter(db, user):
    """Return (sqlalchemy condition, set of allowed athlete ids or None for all)."""
    roles = user["roles"]
    if "Администратор" in roles:
        return None, None
    if "Тренер" in roles:
        coach = db.execute(select(Тренер).where(
            Тренер.id_пользователя == user["id"])).scalar_one_or_none()
        if coach:
            ids = [r[0] for r in db.execute(select(Спортсмен.id_спортсмена).where(
                (Спортсмен.id_тренера == coach.id_тренера) |
                (Спортсмен.id_тренера.is_(None))
            )).fetchall()]
            if ids:
                cond = (Сессия.является_эталоном == True) | (Сессия.id_спортсмена.in_(ids))
            else:
                cond = (Сессия.является_эталоном == True)
            return cond, set(ids)
        return (Сессия.является_эталоном == True), set()
    if "Спортсмен" in roles:
        ath = db.execute(select(Спортсмен).where(
            Спортсмен.id_пользователя == user["id"])).scalar_one_or_none()
        if ath:
            return ((Сессия.является_эталоном == True) |
                    (Сессия.id_спортсмена == ath.id_спортсмена)), {ath.id_спортсмена}
        return (Сессия.является_эталоном == True), set()
    return (Сессия.id_сессии == -1), set()


@router.get("/sessions")
async def sessions_list(request: Request, athlete_id: int = 0):
    u = require_login(request)
    db = SessionLocal()
    try:
        cond, allowed_ids = _scope_filter(db, u)
        q = select(Сессия)
        if cond is not None:
            q = q.where(cond)
        if athlete_id and (allowed_ids is None or athlete_id in allowed_ids):
            q = q.where(Сессия.id_спортсмена == athlete_id)
        rows = db.execute(q.order_by(Сессия.дата_записи.desc()).limit(200)).scalars().all()

        items = []
        for s in rows:
            sp = db.execute(select(Спортсмен).where(
                Спортсмен.id_спортсмена == s.id_спортсмена)).scalar_one_or_none()
            tu = db.execute(select(Туль).where(
                Туль.id_туля == s.id_туля)).scalar_one_or_none()
            oc = db.execute(select(Оценка).where(
                Оценка.id_сессии == s.id_сессии)).scalar_one_or_none()
            items.append({
                "id": s.id_сессии,
                "sport": sp.ФИО if sp else "—",
                "tul": tu.название if tu else "—",
                "date": s.дата_записи.strftime("%Y-%m-%d %H:%M") if s.дата_записи else "—",
                "score": round(oc.итоговый_балл, 1) if (oc and oc.итоговый_балл is not None) else "—",
                "эталон": "ДА" if s.является_эталоном else "нет",
            })
        return templates.TemplateResponse("sessions.html",
                                          {"request": request, "user": u,
                                           "items": items, "athlete_id": athlete_id})
    finally:
        db.close()


@router.get("/sessions/{sid}")
async def session_detail(request: Request, sid: int, new: int = 0):
    u = require_login(request)
    db = SessionLocal()
    try:
        cond, _ = _scope_filter(db, u)
        q = select(Сессия).where(Сессия.id_сессии == sid)
        if cond is not None:
            q = q.where(cond)
        s = db.execute(q).scalar_one_or_none()
        if not s:
            raise HTTPException(status_code=403,
                                detail="Сессия не найдена или недоступна для вашей роли")
        sp = db.execute(select(Спортсмен).where(
            Спортсмен.id_спортсмена == s.id_спортсмена)).scalar_one_or_none()
        tu = db.execute(select(Туль).where(
            Туль.id_туля == s.id_туля)).scalar_one_or_none()
        oc = db.execute(select(Оценка).where(Оценка.id_сессии == sid)).scalar_one_or_none()
        errs = []; recs = []
        if oc:
            errs = db.execute(select(Найденная_ошибка).where(
                Найденная_ошибка.id_оценки == oc.id_оценки)).scalars().all()
            recs = db.execute(select(Рекомендация).where(
                Рекомендация.id_оценки == oc.id_оценки)).scalars().all()
        # map error type names
        err_rows = []
        from app.models import Тип_ошибки
        for e in errs:
            et = db.execute(select(Тип_ошибки).where(
                Тип_ошибки.id_типа_ошибки == e.id_типа_ошибки)).scalar_one_or_none()
            err_rows.append({"name": et.название if et else e.id_типа_ошибки,
                             "frame": e.номер_кадра, "dev": e.величина_отклонения,
                             "imp": e.важность})
        return templates.TemplateResponse("session_detail.html",
                                          {"request": request, "user": u,
                                           "s": s, "sport": sp, "tul": tu,
                                           "o": oc, "errs": err_rows, "recs": recs,
                                           "just_uploaded": bool(new)})
    finally:
        db.close()
''')


# ============================================================
# 5. app/routers/analytics.py — scoped for Coach/Athlete too
# ============================================================
write("app/routers/analytics.py", r'''"""Analytics dashboard: scoped by role (Admin all, Coach own/unassigned, Athlete self)."""
from fastapi import APIRouter, Request
from fastapi.templating import Jinja2Templates
from sqlalchemy import text, select
from app.db import SessionLocal
from app.models import Тренер, Спортсмен
from app.deps import require_login

router = APIRouter()
templates = Jinja2Templates(directory="app/templates")


def _scope_ids(db, user):
    roles = user["roles"]
    if "Администратор" in roles:
        return None  # all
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


@router.get("/dashboard")
async def dashboard(request: Request):
    u = require_login(request)
    db = SessionLocal()
    try:
        ids = _scope_ids(db, u)
        if ids is None:
            where = "TRUE"
            params = {}
        elif not ids:
            where = "FALSE"
            params = {}
        else:
            where = "с.id_спортсмена IN (" + ",".join(str(int(i)) for i in ids) + ")"
            params = {}

        total = db.execute(text(f"""
            SELECT COUNT(*) AS n,
                   COALESCE(ROUND(AVG(итоговый_балл)::numeric, 1), 0) AS avg
            FROM сессия с JOIN оценка о ON о.id_сессии = с.id_сессии
            WHERE с.является_эталоном = FALSE AND {where}
        """), params).mappings().first()

        top_errors = db.execute(text(f"""
            SELECT то.название AS name, COUNT(*) AS cnt
            FROM найденная_ошибка но
            JOIN тип_ошибки то ON то.id_типа_ошибки = но.id_типа_ошибки
            JOIN оценка о ON о.id_оценки = но.id_оценки
            JOIN сессия с ON с.id_сессии = о.id_сессии
            WHERE {where}
            GROUP BY то.название ORDER BY cnt DESC LIMIT 5
        """), params).mappings().all()

        ranking = db.execute(text(f"""
            SELECT сп.ФИО AS name,
                   ROUND(AVG(о.итоговый_балл)::numeric, 1) AS avg_score,
                   RANK() OVER (ORDER BY AVG(о.итоговый_балл) DESC) AS rk
            FROM оценка о
            JOIN сессия с ON с.id_сессии = о.id_сессии
            JOIN спортсмен сп ON сп.id_спортсмена = с.id_спортсмена
            WHERE с.является_эталоном = FALSE AND {where}
            GROUP BY сп.ФИО
            ORDER BY rk
            LIMIT 10
        """), params).mappings().all()

        scope_label = "Все спортсмены" if ids is None else (
            "Ваши сессии" if ("Спортсмен" in u["roles"] and not any(
                r in u["roles"] for r in ("Администратор", "Тренер"))) else "Ваши спортсмены и незакреплённые")
        return templates.TemplateResponse("dashboard.html", {
            "request": request, "user": u,
            "total": total, "top_errors": list(top_errors),
            "ranking": list(ranking), "scope_label": scope_label,
        })
    finally:
        db.close()
''')


# ============================================================
# 6. app/routers/reports.py — allow all logged roles, scope Athlete/Coach
# ============================================================
write("app/routers/reports.py", r'''"""Reports: all roles, scoped by role, 5 parameterized queries + CSV/XLSX."""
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
''')


# ============================================================
# 7. app/main.py — include analyze & athletes routers
# ============================================================
write("app/main.py", r'''"""Tul Analyzer — FastAPI main."""
from fastapi import FastAPI, Request
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from fastapi.responses import RedirectResponse, HTMLResponse
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.middleware.sessions import SessionMiddleware

from app.config import settings
from app.deps import get_user_from_session
from app.routers import (auth, admin, reports, analytics, imports,
                         backup, sessions, analyze, athletes)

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
    return HTMLResponse(
        f"<h2>Ошибка {exc.status_code}</h2><p>{exc.detail}</p><p><a href='/'>На главную</a></p>",
        status_code=exc.status_code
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
''')


# ============================================================
# 8. Templates: base, index, analyze, athletes, sessions, session_detail, dashboard
# ============================================================
write("app/templates/base.html", r'''<!doctype html>
<html lang="ru">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{% block title %}Tul Analyzer — ITF{% endblock %}</title>
<link rel="preconnect" href="https://fonts.googleapis.com">
<link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700;800&display=swap" rel="stylesheet">
<link href="https://cdn.jsdelivr.net/npm/bootstrap@5.3.3/dist/css/bootstrap.min.css" rel="stylesheet">
<link href="https://cdn.jsdelivr.net/npm/bootstrap-icons@1.11.3/font/bootstrap-icons.min.css" rel="stylesheet">
<style>
  :root {
    --itf-navy: #0f172a; --itf-blue: #1d4ed8; --itf-red: #dc2626;
    --itf-bg: #f1f5f9; --itf-card: #ffffff; --itf-muted: #64748b;
  }
  body {
    font-family: 'Inter', system-ui, -apple-system, sans-serif;
    background: var(--itf-bg); color: #0f172a;
    min-height: 100vh; display: flex; flex-direction: column;
  }
  .navbar-itf {
    background: linear-gradient(135deg, var(--itf-navy) 0%, #1e293b 100%);
    box-shadow: 0 4px 20px rgba(15, 23, 42, .18); padding: .75rem 0;
  }
  .navbar-brand { font-weight: 800; letter-spacing: -.02em; display: flex; align-items: center; gap: .6rem; }
  .brand-dot {
    width: 32px; height: 32px; border-radius: 9px;
    background: linear-gradient(135deg, #2563eb 0%, #dc2626 100%);
    display: inline-flex; align-items: center; justify-content: center;
    color: #fff; font-weight: 800; font-size: 1rem;
    box-shadow: 0 4px 12px rgba(37, 99, 235, .35);
  }
  .navbar-itf .nav-link {
    color: #cbd5e1 !important; font-weight: 500; font-size: .93rem;
    padding: .45rem .85rem !important; border-radius: 8px; transition: all .15s ease;
  }
  .navbar-itf .nav-link:hover, .navbar-itf .nav-link.active {
    color: #fff !important; background: rgba(255, 255, 255, .1);
  }
  .user-pill {
    display: inline-flex; align-items: center; gap: .5rem;
    background: rgba(255,255,255,.08); border: 1px solid rgba(255,255,255,.12);
    padding: .35rem .8rem; border-radius: 999px; font-size: .84rem; color: #e2e8f0;
  }
  .user-role-badge {
    background: rgba(37, 99, 235, .35); color: #93c5fd;
    padding: .1rem .5rem; border-radius: 999px; font-size: .72rem; font-weight: 600;
  }
  .main-wrap { flex: 1; padding: 2rem 0 3rem; }
  .page-title { font-weight: 800; letter-spacing: -.025em; font-size: 1.75rem; margin-bottom: 1.25rem; color: var(--itf-navy); }
  .card-itf { background: var(--itf-card); border: 1px solid #e2e8f0; border-radius: 16px; box-shadow: 0 2px 12px rgba(15, 23, 42, .05); }
  .metric-card {
    background: var(--itf-card); border: 1px solid #e2e8f0; border-radius: 16px;
    padding: 1.4rem 1.5rem; box-shadow: 0 2px 12px rgba(15, 23, 42, .05);
    display: flex; align-items: center; gap: 1rem; height: 100%;
  }
  .metric-icon { width: 48px; height: 48px; border-radius: 12px; display: flex; align-items: center; justify-content: center; font-size: 1.35rem; flex-shrink: 0; }
  .metric-icon.blue { background: #eff6ff; color: #2563eb; }
  .metric-icon.red  { background: #fef2f2; color: #dc2626; }
  .metric-icon.green{ background: #f0fdf4; color: #16a34a; }
  .metric-value { font-size: 1.7rem; font-weight: 800; line-height: 1.1; }
  .metric-label { font-size: .82rem; color: var(--itf-muted); font-weight: 500; }
  .table-itf { background: #fff; border-radius: 14px; overflow: hidden; border: 1px solid #e2e8f0; box-shadow: 0 2px 10px rgba(15,23,42,.04); }
  .table-itf thead th { background: #f8fafc; color: #475569; font-size: .78rem; text-transform: uppercase; letter-spacing: .04em; font-weight: 700; border-bottom: 1px solid #e2e8f0; padding: .85rem 1rem; }
  .table-itf tbody td { padding: .8rem 1rem; vertical-align: middle; border-color: #f1f5f9; font-size: .92rem; }
  .table-itf tbody tr:hover { background: #f8fafc; }
  .btn-itf-primary { background: var(--itf-blue); border-color: var(--itf-blue); color: #fff; font-weight: 600; border-radius: 10px; padding: .55rem 1.15rem; }
  .btn-itf-primary:hover { background: #1e40af; color: #fff; }
  .badge-soft-success { background: #dcfce7; color: #166534; font-weight: 600; }
  .badge-soft-danger  { background: #fee2e2; color: #991b1b; font-weight: 600; }
  .badge-soft-info    { background: #dbeafe; color: #1e40af; font-weight: 600; }
  .score-badge { display: inline-block; padding: .2rem .65rem; border-radius: 8px; font-weight: 700; font-size: .88rem; }
  .score-high { background: #dcfce7; color: #166534; }
  .score-mid  { background: #fef9c3; color: #854d0e; }
  .score-low  { background: #fee2e2; color: #991b1b; }
  .auth-card { max-width: 460px; margin: 2.5rem auto; background: #fff; border-radius: 20px; border: 1px solid #e2e8f0; box-shadow: 0 12px 40px rgba(15, 23, 42, .08); padding: 2.25rem 2.25rem 2rem; }
  .auth-logo { width: 56px; height: 56px; border-radius: 16px; background: linear-gradient(135deg, #1d4ed8 0%, #dc2626 100%); color: #fff; font-weight: 800; font-size: 1.5rem; display: flex; align-items: center; justify-content: center; margin: 0 auto 1rem; box-shadow: 0 8px 20px rgba(29, 78, 216, .3); }
  .form-control, .form-select { border-radius: 10px; border: 1px solid #cbd5e1; padding: .6rem .85rem; font-size: .94rem; }
  .form-control:focus, .form-select:focus { border-color: var(--itf-blue); box-shadow: 0 0 0 3px rgba(29, 78, 216, .15); }
  .auth-link { color: var(--itf-blue); font-weight: 600; text-decoration: none; }
  .auth-link:hover { text-decoration: underline; }
  footer { color: #94a3b8; font-size: .82rem; text-align: center; padding: 1.5rem 0; }
</style>
</head>
<body>

{% set roles = user.roles if user else [] %}
{% set is_admin = 'Администратор' in roles %}
{% set is_coach = 'Тренер' in roles %}
{% set is_athlete = 'Спортсмен' in roles %}
{% set pure_athlete = is_athlete and not is_admin and not is_coach %}

<nav class="navbar navbar-expand-lg navbar-itf">
  <div class="container">
    <a class="navbar-brand text-white" href="/"><span class="brand-dot">T</span>Tul Analyzer</a>
    {% if user %}
    <button class="navbar-toggler" type="button" data-bs-toggle="collapse" data-bs-target="#navMain"><span class="navbar-toggler-icon"></span></button>
    <div class="collapse navbar-collapse" id="navMain">
      <ul class="navbar-nav ms-4 me-auto gap-1">
        <li class="nav-item"><a class="nav-link" href="/dashboard"><i class="bi bi-bar-chart-line me-1"></i>Дашборд</a></li>
        <li class="nav-item"><a class="nav-link" href="/sessions"><i class="bi bi-camera-video me-1"></i>{% if pure_athlete %}Мои сессии{% else %}Сессии{% endif %}</a></li>
        <li class="nav-item"><a class="nav-link" href="/analyze"><i class="bi bi-cloud-upload me-1"></i>Загрузить туль</a></li>
        <li class="nav-item"><a class="nav-link" href="/reports"><i class="bi bi-file-earmark-bar-graph me-1"></i>Отчёты</a></li>
        {% if is_coach or is_admin %}
        <li class="nav-item"><a class="nav-link" href="/athletes"><i class="bi bi-person-badge me-1"></i>Спортсмены</a></li>
        {% endif %}
        {% if is_admin %}
        <li class="nav-item"><a class="nav-link" href="/imports"><i class="bi bi-upload me-1"></i>Импорт</a></li>
        <li class="nav-item"><a class="nav-link" href="/admin/users"><i class="bi bi-people me-1"></i>Пользователи</a></li>
        <li class="nav-item"><a class="nav-link" href="/backups"><i class="bi bi-hdd-network me-1"></i>Бэкапы</a></li>
        {% endif %}
      </ul>
      <div class="d-flex align-items-center gap-2">
        <span class="user-pill"><i class="bi bi-person-circle"></i><span>{{ user.логин }}</span>
          {% for r in user.roles %}<span class="user-role-badge">{{ r }}</span>{% endfor %}
        </span>
        <a href="/logout" class="btn btn-sm btn-outline-light" style="border-radius:10px;">Выйти</a>
      </div>
    </div>
    {% endif %}
  </div>
</nav>

<div class="main-wrap"><div class="container">{% block content %}{% endblock %}</div></div>
<footer class="container">Tul Analyzer — система анализа техники тулей ITF</footer>
<script src="https://cdn.jsdelivr.net/npm/bootstrap@5.3.3/dist/js/bootstrap.bundle.min.js"></script>
</body>
</html>''')


write("app/templates/index.html", r'''{% extends "base.html" %}
{% block title %}Главная — Tul Analyzer{% endblock %}
{% block content %}
{% set roles = user.roles %}
{% set is_admin = 'Администратор' in roles %}
{% set is_coach = 'Тренер' in roles %}
{% set is_athlete = 'Спортсмен' in roles %}
<div class="mb-4">
  <h1 class="page-title">Добро пожаловать, {{ user.логин }}!</h1>
  <p class="text-muted">Роль: {% for r in user.roles %}<span class="badge badge-soft-info me-1">{{ r }}</span>{% endfor %}</p>
</div>

<div class="row g-3">
  <div class="col-md-4">
    <a href="/analyze" class="text-decoration-none">
      <div class="metric-card">
        <div class="metric-icon blue"><i class="bi bi-cloud-upload"></i></div>
        <div><div class="fw-bold">Загрузить и оценить туль</div><div class="metric-label">Видео или CSV → оценка DTW</div></div>
      </div>
    </a>
  </div>
  <div class="col-md-4">
    <a href="/sessions" class="text-decoration-none">
      <div class="metric-card">
        <div class="metric-icon green"><i class="bi bi-camera-video"></i></div>
        <div><div class="fw-bold">{% if is_athlete and not is_admin and not is_coach %}Мои сессии{% else %}Сессии{% endif %}</div><div class="metric-label">Результаты попыток</div></div>
      </div>
    </a>
  </div>
  <div class="col-md-4">
    <a href="/dashboard" class="text-decoration-none">
      <div class="metric-card">
        <div class="metric-icon red"><i class="bi bi-bar-chart-line"></i></div>
        <div><div class="fw-bold">Дашборд</div><div class="metric-label">Статистика и рейтинг</div></div>
      </div>
    </a>
  </div>
  <div class="col-md-4">
    <a href="/reports" class="text-decoration-none">
      <div class="metric-card">
        <div class="metric-icon blue"><i class="bi bi-file-earmark-bar-graph"></i></div>
        <div><div class="fw-bold">Отчёты</div><div class="metric-label">5 отчётов + CSV/XLSX</div></div>
      </div>
    </a>
  </div>
  {% if is_coach or is_admin %}
  <div class="col-md-4">
    <a href="/athletes" class="text-decoration-none">
      <div class="metric-card">
        <div class="metric-icon green"><i class="bi bi-person-badge"></i></div>
        <div><div class="fw-bold">Спортсмены</div><div class="metric-label">Список спортсменов тренера</div></div>
      </div>
    </a>
  </div>
  {% endif %}
  {% if is_admin %}
  <div class="col-md-4">
    <a href="/admin/users" class="text-decoration-none">
      <div class="metric-card">
        <div class="metric-icon red"><i class="bi bi-people"></i></div>
        <div><div class="fw-bold">Пользователи</div><div class="metric-label">Роли и блокировка</div></div>
      </div>
    </a>
  </div>
  {% endif %}
</div>
{% endblock %}''')


write("app/templates/analyze.html", r'''{% extends "base.html" %}
{% block title %}Загрузить туль — Tul Analyzer{% endblock %}
{% block content %}
<div class="d-flex align-items-center justify-content-between mb-3">
  <h1 class="page-title mb-0">Загрузить и оценить туль</h1>
  <a href="/sessions" class="btn btn-outline-secondary btn-sm" style="border-radius:8px;"><i class="bi bi-arrow-left me-1"></i>К сессиям</a>
</div>

{% if error %}
<div class="alert alert-danger" style="border-radius:12px;">
  <i class="bi bi-exclamation-triangle me-1"></i>{{ error }}
</div>
{% endif %}

<div class="card-itf p-4" style="max-width:680px;">
  <form method="post" action="/analyze" enctype="multipart/form-data">
    <div class="mb-3">
      <label class="form-label fw-semibold">Туль</label>
      <select name="tul_id" class="form-select" required>
        {% for t in tuls %}
        <option value="{{ t.id_туля }}" {% if t.номер_туля == 1 %}selected{% endif %}>{{ t.название }} ({{ t.требуемый_пояс or '—' }})</option>
        {% endfor %}
      </select>
    </div>

    <div class="mb-3">
      <label class="form-label fw-semibold">Спортсмен</label>
      {% if is_athlete %}
        <input type="hidden" name="athlete_id" value="{{ athletes[0].id_спортсмена if athletes else 0 }}">
        <input class="form-control" value="{{ athletes[0].ФИО if athletes else 'Профиль спортсмена не найден' }}" disabled>
      {% else %}
        <select name="athlete_id" class="form-select" required>
          <option value="">— выберите спортсмена —</option>
          {% for a in athletes %}
          <option value="{{ a.id_спортсмена }}" {% if selected_athlete == a.id_спортсмена %}selected{% endif %}>
            {{ a.ФИО }}{% if a.пояс %} · {{ a.пояс }}{% endif %}{% if a.id_тренера is none %} (не закреплён){% endif %}
          </option>
          {% endfor %}
        </select>
        <div class="metric-label mt-1">Если спортсмена нет в списке — зарегистрируйте его и закрепите на странице «Спортсмены».</div>
      {% endif %}
    </div>

    <div class="mb-4">
      <label class="form-label fw-semibold">Видео (.mp4/.mov/.avi) или CSV с углами (.csv)</label>
      <input type="file" name="file" class="form-control" accept=".mp4,.mov,.avi,.csv" required>
      <div class="metric-label mt-1">
        Для видео используется MediaPipe Pose (модель <code>data/models/pose_landmarker_full.task</code>).
        Можно загрузить <code>chon-ji_reference_angles.csv</code> или свой CSV с колонками
        <code>left_knee,right_knee,left_elbow,right_elbow,left_hip,right_hip</code>.
      </div>
    </div>

    <button class="btn btn-itf-primary"><i class="bi bi-play-circle me-1"></i>Загрузить и оценить</button>
  </form>
</div>
{% endblock %}''')


write("app/templates/athletes.html", r'''{% extends "base.html" %}
{% block title %}Спортсмены — Tul Analyzer{% endblock %}
{% block content %}
<h1 class="page-title">{% if is_admin %}Спортсмены{% else %}Мои спортсмены{% endif %}</h1>

{% if not is_admin and not has_coach_profile %}
<div class="alert alert-warning" style="border-radius:12px;">
  У вашей учётной записи нет профиля тренера. Обратитесь к администратору.
</div>
{% endif %}

<div class="table-itf mb-4">
  <table class="table table-itf mb-0">
    <thead><tr><th>ID</th><th>ФИО</th><th>Пояс</th><th>Рост</th><th>Сессий</th><th>Средний балл</th><th class="text-end">Действия</th></tr></thead>
    <tbody>
    {% for a in rows %}
    <tr>
      <td class="text-muted">#{{ a.id }}</td>
      <td class="fw-semibold">{{ a.fio }}</td>
      <td>{{ a.belt }}</td>
      <td>{{ a.height }}</td>
      <td>{{ a.sessions }}</td>
      <td>
        {% if a.avg != '—' %}
          <span class="score-badge {{ 'score-high' if a.avg >= 80 else ('score-mid' if a.avg >= 65 else 'score-low') }}">{{ a.avg }}</span>
        {% else %}—{% endif %}
      </td>
      <td class="text-end">
        <a href="/sessions?athlete_id={{ a.id }}" class="btn btn-sm btn-outline-secondary" style="border-radius:8px;">Сессии</a>
        <a href="/analyze?athlete_id={{ a.id }}" class="btn btn-sm btn-itf-primary" style="border-radius:8px;">Загрузить туль</a>
      </td>
    </tr>
    {% else %}
    <tr><td colspan="7" class="text-center text-muted py-4">Спортсменов пока нет</td></tr>
    {% endfor %}
    </tbody>
  </table>
</div>

{% if unassigned and not is_admin %}
<h5 class="fw-bold mb-3">Незакреплённые спортсмены</h5>
<div class="table-itf">
  <table class="table table-itf mb-0">
    <thead><tr><th>ID</th><th>ФИО</th><th>Пояс</th><th class="text-end">Действие</th></tr></thead>
    <tbody>
    {% for a in unassigned %}
    <tr>
      <td class="text-muted">#{{ a.id_спортсмена }}</td>
      <td>{{ a.ФИО }}</td>
      <td>{{ a.пояс or '—' }}</td>
      <td class="text-end">
        <form method="post" action="/athletes/{{ a.id_спортсмена }}/assign" style="display:inline">
          <button class="btn btn-sm btn-outline-success" style="border-radius:8px;">Закрепить за мной</button>
        </form>
      </td>
    </tr>
    {% endfor %}
    </tbody>
  </table>
</div>
{% endif %}
{% endblock %}''')


write("app/templates/sessions.html", r'''{% extends "base.html" %}
{% block title %}Сессии — Tul Analyzer{% endblock %}
{% block content %}
<div class="d-flex align-items-center justify-content-between mb-3 flex-wrap gap-2">
  <h1 class="page-title mb-0">{% if athlete_id %}Сессии спортсмена #{{ athlete_id }}{% else %}Сессии{% endif %}</h1>
  <div class="d-flex gap-2">
    {% if athlete_id %}<a href="/sessions" class="btn btn-outline-secondary btn-sm" style="border-radius:8px;">Показать все</a>{% endif %}
    <a href="/analyze" class="btn btn-itf-primary btn-sm"><i class="bi bi-cloud-upload me-1"></i>Загрузить туль</a>
  </div>
</div>

<div class="table-itf">
  <table class="table table-itf mb-0">
    <thead><tr><th>ID</th><th>Спортсмен</th><th>Туль</th><th>Дата</th><th>Балл</th><th>Тип</th><th></th></tr></thead>
    <tbody>
    {% for i in items %}
    <tr>
      <td class="text-muted">#{{ i.id }}</td>
      <td class="fw-medium">{{ i.sport }}</td>
      <td>{{ i.tul }}</td>
      <td class="text-muted">{{ i.date }}</td>
      <td>
        {% if i.score != '—' %}
          <span class="score-badge {{ 'score-high' if i.score >= 80 else ('score-mid' if i.score >= 65 else 'score-low') }}">{{ i.score }}</span>
        {% else %}—{% endif %}
      </td>
      <td>{% if i.эталон == 'ДА' %}<span class="badge badge-soft-info">эталон</span>{% else %}<span class="badge badge-soft-success">попытка</span>{% endif %}</td>
      <td class="text-end"><a href="/sessions/{{ i.id }}" class="btn btn-sm btn-outline-primary" style="border-radius:8px;">Открыть <i class="bi bi-arrow-right"></i></a></td>
    </tr>
    {% else %}
    <tr><td colspan="7" class="text-center text-muted py-4">Сессий пока нет — загрузите первый туль</td></tr>
    {% endfor %}
    </tbody>
  </table>
</div>
{% endblock %}''')


write("app/templates/session_detail.html", r'''{% extends "base.html" %}
{% block title %}Сессия #{{ s.id_сессии }} — Tul Analyzer{% endblock %}
{% block content %}
{% if just_uploaded %}
<div class="alert alert-success" style="border-radius:12px;">
  <i class="bi bi-check-circle me-1"></i>Туль загружен и оценён! Результаты ниже.
</div>
{% endif %}

<div class="d-flex align-items-center justify-content-between mb-3 flex-wrap gap-2">
  <h1 class="page-title mb-0">Сессия #{{ s.id_сессии }}</h1>
  <a href="/sessions" class="btn btn-outline-secondary btn-sm" style="border-radius:8px;"><i class="bi bi-arrow-left me-1"></i>К списку</a>
</div>

<div class="card-itf p-3 mb-4 d-flex flex-wrap gap-4 align-items-center" style="font-size:.92rem;">
  <span><strong>Спортсмен:</strong> {{ sport.ФИО if sport else '—' }}</span>
  <span><strong>Туль:</strong> {{ tul.название if tul else '—' }}</span>
  <span><strong>Эталон:</strong> {{ 'да' if s.является_эталоном else 'нет' }}</span>
  <span><strong>Дата:</strong> {{ s.дата_записи.strftime('%Y-%m-%d %H:%M') if s.дата_записи else '—' }}</span>
</div>

{% if o %}
<div class="card-itf p-4 mb-4 d-flex flex-row align-items-center gap-4">
  <div>
    <div class="metric-label">Итоговый балл</div>
    <div class="metric-value" style="font-size:2.2rem;">{{ o.итоговый_балл }}</div>
  </div>
  <div>
    <div class="metric-label">Статус</div>
    <div class="mt-1"><span class="badge {{ 'badge-soft-success' if o.итоговый_балл >= 80 else ('badge-soft-info' if o.итоговый_балл >= 65 else 'badge-soft-danger') }}">{{ o.статус or '—' }}</span></div>
  </div>
</div>

<h5 class="fw-bold mb-3">Найденные ошибки ({{ errs|length }})</h5>
<div class="table-itf mb-4">
  <table class="table table-itf mb-0">
    <thead><tr><th>Тип ошибки</th><th>Кадр</th><th>Отклонение</th><th>Важность</th></tr></thead>
    <tbody>
    {% for e in errs %}
    <tr>
      <td>{{ e.name }}</td>
      <td>{{ e.frame }}</td>
      <td>{{ e.dev }}</td>
      <td>
        {% if e.imp == 'высокая' %}<span class="badge badge-soft-danger">высокая</span>
        {% elif e.imp == 'средняя' %}<span class="badge badge-soft-info">средняя</span>
        {% else %}<span class="badge badge-soft-success">{{ e.imp or '—' }}</span>{% endif %}
      </td>
    </tr>
    {% else %}
    <tr><td colspan="4" class="text-center text-muted py-3">Ошибок не найдено — отличное выполнение!</td></tr>
    {% endfor %}
    </tbody>
  </table>
</div>

<h5 class="fw-bold mb-3">Рекомендации ({{ recs|length }})</h5>
<div class="card-itf p-4">
  {% if recs %}
  <ul class="mb-0">{% for r in recs %}<li class="mb-2">{{ r.текст }}</li>{% endfor %}</ul>
  {% else %}<span class="text-muted">Рекомендаций нет</span>{% endif %}
</div>
{% else %}
<div class="alert alert-secondary">Оценки для этой сессии пока нет.</div>
{% endif %}
{% endblock %}''')


write("app/templates/dashboard.html", r'''{% extends "base.html" %}
{% block title %}Дашборд — Tul Analyzer{% endblock %}
{% block content %}
<div class="d-flex align-items-center justify-content-between mb-3 flex-wrap gap-2">
  <h1 class="page-title mb-0">Дашборд аналитики</h1>
  <span class="badge badge-soft-info">{{ scope_label }}</span>
</div>

<div class="row g-3 mb-4">
  <div class="col-md-4">
    <div class="metric-card">
      <div class="metric-icon blue"><i class="bi bi-collection-play"></i></div>
      <div><div class="metric-value">{{ total.n }}</div><div class="metric-label">Всего сессий</div></div>
    </div>
  </div>
  <div class="col-md-4">
    <div class="metric-card">
      <div class="metric-icon green"><i class="bi bi-star"></i></div>
      <div><div class="metric-value">{{ total.avg }}</div><div class="metric-label">Средний балл</div></div>
    </div>
  </div>
  <div class="col-md-4">
    <div class="metric-card">
      <div class="metric-icon red"><i class="bi bi-exclamation-triangle"></i></div>
      <div><div class="metric-value">{{ top_errors|length }}</div><div class="metric-label">Типов ошибок в топе</div></div>
    </div>
  </div>
</div>

<div class="row g-4">
  <div class="col-lg-6">
    <h5 class="fw-bold mb-3">Топ ошибок</h5>
    <div class="table-itf">
      <table class="table table-itf mb-0">
        <thead><tr><th>Тип ошибки</th><th class="text-end">Кол-во</th></tr></thead>
        <tbody>
        {% for e in top_errors %}
        <tr><td>{{ e.name }}</td><td class="text-end fw-semibold">{{ e.cnt }}</td></tr>
        {% else %}
        <tr><td colspan="2" class="text-center text-muted py-3">Нет данных</td></tr>
        {% endfor %}
        </tbody>
      </table>
    </div>
  </div>
  <div class="col-lg-6">
    <h5 class="fw-bold mb-3">Рейтинг спортсменов</h5>
    <div class="table-itf">
      <table class="table table-itf mb-0">
        <thead><tr><th>#</th><th>Спортсмен</th><th class="text-end">Средний балл</th></tr></thead>
        <tbody>
        {% for r in ranking %}
        <tr>
          <td><span class="badge bg-secondary rounded-pill">{{ r.rk }}</span></td>
          <td>{{ r.name }}</td>
          <td class="text-end"><span class="score-badge {{ 'score-high' if r.avg_score >= 80 else ('score-mid' if r.avg_score >= 65 else 'score-low') }}">{{ r.avg_score }}</span></td>
        </tr>
        {% else %}
        <tr><td colspan="3" class="text-center text-muted py-3">Нет данных</td></tr>
        {% endfor %}
        </tbody>
      </table>
    </div>
  </div>
</div>
{% endblock %}''')


print("UPLOAD + ROLES + ATHLETES + SCOPING DONE")
print("Run: .\\.venv\\Scripts\\python.exe -m uvicorn app.main:app --reload")