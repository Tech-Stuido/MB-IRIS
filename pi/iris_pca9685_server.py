#!/usr/bin/env python3
"""IRIS Raspberry Pi PCA9685 controller.

The Dell runs vision, AI, and IK. This process runs on the Raspberry Pi and
accepts authenticated joint targets over the trusted local network.

Hardware movement is OFF unless BOTH conditions are met:
  1. IRIS_ENABLE_HARDWARE=1
  2. For normal angle commands, all seven channels are enabled and calibrated.
     Single-channel pulse jogging additionally requires IRIS_CALIBRATION_MODE=1.

This is a prototype controller, not a safety-rated emergency stop.
"""

from __future__ import annotations

import json
import math
import os
import socketserver
import threading
import time
from pathlib import Path
from typing import Any

import board
import busio
from adafruit_pca9685 import PCA9685

HOST = "127.0.0.1"
PORT = int(os.environ.get("IRIS_PI_PORT", "8766"))
HARDWARE_ENABLED = os.environ.get("IRIS_ENABLE_HARDWARE", "0") == "1"
CALIBRATION_MODE = os.environ.get("IRIS_CALIBRATION_MODE", "0") == "1"
COORDINATED_MOTION_ENABLED = os.environ.get("IRIS_ALLOW_COORDINATED_MOTION", "0") == "1"
CONFIG_PATH = Path(__file__).with_name("servo_calibration.json")
if os.environ.get("IRIS_USE_ASSEMBLED_PROFILE", "0") == "1":
    if CALIBRATION_MODE or not COORDINATED_MOTION_ENABLED:
        raise ValueError("Assembled profile requires normal coordinated mode, not bench mode.")
    CONFIG_PATH = Path.home()/".config"/"mb-iris"/"arm_calibration.json"
GRIPPER_PROFILE = Path.home()/".config"/"mb-iris"/"gripper_calibration.json"
GRIPPER_ONLY = os.environ.get("IRIS_GRIPPER_ONLY", "0") == "1"
MAX_LINE_BYTES = 4096

with CONFIG_PATH.open("r", encoding="utf-8") as config_file:
    CONFIG = json.load(config_file)

FREQUENCY_HZ = int(CONFIG.get("frequency_hz", 50))
CHANNELS = CONFIG.get("channels", {})
if not isinstance(CHANNELS, dict):
    raise RuntimeError("servo_calibration.json must contain a channels object.")

pca: PCA9685 | None = None
STOP_LATCHED = False
COMMAND_LOCK = threading.RLock()
CALIBRATION_CHANNEL = int(os.environ.get('IRIS_CALIBRATION_CHANNEL', '0'))
if CALIBRATION_CHANNEL not in (0, 1, 2, 3) and not (CALIBRATION_CHANNEL in (4, 5) and os.environ.get("IRIS_SHOULDER_BENCH", "0") == "1") and not (CALIBRATION_CHANNEL == 6 and os.environ.get("IRIS_BASE_BENCH", "0") == "1"):
    raise ValueError("Only CH0–CH3 or explicitly selected CH4/CH5 shoulder bench may be selected during commissioning.")
if GRIPPER_ONLY and GRIPPER_PROFILE.exists():
    saved=json.loads(GRIPPER_PROFILE.read_text())
    if (saved.get("calibration_verified") is True and saved.get("enabled") is True
        and saved.get("angle_min")==0 and saved.get("angle_max")==90
        and type(saved.get("pulse_min_us")) is int and type(saved.get("pulse_max_us")) is int
        and 1000<=saved["pulse_min_us"]<saved["pulse_max_us"]<=2000
        and saved.get("pulse_direction") in ("increasing","decreasing")):
        CHANNELS["0"]=saved
    else:
        raise ValueError("Invalid saved gripper calibration.")
if GRIPPER_ONLY and (CALIBRATION_CHANNEL != 0 or COORDINATED_MOTION_ENABLED):
    raise ValueError("Gripper-only mode requires CH0 and coordinated motion disabled.")
CH2_BENCH = os.environ.get("IRIS_CH2_BENCH", "0") == "1"
CH3_BENCH = os.environ.get("IRIS_CH3_BENCH", "0") == "1"
SHOULDER_BENCH = os.environ.get("IRIS_SHOULDER_BENCH", "0") == "1"
if SHOULDER_BENCH and not (HARDWARE_ENABLED and CALIBRATION_MODE and CALIBRATION_CHANNEL in (4, 5) and not GRIPPER_ONLY and not COORDINATED_MOTION_ENABLED and not CH2_BENCH and not CH3_BENCH):
    raise ValueError("Shoulder bench requires one isolated, mechanically uncoupled CH4 or CH5 servo.")
