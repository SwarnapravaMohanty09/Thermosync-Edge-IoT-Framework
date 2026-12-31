// ============================================================
// THERMOSYNC WEARABLE BAND - ESP32 TRANSMITTER
// Sensors: Pulse Sensor + MPU6050
// Radio: NRF24L01+ -> Arduino UNO Q receiver
// Packet must match the UNO Q BandPacket structure exactly.
// ============================================================

#include <Arduino.h>
#include <Wire.h>
#include <SPI.h>
#include <RF24.h>
#include <PulseSensorPlayground.h>

// ---------- PIN CONFIGURATION ----------
#define PULSE_PIN 34
#define NRF_CE 4
#define NRF_CSN 5
#define MPU_SDA 21
#define MPU_SCL 22

// ---------- OBJECTS ----------
RF24 radio(NRF_CE, NRF_CSN);
PulseSensorPlayground pulseSensor;

// Must match UNO Q receiver address
const byte address[6] = "THERM";

// ---------- MPU6050 ----------
const uint8_t MPU_ADDR = 0x68;
const float ACCEL_LSB_PER_G = 16384.0f; // +/-2g range
bool mpuReady = false;
float axG = 0, ayG = 0, azG = 0;
float accelMagnitudeG = 1.0f;

// Prototype fall-detection thresholds. Calibrate with safe, controlled tests.
const float IMPACT_THRESHOLD_G = 2.7f;
const unsigned long POST_IMPACT_CHECK_MS = 1500;
const unsigned long FALL_LATCH_MS = 10000;
const float INACTIVITY_DELTA_G = 0.12f;
const int INACTIVITY_SAMPLES_REQUIRED = 8;

bool impactPending = false;
bool fallDetected = false;
unsigned long impactTime = 0;
unsigned long fallLatchedAt = 0;
int inactivitySamples = 0;
unsigned long lastFallSample = 0;

// ---------- PULSE SENSOR SETTINGS ----------
const int PULSE_THRESHOLD = 550;
unsigned long lastBeatTime = 0;
uint16_t bpm = 0;
bool pulseValid = false;

// ---------- TIMING ----------
unsigned long lastTransmit = 0;
const unsigned long TRANSMIT_INTERVAL = 1000;
uint32_t packetCounter = 0;

// 8-byte packed packet: EXACT match with UNO Q receiver.
struct __attribute__((packed)) BandData {
  uint16_t bpm;
  uint8_t pulseValid;
  uint8_t fallDetected;
  uint32_t counter;
};
BandData transmitData;

// ---------- MPU6050 LOW-LEVEL I2C ----------
bool writeMPURegister(uint8_t reg, uint8_t value) {
  Wire.beginTransmission(MPU_ADDR);
  Wire.write(reg);
  Wire.write(value);
  return Wire.endTransmission() == 0;
}

bool initMPU6050() {
  Wire.begin(MPU_SDA, MPU_SCL);
  Wire.setClock(400000);
  // Wake device, set accelerometer +/-2g and DLPF.
  if (!writeMPURegister(0x6B, 0x00)) return false;
  delay(100);
  if (!writeMPURegister(0x1C, 0x00)) return false;
  if (!writeMPURegister(0x1A, 0x03)) return false;
  return true;
}

bool readMPU6050() {
  Wire.beginTransmission(MPU_ADDR);
  Wire.write(0x3B); // ACCEL_XOUT_H
  if (Wire.endTransmission(false) != 0) return false;
  if (Wire.requestFrom((int)MPU_ADDR, 6, (int)true) != 6) return false;

  int16_t rawAx = (int16_t)((Wire.read() << 8) | Wire.read());
  int16_t rawAy = (int16_t)((Wire.read() << 8) | Wire.read());
  int16_t rawAz = (int16_t)((Wire.read() << 8) | Wire.read());

  axG = rawAx / ACCEL_LSB_PER_G;
  ayG = rawAy / ACCEL_LSB_PER_G;
  azG = rawAz / ACCEL_LSB_PER_G;
  accelMagnitudeG = sqrtf(axG * axG + ayG * ayG + azG * azG);
  return true;
}

