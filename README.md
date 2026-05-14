# USB Focus Cam

USB camera preview with real-time focus score, interactive device diagnostics, and adjustable resolution/FPS.

## Setup

```
pip install -r requirements.txt
```

## Run

```bash
python focus_cam.py
```

默认会进入交互式 CLI 菜单。

也可以双击 `run_focus_cam.bat`。

Useful CLI commands:

```bash
python focus_cam.py list
python focus_cam.py doctor
python focus_cam.py run --select-camera
python focus_cam.py run --backend dshow --index 0
python focus_cam.py menu
```

What they do:

- `menu`: 打开交互式 CLI 菜单
- `run`: 直接启动预览窗口
- `list`: 扫描 OpenCV 可打开的视频源，并打印 Windows 相机/视频设备
- `doctor`: 输出更完整的诊断信息
- `--select-camera`: 启动前交互式选择一个已探测到的视频源

## Project Structure

- `focus_cam.py`: thin CLI entrypoint and command routing
- `cli_ui.py`: terminal menu, list, and diagnostic commands
- `camera_runtime.py`: config loading, runtime settings, CLI override normalization
- `camera_devices.py`: OpenCV source open/probe/scan logic and Windows camera/video device diagnostics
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
