"""
Interactive user-prompting layer.

Collects ALL sensitive and environment-specific values from the operator
before any API calls are made.  The operator is never shown customer secrets
from the source bundle; they supply new values for the target environment.

Uses the ``questionary`` library for richer CLI prompts, with a fallback
to plain ``input()`` when a TTY is unavailable.
"""
from __future__ import annotations

import getpass
import logging
import sys
from typing import Any, Dict, List, Optional

from parser.ap_config_parser import APInfo, WLANInfo

logger = logging.getLogger(__name__)


def _has_questionary() -> bool:
    try:
        import questionary  # noqa: F401
        return True
    except ImportError:
        return False


class UserPrompter:
    """
    Interactively collects deployment-specific values for each WLAN.

    Returns a ``user_inputs`` dict suitable for passing to
    :class:`mapper.config_mapper.ConfigMapper`.
    """

    def __init__(self, non_interactive: bool = False,
                 secrets: Optional[Dict[str, Any]] = None) -> None:
        """
        Parameters
        ----------
        non_interactive : bool
            When True, skip prompts and return empty values.
        secrets : dict, optional
            Flat global secrets dict loaded from --secrets-file.  When
            provided, PSK / RADIUS / VLAN values are taken from it and
            those prompts are skipped.  CoA is also taken from the file when
            a ``coa`` key is present.  RadSec is still prompted interactively.
        """
        self._ni  = non_interactive
        self._sec = secrets or {}
        self._use_questionary = _has_questionary() and not non_interactive

    # ── public ────────────────────────────────────────────────────────────────

    def collect(self, ap_info: APInfo, src_apps_by_ssid: Dict[str, Dict] = None) -> Dict[str, Any]:
        """
        Walk through all enabled WLANs and prompt for required secrets.

        Returns a dict understood by ConfigMapper::

            {
              "wlans": {
                "<ssid>": { ... per-wlan secrets and choices ... }
              }
            }
        """
        if self._ni:
            logger.info("Non-interactive mode: returning empty user inputs.")
            return {"wlans": {w.ssid: {} for w in ap_info.enabled_wlans}}

        self._banner(ap_info)
        wlan_inputs: Dict[str, Dict[str, Any]] = {}

        for wlan in ap_info.enabled_wlans:
            if wlan.ssid.startswith("OWE-"):
                continue  # internally generated, no prompts needed
            self._section(f"WLAN: {wlan.ssid!r}  [auth: {wlan.auth_type}]")
            src_apps = (src_apps_by_ssid or {}).get(wlan.ssid, {})
            wlan_inputs[wlan.ssid] = self._collect_wlan(wlan, src_apps=src_apps)

        return {"wlans": wlan_inputs}

    # ── per-WLAN collection ───────────────────────────────────────────────────

    def _collect_wlan(self, wlan: WLANInfo, src_apps: Dict[str, Any] = None) -> Dict[str, Any]:
        ui: Dict[str, Any] = {}
        sec = self._sec  # shorthand

        # PSK — use global value from secrets file if present.
        # RPSK (dynamic_psk_enabled) WLANs do not use a static shared PSK;
        # the PSK is distributed per-client by RADIUS.  Only apply psk from
        # secrets if the WLAN has a default key configured (DefaultKey.Enabled).
        if wlan.auth_type == "psk" and not wlan.dynamic_psk_enabled:
            if sec.get("psk"):
                print(f"  PSK for {wlan.ssid!r}: using value from secrets file.")
                ui["psk"] = sec["psk"]
            else:
                ui["psk"] = self._prompt_secret(
                    f"  PSK for SSID {wlan.ssid!r} (min 8 chars): ",
                    confirm=True, min_len=8,
                )
        elif wlan.dynamic_psk_enabled and wlan.dynamic_psk_default_key_enabled:
            if sec.get("psk"):
                print(f"  RPSK default key for {wlan.ssid!r}: using psk from secrets file.")
                ui["psk"] = sec["psk"]
            else:
                ui["psk"] = self._prompt_secret(
                    f"  RPSK default passphrase for SSID {wlan.ssid!r} (min 8 chars): ",
                    confirm=True, min_len=8,
                )
            if sec.get("rpsk_default_vlan_id"):
                ui["rpsk_default_vlan_id"] = int(sec["rpsk_default_vlan_id"])
                print(f"  RPSK default VLAN for {wlan.ssid!r}: using vlan_id {ui['rpsk_default_vlan_id']} from secrets file.")
            else:
                raw = input(f"  RPSK default VLAN ID for {wlan.ssid!r} (0 = none): ").strip()
                vid = int(raw) if raw.isdigit() else 0
                if vid:
                    ui["rpsk_default_vlan_id"] = vid
        elif wlan.dynamic_psk_enabled:
            print(f"  RPSK for {wlan.ssid!r}: no static PSK — passphrases distributed by RADIUS.")

        # WEP keys — use global wep_keys list from secrets file if present
        if wlan.auth_type == "wep":
            needed = max(wlan.wep_key_count, 1)  # at least 1 key
            if sec.get("wep_keys"):
                provided = list(sec["wep_keys"])
                print(f"  WEP keys for {wlan.ssid!r}: using {min(needed, len(provided))} key(s) from secrets file.")
                ui["wep_keys"] = provided
            else:
                keys = []
                for i in range(1, needed + 1):
                    k = self._prompt_secret(
                        f"  WEP key {i} for SSID {wlan.ssid!r}: ",
                        confirm=False, min_len=1,
                    )
                    keys.append(k)
                ui["wep_keys"] = keys

        # RADIUS auth servers — use global radius.auth_servers if present
        if wlan.auth_servers:
            rad = sec.get("radius", {})
            src_auth = rad.get("auth_servers")
            if src_auth:
                print(f"  RADIUS auth for {wlan.ssid!r}: using servers from secrets file.")
                servers = [
                    {"host": s["host"], "port": int(s["port"]), "secret": s["secret"]}
                    for s in src_auth
                ]
                ui["auth_servers"] = servers
                ui["nas_id"] = rad.get("nas_id") or wlan.nas_id
                ui["nas_ip"] = rad.get("nas_ip") or wlan.nas_ip
            else:
                servers = []
                for i, srv in enumerate(wlan.auth_servers):
                    label = f"#{i+1}" if len(wlan.auth_servers) > 1 else ""
                    host = self._prompt(
                        f"  RADIUS auth server{label} IP/hostname (source: {srv.host}): ",
                        default=srv.host,
                    ).strip()
                    secret = self._prompt_secret(
                        f"  RADIUS auth secret for {host}:{srv.port}: ", confirm=True
                    )
                    servers.append({"host": host, "port": srv.port, "secret": secret})
                ui["auth_servers"] = servers
                ui["nas_id"] = self._prompt(
                    f"  NAS Identifier (source: {wlan.nas_id!r}): ", default=wlan.nas_id
                ).strip()
                ui["nas_ip"] = self._prompt(
                    f"  NAS IP Address (source: {wlan.nas_ip!r}): ", default=wlan.nas_ip
                ).strip()

        # RADIUS acct servers — use global radius.acct_servers if present
        if wlan.acct_servers:
            rad = sec.get("radius", {})
            src_acct = rad.get("acct_servers")
            if src_acct:
                print(f"  RADIUS acct for {wlan.ssid!r}: using servers from secrets file.")
                ui["acct_servers"] = [
                    {"host": s["host"], "port": int(s["port"]), "secret": s["secret"]}
                    for s in src_acct
                ]
            else:
                servers = []
                for i, srv in enumerate(wlan.acct_servers):
                    label = f"#{i+1}" if len(wlan.acct_servers) > 1 else ""
                    host = self._prompt(
                        f"  RADIUS acct server{label} IP/hostname (source: {srv.host}): ",
                        default=srv.host,
                    ).strip()
                    secret = self._prompt_secret(
                        f"  RADIUS acct secret for {host}:{srv.port}: ", confirm=True
                    )
                    servers.append({"host": host, "port": srv.port, "secret": secret})
                ui["acct_servers"] = servers

        # NAS ID/IP for EAP-only WLANs (no auth_servers block above)
        if not wlan.auth_servers and wlan.auth_type == "eap":
            rad = sec.get("radius", {})
            if rad.get("nas_id") or rad.get("nas_ip"):
                ui["nas_id"] = rad.get("nas_id") or wlan.nas_id
                ui["nas_ip"] = rad.get("nas_ip") or wlan.nas_ip
            else:
                ui["nas_id"] = self._prompt(
                    f"  NAS Identifier (source: {wlan.nas_id!r}): ", default=wlan.nas_id
                ).strip()
                ui["nas_ip"] = self._prompt(
                    f"  NAS IP Address (source: {wlan.nas_ip!r}): ", default=wlan.nas_ip
                ).strip()

        # RadSec — only prompt if source WLAN actually has RadSec configured
        if wlan.radsec.is_configured:
            ui.update(self._collect_radsec(wlan))

        # VLAN — use global vlan section from secrets file if present
        vlan_sec = sec.get("vlan", {})
        if vlan_sec:
            vi = wlan.vlan_info
            # Only apply VLAN from secrets when source has meaningful (non-native) VLAN.
            # Vlans:[1] is the native/default VLAN — equivalent to untagged in Mist.
            src_has_vlan = vi.dynamic_enabled or (
                vi.vlans and any(str(v) != "1" for v in vi.vlans)
            )
            if not src_has_vlan:
                print(f"  VLAN for {wlan.ssid!r}: source has native VLAN only — keeping untagged.")
                ui["vlan_mode"] = "untagged"
            else:
                print(f"  VLAN for {wlan.ssid!r}: using values from secrets file.")
                if vi.dynamic_enabled:
                    dyn = vlan_sec.get("dynamic", {})
                    ui["vlan_mode"]       = "dynamic"
                    ui["vlan_pool"]       = [int(v) for v in dyn.get("pool", [])]
                    ui["vlan_names"]      = {str(k): str(v) for k, v in (dyn.get("names") or {}).items()}
                    ui["default_vlan_id"] = int(dyn.get("default_id", 1))
                elif vi.vlans and len(vi.vlans) > 1:
                    ui["vlan_mode"]       = "tagged"
                    ui["vlan_pool_ids"]   = [str(v) for v in vlan_sec.get("pool_ids", [])]
                elif vi.vlans:
                    ui["vlan_mode"] = "tagged"
                    ui["vlan_id"]   = int(vlan_sec.get("tagged_id", vi.vlans[0]))
        else:
            ui.update(self._collect_vlan(wlan))

        # CoA / DM servers — use secrets file if provided, otherwise prompt
        if wlan.coa_enabled and wlan.coa_servers:
            sec_coa = self._sec.get("coa")
            if sec_coa:
                print(f"\n  [CoA/DM] WLAN {wlan.ssid!r}: using CoA servers from secrets file.")
                coa_out = []
                for i, srv in enumerate(wlan.coa_servers):
                    src_ip   = str(srv.get("Server", "") or srv.get("Hostname", "") or "").strip()
                    src_port = int(srv.get("LocalPort", 3799) or 3799)
                    # If secrets has a list, index into it; otherwise use the same entry for all
                    if isinstance(sec_coa, list):
                        entry = sec_coa[i] if i < len(sec_coa) else sec_coa[-1]
                    else:
                        entry = sec_coa
                    ip     = str(entry.get("ip",     src_ip))
                    port   = int(entry.get("port",   src_port))
                    secret = str(entry.get("secret", ""))
                    coa_out.append({"ip": ip, "port": port, "secret": secret,
                                     "enabled": True, "disable_event_timestamp_check": False})
                ui["coa_servers"] = coa_out
            else:
                print(f"\n  [CoA/DM] WLAN {wlan.ssid!r} has {len(wlan.coa_servers)} CoA server(s).")
                coa_out = []
                for i, srv in enumerate(wlan.coa_servers):
                    src_ip   = str(srv.get("Server", "") or srv.get("Hostname", "") or "").strip()
                    src_port = int(srv.get("LocalPort", 3799) or 3799)
                    label    = f" #{i+1}" if len(wlan.coa_servers) > 1 else ""
                    ip = self._prompt(
                        f"  CoA server{label} IP (source: {src_ip}): ",
                        default=src_ip,
                    ).strip()
                    port_raw = self._prompt(
                        f"  CoA server{label} port (source: {src_port}): ",
                        default=str(src_port),
                    ).strip()
                    port = int(port_raw) if port_raw.isdigit() else src_port
                    secret = self._prompt_secret(
                        f"  CoA server{label} secret: ", confirm=True
                    )
                    coa_out.append({"ip": ip, "port": port, "secret": secret,
                                     "enabled": True, "disable_event_timestamp_check": False})
                ui["coa_servers"] = coa_out

        # DNS Destination NAT — role-to-DNS-IP rewrite (target IPs differ from source)
        if wlan.role_based_dns:
            print(f"\n  [DNS D-NAT] WLAN {wlan.ssid!r} has role-based DNS rewrite "
                  f"({len(wlan.role_based_dns)} group(s)).")
            rewrite_groups: Dict[str, str] = {}
            for src_group, src_dns_ip in wlan.role_based_dns.items():
                group = self._prompt(
                    f"  User group name (source: {src_group!r}): ",
                    default=src_group,
                ).strip()
                dns_ip = self._prompt(
                    f"  D-NAT DNS IP for group {group!r} (source: {src_dns_ip!r}): ",
                    default=src_dns_ip,
                ).strip()
                if group and dns_ip:
                    rewrite_groups[group] = dns_ip
            if rewrite_groups:
                ui["dns_rewrite_groups"] = rewrite_groups

        # App QoS — per-application DSCP / subnet settings
        if wlan.app_qos_enabled and src_apps:
            print(f"\n  [App QoS] WLAN {wlan.ssid!r} has App QoS enabled "
                  f"({len(src_apps)} app(s)).")
            apps_out: Dict[str, Dict[str, str]] = {}
            for app_key, app_cfg in src_apps.items():
                print(f"  Application: {app_key}")
                src_dscp = str(app_cfg.get("dscp", ""))
                src_src  = app_cfg.get("src_subnet", "")
                src_dst  = app_cfg.get("dst_subnet", "")
                dscp = self._prompt(
                    f"    DSCP (source: {src_dscp!r}): ",
                    default=src_dscp,
                ).strip()
                src_sub = self._prompt(
                    f"    Source subnet (source: {src_src!r}): ",
                    default=src_src,
                ).strip()
                dst_sub = self._prompt(
                    f"    Destination subnet (source: {src_dst!r}): ",
                    default=src_dst,
                ).strip()
                entry: Dict[str, str] = {}
                if dscp:
                    entry["dscp"] = dscp
                if src_sub:
                    entry["src_subnet"] = src_sub
                if dst_sub:
                    entry["dst_subnet"] = dst_sub
                if entry:
                    apps_out[app_key] = entry
            if apps_out:
                ui["app_qos_apps"] = apps_out

        # ── Feature flags — replicated directly from source (no prompt) ────────
        ui["private_wlan"] = wlan.private_wlan
        ui["use_eapol_v1"] = wlan.use_eapol_v1
        if wlan.auth_type == "eap":
            ui["eap_reauth"] = wlan.eap_reauth
        ui["block_blacklist_clients"] = wlan.block_blacklist_clients
        ui["high_density"] = wlan.high_density_detected
        ui["passpoint_enabled"] = wlan.passpoint_enabled
        ui["portal_enabled"] = wlan.portal_enabled
        ui["limit_probe_response"] = wlan.limit_probe_response

        # AirWatch — use secrets file if present; otherwise prompt for credentials
        if wlan.airwatch_enabled:
            sec_aw = sec.get("airwatch", {}) or {}
            if sec_aw:
                print(f"\n  [AirWatch] WLAN {wlan.ssid!r}: using AirWatch credentials from secrets file.")
                ui["airwatch"] = sec_aw
            else:
                print(f"\n  [AirWatch] WLAN {wlan.ssid!r} has AirWatch MDM enabled.")
                print(f"  Console URL: {wlan.airwatch_console_url!r} (from ap.config)")
                api_key  = self._prompt("  AirWatch API key: ").strip()
                username = self._prompt("  AirWatch username: ").strip()
                password = self._prompt_secret("  AirWatch password: ", confirm=False)
                ui["airwatch"] = {"api_key": api_key, "username": username, "password": password}

        # Mist Edge (only asked once, globally — here we just store intent per-wlan)
        # (Mist Edge is org/site level; the main CLI handles it separately)

        return ui

    def _collect_radsec(self, wlan: WLANInfo) -> Dict[str, Any]:
        rs_sec = self._sec.get("radsec", {})

        # If radsec section is in the secrets file, use server_name/servers from it.
        # Certs are still prompted interactively (env-specific, not stored in secrets).
        if rs_sec and rs_sec.get("enabled") is not False:
            servers = [
                {"host": s["host"], "port": int(s.get("port", 2083))}
                for s in (rs_sec.get("servers") or [])
                if s.get("host")
            ]
            result: Dict[str, Any] = {
                "radsec_enabled":     True,
                "radsec_server_name": rs_sec.get("server_name", wlan.radsec_server_name),
            }
            if servers:
                result["radsec_servers"] = servers
            print(f"  RadSec for {wlan.ssid!r}: server(s) loaded from secrets file.")
            return result

        # Interactive fallback — ask whether to enable and get server details
        print(f"\n  [RadSec] WLAN {wlan.ssid!r} has RADIUS over TLS enabled.")
        enable = self._confirm("  Enable RadSec in the target environment?",
                               default=wlan.radsec.is_configured)
        if not enable:
            return {"radsec_enabled": False}
        result = {"radsec_enabled": True}

        ca_cert = self._prompt_multiline(
            "  Paste CA certificate (PEM, end with a blank line): "
        )
        if ca_cert:
            result["radsec_ca_cert"] = ca_cert

        use_client_cert = self._confirm(
            "  Does the RadSec server require a client certificate?", default=False
        )
        if use_client_cert:
            result["radsec_client_cert"] = self._prompt_multiline(
                "  Paste client certificate (PEM, end with a blank line): "
            )
            result["radsec_client_key"] = self._prompt_multiline(
                "  Paste client private key (PEM, end with a blank line): "
            )
        return result

    def _collect_vlan(self, wlan: WLANInfo) -> Dict[str, Any]:
        vi = wlan.vlan_info
        has_vlan = bool(vi.vlans or vi.dynamic_enabled)

        if not has_vlan:
            use_vlan = self._confirm(
                f"  Enable VLAN on SSID {wlan.ssid!r}?", default=False
            )
            if not use_vlan:
                return {"vlan_mode": "untagged"}

        # Determine VLAN mode
        if vi.dynamic_enabled:
            choices = ["dynamic", "tagged", "untagged"]
            default = "dynamic"
        else:
            choices = ["tagged", "untagged", "dynamic"]
            default = "tagged" if vi.vlans else "untagged"

        mode = self._select(
            f"  VLAN mode for SSID {wlan.ssid!r}:",
            choices=choices,
            default=default,
        )
        result: Dict[str, Any] = {"vlan_mode": mode}

        if mode == "tagged":
            if len(vi.vlans) > 1:
                # Source has a VLAN pool — ask for comma-separated IDs
                src_hint = ",".join(str(v) for v in vi.vlans)
                raw = self._prompt(
                    f"  VLAN pool — comma-separated VLAN IDs (source: {src_hint}): ",
                    default=src_hint,
                ).strip()
                ids = [t.strip() for t in raw.split(",") if t.strip().isdigit()]
                if ids:
                    result["vlan_pool_ids"] = ids
            else:
                # Source has a single tagged VLAN — ask for one ID
                src_vlan = str(vi.vlans[0]) if vi.vlans else ""
                hint = f" (source: {src_vlan})" if src_vlan else ""
                raw = self._prompt(
                    f"  VLAN ID{hint}: ",
                    default=src_vlan,
                ).strip()
                if raw.isdigit():
                    result["vlan_id"] = int(raw)

        elif mode == "dynamic":
            # ── Radius-assigned VLAN ID → interface name ──────────────────────
            src_dyn_ids = vi.dynamic_vlan_ids          # e.g. [1, 2]
            src_names   = wlan.dynamic_vlan_names       # e.g. {"1": "vlan1", "2": "vlan2"}
            dyn_hint = f" (source: {src_dyn_ids})" if src_dyn_ids else ""
            raw_pool = self._prompt(
                f"  Comma-separated RADIUS-assigned VLAN IDs{dyn_hint}: ",
                default=",".join(str(v) for v in src_dyn_ids) if src_dyn_ids else "",
            ).strip()
            pool = [int(t.strip()) for t in raw_pool.split(",") if t.strip().isdigit()]
            if pool:
                result["vlan_pool"] = pool
            # Ask for each VLAN's interface/name
            vlan_names_out: Dict[str, str] = {}
            for vid in pool:
                vid_str = str(vid)
                src_name = src_names.get(vid_str, f"vlan{vid}")
                name = self._prompt(
                    f"  VLAN {vid} \u2192 interface name (source: {src_name!r}): ",
                    default=src_name,
                ).strip()
                vlan_names_out[vid_str] = name or f"vlan{vid}"
            result["vlan_names"] = vlan_names_out

            # ── Default (unmatched) VLAN ────────────────────────────────────────
            default_vid_src = vi.default_vlan_id or (vi.default_vlan_id_pool[0] if vi.default_vlan_id_pool else 0)
            raw_def = self._prompt(
                f"  Default VLAN ID for unmatched clients (source: {default_vid_src}): ",
                default=str(default_vid_src),
            ).strip()
            if raw_def.isdigit():
                result["default_vlan_id"] = int(raw_def)

        return result

    # ── prompt primitives ─────────────────────────────────────────────────────

    def _prompt(self, text: str, default: str = "") -> str:
        if self._use_questionary:
            import questionary
            return questionary.text(text, default=default).ask() or default
        suffix = f"  [press Enter to use: {default}]" if default else ""
        val = input(f"{text}{suffix}: ").strip()
        return val if val else default

    def _prompt_secret(
        self,
        text: str,
        confirm: bool = False,
        min_len: int = 1,
    ) -> str:
        while True:
            if self._use_questionary:
                import questionary
                val = questionary.password(text).ask() or ""
            else:
                val = getpass.getpass(text)
            if len(val) < min_len:
                print(f"  [!] Value must be at least {min_len} characters. Try again.")
                continue
            if confirm:
                if self._use_questionary:
                    import questionary
                    val2 = questionary.password("  Confirm: ").ask() or ""
                else:
                    val2 = getpass.getpass("  Confirm: ")
                if val != val2:
                    print("  [!] Values do not match. Try again.")
                    continue
            return val

    def _confirm(self, text: str, default: bool = True) -> bool:
        if self._use_questionary:
            import questionary
            return questionary.confirm(text, default=default).ask()
        suffix = "[Y/n]" if default else "[y/N]"
        raw = input(f"{text} {suffix} ").strip().lower()
        if not raw:
            return default
        return raw.startswith("y")

    def _select(
        self,
        text: str,
        choices: List[str],
        default: Optional[str] = None,
    ) -> str:
        if self._use_questionary:
            import questionary
            return questionary.select(text, choices=choices, default=default).ask()
        print(text)
        for i, c in enumerate(choices, 1):
            marker = " *" if c == default else ""
            print(f"  {i}. {c}{marker}")
        while True:
            raw = input(f"  Enter 1–{len(choices)} [{default}]: ").strip()
            if not raw and default:
                return default
            if raw.isdigit() and 1 <= int(raw) <= len(choices):
                return choices[int(raw) - 1]
            print("  [!] Invalid choice.")

    @staticmethod
    def _prompt_multiline(text: str) -> str:
        """Read multi-line input (PEM data) until a blank line."""
        print(text)
        lines = []
        while True:
            line = input()
            if not line:
                break
            lines.append(line)
        return "\n".join(lines)

    # ── formatting helpers ────────────────────────────────────────────────────

    @staticmethod
    def _banner(ap: APInfo) -> None:
        print("\n" + "=" * 60)
        print("  Mist AP Config Replicator — Credential Collection")
        print("=" * 60)
        print(f"  Source AP  : {ap.ap_name or ap.ap_id or 'unknown'}")
        print(f"  Model      : {ap.ap_model or 'unknown'}")
        print(f"  Firmware   : {ap.firmware or 'unknown'}")
        print(f"  WLANs      : {len(ap.enabled_wlans)} enabled")
        print("=" * 60)
        print("  NOTE: Only YOU supply the secrets below — no customer")
        print("  credentials from the source bundle are ever used.")
        print("=" * 60 + "\n")

    @staticmethod
    def _section(title: str) -> None:
        print(f"\n{'─' * 50}")
        print(f"  {title}")
        print("─" * 50)

    # ── Mist Edge top-level prompt (called by main.py) ────────────────────────

    def prompt_mist_edge(self, source_has_mist_edge: bool,
                         override: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """
        Ask whether to enable Mist Edge in the target environment.
        If ``override`` is provided (from --secrets-file mist_edge section),
        use it directly without prompting.
        """
        if self._ni:
            return {"enable_mist_edge": False}

        if override is not None:
            enabled = bool(override.get("enabled", False))
            result: Dict[str, Any] = {"enable_mist_edge": enabled}
            if enabled and override.get("cluster"):
                result["mist_edge_cluster"] = override["cluster"]
            print(f"  Mist Edge: {'enabled' if enabled else 'disabled'} (from secrets file)")
            return result

        print("\n── Mist Edge ──────────────────────────────────────────")
        if source_has_mist_edge:
            print("  Source AP has Mist Edge enabled.")
        enable = self._confirm(
            "  Enable Mist Edge tunneling in the target environment?",
            default=source_has_mist_edge,
        )
        result: Dict[str, Any] = {"enable_mist_edge": enable}
        if enable:
            cluster = self._prompt(
                "  Mist Edge cluster hostname or IP (leave blank to configure later): "
            )
            if cluster:
                result["mist_edge_cluster"] = cluster
        return result
