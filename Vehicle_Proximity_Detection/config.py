
import os

# ==========================================
# RiderShield - Laptop Configuration
# ==========================================

# --- Network ---
PI_HOST = os.environ.get(
    "RIDERSHIELD_PI_HOST",
    "192.168.1.8"
)

PI_PORT = int(os.environ.get("RIDERSHIELD_PORT", "50000"))

CONNECT_TIMEOUT_S = 5.0
RECV_TIMEOUT_S = 2.0


# --- Low Latency Streaming ---

# Maximum acceptable frame age.
# Requires synchronized Pi and laptop clocks.
MAX_FRAME_AGE_S = 0.5

# Detect when no new frames arrive.
STREAM_STALE_TIMEOUT_S = 1.0

# Process the newest available frame.
LATEST_FRAME_ONLY = True


# --- YOLO Detection ---

MODEL_PATH = "yolov8n.pt"

CONF_THRESHOLD = 0.25
IOU_THRESHOLD = 0.50

# Keep original YOLO image size.
IMGSZ = 640

VEHICLE_CLASSES = [2, 3, 5, 7]

VEHICLE_CLASS_NAMES = {
    2: "car",
    3: "motorcycle",
    5: "bus",
    7: "truck"
}


# --- Object Tracking ---

# BoT-SORT tracking
TRACKER = "botsort.yaml"

TRACKER_RESET_GAP_S = 2.0


# --- Visual TTC ---

# Experimental TTC based on bounding-box expansion.
# Thresholds are not validated for RiderShield.

TTC_UNSAFE_BELOW_S = 3.0
TTC_MEDIUM_BELOW_S = 5.0


# --- BLE Helmet LEDs ---

BLE_DEVICE_NAME = "RiderShield-Helmet"

BLE_CHAR_UUID = "12345678-1234-5678-1234-56789abcdef1"


# Experimental image-space warning polygons (not calibrated distances)
WARNING_POLYGON = [(0.30,0.10),(0.70,0.10),(0.90,0.78),(0.10,0.78)]
CRITICAL_POLYGON = [(0.42,0.35),(0.58,0.35),(0.72,0.70),(0.28,0.70)]
WARNING_POLYGON_COLOR = (0,220,255)
CRITICAL_POLYGON_COLOR = (0,0,255)
POLYGON_ALPHA = 0.25
PATH_CENTER_TOLERANCE = 0.30
RISK_ESCALATE_HIGH_FRAMES = 2
RISK_DEESCALATE_HOLD_S = 1.5
RISK_DEESCALATE_HIGH_CONSECUTIVE = 3
# Video freezes retain the last image, with a small status overlay.
STALE_RECEIVE_S = 0.6
STATUS_OVERLAY_DELAY_S = 1.0
