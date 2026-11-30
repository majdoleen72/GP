#!/usr/bin/env python3
"""RiderShield experimental USB-camera JPEG-over-UDP sender.

Keep pi_camera.py (TCP) untouched. Run ONLY ONE camera script at a time.
Receiver registers itself by sending RS_HELLO_V1 to port 50002.
Each JPEG is split into small UDP packets; incomplete frames are dropped.

This is a prototype LAN test, not a safety-certified video transport.
"""
import math
import shutil
import socket
import struct
import subprocess
import threading
import time

import cv2

from config import (
    CAMERA_DEVICE, CAPTURE_WIDTH, CAPTURE_HEIGHT, CAPTURE_FPS,
    JPEG_QUALITY, MANUAL_EXPOSURE_100US, MANUAL_FOCUS,
)

UDP_PORT = 50002
UDP_HOST = '0.0.0.0'
HELLO = b'RS_HELLO_V1'
ACK = b'RS_OK_V1'
MAGIC = b'RSU1'
HEADER = struct.Struct('!4sIHHd')  # magic, frame ID, fragment index/count, timestamp
CHUNK_SIZE = 1150  # ~1170 byte UDP payload to avoid IP fragmentation
MAX_UDP_FPS = 10.0  # throttle initial test to avoid overwhelming phone hotspot
UDP_JPEG_QUALITY = min(int(JPEG_QUALITY), 70)
CLIENT_TIMEOUT_S = 4.0


def set_uvc_control(name, value):
    if not shutil.which('v4l2-ctl'):
        print('[Pi UDP] v4l2-ctl unavailable; keeping camera defaults')
        return False
    try:
        result = subprocess.run(
            ['v4l2-ctl', '-d', CAMERA_DEVICE, '-c', f'{name}={value}'],
            capture_output=True, text=True, timeout=3, check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        print(f'[Pi UDP] {name}: {exc}')
        return False
    if result.returncode:
        print(f'[Pi UDP] {name} unsupported: {result.stderr.strip()}')
        return False
    print(f'[Pi UDP] {name}={value} applied')
    return True


class CameraUdpSender:
    def __init__(self):
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.sock.bind((UDP_HOST, UDP_PORT))
        self.sock.settimeout(0.5)
        self.client = None
        self.client_seen = 0.0
        self.client_lock = threading.Lock()
        self.running = True
        self.seq = 0
        self.sent_frames = 0
        self.sent_packets = 0
        self.sent_bytes = 0
        self.send_errors = 0
        self.cap = None

    def listen_for_receiver(self):
        while self.running:
            try:
                data, addr = self.sock.recvfrom(128)
            except socket.timeout:
                continue
            except OSError:
                if self.running:
                    print('[Pi UDP] registration socket closed')
                break
            if data == HELLO:
                with self.client_lock:
                    is_new = addr != self.client
                    self.client = addr
                    self.client_seen = time.monotonic()
                if is_new:
                    print(f'[Pi UDP] receiver connected: {addr}')
                try:
                    self.sock.sendto(ACK, addr)
                except OSError:
                    pass

    def current_client(self):
        with self.client_lock:
            if self.client and time.monotonic() - self.client_seen < CLIENT_TIMEOUT_S:
                return self.client
            return None

    def open_camera(self):
        cap = cv2.VideoCapture(CAMERA_DEVICE, cv2.CAP_V4L2)
        if not cap.isOpened():
            raise RuntimeError(f'Cannot open camera {CAMERA_DEVICE}')
        cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*'MJPG'))
        cap.set(cv2.CAP_PROP_FRAME_WIDTH, CAPTURE_WIDTH)
        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, CAPTURE_HEIGHT)
        cap.set(cv2.CAP_PROP_FPS, CAPTURE_FPS)
        cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
        if MANUAL_EXPOSURE_100US is not None:
            if set_uvc_control('exposure_auto', 1):
                set_uvc_control('exposure_absolute', MANUAL_EXPOSURE_100US)
        if MANUAL_FOCUS is not None:
            if set_uvc_control('focus_auto', 0):
                set_uvc_control('focus_absolute', MANUAL_FOCUS)
        width = cap.get(cv2.CAP_PROP_FRAME_WIDTH)
        height = cap.get(cv2.CAP_PROP_FRAME_HEIGHT)
        fps = cap.get(cv2.CAP_PROP_FPS)
        print(f'[Pi UDP] camera: {width:.0f}x{height:.0f} @ {fps:.1f} FPS')
        return cap

    def send_frame(self, jpeg, timestamp, recipient):
        n = math.ceil(len(jpeg) / CHUNK_SIZE)
        if n > 65535:
            print('[Pi UDP] JPEG too large to fragment')
            return
        self.seq = (self.seq + 1) & 0xFFFFFFFF
        for idx in range(n):
            part = jpeg[idx * CHUNK_SIZE:(idx + 1) * CHUNK_SIZE]
            packet = HEADER.pack(MAGIC, self.seq, idx, n, timestamp) + part
            try:
                self.sock.sendto(packet, recipient)
                self.sent_packets += 1
                self.sent_bytes += len(packet)
            except OSError as exc:
                self.send_errors += 1
                print(f'[Pi UDP] packet send error: {exc}')
                return
            # Brief pacing reduces packet bursts on congested hotspot Wi-Fi.
            if idx % 8 == 7:
                time.sleep(0.0005)
        self.sent_frames += 1

    def run(self):
        threading.Thread(target=self.listen_for_receiver, daemon=True).start()
        print(f'[Pi UDP] listening for receiver on {UDP_HOST}:{UDP_PORT}')
        print(f'[Pi UDP] JPEG quality={UDP_JPEG_QUALITY}, max send FPS={MAX_UDP_FPS:.0f}')
        last_frame_send = 0.0
        last_stats = time.monotonic()
        read_count = 0
        try:
            while self.running:
                if self.cap is None or not self.cap.isOpened():
                    try:
                        self.cap = self.open_camera()
                    except Exception as exc:
                        print(f'[Pi UDP] camera open failed: {exc}')
                        time.sleep(1)
                        continue
                ok, frame = self.cap.read()
                if not ok:
                    print('[Pi UDP] camera read failed; reopening')
                    self.cap.release()
                    self.cap = None
                    time.sleep(0.25)
                    continue
                read_count += 1
                now = time.monotonic()
                recipient = self.current_client()
                if recipient and now - last_frame_send >= (1.0 / MAX_UDP_FPS):
                    # Capture timestamp used by original VisualTTC on the laptop.
                    cap_ts = time.time()
                    ok, jpg = cv2.imencode(
                        '.jpg', frame,
                        [int(cv2.IMWRITE_JPEG_QUALITY), UDP_JPEG_QUALITY]
                    )
                    if ok:
                        self.send_frame(jpg.tobytes(), cap_ts, recipient)
                        last_frame_send = now
                if now - last_stats >= 5.0:
                    seconds = now - last_stats
                    print(f'[Pi UDP] capture={read_count/seconds:.1f}fps '
                          f'sent={self.sent_frames} packets={self.sent_packets} '
                          f'avg_kB={self.sent_bytes/max(self.sent_frames,1)/1024:.0f} '
                          f'errors={self.send_errors} '
                          f'client={"yes" if recipient else "waiting"}')
                    read_count = 0
                    last_stats = now
        except KeyboardInterrupt:
            print('\n[Pi UDP] stopped by user')
        finally:
            self.running = False
            if self.cap is not None:
                self.cap.release()
            self.sock.close()


if __name__ == '__main__':
    CameraUdpSender().run()
