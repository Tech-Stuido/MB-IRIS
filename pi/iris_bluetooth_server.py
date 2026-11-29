#!/usr/bin/env python3
"""MB IRIS Bluetooth Classic RFCOMM server for Raspberry Pi.

Accepts JSON-lines commands from one explicitly allow-listed, paired Dell.
No application token is used: the Bluetooth link must be paired/trusted and
the connecting Dell MAC must match IRIS_ALLOWED_DELL_BT_MAC.

Servo safety gates live in iris_pca9685_server.py and remain authoritative.
"""
from __future__ import annotations

import json
import os
import socket
import threading

CONTROLLER_PORT = int(os.environ.get("IRIS_PI_PORT", "8766"))
# Remote transport is read-only during initial communication validation.
REMOTE_COMMANDS = {"PING", "STOP"}

def forward(request: dict) -> dict:
    if request.get("command") not in REMOTE_COMMANDS:
        return {"status": "rejected", "error": "Remote motion is locked during commissioning."}
    with socket.create_connection(("127.0.0.1", CONTROLLER_PORT), timeout=2.5) as conn:
        with conn.makefile("rwb") as stream:
            stream.write((json.dumps(request) + "\n").encode())
            stream.flush()
            raw = stream.readline(4097)
            if not raw or len(raw) > 4096 or not raw.endswith(b"\n"):
                raise ConnectionError("Invalid controller response")
            return json.loads(raw)

def rejected(message):
    return {"status": "rejected", "error": message, "hardware_moved": None}


RFCOMM_CHANNEL = int(os.environ.get("IRIS_BT_CHANNEL", "1"))
ALLOWED_DELL_MAC = os.environ.get("IRIS_ALLOWED_DELL_BT_MAC", "").strip().upper()
MAX_LINE_BYTES = 4096
STOP_EVENT = threading.Event()


def send_result(stream, result: dict) -> None:
    stream.write((json.dumps(result, separators=(",", ":")) + "\n").encode("utf-8"))
    stream.flush()


def serve_client(client: socket.socket, peer: str) -> None:
    print(f"Bluetooth connection from {peer}")
    try:
        stream = client.makefile("rwb")
        with stream:
            while not STOP_EVENT.is_set():
                raw = stream.readline(MAX_LINE_BYTES + 1)
                if not raw:
                    break
                if len(raw) > MAX_LINE_BYTES or not raw.endswith(b"\n"):
                    send_result(stream, rejected("Request too large or missing newline"))
                    break
                try:
                    request = json.loads(raw.decode("utf-8"))
                    if not isinstance(request, dict):
                        raise ValueError("Request must be a JSON object.")
                    result = forward(request)
                except Exception as exc:
                    result = rejected(str(exc))
                send_result(stream, result)
    except (OSError, ConnectionError) as exc:
        print(f"Bluetooth client {peer} disconnected: {exc}")
    finally:
        try:
            client.close()
        except OSError:
            pass
        print(f"Bluetooth connection closed: {peer}")


def main() -> int:
    if not hasattr(socket, "AF_BLUETOOTH") or not hasattr(socket, "BTPROTO_RFCOMM"):
        raise RuntimeError("This Python/Linux kernel does not expose Bluetooth RFCOMM sockets.")
    if not ALLOWED_DELL_MAC:
        raise RuntimeError(
            "Set IRIS_ALLOWED_DELL_BT_MAC to the Dell Bluetooth MAC address. "
            "The server refuses to accept connections without an explicit allow-list."
        )
    if len(ALLOWED_DELL_MAC.split(":")) != 6:
        raise RuntimeError("IRIS_ALLOWED_DELL_BT_MAC must be a Bluetooth MAC such as AA:BB:CC:DD:EE:FF.")

    listener = socket.socket(socket.AF_BLUETOOTH, socket.SOCK_STREAM, socket.BTPROTO_RFCOMM)
    listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    listener.bind(("", RFCOMM_CHANNEL))
    listener.listen(2)
    print(f"MB IRIS Bluetooth RFCOMM server listening on channel {RFCOMM_CHANNEL}")
    print(f"Only paired/allowed Dell MAC {ALLOWED_DELL_MAC} will be accepted.")
    print("Commissioning gateway: PING and STOP only; no direct I2C access.")
    try:
        while True:
            client, peer_info = listener.accept()
            peer_mac = str(peer_info[0]).upper() if isinstance(peer_info, tuple) else str(peer_info).upper()
            if peer_mac != ALLOWED_DELL_MAC:
                print(f"Rejected Bluetooth peer {peer_mac}; not on allow-list.")
                client.close()
                continue
            threading.Thread(
                target=serve_client,
                args=(client, peer_mac),
                daemon=True,
            ).start()
    except KeyboardInterrupt:
        print("\nMB IRIS Bluetooth server stopping.")
    finally:
        listener.close()

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
