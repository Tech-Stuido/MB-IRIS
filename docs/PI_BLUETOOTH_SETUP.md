# MB IRIS — Raspberry Pi Bluetooth Classic Server

This server accepts commands from the paired Dell over Bluetooth Classic
RFCOMM. The Pi remains the only device that talks to the PCA9685.

## Requirements

- Raspberry Pi OS / Debian with Bluetooth hardware and BlueZ.
- Dell and Pi paired and trusted using `bluetoothctl`.
- Python dependencies from `pi/requirements.txt`.
- The Dell Bluetooth MAC address, entered into the Pi allow-list.

No shared application token is used. The Pi requires BOTH Bluetooth pairing
at the operating-system level and an exact Dell MAC allow-list match. The
controller's calibration and hardware safety gates still apply.

## Pair the devices

On the Pi:

```bash
sudo apt update
sudo apt install -y bluez
sudo systemctl enable --now bluetooth
bluetoothctl
```

At the Bluetooth prompt:

```text
power on
agent on
default-agent
discoverable on
pairable on
scan on
```

Find the Dell in the scan output, then pair and trust it (replace the example):

```text
pair AA:BB:CC:DD:EE:FF
trust AA:BB:CC:DD:EE:FF
scan off
quit
```

On the Dell, pair and trust the Pi as described in
[DELL_BLUETOOTH_SETUP.md](DELL_BLUETOOTH_SETUP.md). Record the MAC address
of each device. The Pi needs the Dell MAC; the Dell needs the Pi MAC.

## Start the Pi server — dry-run first

From the repository root on the Pi:

```bash
cd ~/MB-IRIS
python3 -m pip install -r pi/requirements.txt
export IRIS_ALLOWED_DELL_BT_MAC="AA:BB:CC:DD:EE:FF"
export IRIS_ENABLE_HARDWARE=0
export IRIS_CALIBRATION_MODE=0
python3 pi/iris_bluetooth_server.py
```

Replace the MAC with the Dell's Bluetooth MAC. Keep the hardware gate OFF
for the first connection test. The server will reject every other Bluetooth
MAC address.

## Test from the Dell

After the Pi server is running, follow the safe PING test in
[DELL_BLUETOOTH_SETUP.md](DELL_BLUETOOTH_SETUP.md). Set
`IRIS_BT_PI_MAC` to the Pi's Bluetooth MAC address. The test sends PING
only and must report `hardware_moved: false`.

## Notes

- The RFCOMM server uses channel 1 by default; set `IRIS_BT_CHANNEL` on the
  Pi and `IRIS_BT_CHANNEL` on the Dell only if changing it (Dell client
  currently defaults to channel 1).
- Do not set `IRIS_ENABLE_HARDWARE=1` for the first connection test.
- Do not enable a servo channel until its exact mechanical joint is calibrated
  and explicitly verified. Coordinated motion remains disabled by default.
- The local calibration web page is separate from this Bluetooth link.
