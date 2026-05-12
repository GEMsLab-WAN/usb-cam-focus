# USB Focus Cam

USB camera preview with real-time focus score, interactive device diagnostics, and adjustable resolution/FPS.

## Setup

```
pip install -r requirements.txt
```

## Run

```
python focus_cam.py
```

or double-click `run_focus_cam.bat`.

Useful CLI commands:

```bash
python focus_cam.py list
python focus_cam.py doctor
python focus_cam.py run --select-camera
python focus_cam.py run --backend dshow --index 0
```

What they do:

- `run`: start the preview window
- `list`: probe OpenCV cameras and print Windows camera devices
- `doctor`: show a richer diagnosis when a camera does not open
- `--select-camera`: interactively choose a probed camera before preview starts

## Project Structure

- `focus_cam.py`: thin CLI entrypoint and command routing
- `camera_runtime.py`: config loading, runtime settings, CLI override normalization
- `camera_devices.py`: OpenCV camera open/probe/scan logic and Windows device diagnostics
- `focus_preview.py`: preview window, focus scoring, mouse interaction, hotkeys
- `run_focus_cam.bat`: Windows launcher that forwards CLI args

## Hotkeys

- 1/2/3/4: 640x480 / 1280x720 / 1920x1080 / 2592x1944
- +/-: adjust FPS (step 5)
- t/T: adjust focus threshold (step 10)
- c: capture still image
- e: toggle edge overlay
- n: switch to next detected camera
- q: quit

Mouse:
- Wheel: zoom in/out
- Left drag: pan
- Right click: measure distance (2 points)

## Config

Edit `config.ini` to set defaults.

CLI flags override `config.ini`, for example:

```bash
python focus_cam.py run --backend msmf --index 0 --scan-max-index 3
```
