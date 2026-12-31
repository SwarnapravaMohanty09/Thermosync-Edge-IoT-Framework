#!/usr/bin/env python3
"""
THERMOSYSC live activity + posture-aware fall demo for Arduino UNO Q.

Receives JPEG frames from laptop on TCP/5000, runs YOLOv8n-Pose + the
pretrained posture/fall ONNX models, then sends annotated JPEG frames back
over the same TCP connection so the laptop can display the AI view.

IMPORTANT:
- This is a research/demo aid, not a medical or emergency-response device.
- The currently measured YOLO speed is about 2 FPS. Therefore:
    * posture window (30 samples) spans about 15 seconds;
    * fall window (60 samples) spans about 30 seconds.
  These windows are much slower than the repository's nominal 30/60-frame
  timing. The rapid downward-motion trigger is a prototype heuristic and can
  confuse fast bending/sitting with a fall; local validation is required.
- "SLEEP-LIKE / LYING" means bed-like posture + low visible movement; it
  does not establish that the person is asleep.
- The first/most stable large person box is tracked; no wearable-ID pairing
  or multi-person identity verification is implemented yet.
"""

import json
import os
import socket
import struct
import sys
import time
from collections import deque
from pathlib import Path

import cv2
import numpy as np
import onnxruntime as ort

LAPTOP_IP = os.environ.get("THERMOSYNC_LAPTOP_IP", "192.168.64.63")
PORT = int(os.environ.get("THERMOSYNC_PORT", "5000"))
MODEL_DIR = Path(os.environ.get("THERMOSYNC_MODEL_DIR", str(Path.home() / "thermosysc_models")))

YOLO_MODEL = MODEL_DIR / "yolov8n-pose-320.onnx"
POSTURE_MODEL = MODEL_DIR / "posture_classifier.onnx"
FALL_MODELS = {
    "standing": MODEL_DIR / "standing_fall_model.onnx",
    "chair": MODEL_DIR / "chair_fall_model.onnx",
    "bed": MODEL_DIR / "bed_fall_model.onnx",
}
SCALERS = {
    "posture": MODEL_DIR / "posture_scaler.json",
    "standing": MODEL_DIR / "standing_scaler.json",
    "chair": MODEL_DIR / "chair_scaler.json",
    "bed": MODEL_DIR / "bed_scaler.json",
}

INPUT_SIZE = 320
MAX_FRAME_BYTES = 8 * 1024 * 1024
PERSON_CONF = 0.35
NMS_IOU = 0.45
KEYPOINT_CONF_DRAW = 0.35
KEYPOINT_CONF_VALID = 0.20
REPORT_EVERY_SEC = 5.0
ANNOTATED_JPEG_QUALITY = 58

POSTURE_SEQUENCE = 30
FALL_SEQUENCE = 60
POSTURE_CLASSES = ("standing", "chair", "bed")
FALL_THRESHOLDS = {"standing": 0.25, "chair": 0.22, "bed": 0.22}
FALL_CONFIRM_WINDOWS = 2

# Fast downward-motion heuristic: downward hip displacement per second,
# expressed in person-box heights. This is a prototype threshold.
FALL_MIN_HIP_DROP_BODY = 0.12
FALL_MIN_VERTICAL_SPEED = 0.45
FALL_MIN_TORSO_ANGLE = 45.0
FALL_MAX_SAMPLE_GAP = 1.5

POSTURE_INDICES = [5, 6, 7, 8, 11, 12, 13, 14, 15, 16]
FALL_INDICES = [5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16]

SKELETON = [
    (5, 6), (5, 7), (7, 9), (6, 8), (8, 10),
    (5, 11), (6, 12), (11, 12), (11, 13), (13, 15),
    (12, 14), (14, 16), (0, 1), (0, 2), (1, 3),
    (2, 4), (3, 5), (4, 6),
]


def recv_exact(sock: socket.socket, count: int) -> bytes:
    data = bytearray()
    while len(data) < count:
        chunk = sock.recv(count - len(data))
        if not chunk:
            raise ConnectionError("Laptop closed the webcam stream.")
        data.extend(chunk)
    return bytes(data)


def receive_jpeg(sock: socket.socket):
    (size,) = struct.unpack("!I", recv_exact(sock, 4))
    if size <= 0 or size > MAX_FRAME_BYTES:
        raise ValueError(f"Invalid incoming JPEG size: {size}")
    jpg = recv_exact(sock, size)
    arr = np.frombuffer(jpg, dtype=np.uint8)
    frame = cv2.imdecode(arr, cv2.IMREAD_COLOR)
    if frame is None:
        raise ValueError("Could not decode incoming webcam JPEG.")
    return frame