if CH3_BENCH and not (HARDWARE_ENABLED and CALIBRATION_MODE and CALIBRATION_CHANNEL == 3 and not GRIPPER_ONLY and not COORDINATED_MOTION_ENABLED and not CH2_BENCH):
    raise ValueError("CH3 bench requires isolated CH3 calibration mode.")
if CH2_BENCH and not (HARDWARE_ENABLED and CALIBRATION_MODE and CALIBRATION_CHANNEL == 2 and not GRIPPER_ONLY and not COORDINATED_MOTION_ENABLED):
    raise ValueError("CH2 bench requires isolated CH2 calibration mode.")
PAIR_BENCH = os.environ.get("IRIS_SHOULDER_PAIR_BENCH", "0") == "1"
if PAIR_BENCH and not (SHOULDER_BENCH and CALIBRATION_CHANNEL == 4):
    raise ValueError("Pair bench requires shoulder bench CH4 startup.")
BASE_BENCH = os.environ.get("IRIS_BASE_BENCH", "0") == "1"
if BASE_BENCH and not (HARDWARE_ENABLED and CALIBRATION_MODE and CALIBRATION_CHANNEL == 6 and not GRIPPER_ONLY and not COORDINATED_MOTION_ENABLED and not CH2_BENCH and not CH3_BENCH and not SHOULDER_BENCH and not PAIR_BENCH):
    raise ValueError("Base bench requires isolated CH6 calibration.")
BASE_UNLOADED = BASE_BENCH and os.environ.get("IRIS_BASE_UNLOADED", "0") == "1"
WRIST_BENCH = os.environ.get("IRIS_WRIST_UNLOADED", "0") == "1"
if WRIST_BENCH and not (HARDWARE_ENABLED and CALIBRATION_MODE and CALIBRATION_CHANNEL == 1 and not GRIPPER_ONLY and not COORDINATED_MOTION_ENABLED and not CH2_BENCH and not CH3_BENCH and not SHOULDER_BENCH and not BASE_BENCH):
    raise ValueError("Wrist bench requires isolated unloaded CH1.")
CLAW_BENCH = os.environ.get("IRIS_CLAW_UNLOADED", "0") == "1"
if CLAW_BENCH and not (HARDWARE_ENABLED and CALIBRATION_MODE and CALIBRATION_CHANNEL == 0 and not GRIPPER_ONLY and not COORDINATED_MOTION_ENABLED and not CH2_BENCH and not CH3_BENCH and not SHOULDER_BENCH and not BASE_BENCH and not WRIST_BENCH):
    raise ValueError("Claw bench requires isolated unloaded CH0.")
UNIFIED_BENCH = os.environ.get("IRIS_UNIFIED_BENCH", "0") == "1"
if UNIFIED_BENCH and not (HARDWARE_ENABLED and CALIBRATION_MODE and not COORDINATED_MOTION_ENABLED and not GRIPPER_ONLY and not any((CH2_BENCH, CH3_BENCH, SHOULDER_BENCH, BASE_BENCH, WRIST_BENCH, CLAW_BENCH))):
    raise ValueError("Unified bench requires isolated hardware calibration without other modes.")
UNIFIED_JOINT = None
UNIFIED_LAST = None
UNIFIED_TIME = 0.0
PAIR_ANGLE = None
PAIR_TIME = 0.0
LAST_JOG = None
LAST_JOG_TIME = 0.0
if HARDWARE_ENABLED:
    i2c = busio.I2C(board.SCL, board.SDA)
    pca = PCA9685(i2c)
    pca.frequency = FREQUENCY_HZ
    print(f"IRIS PCA9685 ready at {FREQUENCY_HZ} Hz; hardware gate is ON")
else:
    print("IRIS PCA9685 server started in DRY-RUN mode; no PWM will be sent")


def response(status: str, **extra: Any) -> dict[str, Any]:
    return {
        "status": status,
        "hardware_enabled": HARDWARE_ENABLED,
        "hardware_moved": False,
        **extra,
    }


