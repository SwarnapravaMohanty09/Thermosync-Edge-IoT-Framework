#include <Arduino.h>
#include <Wire.h>
#include <SPI.h>
#include <U8g2lib.h>
#include <DHT.h>
#include <OneWire.h>
#include <DallasTemperature.h>
#include <RF24.h>
#include <Arduino_RouterBridge.h>

// ========== PIN CONFIGURATION ==========

#define DHT_PIN       2
#define DS_PIN        3

#define BUZZER_PIN    5
#define RED_PIN       6
#define GREEN_PIN     7
#define NRF_CE        8
#define STATUS_LED    9
#define NRF_CSN       10
#define BLUE_PIN      A1

#define DHT_TYPE DHT11
#define COMMON_ANODE false

// ========== OBJECTS ==========

DHT dht(DHT_PIN, DHT_TYPE);
OneWire oneWire(DS_PIN);
DallasTemperature ds18b20(&oneWire);

U8G2_SSD1306_128X64_NONAME_F_HW_I2C display(
  U8G2_R0, U8X8_PIN_NONE
);

RF24 radio(NRF_CE, NRF_CSN);

// ========== NRF CONFIGURATION ==========

// Must exactly match the ESP32 transmitter packet (8 bytes).
const byte address[6] = "THERM";

struct __attribute__((packed)) BandPacket {
  uint16_t bpm;
  uint8_t pulseValid;
  uint8_t fallDetected;
  uint32_t counter;
};

BandPacket bandData;

bool radioReady = false;
bool bandReceived = false;
bool fallDetected = false;
unsigned long lastBandTime = 0;

// Temperature-controlled relay output (signal wire on A3)
#define RELAY_PIN A3
const float RELAY_ON_THRESHOLD = 35.0;
const bool RELAY_ACTIVE_LOW = true;
bool relayOn = false;

void setRelay(bool on) {
  relayOn = on;
  if (RELAY_ACTIVE_LOW) {
    digitalWrite(RELAY_PIN, on ? LOW : HIGH);
  } else {
    digitalWrite(RELAY_PIN, on ? HIGH : LOW);
  }
}

// Radiant/raw analog sensor input remains on A2.
#define RADIANT_PIN A2
int radiantRaw = 0;
int emergencyStatus = 0;

// ========== SENSOR VARIABLES ==========

float temperature = 0;
float humidity = 0;
float dsTemperature = 0;
float predictedWBGT = 0;

bool dhtValid = false;
bool dsValid = false;

// ========== DECISION TREE WBGT ==========

float predictWBGT(float t, float h, float radiant) {

  if (t <= 29.3741) {
    if (h <= 62.6484) {
      if (t <= 26.1597) {
        if (radiant <= 29.3203) {
          if (t <= 23.9058) return 19.046;
          return 20.129;
        } else {
          if (radiant <= 38.9139) return 21.311;
          return 22.742;
        }
      } else {
        if (radiant <= 33.8243) {
          if (h <= 50.2591) return 21.721;
          return 23.168;
        } else {
          if (h <= 48.4433) return 24.095;
          return 25.639;
        }
      }
    } else {
      if (t <= 24.8720) {
        if (radiant <= 29.9104) {
          if (t <= 23.4799) return 21.380;
          return 22.942;
        } else {
          if (h <= 81.8570) return 23.914;
          return 25.462;
        }
      } else {
        if (radiant <= 34.4633) {
          if (t <= 27.5774) return 24.686;
          return 26.342;
        } else {
          if (t <= 26.6918) return 26.502;
          return 28.196;
        }
      }
    }
  } else {
    if (h <= 66.2518) {
      if (t <= 32.9151) {
        if (radiant <= 36.9081) {
          if (h <= 49.6229) return 24.498;
          return 26.220;
        } else {
          if (h <= 50.7951) return 26.757;
          return 28.615;
        }
      } else {
        if (radiant <= 34.0784) {
          if (t <= 35.5771) return 27.715;
          return 29.438;
        } else {
          if (h <= 50.8794) return 29.689;
          return 31.771;
        }
      }
    } else {
      if (t <= 34.2054) {
        if (radiant <= 31.5535) {
          if (t <= 31.3910) return 27.608;
          return 29.855;
        } else {
          if (t <= 31.9122) return 30.430;
          return 32.113;
        }
      } else {
        if (radiant <= 37.0529) {
          if (radiant <= 29.0926) return 31.947;
          return 33.344;
        } else {
          if (h <= 78.4288) return 33.958;
          return 35.928;
        }
      }
    }
  }
}

