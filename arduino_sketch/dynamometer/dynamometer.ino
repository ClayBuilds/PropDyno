// ============================================================
// dynamometer.ino
// Propeller Dynamometer Controller
// Target: Arduino Uno (ATmega328P)
//
// Wiring:
//   HX711 DOUT  -> D2
//   HX711 CLK   -> D3
//   ACS37800 SDA -> A4  (hardware I2C)
//   ACS37800 SCL -> A5  (hardware I2C)
//   ESC signal  -> D9
//
// Required libraries (install via Sketch > Include Library > Manage Libraries):
//   - "HX711 Arduino Library" by Bogdan Necula
//   - "SparkFun ACS37800 Power Monitor Arduino Library" by SparkFun
// ============================================================

#include <HX711.h>
#include <SparkFun_ACS37800_Arduino_Library.h>
#include <Servo.h>
#include <Wire.h>

// ----------------------------------------------------------
// Pin definitions
// ----------------------------------------------------------
#define HX711_DOUT_PIN   2
#define HX711_CLK_PIN    3
#define ESC_PIN          9

// ----------------------------------------------------------
// ACS37800 I2C address
// Default is 0x60 with address jumpers unmodified.
// ----------------------------------------------------------
#define ACS37800_I2C_ADDRESS  0x60

// ----------------------------------------------------------
// Load Cell Calibration
// ----------------------------------------------------------
// HOW TO CALIBRATE:
//   1. Flash this sketch. Open Serial Monitor at 115200 baud.
//      After "READY" appears, the load cell is already tared.
//   2. Temporarily add this line in setup(), after tare():
//        Serial.println(scale.get_scale());
//      to confirm the factor in use. It will print CALIBRATION_FACTOR.
//   3. Hang a known weight (e.g., a 1.000 lb object) on the load cell.
//   4. Read the scale output with: Serial.println(scale.get_units(10));
//      The result should equal the known weight. If not, adjust:
//        CALIBRATION_FACTOR = (current_factor * current_reading) / known_weight
//   5. If thrust reads negative when it should be positive, negate the factor.
//
// Calibrated 2025 with a 5 lb (2268 g) known weight. Units: lbs.
// Derived from raw gram factor (438) × 453.592 g/lb.
#define CALIBRATION_FACTOR  198673.0f

// ----------------------------------------------------------
// Test ramp configuration
// ----------------------------------------------------------
#define PWM_MIN_US        1000   // Minimum / armed throttle (us)
#define PWM_MAX_US        2000   // Maximum throttle (us)
#define PWM_STEP_US         10   // Increment per step (101 total data points)

// STEP_DELAY_MS controls how long the ESC holds each PWM level before
// sampling. It must exceed the HX711 blocking read time.
// At 10 SPS (default), get_units(3) takes ~300 ms.
// 500 ms provides headroom and allows the prop to reach steady state.
// Total test time ≈ 101 steps × 800 ms ≈ 81 seconds.
#define STEP_DELAY_MS      500

// Hold minimum throttle for this long at startup for ESC arming.
#define ESC_ARM_DELAY_MS  3000

// Number of HX711 samples averaged per data point.
#define HX711_AVERAGES       3

// ----------------------------------------------------------
// State machine
// ----------------------------------------------------------
enum State { WAITING, RUNNING, DONE };
State currentState = WAITING;

// ----------------------------------------------------------
// Hardware objects
// ----------------------------------------------------------
HX711    scale;
ACS37800 powerSensor;
Servo    esc;

// Tracks current PWM value during ramp
int currentPWM = PWM_MIN_US;

