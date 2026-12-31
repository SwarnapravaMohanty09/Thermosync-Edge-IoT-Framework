# ThermoSync
An Edge AI and IoT-Based Environmental Monitoring and Safety System

ThermoSync is an Edge AI and IoT-based prototype developed using Arduino UNO Q, ESP32, sensors, wireless communication, and a webcam. It explores real-time environmental monitoring, farmer heat-risk awareness, crop protection, and elderly safety.

The system combines sensor-based data collection with camera-assisted AI monitoring. The webcam-based vision module uses YOLOv8 pose estimation and a BiLSTM model to analyse human activities, while the Arduino UNO Q provides a platform for edge-based processing and hardware integration.

Initially developed around heatwave-related challenges and agricultural protection, the project was further extended to explore cold-condition monitoring and elderly safety, bringing multiple environmental and human-monitoring applications under one system.


## Problem and proposed solutions

Problem Statement and Proposed Approach

1. Farmer Heat Exposure Monitoring

General weather alerts may not accurately represent the temperature and humidity conditions experienced by farmers in a particular village or agricultural field. ThermoSync explores localized environmental monitoring through sensor-based data collection to identify potentially unsafe heat conditions and support timely awareness.

2. Crop Protection and Smart Irrigation

High temperatures and insufficient soil moisture can affect crop health. The proposed approach uses environmental and soil-moisture monitoring to identify conditions that may require irrigation. Automated sprinkler activation based on predefined conditions is considered as part of the smart irrigation approach.

3. Elderly Monitoring and Cold-Condition Safety

Sudden drops in indoor temperature and unnoticed falls can create safety concerns for elderly people living alone. ThermoSync extends its monitoring approach towards elderly care through room-temperature sensing, wearable-based monitoring, and camera-assisted activity recognition.

The vision-based approach uses YOLOv8 pose keypoint extraction and a BiLSTM sequence model to analyse activities such as walking, lying down, and falling, supporting improved awareness of potential emergencies.

## Objectives

- Monitor heat exposure locally using temperature and humidity readings, rather than relying only on a broad-area alert.
- Provide a wearable alert path for farmers, including vibration/local-language messaging as a project goal.
- Protect crops with automatic, condition-based sprinkler activation using temperature and soil moisture as project inputs.
- Explore elder-care monitoring for cold-room conditions and falls through Carebot, with a neighbor SMS alert as the intended response.
- Receive an ESP32 wearable packet containing a BPM field, pulse-valid flag, motion-derived fall flag, and packet counter.
- Display and log available readings through serial output and an OLED.
- Explore camera-based pose, posture, activity, and fall-related inference on an UNO Q.
- Organize the project transparently so another person can inspect what is implemented and what remains unknown.

## Proposed solution and working principle

The intended heat solution has a farmer-facing wearable warning path and a crop-watering path. The intended cold solution has a Carebot vision/fall-monitoring path and an emergency notification path. In the supplied code, the environmental receiver reads DHT11 air temperature/humidity and DS18B20 temperature, evaluates an embedded decision tree, and changes LED, buzzer, and relay outputs according to source-defined rules. An ESP32 reads MPU6050 acceleration and sends a fixed-size nRF24L01+ packet to the receiver. Separately, a laptop webcam server streams JPEG frames to an UNO Q vision client; the client contains pose/posture/fall inference code and returns annotated frames.

These two paths are **not shown as one connected application** in the supplied files. No supplied code connects webcam classifications to the radio receiver, establishes an identity link between camera and wearable, or provides the corresponding App Lab/Python bridge consumer.

## System architecture

```mermaid
flowchart LR
  subgraph WearableRadio[Wearable and radio path]
    Pulse[Pulse sensor code path]
    IMU[MPU6050]
    ESP[ESP32 transmitter\nimpact and stillness heuristic]
    Pulse --> ESP
    IMU --> ESP
    ESP -- nRF24L01+\n8-byte packet --> RX[UNO Q receiver]
  end
  subgraph Environment[Environmental receiver path]
    DHT[DHT11]
    DS[DS18B20]
    Analog[Optional raw analog input]
    RX --> OLED[OLED and serial CSV-like output]
    RX --> Alert[RGB LED, buzzer, relay]
    DHT --> RX
    DS --> RX
    Analog --> RX
  end
  subgraph Vision[Separate webcam demo]
    Cam[Laptop webcam]
    Server[Laptop Python TCP/JPEG server]
    Client[UNO Q Python vision client]
    Models[Five ONNX models\nand four scaler JSON files]
    Cam --> Server
    Server -- TCP port 5000 --> Client
    Models --> Client
    Client -- annotated JPEG --> Server
  end
```

The diagram reflects the source files and their separate data paths. It is not a verified wiring diagram.

### Intended hot/cold solution design

The following second diagram records the team's stated goals. Dashed arrows identify proposed integrations that are not implemented in the supplied code.