def get_channel_config(channel: int) -> dict[str, Any]:
    if not 0 <= channel <= 15:
        raise ValueError("PCA9685 channel must be between 0 and 15.")
    item = CHANNELS.get(str(channel))
    if not isinstance(item, dict):
        raise ValueError(f"Channel {channel} has no calibration entry.")
    if item.get("enabled") is not True:
        raise PermissionError(f"Channel {channel} is disabled pending calibration.")
    if item.get("calibration_verified") is not True:
        raise PermissionError(f"Channel {channel} calibration has not been explicitly verified.")
    pulse_min = item.get("pulse_min_us")
    pulse_max = item.get("pulse_max_us")
    if not isinstance(pulse_min, (int, float)) or not isinstance(pulse_max, (int, float)):
        raise ValueError(f"Channel {channel} has no calibrated pulse limits.")
    if not 400 <= pulse_min < pulse_max <= 2600:
        raise ValueError(f"Channel {channel} pulse limits are invalid.")
    if item.get("pulse_direction", "increasing") not in ("increasing", "decreasing"):
        raise ValueError(f"Channel {channel} pulse direction must be increasing or decreasing.")
    return item


def pulse_to_duty_cycle(pulse_us: float) -> int:
    period_us = 1_000_000.0 / FREQUENCY_HZ
    if not 0 < pulse_us < period_us:
        raise ValueError("Pulse width is outside the configured PWM period.")
    return round((pulse_us / period_us) * 65535)


def set_pulse(channel: int, pulse_us: float) -> dict[str, Any]:
    if STOP_LATCHED:
        raise PermissionError("STOP is latched. Restart the Pi controller deliberately before issuing more commands.")
    if not 0 <= channel <= 15:
        raise ValueError("PCA9685 channel must be between 0 and 15.")
    if not math.isfinite(pulse_us):
        raise ValueError("Pulse width must be a finite number.")
    # Dry-run requests must remain testable while every physical channel is
    # disabled and uncalibrated. Never initialize I2C or write PWM in this path.
    if not HARDWARE_ENABLED:
        return response("dry_run", channel=channel, pulse_us=pulse_us)
    item = get_channel_config(channel)
    pulse_min = float(item["pulse_min_us"])
    pulse_max = float(item["pulse_max_us"])
    if not pulse_min <= pulse_us <= pulse_max:
        raise ValueError(
            f"Pulse {pulse_us:g} us is outside channel {channel} limits "
            f"({pulse_min:g}-{pulse_max:g} us)."
        )
    if pca is None:
        raise RuntimeError("PCA9685 hardware is not initialized.")
    pca.channels[channel].duty_cycle = pulse_to_duty_cycle(pulse_us)
    return response(
        "moved",
        hardware_moved=True,
        channel=channel,
        pulse_us=round(pulse_us, 1),
    )


def set_angle(channel: int, angle: float) -> dict[str, Any]:
    if STOP_LATCHED:
        raise PermissionError("STOP is latched. Restart the Pi controller deliberately before issuing more commands.")
    if not 0 <= channel <= 15:
        raise ValueError("PCA9685 channel must be between 0 and 15.")
    if not math.isfinite(angle) or not 0 <= angle <= 90:
        raise ValueError("Angle must be finite and within 0–90 degrees.")
    # The Dell bridge can exercise its complete command path in dry-run mode
    # before any servo calibration exists. This branch cannot move hardware.
    if not HARDWARE_ENABLED:
        return response("dry_run", channel=channel, angle=round(angle, 2))
    item = get_channel_config(channel)
    angle_min = float(item["angle_min"])
    angle_max = float(item["angle_max"])
    if not 0 <= angle_min < angle_max <= 90:
        raise ValueError(f"Channel {channel} angle limits are invalid.")
    if not angle_min <= angle <= angle_max:
        raise ValueError(
            f"Angle {angle:g} degrees is outside channel {channel} limits "
            f"({angle_min:g}-{angle_max:g})."
        )
    pulse_min = float(item["pulse_min_us"])
    pulse_max = float(item["pulse_max_us"])
    ratio = (angle - angle_min) / (angle_max - angle_min)
    if item.get("pulse_direction", "increasing") == "decreasing":
        pulse_us = pulse_max - ratio * (pulse_max - pulse_min)
    else:
        pulse_us = pulse_min + ratio * (pulse_max - pulse_min)
    result = set_pulse(channel, pulse_us)
    result["angle"] = round(angle, 2)
    return result


