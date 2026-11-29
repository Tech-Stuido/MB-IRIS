"""Bluetooth Classic RFCOMM client for the MB IRIS Raspberry Pi controller.

The Dell and Pi must be paired in the operating system first. Bluetooth
pairing replaces the old shared IRIS_TOKEN for this transport; the Pi also
checks the paired Dell MAC address against its allow-list.
"""
from __future__ import annotations

import json
import os
import socket
import threading
from typing import Any


class BluetoothServoClient:
    """JSON-lines client over a paired Bluetooth Classic RFCOMM connection."""

    def __init__(self, address: str, channel: int | None = None, timeout: float = 2.0):
        if not address or address.upper() in {"00:00:00:00:00:00", "ANY"}:
            raise ValueError("Set IRIS_BT_PI_MAC to the Raspberry Pi Bluetooth MAC address.")
        self.address = address.upper()
        self.channel = int(channel if channel is not None else os.environ.get('IRIS_BT_CHANNEL', '1'))
        self.timeout = float(timeout)
        self._socket: socket.socket | None = None
        self._reader: Any = None
        self._lock = threading.Lock()

    def _close_unlocked(self) -> None:
        if self._reader is not None:
            try:
                self._reader.close()
            except OSError:
                pass
            self._reader = None
        if self._socket is not None:
            try:
                self._socket.close()
            except OSError:
                pass
            self._socket = None

    def close(self) -> None:
        with self._lock:
            self._close_unlocked()

    def _connect_unlocked(self) -> None:
        if self._socket is not None:
            return
        if not hasattr(socket, "AF_BLUETOOTH"):
            raise RuntimeError("Bluetooth RFCOMM requires Linux with BlueZ support.")
        sock = socket.socket(socket.AF_BLUETOOTH, socket.SOCK_STREAM, socket.BTPROTO_RFCOMM)
        sock.settimeout(self.timeout)
        try:
            sock.connect((self.address, self.channel))
        except Exception:
            sock.close()
            raise
        self._socket = sock
        self._reader = sock.makefile("rb")

    def request(self, command: str, **values: Any) -> dict[str, Any]:
        allowed = {"PING", "STOP", "SET_ANGLE", "SET_ANGLES", "SET_PULSE", "CALIBRATION_JOG"}
        action = str(command).upper()
        if action not in allowed:
            raise ValueError(f"Unsupported IRIS command: {action}")
        payload = {"command": action, **values}
        encoded = (json.dumps(payload, separators=(",", ":")) + "\n").encode("utf-8")
        with self._lock:
            attempts = 2 if action == "PING" else 1
            for attempt in range(attempts):
                try:
                    self._connect_unlocked()
                    assert self._socket is not None and self._reader is not None
                    self._socket.sendall(encoded)
                    line = self._reader.readline(4097)
                    if not line or len(line) > 4096:
                        raise ConnectionError("Pi returned no valid Bluetooth response.")
                    result = json.loads(line.decode("utf-8"))
                    if not isinstance(result, dict):
                        raise ValueError("Pi response was not a JSON object.")
                    return result
                except (OSError, ValueError, json.JSONDecodeError) as exc:
                    self._close_unlocked()
                    if attempt == attempts - 1:
                        return {"status": "error", "hardware_moved": None, "execution_unknown": action != "PING", "error": str(exc)}
        return {"status": "error", "hardware_moved": False, "error": "Bluetooth connection failed."}

    def ping(self) -> dict[str, Any]:
        return self.request("PING")

    def stop(self) -> dict[str, Any]:
        return self.request("STOP")

    def set_angle(self, channel: int, angle: float) -> dict[str, Any]:
        return self.request("SET_ANGLE", channel=int(channel), angle=float(angle))

    def set_angles(self, angles: dict[int | str, float]) -> dict[str, Any]:
        normalized = {str(int(ch)): float(angle) for ch, angle in angles.items()}
        return self.request("SET_ANGLES", angles=normalized)

    def set_pulse(self, channel: int, pulse_us: float) -> dict[str, Any]:
        return self.request("SET_PULSE", channel=int(channel), pulse_us=float(pulse_us))

    def calibration_jog(self, channel: int, pulse_us: float) -> dict[str, Any]:
        return self.request("CALIBRATION_JOG", channel=int(channel), pulse_us=float(pulse_us))
