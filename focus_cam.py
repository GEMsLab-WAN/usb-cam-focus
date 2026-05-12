import argparse
import os

from camera_devices import (
    BACKEND_CODES,
    LOG_LEVEL_CODES,
    backend_label,
    configure_opencv_logging,
    format_resolution,
    get_windows_camera_devices,
    print_opencv_camera_list,
    print_windows_device_list,
    scan_with_settings,
)
from camera_runtime import apply_cli_overrides, load_config, print_runtime_summary
from focus_preview import choose_camera_interactively, run_preview


def build_arg_parser():
    parser = argparse.ArgumentParser(
        description="USB camera focus preview with camera listing and diagnostics.",
    )
    parser.add_argument(
        "command",
        nargs="?",
        choices=("run", "list", "doctor"),
        default="run",
        help="run the preview, list available cameras, or print diagnostics",
    )
    parser.add_argument("--index", type=int, help="preferred camera index")
    parser.add_argument(
        "--backend",
        choices=tuple(BACKEND_CODES.keys()),
        help="camera backend to use",
    )
    parser.add_argument("--scan-max-index", type=int, help="highest camera index scan count")
    parser.add_argument("--width", type=int, help="requested width")
    parser.add_argument("--height", type=int, help="requested height")
    parser.add_argument("--fps", type=int, help="requested FPS")
    parser.add_argument("--fourcc", help="requested FOURCC, e.g. MJPG or YUY2")
    parser.add_argument("--warmup-frames", type=int, help="frames to discard after opening")
    parser.add_argument(
        "--log-level",
        choices=tuple(LOG_LEVEL_CODES.keys()),
        help="OpenCV log level",
    )
    parser.add_argument("--threshold", type=float, help="focus threshold")
    parser.add_argument("--mm-per-pixel", type=float, help="measurement calibration")
    parser.add_argument("--capture-dir", help="directory for still captures")
    parser.add_argument(
        "--select-camera",
        action="store_true",
        help="interactively choose from detected OpenCV cameras before preview starts",
    )
    parser.add_argument(
        "--show-all-windows-devices",
        action="store_true",
        help="include disconnected Windows camera devices in list/doctor output",
    )
    return parser


def list_command(settings, config_path, show_all_windows_devices=False):
    found_cameras = scan_with_settings(settings)
    print_runtime_summary(settings, config_path, backend_label, format_resolution)
    print()
    print_opencv_camera_list(found_cameras)
    print()
    device_report = get_windows_camera_devices()
    print_windows_device_list(
        device_report["devices"],
        error=device_report["error"],
        show_all=show_all_windows_devices,
    )
    return 0 if found_cameras else 1


def doctor_command(settings, config_path, show_all_windows_devices=False):
    found_cameras = scan_with_settings(settings)
    device_report = get_windows_camera_devices()

    print_runtime_summary(settings, config_path, backend_label, format_resolution)
    print()
    print_opencv_camera_list(found_cameras)
    print()
    print_windows_device_list(
        device_report["devices"],
        error=device_report["error"],
        show_all=show_all_windows_devices,
    )
    print()
    print("Suggestions:")
    if found_cameras:
        print("  - OpenCV can already reach at least one camera; try `python focus_cam.py run --select-camera`.")
        print("  - If the wrong camera opens, set `index` and `backend` in config.ini to a working entry from the list above.")
        return 0

    print("  - If Windows lists the camera as Disconnected or Disabled, reconnect it or enable it in Device Manager.")
    print("  - Close Zoom, WeChat, OBS, browser meeting tabs, and the Windows Camera app before retrying.")
    print("  - Try both `--backend dshow` and `--backend msmf` with a small `--scan-max-index` such as 3.")
    print("  - If Windows itself does not show an active camera device, the issue is likely driver, cable, hub, or USB power related.")
    return 1


def main(argv=None):
    base_dir = os.path.dirname(os.path.abspath(__file__))
    config_path = os.path.join(base_dir, "config.ini")
    parser = build_arg_parser()
    args = parser.parse_args(argv)

    settings = load_config(config_path, BACKEND_CODES, LOG_LEVEL_CODES)
    apply_cli_overrides(settings, args, BACKEND_CODES, LOG_LEVEL_CODES)
    configure_opencv_logging(settings.log_level)

    capture_path = os.path.join(base_dir, settings.capture_dir)
    os.makedirs(capture_path, exist_ok=True)

    if args.command == "list":
        return list_command(settings, config_path, show_all_windows_devices=args.show_all_windows_devices)
    if args.command == "doctor":
        return doctor_command(settings, config_path, show_all_windows_devices=args.show_all_windows_devices)

    if args.select_camera:
        found_cameras = scan_with_settings(settings)
        settings.camera_index, settings.backend = choose_camera_interactively(
            found_cameras,
            settings.camera_index,
            settings.backend,
        )

    return run_preview(settings, capture_path)


if __name__ == "__main__":
    raise SystemExit(main())
