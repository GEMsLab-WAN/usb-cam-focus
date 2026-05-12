import configparser
from dataclasses import dataclass
import os


@dataclass
class RuntimeSettings:
    camera_index: int
    backend: str
    scan_max_index: int
    width: int | None
    height: int | None
    fps: int | None
    fourcc: str
    warmup_frames: int
    log_level: str
    threshold: float
    mm_per_pixel: float
    capture_dir: str


def get_config_int(config, section, option, fallback):
    raw = config.get(section, option, fallback=str(fallback))
    try:
        return int(str(raw).strip())
    except (TypeError, ValueError):
        return fallback


def load_config(path, valid_backends, valid_log_levels):
    config = configparser.ConfigParser()
    if os.path.exists(path):
        config.read(path, encoding="utf-8")

    settings = RuntimeSettings(
        camera_index=get_config_int(config, "camera", "index", 0),
        backend=config.get("camera", "backend", fallback="auto").strip().lower(),
        scan_max_index=get_config_int(config, "camera", "scan_max_index", 10),
        width=get_config_int(config, "camera", "width", 640),
        height=get_config_int(config, "camera", "height", 480),
        fps=get_config_int(config, "camera", "fps", 30),
        fourcc=config.get("camera", "fourcc", fallback="MJPG").strip().upper(),
        warmup_frames=get_config_int(config, "camera", "warmup_frames", 8),
        log_level=config.get("camera", "log_level", fallback="error").strip().lower(),
        threshold=config.getfloat("focus", "threshold", fallback=120.0),
        mm_per_pixel=config.getfloat("measure", "mm_per_pixel", fallback=0.0),
        capture_dir=config.get("capture", "dir", fallback="captures"),
    )
    normalize_settings(settings, valid_backends, valid_log_levels)
    return settings


def apply_cli_overrides(settings, args, valid_backends, valid_log_levels):
    overrides = {
        "camera_index": args.index,
        "backend": args.backend,
        "scan_max_index": args.scan_max_index,
        "width": args.width,
        "height": args.height,
        "fps": args.fps,
        "fourcc": args.fourcc.upper() if args.fourcc else None,
        "warmup_frames": args.warmup_frames,
        "log_level": args.log_level,
        "threshold": args.threshold,
        "mm_per_pixel": args.mm_per_pixel,
        "capture_dir": args.capture_dir,
    }
    for key, value in overrides.items():
        if value is not None:
            setattr(settings, key, value)

    normalize_settings(settings, valid_backends, valid_log_levels)
    return settings


def normalize_settings(settings, valid_backends, valid_log_levels):
    if settings.backend not in valid_backends:
        settings.backend = "auto"
    settings.scan_max_index = max(1, int(settings.scan_max_index))
    settings.warmup_frames = max(0, int(settings.warmup_frames))
    if settings.width is not None and settings.width <= 0:
        settings.width = None
    if settings.height is not None and settings.height <= 0:
        settings.height = None
    if settings.fps is not None and settings.fps <= 0:
        settings.fps = None
    if settings.log_level not in valid_log_levels:
        settings.log_level = "error"
    if not settings.fourcc:
        settings.fourcc = "AUTO"
    settings.fourcc = settings.fourcc.upper()
    if settings.fourcc != "AUTO" and len(settings.fourcc) != 4:
        settings.fourcc = "MJPG"


def print_runtime_summary(settings, config_path, backend_label, format_resolution):
    print("Runtime settings:")
    print(f"  config file : {config_path}")
    print(f"  preferred   : index {settings.camera_index} via {backend_label(settings.backend)}")
    print(f"  request     : {format_resolution(settings.width, settings.height)} @ {settings.fps or 0} fps")
    print(f"  fourcc      : {settings.fourcc}")
    print(f"  warmup      : {settings.warmup_frames} frames")
    print(f"  threshold   : {settings.threshold:.1f}")
    print(f"  scan range  : 0-{settings.scan_max_index - 1}")
