import configparser
import ctypes
from collections import deque
import os
import threading

import cv2
import numpy as np


BACKEND_CODES = {
    "auto": None,
    "any": getattr(cv2, "CAP_ANY", None),
    "dshow": getattr(cv2, "CAP_DSHOW", None),
    "lito": "lito",
    "msmf": getattr(cv2, "CAP_MSMF", None),
}


LOG_LEVEL_CODES = {
    "silent": 0,
    "fatal": 1,
    "error": 2,
    "warning": 3,
    "info": 4,
    "debug": 5,
    "verbose": 6,
}


def laplacian_focus_score(gray):
    # Higher variance usually means sharper edges and better focus.
    return cv2.Laplacian(gray, cv2.CV_64F).var()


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


def load_config(path):
    config = configparser.ConfigParser()
    if os.path.exists(path):
        config.read(path, encoding="utf-8")

    camera_index = config.getint("camera", "index", fallback=2)
    backend = config.get("camera", "backend", fallback="auto").strip().lower()
    scan_max_index = config.getint("camera", "scan_max_index", fallback=10)
    width = config.getint("camera", "width", fallback=640)
    height = config.getint("camera", "height", fallback=480)
    fps = config.getint("camera", "fps", fallback=30)
    fourcc = config.get("camera", "fourcc", fallback="MJPG").strip().upper()
    warmup_frames = config.getint("camera", "warmup_frames", fallback=8)
    log_level = config.get("camera", "log_level", fallback="error").strip().lower()
    threshold = config.getfloat("focus", "threshold", fallback=120.0)
    mm_per_pixel = config.getfloat("measure", "mm_per_pixel", fallback=0.0)
    capture_dir = config.get("capture", "dir", fallback="captures")

    if width <= 0:
        width = None
    if height <= 0:
        height = None
    if fps <= 0:
        fps = None

    if backend not in BACKEND_CODES:
        backend = "auto"
    scan_max_index = max(1, scan_max_index)
    warmup_frames = max(0, warmup_frames)
    if fourcc != "AUTO" and len(fourcc) != 4:
        fourcc = "MJPG"
    if log_level not in LOG_LEVEL_CODES:
        log_level = "error"

    return (
        camera_index,
        backend,
        scan_max_index,
        width,
        height,
        fps,
        fourcc,
        warmup_frames,
        log_level,
        threshold,
        mm_per_pixel,
        capture_dir,
    )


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

    if backend_name == "lito":
        return [backend_name]
    if backend_name in ("dshow", "msmf"):
        return [backend_name]

    candidates = []
    if os.name == "nt":
        candidates.extend(["lito", "dshow", "msmf"])
    if backend_name == "any":
        candidates.append("any")
    candidates.append("auto")
    return unique_preserve_order(candidates)


def get_scan_backend_order(preferred_backend):
    if preferred_backend in ("lito", "dshow", "msmf"):
        return [preferred_backend]

    backends = get_backend_candidates(preferred_backend)
    if preferred_backend == "any":
        backends.append("any")
    return unique_preserve_order(backends)


class LitoResolution(ctypes.Structure):
    _fields_ = [
        ("width", ctypes.c_uint),
        ("height", ctypes.c_uint),
    ]


class LitoModelV2(ctypes.Structure):
    _fields_ = [
        ("name", ctypes.c_char_p),
        ("flag", ctypes.c_ulonglong),
        ("maxspeed", ctypes.c_uint),
        ("preview", ctypes.c_uint),
        ("still", ctypes.c_uint),
        ("maxfanspeed", ctypes.c_uint),
        ("ioctrol", ctypes.c_uint),
        ("xpixsz", ctypes.c_float),
        ("ypixsz", ctypes.c_float),
        ("res", LitoResolution * 16),
    ]


class LitoDeviceV2(ctypes.Structure):
    _fields_ = [
        ("displayname", ctypes.c_wchar * 64),
        ("id", ctypes.c_wchar * 64),
        ("model", ctypes.POINTER(LitoModelV2)),
    ]


