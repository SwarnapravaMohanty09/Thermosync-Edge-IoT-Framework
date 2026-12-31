# Vision deployment files

The UNO Q vision client requires all of these files in the directory selected by `THERMOSYNC_MODEL_DIR` (default `~/thermosysc_models`):

| File | Purpose inferred from the source |
| --- | --- |
| `yolov8n-pose-320.onnx` | 320px pose detector; expected output is `[1, 56, 3549]` |
| `posture_classifier.onnx` | 30-sample posture classifier (standing, chair, bed) |
| `standing_fall_model.onnx` | posture-specific temporal fall model |
| `chair_fall_model.onnx` | posture-specific temporal fall model |
| `bed_fall_model.onnx` | posture-specific temporal fall model |
| `posture_scaler.json` | mean/scale arrays, 20 features |
| `standing_scaler.json` | mean/scale arrays, 24 features |
| `chair_scaler.json` | mean/scale arrays, 24 features |
| `bed_scaler.json` | mean/scale arrays, 24 features |


