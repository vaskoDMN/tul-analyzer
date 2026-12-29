"""fix_video.py — fast downsampled video pipeline + opencv cleanup + model locate + UI spinner."""
import os, sys, shutil, pathlib, subprocess

ROOT = pathlib.Path(__file__).resolve().parent
os.chdir(ROOT)
VENV_PY = ROOT / ".venv" / "Scripts" / "python.exe"

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass


def write(rel, content):
    p = ROOT / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(content, encoding="utf-8")


# 1. Clean opencv conflict: keep only contrib
print("[1] Cleaning opencv-python conflict...")
subprocess.run([str(VENV_PY), "-m", "pip", "uninstall", "-y", "opencv-python"],
               capture_output=True, text=True)
subprocess.run([str(VENV_PY), "-m", "pip", "install", "--force-reinstall",
                "--no-deps", "opencv-contrib-python==4.11.0.86"],
               capture_output=True, text=True)
print("    done")


# 2. Locate model and copy to data/models/
print("[2] Locating pose_landmarker_full.task...")
models_dir = ROOT / "data" / "models"
models_dir.mkdir(parents=True, exist_ok=True)
target = models_dir / "pose_landmarker_full.task"

if target.exists():
    print("    already in data/models/")
else:
    found = None
    skip = {".venv", "node_modules", ".git", "__pycache__"}
    for base, dirs, files in os.walk(ROOT.parent):
        dirs[:] = [d for d in dirs if d not in skip]
        if "pose_landmarker_full.task" in files:
            found = pathlib.Path(base) / "pose_landmarker_full.task"
            break
    if found:
        shutil.copy2(found, target)
        print(f"    copied from {found}")
    else:
        print("    WARN: pose_landmarker_full.task not found anywhere!")


