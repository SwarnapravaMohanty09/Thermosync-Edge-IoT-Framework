# ThermoSync system architecture

```mermaid
flowchart LR
  subgraph Wearable[ESP32 wearable radio path]
    P["Pulse sensor (integration pending)"]
    M[MPU6050]
    E[ESP32 transmitter]
    P --> E
    M --> E
    E -- nRF24L01+; 8-byte packet --> U[UNO Q receiver sketch]
  end
  subgraph Environment[Receiver peripherals]
    D[DHT11]
    T[DS18B20]
    A[Optional raw analog sensor]
    U --> O[OLED]
    U --> S[Serial output / DATA rows]
    U --> R[RGB LED / buzzer / relay]
    D --> U
    T --> U
    A --> U
  end
  subgraph Camera[Separate webcam vision path]
    W[Laptop webcam]
    L[Laptop Python server]
    Q[UNO Q Python client]
    N[5 ONNX models + 4 JSON scalers]
    W --> L
    L -- length-prefixed JPEG over TCP:5000 --> Q
    N --> Q
    Q -- annotated JPEG --> L
  end
```

ThermoSync has two independent paths. The vision path processes webcam frames on the UNO Q, while the wearable path sends sensor data from the ESP32 to the receiver over nRF24L01+ radio.

The wider ThermoSync design addresses both heat and cold conditions. It includes village-level heat warnings for farmers, condition-based crop sprinkling, and Carebot monitoring for older adults with SMS alerts when help is needed. See the [project README](../README.md) for details.
