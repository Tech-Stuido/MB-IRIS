# IRIS dual shoulder — builder guide

## Hardware and geometry

Two MG996R servos (PCA9685 CH4 and CH5) drive one shoulder joint. The intended mounting uses opposite rotation. Connect servo signal leads to the respective channels, use a suitably rated regulated external 5 V servo supply and common ground with the Pi and PCA9685. Do not power the servos from the Pi. PCA9685 logic uses 3.3 V and I2C (GPIO2 SDA, GPIO3 SCL); controller frequency is 50 Hz. Provide a reachable physical power cutoff and support the arm against gravity.

## One-slider mapping

Logical shoulder angle s is 0–90 degrees. Nominal commands are CH4 = 90 + s and CH5 = 180 - s.

| s | CH4 | CH5 | CH4 pulse (us) | CH5 pulse (us) |
|---:|---:|---:|---:|---:|
| 0 | 90 | 180 | 1500 | 2000 |
| 30 | 120 | 150 | 1665 | 1835 |
| 45 | 135 | 135 | 1750 | 1750 |
| 60 | 150 | 120 | 1835 | 1665 |
| 90 | 180 | 90 | 2000 | 1500 |

These are provisional nominal angles, not measured shaft positions or universal MG996R limits. The controller uses p4 = 1500 + 5 * round(s * 100 / 90), p5 = 3500 - p4. Equal and opposite commands do not guarantee equal torque.

## Commissioning

Power off, mechanically uncouple the two servos, remove horns/linkage, disconnect other servos and secure the bench. Verify each servo independently, including direction, measured travel and safe endpoints. Do not use the paired bench program with mechanically coupled servos. Align horns only with power off. Loaded operation requires a separate calibration and review; do not bypass the uncoupled confirmation.

On both computers clone this repository and check out the development branch:

```bash
git clone -b feature/safe-hardware-foundation https://github.com/Tech-Stuido/MB-IRIS.git
cd MB-IRIS
```

For existing clones use git pull origin feature/safe-hardware-foundation. On the Pi, enable I2C and install pi/requirements.txt in a Python virtual environment. On Ubuntu install python3-tk if needed.

On the Pi (stop any previous controller first):

```bash
IRIS_ENABLE_HARDWARE=1 \
IRIS_CALIBRATION_MODE=1 \
IRIS_CALIBRATION_CHANNEL=4 \
IRIS_GRIPPER_ONLY=0 \
IRIS_SHOULDER_BENCH=1 \
IRIS_SHOULDER_PAIR_BENCH=1 \
IRIS_ALLOW_COORDINATED_MOTION=0 \
.venv/bin/python pi/iris_pca9685_server.py
```

Keep that terminal open. On the desktop, establish SSH forwarding once, replacing PI_USER and PI_HOST with your own values:

```bash
ssh -fN -o ExitOnForwardFailure=yes -L 8767:127.0.0.1:8766 PI_USER@PI_HOST
python3 files/shoulder_pair_slider.py
```

Confirm the actual uncoupled setup, initialize at logical zero, select a target and press MOVE BOTH. If initialization occurred instead of target movement, press MOVE BOTH again. STOP latches commands but holds the last PWM; it is not a physical emergency stop. Cut servo power if motion is unsafe, supporting any gravity-loaded mechanism.

## Smooth movement

The desktop slider uses quintic easing, f(t) = 10t^3 - 15t^4 + 6t^5 for normalized time t in [0,1]. Both target angles follow the same eased logical position. Nominal update interval is 40 ms; duration is max(0.6 seconds, angular distance / 30 degrees per second). A 90-degree command therefore has a nominal 3-second profile. Network latency and PWM quantization affect actual motion. This is open-loop control, not measured position or torque feedback.

## Troubleshooting

- Connection reset (104): check the Pi controller is running and listening on 8766; inspect its traceback. The desktop tunnel listens on 8767.
- Pair bench not ready: check startup flags and restart the controller after updating both computers.
- Buzzing, jerking, heating or binding: stop and cut servo power. Check alignment, supply voltage under load, mechanical clearance and independent servo calibration. Do not compensate by blindly increasing pulse limits.

## Verification status

The builder reported opposite-direction movement with the servos connected using checkpoint 4951295, but also reported jerking. The smooth profile was subsequently committed at b9fb446; its physical performance has not been confirmed. These observations do not qualify loaded operation, full mechanical travel, equal torque, or autonomous control. The production calibration gates remain in place.
