"""App launcher: starts the local server and shows the window."""

import os
import signal
import sys
import threading
import time
import webbrowser

from dscsigner import APP_NAME
from dscsigner.server import AppState, start_server


def main(argv):
    browser_mode = "--browser" in argv
    no_window = "--no-window" in argv  # used by automated tests
    initial = [a for a in argv if not a.startswith("--")]

    state = AppState()
    httpd = start_server(state)
    url = "http://127.0.0.1:%d/#t=%s" % (state.port, state.launch_code)
    if initial and os.path.isfile(initial[0]):
        from urllib.parse import quote

        url += "&open=" + quote(os.path.abspath(initial[0]), safe="")

    stop = threading.Event()

    def shutdown():
        stop.set()

    state.on_quit = shutdown

    try:
        if no_window:
            print(url, flush=True)
            _wait(stop)
            return
        if not browser_mode:
            try:
                import webview

                window = webview.create_window(
                    APP_NAME, url, width=1240, height=840, min_size=(980, 640)
                )
                state.window = window
                state.on_quit = window.destroy
                webview.start()  # blocks until the window is closed
                return
            except Exception as exc:
                state.window = None
                state.on_quit = shutdown
                print("Window unavailable (%s); opening in the browser." % exc)
        webbrowser.open(url)
        print("%s is running. Press Ctrl+C here to quit." % APP_NAME)
        _wait(stop)
    finally:
        httpd.shutdown()
        state.cleanup()


def _wait(stop):
    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    try:
        while not stop.is_set():
            time.sleep(0.2)
    except KeyboardInterrupt:
        pass
