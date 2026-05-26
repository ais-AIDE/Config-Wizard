"""Shared utility helpers."""
from __future__ import annotations

import os
import re
import sys
from typing import Optional


def redact(value: str) -> str:
    """Return '***' if value is non-empty, else ''."""
    return "***" if value else ""


def normalise_mac(mac: str) -> str:
    """Normalise a MAC address to lowercase colon-delimited form."""
    digits = re.sub(r"[^0-9a-fA-F]", "", mac)
    if len(digits) != 12:
        return mac
    return ":".join(digits[i:i+2].lower() for i in range(0, 12, 2))


def env_or_exit(var: str, hint: str = "") -> str:
    """Return the value of *var* from the environment or exit with an error."""
    val = os.environ.get(var, "")
    if not val:
        msg = f"Required environment variable {var!r} is not set."
        if hint:
            msg += f"  Hint: {hint}"
        print(f"[ERROR] {msg}", file=sys.stderr)
        sys.exit(1)
    return val


def truncate(text: str, max_len: int = 80) -> str:
    """Truncate text to *max_len* characters, appending '…' if needed."""
    if len(text) <= max_len:
        return text
    return text[:max_len - 1] + "…"
