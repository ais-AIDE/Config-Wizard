#!/usr/bin/env python3
from __future__ import annotations

import atexit
import os
import signal
import socket
import subprocess
import sys
import time
import webbrowser
from pathlib import Path
from typing import Optional

import requests


APP_TITLE = "Mist AP Replicator"
READY_URL = "http://127.0.0.1:8501/_stcore/health"
APP_URL = "http://127.0.0.1:8501"
STREAMLIT_STDOUT_LOG = "streamlit.stdout.log"
STREAMLIT_STDERR_LOG = "streamlit.stderr.log"


def _is_port_open(host: str, port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(0.5)
        return sock.connect_ex((host, port)) == 0


def _wait_for_server(timeout: int = 45) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            response = requests.get(READY_URL, timeout=1)
            if response.ok:
                return True
        except requests.RequestException:
            pass
        time.sleep(1)
    return False


def _tail_log(path: Path, max_lines: int = 25) -> str:
    if not path.exists():
        return ""
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return ""
    tail = [line.strip() for line in lines[-max_lines:] if line.strip()]
    return "\n".join(tail)


def _notify_user(title: str, message: str) -> None:
    if sys.platform != "darwin":
        return
    script = (
        'display alert "{}" message "{}" as critical buttons {{"OK"}} default button "OK"'
    ).format(title.replace('"', '\\"'), message.replace('"', '\\"'))
    try:
        subprocess.run(["osascript", "-e", script], check=False, capture_output=True, text=True)
    except OSError:
        pass


def _streamlit_failure_message(log_dir: Path) -> str:
    stderr_tail = _tail_log(log_dir / STREAMLIT_STDERR_LOG)
    stdout_tail = _tail_log(log_dir / STREAMLIT_STDOUT_LOG)
    details = stderr_tail or stdout_tail or "No log output was captured."
    return (
        "Streamlit did not become ready in time. "
        f"Review logs in {log_dir}.\n\nRecent output:\n{details}"
    )


def _open_browser_fallback() -> None:
    webbrowser.open(APP_URL)


def _require_env_path(name: str) -> Path:
    value = os.environ.get(name, "").strip()
    if not value:
        raise RuntimeError(f"Required environment variable {name} is not set.")
    return Path(value)


def _start_streamlit(install_root: Path, log_dir: Path) -> Optional[subprocess.Popen[str]]:
    if _is_port_open("127.0.0.1", 8501) and _wait_for_server(timeout=3):
        return None

    python_bin = install_root / ".venv" / "bin" / "python"
    if not python_bin.exists():
        raise RuntimeError(f"Expected embedded Python runtime at {python_bin}")

    stdout_log = open(log_dir / STREAMLIT_STDOUT_LOG, "a", encoding="utf-8")
    stderr_log = open(log_dir / STREAMLIT_STDERR_LOG, "a", encoding="utf-8")
    process = subprocess.Popen(
        [
            str(python_bin),
            "-m",
            "streamlit",
            "run",
            str(install_root / "streamlit_app.py"),
            "--server.address",
            "127.0.0.1",
            "--server.port",
            "8501",
        ],
        cwd=str(install_root),
        stdout=stdout_log,
        stderr=stderr_log,
        text=True,
        start_new_session=True,
    )
    atexit.register(stdout_log.close)
    atexit.register(stderr_log.close)
    return process


def _stop_process(process: Optional[subprocess.Popen[str]]) -> None:
    if not process or process.poll() is not None:
        return
    try:
        os.killpg(process.pid, signal.SIGTERM)
    except OSError:
        pass


def main() -> None:
    install_root = _require_env_path("MIST_AP_INSTALL_ROOT")
    log_dir = _require_env_path("MIST_AP_LOG_DIR")
    log_dir.mkdir(parents=True, exist_ok=True)

    process = _start_streamlit(install_root, log_dir)
    if not _wait_for_server():
        _stop_process(process)
        message = _streamlit_failure_message(log_dir)
        _notify_user(APP_TITLE, message)
        raise RuntimeError(message)

    atexit.register(_stop_process, process)

    try:
        import webview

        window = webview.create_window(
            APP_TITLE,
            APP_URL,
            width=1440,
            height=940,
            min_size=(1100, 760),
            text_select=True,
        )
        window.events.closed += lambda: _stop_process(process)
        webview.start(gui="cocoa", private_mode=False)
    except Exception as exc:
        _open_browser_fallback()
        _notify_user(
            APP_TITLE,
            "The native app window could not be opened. The UI was opened in your default browser instead.\n\n"
            f"Reason: {exc}",
        )


if __name__ == "__main__":
    main()