const char* getRisk(float wbgt) {
  if (wbgt >= 20.0) return "EXTREME";
  if (wbgt >= 15.0) return "MODERATE";
  if (wbgt >= 10.0) return "HIGH";
  return "LOW";
}

// ========== RGB LED ==========

void setLED(bool r, bool g, bool b) {

  if (COMMON_ANODE) {
    digitalWrite(RED_PIN, !r);
    digitalWrite(GREEN_PIN, !g);
    digitalWrite(BLUE_PIN, !b);
  } else {
    digitalWrite(RED_PIN, r);
    digitalWrite(GREEN_PIN, g);
    digitalWrite(BLUE_PIN, b);
  }
}

void updateRiskLED(float wbgt) {

  if (wbgt >= 31.0) {
    setLED(true, false, false);
    digitalWrite(BUZZER_PIN, HIGH);
  }
  else if (wbgt >= 28.0) {
    setLED(true, true, false);
    digitalWrite(BUZZER_PIN, LOW);
  }
  else {
    setLED(false, true, false);
    digitalWrite(BUZZER_PIN, LOW);
  }
}

// ========== READ ENVIRONMENT SENSORS ==========

void readEnvironment() {

  float t = dht.readTemperature();
  float h = dht.readHumidity();

  if (!isnan(t) && !isnan(h)) {

    temperature = t;
    humidity = h;
    dhtValid = true;

    // Temporary proxy, not actual radiant temperature
    float radiantTemperature = temperature;

    predictedWBGT = predictWBGT(
      temperature,
      humidity,
      radiantTemperature
    );

    updateRiskLED(predictedWBGT);

    // RELAY CONTROL: ON below 35 C, OFF at 35 C or above.
    setRelay(temperature < RELAY_ON_THRESHOLD);

    Serial.print("Temperature Relay: ");
    Serial.println(relayOn ? "ON" : "OFF");

  } else {
    dhtValid = false;
    Serial.println("DHT11 ERROR");
    // Fail-safe: turn relay OFF if the room temperature reading fails.
    setRelay(false);
  }

  // DS18B20 reading
  ds18b20.requestTemperatures();

  float dsValue = ds18b20.getTempCByIndex(0);

  // DallasTemperature reports DEVICE_DISCONNECTED_C (-127 C) when no sensor responds.
  if (dsValue != DEVICE_DISCONNECTED_C && dsValue >= -55.0 && dsValue <= 125.0) {

    dsTemperature = dsValue;
    dsValid = true;

  } else {
    dsValid = false;
  }

  // Optional analog radiant/raw sensor on A2 (not the soil input A0).
  radiantRaw = analogRead(RADIANT_PIN);

  // Fall status is still sent to App Lab; it no longer controls the temperature relay.
  emergencyStatus = (bandReceived && fallDetected) ? 1 : 0;
}

// ========== RECEIVE BAND DATA ==========

void receiveBandData() {

  if (radioReady) {
    while (radio.available()) {
      // Fixed 8-byte payload; this structure must match the ESP32 transmitter.
      radio.read(&bandData, sizeof(bandData));
      lastBandTime = millis();
      bandReceived = true;
      fallDetected = (bandData.fallDetected == 1);

      digitalWrite(STATUS_LED, HIGH);

      Serial.println("\n--- WEARABLE BAND DATA ---");
      Serial.print("Message: ");
      Serial.print("Heart Rate: ");
      if (bandData.pulseValid) Serial.println(bandData.bpm);
      else Serial.println("INVALID / NO PULSE");
      Serial.print("Packet Counter: ");
      Serial.println(bandData.counter);
      Serial.print("Fall Detected: ");
      Serial.println(fallDetected ? "YES" : "NO");
    }
  }

  if (millis() - lastBandTime > 5000) {
    bandReceived = false;
    fallDetected = false;
    bandData.pulseValid = 0;
    digitalWrite(STATUS_LED, LOW);
  }
}