def set_angles(angles: dict[str, Any]) -> dict[str, Any]:
    """Validate a coordinated multi-joint target completely before writing PWM."""
    global STOP_LATCHED
    if STOP_LATCHED:
        raise PermissionError("STOP is latched. Restart the Pi controller deliberately before issuing more commands.")
    if not isinstance(angles, dict) or not angles:
        raise ValueError("SET_ANGLES requires a non-empty channel-to-angle object.")
    normalized: dict[int, float] = {}
    for raw_channel, raw_angle in angles.items():
        channel = int(raw_channel)
        angle = float(raw_angle)
        if not 0 <= channel <= 6:
            raise ValueError("Coordinated arm targets are limited to channels 0-6.")
        if not math.isfinite(angle) or not 0 <= angle <= 90:
            raise ValueError(f"Channel {channel} angle must be finite and within 0–90 degrees.")
        normalized[channel] = angle
    if not HARDWARE_ENABLED:
        return response("dry_run", channels=normalized, hardware_moved=False)
    if not COORDINATED_MOTION_ENABLED:
        raise PermissionError("Coordinated motion is locked until calibration review.")
    if not all_arm_channels_calibrated():
        raise PermissionError("Coordinated motion is locked until all seven servo channels are calibrated.")
    if not logical_limits():
        raise PermissionError("Shoulder calibration must preserve the verified opposite-direction mapping.")
    if (4 in normalized or 5 in normalized) and (4 not in normalized or 5 not in normalized or normalized[4]!=normalized[5]):
        raise ValueError("Both shoulder motors require the same logical target in one frame.")
    # Build and validate the entire PWM plan before changing any channel.
    pwm_plan: dict[int, int] = {}
    for channel, angle in normalized.items():
        item = get_channel_config(channel)
        angle_min = float(item["angle_min"])
        angle_max = float(item["angle_max"])
        if not angle_min <= angle <= angle_max:
            raise ValueError(f"Channel {channel} angle {angle:g} is outside calibrated limits ({angle_min:g}-{angle_max:g}).")
        pulse_min = float(item["pulse_min_us"])
        pulse_max = float(item["pulse_max_us"])
        ratio = (angle - angle_min) / (angle_max - angle_min)
        if item.get("pulse_direction", "increasing") == "decreasing":
            pulse_us = pulse_max - ratio * (pulse_max - pulse_min)
        else:
            pulse_us = pulse_min + ratio * (pulse_max - pulse_min)
        pwm_plan[channel] = pulse_to_duty_cycle(pulse_us)
    if pca is None:
        raise RuntimeError("PCA9685 hardware is not initialized.")
    try:
        for channel, duty_cycle in pwm_plan.items():
            pca.channels[channel].duty_cycle = duty_cycle
    except Exception:
        STOP_LATCHED = True
        raise
    return response("moved", channels=normalized, hardware_moved=True)

def all_arm_channels_calibrated() -> bool:
    """Require all seven arm joints before accepting coordinated angle motion."""
    for channel in range(7):
        item = CHANNELS.get(str(channel))
        if not isinstance(item, dict) or item.get("enabled") is not True:
            return False
        if item.get("calibration_verified") is not True:
            return False
        pulse_min = item.get("pulse_min_us")
        pulse_max = item.get("pulse_max_us")
        angle_min = item.get("angle_min")
        angle_max = item.get("angle_max")
        if not isinstance(pulse_min, (int, float)) or not isinstance(pulse_max, (int, float)):
            return False
        if not 400 <= pulse_min < pulse_max <= 2600:
            return False
        if not isinstance(angle_min, (int, float)) or not isinstance(angle_max, (int, float)):
            return False
        if not 0 <= angle_min < angle_max <= 90:
            return False
        if item.get("pulse_direction", "increasing") not in ("increasing", "decreasing"):
            return False
    return True


def logical_limits():
    if not all_arm_channels_calibrated():
        return {}
    names = {"gripper":0,"wrist_rotation":1,"wrist_pitch":2,"elbow":3,"shoulder":4,"base":6}
    a,b=CHANNELS["4"],CHANNELS["5"]
    if (a.get("pulse_direction","increasing")!="increasing" or b.get("pulse_direction")!="decreasing"
            or a["angle_min"]!=b["angle_min"] or a["angle_max"]!=b["angle_max"]
            or abs(a["pulse_min_us"]+b["pulse_max_us"]-3500)>0.01
            or abs(a["pulse_max_us"]+b["pulse_min_us"]-3500)>0.01):
        return {}
    return {name:[CHANNELS[str(ch)]["angle_min"],CHANNELS[str(ch)]["angle_max"]] for name,ch in names.items()}


