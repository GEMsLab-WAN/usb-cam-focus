import argparse
import os

from camera_devices import (
    BACKEND_CODES,
    LOG_LEVEL_CODES,
    configure_opencv_logging,
    discover_all_sources,
)
from camera_runtime import apply_cli_overrides, load_config
from cli_ui import doctor_command, list_command, run_menu
from focus_preview import choose_camera_interactively, run_preview


def build_arg_parser():
    parser = argparse.ArgumentParser(
        description="USB camera focus preview with camera listing and diagnostics.",
    )
    parser.add_argument(
        "command",
        nargs="?",
        choices=("menu", "run", "list", "doctor"),
        default="menu",
        help="open the interactive menu, start preview, list sources, or print diagnostics",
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
    if args.command == "menu":
        return run_menu(settings, config_path, capture_path)

    if args.select_camera:
        found_cameras = discover_all_sources(settings)
        settings.camera_index, settings.backend = choose_camera_interactively(
            found_cameras,
            settings.camera_index,
            settings.backend,
        )

    return run_preview(settings, capture_path)


if __name__ == "__main__":
    raise SystemExit(main())
