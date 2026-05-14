# USB Focus Cam

USB camera preview with real-time focus score and adjustable resolution/FPS.

## Setup

```
pip install -r requirements.txt
```

## Run

```
python focus_cam.py
```

or double-click `run_focus_cam.bat`.

## Hotkeys

- 1/2/3/4: 640x480 / 1280x720 / 1920x1080 / 2592x1944
- +/-: adjust FPS (step 5)
- t/T: adjust focus threshold (step 10)
- c: capture still image
- e: toggle edge overlay
- q: quit

Mouse:
- Wheel: zoom in/out
- Left drag: pan
- Right click: measure distance (2 points)

## Config

Edit `config.ini` to set defaults.
For the Lito USB3.0 microscope camera, keep `backend = lito`; it uses the
official Lito SDK installed under `C:\Program Files\Lito\LitoDigital\x64`.
