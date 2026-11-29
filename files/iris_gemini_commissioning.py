#!/usr/bin/env python3
"""Gemini-powered commissioning planner. No actuator access, no camera upload."""
import json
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
    model = os.environ.get("IRIS_GEMINI_MODEL", "gemini-2.5-flash")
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

if __name__ == "__main__":
    print("IRIS Gemini planner — preview only; no hardware connection.")
    while True:
        try:
            message = input("IRIS> ")
            print(json.dumps(plan_command(message)))
        except (EOFError, KeyboardInterrupt):
            break
        except Exception as exc:
            print(str(exc))