def calibration_jog(channel: int, pulse_us: float) -> dict[str, Any]:
    """Move one unloaded servo by a tightly bounded pulse during calibration only."""
    if STOP_LATCHED:
        raise PermissionError("STOP is latched. Restart the Pi controller deliberately before issuing more commands.")
    if not HARDWARE_ENABLED or not CALIBRATION_MODE or pca is None:
        raise PermissionError(
            "Calibration jog requires IRIS_ENABLE_HARDWARE=1 and IRIS_CALIBRATION_MODE=1."
        )
    if channel != CALIBRATION_CHANNEL:
        raise ValueError("Only the explicitly selected calibration channel is authorized.")
    center = 1550 if channel == 1 else 1500
    bench = (CH2_BENCH and channel == 2) or (CH3_BENCH and channel == 3) or (SHOULDER_BENCH and channel == CALIBRATION_CHANNEL and channel in (4, 5)) or (BASE_UNLOADED and channel == 6) or (WRIST_BENCH and channel == 1) or (CLAW_BENCH and channel == 0)
    low, high = (1000, 2000) if bench else (center - 25, center + 25)
    if not low <= pulse_us <= high or (pulse_us - center) % 5 != 0:
        raise ValueError("Calibration requires the selected reference ±25 us in 5 us steps.")
    if not math.isfinite(pulse_us):
        raise ValueError("Pulse width must be a finite number.")
    item = CHANNELS.get(str(channel))
    if not isinstance(item, dict):
        raise ValueError(f"Channel {channel} has no calibration entry.")
    jog_min = item.get("jog_min_us")
    jog_max = item.get("jog_max_us")
    if BASE_BENCH and channel == 6 and not BASE_UNLOADED:
        jog_min, jog_max = 1475, 1525
    elif bench:
        jog_min, jog_max = 1000, 2000
    if not isinstance(jog_min, (int, float)) or not isinstance(jog_max, (int, float)):
        raise ValueError(f"Channel {channel} has no temporary jog window.")
    if not 400 <= jog_min < jog_max <= 2600:
        raise ValueError(f"Channel {channel} temporary jog window is invalid.")
    if not jog_min <= pulse_us <= jog_max:
        raise ValueError(
            f"Pulse {pulse_us:g} us is outside the temporary channel {channel} "
            f"jog window ({jog_min:g}-{jog_max:g} us)."
        )
    global LAST_JOG, LAST_JOG_TIME
    if channel in (0, 1, 3) or bench or BASE_BENCH:
        if LAST_JOG is None and pulse_us != center:
            raise ValueError("Start at the selected joint reference.")
        if not bench and LAST_JOG is not None and abs(pulse_us - LAST_JOG) > 5:
            raise ValueError("Only 5 us per command is allowed.")
        if time.monotonic() - LAST_JOG_TIME < (0.04 if bench or BASE_BENCH else 1):
            raise ValueError("Wait at least 40 ms in isolated bench mode, otherwise one second.")
    pca.channels[channel].duty_cycle = pulse_to_duty_cycle(pulse_us)
    LAST_JOG, LAST_JOG_TIME = pulse_us, time.monotonic()
    return response(
        "calibration_jogged",
        hardware_moved=True,
        channel=channel,
        pulse_us=round(pulse_us, 1),
        temporary_jog=True,
    )


def handle_command(command: dict[str, Any]) -> dict[str, Any]:
    with COMMAND_LOCK:
        return _handle_command(command)


def gripper_ready() -> bool:
    if not (HARDWARE_ENABLED and not STOP_LATCHED and not COORDINATED_MOTION_ENABLED
            and os.environ.get("IRIS_GRIPPER_ONLY", "0") == "1"):
        return False
    try:
        cfg = get_channel_config(0)
        return (cfg.get("angle_min") == 0 and cfg.get("angle_max") == 90
                and cfg.get("pulse_direction") in ("increasing", "decreasing"))
    except (ValueError, PermissionError):
        return False


GRIPPER_DRAFT = {}
GRIPPER_WIZARD_PULSE = None
GRIPPER_WIZARD_TIME = 0.0