// ========== SERIAL MONITOR ==========

void printData() {

  Serial.println("\n===== THERMOSYNC NODE =====");

  if (dhtValid) {
    Serial.print("Air Temperature: ");
    Serial.print(temperature);
    Serial.println(" C");

    Serial.print("Humidity: ");
    Serial.print(humidity);
    Serial.println(" %");

    Serial.print("Estimated WBGT: ");
    Serial.print(predictedWBGT);
    Serial.println(" C");

    Serial.print("Heat Risk: ");
    Serial.println(getRisk(predictedWBGT));
  } else {
    Serial.println("DHT11: ERROR");
  }

  if (dsValid) {
    Serial.print("DS18B20 Temperature: ");
    Serial.print(dsTemperature);
    Serial.println(" C");
  } else {
    Serial.println("DS18B20: DISCONNECTED/ERROR");
  }

  Serial.print("Relay: ");
  Serial.println(relayOn ? "ON" : "OFF");

  Serial.print("Band: ");
  Serial.println(bandReceived ? "CONNECTED" : "WAITING");
  if (bandReceived) {
    Serial.print("Heart Rate: ");
    if (bandData.pulseValid) Serial.println(bandData.bpm);
    else Serial.println("INVALID / NO PULSE");
    Serial.print("Packet Counter: ");
    Serial.println(bandData.counter);
    Serial.print("Fall status: ");
    Serial.println(fallDetected ? "POSSIBLE FALL FLAG" : "NO FALL FLAG");
  }
}

// ========== CSV DATA OUTPUT FOR DATASET COLLECTION ==========
// One machine-readable row is emitted after each environment sample.
// The Python logger adds the PC timestamp and saves the rows to a CSV file.

void printCSVRow() {
  Serial.print("DATA,");

  // 1. Device uptime in milliseconds
  Serial.print(millis());
  Serial.print(',');

  // 2-6. Temperature, humidity, estimated WBGT and risk
  if (dhtValid) Serial.print(temperature, 2);
  Serial.print(',');

  if (dhtValid) Serial.print(humidity, 2);
  Serial.print(',');

  if (dsValid) Serial.print(dsTemperature, 2);
  Serial.print(',');

  if (dhtValid) Serial.print(predictedWBGT, 2);
  Serial.print(',');

  if (dhtValid) Serial.print(getRisk(predictedWBGT));
  Serial.print(',');

  // Relay state: 1 = ON, 0 = OFF
  Serial.print(relayOn ? 1 : 0);
  Serial.print(',');

  // Wearable packet fields: connection, BPM, pulse validity, fall flag, packet counter
  Serial.print(bandReceived ? 1 : 0);
  Serial.print(',');

  if (bandReceived && bandData.pulseValid) Serial.print(bandData.bpm);
  Serial.print(',');

  if (bandReceived) Serial.print(bandData.pulseValid);
  Serial.print(',');

  if (bandReceived) Serial.print(fallDetected ? 1 : 0);
  Serial.print(',');

  if (bandReceived) Serial.print(bandData.counter);
  Serial.print(',');

  Serial.print(dhtValid ? 1 : 0);
  Serial.print(',');
  Serial.println(dsValid ? 1 : 0);
}

// ========== OLED DISPLAY ==========