// ============================================================
// setup()
// ============================================================
void setup() {
    Serial.begin(115200);

    // --- ESC: attach and hold minimum throttle for arming ---
    // The ESC requires a sustained minimum-pulse signal at power-up
    // before it will accept throttle commands. Never power the ESC
    // with a prop attached during this arming phase.
    esc.attach(ESC_PIN, PWM_MIN_US, PWM_MAX_US);
    esc.writeMicroseconds(PWM_MIN_US);

    // --- HX711 load cell amplifier ---
    scale.begin(HX711_DOUT_PIN, HX711_CLK_PIN);
    // Block until the HX711 is ready, up to 2 seconds.
    if (!scale.wait_ready_timeout(2000)) {
        Serial.println("ERROR: HX711 not found. Check wiring to SEN-13879.");
        while (true) { delay(1000); }
    }
    scale.set_scale(CALIBRATION_FACTOR);
    scale.tare(10);   // Zero with a 10-sample average

    // --- ACS37800 power meter ---
    Wire.begin();
    if (!powerSensor.begin(ACS37800_I2C_ADDRESS)) {
        Serial.println("ERROR: ACS37800 not found at address 0x60. Check I2C wiring.");
        while (true) { delay(1000); }
    }
    // SPX-17873 is the 30 A variant.
    powerSensor.setCurrentRange(30);
    // Configure for DC measurement: disable AC zero-crossing detection
    // and use the maximum sample window for stable averaging.
    // The 'true' argument stores the setting to EEPROM so it persists
    // across power cycles — appropriate for a dedicated test rig.
    powerSensor.setNumberOfSamples(1023, true);
    powerSensor.setBypassNenable(true, true);

    // Signal host that we are ready
    Serial.println("READY");
}

// ============================================================
// loop()
// ============================================================
void loop() {
    switch (currentState) {

        // ---- WAITING: poll serial for start command --------
        case WAITING:
            if (Serial.available() > 0) {
                char cmd = Serial.read();
                if (cmd == 'S') {
                    // Flush any trailing newline or carriage return
                    while (Serial.available() > 0) { Serial.read(); }
                    currentPWM = PWM_MIN_US;
                    currentState = RUNNING;
                }
            }
           

            break;

        // ---- RUNNING: one PWM step per loop() call ---------
        case RUNNING:
            if (currentPWM <= PWM_MAX_US) {

                // Set throttle and wait for prop to reach steady state
                esc.writeMicroseconds(currentPWM);
                delay(STEP_DELAY_MS);

                // --- Thrust (load cell) ---
                float thrust = 0.0f;
                if (scale.is_ready()) {
                    thrust = scale.get_units(HX711_AVERAGES);
                    // Clamp small negative values (noise around zero) to zero.
                    // A consistently negative thrust reading means CALIBRATION_FACTOR
                    // needs to be negated.
                    if (thrust < 0.0f) thrust = 0.0f;
                } else {
                    // HX711 not ready at this step; send 0 and warn host.
                    // This prevents the ramp from blocking indefinitely.
                    Serial.print("WARN: HX711 not ready at PWM=");
                    Serial.println(currentPWM);
                }

                // --- Current (ACS37800) ---
                float volts = 0.0f, amps = 0.0f, watts = 0.0f;
                powerSensor.readInstantaneous(&volts, &amps, &watts);
                // Clamp noise floor at zero; current is always positive for a motor load.
                if (amps < 0.0f) amps = 0.0f;

                // --- Transmit CSV line: PWM_US,THRUST_LBS,CURRENT_AMPS ---
                Serial.print(currentPWM);
                Serial.print(",");
                Serial.print(thrust, 4);
                Serial.print(",");
                Serial.println(amps, 4);

                currentPWM += PWM_STEP_US;

            } else {
                // Ramp complete: return ESC to idle, notify host
                esc.writeMicroseconds(PWM_MIN_US);
                Serial.println("DONE");
                currentState = DONE;
            }
            break;

        // ---- DONE: brief pause, then return to WAITING -----
        // This allows a new test to be triggered without power cycling
        // the Arduino. The host receives another READY and can send S again.
        case DONE:
            delay(100);
            currentState = WAITING;
            Serial.println("READY");
            break;
    }
}