def wizard_ready():
    return HARDWARE_ENABLED and GRIPPER_ONLY and CALIBRATION_CHANNEL == 0 and not COORDINATED_MOTION_ENABLED and not STOP_LATCHED and pca is not None and not gripper_ready()

def gripper_wizard(command):
    global GRIPPER_WIZARD_PULSE, GRIPPER_WIZARD_TIME
    if not wizard_ready():
        raise PermissionError("CH0 wizard unavailable or calibration already saved.")
    if command.get("confirm") is not True:
        raise PermissionError("Operator confirmation required.")
    op=command.get("operation")
    if op=="jog":
        step=command.get("step")
        if type(step) is not int or step not in (-10,0,10):
            raise ValueError("Only individual 10 us steps or initial reference allowed.")
        if GRIPPER_WIZARD_PULSE is None:
            if step!=0: raise ValueError("Initialize at reference first.")
            target=1500
        else:
            if step==0: raise ValueError("Already initialized.")
            target=GRIPPER_WIZARD_PULSE+step
        if not 1000<=target<=2000: raise ValueError("Provisional pulse boundary reached.")
        if time.monotonic()-GRIPPER_WIZARD_TIME<1: raise ValueError("Wait one second between steps.")
        pca.channels[0].duty_cycle=pulse_to_duty_cycle(target)
        GRIPPER_WIZARD_PULSE=target
        GRIPPER_WIZARD_TIME=time.monotonic()
    elif op in ("open","closed"):
        if GRIPPER_WIZARD_PULSE is None: raise ValueError("Initialize first.")
        GRIPPER_DRAFT[op]=GRIPPER_WIZARD_PULSE
    elif op=="save":
        if set(GRIPPER_DRAFT)!={"open","closed"} or GRIPPER_DRAFT["open"]==GRIPPER_DRAFT["closed"]:
            raise ValueError("Record two distinct mechanically verified endpoints.")
        low,high=sorted(GRIPPER_DRAFT.values())
        profile=dict(CHANNELS["0"],enabled=True,calibration_verified=True,angle_min=0,angle_max=90,
                     pulse_min_us=low,pulse_max_us=high,pulse_direction="increasing" if GRIPPER_DRAFT["open"]>GRIPPER_DRAFT["closed"] else "decreasing")
        GRIPPER_PROFILE.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
        tmp=GRIPPER_PROFILE.with_suffix(".tmp")
        with tmp.open("w") as f:
            os.chmod(tmp,0o600)
            json.dump(profile,f,indent=2)
        os.replace(tmp,GRIPPER_PROFILE)
        CHANNELS["0"]=profile
    else: raise ValueError("Unknown calibration operation.")
    return response("ok",pulse_us=GRIPPER_WIZARD_PULSE,endpoints=dict(GRIPPER_DRAFT),saved=gripper_ready())

GRIPPER_LAST_TIME = 0.0
GRIPPER_LAST_TARGET = None

def unified_bench(command):
    global UNIFIED_JOINT, UNIFIED_LAST, UNIFIED_TIME, STOP_LATCHED
    if STOP_LATCHED or pca is None:
        raise PermissionError("Bench stopped or unavailable.")
    action = command.get("command")
    if action == "BENCH_SELECT":
        joint = command.get("joint")
        if type(joint) is not int or joint not in (0,1,2,3,4,6):
            raise ValueError("Invalid joint.")
        if command.get("power_off") is not True or command.get("isolated") is not True:
            raise PermissionError("Switch only with servo power off, linkage removed and other servos disconnected.")
        try:
            for ch in range(7):
                pca.channels[ch].duty_cycle = 0
        except Exception:
            STOP_LATCHED = True
            raise
        UNIFIED_JOINT, UNIFIED_LAST, UNIFIED_TIME = joint, None, 0.0
        return response("bench_selected", joint=joint)
    if action != "BENCH_JOG" or UNIFIED_JOINT is None or command.get("joint") != UNIFIED_JOINT or command.get("isolated") is not True:
        raise PermissionError("Select isolated joint first.")
    value = command.get("value")
    if type(value) not in (int,float) or not math.isfinite(value):
        raise ValueError("Finite target required.")
    pair = UNIFIED_JOINT == 4
    reference = 0 if pair else (1550 if UNIFIED_JOINT == 1 else 1500)
    if pair:
        if not 0 <= value <= 90: raise ValueError("Pair angle outside 0–90.")
    elif not 1000 <= value <= 2000 or value % 5 != 0:
        raise ValueError("Pulse outside 1000–2000 us or not a 5 us increment.")
    if UNIFIED_LAST is None and value != reference:
        raise ValueError("Initialize at reference first.")
    if UNIFIED_LAST is not None and abs(value-UNIFIED_LAST) > (5 if pair else 50):
        raise ValueError("Step too large.")
    if time.monotonic()-UNIFIED_TIME < 0.04:
        raise ValueError("Bench rate limit.")
    try:
        if pair:
            pulse = 1500 + 5*round(value*100/90)
            pca.channels[4].duty_cycle = pulse_to_duty_cycle(pulse)
            pca.channels[5].duty_cycle = pulse_to_duty_cycle(3500-pulse)
        else:
            pca.channels[UNIFIED_JOINT].duty_cycle = pulse_to_duty_cycle(value)
    except Exception:
        STOP_LATCHED = True
        raise
    UNIFIED_LAST, UNIFIED_TIME = value, time.monotonic()
    return response("bench_jogged", joint=UNIFIED_JOINT, value=value, hardware_moved=True)


