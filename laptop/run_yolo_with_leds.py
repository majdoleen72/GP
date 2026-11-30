"""RiderShield: run the verified YOLO proximity model with real BLE LED output.

Keeps laptop_yolo_tcp_proximity_safe_test.py unchanged, including its detection
thresholds, tracker, camera stream and display logic.
"""

import laptop_yolo_tcp_proximity_safe_test as yolo
from ble_led_sender import LedSender


def main():
    # Replace only the disabled test LED sender at runtime.
    yolo.LedSender = LedSender
    print('[RiderShield] Original YOLO detection + real BLE LED manager enabled')
    yolo.main()


if __name__ == '__main__':
    main()
