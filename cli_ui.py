from camera_devices import (
    BACKEND_CODES,
    backend_label,
    discover_all_sources,
    format_resolution,
    get_windows_camera_devices,
    print_opencv_camera_list,
    print_windows_device_list,
)
from camera_runtime import print_runtime_summary
from focus_preview import choose_camera_interactively, run_preview


def list_command(settings, config_path, show_all_windows_devices=False):
    found_cameras = discover_all_sources(settings)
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
    found_cameras = discover_all_sources(settings)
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
        print("  - OpenCV can already reach at least one source; launch the preview and choose a working source.")
        print("  - If the wrong source opens, set `index` and `backend` in config.ini to a working entry from the list above.")
        return 0

    print("  - If Windows lists the device as Disconnected or Disabled, reconnect it or enable it in Device Manager.")
    print("  - Close Zoom, WeChat, OBS, browser meeting tabs, and the Windows Camera app before retrying.")
    print("  - Try both `--backend dshow` and `--backend msmf` with a small `--scan-max-index` such as 3.")
    print("  - If Windows itself does not show an active camera-like device, the issue is likely driver, cable, hub, or USB power related.")
    return 1


def run_menu(settings, config_path, capture_path):
    while True:
        print()
        print("=" * 72)
        print("USB Focus Cam CLI")
        print("=" * 72)
        print_runtime_summary(settings, config_path, backend_label, format_resolution)
        print()
        print("1. Start preview")
        print("2. Scan all camera/video sources")
        print("3. Select source interactively")
        print("4. Change backend")
        print("5. Change preferred index")
        print("6. Run diagnostics")
        print("7. Show Windows device list")
        print("8. Quit")

        choice = prompt_text("Choose an action", default="1")
        print()

        if choice == "1":
            return run_preview(settings, capture_path)
        if choice == "2":
            list_command(settings, config_path, show_all_windows_devices=True)
            wait_for_enter()
            continue
        if choice == "3":
            found_cameras = discover_all_sources(settings)
            if found_cameras:
                settings.camera_index, settings.backend = choose_camera_interactively(
                    found_cameras,
                    settings.camera_index,
                    settings.backend,
                )
                print(f"Selected source: index {settings.camera_index} via {backend_label(settings.backend)}")
            else:
                print("No OpenCV camera/video sources were detected.")
            wait_for_enter()
            continue
        if choice == "4":
            choose_backend(settings)
            continue
        if choice == "5":
            choose_index(settings)
            continue
        if choice == "6":
            doctor_command(settings, config_path, show_all_windows_devices=True)
            wait_for_enter()
            continue
        if choice == "7":
            device_report = get_windows_camera_devices()
            print_windows_device_list(device_report["devices"], error=device_report["error"], show_all=True)
            wait_for_enter()
            continue
        if choice == "8":
            print("Bye.")
            return 0

        print("Unknown option.")
        wait_for_enter()


def choose_backend(settings):
    print("Available backends:")
    backend_names = list(BACKEND_CODES.keys())
    for pos, name in enumerate(backend_names, start=1):
        marker = " (current)" if name == settings.backend else ""
        print(f"  {pos}. {backend_label(name)}{marker}")

    answer = prompt_text("Choose backend number", default=str(max(1, backend_names.index(settings.backend) + 1)))
    if not answer.isdigit():
        print("Invalid backend choice.")
        wait_for_enter()
        return

    choice = int(answer)
    if choice < 1 or choice > len(backend_names):
        print("Backend choice out of range.")
        wait_for_enter()
        return

    settings.backend = backend_names[choice - 1]
    print(f"Backend set to {backend_label(settings.backend)}.")
    wait_for_enter()


def choose_index(settings):
    answer = prompt_text("Preferred camera index", default=str(settings.camera_index))
    if not answer.lstrip("-").isdigit():
        print("Invalid index.")
        wait_for_enter()
        return

    settings.camera_index = int(answer)
    print(f"Preferred index set to {settings.camera_index}.")
    wait_for_enter()


def prompt_text(label, default=None):
    prompt = f"{label}"
    if default is not None:
        prompt += f" [{default}]"
    prompt += ": "
    try:
        answer = input(prompt).strip()
    except EOFError:
        return str(default) if default is not None else ""
    if not answer and default is not None:
        return str(default)
    return answer


def wait_for_enter():
    try:
        input("Press Enter to continue...")
    except EOFError:
        pass
