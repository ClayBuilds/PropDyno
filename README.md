# Prop Dyno

A propeller dynamometer for small drone props. Attach a motor, propeller, and ESC to the test stand; the system automatically sweeps PWM from 1000–2000 µs while simultaneously measuring thrust and current draw, then saves the data and generates plots.

Video of the dyno in action:
https://youtu.be/SdyiRs9KMqo

More pictures, project info:
https://www.clay-p-mcpherson.com/projects/underwater-propellor-testing-dyno/

---

## Repository structure

```
arduino_sketch/dynamometer/dynamometer.ino  — Arduino firmware
python_app/dynamometer.py                   — Host data acquisition app
BOM.xlsx                                    — Bill of materials
graphs/                                     — Example output graphs (included)
```

---

## What it does

- Sweeps ESC PWM from 1000 → 2000 µs in 10 µs steps (~101 points)
- At each step measures thrust (load cell via HX711) and current draw (ACS37800 power meter)
- Produces a timestamped `.txt` CSV data file and three matplotlib PNG graphs per run:
  - Current (A) vs PWM (µs)
  - Thrust (lbs) vs PWM (µs)
  - Thrust (lbs) vs Current (A)

---

## How it works — Arduino firmware

The firmware implements a simple state machine: **WAITING → RUNNING → DONE → WAITING**.

1. On startup, arms the ESC by holding PWM at 1000 µs for 3 seconds, then sends `READY` over serial.
2. On receiving `S` from the host, ramps PWM from 1000 → 2000 µs in 10 µs steps with a 500 ms dwell per step.
3. Each step reads the HX711 (thrust, lbs) and ACS37800 (current, A) via I²C.
4. Outputs one CSV line per step: `PWM_us, Thrust_lbs, Current_A`
5. Sends `DONE` when the ramp completes and returns to WAITING.

---

## How it works — Python host app

1. Auto-detects the Arduino serial port (115200 baud).
2. Waits for `READY`, then prompts you to connect the ESC and wait for arming beeps.
3. Sends `S` to start the test; streams ~101 data points with a live display.
4. Saves a timestamped `.txt` data file in the script directory.
5. Generates and saves three PNG plots automatically.

---

## Wiring diagram (Arduino Uno)

```
ARDUINO UNO          COMPONENT
─────────────────────────────────────────────
D2               ←   HX711 DOUT
D3               →   HX711 CLK
D9               →   ESC signal wire (PWM)
GND              —   ESC GND (signal ground)
A4 (SDA)         ↔   ACS37800 SDA
A5 (SCL)         ↔   ACS37800 SCL
5V / GND         —   HX711 VCC/GND
3.3V / GND       —   ACS37800 3v3/GND

HX711 E+/E-/A+/A-  ↔  TAL220B load cell wires (per HX711 color code)

Battery → ESC → Motor
ACS37800 inline on the positive motor power lead (measures current to motor)
```

---

## Requirements

**Python 3** with:
- `pyserial`
- `matplotlib`

**Arduino IDE** with libraries:
- `HX711` by bogde
- `SparkFun ACS37800` by SparkFun

---

## Usage

1. Upload `arduino_sketch/dynamometer/dynamometer.ino` to the Arduino Uno.
2. Run `python3 python_app/dynamometer.py` with the Arduino plugged into USB
3. Follow the on-screen prompts: connect the ESC, wait for arming beeps, then press `y`.
4. Data and graphs are saved automatically in the script directory.

---

## Calibration note

The load cell calibration factor (`198673.0`) was derived using a 5 lb reference weight. If you replace the load cell, recalibrate by adjusting `CALIBRATION_FACTOR` in the firmware.

---

## Safety

- **Never attach a propeller during ESC arming** — the motor may spin unexpectedly at startup.
- Keep hands and loose items clear of the propeller during the test sweep.
- Ensure the ESC is rated for your motor's maximum current draw.

---

## BOM

See [`BOM.xlsx`](BOM.xlsx) for the full bill of materials with part numbers, links, and pricing.

---

## Example graphs

The `graphs/` folder contains example output graphs from a test run.
