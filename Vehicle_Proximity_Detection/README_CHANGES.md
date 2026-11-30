# RiderShield — Experimental integrated laptop build

Based on the actual `laptop.zip` uploaded by the user. TCP camera framing is unchanged (`>IId` header); no Pi camera file is included or changed. BLE UUID and drowsiness UDP port are preserved.

## Run
1. Back up the current `laptop` folder.
2. Extract this ZIP; keep all files together, including `yolov8n.pt`.
3. Confirm `PI_HOST` and `PI_PORT` in `config.py` match the Pi server.
4. Install dependencies: `pip install -r requirements.txt`.
5. Start the existing Pi camera server and BLE LED receiver as before.
6. On laptop: `python laptop_yolo.py` (press Q to exit).

## Changes
- Adds translucent experimental yellow/red polygon zones, bbox colors and risk fusion.
- Fixes `HIGH` -> `BIG` BLE mapping and treats unavailable inputs as yellow degraded-state warning (not confirmed safe).
- Retains last annotated image when feed stops; shows small `VIDEO FROZEN - NOT LIVE` after one second. This is a frozen image, NOT live video.
- Does not reprocess stale images or send stale risk as SAFE.
- Preserves original BoT-SORT tracker and latest-frame TCP receiver.

## Important limitations
- TTC thresholds and image polygons are experimental, NOT validated distances or certified collision warnings.
- Horizontal image center is only an approximate path proxy.
- `STALE_RECEIVE_S` measures laptop receive freshness; true end-to-end capture age requires clock synchronization or a shared time base.
- UDP/RTP streaming is NOT included; evaluate separately after baseline testing.
- LED UNKNOWN -> yellow is a conservative prototype policy, not a distinct fault indicator. The Pi BLE receiver may have its own watchdog.
- No live camera or BLE hardware tests were possible in this environment. Test safely with stationary/replayed scenes before field use.
