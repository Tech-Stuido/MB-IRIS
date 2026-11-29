# MB IRIS — Dell ↔ Raspberry Pi Bluetooth (Classic)

This is the Dell-side setup for the Bluetooth Classic RFCOMM link. The Dell
runs vision, AI, and IK; the Pi remains the PCA9685 hardware controller.

## Current status

- `files/iris_bluetooth_client.py` implements the Dell RFCOMM client.
- `files/test_iris_bluetooth.py` sends a PING only; it never sends a movement command.
- The matching Pi RFCOMM server and paired-device allow-list must be installed
  before this test can connect.
- The main vision bridge is not switched to Bluetooth until the PING test passes.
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

The Pi must also pair and trust the Dell. The Pi server setup will document
that side and configure the Dell MAC as its only allowed Bluetooth peer.

## Safe connection test

After the Pi RFCOMM server has been installed and started:

```bash
cd ~/MB-IRIS
source .venv/bin/activate
export IRIS_BT_PI_MAC="AA:BB:CC:DD:EE:FF"
python3 files/test_iris_bluetooth.py
```

A successful test prints the Pi controller status. This test sends only
`PING`; it does not send servo targets or move the arm.

## Important

Bluetooth pairing is the link-level trust mechanism, not a substitute for
mechanical calibration or the Pi's command safety gates. Keep all servo
channels disabled and hardware output off while testing the connection.
The Pi server will bind the existing TCP controller to loopback so the Dell
cannot bypass the Bluetooth link over the LAN. The local Pi calibration page
will also use loopback and will not need a token.
