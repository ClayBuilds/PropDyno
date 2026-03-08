
"""
dynamometer.py
Propeller Dynamometer — Host Data Acquisition Program

Connects to the Arduino dynamometer controller over USB serial,
triggers a throttle sweep, collects thrust and current data,
saves results to a timestamped text file, and generates three plots.

Requirements:
    pip install pyserial matplotlib

Usage:
    python3 dynamometer.py
"""

import sys
import time
import datetime
import os

import serial
import serial.tools.list_ports
import matplotlib.pyplot as plt

# ----------------------------------------------------------------
# Configuration
# ----------------------------------------------------------------
BAUD_RATE = 115200

# Seconds to wait for "READY" after opening the port.
# The Arduino resets on connect (DTR pulse) and takes ~3s to arm the ESC.
CONNECT_TIMEOUT = 15

# Per-line read timeout in seconds. Should be longer than the Arduino's
# STEP_DELAY_MS + HX711 read time (≈0.8 s). 3 s gives comfortable margin.
READ_TIMEOUT_S = 3

# Keywords used to identify Arduino-like serial ports.
# Covers genuine Nanos (USB) and CH340/CH341 clone chips.
ARDUINO_KEYWORDS = [
    "arduino", "ch340", "ch341", "ftdi", "atmega",
    "usb serial", "usb-serial", "usbserial",
]

# All output files are written to the same directory as this script.
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))


# ================================================================
# Serial port discovery
# ================================================================
def find_arduino_port() -> str:
    """
    Scan available serial ports and return the selected port name.

    Auto-selects if exactly one Arduino-like port is found.
    Prompts the user to choose if zero or multiple matches are found.
    """
    all_ports = list(serial.tools.list_ports.comports())

    def _is_arduino(port_info) -> bool:
        desc = (port_info.description or "").lower()
        mfr  = (port_info.manufacturer or "").lower()
        return any(kw in desc or kw in mfr for kw in ARDUINO_KEYWORDS)

    arduino_ports = [p for p in all_ports if _is_arduino(p)]

    if len(arduino_ports) == 1:
        port = arduino_ports[0].device
        print(f"Auto-detected Arduino: {port}  ({arduino_ports[0].description})")
        return port

    # Fall back to showing all ports
    if not all_ports:
        print("ERROR: No serial ports found. Is the Arduino connected via USB?")
        sys.exit(1)

    print("\nAvailable serial ports:")
    for i, p in enumerate(all_ports):
        print(f"  [{i}]  {p.device:<20}  {p.description or 'Unknown'}")

    while True:
        try:
            choice = int(input("\nEnter port number: ").strip())
            if 0 <= choice < len(all_ports):
                return all_ports[choice].device
            print(f"  Please enter a number between 0 and {len(all_ports) - 1}.")
        except (ValueError, EOFError):
            print("  Invalid input. Please enter a number.")


# ================================================================
# Data collection
# ================================================================
def collect_data(port: str):
    """
    Open the serial port, wait for READY, send 'S', and collect data.

    Returns:
        (pwm_values, thrust_values, current_values) — parallel lists.

    Raises:
        RuntimeError: if the Arduino does not respond in time.
        serial.SerialException: on low-level port errors.
    """
    pwm_values     = []
    thrust_values  = []
    current_values = []

    print(f"\nConnecting to {port} at {BAUD_RATE} baud...")

    with serial.Serial(port, BAUD_RATE, timeout=READ_TIMEOUT_S) as ser:
        # The Arduino resets when the port is opened (DTR pulse).
        # Wait for the "READY" message that setup() sends after arming.
        print(f"Waiting for Arduino READY (up to {CONNECT_TIMEOUT} s)...")
        deadline = time.monotonic() + CONNECT_TIMEOUT
        ready = False

        while time.monotonic() < deadline:
            if ser.in_waiting:
                line = ser.readline().decode("utf-8", errors="replace").strip()
                if line:
                    print(f"  Arduino: {line}")
                if line == "READY":
                    ready = True
                    break

        if not ready:
            raise RuntimeError(
                f"Arduino did not send READY within {CONNECT_TIMEOUT} s. "
                "Verify wiring and that the HX711 and ACS37800 are connected."
            )

        print("\nArduino ready. ESC is receiving low PWM signal (1000 us).")
        print("Plug in the ESC now and wait for startup beeps.")
        while True:
            response = input("Press 'y' to start the test, or 'n' to cancel: ").strip().lower()
            if response == "y":
                break
            elif response == "n":
                raise RuntimeError("Test cancelled by user.")

        # Send the start command
        print("Sending start command...")
        ser.write(b"S\n")
        ser.flush()

        expected = (2000 - 1000) // 10 + 1   # 101 points
        print(f"Collecting data  ({expected} PWM steps, ~{expected * 0.8:.0f} s)...\n")

        while True:
            raw = ser.readline()
            if not raw:
                # readline() returned empty bytes — timeout with no data.
                print("\nWARNING: Serial read timed out. Waiting for Arduino...")
                continue

            line = raw.decode("utf-8", errors="replace").strip()

            if not line:
                continue

            if line == "DONE":
                print("\nReceived DONE from Arduino.")
                break

            if line.startswith("WARN:") or line.startswith("ERROR:"):
                print(f"\n  Arduino: {line}")
                continue

            # Parse CSV: PWM_US,THRUST_LBS,CURRENT_AMPS
            parts = line.split(",")
            if len(parts) != 3:
                print(f"\n  Skipping unrecognized line: {line!r}")
                continue

            try:
                pwm     = int(parts[0].strip())
                thrust  = float(parts[1].strip())
                current = float(parts[2].strip())
            except ValueError:
                print(f"\n  Could not parse line: {line!r}")
                continue

            pwm_values.append(pwm)
            thrust_values.append(thrust)
            current_values.append(current)

            # Inline progress (overwrites previous line with \r)
            print(
                f"  PWM = {pwm:4d} us  |  "
                f"Thrust = {thrust:7.4f} lbs  |  "
                f"Current = {current:7.4f} A",
                end="\r",
                flush=True,
            )

    print()  # Move past the \r line
    return pwm_values, thrust_values, current_values


