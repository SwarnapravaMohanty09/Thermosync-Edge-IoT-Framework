# Software Setup

This guide explains how to set up the ThermoSync software.

## Python webcam and vision demo

The laptop server uses OpenCV's DirectShow capture backend and is intended for Windows. The UNO Q client uses the same `requirements.txt` dependencies, including ONNX Runtime.

1. Install a compatible Python 3 environment on the laptop and the UNO Q. Check that ONNX Runtime supports your UNO Q image before installing.

2. On the Windows laptop, open PowerShell and run:

   ```powershell
   git clone https://github.com/SwarnapravaMohanty09/Thermosync-Edge-IoT-Framework.git
   cd Thermosync-Edge-IoT-Framework
   py -3 -m venv .venv
   .\.venv\Scripts\Activate.ps1
   python -m pip install --upgrade pip
   python -m pip install -r requirements.txt
   python vision\laptop_webcam_server.py
   ```

   The server listens on port 5000 and shows a webcam preview after the client connects. It exits with an error if the camera cannot be opened.

3. Model files are not included in this repository. Copy the five model files and four scaler JSON files listed in [the models README](../vision/models/README.md) into a folder on the UNO Q.

4. On the UNO Q, get the project code, activate its Python environment and install the requirements. Then run the following from the project folder:

   ```bash
   export THERMOSYNC_LAPTOP_IP="<laptop-ip-reachable-from-uno-q>"
   export THERMOSYNC_PORT="5000"
   export THERMOSYNC_MODEL_DIR="$HOME/thermosync_models"
   python3 vision/uno_q_vision_client.py
   ```

5. If files are reported missing, check the filenames and `THERMOSYNC_MODEL_DIR`. If the connection fails, check the network and allow TCP port 5000 through the laptop firewall.

6. Press `q` in either laptop window, or `Ctrl+C` in the UNO Q terminal, to stop.

The vision demo runs independently of the radio receiver sketch.

## Arduino sketches

Open the ESP32 transmitter and UNO Q receiver sketches separately in Arduino IDE. Select your board and port, install the libraries named in the main README, and check the pin and power notes in [HARDWARE.md](HARDWARE.md).

