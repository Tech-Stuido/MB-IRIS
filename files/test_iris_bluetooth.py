#!/usr/bin/env python3
"""Safe Dell-side Bluetooth connectivity test: sends PING only, never movement."""
from __future__ import annotations

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from iris_bluetooth_client import BluetoothServoClient


def main() -> int:
    address = os.environ.get("IRIS_BT_PI_MAC", "").strip()
    if not address:
        print("Set IRIS_BT_PI_MAC to the paired Raspberry Pi Bluetooth MAC address.")
        return 2
    client = BluetoothServoClient(address)
    try:
        result = client.ping()
        print("MB IRIS Bluetooth PING:")
        print(result)
        if result.get("status") != "ok":
            print("Bluetooth link responded, but the Pi controller did not report OK.")
            return 1
        if result.get("hardware_moved") is not False:
            print("Unexpected PING response; do not continue.")
            return 1
        print("SUCCESS: Dell ↔ Pi Bluetooth link works. PING did not move hardware.")
        return 0
    finally:
        client.close()


if __name__ == "__main__":
    raise SystemExit(main())