void updateFallDetection() {
  if (!mpuReady || !readMPU6050()) return;
  unsigned long now = millis();

  // Hold the event long enough for the UNO Q to receive/display it.
  if (fallDetected && (now - fallLatchedAt >= FALL_LATCH_MS)) {
    fallDetected = false;
  }

  // Detect a strong impact first; do not declare a fall from one sample alone.
  if (!fallDetected && !impactPending && accelMagnitudeG >= IMPACT_THRESHOLD_G) {
    impactPending = true;
    impactTime = now;
    inactivitySamples = 0;
    lastFallSample = now;
    Serial.println("High impact detected; checking post-impact movement...");
  }

  if (impactPending) {
    // Sample at 10 Hz. A stable acceleration magnitude near 1g after impact
    // is used as a simple post-impact inactivity indicator.
    if (now - lastFallSample >= 100) {
      lastFallSample = now;
      if (fabsf(accelMagnitudeG - 1.0f) <= INACTIVITY_DELTA_G) inactivitySamples++;
      else inactivitySamples = 0;
    }

    if (now - impactTime >= POST_IMPACT_CHECK_MS) {
      if (inactivitySamples >= INACTIVITY_SAMPLES_REQUIRED) {
        fallDetected = true;
        fallLatchedAt = now;
        Serial.println("*** POSSIBLE FALL DETECTED ***");
      } else {
        Serial.println("Impact event not confirmed as fall.");
      }
      impactPending = false;
    }
  }
}

// ---------- SETUP ----------
void setup() {
  Serial.begin(115200);
  delay(300);

  pulseSensor.analogInput(PULSE_PIN);
  pulseSensor.setThreshold(PULSE_THRESHOLD);
  if (!pulseSensor.begin()) {
    Serial.println("Pulse Sensor initialization failed!");
  }

  mpuReady = initMPU6050();
  Serial.println(mpuReady ? "MPU6050 detected" : "MPU6050 NOT detected - check SDA/SCL/power");

  SPI.begin();
  if (!radio.begin()) {
    Serial.println("NRF24L01+ not detected!");
    while (true) delay(100);
  }

  radio.setPALevel(RF24_PA_LOW);
  radio.setDataRate(RF24_250KBPS);
  radio.setChannel(108);
  radio.setAutoAck(true);
  radio.setRetries(5, 15);
  radio.setPayloadSize(sizeof(BandData));
  radio.openWritingPipe(address);
  radio.stopListening();

  Serial.print("ThermoSync band transmitter started. Packet size = ");
  Serial.println(sizeof(BandData));
}

// ---------- MAIN LOOP ----------
void loop() {
  if (pulseSensor.sawStartOfBeat()) {
    int measuredBPM = pulseSensor.getBeatsPerMinute();
    if (measuredBPM >= 40 && measuredBPM <= 180) {
      bpm = (uint16_t)measuredBPM;
      lastBeatTime = millis();
      pulseValid = true;
      Serial.printf("Heartbeat: %u BPM\n", bpm);
    }
  }

  // Consider pulse valid only if a recent beat was detected.
  pulseValid = (lastBeatTime != 0 && millis() - lastBeatTime <= 2500 && bpm >= 40 && bpm <= 180);
  updateFallDetection();

  if (millis() - lastTransmit >= TRANSMIT_INTERVAL) {
    lastTransmit = millis();

    transmitData.bpm = pulseValid ? bpm : 0;
    transmitData.pulseValid = pulseValid ? 1 : 0;
    transmitData.fallDetected = fallDetected ? 1 : 0;
    transmitData.counter = packetCounter++;

    bool success = radio.write(&transmitData, sizeof(transmitData));

    Serial.printf("TX %s | BPM: ", success ? "OK" : "FAILED");
    if (pulseValid) Serial.print(bpm);
    else Serial.print("INVALID");
    Serial.printf(" | Fall: %s | Packet: %lu | Accel: %.2fg\n",
                  fallDetected ? "YES" : "NO",
                  (unsigned long)transmitData.counter,
                  accelMagnitudeG);
  }
  delay(5);
}