def send_jpeg(sock: socket.socket, frame: np.ndarray):
    ok, encoded = cv2.imencode(
        ".jpg", frame,
        [int(cv2.IMWRITE_JPEG_QUALITY), ANNOTATED_JPEG_QUALITY],
    )
    if not ok:
        return
    payload = encoded.tobytes()
    sock.sendall(struct.pack("!I", len(payload)))
    sock.sendall(payload)


def letterbox(image: np.ndarray, size: int):
    h, w = image.shape[:2]
    scale = min(size / w, size / h)
    nw, nh = int(round(w * scale)), int(round(h * scale))
    resized = cv2.resize(image, (nw, nh), interpolation=cv2.INTER_LINEAR)
    pad_x = (size - nw) / 2.0
    pad_y = (size - nh) / 2.0
    left = int(round(pad_x - 0.1))
    right = int(round(pad_x + 0.1))
    top = int(round(pad_y - 0.1))
    bottom = int(round(pad_y + 0.1))
    padded = cv2.copyMakeBorder(
        resized, top, bottom, left, right,
        cv2.BORDER_CONSTANT, value=(114, 114, 114)
    )
    return padded, scale, left, top


def make_yolo_input(frame: np.ndarray):
    padded, scale, pad_x, pad_y = letterbox(frame, INPUT_SIZE)
    rgb = cv2.cvtColor(padded, cv2.COLOR_BGR2RGB)
    tensor = rgb.transpose(2, 0, 1)[None].astype(np.float32) / 255.0
    return np.ascontiguousarray(tensor), scale, pad_x, pad_y


def box_iou(a, b):
    ax1, ay1, ax2, ay2 = a
    bx1, by1, bx2, by2 = b
    ix1, iy1 = max(ax1, bx1), max(ay1, by1)
    ix2, iy2 = min(ax2, bx2), min(ay2, by2)
    iw, ih = max(0, ix2 - ix1), max(0, iy2 - iy1)
    inter = iw * ih
    area_a = max(0, ax2 - ax1) * max(0, ay2 - ay1)
    area_b = max(0, bx2 - bx1) * max(0, by2 - by1)
    return inter / max(area_a + area_b - inter, 1e-6)


def decode_people(raw_output, frame_shape, scale, pad_x, pad_y):
    """Decode Ultralytics YOLOv8-pose output [1,56,3549] into people."""
    pred = np.asarray(raw_output)[0].T
    if pred.ndim != 2 or pred.shape[1] != 56:
        raise ValueError(f"Unexpected pose output shape {np.asarray(raw_output).shape}")

    candidates = pred[pred[:, 4] >= PERSON_CONF]
    if candidates.size == 0:
        return []

    boxes_nms, scores = [], []
    for row in candidates:
        cx, cy, bw, bh = row[:4]
        boxes_nms.append([
            int(round(cx - bw / 2)), int(round(cy - bh / 2)),
            int(round(bw)), int(round(bh))
        ])
        scores.append(float(row[4]))

    keep = cv2.dnn.NMSBoxes(boxes_nms, scores, PERSON_CONF, NMS_IOU)
    if keep is None or len(keep) == 0:
        return []
    keep = np.asarray(keep).reshape(-1).tolist()

    h, w = frame_shape[:2]
    people = []
    for idx in keep:
        row = candidates[idx]
        cx, cy, bw, bh = row[:4]
        x1 = int(round((cx - bw / 2 - pad_x) / scale))
        y1 = int(round((cy - bh / 2 - pad_y) / scale))
        x2 = int(round((cx + bw / 2 - pad_x) / scale))
        y2 = int(round((cy + bh / 2 - pad_y) / scale))
        x1, x2 = max(0, min(w - 1, x1)), max(0, min(w - 1, x2))
        y1, y2 = max(0, min(h - 1, y1)), max(0, min(h - 1, y2))
        if x2 <= x1 or y2 <= y1:
            continue

        kp = row[5:56].reshape(17, 3).astype(np.float32).copy()
        kp[:, 0] = (kp[:, 0] - pad_x) / scale
        kp[:, 1] = (kp[:, 1] - pad_y) / scale
        # Clamp points only for overlay; model coordinates remain image-relative.
        kp[:, 0] = np.clip(kp[:, 0], 0, w - 1)
        kp[:, 1] = np.clip(kp[:, 1], 0, h - 1)

        people.append({
            "box": (x1, y1, x2, y2),
            "score": float(row[4]),
            "keypoints": kp,
            "area": (x2 - x1) * (y2 - y1),
        })
    return people


