# RiderShield

**Smart safety for motorcycle riders.** RiderShield is a graduation project (IT496, Release 1) at King Saud University, College of Computer and Information Sciences, Department of Information Technology. It combines a smart motorcycle helmet with an Android application built in Flutter.

> **Status:** Release 1 research prototype. It has not been validated for real riding or safety-critical use.

---

## System overview

RiderShield monitors three risk indicators while the rider is on the road:

| Indicator | Approach |
|---|---|
| Drowsiness | MediaPipe Face Mesh eye landmarks (EAR), iris gaze, and a Keras eye-state model, with per-user calibration |
| Speed | Speed level shown in the app and recorded in the safety reports |
| Vehicle proximity | YOLOv8-Nano object detection with BoT-SORT tracking (time-to-collision is experimental) |

Each indicator is rated **Low / Medium / High**. A rule-based assessment combines them into an overall rider state, which is shown on the helmet's RGB LEDs:

| Overall state | Helmet LED |
|---|---|
| Safe | Off |
| Careful | Yellow |
| Unsafe | Red |
| Unknown (no reliable reading) | Off |

### Release 1 architecture

```
Helmet camera (Raspberry Pi 4)
        │  camera frames over TCP
        ▼
Laptop (development and testing)
  - drowsiness detection
  - vehicle proximity detection
        │  warning level over BLE
        ▼
Helmet RGB LEDs
```

In Release 1, detection runs on a laptop for development and testing. The final target is to run the processing on the rider's smartphone. The helmet's IR LED is wired but not activated in this release.

---

## Repository structure

```
GP/
├── Raspberry_Pi/                  Helmet camera TCP streaming server (runs on the Raspberry Pi 4)
├── Vehicle_Proximity_Detection/   YOLOv8-Nano + BoT-SORT proximity detection and the BLE LED manager
├── Drowsiness_Detection/          Drowsiness detection, eye model, and LED bridge
└── RiderShield_App/               Flutter mobile application
```

---

## Raspberry_Pi

`pi_camera.py` runs on the Raspberry Pi 4 in the helmet. It captures camera frames, encodes them as JPEG, and serves them over TCP to the laptop. Each frame is sent as a fixed header followed by the JPEG bytes:

| Field | Type |
|---|---|
| Frame sequence number | unsigned 32-bit integer |
| JPEG size in bytes | unsigned 32-bit integer |
| Capture timestamp | 64-bit float |

The header is big-endian (`>IId`). The laptop keeps only the newest frame, so detection always runs on the latest image instead of a growing backlog.

---

## Vehicle_Proximity_Detection

### Main files

| File | Purpose |
|---|---|
| `laptop_yolo_tcp_proximity_safe_test.py` | Receives the Pi camera stream over TCP, runs YOLOv8-Nano with BoT-SORT tracking, and computes the proximity level (LED output disabled, for testing) |
| `run_yolo_with_leds.py` | Runs the same detector with the real BLE LED manager enabled |
| `ble_led_sender.py` | Single BLE writer: combines the proximity status with the drowsiness level from `drowsiness_led_bridge.py` and writes the higher of the two to the `RiderShield-Helmet` device |
| `config.py` | Stream address and port, YOLO model path, confidence (0.25) and IoU (0.50) thresholds, BoT-SORT tracker, vehicle classes (car, motorcycle, bus, truck), and BLE settings |
| `risk_engine.py` | Takes the highest per-vehicle level as the overall level and stabilizes it over time |
| `visual_ttc.py` | Experimental optical time-to-collision (TTC) per tracked vehicle |
| `yolov8n.pt` | YOLOv8-Nano weights |
| `requirements.txt` | Python dependencies |

### How it works

1. A receiver thread reads the TCP stream from the Pi and keeps only the newest frame.
2. YOLOv8-Nano detects vehicles, and BoT-SORT gives each vehicle a track ID.
3. For each vehicle, the apparent size in the image is measured as `S = max(w / W, h / H)`, where `w, h` is the bounding box size and `W, H` is the frame size.
4. The size sets the vehicle's level:

| Apparent size S | Level |
|---|---|
| Less than 0.38 | Low |
| 0.38 to less than 0.53 | Medium |
| 0.53 or more | High |

5. The highest per-vehicle level becomes the overall level. It is stabilized over time, then sent to the helmet LEDs together with the drowsiness level.
6. TTC is shown on screen for tracked vehicles but does not change the level.

The status is `UNKNOWN` when the stream is stale, the connection drops, or no vehicle is detected, because none of these prove that the road is safe. `S` is an image-size cue, not a measured distance.

### Running

```bash
cd Vehicle_Proximity_Detection
pip install -r requirements.txt

# Set the Pi address if it differs from the default 172.20.10.3
export RIDERSHIELD_PI_HOST=<pi-ip-address>

# Detection test without LED output
python laptop_yolo_tcp_proximity_safe_test.py

# Detection with the helmet LEDs
python run_yolo_with_leds.py
```

Press `Q` to quit.

---

## Drowsiness_Detection

### Main files