```mermaid
flowchart LR
  subgraph Hot[Hot conditions: intended solutions]
    Field[Local village or field conditions] -.-> Hub[Village central monitoring]
    Hub -. local alert .-> Band[Farmer wristband\nvibration or local-language message]
    CropSensors[Temperature + soil moisture] -. predefined conditions .-> WaterControl[Watering controller]
    WaterControl -. activate when needed .-> Sprinkler[Sprinkler system]
  end
  subgraph Cold[Cold conditions: Carebot concept]
    Room[Room temperature sensors] -. cold-condition rule .-> Carebot[Mobile Carebot]
    Camera[Bot-mounted webcam] -. video .-> Pose[YOLOv8 pose/keypoints]
    Pose -. movement sequence .-> BiLSTM[BiLSTM activity/fall model]
    BandData[Wearable pulse/movement data] -.-> Carebot
    BiLSTM -. emergency alert .-> SMS[SMS to nearby neighbors]
    Carebot -. alert decision .-> SMS
  end
```

This concept diagram must not be read as evidence that the dashed integrations or behaviors are implemented.

## Actual prototype photographs

The following original project photographs are included unchanged. Captions describe only what is visible; they do not claim that every shown component is represented in the supplied firmware.

![Front view of a prototype robot with a mounted webcam and front sensors](assets/prototype/thermosync-node-front.jpg)
*Prototype front view, showing the webcam mount, front-facing sensor modules, and visible wiring.*

![Prototype apparatus displayed on a table](assets/prototype/prototype-apparatus.jpg)
*Prototype apparatus and sensor/control assembly as photographed by the team.*

![Wheeled robot prototype with onboard modules and exposed wiring](assets/prototype/wheeled-robot-prototype.jpg)
*Wheeled prototype with onboard modules and exposed wiring.*

![Pose detection demonstration screenshot](assets/prototype/pose-detection-demo.jpg)
*Vision demonstration screenshot with person-detection boxes and pose keypoints.*

## Features

- Temperature and humidity monitoring using the DHT11 sensor, with additional temperature sensing using the DS18B20
- LED and buzzer outputs, along with an active-low relay, that respond to predefined conditions
- Live system status on an SSD1306 OLED display and through serial output
- Structured serial data rows beginning with `DATA,` for easy logging and analysis
- Wireless communication between ESP32 and UNO Q using nRF24L01+ modules, with matching address, channel, data rate and packet structure
- Prototype fall detection using MPU6050, which looks for an impact followed by stillness and raises a time-limited fall flag
- Pulse (BPM) reading code on ESP32 GPIO 34 using the PulseSensorPlayground library (hardware testing pending)
- Live webcam streaming from a laptop to UNO Q as JPEG frames, with annotated frames sent back
- Pose detection and time-based posture and fall analysis code running on the Python side of UNO Q

 
## Hardware Components

- **Wearable:** ESP32, MPU6050 accelerometer, nRF24L01+ radio, pulse sensor (testing pending)
- **Receiver:** Arduino UNO Q, DHT11, DS18B20, nRF24L01+, SSD1306 128×64 OLED, RGB LED, buzzer, relay module, optional analog input
- **Vision:** Laptop with webcam, and UNO Q running the vision client

Pin assignments and precautions are given in [Hardware notes](docs/HARDWARE.md).

## Software and technologies

Arduino C/C++, ESP32 Arduino core, Arduino UNO Q/RouterBridge, RF24, PulseSensorPlayground, DHT sensor library, OneWire, DallasTemperature, U8g2, Python, OpenCV, NumPy, ONNX Runtime, TCP sockets, and JSON scaler files.

See [requirements.txt](requirements.txt), [model file list](vision/models/README.md), and [software setup](docs/SOFTWARE_SETUP.md).

## Project Structure

```text
ThermoSync/
├── README.md
├── requirements.txt
├── .gitignore
├── assets/prototype/          # prototype photographs
├── docs/
│   ├── ARCHITECTURE.md
│   ├── HARDWARE.md
│   ├── SOFTWARE_SETUP.md
│   └── TEAM_CONTRIBUTIONS.md
├── firmware/
│   ├── esp32_band/
│   └── uno_q_receiver/
└── vision/
    ├── laptop_webcam_server.py
    ├── uno_q_vision_client.py
    └── models/README.md       # model file details
```

## Limitations and Future Scope

### Current Limitations

- Vision model and scaler files are not included in this repository
- The WBGT output is an estimate, as no calibrated radiant-temperature sensor is used
- Camera-based monitoring and the wearable currently work as separate modules
- Hardware testing and validation are still to be documented

### Future Scope

- Farmer heat alerts through wristband vibration and local-language messages
- Soil-moisture based sprinkler control
- Cold-condition detection with SMS alerts to neighbours
- Carebot movement and motor control
- App Lab integration on the UNO Q
- Testing of sensor accuracy and radio reliability
## Team

This project was developed collaboratively by the following team members:

- Pratikshya Padhy
- Swarnaprava Mohanty
- Shreeja Swikruti Sahu
- Amar Prasad Pati
- Ashutosh Sahu
- Roshan Kumar Sahu

See [Team contributions](docs/TEAM_CONTRIBUTIONS.md).


