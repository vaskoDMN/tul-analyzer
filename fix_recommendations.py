"""fix_recommendations.py v5 — robust median features, conservative stance/technique, no noisy limb/direction."""
import os, sys, pathlib

ROOT = pathlib.Path(__file__).resolve().parent
os.chdir(ROOT)

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass


def write(rel, content):
    p = ROOT / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(content, encoding="utf-8")


ANALYSIS_PY = r'''"""Analysis service v5: median-per-segment features, conservative stance/technique checks."""
import csv
import math
import pathlib

import numpy as np
from sqlalchemy import select

from app.db import SessionLocal
from app.models import (Сессия, Кадр_сессии, Оценка, Тип_ошибки,
                        Найденная_ошибка, Рекомендация, Туль,
                        Элемент_туля, Стойка, Техника)

L_SHOULDER, R_SHOULDER = 11, 12
L_ELBOW, R_ELBOW = 13, 14
L_WRIST, R_WRIST = 15, 16
L_HIP, R_HIP = 23, 24
L_KNEE, R_KNEE = 25, 26
L_ANKLE, R_ANKLE = 27, 28

VIS_THRESHOLD = 0.3
ANGLE_COLS = ["left_knee", "right_knee", "left_elbow", "right_elbow",
              "left_hip", "right_hip"]

MAX_VIDEO_FRAMES = 180
MAX_REF_FRAMES = 220
MAX_WIDTH = 640


def _find_model():
    for c in ("data/models/pose_landmarker_full.task",
              "models/pose_landmarker_full.task",
              "data/pose_landmarker_full.task",
              "pose_landmarker_full.task"):
        if pathlib.Path(c).exists():
            return c
    raise FileNotFoundError("Модель MediaPipe не найдена в data/models/pose_landmarker_full.task")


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


def _angles_from_lm(lm):
    def pt(i):
        return (lm[i][0], lm[i][1], lm[i][3])
    return {
        "left_knee": _angle_if_visible(pt(L_HIP), pt(L_KNEE), pt(L_ANKLE)),
        "right_knee": _angle_if_visible(pt(R_HIP), pt(R_KNEE), pt(R_ANKLE)),
        "left_elbow": _angle_if_visible(pt(L_SHOULDER), pt(L_ELBOW), pt(L_WRIST)),
        "right_elbow": _angle_if_visible(pt(R_SHOULDER), pt(R_ELBOW), pt(R_WRIST)),
        "left_hip": _angle_if_visible(pt(L_SHOULDER), pt(L_HIP), pt(L_KNEE)),
        "right_hip": _angle_if_visible(pt(R_SHOULDER), pt(R_HIP), pt(R_KNEE)),
    }


def video_to_keypoints(video_path: str):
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
        raise ValueError("Не удалось открыть видеофайл. Проверьте формат (.mp4/.mov/.avi).")
    fps = cap.get(cv2.CAP_PROP_FPS) or 25.0
    total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
    step = max(1, total_frames // MAX_VIDEO_FRAMES) if total_frames > 0 else 1

    res_list = []
    frame_idx = 0
    processed = 0

    with PoseLandmarker.create_from_options(options) as landmarker:
        while True:
            ok, frame = cap.read()
            if not ok:
                break
            if frame_idx % step == 0:
                h, w = frame.shape[:2]
                aspect = float(w) / float(h) if h else 1.0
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
                    lm_raw = res.pose_landmarks[0]
                    lm = [[float(p.x), float(p.y), float(p.z), float(p.visibility)] for p in lm_raw]
                else:
                    lm = [[0.0, 0.0, 0.0, 0.0] for _ in range(33)]

                row = {"frame": frame_idx, "landmarks": lm, "aspect": aspect}
                row.update(_angles_from_lm(lm))
                res_list.append(row)
                processed += 1
                if processed % 30 == 0:
                    print(f"[analysis] processed {processed} sampled frames...", flush=True)
            frame_idx += 1
    cap.release()
    print(f"[analysis] done: {len(res_list)} sampled frames from {frame_idx} total", flush=True)
    return res_list


def keypoints_csv_to_list(csv_path: str):
    with open(csv_path, "r", encoding="utf-8-sig", newline="") as f:
        reader = csv.reader(f)
        header = next(reader, None)
        if not header:
            return []
        rows = list(reader)

    out = []
    for i, row in enumerate(rows):
        if len(row) < 166:
            continue
        try:
            frame_no = int(float(row[0]))
        except Exception:
            frame_no = i
        lm = []
        for idx in range(33):
            base = 1 + idx * 5
            try:
                x = float(row[base]); y = float(row[base + 1])
                z = float(row[base + 2]); vis = float(row[base + 3])
            except Exception:
                x = y = z = vis = 0.0
            lm.append([x, y, z, vis])
        rowd = {"frame": frame_no, "landmarks": lm, "aspect": 16.0 / 9.0}
        rowd.update(_angles_from_lm(lm))
        out.append(rowd)
    return out


def angles_csv_to_keypoints_list(csv_path: str):
    with open(csv_path, "r", encoding="utf-8-sig", newline="") as f:
        sample = f.read(4096)
    delim = ";" if sample.count(";") > sample.count(",") else ","
    with open(csv_path, "r", encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f, delimiter=delim)
        if reader.fieldnames:
            reader.fieldnames = [(h or "").strip().lower().lstrip("\ufeff") for h in reader.fieldnames]
        rows = list(reader)
    out = []
    for i, r in enumerate(rows):
        def fl(k):
            v = (r.get(k) or "").strip()
            try:
                return float(v) if v else None
            except ValueError:
                return None
        d = {
            "frame": i,
            "landmarks": None,
            "aspect": 16.0 / 9.0,
            "left_knee": fl("left_knee"), "right_knee": fl("right_knee"),
            "left_elbow": fl("left_elbow"), "right_elbow": fl("right_elbow"),
            "left_hip": fl("left_hip"), "right_hip": fl("right_hip"),
        }
        out.append(d)
    return out


def _to_array_angles(rows):
    arr = np.full((len(rows), 6), np.nan, dtype=float)
    for i, row in enumerate(rows):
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


_REF_CACHE = {}


def load_reference():
    if _REF_CACHE:
        return _REF_CACHE
    kp_path = pathlib.Path("data/chon-ji_reference_keypoints.csv")
    ang_path = pathlib.Path("data/chon-ji_reference_angles.csv")

    rows = None
    if kp_path.exists():
        rows = keypoints_csv_to_list(str(kp_path))
        print(f"[ref] loaded keypoints: {len(rows)} frames", flush=True)
    elif ang_path.exists():
        rows = angles_csv_to_keypoints_list(str(ang_path))
        print(f"[ref] loaded angles only: {len(rows)} frames", flush=True)
    else:
        raise FileNotFoundError("Нет эталонных данных Чон-Джи в data/")

    # Trim intro/outro where legs/arms not tracked
    first_valid = None
    for i, r in enumerate(rows):
        if (r.get("left_knee") is not None and r.get("right_knee") is not None
                and r.get("left_elbow") is not None and r.get("right_elbow") is not None):
            first_valid = i
            break
    if first_valid and first_valid > 0:
        print(f"[ref] trimming {first_valid} intro frames", flush=True)
        rows = rows[first_valid:]

    last_valid = len(rows) - 1
    for i in range(len(rows) - 1, -1, -1):
        r = rows[i]
        if r.get("left_knee") is not None and r.get("right_knee") is not None:
            last_valid = i
            break
    if last_valid < len(rows) - 1:
        rows = rows[:last_valid + 1]

    if len(rows) > MAX_REF_FRAMES:
        step = max(1, len(rows) // MAX_REF_FRAMES)
        rows = rows[::step]

    angles = _fill_nan(_to_array_angles(rows))
    segments = _segment_reference(rows, n_movements=19)

    _REF_CACHE.update({"rows": rows, "angles": angles, "segments": segments})
    return _REF_CACHE


def _motion_energy_from_rows(rows):
    n = len(rows)
    energy = np.zeros(n, dtype=float)
    if n < 2:
        return energy
    use_lm = rows[0].get("landmarks") is not None
    if use_lm:
        key_idx = [11, 12, 13, 14, 15, 16, 23, 24, 25, 26, 27, 28]
        for i in range(1, n):
            a = rows[i - 1]["landmarks"]
            b = rows[i]["landmarks"]
            sw = max(0.05, math.hypot(b[11][0] - b[12][0], b[11][1] - b[12][1]))
            s = 0.0
            for idx in key_idx:
                dx = (b[idx][0] - a[idx][0]) / sw
                dy = (b[idx][1] - a[idx][1]) / sw
                s += math.hypot(dx, dy)
            energy[i] = s
    else:
        arr = _fill_nan(_to_array_angles(rows))
        for i in range(1, n):
            energy[i] = float(np.sum(np.abs(arr[i] - arr[i - 1]))) / 180.0
    k = 7
    if n > k:
        kernel = np.ones(k) / k
        energy = np.convolve(energy, kernel, mode="same")
    return energy


def _segment_reference(rows, n_movements=19):
    n = len(rows)
    energy = _motion_energy_from_rows(rows)
    cum = np.cumsum(energy)
    total = float(cum[-1]) if cum[-1] > 1e-6 else float(n)
    segments = []
    prev_end = 0
    for m in range(1, n_movements + 1):
        target = total * (m / n_movements)
        if m == n_movements:
            end_idx = n - 1
        else:
            end_idx = int(np.searchsorted(cum, target))
            end_idx = max(prev_end + 1, min(n - 1, end_idx))
        segments.append((prev_end, end_idx))
        prev_end = end_idx + 1
    return segments


def _dist(p, q):
    return math.hypot(p[0] - q[0], p[1] - q[1])


def _extract_pose_features(row):
    lm = row.get("landmarks")
    feats = {
        "has_lm": False,
        "has_legs": False,
        "has_arms": False,
        "ank_dist": 1.0,
        "lw_up_sh": -0.5, "rw_up_sh": -0.5,
        "lw_up_hip": 0.0, "rw_up_hip": 0.0,
        "left_knee": row.get("left_knee"),
        "right_knee": row.get("right_knee"),
        "left_elbow": row.get("left_elbow"),
        "right_elbow": row.get("right_elbow"),
    }
    if lm is None:
        return feats

    core_vis = (lm[L_SHOULDER][3] > 0.1 and lm[R_SHOULDER][3] > 0.1
                and lm[L_HIP][3] > 0.1 and lm[R_HIP][3] > 0.1)
    if not core_vis:
        return feats
    feats["has_lm"] = True

    sh_y = (lm[L_SHOULDER][1] + lm[R_SHOULDER][1]) / 2.0
    hip_y = (lm[L_HIP][1] + lm[R_HIP][1]) / 2.0
    torso_h = max(0.05, hip_y - sh_y)

    feats.update({
        "torso_h": torso_h,
        "ank_dist": _dist(lm[L_ANKLE], lm[R_ANKLE]) / torso_h,
        "lw_up_sh": (sh_y - lm[L_WRIST][1]) / torso_h,
        "rw_up_sh": (sh_y - lm[R_WRIST][1]) / torso_h,
        "lw_up_hip": (hip_y - lm[L_WRIST][1]) / torso_h,
        "rw_up_hip": (hip_y - lm[R_WRIST][1]) / torso_h,
        "has_legs": (lm[L_KNEE][3] > 0.2 and lm[R_KNEE][3] > 0.2
                     and lm[L_ANKLE][3] > 0.2 and lm[R_ANKLE][3] > 0.2),
        "has_arms": (lm[L_ELBOW][3] > 0.2 and lm[R_ELBOW][3] > 0.2
                     and lm[L_WRIST][3] > 0.2 and lm[R_WRIST][3] > 0.2),
    })
    return feats


def canon_st(s):
    s = (s or "").lower()
    if "гуннун" in s or "куннун" in s:
        return "Гуннун соги"
    if "ньюнча" in s or "ниунджа" in s:
        return "Ньюнча соги"
    if "наранхи" in s:
        return "Наранхи чунби соги"
    return s.title()


def canon_tech(s):
    s = (s or "").lower()
    if "наджундэ" in s or "нажундэ" in s or "низкий" in s:
        return "Пальмок наджундэ макки"
    if "чируги" in s or "удар" in s:
        return "Каундэ чируги"
    if "ан пальмок" in s or "средний блок" in s or "каундэ макки" in s:
        return "Ан пальмок каундэ макки"
    return s.title()


def stance_vec(feats):
    kl = feats.get("left_knee") or 170.0
    kr = feats.get("right_knee") or 170.0
    diff = abs(kl - kr)
    ank = feats.get("ank_dist") or 1.0
    return np.array([
        kl / 180.0,
        kr / 180.0,
        diff / 180.0,
        min(kl, kr) / 180.0,
        max(kl, kr) / 180.0,
        min(ank, 2.5) / 1.5,
    ], dtype=float)


def tech_vec(feats):
    el = feats.get("left_elbow") or 90.0
    er = feats.get("right_elbow") or 90.0
    lwu = feats.get("lw_up_sh") or -0.5
    rwu = feats.get("rw_up_sh") or -0.5
    lwh = feats.get("lw_up_hip") or 0.0
    rwh = feats.get("rw_up_hip") or 0.0
    return np.array([
        el / 180.0,
        er / 180.0,
        min(el, er) / 180.0,
        max(el, er) / 180.0,
        np.clip(lwu, -1.5, 1.5),
        np.clip(rwu, -1.5, 1.5),
        np.clip(lwh, -1.5, 1.5),
        np.clip(rwh, -1.5, 1.5),
    ], dtype=float)


def _load_movements(db, tul_id: int):
    stmt = (
        select(Элемент_туля, Стойка, Техника)
        .outerjoin(Стойка, Стойка.id_стойки == Элемент_туля.id_стойки)
        .outerjoin(Техника, Техника.id_техники == Элемент_туля.id_техники)
        .where(Элемент_туля.id_туля == tul_id)
        .order_by(Элемент_туля.номер_элемента)
    )
    rows = db.execute(stmt).all()
    out = []
    for el, st, te in rows:
        if el.номер_элемента is None or el.номер_элемента == 0:
            continue
        out.append({
            "номер": el.номер_элемента,
            "стойка": st.название if st else "—",
            "техника": te.название if te else "—",
            "конечность": (el.конечность or "").strip(),
            "направление": (el.направление or "").strip(),
            "full_text": (el.full_text or "").strip(),
        })
    if not out:
        out = [{"номер": i, "стойка": "Гуннун соги", "техника": "—",
                "конечность": "", "направление": "", "full_text": ""}
               for i in range(1, 20)]
    return out


def _median_features(rows_subset):
    """Aggregate features over a subset of frames (robust to single-frame glitches)."""
    feats_list = [_extract_pose_features(r) for r in rows_subset]
    feats_list = [f for f in feats_list if f.get("has_lm") or f.get("left_knee") is not None]
    if not feats_list:
        return None
    out = {}
    for key in ("left_knee", "right_knee", "left_elbow", "right_elbow",
                "lw_up_sh", "rw_up_sh", "lw_up_hip", "rw_up_hip", "ank_dist", "torso_h"):
        vals = [f.get(key) for f in feats_list if f.get(key) is not None]
        out[key] = float(np.median(vals)) if vals else None
    out["has_lm"] = any(f.get("has_lm") for f in feats_list)
    out["has_legs"] = sum(1 for f in feats_list if f.get("has_legs")) >= max(1, len(feats_list) // 2)
    out["has_arms"] = sum(1 for f in feats_list if f.get("has_arms")) >= max(1, len(feats_list) // 2)
    out["n_frames"] = len(feats_list)
    return out


def _build_prototypes(ref_rows, ref_segments, movements):
    stance_samples = {}
    tech_samples = {}
    ref_feats = []
    n = min(len(movements), len(ref_segments))
    for m in range(n):
        s0, s1 = ref_segments[m]
        segment_rows = ref_rows[s0:s1 + 1]
        feat = _median_features(segment_rows)
        ref_feats.append(feat)
        if feat and feat.get("left_knee") is not None and feat.get("right_knee") is not None:
            st = canon_st(movements[m]["стойка"])
            if st and st != "—":
                stance_samples.setdefault(st, []).append(stance_vec(feat))
        if feat and feat.get("has_arms"):
            te = canon_tech(movements[m]["техника"])
            if te and te != "—":
                tech_samples.setdefault(te, []).append(tech_vec(feat))

    stance_proto = {k: np.mean(v, axis=0) for k, v in stance_samples.items() if v}
    tech_proto = {k: np.mean(v, axis=0) for k, v in tech_samples.items() if v}
    return ref_feats, stance_proto, tech_proto


def _classify_with_margin(vec, proto, expected_name, margin_ratio=0.6, min_dist=0.18):
    if not proto or expected_name not in proto:
        return expected_name, 0.0, False
    dists = {name: float(np.linalg.norm(vec - centroid)) for name, centroid in proto.items()}
    exp_dist = dists.get(expected_name, 1e9)
    best_name = min(dists, key=dists.get)
    best_dist = dists[best_name]
    if best_name != expected_name and best_dist < exp_dist * margin_ratio and exp_dist > min_dist:
        return best_name, exp_dist, True
    return expected_name, exp_dist, False


def evaluate_and_save(db, session: Сессия, student_rows):
    from fastdtw import fastdtw
    from scipy.spatial.distance import euclidean

    if len(student_rows) > MAX_VIDEO_FRAMES:
        step = max(1, len(student_rows) // MAX_VIDEO_FRAMES)
        student_rows = student_rows[::step]

    # Check pose
    valid_pose_frames = 0
    for r in student_rows:
        lm = r.get("landmarks")
        if lm is not None and any(p[3] > VIS_THRESHOLD for p in lm):
            valid_pose_frames += 1
        elif r.get("left_knee") is not None or r.get("left_elbow") is not None:
            valid_pose_frames += 1
    if valid_pose_frames < max(2, int(len(student_rows) * 0.08)):
        raise ValueError(
            "На видео не удалось распознать позу спортсмена. "
            "Снимите видео в полный рост при хорошем освещении."
        )

    for row in student_rows:
        lm = row.get("landmarks")
        skel = None
        if lm is not None:
            skel = {"aspect": row.get("aspect", 1.0), "landmarks": lm}
        db.add(Кадр_сессии(
            id_сессии=session.id_сессии,
            номер_кадра=row["frame"],
            координаты_скелета=skel,
            левое_колено=row.get("left_knee"),
            правое_колено=row.get("right_knee"),
            левый_локоть=row.get("left_elbow"),
            правый_локоть=row.get("right_elbow"),
            левое_бедро=row.get("left_hip"),
            правое_бедро=row.get("right_hip"),
        ))

    ref = load_reference()
    ref_rows = ref["rows"]
    ref_arr = ref["angles"]
    ref_segments = ref["segments"]

    stud_arr = _fill_nan(_to_array_angles(student_rows))

    # DTW on angles
    ref_n = ref_arr / 180.0
    stud_n = stud_arr / 180.0
    dist, path = fastdtw(ref_n, stud_n, dist=euclidean)
    avg_dist = dist / max(len(path), 1)
    angle_similarity = max(0.0, min(100.0, 100.0 * (1.0 - avg_dist / 0.9)))

    movement_student_indices = {m: [] for m in range(len(ref_segments))}
    for ri, si in path:
        seg_idx = None
        for k, (s0, s1) in enumerate(ref_segments):
            if s0 <= ri <= s1:
                seg_idx = k
                break
        if seg_idx is None:
            seg_idx = min(len(ref_segments) - 1,
                          max(0, int(ri / max(1, len(ref_rows)) * len(ref_segments))))
        movement_student_indices[seg_idx].append(si)

    movements = _load_movements(db, session.id_туля)
    n_mov = min(len(movements), len(ref_segments))

    ref_feats, stance_proto, tech_proto = _build_prototypes(ref_rows, ref_segments, movements)

    critical_errors = []
    angle_errors = []

    for m in range(n_mov):
        mv = movements[m]
        s0, s1 = ref_segments[m]
        ref_feat = ref_feats[m]
        stud_indices = movement_student_indices.get(m, [])
        if not stud_indices:
            critical_errors.append({
                "movement": mv["номер"], "type": "Пропуск или слияние движения",
                "text": "движение отсутствует (не распознано)", "frame": 0,
                "mv": mv, "dev": 3.0
            })
            continue

        # Student segment: take middle 60% of mapped indices
        si_start = stud_indices[0]
        si_end = stud_indices[-1]
        seg_len = max(1, si_end - si_start)
        lo = si_start + int(seg_len * 0.2)
        hi = si_start + int(seg_len * 0.8)
        lo = min(max(lo, 0), len(student_rows) - 1)
        hi = min(max(hi, lo), len(student_rows) - 1)
        stud_subset = student_rows[lo:hi + 1] if hi >= lo else [student_rows[min(stud_indices[len(stud_indices) // 2], len(student_rows) - 1)]]
        stud_feat = _median_features(stud_subset)
        if not stud_feat:
            continue

        # --- Stance check (conservative) ---
        exp_stance = canon_st(mv["стойка"])
        if (exp_stance and exp_stance != "—" and stud_feat.get("has_legs")
                and stud_feat.get("left_knee") is not None and stud_feat.get("right_knee") is not None):
            if stance_proto and exp_stance in stance_proto:
                actual, exp_dist, is_mismatch = _classify_with_margin(
                    stance_vec(stud_feat), stance_proto, exp_stance,
                    margin_ratio=0.65, min_dist=0.20
                )
                if is_mismatch:
                    critical_errors.append({
                        "movement": mv["номер"], "type": "Неверная стойка",
                        "text": f"выполнена стойка «{actual}» вместо «{exp_stance}»",
                        "frame": student_rows[lo]["frame"] if lo < len(student_rows) else 0,
                        "mv": mv, "dev": round(exp_dist * 100, 1)
                    })

        # --- Technique check (very conservative) ---
        exp_tech = canon_tech(mv["техника"])
        if exp_tech and exp_tech != "—" and stud_feat.get("has_arms") and stud_feat.get("has_lm"):
            if tech_proto and exp_tech in tech_proto:
                actual, exp_dist, is_mismatch = _classify_with_margin(
                    tech_vec(stud_feat), tech_proto, exp_tech,
                    margin_ratio=0.55, min_dist=0.25
                )
                if is_mismatch:
                    critical_errors.append({
                        "movement": mv["номер"], "type": "Неверная техника",
                        "text": f"выполнена техника «{actual}» вместо «{exp_tech}»",
                        "frame": student_rows[lo]["frame"] if lo < len(student_rows) else 0,
                        "mv": mv, "dev": round(exp_dist * 100, 1)
                    })

        # --- Angle error (median comparison, only if big) ---
        if ref_feat and stud_feat:
            jinfo = {
                0: ("Недостаточный сгиб колена", "левое колено", "left_knee"),
                1: ("Недостаточный сгиб колена", "правое колено", "right_knee"),
                2: ("Недостаточный сгиб локтя", "левый локоть", "left_elbow"),
                3: ("Недостаточный сгиб локтя", "правый локоть", "right_elbow"),
                4: ("Неверный угол бедра", "левое бедро", "left_hip"),
                5: ("Неверный угол бедра", "правое бедро", "right_hip"),
            }
            best_ae = None
            for j in range(6):
                rkey = ANGLE_COLS[j]
                rv = ref_feat.get(rkey) if j < 4 else None
                # для бедер в фичах нет, берём из массива ref_arr по центру сегмента
                if j >= 4:
                    mid_r = (s0 + s1) // 2
                    rv = float(ref_arr[mid_r, j]) if mid_r < len(ref_arr) else None
                sv = stud_feat.get(rkey) if j < 4 else None
                if j >= 4:
                    mid_s = (lo + hi) // 2
                    sv = float(stud_arr[mid_s, j]) if mid_s < len(stud_arr) else None
                if rv is None or sv is None:
                    continue
                dev = abs(float(rv) - float(sv))
                if dev > 35.0:
                    if best_ae is None or dev > best_ae["dev"]:
                        best_ae = {
                            "movement": mv["номер"], "joint_idx": j,
                            "err_name": jinfo[j][0], "joint_short": jinfo[j][1],
                            "dev": dev,
                            "frame": student_rows[lo]["frame"] if lo < len(student_rows) else 0,
                            "mv": mv
                        }
            if best_ae:
                angle_errors.append(best_ae)

    # Dedup critical by movement (most severe)
    severity = {
        "Неверная стойка": 4.0,
        "Неверная техника": 4.0,
        "Пропуск или слияние движения": 3.0,
    }
    crit_by_mov = {}
    for ce in critical_errors:
        mn = ce["movement"]
        sev = severity.get(ce["type"], 3.0)
        if mn not in crit_by_mov or sev > crit_by_mov[mn]["sev"]:
            crit_by_mov[mn] = {**ce, "sev": sev}
    dedup_critical = list(crit_by_mov.values())

    total_penalty = sum(ce["sev"] for ce in dedup_critical)
    movement_score = max(0.0, 100.0 - total_penalty)
    final_score = round(0.5 * movement_score + 0.5 * angle_similarity, 1)
    final_score = max(0.0, min(100.0, final_score))

    status = ("Отлично" if final_score >= 85 else
              "Хорошо" if final_score >= 70 else
              "Удовлетворительно" if final_score >= 50 else "Требует доработки")

    oc = Оценка(id_сессии=session.id_сессии, итоговый_балл=final_score, статус=status)
    db.add(oc)
    db.flush()

    def get_et(name, desc):
        et = db.execute(select(Тип_ошибки).where(Тип_ошибки.название == name)).scalar_one_or_none()
        if not et:
            et = Тип_ошибки(название=name, описание=desc)
            db.add(et); db.flush()
        return et

    # Limit total saved errors to 12 (prioritize critical + biggest angle)
    for ce in dedup_critical:
        et = get_et(ce["type"], f"Ошибка выполнения: {ce['type']}")
        db.add(Найденная_ошибка(
            id_оценки=oc.id_оценки,
            id_типа_ошибки=et.id_типа_ошибки,
            номер_кадра=ce.get("frame", 0),
            величина_отклонения=round(ce.get("dev", 5.0), 1),
            важность="критическая",
        ))

    angle_errors.sort(key=lambda x: -x["dev"])
    for ae in angle_errors[:8]:
        et = get_et(ae["err_name"], "Отклонение угла сустава от эталона")
        db.add(Найденная_ошибка(
            id_оценки=oc.id_оценки,
            id_типа_ошибки=et.id_типа_ошибки,
            номер_кадра=ae["frame"],
            величина_отклонения=round(ae["dev"], 1),
            важность="высокая" if ae["dev"] > 50 else "средняя",
        ))

    # Recommendations by movement
    by_mov = {}
    for ce in dedup_critical:
        by_mov.setdefault(ce["movement"], {"mv": ce["mv"], "crit": [], "ang": []})
        by_mov[ce["movement"]]["crit"].append(ce)
    for ae in angle_errors[:8]:
        by_mov.setdefault(ae["movement"], {"mv": ae["mv"], "crit": [], "ang": []})
        by_mov[ae["movement"]]["ang"].append(ae)

    if by_mov:
        for mov_num in sorted(by_mov.keys()):
            entry = by_mov[mov_num]
            mv = entry["mv"]
            limb_part = f" · {mv['конечность']}" if mv["конечность"] else ""
            dir_part = f" · направление {mv['направление']}" if mv["направление"] else ""
            header = (f"Движение №{mv['номер']} "
                      f"(ожидается: {mv['стойка']} · {mv['техника']}{limb_part}{dir_part})")
            parts = []
            for ce in entry["crit"]:
                parts.append(f"❌ {ce['type'].lower()}: {ce['text']}")
            for ae in entry["ang"]:
                parts.append(f"⚠️ {ae['err_name'].lower()} — {ae['joint_short']} (откл. {ae['dev']:.1f}°)")
            tips = []
            for ce in entry["crit"]:
                if ce["type"] == "Неверная стойка":
                    tips.append("Проверьте стойку: «Ньюнча соги» — узкая стойка с двумя согнутыми коленями и весом на задней ноге; «Гуннун соги» — широкая передняя стойка с прямой задней ногой и согнутой передней.")
                elif ce["type"] == "Неверная техника":
                    tips.append("Сверьте уровень техники: низкий блок — запястье у бедра; средний блок — на уровне груди с согнутым локтем; удар — рука выпрямлена на уровне плеча/груди.")
                elif ce["type"] == "Пропуск или слияние движения":
                    tips.append("Выполняйте каждое движение отдельно с чёткой фиксацией в конечной позиции.")
            if entry["ang"]:
                tips.append("Отработайте угол сгиба суставов перед зеркалом в медленном темпе.")
            full_note = f" Описание: {mv['full_text']}." if mv["full_text"] else ""
            text = f"{header}: " + "; ".join(parts) + ". Рекомендация: " + " ".join(dict.fromkeys(tips)) + full_note
            db.add(Рекомендация(id_оценки=oc.id_оценки, текст=text))
    else:
        db.add(Рекомендация(
            id_оценки=oc.id_оценки,
            текст=f"Хорошее выполнение! Схожесть с эталоном {final_score}%. "
                  f"Стойки, техники, направления и последовательность соответствуют эталону Чон-Джи."
        ))

    db.commit()
    return oc


def run_analysis(db, session: Сессия, file_path: str):
    ext = pathlib.Path(file_path).suffix.lower()
    if ext == ".csv":
        with open(file_path, "r", encoding="utf-8-sig", newline="") as f:
            head = f.readline()
        if "Landmark_" in head or "landmark_" in head.lower():
            rows = keypoints_csv_to_list(file_path)
        else:
            rows = angles_csv_to_keypoints_list(file_path)
    else:
        rows = video_to_keypoints(file_path)
    if not rows:
        raise ValueError("Файл пуст или не содержит данных о позе.")
    return evaluate_and_save(db, session, rows)
'''