class LitoCameraCapture:
    _dll = None
    _callback_type = ctypes.WINFUNCTYPE(None, ctypes.c_uint, ctypes.c_void_p)

    @classmethod
    def _load_dll(cls):
        if cls._dll is not None:
            return cls._dll

        dll_dir = os.environ.get("LITO_SDK_DIR", r"C:\Program Files\Lito\LitoDigital\x64")
        if hasattr(os, "add_dll_directory"):
            os.add_dll_directory(dll_dir)
        dll = ctypes.WinDLL(os.path.join(dll_dir, "litocam.dll"))

        handle = ctypes.c_void_p
        hresult = ctypes.c_long
        dll.Litocam_EnumV2.argtypes = [ctypes.POINTER(LitoDeviceV2)]
        dll.Litocam_EnumV2.restype = ctypes.c_uint
        dll.Litocam_Open.argtypes = [ctypes.c_wchar_p]
        dll.Litocam_Open.restype = handle
        dll.Litocam_Close.argtypes = [handle]
        dll.Litocam_get_Size.argtypes = [
            handle,
            ctypes.POINTER(ctypes.c_long),
            ctypes.POINTER(ctypes.c_long),
        ]
        dll.Litocam_get_Size.restype = hresult
        dll.Litocam_put_eSize.argtypes = [handle, ctypes.c_uint]
        dll.Litocam_put_eSize.restype = hresult
        dll.Litocam_StartPullModeWithCallback.argtypes = [
            handle,
            cls._callback_type,
            ctypes.c_void_p,
        ]
        dll.Litocam_StartPullModeWithCallback.restype = hresult
        dll.Litocam_PullImage.argtypes = [
            handle,
            ctypes.c_void_p,
            ctypes.c_int,
            ctypes.POINTER(ctypes.c_uint),
            ctypes.POINTER(ctypes.c_uint),
        ]
        dll.Litocam_PullImage.restype = hresult
        dll.Litocam_Stop.argtypes = [handle]
        dll.Litocam_Stop.restype = hresult

        cls._dll = dll
        return dll

    @classmethod
    def enumerate_devices(cls):
        try:
            dll = cls._load_dll()
        except OSError:
            return []

        devices = (LitoDeviceV2 * 16)()
        count = dll.Litocam_EnumV2(devices)
        return [devices[i] for i in range(count)]

    def __init__(self, index=0, width=None, height=None):
        self.dll = None
        self.handle = None
        self.device_name = None
        self.frame_w = 0
        self.frame_h = 0
        self._buffer = None
        self._image_event = threading.Event()
        self._callback = self._callback_type(self._on_camera_event)

        try:
            self.dll = self._load_dll()
            devices = self.enumerate_devices()
        except OSError:
            return
        if not devices:
            return
        if index < 0 or index >= len(devices):
            index = 0

        device = devices[index]
        self.device_name = device.displayname
        self.handle = self.dll.Litocam_Open(device.id)
        if not self.handle:
            self.handle = None
            return

        self._select_resolution(device, width, height)
        if not self._update_size():
            self.release()
            return

        if self.dll.Litocam_StartPullModeWithCallback(self.handle, self._callback, None) != 0:
            self.release()

    def _select_resolution(self, device, width, height):
        if not device.model:
            return
        model = device.model.contents
        preview_count = min(model.preview, len(model.res))
        if preview_count <= 0:
            return

        selected = 0
        if width and height:
            selected = min(
                range(preview_count),
                key=lambda idx: abs(model.res[idx].width - width) + abs(model.res[idx].height - height),
            )
        self.dll.Litocam_put_eSize(self.handle, selected)

    def _update_size(self):
        width = ctypes.c_long()
        height = ctypes.c_long()
        if self.dll.Litocam_get_Size(self.handle, ctypes.byref(width), ctypes.byref(height)) != 0:
            return False
        self.frame_w = width.value
        self.frame_h = height.value
        self._buffer = (ctypes.c_ubyte * (self.frame_w * self.frame_h * 4))()
        return True

    def _on_camera_event(self, event, _ctx):
        if event == 4:
            self._image_event.set()

    def isOpened(self):
        return self.handle is not None

    def read(self):
        if not self.isOpened():
            return False, None
        if not self._image_event.wait(3.0):
            return False, None
        self._image_event.clear()

        width = ctypes.c_uint()
        height = ctypes.c_uint()
        result = self.dll.Litocam_PullImage(
            self.handle,
            ctypes.cast(self._buffer, ctypes.c_void_p),
            32,
            ctypes.byref(width),
            ctypes.byref(height),
        )
        if result != 0:
            return False, None

        frame = np.ctypeslib.as_array(self._buffer).reshape((height.value, width.value, 4))
        return True, frame[:, :, :3].copy()

    def release(self):
        if self.handle is not None:
            self.dll.Litocam_Stop(self.handle)
            self.dll.Litocam_Close(self.handle)
            self.handle = None

    def set(self, _prop, _value):
        return False