# ================================================================
# File saving
# ================================================================
def save_data(pwm_values, thrust_values, current_values, timestamp: str) -> str:
    """
    Save collected data to a timestamped .txt file.

    Format: header comment lines + CSV rows (PWM_US,THRUST_LBS,CURRENT_AMPS).

    Returns the absolute path to the saved file.
    """
    filename = os.path.join(SCRIPT_DIR, f"dynamometer_{timestamp}.txt")

    with open(filename, "w", encoding="utf-8") as f:
        f.write(f"# Propeller Dynamometer Test\n")
        f.write(f"# Recorded: {datetime.datetime.now().isoformat()}\n")
        f.write(f"# Points:   {len(pwm_values)}\n")
        f.write(f"# Columns:  PWM_US, THRUST_LBS, CURRENT_AMPS\n")
        f.write("#\n")
        f.write("PWM_US,THRUST_LBS,CURRENT_AMPS\n")
        for pwm, thrust, current in zip(pwm_values, thrust_values, current_values):
            f.write(f"{pwm},{thrust:.4f},{current:.4f}\n")

    print(f"Data saved  ->  {filename}")
    return filename


# ================================================================
# Plotting
# ================================================================
def generate_plots(pwm_values, thrust_values, current_values, timestamp: str):
    """
    Generate and save three plots as PNG files, then display them.

    Plots:
        1. Current (A) vs PWM (us)
        2. Thrust (lbs) vs PWM (us)
        3. Thrust (lbs) vs Current (A)
    """
    plt.rcParams.update({
        "figure.dpi":       150,
        "axes.grid":        True,
        "grid.alpha":       0.4,
        "lines.linewidth":  1.8,
        "lines.marker":     "o",
        "lines.markersize": 3,
    })

    saved = []

    # ---- Plot 1: Current vs PWM --------------------------------
    fig1, ax1 = plt.subplots(figsize=(8, 5))
    ax1.plot(pwm_values, current_values, color="tab:blue")
    ax1.set_xlabel("PWM Signal (microseconds)")
    ax1.set_ylabel("Current (Amps)")
    ax1.set_title("Motor Current Draw vs Throttle Command")
    fig1.tight_layout()
    path1 = os.path.join(SCRIPT_DIR, f"plot_current_vs_pwm_{timestamp}.png")
    fig1.savefig(path1)
    saved.append(path1)
    print(f"Plot saved  ->  {path1}")

    # ---- Plot 2: Thrust vs PWM ---------------------------------
    fig2, ax2 = plt.subplots(figsize=(8, 5))
    ax2.plot(pwm_values, thrust_values, color="tab:green")
    ax2.set_xlabel("PWM Signal (microseconds)")
    ax2.set_ylabel("Thrust (lbs)")
    ax2.set_title("Propeller Thrust vs Throttle Command")
    fig2.tight_layout()
    path2 = os.path.join(SCRIPT_DIR, f"plot_thrust_vs_pwm_{timestamp}.png")
    fig2.savefig(path2)
    saved.append(path2)
    print(f"Plot saved  ->  {path2}")

    # ---- Plot 3: Thrust vs Current -----------------------------
    fig3, ax3 = plt.subplots(figsize=(8, 5))
    ax3.plot(current_values, thrust_values, color="tab:red")
    ax3.set_xlabel("Current (Amps)")
    ax3.set_ylabel("Thrust (lbs)")
    ax3.set_title("Propeller Efficiency: Thrust vs Current Draw")
    fig3.tight_layout()
    path3 = os.path.join(SCRIPT_DIR, f"plot_thrust_vs_current_{timestamp}.png")
    fig3.savefig(path3)
    saved.append(path3)
    print(f"Plot saved  ->  {path3}")

    # Show all three figures. plt.show() blocks until the windows are closed.
    plt.show()

    return saved


# ================================================================
# Entry point
# ================================================================
def main():
    print("=" * 60)
    print("  Propeller Dynamometer — Data Acquisition")
    print("=" * 60)

    timestamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")

    # 1. Discover port
    port = find_arduino_port()

    # 2. Collect data
    try:
        pwm_values, thrust_values, current_values = collect_data(port)
    except RuntimeError as exc:
        print(f"\nERROR: {exc}")
        sys.exit(1)
    except serial.SerialException as exc:
        print(f"\nSerial error: {exc}")
        sys.exit(1)
    except KeyboardInterrupt:
        print("\n\nTest interrupted by user.")
        sys.exit(0)

    if not pwm_values:
        print("ERROR: No data received from Arduino.")
        sys.exit(1)

    # 3. Summary
    print(f"\nCollected {len(pwm_values)} data points.")
    print(f"  PWM range:     {min(pwm_values)} — {max(pwm_values)} us")
    print(f"  Thrust range:  {min(thrust_values):.4f} — {max(thrust_values):.4f} lbs")
    print(f"  Current range: {min(current_values):.4f} — {max(current_values):.4f} A")

    # 4. Save data file
    print()
    save_data(pwm_values, thrust_values, current_values, timestamp)

    # 5. Plot
    print("\nGenerating plots...")
    generate_plots(pwm_values, thrust_values, current_values, timestamp)

    print("\nDone.")


if __name__ == "__main__":
    main()