# 3. Fast analysis service
ANALYSIS_PY = r'''"""Fast analysis service: MediaPipe (downsampled) / CSV -> angles -> DTW vs reference -> DB."""
import csv
import math
import pathlib

import numpy as np

from app.db import SessionLocal
from app.models import (Сессия, Кадр_сессии, Оценка, Тип_ошибки,
                        Найденная_ошибка, Рекомендация, Туль)

L_SHOULDER, R_SHOULDER = 11, 12
L_ELBOW, R_ELBOW = 13, 14
L_WRIST, R_WRIST = 15, 16
L_HIP, R_HIP = 23, 24
L_KNEE, R_KNEE = 25, 26
L_ANKLE, R_ANKLE = 27, 28

VIS_THRESHOLD = 0.3
ANGLE_COLS = ["left_knee", "right_knee", "left_elbow", "right_elbow",
              "left_hip", "right_hip"]

MAX_VIDEO_FRAMES = 180      # downsample to ~this many frames
MAX_REF_FRAMES = 220        # reference downsample for fast DTW
MAX_WIDTH = 640             # resize video frames for MediaPipe speed


def _find_model():
    cands = [
        "data/models/pose_landmarker_full.task",
        "models/pose_landmarker_full.task",
        "data/pose_landmarker_full.task",
        "pose_landmarker_full.task",
    ]
    for c in cands:
        if pathlib.Path(c).exists():
            return c
    raise FileNotFoundError(
        "Модель pose_landmarker_full.task не найдена. Положите её в data/models/"
    )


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


def video_to_angles(video_path: str):
    """Extract 6 joint angles per sampled frame. Downscales & downsamples for speed."""
    import cv2
    import mediapipe as mp

    BaseOptions = mp.tasks.BaseOptions
    PoseLandmarker = mp.tasks.vision.PoseLandmarker
    PoseLandmarkerOptions = mp.tasks.vision.PoseLandmarkerOptions
    VisionRunningMode = mp.tasks.vision.RunningMode

    model_path = _find_model()
    print(f"[analysis] video={video_path} model={model_path}", flush=True)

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
    total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
    step = max(1, total_frames // MAX_VIDEO_FRAMES) if total_frames > 0 else 1

    print(f"[analysis] total_frames={total_frames} fps={fps:.1f} step={step}", flush=True)

    angles_list = []
    frame_idx = 0
    processed = 0

    with PoseLandmarker.create_from_options(options) as landmarker:
        while True:
            ok, frame = cap.read()
            if not ok:
                break

            if frame_idx % step == 0:
                h, w = frame.shape[:2]
                if w > MAX_WIDTH:
                    scale = MAX_WIDTH / float(w)
                    frame_small = cv2.resize(frame, (MAX_WIDTH, int(h * scale)))
                else:
                    frame_small = frame

                ts_ms = int(frame_idx * 1000 / fps)
                rgb = cv2.cvtColor(frame_small, cv2.COLOR_BGR2RGB)
                mp_img = mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb)
                res = landmarker.detect_for_video(mp_img, ts_ms)

                if res.pose_landmarks and len(res.pose_landmarks) > 0:
                    lm = res.pose_landmarks[0]
                    def pt(i):
                        return (lm[i].x, lm[i].y, lm[i].visibility)

                    angles_list.append({
                        "frame": frame_idx,
                        "left_knee": _angle_if_visible(pt(L_HIP), pt(L_KNEE), pt(L_ANKLE)),
                        "right_knee": _angle_if_visible(pt(R_HIP), pt(R_KNEE), pt(R_ANKLE)),
                        "left_elbow": _angle_if_visible(pt(L_SHOULDER), pt(L_ELBOW), pt(L_WRIST)),
                        "right_elbow": _angle_if_visible(pt(R_SHOULDER), pt(R_ELBOW), pt(R_WRIST)),
                        "left_hip": _angle_if_visible(pt(L_SHOULDER), pt(L_HIP), pt(L_KNEE)),
                        "right_hip": _angle_if_visible(pt(R_SHOULDER), pt(R_HIP), pt(R_KNEE)),
                    })
                else:
                    angles_list.append({
                        "frame": frame_idx,
                        "left_knee": None, "right_knee": None,
                        "left_elbow": None, "right_elbow": None,
                        "left_hip": None, "right_hip": None,
                    })
                processed += 1
                if processed % 20 == 0:
                    print(f"[analysis] processed {processed} sampled frames...", flush=True)

            frame_idx += 1
    cap.release()
    print(f"[analysis] done: {len(angles_list)} sampled frames from {frame_idx} total", flush=True)
    return angles_list


def csv_to_angles(csv_path: str):
    with open(csv_path, "r", encoding="utf-8-sig", newline="") as f:
        sample = f.read(4096)
    delim = ";" if sample.count(";") > sample.count(",") else ","
    with open(csv_path, "r", encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f, delimiter=delim)
        if reader.fieldnames:
            reader.fieldnames = [(h or "").strip().lower().lstrip("\ufeff") for h in reader.fieldnames]
        fields = set(reader.fieldnames or [])
        rows = list(reader)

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
            out.append({
                "frame": i,
                "left_knee": _angle_if_visible(gp(L_HIP), gp(L_KNEE), gp(L_ANKLE)),
                "right_knee": _angle_if_visible(gp(R_HIP), gp(R_KNEE), gp(R_ANKLE)),
                "left_elbow": _angle_if_visible(gp(L_SHOULDER), gp(L_ELBOW), gp(L_WRIST)),
                "right_elbow": _angle_if_visible(gp(R_SHOULDER), gp(R_ELBOW), gp(R_WRIST)),
                "left_hip": _angle_if_visible(gp(L_SHOULDER), gp(L_HIP), gp(L_KNEE)),
                "right_hip": _angle_if_visible(gp(R_SHOULDER), gp(R_HIP), gp(R_KNEE)),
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
            res[:, j] = 170.0
    return res


def load_reference_angles():
    ref_path = pathlib.Path("data/chon-ji_reference_angles.csv")
    if ref_path.exists():
        rows = csv_to_angles(str(ref_path))
        if len(rows) > MAX_REF_FRAMES:
            step = len(rows) // MAX_REF_FRAMES
            rows = rows[::step]
        return _fill_nan(_to_array(rows))
    n = 200
    arr = np.full((n, 6), 170.0)
    arr[:, 0] = np.linspace(170, 130, n)
    return arr


def evaluate_and_save(db, session: Сессия, angles_list):
    from fastdtw import fastdtw
    from scipy.spatial.distance import euclidean

    if len(angles_list) > MAX_VIDEO_FRAMES:
        step = len(angles_list) // MAX_VIDEO_FRAMES
        angles_list = angles_list[::step]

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

    ref_n = ref / 180.0
    stud_n = stud / 180.0

    dist, path = fastdtw(ref_n, stud_n, dist=euclidean)
    avg_dist = dist / max(len(path), 1)
    similarity = max(0.0, min(100.0, 100.0 * (1.0 - avg_dist / 0.45)))
    similarity = round(similarity, 1)

    status = ("Отлично" if similarity >= 85 else
              "Хорошо" if similarity >= 70 else
              "Удовлетворительно" if similarity >= 50 else "Требует доработки")

    oc = Оценка(id_сессии=session.id_сессии, итоговый_балл=similarity, статус=status)
    db.add(oc)
    db.flush()

    from sqlalchemy import select
    def get_et(name, desc):
        et = db.execute(select(Тип_ошибки).where(Тип_ошибки.название == name)).scalar_one_or_none()
        if not et:
            et = Тип_ошибки(название=name, описание=desc)
            db.add(et); db.flush()
        return et

    joint_names = [
        ("Недостаточный сгиб колена", 0, "левое колено"),
        ("Недостаточный сгиб колена", 1, "правое колено"),
        ("Недостаточный сгиб локтя", 2, "левый локоть"),
        ("Недостаточный сгиб локтя", 3, "правый локоть"),
        ("Неверный угол бедра", 4, "левое бедро"),
        ("Неверный угол бедра", 5, "правое бедро"),
    ]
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
        frame_no = frames_by_joint[j][max_idx]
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
    ext = pathlib.Path(file_path).suffix.lower()
    if ext == ".csv":
        angles = csv_to_angles(file_path)
    else:
        angles = video_to_angles(file_path)
    if not angles:
        raise ValueError("Не удалось извлечь данные позы из файла")
    return evaluate_and_save(db, session, angles)
'''
write("app/services/analysis.py", ANALYSIS_PY)
print("[3] app/services/analysis.py updated")


