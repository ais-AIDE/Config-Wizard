"""
Validation layer — checks that the target environment can support
the features found in the source AP configuration.

Checks:
  1. AP model compatibility (warn if source and target differ)
  2. Feature support in the target org/site
  3. RADIUS server reachability (TCP connect, optional)
  4. Mist Edge availability in the target site
"""
import logging
import socket
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from parser.ap_config_parser import APInfo

logger = logging.getLogger(__name__)


@dataclass
class ValidationResult:
    passed: bool = True
    errors: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)
    suggestions: List[str] = field(default_factory=list)

    def fail(self, msg: str) -> None:
        self.passed = False
        self.errors.append(msg)

    def warn(self, msg: str) -> None:
        self.warnings.append(msg)

    def suggest(self, msg: str) -> None:
        self.suggestions.append(msg)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "passed":      self.passed,
            "errors":      list(self.errors),
            "warnings":    list(self.warnings),
            "suggestions": list(self.suggestions),
        }


class ConfigValidator:
    """
    Validates the parsed source config against target-environment data.

    Parameters
    ----------
    source_ap : APInfo
        Parsed source configuration.
    target_site_info : dict
        Site info from GET /sites/{site_id} (can be empty dict).
    target_org_info : dict
        Org info from GET /orgs/{org_id} (can be empty dict).
    target_devices : list[dict]
        Device list from GET /sites/{site_id}/devices (can be empty list).
    check_radius_reachability : bool
        If True, attempt TCP connects to RADIUS servers to verify reachability.
    """

    def __init__(
        self,
        source_ap: APInfo,
        target_site_info: Optional[Dict[str, Any]] = None,
        target_org_info: Optional[Dict[str, Any]] = None,
        target_devices: Optional[List[Dict[str, Any]]] = None,
        check_radius_reachability: bool = False,
    ) -> None:
        self.source = source_ap
        self.site_info = target_site_info or {}
        self.org_info  = target_org_info or {}
        self.devices   = target_devices or []
        self.check_radius = check_radius_reachability

    # ── public ────────────────────────────────────────────────────────────────

    def validate(self) -> ValidationResult:
        """Run all validation checks and return a consolidated result."""
        result = ValidationResult()

        self._check_ap_model(result)
        self._check_wlan_count(result)
        self._check_radius_servers(result)
        self._check_radsec(result)
        self._check_dynamic_vlan(result)
        self._check_mist_edge(result)
        self._check_wlan_ssid_uniqueness(result)

        if result.passed:
            logger.info("Validation PASSED (%d warning(s))", len(result.warnings))
        else:
            logger.warning("Validation FAILED: %s", "; ".join(result.errors))

        return result

    # ── individual checks ─────────────────────────────────────────────────────

    def _check_ap_model(self, r: ValidationResult) -> None:
        """Warn if the target site has different AP models than the source."""
        source_model = self.source.ap_model
        if not source_model:
            r.warn("Source AP model unknown — cannot verify target model compatibility.")
            return

        target_models = {
            d.get("model", "")
            for d in self.devices
            if d.get("type") in ("ap", None)
        }
        if not target_models:
            r.warn(
                f"No devices found in target site — cannot verify model compatibility "
                f"(source model: {source_model!r})."
            )
            return

        if source_model not in target_models:
            r.warn(
                f"Source AP model {source_model!r} not found in target site. "
                f"Target has: {sorted(target_models)}. Some features may differ."
            )
        else:
            logger.info("AP model %r found in target site.", source_model)

    def _check_wlan_count(self, r: ValidationResult) -> None:
        """Warn if the number of WLANs exceeds practical limits."""
        n = len(self.source.enabled_wlans)
        if n == 0:
            r.fail("Source AP has no enabled WLANs — nothing to replicate.")
        elif n > 14:
            r.warn(
                f"Source has {n} enabled WLANs. "
                "Mist APs support a maximum of 14 WLANs per radio — "
                "deployment may fail for the last entries."
            )
            r.suggest("Disable unused WLANs on the source AP before replication.")

    def _check_radius_servers(self, r: ValidationResult) -> None:
        """Validate RADIUS server entries and optionally test connectivity."""
        for wlan in self.source.enabled_wlans:
            for srv in wlan.auth_servers + wlan.acct_servers:
                if not srv.host:
                    r.fail(
                        f"WLAN {wlan.ssid!r}: RADIUS server entry has no host/IP address."
                    )
                    continue
                if self.check_radius:
                    self._tcp_probe(srv.host, srv.port, r,
                                    label=f"WLAN {wlan.ssid!r} RADIUS {srv.host}:{srv.port}")

    def _check_radsec(self, r: ValidationResult) -> None:
        """Note RadSec requirements."""
        for wlan in self.source.enabled_wlans:
            if wlan.radsec.is_configured:
                r.warn(
                    f"WLAN {wlan.ssid!r} uses RadSec. "
                    "CA cert, client cert and client key must be provided interactively."
                )
                r.suggest(
                    "Ensure your RadSec server certificates are valid and accessible "
                    "before deploying."
                )

    def _check_dynamic_vlan(self, r: ValidationResult) -> None:
        """Note dynamic-VLAN requirements."""
        for wlan in self.source.enabled_wlans:
            vi = wlan.vlan_info
            if vi.dynamic_enabled and not vi.dynamic_vlan_ids and not vi.default_vlan_id:
                r.warn(
                    f"WLAN {wlan.ssid!r} has dynamic VLAN enabled "
                    "but no VLAN IDs were parsed from the source. "
                    "You will be prompted to enter VLAN IDs."
                )

    def _check_mist_edge(self, r: ValidationResult) -> None:
        """Verify Mist Edge status if source uses it."""
        if not self.source.mist_edge_enabled:
            return

        site_flags = self.site_info.get("flags", {}) or {}
        me_enabled = bool(site_flags.get("mist_edge") or
                          self.site_info.get("mistEdge") or
                          self.org_info.get("mist_edge_enabled"))

        if not me_enabled:
            r.warn(
                "Source AP uses Mist Edge, but target site/org does not appear to have "
                "Mist Edge enabled. You will be asked whether to enable it."
            )
            r.suggest(
                "Enable Mist Edge in the target site or set custom tunnel endpoints."
            )

    def _check_wlan_ssid_uniqueness(self, r: ValidationResult) -> None:
        """Fail if two source WLANs share the same SSID (data issue)."""
        seen: Dict[str, int] = {}
        for wlan in self.source.enabled_wlans:
            seen[wlan.ssid] = seen.get(wlan.ssid, 0) + 1
        duplicates = [s for s, c in seen.items() if c > 1]
        if duplicates:
            r.fail(
                f"Duplicate SSIDs found in source config: {duplicates}. "
                "Idempotency checks may be unreliable."
            )

    # ── connectivity probe ────────────────────────────────────────────────────

    @staticmethod
    def _tcp_probe(host: str, port: int, r: ValidationResult, label: str) -> None:
        try:
            with socket.create_connection((host, port), timeout=3):
                logger.info("Reachability OK: %s", label)
        except OSError as exc:
            r.warn(f"Cannot reach {label}: {exc}")
