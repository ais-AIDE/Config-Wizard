"""
Structured audit logger.

Writes a JSON audit log file recording every action taken (or skipped in
dry-run).  The log is machine-readable and suitable for compliance review.

Log format (one JSON object per line, newline-delimited JSON / NDJSON):

    {"ts": "2026-04-16T10:30:00Z", "level": "INFO", "action": "create_wlan",
     "ssid": "CorpWLAN", "status": "success", "wlan_id": "abc-123", ...}

No secrets (PSK, RADIUS secrets, private keys) are ever written to the log.
"""
from __future__ import annotations

import json
import logging
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Optional

logger = logging.getLogger(__name__)


class AuditLogger:
    """
    Write a structured JSON audit log while also emitting human-readable
    log lines to the console.

    Parameters
    ----------
    log_dir : str or Path
        Directory in which to place the audit log file.
    session_id : str
        Short identifier for this replication run (used in the file name
        and as a field in every log record).
    dry_run : bool
        When True every record is tagged with ``"dry_run": true``.
    """

    def __init__(
        self,
        log_dir: str = ".",
        session_id: Optional[str] = None,
        dry_run: bool = False,
    ) -> None:
        self.dry_run = dry_run
        self.session_id = session_id or datetime.now(timezone.utc).strftime(
            "%Y%m%d_%H%M%S"
        )
        log_path = Path(log_dir) / f"replicator_audit_{self.session_id}.jsonl"
        log_path.parent.mkdir(parents=True, exist_ok=True)
        self._fh = open(log_path, "a", encoding="utf-8")  # noqa: WPS515
        self._log_path = log_path
        logger.info("Audit log: %s", log_path)

    # ── public API ────────────────────────────────────────────────────────────

    def log_session_start(
        self,
        source_bundle: str,
        target_org_id: str,
        target_site_id: str,
        region: str,
    ) -> None:
        self._write({
            "action":          "session_start",
            "source_bundle":   source_bundle,
            "target_org_id":   target_org_id,
            "target_site_id":  target_site_id,
            "region":          region,
            "status":          "started",
        })

    def log_parse(self, ap_name: str, firmware: str, wlan_count: int) -> None:
        self._write({
            "action":     "parse_bundle",
            "ap_name":    ap_name,
            "firmware":   firmware,
            "wlan_count": wlan_count,
            "status":     "success",
        })

    def log_validation(self, passed: bool, errors: list, warnings: list) -> None:
        self._write({
            "action":   "validate",
            "passed":   passed,
            "errors":   errors,
            "warnings": warnings,
            "status":   "success" if passed else "failed",
        })

    def log_wlan_created(
        self,
        ssid: str,
        wlan_id: Optional[str] = None,
        auth_type: str = "",
        skipped: bool = False,
    ) -> None:
        self._write({
            "action":    "create_wlan",
            "ssid":      ssid,
            "wlan_id":   wlan_id or "",
            "auth_type": auth_type,
            "status":    "skipped" if skipped else "success",
        })

    def log_wlan_error(self, ssid: str, error: str) -> None:
        self._write({
            "action": "create_wlan",
            "ssid":   ssid,
            "error":  error,
            "status": "error",
        }, level="ERROR")

    def log_device_updated(
        self,
        device_id: str,
        fields: list,
    ) -> None:
        self._write({
            "action":    "update_device",
            "device_id": device_id,
            "fields":    fields,
            "status":    "success",
        })

    def log_comparison(self, comparison: Dict[str, Any]) -> None:
        self._write({
            "action":     "compare_configs",
            "matched":    comparison.get("matched", []),
            "missing":    comparison.get("missing", []),
            "extra":      comparison.get("extra", []),
            "status":     "success",
        })

    def log_session_end(self, total_wlans: int, errors: int) -> None:
        self._write({
            "action":       "session_end",
            "total_wlans":  total_wlans,
            "errors":       errors,
            "status":       "completed",
        })

    def close(self) -> None:
        """Flush and close the audit log file."""
        try:
            self._fh.flush()
            self._fh.close()
        except OSError:
            pass

    @property
    def log_path(self) -> Path:
        return self._log_path

    # ── internal ──────────────────────────────────────────────────────────────

    def _write(
        self, record: Dict[str, Any], level: str = "INFO"
    ) -> None:
        record.setdefault("ts", datetime.now(timezone.utc).isoformat())
        record["session_id"] = self.session_id
        record["level"] = level
        if self.dry_run:
            record["dry_run"] = True

        line = json.dumps(record, ensure_ascii=False)
        self._fh.write(line + "\n")
        self._fh.flush()

        log_fn = getattr(logger, level.lower(), logger.info)
        log_fn("[AUDIT] %s", line)


# ── Report generator ──────────────────────────────────────────────────────────

def generate_report(audit_log_path: str) -> str:
    """
    Read an audit log file and produce a human-readable Markdown report.
    """
    lines = []
    try:
        with open(audit_log_path, encoding="utf-8") as fh:
            records = [json.loads(l) for l in fh if l.strip()]
    except (OSError, json.JSONDecodeError) as exc:
        return f"Could not read audit log: {exc}"

    session_id = records[0].get("session_id", "unknown") if records else "unknown"
    lines.append(f"# Mist AP Replicator — Audit Report")
    lines.append(f"**Session:** `{session_id}`\n")

    start = next((r for r in records if r.get("action") == "session_start"), {})
    if start:
        lines.append(f"**Source bundle:** `{start.get('source_bundle', '')}`")
        lines.append(f"**Target org:** `{start.get('target_org_id', '')}`")
        lines.append(f"**Target site:** `{start.get('target_site_id', '')}`")
        lines.append(f"**Region:** `{start.get('region', '')}`\n")

    # WLANs
    wlan_records = [r for r in records if r.get("action") == "create_wlan"]
    if wlan_records:
        lines.append("## WLANs\n")
        lines.append("| SSID | Auth | Status | WLAN ID |")
        lines.append("|------|------|--------|---------|")
        for r in wlan_records:
            status_icon = {"success": "✅", "skipped": "⏭", "error": "❌"}.get(
                r.get("status", ""), "❓"
            )
            lines.append(
                f"| {r.get('ssid','')} | {r.get('auth_type','')} | "
                f"{status_icon} {r.get('status','')} | {r.get('wlan_id','')} |"
            )
        lines.append("")

    # Validation
    val = next((r for r in records if r.get("action") == "validate"), None)
    if val:
        lines.append("## Validation\n")
        lines.append(f"**Passed:** {val.get('passed')}")
        if val.get("errors"):
            lines.append("\n**Errors:**")
            for e in val["errors"]:
                lines.append(f"- {e}")
        if val.get("warnings"):
            lines.append("\n**Warnings:**")
            for w in val["warnings"]:
                lines.append(f"- {w}")
        lines.append("")

    # Comparison
    cmp = next((r for r in records if r.get("action") == "compare_configs"), None)
    if cmp:
        lines.append("## Config Comparison\n")
        lines.append(f"- **Matched:** {cmp.get('matched', [])}")
        lines.append(f"- **Missing (not deployed):** {cmp.get('missing', [])}")
        lines.append(f"- **Extra (in target only):** {cmp.get('extra', [])}")
        lines.append("")

    end = next((r for r in records if r.get("action") == "session_end"), {})
    if end:
        lines.append(f"## Summary\n")
        lines.append(f"- Total WLANs processed: **{end.get('total_wlans', 0)}**")
        lines.append(f"- Errors: **{end.get('errors', 0)}**")

    return "\n".join(lines)
