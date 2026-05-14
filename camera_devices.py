import json
import os
import subprocess

import cv2


BACKEND_CODES = {
    "auto": None,
    "any": getattr(cv2, "CAP_ANY", None),
    "dshow": getattr(cv2, "CAP_DSHOW", None),
    "msmf": getattr(cv2, "CAP_MSMF", None),
}


WINDOWS_DEVICE_CLASSES = ("Camera", "Image", "Media")
VIDEO_DEVICE_KEYWORDS = (
    "camera",
    "webcam",
    "video",
    "capture",
    "stream",
    "uvc",
    "usb video",
    "hd usb",
)


LOG_LEVEL_CODES = {
    "silent": 0,
    "fatal": 1,
    "error": 2,
    "warning": 3,
    "info": 4,
    "debug": 5,
    "verbose": 6,
}


def backend_label(name):
    return name.upper()


def unique_preserve_order(values):
    unique = []
    seen = set()
    for value in values:
        if value in seen:
            continue
        seen.add(value)
        unique.append(value)
    return unique


def get_backend_candidates(backend_name):
    if backend_name not in BACKEND_CODES:
        backend_name = "auto"

    if backend_name in ("dshow", "msmf"):
        return [backend_name]

    candidates = []
    if os.name == "nt":
        for candidate in ("dshow", "msmf"):
            if candidate in BACKEND_CODES:
                candidates.append(candidate)
    if backend_name == "any":
        candidates.append("any")
    candidates.append("auto")
    return unique_preserve_order(candidates)


def get_scan_backend_order(preferred_backend):
    base = get_backend_candidates(preferred_backend)
    scan_order = [name for name in base if name not in ("auto", "any")]
    if not scan_order:
        scan_order = base[:]
    if preferred_backend == "any" and "any" not in scan_order:
        scan_order.append("any")
    return unique_preserve_order(scan_order)


def get_discovery_backends(preferred_backend):
    backends = []
    for name in get_backend_candidates(preferred_backend):
        if name != "auto":
            backends.append(name)
    for name in ("dshow", "msmf", "any"):
        if name in BACKEND_CODES and name != "auto":
            backends.append(name)
    return unique_preserve_order(backends)


def configure_opencv_logging(level_name):
    level_name = (level_name or "error").strip().lower()
    level_code = LOG_LEVEL_CODES.get(level_name, LOG_LEVEL_CODES["error"])

    set_log_level = getattr(cv2, "setLogLevel", None)
    if callable(set_log_level):
        try:
            set_log_level(level_code)
            return
        except Exception:
            pass

    utils_logging = getattr(getattr(cv2, "utils", None), "logging", None)
    if utils_logging is not None:
        setter = getattr(utils_logging, "setLogLevel", None)
        if callable(setter):
            attr_name = f"LOG_LEVEL_{level_name.upper()}"
            attr_value = getattr(utils_logging, attr_name, None)
            if attr_value is not None:
                try:
                    setter(attr_value)
                except Exception:
                    pass


def set_camera_props(cap, width, height, fps):
    if width is not None:
        cap.set(cv2.CAP_PROP_FRAME_WIDTH, width)
    if height is not None:
        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, height)
    if fps is not None:
        cap.set(cv2.CAP_PROP_FPS, fps)


def set_camera_fourcc(cap, fourcc_name):
    if not fourcc_name or fourcc_name == "auto":
        return
    if len(fourcc_name) != 4:
        return
    cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*fourcc_name))


def warmup_camera(cap, warmup_frames):
    for _ in range(max(0, warmup_frames)):
        ok, _ = cap.read()
        if not ok:
            break


def open_camera(index, backend_name, width=None, height=None, fps=None, fourcc="AUTO", warmup_frames=0):
    backend_code = BACKEND_CODES.get(backend_name)
    if backend_code is None:
        cap = cv2.VideoCapture(index)
    else:
        cap = cv2.VideoCapture(index, backend_code)
    if cap.isOpened():
        set_camera_fourcc(cap, fourcc)
        set_camera_props(cap, width, height, fps)
        warmup_camera(cap, warmup_frames)
    return cap


