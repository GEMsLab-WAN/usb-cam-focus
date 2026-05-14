from collections import deque
import os

import cv2

from camera_devices import backend_label, dedupe_cameras, format_opencv_camera, get_source_choice_label, open_camera, print_scan_failure_summary, print_windows_device_list, select_camera, set_camera_props, get_windows_camera_devices


def laplacian_focus_score(gray):
    return cv2.Laplacian(gray, cv2.CV_64F).var()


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


def choose_camera_interactively(found_cameras, current_index, current_backend):
    if not found_cameras:
        print("No OpenCV cameras were found to choose from.")
        return current_index, current_backend

    print("Detected cameras:")
    default_choice = 1
    for pos, item in enumerate(found_cameras, start=1):
        if item["index"] == current_index and item["backend"] == current_backend:
            default_choice = pos
        print(f"  {pos}. {get_source_choice_label(item)}")

    prompt = f"Select camera [Enter keeps {default_choice}]: "
    try:
        answer = input(prompt).strip()
    except EOFError:
        return current_index, current_backend

    if not answer:
        selected = found_cameras[default_choice - 1]
        return selected["index"], selected["backend"]
    if not answer.isdigit():
        print("Invalid selection, keeping current preferred camera.")
        return current_index, current_backend

    choice = int(answer)
    if choice < 1 or choice > len(found_cameras):
        print("Selection out of range, keeping current preferred camera.")
        return current_index, current_backend

    selected = found_cameras[choice - 1]
    return selected["index"], selected["backend"]


def run_preview(settings, capture_path):
    cap, camera_index, backend, found_cameras = select_camera(settings)
    if cap is None:
        print_scan_failure_summary(settings)
        print()
        device_report = get_windows_camera_devices()
        print_windows_device_list(device_report["devices"], error=device_report["error"], show_all=True)
        print()
        print("Tip: run `python focus_cam.py doctor` for a fuller diagnosis.")
        return 1

    found_cameras = dedupe_cameras(found_cameras)
    available_cameras = found_cameras or [{"index": camera_index, "backend": backend, "shape": None}]
    current_camera_pos = 0
    for pos, item in enumerate(available_cameras):
        if item["index"] == camera_index and item["backend"] == backend:
            current_camera_pos = pos
            break

    print("Keys: 1=640x480 2=1280x720 3=1920x1080 4=2592x1944")
    print("Keys: +/- fps, t/T adjust threshold, n next camera, c capture, e edges, q quit")
    print(f"Using camera index {camera_index} via {backend_label(backend)}")
    print(f"Requested stream: {settings.width or 0}x{settings.height or 0} @{settings.fps or 0} fps, FOURCC={settings.fourcc}")
    if found_cameras:
        print("Detected cameras:")
        for item in found_cameras:
            print(f"  {format_opencv_camera(item)}")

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
    target_fps = settings.fps
    threshold = settings.threshold
    mm_per_pixel = settings.mm_per_pixel
    width = settings.width
    height = settings.height
    fourcc = settings.fourcc
    warmup_frames = settings.warmup_frames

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
    return 0
