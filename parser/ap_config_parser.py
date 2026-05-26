"""
AP configuration parser for Mist AP support bundles.

Parses the cloud-pushed EP config JSON (primary) and falls back to
per-SSID hostapd .conf files (secondary) to extract:

  - AP identity (model, firmware, MAC, org/site IDs)
  - Radio configurations
  - WLAN configs (SSID, auth mode, AKMs, bands, VLAN, RADIUS, RadSec)

Sensitive values (PSK, RADIUS secrets, RadSec keys) are intentionally
**not** carried forward — they are requested interactively by the
UserPrompter module before deployment.
"""
import json
import logging
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)

# ── Auth-type normalisation map (EP-config strings → canonical strings) ──────
_AUTH_TYPE_MAP = {
    "open":    "open",
    "psk":     "psk",
    "eap":     "eap",
    "wep":     "wep",
    "owe":     "owe",
    "unknown": "open",
}

# ── Band normalisation (EP-config Go constants → simple strings) ─────────────
_BAND_MAP = {
    "2.4ghz": "24",
    "24ghz":  "24",
    "band24":  "24",
    "5ghz":   "5",
    "50ghz":  "5",
    "band5":  "5",
    "6ghz":   "6",
    "band6":  "6",
}


# ─────────────────────────────────────────────────────────────────────────────
# Data-classes (public schema)
# ─────────────────────────────────────────────────────────────────────────────

@dataclass
class RadiusServerInfo:
    """Parsed RADIUS server – secret intentionally blank (prompted later)."""
    host: str = ""
    port: int = 1812

    def to_dict(self) -> Dict[str, Any]:
        return {"host": self.host, "port": self.port, "secret": ""}


@dataclass
class RadSecInfo:
    enabled: bool = False
    addrs: List[str] = field(default_factory=list)
    # CA certs / client cert / client key intentionally omitted (env-specific)

    @property
    def is_configured(self) -> bool:
        return self.enabled and bool(self.addrs)

    def to_dict(self) -> Dict[str, Any]:
        return {"enabled": self.enabled, "addrs": list(self.addrs)}


@dataclass
class VLANInfo:
    vlans: List[str] = field(default_factory=list)
    dynamic_enabled: bool = False
    dynamic_type: str = ""
    dynamic_vlan_ids: List[int] = field(default_factory=list)
    default_vlan_id: int = 0
    vlan_id_pools: List[List[int]] = field(default_factory=list)
    default_vlan_id_pool: List[int] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "vlans": list(self.vlans),
            "dynamic_enabled": self.dynamic_enabled,
            "dynamic_type": self.dynamic_type,
            "dynamic_vlan_ids": list(self.dynamic_vlan_ids),
            "default_vlan_id": self.default_vlan_id,
            "vlan_id_pools": [list(p) for p in self.vlan_id_pools],
            "default_vlan_id_pool": list(self.default_vlan_id_pool),
        }