void updateOLED() {

  display.clearBuffer();
  display.setFont(u8g2_font_5x8_tf);

  display.drawStr(0, 8, "THERMOSYNC ENV NODE");

  char line[32];

  if (dhtValid) {
    snprintf(line, sizeof(line), "Air: %.1f C  Hum: %.1f%%",
             temperature, humidity);
  } else {
    snprintf(line, sizeof(line), "DHT11: ERROR");
  }
  display.drawStr(0, 19, line);

  if (dsValid) {
    snprintf(line, sizeof(line), "DS18B20: %.1f C", dsTemperature);
  } else {
    snprintf(line, sizeof(line), "DS18B20: ERROR");
  }
  display.drawStr(0, 30, line);

  snprintf(line, sizeof(line), "WBGT: %.2f C", predictedWBGT);
  display.drawStr(0, 41, line);

  snprintf(line, sizeof(line), "Relay: %s  Band: %s",
           relayOn ? "ON" : "OFF",
           bandReceived ? "YES" : "NO");
  display.drawStr(0, 52, line);

  snprintf(line, sizeof(line), "Risk: %s  Fall: %s",
           dhtValid ? getRisk(predictedWBGT) : "ERROR",
           (bandReceived && fallDetected) ? "YES" : "NO");
  display.drawStr(0, 63, line);

  display.sendBuffer();
}

// ========== PYTHON AI BRIDGE ==========
// One RPC returns a consistent snapshot of the values needed by the forecast model.
// Packet format: OK,estimated_wbgt,air_temperature,humidity,ds18b20_temperature
// If required sensors are invalid, Python receives INVALID.

String getAiSensorData() {
  if (!dhtValid || !dsValid) {
    return String("INVALID");
  }

  String packet = "OK,";
  packet += String(predictedWBGT, 2);
  packet += ",";
  packet += String(temperature, 2);
  packet += ",";
  packet += String(humidity, 2);
  packet += ",";
  packet += String(dsTemperature, 2);
  return packet;
}

// ========== PYTHON APP LAB NOTIFICATION ==========
// Arguments: roomTemp, humidity, surfaceTemp, radiantRaw, heartRate,
//            fallDetected, emergencyStatus, bandConnected
void notifyAppLab() {
  Bridge.notify(
    "thermosync_data",
    temperature,
    humidity,
    dsTemperature,
    radiantRaw,
    bandReceived ? bandData.bpm : 0,
    (int)fallDetected,
    emergencyStatus,
    (int)bandReceived
  );
}

// ========== SETUP ==========

void setup() {

  Serial.begin(115200);
  Bridge.begin();
  Bridge.provide_safe("get_ai_sensor_data", getAiSensorData);

  pinMode(BUZZER_PIN, OUTPUT);
  pinMode(RED_PIN, OUTPUT);
  pinMode(GREEN_PIN, OUTPUT);
  pinMode(BLUE_PIN, OUTPUT);
  pinMode(STATUS_LED, OUTPUT);
  pinMode(RELAY_PIN, OUTPUT);
  setRelay(false);

  digitalWrite(BUZZER_PIN, LOW);
  digitalWrite(STATUS_LED, LOW);

  setLED(false, false, false);

  dht.begin();
  ds18b20.begin();

  Wire.begin();
  display.begin();

  display.clearBuffer();
  display.setFont(u8g2_font_6x10_tf);
  display.drawStr(0, 25, "THERMOSYNC");
  display.drawStr(0, 42, "Starting Node...");
  display.sendBuffer();

  // NRF24 initialization
  SPI.begin();

  radioReady = radio.begin();

  if (radioReady) {

    radio.setPALevel(RF24_PA_LOW);
    radio.setDataRate(RF24_250KBPS);
    radio.setChannel(108);
    radio.setAutoAck(true);
    radio.setPayloadSize(sizeof(BandPacket));

    radio.openReadingPipe(1, address);
    radio.startListening();

    Serial.println("NRF24 READY");
  } else {
    Serial.println("NRF24 INITIALIZATION FAILED");
  }

  Serial.println("THERMOSYNC NODE STARTED");
  Serial.println("AI Bridge method ready: get_ai_sensor_data");

  delay(1000);
}

// ========== MAIN LOOP ==========

void loop() {

  receiveBandData();

  static unsigned long lastSensorTime = 0;
  static unsigned long lastDisplayTime = 0;

  if (millis() - lastSensorTime >= 2000) {
    lastSensorTime = millis();

    readEnvironment();
    printCSVRow();
    printData();
  }

  if (millis() - lastDisplayTime >= 1000) {
    lastDisplayTime = millis();

    updateOLED();
    notifyAppLab();
  }
}