def open_camera(index, backend_name, width=None, height=None, fps=None, fourcc="AUTO", warmup_frames=0):
    if backend_name == "lito":
        return LitoCameraCapture(index, width, height)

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
    seen_indexes = set()
    for item in found_cameras:
        index = item["index"]
        if index in seen_indexes:
            continue
        seen_indexes.add(index)
        unique.append(item)
    return unique


def select_camera(camera_index, backend, scan_max_index, width=None, height=None,
                  fps=None, fourcc="AUTO", warmup_frames=0):
    attempted = []
    for backend_name in get_backend_candidates(backend):
        cap = open_camera(camera_index, backend_name, width, height, fps, fourcc, warmup_frames)
        if cap.isOpened():
            ok, _ = cap.read()
            if ok:
                return cap, camera_index, backend_name, []
        cap.release()
        attempted.append(backend_name)

    found = scan_cameras(
        scan_max_index,
        camera_index,
        backend,
        width,
        height,
        fps,
        fourcc,
        warmup_frames,
    )
    if not found:
        return None, camera_index, backend, []

    selected = found[0]
    cap = open_camera(
        selected["index"],
        selected["backend"],
        width,
        height,
        fps,
        fourcc,
        warmup_frames,
    )
    if not cap.isOpened():
        cap.release()
        return None, camera_index, backend, found
    return cap, selected["index"], selected["backend"], found


def get_screen_size():
    try:
        import ctypes

        user32 = ctypes.windll.user32
        return user32.GetSystemMetrics(0), user32.GetSystemMetrics(1)
    except Exception:
        return None, None


def clamp(value, min_value, max_value):
    return max(min_value, min(value, max_value))


def draw_focus_trend(frame, history, threshold, current_score, ema_score, status_color):
    if not history:
        return

    graph_margin = 20
    graph_h = 90
    graph_w = min(320, frame.shape[1] - graph_margin * 2)
    graph_x = graph_margin
    graph_y = frame.shape[0] - graph_h - 20
    if graph_w <= 40 or graph_y <= 20:
        return

    overlay = frame.copy()
    cv2.rectangle(overlay, (graph_x, graph_y), (graph_x + graph_w, graph_y + graph_h), (18, 18, 18), -1)
    cv2.addWeighted(overlay, 0.55, frame, 0.45, 0, frame)
    cv2.rectangle(frame, (graph_x, graph_y), (graph_x + graph_w, graph_y + graph_h), (90, 90, 90), 1)

    scale_max = max(max(history), threshold, current_score, ema_score, 1.0)
    scale_min = min(min(history), threshold, 0.0)
    if scale_max - scale_min < 1e-6:
        scale_max = scale_min + 1.0

    def to_point(idx, value):
        if len(history) == 1:
            x = graph_x + 6
        else:
            x = graph_x + 6 + int((graph_w - 12) * idx / (len(history) - 1))
        normalized = (value - scale_min) / (scale_max - scale_min)
        y = graph_y + graph_h - 6 - int((graph_h - 12) * normalized)
        return x, y

    threshold_ratio = (threshold - scale_min) / (scale_max - scale_min)
    threshold_y = graph_y + graph_h - 6 - int((graph_h - 12) * threshold_ratio)
    threshold_y = clamp(threshold_y, graph_y + 6, graph_y + graph_h - 6)
    cv2.line(frame, (graph_x + 6, threshold_y), (graph_x + graph_w - 6, threshold_y), (0, 180, 255), 1)

    points = [to_point(i, value) for i, value in enumerate(history)]
    if len(points) >= 2:
        for start, end in zip(points, points[1:]):
            cv2.line(frame, start, end, status_color, 2)

    px, py = points[-1]
    cv2.circle(frame, (px, py), 3, (255, 255, 255), -1)
    cv2.putText(frame, f"Focus trend  now:{current_score:.1f}  thr:{threshold:.1f}",
                (graph_x + 8, graph_y - 8),
                cv2.FONT_HERSHEY_SIMPLEX, 0.5, (220, 220, 220), 1, cv2.LINE_AA)
    cv2.putText(frame, f"{scale_max:.0f}", (graph_x + graph_w - 42, graph_y + 14),
                cv2.FONT_HERSHEY_SIMPLEX, 0.4, (180, 180, 180), 1, cv2.LINE_AA)
    cv2.putText(frame, f"{scale_min:.0f}", (graph_x + graph_w - 42, graph_y + graph_h - 8),
                cv2.FONT_HERSHEY_SIMPLEX, 0.4, (180, 180, 180), 1, cv2.LINE_AA)


