
"""Single BLE writer for RiderShield. Receives drowsiness status via local UDP."""

import asyncio
import socket
import threading
import time

from bleak import BleakClient, BleakScanner
from config import BLE_DEVICE_NAME, BLE_CHAR_UUID


HOST = "127.0.0.1"
PORT = 39741

STALE_SEC = 3.0

PRIORITY = {
    "SMALL": 0,
    "MEDIUM": 1,
    "BIG": 2
}


class LedSender:
    def __init__(self):
        self.lock = threading.Lock()
        self.stop_event = threading.Event()

        self.thread = None
        self.udp_thread = None
        self.sock = None

        self.yolo = ("UNKNOWN", 0.0)
        self.drowsiness = ("UNKNOWN", 0.0)

    # -----------------------------------
    # YOLO status
    # -----------------------------------
    def set_status(self, status):
        status = str(status).strip().upper()

        if status not in (
            "SAFE",
            "MEDIUM",
            "UNSAFE",
            "HIGH",
            "UNKNOWN"
        ):
            status = "UNKNOWN"

        with self.lock:
            self.yolo = (
                status,
                time.monotonic()
            )

    # -----------------------------------
    # Receive drowsiness via UDP
    # -----------------------------------
    def _udp_loop(self):
        sock = socket.socket(
            socket.AF_INET,
            socket.SOCK_DGRAM
        )

        self.sock = sock

        try:
            sock.bind((HOST, PORT))
            sock.settimeout(0.5)

            print(
                f"[LED] Listening for drowsiness on {HOST}:{PORT}",
                flush=True
            )

            while not self.stop_event.is_set():
                try:
                    payload, _ = sock.recvfrom(128)

                except socket.timeout:
                    continue

                level = (
                    payload.decode(
                        "ascii",
                        errors="ignore"
                    )
                    .strip()
                    .upper()
                )

                if level in (
                    "SMALL",
                    "MEDIUM",
                    "BIG",
                    "UNKNOWN"
                ):
                    with self.lock:
                        self.drowsiness = (
                            level,
                            time.monotonic()
                        )

        except OSError as exc:
            print(
                f"[LED] Local receiver error: {exc}",
                flush=True
            )

        finally:
            sock.close()
            self.sock = None

    # -----------------------------------
    # Combine YOLO + Drowsiness
    # -----------------------------------
    def _combined(self):
        now = time.monotonic()

        with self.lock:
            yolo, yt = self.yolo
            drowsy, dt = self.drowsiness

        # Expired YOLO result
        if now - yt > STALE_SEC:
            yolo = "UNKNOWN"

        # Expired drowsiness result
        if now - dt > STALE_SEC:
            drowsy = "UNKNOWN"

        # Convert YOLO status to LED level
        y_level = {
            "SAFE": "SMALL",
            "MEDIUM": "MEDIUM",
            "UNSAFE": "BIG",
            "HIGH": "BIG",
            "UNKNOWN": "UNKNOWN"
        }[yolo]

        levels = [y_level, drowsy]

        # Highest confirmed warning wins
        if "BIG" in levels:
            return "BIG"

        if "MEDIUM" in levels:
            return "MEDIUM"

        # UNKNOWN is neutral for LED output only: do not warn without
        # a confirmed MEDIUM/BIG risk. It does not prove the system is safe.
        return "SMALL"

    # -----------------------------------
    # Start threads
    # -----------------------------------
    def start(self):
        if self.thread and self.thread.is_alive():
            return

        self.stop_event.clear()

        self.udp_thread = threading.Thread(
            target=self._udp_loop,
            daemon=True
        )
        self.udp_thread.start()

        self.thread = threading.Thread(
            target=self._run,
            daemon=True
        )
        self.thread.start()

    # -----------------------------------
    # Stop threads
    # -----------------------------------
    def stop(self):
        self.stop_event.set()

        if self.udp_thread:
            self.udp_thread.join(timeout=2)

        if self.thread:
            self.thread.join(timeout=3)

    # -----------------------------------
    # BLE runner
    # -----------------------------------
    def _run(self):
        asyncio.run(self._loop())

    # -----------------------------------
    # BLE connection
    # -----------------------------------
    async def _loop(self):
        while not self.stop_event.is_set():
            try:
                device = await BleakScanner.find_device_by_name(
                    BLE_DEVICE_NAME,
                    timeout=8
                )

                if device is None:
                    print(
                        "[BLE] Helmet not found; retrying",
                        flush=True
                    )

                    await asyncio.sleep(2)
                    continue

                async with BleakClient(
                    device,
                    timeout=10
                ) as client:

                    print(
                        "[BLE] Connected to helmet LED receiver",
                        flush=True
                    )

                    last_sent = None
                    last_time = 0.0

                    while (
                        client.is_connected
                        and not self.stop_event.is_set()
                    ):
                        command = self._combined()
                        now = time.monotonic()

                        # Send changes immediately.
                        # Refresh every 2 seconds for Pi watchdog.
                        if (
                            command != last_sent
                            or now - last_time >= 2.0
                        ):
                            await client.write_gatt_char(
                                BLE_CHAR_UUID,
                                command.encode("utf-8"),
                                response=True
                            )

                            if command != last_sent:
                                print(
                                    f"[BLE LED] {command}",
                                    flush=True
                                )

                            last_sent = command
                            last_time = now

                        await asyncio.sleep(0.1)

                    # Turn LEDs off on normal shutdown
                    if client.is_connected:
                        await client.write_gatt_char(
                            BLE_CHAR_UUID,
                            b"SMALL",
                            response=True
                        )

            except Exception as exc:
                print(
                    f"[BLE] connection/write failed: {exc}",
                    flush=True
                )

            if not self.stop_event.is_set():
                await asyncio.sleep(2)
