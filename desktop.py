"""
Config Wizard — native desktop launcher.

Starts the Streamlit app on 127.0.0.1:8501 and shows it inside a
native macOS WebKit window via pywebview, so users don't have to
think about browsers, ports, or terminals.
"""
from __future__ import annotations

import atexit
import os
import socket
import subprocess
import sys
import time
import webbrowser
from pathlib import Path

import requests

APP_TITLE = "Config Wizard"
HOST = "127.0.0.1"
PORT = 8501
APP_URL = f"http://{HOST}:{PORT}"
READY_URL = f"{APP_URL}/_stcore/health"

HERE = Path(__file__).resolve().parent
STREAMLIT_SCRIPT = HERE / "config_wizard.py"


def _port_open() -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(0.5)
        return sock.connect_ex((HOST, PORT)) == 0


def _wait_for_server(timeout: int = 45) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            if requests.get(READY_URL, timeout=1).ok:
                return True
        except requests.RequestException:
            pass
        time.sleep(1)
    return False


def _start_streamlit() -> subprocess.Popen | None:
    if _port_open() and _wait_for_server(timeout=3):
        return None
    log_dir = HERE / "logs"
    log_dir.mkdir(exist_ok=True)
    stdout = open(log_dir / "streamlit.stdout.log", "a", encoding="utf-8")
    stderr = open(log_dir / "streamlit.stderr.log", "a", encoding="utf-8")
    proc = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "streamlit",
            "run",
            str(STREAMLIT_SCRIPT),
            "--server.address",
            HOST,
            "--server.port",
            str(PORT),
            "--server.headless",
            "true",
            "--browser.gatherUsageStats",
            "false",
            "--theme.base",
            "dark",
            "--theme.primaryColor",
            "#0a84ff",
            "--theme.backgroundColor",
            "#1c1c1e",
            "--theme.secondaryBackgroundColor",
            "#2c2c2e",
            "--theme.textColor",
            "#f5f5f7",
        ],
        cwd=str(HERE),
        stdout=stdout,
        stderr=stderr,
        text=True,
        start_new_session=True,
    )
    atexit.register(stdout.close)
    atexit.register(stderr.close)
    atexit.register(lambda: proc.terminate() if proc.poll() is None else None)
    return proc


def main() -> int:
    _start_streamlit()
    if not _wait_for_server():
        print("Streamlit failed to start. See logs/ for details.", file=sys.stderr)
        return 1

    try:
        import webview  # pywebview
    except ImportError:
        print("pywebview not installed; opening in default browser instead.")
        webbrowser.open(APP_URL)
        # Block so the spawned streamlit isn't killed immediately.
        try:
            while True:
                time.sleep(3600)
        except KeyboardInterrupt:
            return 0

    webview.create_window(APP_TITLE, APP_URL, width=1000, height=780, resizable=True)
    webview.start()
    return 0


if __name__ == "__main__":
    sys.exit(main())