def select_target(people, previous_box):
    if not people:
        return None
    if previous_box is not None:
        ranked = sorted(people, key=lambda p: box_iou(p["box"], previous_box), reverse=True)
        if box_iou(ranked[0]["box"], previous_box) >= 0.05:
            return ranked[0]
    return max(people, key=lambda p: p["area"])


def draw_person(frame, person, label, fall_detected=False):
    x1, y1, x2, y2 = person["box"]
    kp = person["keypoints"]
    # Red bounding box and label make an immediate fall alert easy to notice.
    box_color = (0, 0, 255) if fall_detected else (0, 220, 0)
    cv2.rectangle(frame, (x1, y1), (x2, y2), box_color, 3 if fall_detected else 2)
    cv2.putText(
        frame, label, (x1, max(22, y1 - 8)),
        cv2.FONT_HERSHEY_SIMPLEX, 0.7 if fall_detected else 0.55,
        box_color, 2, cv2.LINE_AA
    )
    for a, b in SKELETON:
        if kp[a, 2] >= KEYPOINT_CONF_DRAW and kp[b, 2] >= KEYPOINT_CONF_DRAW:
            p1 = (int(kp[a, 0]), int(kp[a, 1]))
            p2 = (int(kp[b, 0]), int(kp[b, 1]))
            cv2.line(frame, p1, p2, (255, 180, 0), 2, cv2.LINE_AA)
    for x, y, conf in kp:
        if conf >= KEYPOINT_CONF_DRAW:
            cv2.circle(frame, (int(x), int(y)), 3, (0, 0, 255), -1, cv2.LINE_AA)


def load_scaler(path: Path, expected_features: int):
    obj = json.loads(path.read_text(encoding="utf-8"))
    mean = np.asarray(obj["mean"], dtype=np.float32)
    scale = np.asarray(obj["scale"], dtype=np.float32)
    if mean.shape != (expected_features,) or scale.shape != (expected_features,):
        raise ValueError(f"Scaler dimensions incorrect: {path.name}")
    if not np.all(np.isfinite(mean)) or not np.all(np.isfinite(scale)) or np.any(scale <= 0):
        raise ValueError(f"Invalid scaler values: {path.name}")
    return mean, scale


def make_feature_vector(kp: np.ndarray, indices):
    """
    Match repository's inference preprocessing:
    collect the selected keypoint x/y coordinates, then subtract mid-hip.
    Low-confidence filtering is not applied here because the repository's
    inference.py consumes the detected xy coordinates directly.
    """
    left_hip = kp[11, :2]
    right_hip = kp[12, :2]
    mid_x = float((left_hip[0] + right_hip[0]) / 2.0)
    mid_y = float((left_hip[1] + right_hip[1]) / 2.0)

    coords = []
    for index in indices:
        x, y = float(kp[index, 0]), float(kp[index, 1])
        coords.extend([x - mid_x, y - mid_y])
    return np.asarray(coords, dtype=np.float32), (mid_x, mid_y)


def scale_sequence(sequence, scaler):
    mean, scale = scaler
    arr = np.asarray(sequence, dtype=np.float32)
    return ((arr - mean[None, :]) / scale[None, :]).astype(np.float32)[None, :, :]


def torso_angle_degrees(kp: np.ndarray):
    """Angle from vertical of shoulder-midpoint to hip-midpoint vector."""
    shoulders = (kp[5, :2] + kp[6, :2]) / 2.0
    hips = (kp[11, :2] + kp[12, :2]) / 2.0
    dx = float(shoulders[0] - hips[0])
    dy = float(shoulders[1] - hips[1])
    return float(np.degrees(np.arctan2(abs(dx), max(abs(dy), 1e-5))))


def motion_speed(history, frame_w, frame_h):
    """Return normalized torso/hip center path speed (screen diagonals / sec)."""
    if len(history) < 4:
        return 0.0
    items = list(history)[-5:]
    distance = 0.0
    for prev, cur in zip(items, items[1:]):
        dt = max(cur[0] - prev[0], 1e-3)
        dx = (cur[1] - prev[1]) / max(frame_w, 1)
        dy = (cur[2] - prev[2]) / max(frame_h, 1)
        distance += float(np.hypot(dx, dy))
    elapsed = max(items[-1][0] - items[0][0], 1e-3)
    return distance / elapsed / np.sqrt(2.0)