@dataclass
class WLANInfo:
    ssid: str = ""
    wlan_id: str = ""
    auth_type: str = "open"
    bands: List[str] = field(default_factory=list)
    hidden: bool = False
    enabled: bool = True

    # L2 isolation (prohibit peer-to-peer between clients)
    isolation: bool = False
    # Subnet-level isolation (NetIsolation in ap.config → l2_isolation in Mist)
    l2_isolation: bool = False

    # Security AKMs (informational)
    akm_types: List[str] = field(default_factory=list)

    # RADIUS
    auth_servers: List[RadiusServerInfo] = field(default_factory=list)
    acct_servers: List[RadiusServerInfo] = field(default_factory=list)
    acct_interim_interval: int = 0

    # RadSec
    radsec: RadSecInfo = field(default_factory=RadSecInfo)

    # VLAN
    vlan_info: VLANInfo = field(default_factory=VLANInfo)

    # Roaming
    roam_mode: str = "none"

    # MAC-auth
    mac_auth_enabled: bool = False

    # Rate limiting (kbps, 0 = unlimited)
    rate_limit: Dict[str, int] = field(default_factory=lambda: {
        "wlan_up": 0, "wlan_down": 0, "client_up": 0, "client_down": 0
    })

    # NAS identity
    nas_id: str = ""
    nas_ip: str = ""

    # PMF (802.11w)
    pmf_enabled: bool = False
    pmf_required: bool = False

    # Broadcast / multicast filters
    arp_filter: bool = False
    limit_bcast: bool = False
    allow_mdns: bool = False
    allow_ssdp: bool = False
    allow_ipv6_ndp: bool = True

    # QoS — AccessClass: 4 = default (no override), 0=background, 1=best_effort, 2=video, 3=voice
    qos_access_class: int = 4

    # WME / UAPSD
    disable_wmm: bool = False
    disable_uapsd: bool = False

    # DTIM period
    dtim_period: int = 2

    # Client inactivity timeout
    max_idletime: int = 1800

    # Vendor IEs / hostname IE
    hostname_ie: bool = False

    # Client mobility
    no_static_ip: bool = False

    # Band steering
    band_steer: bool = False

    # VLAN pooling
    vlan_pooling: bool = False

    # OWE (Enhanced Open)
    owe_required: bool = False
    # True when this SSID is part of an OWE transition pair
    owe_transition: bool = False
    # The paired SSID name (OtherSSID in ap.config OWE block)
    owe_other_ssid: str = ""

    # RadSec server name (hostname part of first addr, or explicit ServerName)
    radsec_server_name: str = ""

    # RateSets: [{band, basic, legacy}] where band in {"24","5","6"}
    ratesets: List[Dict[str, Any]] = field(default_factory=list)

    # AppRateRules: [{hostnames: [...], rate_kbps: int}]
    app_rate_rules: List[Dict[str, Any]] = field(default_factory=list)

    # EHT / Wi-Fi 7 (802.11be) support detected from RateSets or DisabledIEs
    eht_supported: bool = False

    # Disable WLAN when AP cannot reach its gateway (from CR_tcode.TroubleCodes)
    disable_when_gw_unreachable: bool = False

    # Per-band geofence min RSSI (from BandConfigs[*].GeoFence) band->rssi_dbm
    geofence_rssi: Dict[str, int] = field(default_factory=dict)

    # Pairwise ciphers (Mist format): populated when WPA1 is enabled alongside WPA2
    # e.g. ['wpa1-ccmp', 'wpa1-tkip', 'wpa2-ccmp', 'wpa2-tkip']
    pairwise_ciphers: List[str] = field(default_factory=list)

    # WEP key index (1-based, from WEP.KeyIndex) and how many key slots were
    # populated in the source ap.config (count of entries in WEP.Keys list).
    wep_key_idx: int = 1
    wep_key_count: int = 0

    # ── Classification flags (used by report to highlight COMMON/UNCOMMON) ────
    # Parsed from ap.config fields that are not otherwise captured above.
    ft_over_ds: bool = False               # OverDS — FT over DS enabled
    qos_enabled: bool = False              # QOS.Enabled — QoS override active
    local_ap_key_cache: bool = False       # KeyCache.LocalAPkeyCache
    max_sta_allowed: int = 0               # MaxStaAllowed (0 = unlimited/default)
    ucast_disassoc_on_bss_down: bool = False  # UcastDisassocOnBssDown
    mist_vendor_ies_enabled: bool = False  # MistVendorIEs.Enabled
    radius_key_wrap: bool = False          # any auth_server has KeyWrap.Enabled

    # Bonjour Gateway config (from BonjourGw block if Enabled)
    bonjour_gw: Dict[str, Any] = field(default_factory=dict)

    # Role-Based DNS rewrite (from RoleBasedDNS block)
    role_based_dns: Dict[str, str] = field(default_factory=dict)  # {radius_group: dns_ip}

    # CoA
    coa_enabled: bool = False
    coa_cloud_enabled: bool = False
    coa_servers: List[Dict[str, Any]] = field(default_factory=list)

    # Feature flags parsed from ap.config
    use_eapol_v1: bool = False           # Auth.EAPOLVersion == 1
    eap_reauth: bool = False             # Auth.ReauthOnSessionTimeout
    multi_psk_enabled: bool = False      # Auth.MultiPSK.Enabled
    multi_psk_count: int = 0             # Auth.MultiPSK.PSKCount
    private_wlan: bool = False           # Auth.Dot1xPrivateWlan
    enable_beacon_protection: bool = False  # Auth.BeaconProtection
    enable_gcmp256: bool = False         # Auth.Pairwise.GCMP256
    block_blacklist_clients: bool = False  # BlackList.Enabled
    passpoint_enabled: bool = False      # Passpoint.Enabled
    portal_enabled: bool = False         # Wxlan.PortalEnabled
    limit_probe_response: bool = False   # BandConfigs Steer.NoProbeRespAll
    high_density_detected: bool = False  # all ratesets qualify as high-density

    # Dynamic PSK (Dynamic_ppsk in ap.config)
    dynamic_psk_enabled: bool = False
    dynamic_psk_source: str = "local"   # "cloud" | "radius" | "local"
    dynamic_psk_private_wlan: bool = False
    dynamic_psk_default_key_enabled: bool = False  # DefaultKey.Enabled
    dynamic_psk_default_vlan_id: int = 0

    # AirWatch MDM integration
    airwatch_enabled: bool = False
    airwatch_console_url: str = ""

    # Dynamic VLAN id→name mapping (Airespace_interface_names + Vlan_IDs)
    dynamic_vlan_names: Dict[str, str] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "ssid":                  self.ssid,
            "wlan_id":               self.wlan_id,
            "auth_type":             self.auth_type,
            "bands":                 list(self.bands),
            "hidden":                self.hidden,
            "enabled":               self.enabled,
            "akm_types":             list(self.akm_types),
            "auth_servers":          [s.to_dict() for s in self.auth_servers],
            "acct_servers":          [s.to_dict() for s in self.acct_servers],
            "acct_interim_interval": self.acct_interim_interval,
            "radsec":                self.radsec.to_dict(),
            "vlan":                  self.vlan_info.to_dict(),
            "roam_mode":             self.roam_mode,
            "mac_auth_enabled":      self.mac_auth_enabled,
            "rate_limit":            dict(self.rate_limit),
        }


@dataclass
class RadioInfo:
    band: str = ""        # "24", "5", "6"
    band_label: str = ""  # e.g. "2.4GHz"
    channel: int = 0      # 0 = auto
    rrm_channel: int = 0  # channel chosen by RRM when channel==0
    width: str = ""
    power: int = 0
    disabled: bool = False

    def to_dict(self) -> Dict[str, Any]:
        return {
            "band":        self.band,
            "band_label":  self.band_label,
            "channel":     self.channel,
            "rrm_channel": self.rrm_channel,
            "width":       self.width,
            "power":       self.power,
            "disabled":    self.disabled,
        }


@dataclass
class APInfo:
    """Complete parsed view of one AP's configuration."""
    ap_id:    str = ""
    ap_mac:   str = ""
    ap_name:  str = ""
    ap_model: str = ""
    firmware: str = ""
    org_id:   str = ""
    site_id:  str = ""
    country:  str = ""

    radios: List[RadioInfo] = field(default_factory=list)
    wlans:  List[WLANInfo]  = field(default_factory=list)

    mist_edge_enabled: bool = False
    mist_edge_cluster: str = ""

    source_file:    str       = ""
    parse_warnings: List[str] = field(default_factory=list)

    # ── helpers ───────────────────────────────────────────────────────────────

    @property
    def enabled_wlans(self) -> List[WLANInfo]:
        return [w for w in self.wlans if w.enabled]

    @property
    def has_radius(self) -> bool:
        return any(w.auth_servers or w.acct_servers for w in self.wlans)

    @property
    def has_radsec(self) -> bool:
        return any(w.radsec.is_configured for w in self.wlans)

    @property
    def has_dynamic_vlan(self) -> bool:
        return any(w.vlan_info.dynamic_enabled for w in self.wlans)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "ap_id":              self.ap_id,
            "ap_mac":             self.ap_mac,
            "ap_name":            self.ap_name,
            "ap_model":           self.ap_model,
            "firmware":           self.firmware,
            "org_id":             self.org_id,
            "site_id":            self.site_id,
            "country":            self.country,
            "radios":             [r.to_dict() for r in self.radios],
            "wlans":              [w.to_dict() for w in self.wlans],
            "mist_edge_enabled":  self.mist_edge_enabled,
            "mist_edge_cluster":  self.mist_edge_cluster,
            "source_file":        self.source_file,
            "parse_warnings":     list(self.parse_warnings),
        }


