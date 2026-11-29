# MB IRIS — Dell ↔ Raspberry Pi Bluetooth (Classic)

This is the Dell-side setup for the Bluetooth Classic RFCOMM link. The Dell
runs vision, AI, and IK; the Pi remains the PCA9685 hardware controller.

## Current status

- `files/iris_bluetooth_client.py` implements the Dell RFCOMM client.
- `files/test_iris_bluetooth.py` sends a PING only; it never sends a movement command.
- The matching Pi RFCOMM server and paired-device allow-list must be installed
  before this test can connect.
- `files/iris_bridge.py` now defaults to Bluetooth RFCOMM (`IRIS_TRANSPORT=bluetooth`).
- No shared `IRIS_TOKEN` is used by this Bluetooth client. Pair the two devices
  in BlueZ first; the Pi server will additionally allow only the configured
  Dell Bluetooth MAC address.

## Dell setup (Ubuntu)

Install BlueZ tools if they are not already present:

```bash
sudo apt update
sudo apt install -y bluez
sudo systemctl enable --now bluetooth
bluetoothctl
```

At the `bluetoothctl` prompt:

```text
power on
agent on
default-agent
scan on
```

Find the Raspberry Pi in the scan output. Record its Bluetooth MAC address.
Pair and trust it (replace the example address):

```text
pair AA:BB:CC:DD:EE:FF
trust AA:BB:CC:DD:EE:FF
connect AA:BB:CC:DD:EE:FF
scan off
quit
```

The Pi must also pair and trust the Dell. Configure the Dell MAC on the Pi
as its only allowed Bluetooth peer using `IRIS_ALLOWED_DELL_BT_MAC`.

## Safe connection test

After following `PI_BLUETOOTH_SETUP.md` on the Pi and starting its RFCOMM server, first run the PING test below:

```bash
cd ~/MB-IRIS
source .venv/bin/activate
export IRIS_BT_PI_MAC="AA:BB:CC:DD:EE:FF"
python3 files/test_iris_bluetooth.py
```

A successful test prints the Pi controller status. This test sends only
`PING`; it does not send servo targets or move the arm.

## Important

Bluetooth pairing and the Pi MAC allow-list provide link trust checks, not a
substitute for mechanical calibration or the Pi command safety gates. Keep
all servo channels disabled and hardware output off while testing. The Pi TCP
controller is loopback-only, and the local calibration page needs no token.
The Dell client supports `IRIS_BT_CHANNEL` (default 1).


## Start the full Dell vision bridge

After the PING-only test succeeds, configure the bridge to use the Pi's Bluetooth MAC address:

```bash
cd ~/MB-IRIS
export IRIS_TRANSPORT=bluetooth
export IRIS_BT_PI_MAC="AA:BB:CC:DD:EE:FF"
python3 files/iris_bridge.py
```

Replace the example MAC with the Pi's Bluetooth address. The bridge now defaults to Bluetooth; no `IRIS_TOKEN` is needed. The bridge can calculate IK and vision targets, but the Pi will reject physical servo movement unless its calibration and hardware gates permit it.