def probe_camera(index, backend_name, width=None, height=None, fps=None, fourcc="AUTO", warmup_frames=0):
    cap = open_camera(index, backend_name, width, height, fps, fourcc, warmup_frames)
    if not cap.isOpened():
        cap.release()
        return None

    ok, frame = cap.read()
    if not ok or frame is None:
        cap.release()
        return None

    shape = frame.shape[:2]
    cap.release()
    return {
        "index": index,
        "backend": backend_name,
        "shape": shape,
    }


def scan_cameras(max_index, preferred_index=None, preferred_backend="auto",
                 width=None, height=None, fps=None, fourcc="AUTO", warmup_frames=0):
    ordered = []
    seen = set()

    def add_candidate(index, backend_name):
        key = (index, backend_name)
        if key not in seen:
            seen.add(key)
            ordered.append(key)

    preferred_index = preferred_index if preferred_index is not None else 0
    for backend_name in get_backend_candidates(preferred_backend):
        add_candidate(preferred_index, backend_name)

    backend_cycle = get_scan_backend_order(preferred_backend)
    for backend_name in backend_cycle:
        for index in range(max_index):
            add_candidate(index, backend_name)

    found = []
    for index, backend_name in ordered:
        result = probe_camera(index, backend_name, width, height, fps, fourcc, warmup_frames)
        if result is not None:
            found.append(result)
    return found


def dedupe_cameras(found_cameras):
    unique = []
    seen_sources = set()
    for item in found_cameras:
        source_key = (item["index"], item["backend"])
        if source_key in seen_sources:
            continue
        seen_sources.add(source_key)
        unique.append(item)
    return unique


def scan_with_settings(settings):
    return dedupe_cameras(scan_cameras(
        settings.scan_max_index,
        settings.camera_index,
        settings.backend,
        settings.width,
        settings.height,
        settings.fps,
        settings.fourcc,
        settings.warmup_frames,
    ))


def discover_all_sources(settings):
    found = []
    for backend_name in get_discovery_backends(settings.backend):
        found.extend(scan_cameras(
            settings.scan_max_index,
            settings.camera_index,
            backend_name,
            settings.width,
            settings.height,
            settings.fps,
            settings.fourcc,
            settings.warmup_frames,
        ))
    return dedupe_cameras(found)


def select_camera(settings):
    for backend_name in get_backend_candidates(settings.backend):
        cap = open_camera(
            settings.camera_index,
            backend_name,
            settings.width,
            settings.height,
            settings.fps,
            settings.fourcc,
            settings.warmup_frames,
        )
        if cap.isOpened():
            ok, _ = cap.read()
            if ok:
                return cap, settings.camera_index, backend_name, []
        cap.release()

    found = scan_cameras(
        settings.scan_max_index,
        settings.camera_index,
        settings.backend,
        settings.width,
        settings.height,
        settings.fps,
        settings.fourcc,
        settings.warmup_frames,
    )
    if not found:
        return None, settings.camera_index, settings.backend, []

    selected = found[0]
    cap = open_camera(
        selected["index"],
        selected["backend"],
        settings.width,
        settings.height,
        settings.fps,
        settings.fourcc,
        settings.warmup_frames,
    )
    if not cap.isOpened():
        cap.release()
        return None, settings.camera_index, settings.backend, found
    return cap, selected["index"], selected["backend"], found


def try_get_windows_camera_devices_with_pnputil():
    devices = []
    for class_name in WINDOWS_DEVICE_CLASSES:
        try:
            result = subprocess.run(
                ["pnputil", "/enum-devices", "/class", class_name],
                capture_output=True,
                text=True,
                timeout=8,
                check=False,
            )
        except (FileNotFoundError, subprocess.SubprocessError):
            return None
        if result.returncode != 0:
            return None
        devices.extend(parse_pnputil_devices(result.stdout))
    return devices


def parse_pnputil_devices(output):
    devices = []
    current = {}
    for line in output.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("Microsoft PnP Utility"):
            continue
        if ":" not in line:
            continue
        key, value = line.split(":", 1)
        key = key.strip().lower()
        value = value.strip()
        if key == "instance id":
            if current:
                devices.append(current)
                current = {}
            current["instance_id"] = value
        elif key == "device description":
            current["name"] = value
        elif key == "class name":
            current["class_name"] = value
        elif key == "manufacturer name":
            current["manufacturer"] = value
        elif key == "status":
            current["status"] = value
        elif key == "driver name":
            current["driver"] = value
    if current:
        devices.append(current)
    return devices