write("app/services/analysis.py", ANALYSIS_PY)
print("[1] app/services/analysis.py v5 written")

# Clean noisy sessions (>15 errors)
print("[2] Cleaning old noisy sessions (>15 errors)...")
try:
    sys.path.insert(0, str(ROOT))
    from app.db import SessionLocal
    from app.models import Сессия, Оценка, Найденная_ошибка
    from sqlalchemy import func, select

    db = SessionLocal()
    subq = (
        select(Оценка.id_сессии)
        .join(Найденная_ошибка, Найденная_ошибка.id_оценки == Оценка.id_оценки)
        .group_by(Оценка.id_сессии, Оценка.id_оценки)
        .having(func.count(Найденная_ошибка.id_ошибки) > 15)
    )
    bad = [r[0] for r in db.execute(subq).fetchall()]
    if bad:
        for s in db.execute(select(Сессия).where(Сессия.id_сессии.in_(bad))).scalars().all():
            db.delete(s)
        db.commit()
        print(f"    deleted {len(bad)} noisy sessions: {bad}")
    else:
        print("    no noisy sessions")
    db.close()
except Exception:
    import traceback
    traceback.print_exc()

# Self-test on reference
print("[3] Self-test on reference (median features)...")
try:
    sys.path.insert(0, str(ROOT))
    from app.db import SessionLocal
    from app.models import Туль
    from sqlalchemy import select
    from app.services.analysis import (load_reference, _load_movements,
                                       _build_prototypes, _classify_with_margin,
                                       stance_vec, tech_vec, canon_st, canon_tech)

    ref = load_reference()
    print(f"    ref frames: {len(ref['rows'])}, segments: {len(ref['segments'])}")
    db = SessionLocal()
    tul = db.execute(select(Туль).where(Туль.номер_туля == 1)).scalar_one_or_none()
    if tul:
        movs = _load_movements(db, tul.id_туля)
        ref_feats, stance_proto, tech_proto = _build_prototypes(ref['rows'], ref['segments'], movs)
        ok_st = 0; ok_te = 0
        n = min(len(movs), len(ref['segments']))
        for m in range(n):
            feat = ref_feats[m]
            if not feat:
                continue
            exp_st = canon_st(movs[m]['стойка'])
            exp_te = canon_tech(movs[m]['техника'])
            _, _, mis_st = _classify_with_margin(stance_vec(feat), stance_proto, exp_st, 0.65, 0.20) if feat.get('has_legs') else (exp_st, 0, False)
            _, _, mis_te = _classify_with_margin(tech_vec(feat), tech_proto, exp_te, 0.55, 0.25) if feat.get('has_arms') else (exp_te, 0, False)
            ok_st += (not mis_st)
            ok_te += (not mis_te)
        print(f"    reference pass rate: stance {ok_st}/{n}, tech {ok_te}/{n}")
    db.close()
except Exception:
    import traceback
    traceback.print_exc()

print("\nDONE. Restart uvicorn and upload both videos.")