def _handle_command(command: dict[str, Any]) -> dict[str, Any]:
    global STOP_LATCHED, GRIPPER_LAST_TIME, GRIPPER_LAST_TARGET, PAIR_ANGLE, PAIR_TIME
    action = str(command.get("command", "")).upper()

    if action == "PING":
        return response(
            "ok",
            controller="raspberry_pi_pca9685",
            frequency_hz=FREQUENCY_HZ,
            calibrated_channels=[
                int(ch) for ch, cfg in CHANNELS.items()
                if isinstance(cfg, dict) and cfg.get("enabled") is True
            ],
            full_arm_ready=all_arm_channels_calibrated(),
            logical_limits=logical_limits(),
            gripper_only_ready=gripper_ready(),
            gripper_wizard_ready=wizard_ready(),
            gripper_wizard_pulse=GRIPPER_WIZARD_PULSE,
            gripper_wizard_endpoints=dict(GRIPPER_DRAFT),
            gripper_last_target=GRIPPER_LAST_TARGET,
            ch2_bench=CH2_BENCH,
            ch3_bench=CH3_BENCH,
            shoulder_bench=SHOULDER_BENCH,
            base_bench=BASE_BENCH,
            base_unloaded=BASE_UNLOADED,
            wrist_bench=WRIST_BENCH,
            claw_bench=CLAW_BENCH,
            unified_bench=UNIFIED_BENCH,
            unified_joint=UNIFIED_JOINT,
            unified_last=UNIFIED_LAST,
            pair_bench=PAIR_BENCH,
            pair_angle=PAIR_ANGLE,
            calibration_mode=CALIBRATION_MODE,
            calibration_channel=CALIBRATION_CHANNEL,
            calibration_reference_us=1550 if CALIBRATION_CHANNEL == 1 else 1500,
            last_jog_us=LAST_JOG,
            coordinated_motion_enabled=COORDINATED_MOTION_ENABLED,
            stop_latched=STOP_LATCHED,
        )

    if action == "STOP":
        # Latch the command path but preserve the last PWM setpoints so a
        # gravity-loaded arm does not suddenly lose servo holding torque.
        STOP_LATCHED = True
        return response(
            "stopped",
            outputs_held=bool(HARDWARE_ENABLED),
            outputs_disabled=False,
            stop_latched=True,
            message="Last PWM setpoints are held. Commands are blocked until the Pi controller process is restarted.",
        )

    if UNIFIED_BENCH:
        return unified_bench(command)

    if PAIR_BENCH:
        if action != "PAIR_JOG" or STOP_LATCHED:
            raise PermissionError("Pair bench permits only PAIR_JOG, PING and STOP.")
        angle = command.get("angle")
        if type(angle) not in (int, float) or not math.isfinite(angle) or not 0 <= angle <= 90 or command.get("uncoupled") is not True:
            raise ValueError("Uncoupled bench confirmation and finite angle 0–90 required.")
        if PAIR_ANGLE is None and angle != 0:
            raise ValueError("Initialize at zero before commanding a target.")
        if time.monotonic()-PAIR_TIME < 0.025:
            raise ValueError("Pair rate limit.")
        pulse = 1500 + 5*round(angle*100/90)
        try:
            for ch in (4,5):
                pca.channels[ch].duty_cycle = pulse_to_duty_cycle(pulse if ch == 4 else 3500-pulse)
        except Exception:
            STOP_LATCHED = True
            raise
        PAIR_ANGLE, PAIR_TIME = angle, time.monotonic()
        return response("pair_jogged", angle=angle, pulses_us={"4":pulse,"5":3500-pulse}, hardware_moved=True)

    if (CH2_BENCH or CH3_BENCH or SHOULDER_BENCH or BASE_BENCH or WRIST_BENCH or CLAW_BENCH) and action != "CALIBRATION_JOG":
        raise PermissionError("Isolated bench permits only selected channel jog, PING and STOP.")

    if action == "GRIPPER_CALIBRATE":
        return gripper_wizard(command)

    if action == "GRIPPER_ENDPOINT":
        if not gripper_ready():
            raise PermissionError("Gripper-only mode requires verified mechanical endpoints and explicit startup authorization.")
        angle = command.get("angle")
        if type(angle) is not int or angle not in (0, 90):
            raise ValueError("Gripper accepts exactly 0 or 90 degrees.")
        if time.monotonic() - GRIPPER_LAST_TIME < 2:
            raise ValueError("Gripper rate limit.")
        if angle == GRIPPER_LAST_TARGET:
            return response("unchanged", channel=0, angle=angle)
        result = set_angle(0, angle)
        GRIPPER_LAST_TIME = time.monotonic()
        GRIPPER_LAST_TARGET = angle
        return result

    if GRIPPER_ONLY:
        raise PermissionError("Only gripper commands are allowed in gripper-only mode.")

    if action == "SET_ANGLE":
        if HARDWARE_ENABLED and not COORDINATED_MOTION_ENABLED:
            raise PermissionError(
                "Coordinated motion is locked. Set IRIS_ALLOW_COORDINATED_MOTION=1 only after calibration and review."
            )
        if HARDWARE_ENABLED and not all_arm_channels_calibrated():
            raise PermissionError(
                "Coordinated angle motion is locked until all seven servo channels are calibrated."
            )
        channel = int(command["channel"])
        angle = float(command["angle"])
        if HARDWARE_ENABLED and channel in (4,5):
            raise PermissionError("Use paired SET_ANGLES for shoulder.")
        return set_angle(channel, angle)

    if action == "SET_ANGLES":
        return set_angles(command.get("angles", {}))
    if action == "SET_PULSE":
        if HARDWARE_ENABLED:
            raise PermissionError("Direct hardware pulses are disabled; use the restricted calibration jog.")
        channel = int(command["channel"])
        pulse_us = float(command["pulse_us"])
        return set_pulse(channel, pulse_us)

    if action == "CALIBRATION_JOG":
        channel = int(command["channel"])
        pulse_us = float(command["pulse_us"])
        return calibration_jog(channel, pulse_us)

    raise ValueError(
        "Unsupported command. Use PING, STOP, SET_ANGLE, SET_ANGLES, SET_PULSE, or CALIBRATION_JOG."
    )


