#!/usr/bin/env python3
"""RiderShield laptop: latest-frame YOLO/BoT-SORT + experimental optical TTC."""
import os
import socket
import struct
import threading
import time
import time
from collections import deque

import cv2
import numpy as np
from ultralytics import YOLO

from config import (
    PI_HOST, PI_PORT, CONNECT_TIMEOUT_S, RECV_TIMEOUT_S,
    MODEL_PATH, CONF_THRESHOLD, IOU_THRESHOLD, IMGSZ,
    VEHICLE_CLASSES, VEHICLE_CLASS_NAMES, TRACKER, TRACKER_RESET_GAP_S,
    STALE_RECEIVE_S, STATUS_OVERLAY_DELAY_S,
)
from visual_ttc import VisualTTC
from risk_engine import Risk, RiskStabilizer, aggregate_overall

# This test connects to the Pi's original TCP camera stream.
# Change this address only if the Pi gets a different hotspot IP.
PI_HOST = os.environ.get('RIDERSHIELD_PI_HOST', '172.20.10.3')

# Demonstration-only visual-size cutoffs (not measured meters).
# The visible size of one fully visible car should grow as camera approaches.
MEDIUM_SIZE = 0.38  # tune against the on-screen SIZE value at far range
HIGH_SIZE = 0.53


class LedSender:
    """No real LED commands during this experimental detection test."""
    def start(self):
        print('[TEST] Bluetooth/LED disabled')
    def set_status(self, status):
        pass
    def stop(self):
        pass


def proximity_from_box(bbox, frame_shape):
    """Visual apparent-size proxy, not a real distance or validated hazard score.

    No polygon bottom/center gate: a car must not become SAFE merely by
    moving below an arbitrary line as the camera approaches.
    """
    h, w = frame_shape[:2]
    if h <= 0 or w <= 0:
        return Risk.SAFE, 0.0
    x1, y1, x2, y2 = map(float, bbox)
    bw = max(0.0, min(float(w), x2) - max(0.0, x1))
    bh = max(0.0, min(float(h), y2) - max(0.0, y1))
    size = max(bw / w, bh / h)
    if size >= HIGH_SIZE:
        return Risk.HIGH, size
    if size >= MEDIUM_SIZE:
        return Risk.MEDIUM, size
    return Risk.SAFE, size


HEADER = struct.Struct('>IId')
MAX_JPEG_BYTES = 5_000_000
MAX_CAPTURE_AGE_S = 0.6  # only valid if Pi/laptop clocks are synchronized
CHECK_CAPTURE_AGE = False  # set True ONLY after verifying clock sync
COLORS = {'SAFE': (0, 190, 0), 'MEDIUM': (0, 220, 255),
          'UNSAFE': (0, 0, 255), 'UNKNOWN': (170, 170, 170)}


class PiStreamReceiver:
    """Drain the TCP stream in a separate thread; retain only the newest decoded frame."""
    def __init__(self):
        self.lock = threading.Lock()
        self.running = False
        self.connected = False
        self.sock = None
        self.frame = None
        self.seq = -1
        self.cap_ts = 0.0
        self.received_at = 0.0
        self.generation = 0
        self.receive_fps = 0.0
        self.thread = None

    @staticmethod
    def _recv_exact(sock, size):
        chunks = bytearray()
        while len(chunks) < size:
            piece = sock.recv(size - len(chunks))
            if not piece:
                raise ConnectionError('Pi disconnected')
            chunks.extend(piece)
        return bytes(chunks)

    def _loop(self):
        while self.running:
            sock = None
            try:
                sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                sock.settimeout(CONNECT_TIMEOUT_S)
                sock.connect((PI_HOST, PI_PORT))
                sock.settimeout(RECV_TIMEOUT_S)
                with self.lock:
                    self.sock = sock
                    self.connected = True
                    self.generation += 1
                    generation = self.generation
                    self.frame = None
                    self.seq = -1
                    self.received_at = 0.0
                print(f'[Laptop] connected to {PI_HOST}:{PI_PORT}')
                count, start = 0, time.monotonic()
                while self.running:
                    seq, size, cap_ts = HEADER.unpack(self._recv_exact(sock, HEADER.size))
                    if not 0 < size <= MAX_JPEG_BYTES:
                        raise ValueError(f'Invalid JPEG size: {size}')
                    jpeg = self._recv_exact(sock, size)
                    received_at = time.monotonic()
                    frame = cv2.imdecode(np.frombuffer(jpeg, np.uint8), cv2.IMREAD_COLOR)
                    if frame is None:
                        continue
                    with self.lock:
                        if seq > self.seq:
                            self.frame = frame
                            self.seq = seq
                            self.cap_ts = cap_ts
                            self.received_at = received_at
                    count += 1
                    elapsed = time.monotonic() - start
                    if elapsed >= 1:
                        with self.lock:
                            self.receive_fps = count / elapsed
                        count, start = 0, time.monotonic()
            except Exception as exc:
                if self.running:
                    print(f'[Laptop] stream error: {exc}; reconnecting')
            finally:
                with self.lock:
                    self.connected = False
                    self.frame = None
                    self.received_at = 0.0
                    self.receive_fps = 0.0
                    if self.sock is sock:
                        self.sock = None
                if sock:
                    try:
                        sock.close()
                    except OSError:
                        pass
            if self.running:
                time.sleep(1)

    def get(self):
        with self.lock:
            return (self.frame, self.seq, self.cap_ts, self.received_at,
                    self.generation, self.connected, self.receive_fps)

    def start(self):
        self.running = True
        self.thread = threading.Thread(target=self._loop, daemon=True)
        self.thread.start()

    def stop(self):
        self.running = False
        with self.lock:
            sock = self.sock
        if sock:
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            try:
                sock.close()
            except OSError:
                pass
        if self.thread:
            self.thread.join(timeout=2)