def classify_activity(posture, posture_conf, angle, speed, low_motion_seconds):
    if posture is None:
        return "ANALYZING POSTURE"
    if posture_conf < 0.55:
        return "POSTURE UNCERTAIN"
    if posture == "chair":
        return "SITTING"
    if posture == "bed":
        if speed < 0.012 and low_motion_seconds >= 8.0:
            return "SLEEP-LIKE / LYING"
        return "LYING / BED POSTURE"
    if angle >= 32.0:
        return "BENDING"
    if speed >= 0.045:
        return "WALKING"
    return "STANDING"


def draw_status(frame, lines):
    fall_detected = any("FALL DETECTED" in line.upper() for line in lines)
    overlay = frame.copy()
    panel_h = min(175, 29 * len(lines) + 18)
    panel_color = (0, 0, 180) if fall_detected else (18, 18, 18)
    cv2.rectangle(overlay, (0, 0), (frame.shape[1], panel_h), panel_color, -1)
    cv2.addWeighted(overlay, 0.82 if fall_detected else 0.72, frame, 0.18 if fall_detected else 0.28, 0, frame)
    y = 31
    for i, text in enumerate(lines):
        color = (255, 255, 255) if fall_detected and i == 0 else ((0, 255, 255) if i == 0 else (245, 245, 245))
        scale = 0.85 if fall_detected and i == 0 else 0.55
        thickness = 3 if fall_detected and i == 0 else 2
        cv2.putText(frame, text, (10, y), cv2.FONT_HERSHEY_SIMPLEX,
                    scale, color, thickness, cv2.LINE_AA)
        y += 27


def create_sessions():
    options = ort.SessionOptions()
    options.intra_op_num_threads = 2
    options.inter_op_num_threads = 1
    options.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL

    required = [YOLO_MODEL, POSTURE_MODEL, *FALL_MODELS.values(), *SCALERS.values()]
    missing = [str(p) for p in required if not p.is_file()]
    if missing:
        raise FileNotFoundError("Missing deployment files:\n" + "\n".join(missing))

    sessions = {
        "pose": ort.InferenceSession(str(YOLO_MODEL), sess_options=options,
                                     providers=["CPUExecutionProvider"]),
        "posture": ort.InferenceSession(str(POSTURE_MODEL), sess_options=options,
                                        providers=["CPUExecutionProvider"]),
    }
    for name, path in FALL_MODELS.items():
        sessions[name] = ort.InferenceSession(str(path), sess_options=options,
                                              providers=["CPUExecutionProvider"])

    scalers = {
        "posture": load_scaler(SCALERS["posture"], 20),
        "standing": load_scaler(SCALERS["standing"], 24),
        "chair": load_scaler(SCALERS["chair"], 24),
        "bed": load_scaler(SCALERS["bed"], 24),
    }
    return sessions, scalers