| File | Purpose |
|---|---|
| `ridershield_drowsiness_hybrid.py` | Main Release 1 detector: EAR + iris gaze + Keras model, with saved per-user calibration |
| `drowsiness_led_bridge.py` | Sends the current drowsiness level to the BLE LED manager (`Vehicle_Proximity_Detection/ble_led_sender.py`), which forwards it to the helmet |
| `ble_test.py` | Quick check that the laptop can find the `RiderShield-Helmet` BLE device and write a level to it |
| `test_levels.py` | Earlier version that connects to the helmet over BLE directly and uses EAR + model + PERCLOS |
| `test_eye_only.py`, `test.py` | Earlier model-only tests (PERCLOS on the eye model output) |
| `cnn2d.ipynb` | Training notebook for the eye-state CNN |
| `models/` | Trained eye model: `best_model_m1.keras`, `eye_model_int8.tflite`, `eye_model.h` |
| `ridershield_eye_calibration.json` | Saved calibration profile (open / looking down / closed samples) |

### How the hybrid detector works

1. MediaPipe Face Mesh (with refined iris landmarks) finds both eyes in each frame.
2. For each eye it computes the **Eye Aspect Ratio (EAR)** and the vertical **iris gaze** position.
3. The rider calibrates once by holding three states: **O** eyes open, **D** looking down, **C** eyes closed. Per-eye thresholds are derived from these samples and saved to JSON, so looking down is not mistaken for closed eyes.
4. With `--fusion`, the Keras model can resolve frames where EAR is ambiguous, but only when both eyes agree with at least 0.85 confidence that they are closed.
5. A closure must be confirmed over several frames, then its duration sets the drowsiness level:

| Eyes closed for | Level sent |
|---|---|
| Less than 0.5 s (normal blink) | `SMALL` |
| 0.5 s to 3 s | `MEDIUM` |
| More than 3 s | `BIG` (on-screen "DROWSINESS ALERT!") |
| No reliable landmarks | `UNKNOWN` |

### Requirements

- Python 3.10
- `opencv-python`, `mediapipe`, `numpy`, `tensorflow`, and `bleak` (for the BLE scripts)

```bash
pip install opencv-python mediapipe numpy tensorflow bleak
```

### Running

```bash
cd Drowsiness_Detection

# Helmet camera stream over TCP (default source tcp://[::1]:8888), with LED output
python ridershield_drowsiness_hybrid.py --fusion

# Laptop webcam only, without the LED output
python ridershield_drowsiness_hybrid.py --source 0 --no-ble

# EAR + iris gaze only, without the Keras model
python ridershield_drowsiness_hybrid.py --no-model
```

Other options: `--model PATH` to choose a different Keras model and `--calibration PATH` to choose the calibration file.

**Keyboard controls:** `O` calibrate open, `D` calibrate looking down, `C` calibrate closed, `R` reset calibration, `Q` quit.

---

## RiderShield_App

A Flutter application (Dart) for Android. In Release 1 it is a UI prototype: all data is stored locally on the device with Shared Preferences, and the helmet connection screen uses a demo pairing flow. Cloud storage with Supabase is planned for Release 2.

### Features

- **Account:** welcome, sign in, and sign up screens with input validation and a password strength indicator.
- **Home dashboard:** interactive 3D helmet model, helmet connection status, safety statistics, and an emergency countdown setting (5 to 60 seconds, default 10).
- **Connect helmet:** connection and disconnection controls with step-by-step instructions.
- **Emergency:** emergency contacts, manual SOS, and a crash alert screen with a countdown and an "I'm OK" cancel button. The rider's location is attached as a Google Maps link, and the app falls back to the SMS app when automatic dispatch is not configured.
- **Safety reports:** speed, drowsiness, vehicle proximity, and crash records, with date filtering and record deletion.
- **Profile and settings:** edit profile and cover images, change password, and switch between light and dark mode.

### Main packages

`shared_preferences`, `image_picker`, `geolocator`, `http`, `url_launcher`, `glbview`

### Running

Requires the Flutter SDK (Dart >= 3.3), the Android SDK, and an Android emulator or device.

```bash
cd RiderShield_App
flutter pub get
flutter run
```

Automatic emergency dispatch needs an HTTPS backend passed at build time:

```bash
flutter run --dart-define=RIDERSHIELD_EMERGENCY_API_URL=https://your-backend.example
```

No SMS provider credentials are stored in the app. More details are in [`RiderShield_App/README.md`](RiderShield_App/README.md).

---

## Limitations and future work

- Detection runs on a laptop in Release 1; moving it onto the smartphone is the final target.
- App data is local only; Supabase cloud storage is planned for Release 2.
- The helmet IR LED is wired but not activated.
- Vehicle proximity time-to-collision (TTC) is experimental, and the size thresholds (0.38 and 0.53) are demonstration cutoffs, not measured distances.
- Future work includes improving the accuracy of the risk assessment code.

---

## Acknowledgements

The eye-state model (`models/`), the training notebook (`cnn2d.ipynb`), the original `test.py`, and `Drowsiness_Detection/README.md` come from the open-source project [sonplusplus/Drowsiness-Detection-ESP32](https://github.com/sonplusplus/Drowsiness-Detection-ESP32). We thank its authors. RiderShield builds on this model by adding MediaPipe Face Mesh, EAR, iris gaze, per-user calibration, and the helmet LED output.

---

## Academic information

**Project:** RiderShield
**Course:** IT496 Graduation Project, Release 1
**University:** King Saud University, College of Computer and Information Sciences, Department of Information Technology