def draw_vehicle(image, obj, info, risk, size):
    """Always draw a real YOLO detection, even when tracker assigned no ID."""
    height, width = image.shape[:2]
    x1, y1, x2, y2 = [int(v) for v in obj['bbox']]
    x1, x2 = max(0, x1), min(width - 1, x2)
    y1, y2 = max(0, y1), min(height - 1, y2)
    if x2 <= x1 or y2 <= y1:
        return
    color = COLORS['UNSAFE' if risk == Risk.HIGH else risk.name]
    cv2.rectangle(image, (x1, y1), (x2, y2), color, 2)
    value = info.get('ttc') if info else None
    valid = bool(info and info.get('reliable') and value is not None and np.isfinite(value))
    ttc_text = f'{value:.1f}s' if valid else '--'
    label = VEHICLE_CLASS_NAMES.get(obj['class'], str(obj['class']))
    tracker_id = obj.get('id')
    id_text = str(tracker_id) if tracker_id is not None else '--'
    # SIZE is normalized apparent bounding-box size, not measured distance.
    message = (f'{label} {obj["conf"]:.0%} ID:{id_text} '
               f'SIZE:{size:.0%} {risk.name} TTC:{ttc_text}')
    font, scale, thickness = cv2.FONT_HERSHEY_SIMPLEX, 0.50, 1
    (tw, th), baseline = cv2.getTextSize(message, font, scale, thickness)
    tx = max(2, min(x1, width - tw - 4))
    ty = max(th + 7, y1 - 8)
    if ty + baseline >= height:
        ty = height - baseline - 2
    # A black label background keeps the camera image visible.
    cv2.rectangle(image, (max(0, tx - 2), max(0, ty - th - 4)),
                  (min(width - 1, tx + tw + 2), min(height - 1, ty + baseline + 3)),
                  (22, 22, 22), -1)
    cv2.putText(image, message, (tx, ty), font, scale, color,
                thickness, cv2.LINE_AA)


def small_status(image, label, color=(0,220,255)):
    # Never hide the whole video with a black screen.
    cv2.rectangle(image, (5,5), (min(image.shape[1]-5,330),39), (30,30,30), -1)
    cv2.putText(image,label,(12,28),cv2.FONT_HERSHEY_SIMPLEX,.55,color,1)
    return image


