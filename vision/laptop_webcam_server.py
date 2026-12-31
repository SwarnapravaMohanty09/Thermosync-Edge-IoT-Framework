#!/usr/bin/env python3
"""
Low-latency laptop webcam sender + AI-result viewer for ThermoSysc.

- Webcam preview is shown locally at camera refresh rate.
- At most ONE frame is in flight to UNO Q, preventing a stale TCP backlog.
- UNO Q sends each annotated frame back on the same connection.
- YOLO inference and model decisions remain on UNO Q.
"""
import os
import socket
import struct
import threading
import time

import cv2
import numpy as np

CAMERA_INDEX = 0
HOST = "0.0.0.0"
PORT = int(os.environ.get("THERMOSYNC_PORT", "5000"))
FRAME_WIDTH = 640
FRAME_HEIGHT = 480
JPEG_QUALITY = 58
MAX_FRAME_BYTES = 8 * 1024 * 1024

WINDOW_RAW = "THERMOSYSC - Raw Webcam"
WINDOW_AI = "THERMOSYSC - LIVE AI (Processed on UNO Q)"


class Shared:
    def __init__(self):
        self.lock = threading.Lock()
        self.ai_frame = None
        self.reader_error = None
        self.received_frames = 0
        self.running = True


def recv_exact(sock, count):
    data = bytearray()
    while len(data) < count:
        chunk = sock.recv(count - len(data))
        if not chunk:
            raise ConnectionError("UNO Q closed the return video stream.")
        data.extend(chunk)
    return bytes(data)


def ai_return_reader(conn, shared):
    try:
        while shared.running:
            (size,) = struct.unpack("!I", recv_exact(conn, 4))
            if size <= 0 or size > MAX_FRAME_BYTES:
                raise ValueError(f"Invalid AI JPEG size: {size}")
            payload = recv_exact(conn, size)
            frame = cv2.imdecode(
                np.frombuffer(payload, dtype=np.uint8), cv2.IMREAD_COLOR
            )
            if frame is not None:
                with shared.lock:
                    shared.ai_frame = frame
                    shared.received_frames += 1
    except Exception as exc:
        with shared.lock:
            if shared.running:
                shared.reader_error = str(exc)


def main():
    camera = cv2.VideoCapture(CAMERA_INDEX, cv2.CAP_DSHOW)
    if not camera.isOpened():
        print(f"ERROR: Cannot open camera index {CAMERA_INDEX}. Check the camera index or reconnect the USB webcam.")
        return 1

    camera.set(cv2.CAP_PROP_FRAME_WIDTH, FRAME_WIDTH)
    camera.set(cv2.CAP_PROP_FRAME_HEIGHT, FRAME_HEIGHT)
    camera.set(cv2.CAP_PROP_BUFFERSIZE, 1)

    server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    shared = Shared()
    conn = None
    sent_frames = 0

    try:
        server.bind((HOST, PORT))
        server.listen(1)
        server.settimeout(0.5)
        print(f"Webcam server listening on {HOST}:{PORT}")
        print("On the UNO Q, set THERMOSYNC_LAPTOP_IP to this laptop's reachable IP address.")
        print("Raw preview runs locally; AI preview updates at UNO Q inference speed.")
        print("Press Q in either window to quit.")

        while True:
            try:
                conn, address = server.accept()
                print("UNO Q connected:", address)
                break
            except socket.timeout:
                ok, frame = camera.read()
                if ok:
                    preview = frame.copy()
                    cv2.putText(
                        preview, "RAW CAMERA | waiting for UNO Q AI connection",
                        (10, 28), cv2.FONT_HERSHEY_SIMPLEX, 0.55,
                        (0, 220, 255), 2, cv2.LINE_AA,
                    )
                    cv2.imshow(WINDOW_RAW, preview)
                    waiting = np.zeros((FRAME_HEIGHT, FRAME_WIDTH, 3), dtype=np.uint8)
                    cv2.putText(
                        waiting, "Waiting for AI results from Arduino UNO Q...",
                        (15, 235), cv2.FONT_HERSHEY_SIMPLEX, 0.55,
                        (255, 255, 255), 2, cv2.LINE_AA,
                    )
                    cv2.imshow(WINDOW_AI, waiting)
                    if cv2.waitKey(1) & 0xFF == ord("q"):
                        return 0

        conn.settimeout(60)
        reader = threading.Thread(
            target=ai_return_reader, args=(conn, shared), daemon=True
        )
        reader.start()

        while True:
            ok, frame = camera.read()
            if not ok or frame is None:
                continue

            raw_preview = frame.copy()
            cv2.putText(
                raw_preview, "RAW CAMERA | AI inference runs on UNO Q | Q to quit",
                (10, 28), cv2.FONT_HERSHEY_SIMPLEX, 0.52,
                (0, 255, 0), 2, cv2.LINE_AA,
            )
            cv2.imshow(WINDOW_RAW, raw_preview)

            with shared.lock:
                ai_frame = None if shared.ai_frame is None else shared.ai_frame.copy()
                received_frames = shared.received_frames
                error = shared.reader_error

            if ai_frame is not None:
                cv2.imshow(WINDOW_AI, ai_frame)
            else:
                waiting = np.zeros((FRAME_HEIGHT, FRAME_WIDTH, 3), dtype=np.uint8)
                cv2.putText(
                    waiting, "Waiting for first AI-annotated frame...",
                    (15, 235), cv2.FONT_HERSHEY_SIMPLEX, 0.6,
                    (255, 255, 255), 2, cv2.LINE_AA,
                )
                cv2.imshow(WINDOW_AI, waiting)

            if error:
                print("AI return stream ended:", error)
                break

            # Send a fresh camera frame only when the previous frame has
            # completed AI processing and returned. This is the key
            # anti-lag change: TCP cannot accumulate seconds of old frames.
            if sent_frames == received_frames:
                ok_jpg, encoded = cv2.imencode(
                    ".jpg", frame,
                    [int(cv2.IMWRITE_JPEG_QUALITY), JPEG_QUALITY],
                )
                if ok_jpg:
                    payload = encoded.tobytes()
                    if 0 < len(payload) <= MAX_FRAME_BYTES:
                        conn.sendall(struct.pack("!I", len(payload)))
                        conn.sendall(payload)
                        sent_frames += 1

            if cv2.waitKey(1) & 0xFF == ord("q"):
                print("Q pressed; stopping webcam server.")
                break

    except KeyboardInterrupt:
        print("\nStopping laptop webcam server.")
    except OSError as exc:
        print("NETWORK/CAMERA ERROR:", repr(exc))
        return 1
    finally:
        shared.running = False
        if conn is not None:
            try:
                conn.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            conn.close()
        server.close()
        camera.release()
        cv2.destroyAllWindows()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())