# ─────────────────────────────────────────────────────────────────────────────
# Parser
# ─────────────────────────────────────────────────────────────────────────────

class APConfigParser:
    """
    Parse Mist AP configuration from a JSON EP config file.

    Falls back to hostapd .conf files if the JSON is not available.
    """

    def parse(
        self,
        ep_config_path: Optional[Path],
        hostapd_paths: Optional[List[Path]] = None,
        bundle_root: Optional[Path] = None,
    ) -> APInfo:
        """
        Parse configuration and return an APInfo instance.

        Parameters
        ----------
        ep_config_path : Path or None
            Path to the JSON EP config file (preferred source).
        hostapd_paths : list[Path] or None
            Fallback list of hostapd .conf files.
        bundle_root : Path or None
            Root of the extracted bundle (used for sidecar file discovery).
        """
        ap = APInfo()

        if ep_config_path and ep_config_path.exists():
            ap.source_file = str(ep_config_path)
            self._parse_json(ep_config_path, ap)
        elif hostapd_paths:
            logger.info("No JSON EP config found; falling back to %d hostapd file(s)",
                        len(hostapd_paths))
            ap.source_file = str(hostapd_paths[0]) if hostapd_paths else ""
            for hf in hostapd_paths:
                self._parse_hostapd(hf, ap)
        else:
            ap.parse_warnings.append("No configuration source found in bundle.")
            logger.warning("No configuration source found.")

        # Try to enrich model / firmware from bundle sidecar files
        if bundle_root:
            self._enrich_from_sidecar(bundle_root, ap)

        logger.info(
            "Parsed AP %r: %d WLAN(s), %d radio(s), firmware=%r",
            ap.ap_name or ap.ap_id,
            len(ap.wlans),
            len(ap.radios),
            ap.firmware,
        )
        return ap

    # ── JSON / Go-struct-text parsing ─────────────────────────────────────────

    def _parse_json(self, path: Path, ap: APInfo) -> None:
        """
        Parse *path* into *ap*.  Accepts both standard JSON and the Go struct
        text format used by ``tmp/ap.config`` (not JSON — detected automatically).
        """
        raw: Dict[str, Any] = {}
        try:
            with open(path, encoding="utf-8", errors="replace") as fh:
                raw = json.load(fh)
        except json.JSONDecodeError:
            # Not valid JSON — try the Go struct text parser (ap.config format)
            logger.info("File is not JSON; trying Go struct text parser: %s", path)
            try:
                with open(path, encoding="utf-8", errors="replace") as fh:
                    raw = self._parse_go_struct_text(fh.read())
            except Exception as exc:  # noqa: BLE001
                ap.parse_warnings.append(f"Failed to parse Go struct config: {exc}")
                logger.error("Failed to parse Go struct config %s: %s", path, exc)
                return
        except OSError as exc:
            ap.parse_warnings.append(f"Failed to read config: {exc}")
            logger.error("Failed to read config %s: %s", path, exc)
            return

        if not isinstance(raw, dict):
            ap.parse_warnings.append("Config did not parse to a dict — skipping.")
            return

        # ── AP identity ───────────────────────────────────────────────────────
        ap.ap_id    = str(raw.get("ID", "") or raw.get("id", ""))
        ap.ap_mac   = str(raw.get("MAC", "") or raw.get("mac", ""))
        # ap.config uses Hostname as the human-readable name when Name is empty
        ap.ap_name  = str(raw.get("Name", "") or raw.get("Hostname", "")
                          or raw.get("name", "") or raw.get("hostname", ""))
        ap.firmware = str(raw.get("Firmware", "") or raw.get("firmware", ""))
        ap.org_id   = str(raw.get("OrgID", "") or raw.get("org_id", ""))
        ap.site_id  = str(raw.get("SiteID", "") or raw.get("site_id", ""))
        ap.country  = str(raw.get("Country", "") or raw.get("country", ""))

        # ap.config has no MAC field — derive it from ID (format: aa-bb-cc-dd-ee-ff)
        if not ap.ap_mac and ap.ap_id and ap.ap_id.count('-') == 5:
            ap.ap_mac = ap.ap_id.replace('-', ':')

        # ── Radios ────────────────────────────────────────────────────────────
        for r in raw.get("Radios", []):
            ap.radios.append(self._parse_radio_json(r))

        # ── WLANs ─────────────────────────────────────────────────────────────
        for w in raw.get("WLANs", []):
            wlan = self._parse_wlan_json(w, ap)
            if wlan:
                ap.wlans.append(wlan)

        # ── Mist Edge detection ───────────────────────────────────────────────
        # Look for L2TPTunnels or ManagementTunnels as a proxy for Mist Edge
        if raw.get("L2TPTunnels") or raw.get("ManagementTunnels", {}).get("L2TP"):
            ap.mist_edge_enabled = True
            tunnels = raw.get("L2TPTunnels") or raw.get("ManagementTunnels", {}).get("L2TP", [])
            if tunnels and isinstance(tunnels, list) and tunnels[0]:
                ap.mist_edge_cluster = str(tunnels[0].get("Hostname", "") or
                                           tunnels[0].get("ServerAddr", ""))

    def _parse_radio_json(self, raw: Dict[str, Any]) -> RadioInfo:
        band_raw = str(raw.get("Band", "") or raw.get("band", "")).lower()
        band = _BAND_MAP.get(band_raw.replace(" ", ""), band_raw)
        label_map = {"24": "2.4GHz", "5": "5GHz", "6": "6GHz"}
        rrm_raw = raw.get("RRM", {}) or {}
        return RadioInfo(
            band=band,
            band_label=label_map.get(band, band_raw),
            channel=int(raw.get("Channel", 0) or 0),
            rrm_channel=int(rrm_raw.get("Channel", 0) or 0),
            width=str(raw.get("Width", "") or ""),
            power=int(raw.get("Power", 0) or 0),
            disabled=bool(raw.get("Disabled", False)),
        )

    def _parse_wlan_json(self, raw: Dict[str, Any], ap: APInfo) -> Optional[WLANInfo]:
        ssid = str(raw.get("SSID", "") or raw.get("ssid", "")).strip()
        if not ssid:
            ap.parse_warnings.append("Skipped WLAN entry with empty SSID.")
            return None

        wlan = WLANInfo(
            ssid=ssid,
            wlan_id=str(raw.get("ID", "") or ""),
            enabled=bool(raw.get("Enabled", True)),
            hidden=bool(raw.get("Hidden", False)),
            isolation=bool(raw.get("Isolation", False)),
            l2_isolation=bool(raw.get("NetIsolation", False)),
            roam_mode=str(raw.get("RoamMode", "none") or "none"),
        )

        # Bands
        for b in raw.get("Bands", []):
            b_norm = _BAND_MAP.get(str(b).lower().replace(" ", ""), str(b))
            if b_norm not in wlan.bands:
                wlan.bands.append(b_norm)
        if not wlan.bands:
            wlan.bands = ["24", "5"]  # default

        # Auth
        auth_raw = raw.get("Auth", {}) or {}
        auth_type_raw = str(auth_raw.get("Type", "open") or "open").lower()
        wlan.auth_type = _AUTH_TYPE_MAP.get(auth_type_raw, "open")
        wlan.akm_types = self._extract_akm_types(auth_raw.get("AKM", {}) or {})

        # Feature flags from Auth block
        wlan.use_eapol_v1 = int(auth_raw.get("EAPOLVersion", 0) or 0) == 1
        wlan.eap_reauth = bool(auth_raw.get("ReauthOnSessionTimeout", False))
        _multi_psk_val = auth_raw.get("MultiPSK", {})
        if isinstance(_multi_psk_val, dict):
            multi_psk_raw = _multi_psk_val or {}
            wlan.multi_psk_enabled = bool(multi_psk_raw.get("Enabled", False))
            wlan.multi_psk_count = int(multi_psk_raw.get("PSKCount", 0) or 0)
            _mpsk_private = bool(multi_psk_raw.get("PrivateWlan", False))
        else:
            # Go struct text format: MultiPSK is an integer count (0 = disabled)
            multi_psk_raw = {}
            wlan.multi_psk_enabled = int(_multi_psk_val or 0) > 0
            wlan.multi_psk_count = int(_multi_psk_val or 0)
            _mpsk_private = False
        # For PSK WLANs, private_wlan comes from MultiPSK.PrivateWlan;
        # for EAP WLANs it comes from Dot1xPrivateWlan.
        wlan.private_wlan = (
            _mpsk_private
            or bool(auth_raw.get("Dot1xPrivateWlan", False))
        )
        wlan.enable_beacon_protection = bool(auth_raw.get("BeaconProtection", False))
        pairwise_raw = auth_raw.get("Pairwise", {}) or {}
        wlan.enable_gcmp256 = bool(pairwise_raw.get("GCMP256", False))
        wpa1_raw = pairwise_raw.get("WPA1", {}) or {}
        wpa1_ccmp = bool(wpa1_raw.get("CCMP", False))
        wpa1_tkip = bool(wpa1_raw.get("TKIP", False))
        wpa2_ccmp = bool(pairwise_raw.get("CCMP", False))
        wpa2_tkip = bool(pairwise_raw.get("TKIP", False))
        if wpa1_ccmp or wpa1_tkip:
            # WPA1 is active alongside WPA2 — build explicit pairwise list
            ciphers = []
            if wpa1_ccmp:
                ciphers.append("wpa1-ccmp")
            if wpa1_tkip:
                ciphers.append("wpa1-tkip")
            if wpa2_ccmp:
                ciphers.append("wpa2-ccmp")
            if wpa2_tkip:
                ciphers.append("wpa2-tkip")
            wlan.pairwise_ciphers = ciphers
        elif wpa2_tkip:
            # WPA2-only with TKIP pairwise cipher (no WPA1, no CCMP)
            ciphers = ["wpa2-ccmp"] if wpa2_ccmp else []
            ciphers.append("wpa2-tkip")
            wlan.pairwise_ciphers = ciphers

        # WEP key index and key count (count tells us how many slots were filled)
        if wlan.auth_type == "wep":
            wep_raw = auth_raw.get("WEP", {}) or {}
            raw_idx = int(wep_raw.get("KeyIndex", 1) or 1)
            # ap.config KeyIndex is 0-based; Mist key_idx is 1-based
            wlan.wep_key_idx = raw_idx + 1 if raw_idx == 0 else raw_idx
            keys_val = wep_raw.get("Keys", []) or []
            wlan.wep_key_count = len(keys_val) if isinstance(keys_val, list) else 1

        # MAC auth
        mac_auth = raw.get("MacAuth", {}) or {}
        wlan.mac_auth_enabled = bool(mac_auth.get("Enabled", False))

        # RADIUS auth servers
        for srv in raw.get("Auth_servers", []):
            wlan.auth_servers.append(self._parse_radius_server(srv, default_port=1812))

        # RADIUS accounting servers
        for srv in raw.get("Acct_servers", []):
            wlan.acct_servers.append(self._parse_radius_server(srv, default_port=1813))

        wlan.acct_interim_interval = int(raw.get("Acct_Interim_Interval", 0) or 0)

        # RadSec
        radsec_raw = raw.get("RadSec", {}) or {}
        wlan.radsec = RadSecInfo(
            enabled=bool(radsec_raw.get("Enabled", False)),
            addrs=list(radsec_raw.get("Addrs", []) or []),
        )

        # VLAN / Dynamic VLAN
        wlan.vlan_info = VLANInfo(
            # coerce VLAN IDs to str regardless of source (JSON str vs Go text int)
            vlans=[str(v) for v in (raw.get("Vlans", []) or [])],
        )
        dv_raw = raw.get("Dynamic_vlan", {}) or {}
        if dv_raw:
            wlan.vlan_info.dynamic_enabled = bool(dv_raw.get("Enabled", False))
            wlan.vlan_info.dynamic_type = str(dv_raw.get("Type", "") or "")
            wlan.vlan_info.dynamic_vlan_ids = [
                int(v) for v in (dv_raw.get("Vlan_IDs", []) or []) if v
            ]
            wlan.vlan_info.default_vlan_id = int(dv_raw.get("Default_Vlan_ID", 0) or 0)
            # Vlan_ID_Pools is a list of lists of ints (uint16)
            vlan_pools = dv_raw.get("Vlan_ID_Pools", []) or []
            wlan.vlan_info.vlan_id_pools = [
                [int(v) for v in pool if v] for pool in vlan_pools if pool
            ]
            dvp_raw = dv_raw.get("Default_Vlan_ID_Pool", []) or []
            wlan.vlan_info.default_vlan_id_pool = [int(v) for v in dvp_raw if v]
            # Build id→name map from Airespace_interface_names + Vlan_IDs
            airespace_names = dv_raw.get("Airespace_interface_names", []) or []
            for idx, vid in enumerate(wlan.vlan_info.dynamic_vlan_ids):
                name = airespace_names[idx] if idx < len(airespace_names) else f"vlan{vid}"
                wlan.dynamic_vlan_names[str(vid)] = str(name)

        # Rate limits
        rl_raw = raw.get("RateLimit", {}) or {}
        wlan.rate_limit = {
            "wlan_up":    int(rl_raw.get("WlanUp", 0) or 0),
            "wlan_down":  int(rl_raw.get("WlanDown", 0) or 0),
            "client_up":  int(rl_raw.get("ClientUp", 0) or 0),
            "client_down": int(rl_raw.get("ClientDown", 0) or 0),
        }

        # NAS identity
        wlan.nas_id = str(raw.get("Nas_ID", "") or "")
        nas_ip_raw = str(raw.get("NasIPAddress", "") or "")
        wlan.nas_ip = "" if nas_ip_raw in ("::", "", "::0", "::/0", "0.0.0.0") else nas_ip_raw

        # Warn when an EAP WLAN has no NAS ID in ap.config — the customer may
        # have configured one (e.g. {{NAS-ID}}) in Mist cloud which is not
        # visible here. Operator should verify and set it in the target.
        if wlan.auth_type == "eap" and not wlan.nas_id:
            ap.parse_warnings.append(
                f"WLAN '{wlan.ssid}': NAS Identifier is blank in ap.config. "
                "If the customer configured a NAS ID (e.g. {{NAS-ID}}) in Mist cloud, "
                "it is not visible in the bundle — set it manually in the target WLAN "
                "or via radius.nas_id in the secrets file."
            )

        # PMF (Dot11w)
        dot11w = raw.get("Dot11w", {}) or {}
        wlan.pmf_enabled = bool(dot11w.get("Enabled", False))
        wlan.pmf_required = bool(dot11w.get("Required", False))

        # Broadcast filter
        bf = raw.get("BcastFilter", {}) or {}
        wlan.arp_filter = bool(bf.get("Arp", False))
        wlan.limit_bcast = bool(bf.get("Mcast", False))
        wlan.allow_mdns = bool(bf.get("Mdns_allow", False))
        wlan.allow_ssdp = bool(bf.get("Ssdp_allow", False))
        wlan.allow_ipv6_ndp = bool(bf.get("AllowICMPv6NeighborDiscovery", True))

        # QoS — use None sentinel to avoid 0-is-falsy bug
        qos_raw = raw.get("QOS", {}) or {}
        wlan.qos_enabled = bool(qos_raw.get("Enabled", False))
        _ac = qos_raw.get("AccessClass")
        wlan.qos_access_class = int(_ac) if _ac is not None else 0

        # WME
        wme = raw.get("WME", {}) or {}
        wlan.disable_wmm = bool(wme.get("Disabled", False))
        wlan.disable_uapsd = bool(wme.get("DisableApsd", False))

        # DTIM — sentinel for 0-safe parsing
        dtim_raw = raw.get("DTIM", {}) or {}
        _period = dtim_raw.get("Period")
        wlan.dtim_period = int(_period) if _period is not None else 2

        # Inactivity timeout
        wci = raw.get("WCInactivity", {}) or {}
        wlan.max_idletime = int(wci.get("TimeoutSec", 1800) or 1800)

        # Hostname IE (MistVendorIEs)
        mvi = raw.get("MistVendorIEs", {}) or {}
        wlan.mist_vendor_ies_enabled = bool(mvi.get("Enabled", False))
        wlan.hostname_ie = wlan.mist_vendor_ies_enabled or bool(mvi.get("HostnameMac", False))

        # No static IP
        wlan.no_static_ip = bool(raw.get("NoStaticIP", False))

        # Band steering from BandConfigs (explicit auth-denial steering only;
        # NoProbeRespAll is limit_probe_response, not band steering)
        for bc in (raw.get("BandConfigs", []) or []):
            if isinstance(bc, dict):
                steer = bc.get("Steer", {}) or {}
                if isinstance(steer, dict) and (
                    steer.get("DenyDot11Auth") or
                    steer.get("DenyDot11AuthDualBandOnly")
                ):
                    wlan.band_steer = True
                    break

        # VLAN pooling
        vlan_balance = str(raw.get("VlanBalanceAlgorithm", "") or "")
        vi = wlan.vlan_info
        if not vi.dynamic_enabled:
            wlan.vlan_pooling = bool(vlan_balance) or (len(vi.vlans) > 1)

        # OWE: Auth.AKM.WPA3_OWE and OWE transition block
        auth_raw2 = raw.get("Auth", {}) or {}
        akm2 = auth_raw2.get("AKM", {}) or {}
        wlan.owe_required = bool(akm2.get("WPA3_OWE", False))
        owe_block = raw.get("OWE", {}) or {}
        wlan.owe_transition = bool(owe_block.get("Transition", False))
        wlan.owe_other_ssid = str(owe_block.get("OtherSSID", "") or "")

        # RadSec server name
        radsec_raw2 = raw.get("RadSec", {}) or {}
        wlan.radsec_server_name = str(radsec_raw2.get("ServerName", "") or "")
        if not wlan.radsec_server_name and wlan.radsec.addrs:
            wlan.radsec_server_name = wlan.radsec.addrs[0].split(":")[0]

        # RateSets
        for rs in (raw.get("RateSets", []) or []):
            if not isinstance(rs, dict):
                continue
            band_raw2 = str(rs.get("Band", "") or "").lower().replace(" ", "")
            band_norm = _BAND_MAP.get(band_raw2, band_raw2)
            basic_rs = [str(r) for r in (rs.get("BasicRates", []) or [])]
            legacy_rs = [str(r) for r in (rs.get("LegacyRates", []) or [])]
            wlan.ratesets.append({"band": band_norm, "basic": basic_rs, "legacy": legacy_rs})

        # AppRateRules
        for arr in (raw.get("AppRateRules", []) or []):
            if not isinstance(arr, dict):
                continue
            hostnames = [str(h) for h in (arr.get("Hostname", []) or []) if h]
            rate = int(arr.get("Rate", 0) or 0)
            if hostnames and rate:
                wlan.app_rate_rules.append({"hostnames": hostnames, "rate_kbps": rate})

        # EHT / Wi-Fi 7 support — non-zero EHTMCSRateMask in any rateset
        dis_ies = raw.get("DisabledIEs", {}) or {}
        if not dis_ies.get("DisableEHTIes", False):
            for rs in (raw.get("RateSets", []) or []):
                if isinstance(rs, dict) and int(rs.get("EHTMCSRateMask", 0) or 0) != 0:
                    wlan.eht_supported = True
                    break

        # High-density detection: all ratesets have no B-rates and min_rate >= 24 Mbps
        _B_RATES_SET = {"1", "2", "5.5", "11"}
        if wlan.ratesets:
            wlan.high_density_detected = all(
                not any(r in _B_RATES_SET for r in (set(rs.get("basic", [])) | set(rs.get("legacy", []))))
                and min((float(r) for r in (set(rs.get("basic", [])) | set(rs.get("legacy", [])))), default=0.0) >= 24.0
                for rs in wlan.ratesets
                if (set(rs.get("basic", [])) | set(rs.get("legacy", [])))
            )

        # Disable WLAN when gateway unreachable — any TroubleCodes configured
        cr_tcode = raw.get("CR_tcode", {}) or {}
        wlan.disable_when_gw_unreachable = bool(cr_tcode.get("TroubleCodes", []))

        # Geofence min RSSI per band
        for bc in (raw.get("BandConfigs", []) or []):
            if not isinstance(bc, dict):
                continue
            band_raw_bc = str(bc.get("Band", "") or "").lower().replace(" ", "")
            band_bc = _BAND_MAP.get(band_raw_bc, band_raw_bc)
            geo = bc.get("GeoFence", {}) or {}
            if geo.get("DenyDot11Auth"):
                rssi_val = int(geo.get("DenyDot11AuthRSSIThresh", 0) or 0)
                if rssi_val != 0:
                    wlan.geofence_rssi[band_bc] = rssi_val

        # Bonjour Gateway per WLAN
        bgw = raw.get("BonjourGw", {}) or {}
        if bgw.get("Enabled"):
            wlan.bonjour_gw = dict(bgw)

        # FT over DS, Max clients, Unicast disassoc on BSS down, Key cache
        wlan.ft_over_ds = bool(raw.get("OverDS", False))
        _max_sta = raw.get("MaxStaAllowed", 0)
        wlan.max_sta_allowed = int(_max_sta) if _max_sta is not None else 0
        wlan.ucast_disassoc_on_bss_down = bool(raw.get("UcastDisassocOnBssDown", False))
        _kc = raw.get("KeyCache", {}) or {}
        wlan.local_ap_key_cache = bool(_kc.get("LocalAPkeyCache", False))

        # RADIUS Key Wrap — any auth server with KeyWrap.Enabled
        for _srv in (raw.get("Auth_servers", []) or []):
            if isinstance(_srv, dict):
                _kw = _srv.get("KeyWrap", {}) or {}
                if bool(_kw.get("Enabled", False)) or int(_kw.get("Enabled", 0) or 0) == 1:
                    wlan.radius_key_wrap = True
                    break

        # Application QoS
        app_qos_raw = raw.get("AppQOS", {}) or {}
        wlan.app_qos_enabled = bool(app_qos_raw.get("Enabled", False))

        # Dynamic PSK (Dynamic_ppsk)
        dpsk_raw = raw.get("Dynamic_ppsk", {}) or {}
        wlan.dynamic_psk_enabled = bool(dpsk_raw.get("Enabled", False))
        if wlan.dynamic_psk_enabled:
            dk = dpsk_raw.get("DefaultKey", {}) or {}
            dk_vlan = int(dk.get("Vlan_ID", 0) or 0)
            # Mist pushes DefaultKey.PSK="" + Vlan_ID=999 as a default placeholder
            # when RPSK is not actually configured — treat as RPSK disabled.
            # Note: PSK values are normalized to '' by _parse_go_scalar (** → ''),
            # so Vlan_ID=999 is the sole distinguishing signal for the placeholder.
            if dk_vlan == 999:
                wlan.dynamic_psk_enabled = False
            else:
                psk_lookup = str(dpsk_raw.get("PSKLookup", "") or "")
                if dpsk_raw.get("PSKDistribute", False) or (psk_lookup and "radius" in psk_lookup.lower()):
                    wlan.dynamic_psk_source = "radius"
                elif "mist" in psk_lookup.lower() or "cloud" in psk_lookup.lower() or not psk_lookup:
                    wlan.dynamic_psk_source = "cloud"
                else:
                    wlan.dynamic_psk_source = "local"
                wlan.dynamic_psk_private_wlan = bool(dpsk_raw.get("PrivateWlan", False))
                wlan.dynamic_psk_default_key_enabled = bool(dk.get("Enabled", False))
                wlan.dynamic_psk_default_vlan_id = dk_vlan

        # AirWatch MDM
        aw_raw = raw.get("AirWatch", {}) or {}
        wlan.airwatch_enabled = bool(aw_raw.get("Enabled", False))
        wlan.airwatch_console_url = str(aw_raw.get("ConsoleURL", "") or "")

        # Role-Based DNS rewrite
        rbd = raw.get("RoleBasedDNS", {}) or {}
        if rbd.get("Enabled"):
            role_map = rbd.get("RoleToServer", {}) or {}
            # Go struct parser returns map[k:v] as a list of "k:v" strings
            if isinstance(role_map, list):
                parsed = {}
                for entry in role_map:
                    if isinstance(entry, str) and ":" in entry:
                        k, _, v = entry.partition(":")
                        if k.strip() and v.strip():
                            parsed[k.strip()] = v.strip()
                role_map = parsed
            if isinstance(role_map, dict):
                wlan.role_based_dns = {str(k): str(v) for k, v in role_map.items() if k and v}

        # CoA
        coa = raw.get("COA", {}) or {}
        wlan.coa_enabled = bool(coa.get("Enabled", False))
        wlan.coa_cloud_enabled = bool(coa.get("CloudEnabled", False))
        raw_coa_srvs = coa.get("COAServers", []) or []
        wlan.coa_servers = [s for s in raw_coa_srvs if isinstance(s, dict)]

        # Block banned clients
        blacklist = raw.get("BlackList", {}) or {}
        wlan.block_blacklist_clients = bool(blacklist.get("Enabled", False))

        # Passpoint / Hotspot 2.0
        passpoint = raw.get("Passpoint", {}) or {}
        wlan.passpoint_enabled = bool(passpoint.get("Enabled", False))

        # Guest portal
        wxlan = raw.get("Wxlan", {}) or {}
        wlan.portal_enabled = bool(wxlan.get("PortalEnabled", False))
        if wlan.portal_enabled:
            ap.parse_warnings.append(
                f"WLAN '{wlan.ssid}': Guest portal is enabled but portal configuration "
                "(auth type, branding, redirect URL, etc.) is stored in Mist cloud only "
                "and is not present in the support bundle. The replicated WLAN will have "
                "portal enabled with default settings — configure the portal manually "
                "in the Mist UI after replication."
            )

        # Limit probe response (NoProbeRespAll in any BandConfig steer)
        for bc in (raw.get("BandConfigs", []) or []):
            if isinstance(bc, dict):
                steer = bc.get("Steer", {}) or {}
                if isinstance(steer, dict) and steer.get("NoProbeRespAll"):
                    wlan.limit_probe_response = True
                    break

        return wlan

    @staticmethod
    def _parse_radius_server(raw: Dict[str, Any], default_port: int) -> RadiusServerInfo:
        host = str(raw.get("Hostname", "") or raw.get("hostname", "") or
                   raw.get("IP", "") or "").strip()
        port = int(raw.get("Port", default_port) or default_port)
        return RadiusServerInfo(host=host, port=port)

    @staticmethod
    def _extract_akm_types(akm: Dict[str, Any]) -> List[str]:
        """Return human-readable list of enabled AKM types."""
        return [
            name.replace("_", "-")
            for name, val in akm.items()
            if val is True
        ]

    # ── Hostapd fallback parsing ──────────────────────────────────────────────

    def _parse_hostapd(self, path: Path, ap: APInfo) -> None:
        """Parse a single hostapd .conf file and append a WLANInfo to ap.wlans."""
        kv: Dict[str, str] = {}
        try:
            for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
                line = line.strip()
                if not line or line.startswith("#"):
                    continue
                if "=" in line:
                    k, _, v = line.partition("=")
                    kv[k.strip()] = v.strip()
        except OSError as exc:
            ap.parse_warnings.append(f"Could not read hostapd file {path}: {exc}")
            return

        ssid = kv.get("ssid", "")
        if not ssid:
            return

        wlan = WLANInfo(ssid=ssid)

        # Auth type
        wpa = kv.get("wpa", "0")
        key_mgmt = kv.get("wpa_key_mgmt", "")
        if not wpa or wpa == "0":
            wlan.auth_type = "open"
        elif "SAE" in key_mgmt and "PSK" in key_mgmt:
            wlan.auth_type = "psk"
            wlan.akm_types = ["WPA2-PSK", "WPA3-PSK"]
        elif "SAE" in key_mgmt:
            wlan.auth_type = "psk"
            wlan.akm_types = ["WPA3-PSK"]
        elif "WPA-PSK" in key_mgmt or "WPA2-PSK" in key_mgmt:
            wlan.auth_type = "psk"
            wlan.akm_types = ["WPA2-PSK"]
        elif "EAP" in key_mgmt:
            wlan.auth_type = "eap"
            wlan.akm_types = ["WPA2-EAP"]
        elif "OWE" in key_mgmt:
            wlan.auth_type = "owe"

        # RADIUS (auth)
        auth_server_addr = kv.get("auth_server_addr", "")
        if auth_server_addr:
            wlan.auth_servers.append(RadiusServerInfo(
                host=auth_server_addr,
                port=int(kv.get("auth_server_port", 1812)),
            ))

        # RADIUS (accounting)
        acct_server_addr = kv.get("acct_server_addr", "")
        if acct_server_addr:
            wlan.acct_servers.append(RadiusServerInfo(
                host=acct_server_addr,
                port=int(kv.get("acct_server_port", 1813)),
            ))

        # VLAN
        vlan_id_str = kv.get("vlan_id", "") or kv.get("ap_vlan", "")
        if vlan_id_str.isdigit():
            wlan.vlan_info.vlans = [vlan_id_str]

        # Dynamic VLAN
        if kv.get("dynamic_vlan", "0") not in ("", "0"):
            wlan.vlan_info.dynamic_enabled = True

        # Hidden
        if kv.get("ignore_broadcast_ssid", "0") not in ("", "0"):
            wlan.hidden = True

        ap.wlans.append(wlan)

    # ── Sidecar enrichment ────────────────────────────────────────────────────

    @staticmethod
    def _enrich_from_sidecar(root: Path, ap: APInfo) -> None:
        """
        Try to read AP model and firmware from well-known sidecar files
        (e.g. /etc/mist/version, /tmp/version, or similar).
        """
        version_candidates = [
            "etc/mist/version",
            "tmp/version",
            "var/mist/version",
            "etc/openwrt_release",
        ]
        for rel in version_candidates:
            p = root / rel
            if p.is_file():
                try:
                    content = p.read_text(encoding="utf-8", errors="replace")
                    # Try JSON first
                    try:
                        data = json.loads(content)
                        if not ap.firmware:
                            ap.firmware = str(data.get("firmware", "") or
                                              data.get("version", "") or "")
                        if not ap.ap_model:
                            ap.ap_model = str(data.get("model", "") or
                                              data.get("hw_model", "") or "")
                    except json.JSONDecodeError:
                        # Key=value or free-form text
                        for line in content.splitlines():
                            if not ap.firmware and re.search(r"firmware|version", line, re.I):
                                m = re.search(r"[=:]\s*(.+)", line)
                                if m:
                                    ap.firmware = m.group(1).strip().strip('"')
                            if not ap.ap_model and re.search(r"model|hw_model", line, re.I):
                                m = re.search(r"[=:]\s*(.+)", line)
                                if m:
                                    ap.ap_model = m.group(1).strip().strip('"')
                except OSError:
                    pass
                break

    # ── Go struct text parser (ap.config format) ──────────────────────────────

    def _parse_go_struct_text(self, text: str) -> Dict[str, Any]:
        """
        Parse the Go struct text-dump format used by ap.config into a plain dict.

        The file uses indented ``Key:Value`` lines with nested ``{}`` and ``[]``
        blocks — it is NOT JSON.  Rules:
          - Opening ``{`` alone on a line starts a new dict inside the current list.
          - ``Key:[`` / ``Key:{`` start a list or dict as the value of Key.
          - ``}`` / ``]`` alone close the innermost open container.
          - Plain tokens (no colon, not a bracket) are appended to the current list.
          - ``**`` / ``***`` redacted values are stored as empty string.
          - Orphaned tokens in a dict context (e.g. ``keys`` after ``MultiPSK:0``)
            are silently skipped.

        Returns a ``dict`` with the same key names as the JSON EP config so that
        the existing ``_parse_json`` helper can consume it unchanged.
        """
        lines = text.splitlines()

        # Strip the single outermost { … } wrapping the root object
        non_empty = [l for l in lines if l.strip()]
        if non_empty and non_empty[0].strip() == '{':
            non_empty = non_empty[1:]
        if non_empty and non_empty[-1].strip() == '}':
            non_empty = non_empty[:-1]

        root: Dict[str, Any] = {}
        stack: List[Any] = [root]

        for raw in non_empty:
            stripped = raw.strip()
            if not stripped:
                continue

            top = stack[-1]

            # ── Closing bracket ───────────────────────────────────────────
            if stripped in ('}', ']'):
                if len(stack) > 1:
                    stack.pop()
                continue

            # ── Opening a new dict item inside an array ───────────────────
            if stripped == '{':
                d: Dict[str, Any] = {}
                if isinstance(top, list):
                    top.append(d)
                stack.append(d)
                continue

            # ── Opening a sub-list inside an array (e.g. Vlan_ID_Pools) ──
            if stripped == '[':
                sub: List[Any] = []
                if isinstance(top, list):
                    top.append(sub)
                stack.append(sub)
                continue

            # ── Key:… line ────────────────────────────────────────────────
            if ':' in stripped:
                colon = stripped.index(':')
                key = stripped[:colon]
                value_str = stripped[colon + 1:]

                if value_str == '[' or value_str.endswith('['):
                    # Handles both Key:[ and Go map format Key:map[ ... ]
                    lst: List[Any] = []
                    if isinstance(top, dict):
                        top[key] = lst
                    elif isinstance(top, list):
                        top.append(lst)
                    stack.append(lst)
                elif value_str == '{' :
                    nd: Dict[str, Any] = {}
                    if isinstance(top, dict):
                        top[key] = nd
                    stack.append(nd)
                elif value_str == '[]':
                    # Inline empty list (e.g. Auth_servers:[])
                    if isinstance(top, dict) and key and not key[0].isdigit():
                        top[key] = []
                elif value_str == '{}':
                    # Inline empty dict
                    if isinstance(top, dict) and key and not key[0].isdigit():
                        top[key] = {}
                else:
                    val = self._parse_go_scalar(value_str)
                    if isinstance(top, dict):
                        # Skip Go map-printing artefacts (keys starting with digit)
                        if key and not key[0].isdigit():
                            top[key] = val
                    elif isinstance(top, list):
                        # Whole stripped string is a list item (e.g. "10.1.2.3:2083")
                        top.append(stripped)
                continue

            # ── Plain token — array item or orphaned dict text ────────────
            if isinstance(top, list):
                top.append(self._parse_go_scalar(stripped))
            # else: orphaned text in dict context (e.g. "keys") → skip

        return root

    @staticmethod
    def _parse_go_scalar(s: str) -> Any:
        """Convert a raw Go struct text scalar to an appropriate Python type."""
        if s in ('true', 'True'):
            return True
        if s in ('false', 'False'):
            return False
        # Redacted secrets / PSKs
        if set(s) <= {'*'}:
            return ''
        try:
            return int(s)
        except ValueError:
            pass
        try:
            return float(s)
        except ValueError:
            pass
        return s