def main():
    model = YOLO(MODEL_PATH)
    ttc = VisualTTC()
    rx = PiStreamReceiver()
    leds = LedSender()
    rx.start()
    leds.start()
    last_key = None
    last_cap_ts = None
    last_processed_at = 0.0
    fps_samples = deque(maxlen=30)
    last_inference_ms = 0.0
    overall = 'UNKNOWN'
    stabilizer = RiskStabilizer()
    last_warning = None
    last_display = None  # Retain last annotated image across stalls/reconnects.
    stale_since = None
    cv2.namedWindow('RiderShield', cv2.WINDOW_NORMAL)
    print('[TEST TCP] Q to quit. SIZE is image occupancy, NOT a distance.')
    print('[TEST TCP] UNKNOWN means not verified safe. LEDs disabled.')
    try:
        while True:
            frame, seq, cap_ts, received_at, generation, connected, recv_fps = rx.get()
            now = time.monotonic()
            fresh = (connected and frame is not None and
                     0 <= now - received_at <= STALE_RECEIVE_S)
            if fresh and CHECK_CAPTURE_AGE:
                fresh = (0 <= time.time() - cap_ts <= MAX_CAPTURE_AGE_S)
            key = (generation, seq)
            if not fresh:
                overall = 'UNKNOWN'
                leds.set_status('UNKNOWN')
                if stale_since is None:
                    stale_since = now
                if last_warning != 'stale':
                    print('[Laptop] Stream stale: monitoring unavailable (not SAFE)')
                    last_warning = 'stale'
                if last_display is not None:
                    display = last_display.copy()
                    if now-stale_since >= STATUS_OVERLAY_DELAY_S:
                        small_status(display, 'VIDEO FROZEN - NOT LIVE')
                    cv2.imshow('RiderShield', display)
                else:
                    # Only before any camera frame has ever arrived.
                    waiting = np.zeros((480,720,3),dtype=np.uint8)
                    small_status(waiting, 'WAITING FOR CAMERA')
                    cv2.imshow('RiderShield',waiting)
            elif key != last_key:
                last_warning = None
                stale_since = None
                # Reset tracker after reconnection or a significant capture gap.
                if (last_key is not None and
                    (generation != last_key[0] or
                     (last_cap_ts is not None and
                      (cap_ts <= last_cap_ts or cap_ts - last_cap_ts > TRACKER_RESET_GAP_S)))):
                    print('[Laptop] tracking reset after stream gap/reconnect')
                    # Reset only the tracker state; never reload model weights here.
                    predictor = getattr(model, 'predictor', None)
                    for tracker in getattr(predictor, 'trackers', []) if predictor is not None else []:
                        tracker.reset()
                    ttc.reset_all()
                    stabilizer.reset()
                last_key, last_cap_ts = key, cap_ts
                t0 = time.monotonic()
                results = model.track(frame, persist=True, conf=CONF_THRESHOLD,
                                      iou=IOU_THRESHOLD, imgsz=IMGSZ,
                                      tracker=TRACKER, classes=VEHICLE_CLASSES,
                                      verbose=False)
                elapsed = time.monotonic() - t0
                if last_processed_at:
                    fps_samples.append(1 / max(time.monotonic() - last_processed_at, 1e-6))
                last_processed_at = time.monotonic()
                tracked = []      # Only confirmed track IDs can feed optical TTC.
                detections = []   # All actual YOLO bounding boxes are displayed.
                if results and results[0].boxes is not None:
                    result = results[0]
                    last_inference_ms = float(result.speed.get('inference', last_inference_ms))
                    boxes = result.boxes
                    if len(boxes) > 0:
                        ids = (boxes.id.cpu().numpy().astype(int)
                               if boxes.id is not None else None)
                        classes = boxes.cls.cpu().numpy().astype(int)
                        scores = boxes.conf.cpu().numpy()
                        coordinates = boxes.xyxy.cpu().numpy().astype(int)
                        for i in range(len(coordinates)):
                            obj = {
                                'id': int(ids[i]) if ids is not None else None,
                                'bbox': coordinates[i].tolist(),
                                'class': int(classes[i]),
                                'conf': float(scores[i]),
                            }
                            detections.append(obj)
                            if obj['id'] is not None:
                                tracked.append(obj)
                # Keep TTC code exactly as supplied; missing IDs cannot have TTC.
                estimates = ttc.update(tracked, cap_ts)
                annotated = frame.copy()
                # No colored polygons: show the actual camera frame.
                risks = []
                for obj in detections:
                    # The experimental DEMO risk depends on apparent size only.
                    # TTC is displayed separately; it does not force a risk level.
                    risk, size = proximity_from_box(obj['bbox'], annotated.shape)
                    risks.append(risk)
                    info = estimates.get(obj['id']) if obj['id'] is not None else None
                    draw_vehicle(annotated, obj, info, risk, size)
                raw_overall = aggregate_overall(risks)
                stable = stabilizer.update(raw_overall, time.monotonic())
                # Never treat old inference as confirmed safety.
                # No detection is NOT evidence that the road is safe.
                overall = (stable.name if detections and
                           time.monotonic()-received_at <= STALE_RECEIVE_S else 'UNKNOWN')
                leds.set_status(overall)
                height = annotated.shape[0]
                proc_fps = sum(fps_samples) / len(fps_samples) if fps_samples else 0.0
                cv2.putText(annotated, f'RISK: {overall}', (10, 40),
                            cv2.FONT_HERSHEY_SIMPLEX, .8, COLORS.get(overall, COLORS['UNKNOWN']), 2)
                diag = (f'recv={recv_fps:.1f}fps proc={proc_fps:.1f}fps '
                        f'YOLO={last_inference_ms:.0f}ms loop={elapsed*1000:.0f}ms '
                        f'recv_age={(time.monotonic()-received_at)*1000:.0f}ms')
                cv2.putText(annotated, diag, (10, height - 12),
                            cv2.FONT_HERSHEY_SIMPLEX, .42, (240, 240, 240), 1)
                last_display = annotated.copy()
                cv2.imshow('RiderShield', annotated)
            else:
                # Do not refresh a stale alert indefinitely while waiting for new frames.
                if time.monotonic()-received_at > STALE_RECEIVE_S:
                    leds.set_status('UNKNOWN')
                else:
                    leds.set_status(overall)
            if cv2.waitKey(1) & 0xFF == ord('q'):
                break
            time.sleep(.005)
    except KeyboardInterrupt:
        pass
    finally:
        leds.set_status('UNKNOWN')
        rx.stop()
        leds.stop()
        cv2.destroyAllWindows()
        print('[Laptop] stopped')


if __name__ == '__main__':
    main()