def try_get_windows_camera_devices_with_powershell():
    command = (
        "$ErrorActionPreference='Stop';"
        "$devices=@(Get-CimInstance Win32_PnPEntity | "
        "Where-Object { $_.PNPClass -in @('Camera','Image') -or $_.Service -match 'usbvideo|uvc' } | "
        "Select-Object Name,PNPClass,Status,Service,DeviceID);"
        "$devices | ConvertTo-Json -Compress"
    )
    try:
        result = subprocess.run(
            ["powershell", "-NoProfile", "-Command", command],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
    except (FileNotFoundError, subprocess.SubprocessError) as exc:
        return [], str(exc)

    if result.returncode != 0:
        error = (result.stderr or result.stdout or "Unknown PowerShell error").strip()
        return [], error

    payload = result.stdout.strip()
    if not payload:
        return [], None
    try:
        data = json.loads(payload)
    except json.JSONDecodeError:
        return [], payload

    if isinstance(data, dict):
        data = [data]

    devices = []
    for item in data:
        devices.append({
            "name": item.get("Name", ""),
            "class_name": item.get("PNPClass", ""),
            "status": item.get("Status", ""),
            "driver": item.get("Service", ""),
            "instance_id": item.get("DeviceID", ""),
            "manufacturer": "",
        })
    return devices, None


def get_windows_camera_devices():
    if os.name != "nt":
        return {"devices": [], "error": "Windows device enumeration is only available on Windows."}

    devices = try_get_windows_camera_devices_with_pnputil()
    if devices is not None:
        return {"devices": devices, "error": None}

    devices, error = try_get_windows_camera_devices_with_powershell()
    return {"devices": devices, "error": error}


def filter_windows_devices(devices, show_all=False):
    visible_devices = []
    for device in devices:
        if not is_likely_video_device(device):
            continue
        if not show_all and str(device.get("status", "")).lower() in ("disconnected", "unknown"):
            continue
        visible_devices.append(device)
    return visible_devices


def is_likely_video_device(device):
    class_name = str(device.get("class_name", "")).lower()
    if class_name in ("camera", "image"):
        return True

    haystack = " ".join([
        str(device.get("name", "")),
        str(device.get("driver", "")),
        str(device.get("instance_id", "")),
    ]).lower()
    return any(keyword in haystack for keyword in VIDEO_DEVICE_KEYWORDS)


def format_resolution(width, height):
    return f"{width or 0}x{height or 0}"


def format_opencv_camera(item):
    shape = item.get("shape")
    shape_text = f"{shape[1]}x{shape[0]}" if shape else "unknown"
    return f"index {item['index']} via {backend_label(item['backend'])} ({shape_text})"


def get_source_choice_label(item):
    return f"{item['index']:>2} | {backend_label(item['backend']):<5} | {format_opencv_camera(item)}"


def print_opencv_camera_list(found_cameras):
    if not found_cameras:
        print("OpenCV probe: no cameras opened successfully.")
        return
    print("OpenCV probe:")
    for item in found_cameras:
        print(f"  - {format_opencv_camera(item)}")


def print_windows_device_list(devices, error=None, show_all=False):
    if error:
        print(f"Windows devices: unavailable ({error})")
        return
    visible_devices = filter_windows_devices(devices, show_all)
    if not visible_devices:
        suffix = " (including disconnected)" if show_all else ""
        print(f"Windows devices: no camera-class devices found{suffix}.")
        return
    print("Windows camera devices:")
    for device in visible_devices:
        status = device.get("status") or "Unknown"
        manufacturer = device.get("manufacturer") or "Unknown vendor"
        driver = device.get("driver") or "unknown-driver"
        class_name = device.get("class_name") or "UnknownClass"
        print(f"  - {device.get('name', 'Unnamed device')} [{class_name}] status={status}, vendor={manufacturer}, driver={driver}")


def print_scan_failure_summary(settings):
    attempted_backends = ", ".join(backend_label(name) for name in get_scan_backend_order(settings.backend))
    print(f"Cannot open camera index {settings.camera_index}")
    if settings.backend in ("auto", "any"):
        print(f"Scanned backends: {attempted_backends} (preferred index also tried with {backend_label(settings.backend)})")
    else:
        print(f"Scanned backends: {attempted_backends}")
    print(f"Scanned indexes: 0-{settings.scan_max_index - 1}")
