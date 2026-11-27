"""Starting the GUI: a local server plus its own window.

    python -m qtg gui            own app window (pywebview, Edge WebView2)
    python -m qtg gui --browser  open it in Brave/your browser instead
"""

from __future__ import annotations

import socket
import subprocess
import threading
import time
import webbrowser
from pathlib import Path

from .. import config


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def serve(settings: config.Settings, port: int) -> None:
    import logging

    from werkzeug.serving import make_server

    from .server import create_app

    logging.getLogger("werkzeug").setLevel(logging.WARNING)  # no line per request

    server = make_server("127.0.0.1", port, create_app(settings), threaded=True)
    server.serve_forever()


def wait_until_up(port: int, seconds: float = 15) -> None:
    deadline = time.time() + seconds
    while time.time() < deadline:
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.5):
                return
        except OSError:
            time.sleep(0.1)
    raise RuntimeError("The GUI server did not start")


def open_in_browser(settings: config.Settings, url: str) -> None:
    """Brave in 'app' mode (a window without browser bars), else the default browser."""
    try:
        from ..upload import find_browser

        browser = find_browser(settings.upload.browser)
        subprocess.Popen([str(browser), f"--app={url}", "--window-size=1440,920"])
    except FileNotFoundError:
        webbrowser.open(url)


class WindowApi:
    """Called from the page (window.pywebview.api): the app window has no
    fullscreen of its own for page elements, so when a video goes fullscreen the
    page asks the window to follow."""

    # Underscored, so pywebview doesn't expose them to the page (only methods).
    def __init__(self):
        self._window = None
        self._fullscreen = False

    def attach(self, window) -> None:
        self._window = window

    def set_fullscreen(self, on: bool) -> bool:
        on = bool(on)
        if self._window is not None and on != self._fullscreen:
            self._window.toggle_fullscreen()
            self._fullscreen = on
        return self._fullscreen


def run(settings: config.Settings, use_browser: bool = False, port: int = 0,
        serve_only: bool = False) -> int:
    port = port or free_port()
    url = f"http://127.0.0.1:{port}/"
    if serve_only:  # no window: open the address yourself
        print(f"Serving the GUI at {url}  (Ctrl+C to stop)", flush=True)
        serve(settings, port)
        return 0
    threading.Thread(target=serve, args=(settings, port), daemon=True).start()
    wait_until_up(port)

    if not use_browser:
        try:
            import webview

            icon = Path(__file__).parent / "static" / "icon.ico"
            api = WindowApi()
            api.attach(webview.create_window("Qur'an TikTok Generator", url, width=1440, height=920,
                                             min_size=(1060, 700), background_color="#0b1411",
                                             js_api=api))
            webview.start(icon=str(icon) if icon.is_file() else None)
            return 0
        except Exception as error:  # noqa: BLE001 - fall back to a browser window
            print(f"Could not open the app window ({error}); opening it in the browser instead.")

    open_in_browser(settings, url)
    print(f"The GUI is running at {url}  (keep this window open; Ctrl+C to stop)")
    try:
        while True:
            time.sleep(3600)
    except KeyboardInterrupt:
        return 0
