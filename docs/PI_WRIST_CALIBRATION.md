# MB IRIS — Raspberry Pi CH2 Wrist Calibration

This procedure runs the calibration page on the Raspberry Pi itself. It does not require the Dell bridge or the Dell PC.

## Files

- `pi/iris_calibration_server.py` — local web page and API for CH2 only.
- `pi/iris_pca9685_server.py` — PCA9685 controller. It now accepts its own loopback connection from the Pi calibration page.
- `pi/servo_calibration.json` — CH2 temporary jog window (1475–1525 µs).

The calibration page binds to `127.0.0.1:8767` only. Open it in a browser running on the Raspberry Pi at `http://127.0.0.1:8767/`. It is intentionally not exposed to the Wi-Fi/LAN.

## Start it on the Pi

From the MB-IRIS repository folder, open a terminal and start the controller:

```bash
export IRIS_TOKEN="use-the-same-long-random-secret-for-both-processes"
export IRIS_ENABLE_HARDWARE=1
export IRIS_CALIBRATION_MODE=1
python3 pi/iris_pca9685_server.py
```

Keep that terminal running. In a second Pi terminal, use the same token and start the local page:

```bash
export IRIS_TOKEN="use-the-same-long-random-secret-for-both-processes"
python3 pi/iris_calibration_server.py
```

Open this address in the Raspberry Pi's own web browser:

```text
http://127.0.0.1:8767/
```

## Before sending any pulse

- Keep the MG90S horn and linkage removed so the servo is unloaded.
- Use the external regulated 5V servo supply. Join PSU GND, PCA9685 GND, and Pi GND.
- Confirm the PCA9685 is connected and the controller page reports Hardware ON, Calibration mode ON, STOP clear, and CH2 jog READY.
- The page starts at 1500 µs. Selecting a different pulse value does not move the servo; only **Send pulse to CH2** does.
- The page only allows CH2 and only 1475, 1480, …, 1525 µs. It does not set final angle limits, enable the channel, or mark calibration verified.
- Stop immediately if there is buzzing, stalling, heat, or unexpected movement. Do not force the servo shaft by hand while powered.

If the status is locked, do not bypass the gate. Check the controller terminal for its error. The STOP button latches commands; deliberately restart the controller process to clear it. STOP is a software command latch, not a safety-rated emergency disconnect—keep the physical servo-power switch reachable.

After collecting observations, leave CH2 disabled and unverified until its actual safe mechanical range and angle mapping have been reviewed.