def on_mouse(event, x, y, flags, state):
    if state.get("display_w") is None or state.get("display_h") is None:
        return

    if event == cv2.EVENT_LBUTTONDOWN:
        state["dragging"] = True
        state["last_pos"] = (x, y)
    elif event == cv2.EVENT_LBUTTONUP:
        state["dragging"] = False
        state["last_pos"] = None
    elif event == cv2.EVENT_MOUSEMOVE and state.get("dragging"):
        last_pos = state.get("last_pos")
        if last_pos:
            dx = x - last_pos[0]
            dy = y - last_pos[1]
            roi_w = state.get("roi_w")
            roi_h = state.get("roi_h")
            if roi_w and roi_h:
                scale_x = roi_w / state["display_w"]
                scale_y = roi_h / state["display_h"]
                state["center_x"] -= dx * scale_x
                state["center_y"] -= dy * scale_y
        state["last_pos"] = (x, y)
    elif event == cv2.EVENT_MOUSEWHEEL:
        get_wheel_delta = getattr(cv2, "getMouseWheelDelta", None)
        if get_wheel_delta:
            delta = get_wheel_delta(flags)
        else:
            delta = 1 if flags > 0 else -1
        if delta == 0:
            return
        zoom = state.get("zoom", 1.0)
        zoom_step = 1.1 if delta > 0 else 1.0 / 1.1
        new_zoom = clamp(zoom * zoom_step, 1.0, 8.0)
        if abs(new_zoom - zoom) < 1e-3:
            return

        frame_w = state.get("frame_w")
        frame_h = state.get("frame_h")
        display_w = state.get("display_w")
        display_h = state.get("display_h")
        if not all([frame_w, frame_h, display_w, display_h]):
            return

        roi_w = frame_w / zoom
        roi_h = frame_h / zoom
        roi_x0 = state.get("center_x", frame_w / 2) - roi_w / 2
        roi_y0 = state.get("center_y", frame_h / 2) - roi_h / 2
        focus_x = roi_x0 + (x / display_w) * roi_w
        focus_y = roi_y0 + (y / display_h) * roi_h

        new_roi_w = frame_w / new_zoom
        new_roi_h = frame_h / new_zoom
        new_center_x = focus_x - (x / display_w) * new_roi_w + new_roi_w / 2
        new_center_y = focus_y - (y / display_h) * new_roi_h + new_roi_h / 2

        state["zoom"] = new_zoom
        state["center_x"] = new_center_x
        state["center_y"] = new_center_y
    elif event == cv2.EVENT_RBUTTONDOWN:
        if state.get("measure_a") is None or state.get("measure_b") is not None:
            state["measure_a"] = (x, y)
            state["measure_b"] = None
        else:
            state["measure_b"] = (x, y)