# 4. analyze.html with spinner
ANALYZE_HTML = r'''{% extends "base.html" %}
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
  <form method="post" action="/analyze" enctype="multipart/form-data" id="analyzeForm">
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
        Видео анализируется автоматически (MediaPipe Pose, ~5–15 сек — кадры прореживаются и уменьшаются для скорости).
        CSV — опционально, для быстрой проверки или загрузки уже рассчитанных углов
        (<code>left_knee,right_knee,left_elbow,right_elbow,left_hip,right_hip</code>).
      </div>
    </div>

    <button class="btn btn-itf-primary" id="submitBtn">
      <i class="bi bi-play-circle me-1"></i>Загрузить и оценить
    </button>
    <span id="spinner" class="ms-3 text-muted" style="display:none;">
      <span class="spinner-border spinner-border-sm me-2" role="status"></span>
      Идёт анализ видео, подождите 5–15 секунд…
    </span>
  </form>
</div>

<script>
  document.getElementById('analyzeForm').addEventListener('submit', function() {
    const btn = document.getElementById('submitBtn');
    btn.disabled = true;
    btn.innerHTML = 'Анализ…';
    document.getElementById('spinner').style.display = 'inline-block';
  });
</script>
{% endblock %}'''
write("app/templates/analyze.html", ANALYZE_HTML)
print("[4] app/templates/analyze.html updated")


# 5. Quick self-test on CSV (fast) + check model presence
print("[5] Self-test...")
try:
    sys.path.insert(0, str(ROOT))
    from app.services.analysis import load_reference_angles, csv_to_angles, _to_array, _fill_nan
    ref = load_reference_angles()
    print(f"    reference shape: {ref.shape}")
    csv_path = ROOT / "data" / "chon-ji_reference_angles.csv"
    if csv_path.exists():
        rows = csv_to_angles(str(csv_path))
        arr = _fill_nan(_to_array(rows))
        print(f"    CSV angles parsed: {arr.shape}")
    print("    self-test OK")
except Exception as e:
    import traceback
    traceback.print_exc()

print("\nDONE. Restart uvicorn: .\\.venv\\Scripts\\python.exe -m uvicorn app.main:app")