class IRISRequestHandler(socketserver.StreamRequestHandler):
    def handle(self) -> None:
        client_ip = self.client_address[0]
        if client_ip not in {"127.0.0.1", "::1"}:
            self.wfile.write((json.dumps(response("rejected", error="Local Pi connections only; use Bluetooth RFCOMM remotely")) + "\n").encode())
            return

        while True:
            raw_line = self.rfile.readline(MAX_LINE_BYTES + 1)
            if not raw_line:
                return
            if len(raw_line) > MAX_LINE_BYTES or not raw_line.endswith(b"\n"):
                self.wfile.write((json.dumps(response("rejected", error="Request too large")) + "\n").encode())
                return
            try:
                request = json.loads(raw_line.decode("utf-8"))
                result = handle_command(request)
            except Exception as exc:
                result = response("rejected", error=str(exc))
            self.wfile.write((json.dumps(result) + "\n").encode())
            self.wfile.flush()


class ThreadedTCPServer(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True


if __name__ == "__main__":
    print(f"IRIS Pi controller listening on {HOST}:{PORT}")
    print("TCP endpoint is loopback-only; remote Dell commands use Bluetooth RFCOMM.")
    try:
        with ThreadedTCPServer((HOST, PORT), IRISRequestHandler) as server:
            server.serve_forever()
    except KeyboardInterrupt:
        print("\nIRIS Pi controller stopping.")
    finally:
        if pca is not None:
            pca.deinit()
