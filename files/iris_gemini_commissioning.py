#!/usr/bin/env python3
"""Gemini-powered commissioning planner. No actuator access, no camera upload."""
import json
import socket
import time
import os
import urllib.request
import urllib.error

JOINTS = {"gripper": 0, "wrist_rotation": 1, "wrist_pitch": 2}
ACTIONS = {"increase_pulse", "decrease_pulse", "reference", "unsupported"}

def validate_plan(plan):
    if not isinstance(plan, dict) or set(plan) != {"joint", "action"}:
        raise ValueError("Invalid model response schema.")
    if plan["joint"] not in JOINTS or plan["action"] not in ACTIONS:
        raise ValueError("Unsupported model action.")
    return plan

def plan_command(message):
    if not isinstance(message, str) or not 1 <= len(message.strip()) <= 300:
        raise ValueError("Enter an instruction of 1–300 characters.")
    key = os.environ.get("GEMINI_API_KEY", "")
    if not key:
        raise RuntimeError("Set GEMINI_API_KEY in the planner process environment.")
    model = os.environ.get("IRIS_GEMINI_MODEL", "gemini-robotics-er-2-preview")
    if not model or not all(c.isalnum() or c in "-_." for c in model):
        raise ValueError("Invalid Gemini model identifier.")
    prompt = (
        "Interpret one supervised robot calibration request. Return only JSON with "
        "joint: gripper, wrist_rotation, or wrist_pitch; action: increase_pulse, "
        "decrease_pulse, reference, or unsupported. No numeric targets, multiple "
        "steps, or autonomous tasks. Physical direction and angle mapping are "
        "unknown, so open, close, up, down, clockwise, degree targets and grasp "
        "requests MUST be unsupported. Only explicit pulse increase/decrease "
        "or reference requests are supported. Use unsupported when ambiguous."
    )
    body = {
        "systemInstruction": {"parts": [{"text": prompt}]},
        "contents": [{"role": "user", "parts": [{"text": message}]}],
        "generationConfig": {"temperature": 0, "responseMimeType": "application/json",
            "responseSchema": {"type": "OBJECT", "properties": {
                "joint": {"type": "STRING", "enum": list(JOINTS)},
                "action": {"type": "STRING", "enum": sorted(ACTIONS)}},
                "required": ["joint", "action"]}}
    }
    req = urllib.request.Request(
        "https://generativelanguage.googleapis.com/v1beta/models/" + model + ":generateContent",
        data=json.dumps(body).encode(), headers={"Content-Type": "application/json", "x-goog-api-key": key})
    try:
        with urllib.request.urlopen(req, timeout=25) as resp:
            result = json.loads(resp.read(65537))
        parts = result["candidates"][0]["content"]["parts"]
        return validate_plan(json.loads("".join(p.get("text", "") for p in parts if not p.get("thought"))))
    except urllib.error.HTTPError as exc:
        raise RuntimeError(f"Gemini API returned HTTP {exc.code}; check key/model/quota.") from None
    except (KeyError, IndexError, TypeError, ValueError):
        raise RuntimeError("Gemini returned no valid calibration plan.") from None

def controller_request(command):
    with socket.create_connection(("127.0.0.1", 8766), timeout=3) as sock:
        sock.sendall((json.dumps(command) + "\n").encode())
        with sock.makefile("rb") as stream:
            line = stream.readline(4097)
        if not line or len(line) > 4096 or not line.endswith(b"\n"):
            raise ConnectionError("Invalid controller response.")
        result = json.loads(line)
        if not isinstance(result, dict):
            raise ValueError("Invalid controller response.")
        return result

def target_for(plan, status):
    validate_plan(plan)
    if plan["action"] == "unsupported":
        raise ValueError("Instruction is not supported during calibration.")
    channel = JOINTS[plan["joint"]]
    if not (status.get("status") == "ok" and status.get("hardware_enabled") is True
            and status.get("calibration_mode") is True and status.get("stop_latched") is False
            and status.get("coordinated_motion_enabled") is False
            and status.get("calibration_channel") == channel):
        raise ValueError("Controller is not configured for this joint or movement is locked.")
    center = 1550 if channel == 1 else 1500
    if status.get("calibration_reference_us") != center:
        raise ValueError("Controller reference mismatch.")
    last = status.get("last_jog_us")
    if last is None:
        if plan["action"] != "reference":
            raise ValueError("Initialize the joint with a reference request first.")
        target = center
    else:
        if type(last) not in (int, float) or not center-25 <= last <= center+25 or last % 5:
            raise ValueError("Invalid prior pulse.")
        if plan["action"] == "reference":
            target = last + (5 if last < center else -5 if last > center else 0)
        else:
            target = last + (5 if plan["action"] == "increase_pulse" else -5)
    if not center-25 <= target <= center+25:
        raise ValueError("Temporary calibration limit reached.")
    return {"command": "CALIBRATION_JOG", "channel": channel, "pulse_us": int(target)}

if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--move", action="store_true", help="Enable confirmed single-joint physical calibration over SSH tunnel")
    args = parser.parse_args()
    print("IRIS Gemini — " + ("supervised physical calibration" if args.move else "preview only"))
    if args.move:
        print("One unloaded joint only. Remove linkage, support arm, keep power cutoff accessible.")
        print("Type STOP to latch controller; this holds PWM, not a physical power cutoff.")
    while True:
        try:
            message = input("IRIS> ").strip()
            if message.lower() in ("exit", "quit"):
                break
            if args.move and message.upper() == "STOP":
                print(controller_request({"command": "STOP"}))
                break
            plan = plan_command(message)
            print(json.dumps(plan))
            if not args.move:
                continue
            status = controller_request({"command": "PING"})
            command = target_for(plan, status)
            print("Proposed physical command:", json.dumps(command))
            if input("Confirm unloaded joint and execute this ONE pulse? Type MOVE: ") != "MOVE":
                print("Cancelled.")
                continue
            fresh = controller_request({"command": "PING"})
            if fresh != status or target_for(plan, fresh) != command:
                print("Controller changed; request cancelled.")
                continue
            try:
                result = controller_request(command)
            except Exception:
                print("Execution unknown. Cut servo power and inspect controller. No retry.")
                break
            print(json.dumps(result))
            if result.get("status") != "calibration_jogged":
                print("Command not acknowledged. Inspect before continuing.")
                break
            print("PWM acknowledged; physical position is not measured.")
            time.sleep(1.05)
        except (EOFError, KeyboardInterrupt):
            break
        except Exception as exc:
            print(str(exc))
