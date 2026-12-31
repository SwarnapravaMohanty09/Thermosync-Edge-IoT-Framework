# Hardware and Wiring

Pin assignments for the ThermoSync wristband and receiver. Check voltage, grounding and polarity before powering the hardware.

## ESP32 Wristband (Transmitter)

| Part | Pin / Configuration |
|---|---|
| Pulse sensor signal* | GPIO 34 |
| MPU6050 SDA / SCL | GPIO 21 / 22, I2C address `0x68` |
| nRF24L01+ CE / CSN | GPIO 4 / 5 |
| nRF24 radio | Default SPI, channel 108, 250 kbps, address `THERM` |

\*Supported in code; hardware integration is pending.

Use a stable supply for the nRF24L01+ with a common ground. Pulse and fall readings are not medical-grade.

## UNO Q (Receiver)

| Part | Pin / Configuration |
|---|---|
| DHT11 data | D2 |
| DS18B20 data | D3, with pull-up resistor |
| Buzzer | D5 |
| RGB LED (R / G / B) | D6 / D7 / A1, common cathode |
| nRF24L01+ CE / CSN | D8 / D10 |
| Status LED | D9 |
| Analog radiant sensor | A2, raw ADC values |
| Relay signal | A3, active-low, ON below 35 °C (demo threshold) |
| OLED | SSD1306 128x64, hardware I2C |

The receiver uses the same radio settings as the transmitter.

## Additional Components

- Wristband vibration alert
- Carebot drive system
- Carebot-mounted webcam

## Pre-Demo Checks

1. Confirm board versions and installed libraries.
2. Test each sensor separately and check its readings.
3. Verify radio reception, packet count and timeout handling.
4. Test the relay with the load disconnected first.
5. Check the model files and camera network connection.
6. Record the test setup and results.

## Future Scope

- Local-language alerts
- Soil-moisture based irrigation
- Room-temperature drop detection with SMS alerts