def main():
    print("=== THERMOSYSC LIVE ACTIVITY + FALL DEMO ===")
    print("Model directory:", MODEL_DIR)
    print("YOLO input:", INPUT_SIZE, "x", INPUT_SIZE)
    print("Posture window:", POSTURE_SEQUENCE, "samples")
    print("Fall window:", FALL_SEQUENCE, "samples")
    print("LOW-LATENCY MODE: 320x320 pose model; input stream is request/response to prevent backlog.")
    print("IMPORTANT: fall model windows were trained at much higher frame rates; at UNO Q speed they are experimental, not an emergency detector.")

    try:
        sessions, scalers = create_sessions()
    except Exception as exc:
        print("MODEL SETUP ERROR:", repr(exc))
        return 1

    pose_input = sessions["pose"].get_inputs()[0].name
    posture_input = sessions["posture"].get_inputs()[0].name
    fall_inputs = {name: sessions[name].get_inputs()[0].name for name in FALL_MODELS}
    print("All five ONNX models loaded on CPU.")
    print("Pose model:", YOLO_MODEL.name, "| input:", INPUT_SIZE, "x", INPUT_SIZE)

    posture_buffer = deque(maxlen=POSTURE_SEQUENCE)
    fall_buffer = deque(maxlen=FALL_SEQUENCE)
    center_history = deque(maxlen=8)

    posture_name = None
    posture_conf = 0.0
    last_posture_eval = 0.0
    last_fall_eval = 0.0
    latest_fall_prob = None
    fall_positive_streak = 0
    fall_model_alarm = False

    prev_box = None
    prev_hip_y = None
    prev_timestamp = None
    prev_torso_angle = 0.0
    heuristic_fall_until = 0.0
    low_motion_since = None
    person_missing_since = None

    frame_count = 0
    infer_total = 0.0
    stats_started = time.perf_counter()
    last_stats = stats_started
    processed_fps = 0.0

    try:
        with socket.create_connection((LAPTOP_IP, PORT), timeout=20) as sock:
            sock.settimeout(60)
            print(f"Connected to laptop {LAPTOP_IP}:{PORT}.")
            print("Laptop will show two windows: raw webcam and AI activity output.")
            print("Request/response streaming enabled: no stale-frame backlog.")
            print("Press Ctrl+C in this terminal to stop.")

            while True:
                frame = receive_jpeg(sock)
                h, w = frame.shape[:2]
                tensor, scale, pad_x, pad_y = make_yolo_input(frame)

                t0 = time.perf_counter()
                raw = sessions["pose"].run(None, {pose_input: tensor})[0]
                people = decode_people(raw, frame.shape, scale, pad_x, pad_y)
                now = time.perf_counter()
                pose_ms = (now - t0) * 1000.0
                frame_count += 1
                infer_total += pose_ms

                annotated = frame.copy()
                current_person = select_target(people, prev_box)
                if len(people) > 1:
                    multi_text = f"MULTIPLE PEOPLE: {len(people)} | TRACKING LARGEST/STABLE BOX"
                else:
                    multi_text = ""

                if current_person is None:
                    if person_missing_since is None:
                        person_missing_since = now
                    draw_status(annotated, [
                        "THERMOSYSC AI | NO PERSON DETECTED",
                        f"Pose inference: {pose_ms:.0f} ms | FPS: {processed_fps:.2f}",
                        "Keep the person fully visible in the webcam frame.",
                    ])
                    # Clear the temporal buffers after a sustained target loss.
                    if now - person_missing_since > 3.0:
                        posture_buffer.clear()
                        fall_buffer.clear()
                        center_history.clear()
                        posture_name = None
                        posture_conf = 0.0
                        latest_fall_prob = None
                        fall_positive_streak = 0
                        fall_model_alarm = False
                        prev_box = None
                        prev_hip_y = None
                        low_motion_since = None
                else:
                    person_missing_since = None
                    kp = current_person["keypoints"]
                    prev_box = current_person["box"]
                    x1, y1, x2, y2 = current_person["box"]

                    posture_vec, hip_center = make_feature_vector(kp, POSTURE_INDICES)
                    fall_vec, _ = make_feature_vector(kp, FALL_INDICES)
                    posture_buffer.append(posture_vec)
                    fall_buffer.append(fall_vec)

                    hip_x, hip_y = hip_center
                    center_history.append((now, hip_x, hip_y))
                    speed = motion_speed(center_history, w, h)
                    angle = torso_angle_degrees(kp)

                    # Rapid downward-motion trigger. The hip's vertical drop is
                    # normalized by the person's detected box height, then divided
                    # by elapsed time. This responds to a fast drop without waiting
                    # for the 60-sample posture-aware model window.
                    body_height = max(y2 - y1, 1)
                    if prev_hip_y is not None and prev_timestamp is not None:
                        dt = max(now - prev_timestamp, 1e-3)
                        hip_drop_body = (hip_y - prev_hip_y) / body_height
                        downward_speed = hip_drop_body / dt  # body-heights per second
                        if (
                            dt <= FALL_MAX_SAMPLE_GAP
                            and hip_drop_body >= FALL_MIN_HIP_DROP_BODY
                            and downward_speed >= FALL_MIN_VERTICAL_SPEED
                            and angle >= FALL_MIN_TORSO_ANGLE
                        ):
                            if now > heuristic_fall_until:
                                print("FALL DETECTED: rapid downward movement detected", flush=True)
                            heuristic_fall_until = now + 5.0
                    else:
                        downward_speed = 0.0
                    prev_hip_y = hip_y
                    prev_timestamp = now

                    if speed < 0.012:
                        if low_motion_since is None:
                            low_motion_since = now
                    else:
                        low_motion_since = None
                    low_motion_seconds = 0.0 if low_motion_since is None else now - low_motion_since

                    # Posture inference: 30 frames, evaluate once per second.
                    if len(posture_buffer) == POSTURE_SEQUENCE and now - last_posture_eval >= 0.9:
                        x = scale_sequence(posture_buffer, scalers["posture"])
                        p = sessions["posture"].run(None, {posture_input: x})[0][0]
                        posture_idx = int(np.argmax(p))
                        posture_name = POSTURE_CLASSES[posture_idx]
                        posture_conf = float(p[posture_idx])
                        last_posture_eval = now

                    activity = classify_activity(
                        posture_name, posture_conf, angle, speed, low_motion_seconds
                    )

                    # Posture-routed fall inference: the repository's classifier
                    # expects 60x24; keep the 60-sample buffer and use the current
                    # posture-specific model. Run about once per second.
                    if (posture_name in FALL_MODELS and
                        len(fall_buffer) == FALL_SEQUENCE and
                        now - last_fall_eval >= 0.9):
                        x_fall = scale_sequence(fall_buffer, scalers[posture_name])
                        fall_out = sessions[posture_name].run(
                            None, {fall_inputs[posture_name]: x_fall}
                        )[0]
                        latest_fall_prob = float(np.asarray(fall_out).reshape(-1)[0])
                        threshold = FALL_THRESHOLDS[posture_name]
                        if latest_fall_prob >= threshold:
                            fall_positive_streak += 1
                        else:
                            fall_positive_streak = 0
                        fall_model_alarm = fall_positive_streak >= FALL_CONFIRM_WINDOWS
                        last_fall_eval = now

                    heuristic_alarm = now <= heuristic_fall_until
                    if heuristic_alarm:
                        main_status = "FALL DETECTED"
                    elif fall_model_alarm:
                        # Keep the pretrained classifier advisory; its temporal
                        # frame rate has not yet been validated on this board.
                        main_status = f"ACTIVITY: {activity}"
                    else:
                        main_status = f"ACTIVITY: {activity}"

                    label = "FALL DETECTED" if heuristic_alarm else f"TARGET | {activity}"
                    draw_person(annotated, current_person, label, fall_detected=heuristic_alarm)

                    fall_text = (
                        "Fall model: warming up "
                        f"{len(fall_buffer)}/{FALL_SEQUENCE} samples"
                        if latest_fall_prob is None else
                        f"Fall model: {latest_fall_prob:.3f} "
                        f"(threshold {FALL_THRESHOLDS.get(posture_name, 0.0):.2f})"
                    )
                    posture_text = (
                        f"Posture: collecting {len(posture_buffer)}/{POSTURE_SEQUENCE}"
                        if posture_name is None else
                        f"Posture: {posture_name.upper()} ({posture_conf:.2f})"
                    )
                    if heuristic_alarm:
                        # Show the requested alert directly; do not wait for
                        # the slower pretrained temporal fall model.
                        lines = [
                            "FALL DETECTED",
                            "Rapid downward movement + torso tilt detected",
                            posture_text,
                            f"YOLO: {pose_ms:.0f} ms | processed FPS: {processed_fps:.2f}",
                        ]
                    else:
                        lines = [
                            f"THERMOSYSC | {main_status}",
                            posture_text,
                            fall_text,
                            f"YOLO: {pose_ms:.0f} ms | processed FPS: {processed_fps:.2f}",
                        ]
                    if multi_text:
                        lines.append(multi_text)
                    if len(fall_buffer) == FALL_SEQUENCE:
                        lines.append(f"WARNING: fall window spans ~{60.0 / max(processed_fps, 0.1):.1f}s at current FPS; experimental.")
                    draw_status(annotated, lines)

                # Send AI-annotated frame back to laptop for live display.
                send_jpeg(sock, annotated)

                if now - last_stats >= REPORT_EVERY_SEC:
                    elapsed = max(now - stats_started, 1e-3)
                    processed_fps = frame_count / elapsed
                    avg_ms = infer_total / max(frame_count, 1)
                    print(
                        f"Frames={frame_count} | persons={len(people)} | "
                        f"avg YOLO={avg_ms:.1f} ms | processed FPS={processed_fps:.2f} | "
                        f"posture={posture_name or 'warming'} | "
                        f"fall_samples={len(fall_buffer)}/{FALL_SEQUENCE}"
                    )
                    # Keep a rolling report interval.
                    frame_count = 0
                    infer_total = 0.0
                    stats_started = now
                    last_stats = now

    except KeyboardInterrupt:
        print("\nStopping ThermoSysc live activity/fall demo.")
    except (OSError, ConnectionError, ValueError) as exc:
        print("STREAM ERROR:", repr(exc))
        return 1
    except Exception as exc:
        print("INFERENCE ERROR:", repr(exc))
        return 1

    return 0


if __name__ == "__main__":
    sys.exit(main())