def main():
    base_dir = os.path.dirname(os.path.abspath(__file__))
    config_path = os.path.join(base_dir, "config.ini")
    (
        camera_index,
        backend,
        scan_max_index,
        width,
        height,
        target_fps,
        fourcc,
        warmup_frames,
        log_level,
        threshold,
        mm_per_pixel,
        capture_dir,
    ) = load_config(config_path)
    configure_opencv_logging(log_level)
    capture_path = os.path.join(base_dir, capture_dir)
    os.makedirs(capture_path, exist_ok=True)

    cap, camera_index, backend, found_cameras = select_camera(
        camera_index,
        backend,
        scan_max_index,
        width,
        height,
        target_fps,
        fourcc,
        warmup_frames,
    )
    if cap is None:
        print(f"Cannot open camera index {camera_index}")
        print("Scanned backends: DSHOW, MSMF, ANY, AUTO")
        print(f"Scanned indexes: 0-{scan_max_index - 1}")
        return

    found_cameras = dedupe_cameras(found_cameras)
    available_cameras = found_cameras or [{"index": camera_index, "backend": backend, "shape": None}]
    current_camera_pos = 0
    for pos, item in enumerate(available_cameras):
        if item["index"] == camera_index and item["backend"] == backend:
            current_camera_pos = pos
            break

    print("Keys: 1=640x480 2=1280x720 3=1920x1080 4=2592x1944")
    print("Keys: +/- fps, t/T adjust threshold, n next camera, q quit")
    print(f"Using camera index {camera_index} via {backend_label(backend)}")
    print(f"Requested stream: {width or 0}x{height or 0} @{target_fps or 0} fps, FOURCC={fourcc}")
    if found_cameras:
        print("Detected cameras:")
        for item in found_cameras:
            shape = item["shape"]
            shape_text = f"{shape[1]}x{shape[0]}" if shape else "unknown"
            print(f"  index {item['index']} via {backend_label(item['backend'])} ({shape_text})")

    screen_w, screen_h = get_screen_size()
    max_display_w = int(screen_w * 0.9) if screen_w else None
    max_display_h = int(screen_h * 0.9) if screen_h else None
    display_size = None
    last_frame_size = None
    focus_ema = None
    focus_history = deque(maxlen=180)

    window_name = "USB Camera Focus"
    cv2.namedWindow(window_name, cv2.WINDOW_AUTOSIZE)
    state = {
        "zoom": 1.0,
        "center_x": None,
        "center_y": None,
        "dragging": False,
        "last_pos": None,
        "measure_a": None,
        "measure_b": None,
    }
    cv2.setMouseCallback(window_name, on_mouse, state)

    while True:
        ret, frame = cap.read()
        if not ret:
            break

        frame_h, frame_w = frame.shape[:2]
        if last_frame_size != (frame_w, frame_h):
            last_frame_size = (frame_w, frame_h)
            if max_display_w and max_display_h:
                scale = min(max_display_w / frame_w, max_display_h / frame_h, 1.0)
                if scale < 1.0:
                    display_size = (int(frame_w * scale), int(frame_h * scale))
                else:
                    display_size = None
            else:
                display_size = None
            if state.get("center_x") is None or state.get("center_y") is None:
                state["center_x"] = frame_w / 2
                state["center_y"] = frame_h / 2

        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        if max(frame_w, frame_h) > 640:
            scale = 640 / max(frame_w, frame_h)
            gray_small = cv2.resize(gray, (int(frame_w * scale), int(frame_h * scale)),
                                    interpolation=cv2.INTER_AREA)
            score = laplacian_focus_score(gray_small)
        else:
            score = laplacian_focus_score(gray)
        ok = score >= threshold

        if focus_ema is None:
            focus_ema = score
        else:
            focus_ema = focus_ema * 0.85 + score * 0.15
        focus_history.append(score)

        zoom = state.get("zoom", 1.0)
        roi_w = max(1, int(frame_w / zoom))
        roi_h = max(1, int(frame_h / zoom))
        center_x = state.get("center_x") or (frame_w / 2)
        center_y = state.get("center_y") or (frame_h / 2)
        center_x = clamp(center_x, roi_w / 2, frame_w - roi_w / 2)
        center_y = clamp(center_y, roi_h / 2, frame_h - roi_h / 2)
        state["center_x"] = center_x
        state["center_y"] = center_y

        roi_x0 = int(center_x - roi_w / 2)
        roi_y0 = int(center_y - roi_h / 2)
        crop = frame[roi_y0:roi_y0 + roi_h, roi_x0:roi_x0 + roi_w]

        display_frame = crop
        if display_size:
            display_frame = cv2.resize(crop, display_size, interpolation=cv2.INTER_AREA)

        state["frame_w"] = frame_w
        state["frame_h"] = frame_h
        state["display_w"] = display_frame.shape[1]
        state["display_h"] = display_frame.shape[0]
        state["roi_w"] = roi_w
        state["roi_h"] = roi_h

        status = "OK" if ok else "BLUR"
        color = (0, 200, 0) if ok else (0, 0, 255)

        overlay = display_frame.copy()
        panel_w = min(320, display_frame.shape[1] - 20)
        panel_h = 190
        cv2.rectangle(overlay, (10, 10), (10 + panel_w, 10 + panel_h), (20, 20, 20), -1)
        cv2.addWeighted(overlay, 0.55, display_frame, 0.45, 0, display_frame)

        cv2.putText(display_frame, f"Focus: {status}", (20, 40),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.9, color, 2, cv2.LINE_AA)
        cv2.putText(display_frame, f"Score: {score:.1f}  EMA: {focus_ema:.1f}", (20, 70),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.6, (220, 220, 220), 1, cv2.LINE_AA)
        cv2.putText(display_frame, f"Threshold: {threshold:.1f}", (20, 95),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.6, (220, 220, 220), 1, cv2.LINE_AA)
        cv2.putText(display_frame,
                    f"Cam {camera_index} {backend_label(backend)} {frame_w}x{frame_h} @ {target_fps or 0} fps",
                    (20, 120),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.6, (220, 220, 220), 1, cv2.LINE_AA)
        cv2.putText(display_frame, f"Zoom: {zoom:.2f}x", (20, 145),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.6, (220, 220, 220), 1, cv2.LINE_AA)
        cv2.putText(display_frame, "Right-click: measure | n: next cam", (20, 170),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.5, (200, 200, 200), 1, cv2.LINE_AA)

        bar_w = min(240, display_frame.shape[1] - 40)
        bar_h = 12
        bar_x = 20
        bar_y = 185
        bar_scale_max = max(max(focus_history) if focus_history else 0.0, threshold, focus_ema, 1.0)
        norm = clamp(focus_ema / bar_scale_max, 0.0, 1.0)
        fill_w = int(bar_w * norm)
        cv2.rectangle(display_frame, (bar_x, bar_y), (bar_x + bar_w, bar_y + bar_h),
                      (90, 90, 90), 1)
        cv2.rectangle(display_frame, (bar_x, bar_y), (bar_x + fill_w, bar_y + bar_h),
                      color, -1)

        if state.get("edges"):
            gray_roi = cv2.cvtColor(display_frame, cv2.COLOR_BGR2GRAY)
            edges = cv2.Canny(gray_roi, 60, 160)
            edge_mask = edges > 0
            display_frame[edge_mask] = (0, 180, 255)

        if state.get("measure_a"):
            ax, ay = state["measure_a"]
            cv2.circle(display_frame, (ax, ay), 4, (255, 200, 0), -1)
        if state.get("measure_a") and state.get("measure_b"):
            ax, ay = state["measure_a"]
            bx, by = state["measure_b"]
            cv2.circle(display_frame, (bx, by), 4, (255, 200, 0), -1)
            cv2.line(display_frame, (ax, ay), (bx, by), (255, 200, 0), 2)
            dx = bx - ax
            dy = by - ay
            dist_px = (dx * dx + dy * dy) ** 0.5
            label = f"{dist_px:.1f} px"
            if mm_per_pixel > 0:
                label = f"{dist_px * mm_per_pixel:.2f} mm"
            cx = int((ax + bx) / 2)
            cy = int((ay + by) / 2)
            cv2.putText(display_frame, label, (cx + 8, cy - 8),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.6, (255, 200, 0), 2, cv2.LINE_AA)

        draw_focus_trend(display_frame, list(focus_history), threshold, score, focus_ema, color)
        cv2.imshow(window_name, display_frame)
        key = cv2.waitKey(1) & 0xFF

        if key == ord('q'):
            break
        if key == ord('c'):
            timestamp = cv2.getTickCount()
            filename = os.path.join(capture_path, f"capture_{timestamp}.png")
            cv2.imwrite(filename, frame)
            print(f"Saved: {filename}")
        if key == ord('e'):
            state["edges"] = not state.get("edges", False)
        if key == ord('n') and available_cameras:
            next_pos = (current_camera_pos + 1) % len(available_cameras)
            next_camera = available_cameras[next_pos]
            next_cap = open_camera(
                next_camera["index"],
                next_camera["backend"],
                width,
                height,
                target_fps,
                fourcc,
                warmup_frames,
            )
            if next_cap.isOpened():
                ret_next, _ = next_cap.read()
                if ret_next:
                    cap.release()
                    cap = next_cap
                    camera_index = next_camera["index"]
                    backend = next_camera["backend"]
                    current_camera_pos = next_pos
                    last_frame_size = None
                    display_size = None
                    state["center_x"] = None
                    state["center_y"] = None
                    print(f"Switched to camera index {camera_index} via {backend_label(backend)}")
                else:
                    next_cap.release()
        if key == ord('+'):
            target_fps = min(120, (target_fps or 30) + 5)
            set_camera_props(cap, None, None, target_fps)
        if key == ord('-'):
            target_fps = max(5, (target_fps or 30) - 5)
            set_camera_props(cap, None, None, target_fps)
        if key == ord('t'):
            threshold = max(10.0, threshold - 10.0)
        if key == ord('T'):
            threshold = threshold + 10.0
        if key == ord('1'):
            set_camera_props(cap, 640, 480, target_fps)
        if key == ord('2'):
            set_camera_props(cap, 1280, 720, target_fps)
        if key == ord('3'):
            set_camera_props(cap, 1920, 1080, target_fps)
        if key == ord('4'):
            set_camera_props(cap, 2592, 1944, target_fps)

    cap.release()
    cv2.destroyAllWindows()


if __name__ == "__main__":
    main()
