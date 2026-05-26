"""
Config mapper — converts a parsed APInfo into Mist Cloud API payloads.

Reads all enabled configuration from WLANInfo (produced by APConfigParser)
and builds ready-to-POST JSON payloads for:
  POST /api/v1/sites/{site_id}/wlans

Secrets (PSK, RADIUS secrets) are supplied via user_inputs dict because
they are redacted (**) in ap.config.  All other fields are derived
directly from the parsed configuration.
"""
import logging
from typing import Any, Dict, List, Optional

from parser.ap_config_parser import APInfo, WLANInfo, RadiusServerInfo

logger = logging.getLogger(__name__)

_BAND_NORM = {"2.4ghz": "24", "5ghz": "5", "6ghz": "6",
              "24": "24", "5": "5", "6": "6"}

# Mist AP firmware access-class values (1-indexed WMM AC: 1=BK, 2=BE, 3=VI, 4=VO)
# AccessClass values from ap.config:
#   0=background, 1=best_effort, 2=video, 3=voice, 4=default (no override)
# Key 4 intentionally absent — falls back to "best_effort" → overwrite=False
_QOS_CLASS = {0: "background", 1: "best_effort", 2: "video", 3: "voice"}

_RL_DEFAULTS = {"wlan_up": 10000, "wlan_down": 20000, "client_up": 512, "client_down": 1000}

_B_RATES = frozenset({"1", "2", "5.5", "11"})

# ── Hostname → Mist app key (for AppRateRules → app_limit.apps) ───────────────
# Keys derived from GET /api/v1/const/applications
_HOSTNAME_TO_APP: Dict[str, str] = {
    # Amazon Video
    "amazonvideo.com": "amazon-video",
    "aiv-cdn.net": "amazon-video",
    # CloudFront CDN entries for Amazon Video
    "djmcau1gdkhrg.cloudfront.net": "amazon-video",
    "d25xi40x97liuc.cloudfront.net": "amazon-video",
    "d2lkq7nlcrdi7q.cloudfront.net": "amazon-video",
    # Apple Audio
    "streamingaudio.g.aaplimg.com": "apple-audio",
    "streamingaudio.itunes.apple.com": "apple-audio",
    "audio.itunes.apple.com": "apple-audio",
    "audio.itunes.g.aaplimg.com": "apple-audio",
    # Hulu
    "hulustream.com": "hulu",
    "hulu.com": "hulu",
    "huluim.com": "hulu",
    # Netflix
    "netflix.com": "netflix",
    "nflximg.net": "netflix",
    "nflxvideo.net": "netflix",
    "nflxso.net": "netflix",
    "nflxext.com": "netflix",
    "netflix.net": "netflix",
    # Pandora
    "pandora.com": "pandora",
    # Vimeo
    "vimeo.com": "vimeo",
    "vimeocdn.com": "vimeo",
    # Twitch
    "twitch.tv": "twitch",
    "jtvnw.net": "twitch",
    "ttvnw.net": "twitch",
    # Periscope
    "periscope.tv": "periscope-stream",
    # YouTube / Google Video
    "googlevideo.com": "youtube",
    "youtubei.googleapis.com": "youtube",
    "youtube-ui.l.google.com": "youtube",
    "ytimg.com": "youtube",
    "youtube.com": "youtube",
    "www.youtube.com": "youtube",
    # Spotify
    "open.spotify.com": "spotify",
    "spotify.com": "spotify",
    "scdn.com": "spotify",
    "spotify-v4.ws.sonos.com": "spotify",
    # BitTorrent
    "bittorrent.com": "bit-torrent",
    "bittorrent.org": "bit-torrent",
    "utorrent.com": "bit-torrent",
}

# ── Default portal object (captive portal disabled) ───────────────────────────
_DEFAULT_PORTAL = {
    "enabled": False,
    "bypass_when_cloud_down": True,
    "auth": "none",
    "privacy": False,
    "external_portal_url": "",
    "sso_issuer": "",
    "sso_nameid_format": "email",
    "sso_idp_sign_algo": "sha1",
    "sso_idp_cert": "",
    "sso_idp_sso_url": "",
    "sso_default_role": "",
    "sso_forced_role": "",
    "password": "",
    "expire": 1440,
    "forward": False,
    "forward_url": "",
    "passphrase_enabled": False,
    "email_enabled": False,
    "sms_enabled": False,
    "smsMessageFormat": "Code {{code}} expires in {{duration}} minutes.",
    "sms_provider": "manual",
    "sponsor_enabled": False,
    "sponsor_email_domains": [],
    "sponsor_link_validity_duration": "60",
    "google_enabled": False,
    "google_client_id": "",
    "google_client_secret": "",
    "google_email_domains": [],
    "facebook_enabled": False,
    "facebook_client_id": "",
    "facebook_client_secret": "",
    "facebook_email_domains": [],
    "amazon_enabled": False,
    "amazon_client_id": "",
    "amazon_client_secret": "",
    "amazon_email_domains": [],
    "microsoft_enabled": False,
    "microsoft_client_id": "",
    "microsoft_client_secret": "",
    "microsoft_email_domains": [],
    "azure_enabled": False,
    "azure_client_id": "",
    "azure_client_secret": "",
    "azure_tenant_id": "",
    "sponsors": [],
    "sponsor_notify_all": True,
    "predefined_sponsors_enabled": False,
    "sponsor_status_notify": False,
}


class ConfigMapper:
    def __init__(self, ap_info: APInfo, user_inputs: Dict[str, Any]) -> None:
        self.ap_info = ap_info
        self.user_inputs = user_inputs
        self._wlan_inputs: Dict[str, Dict] = user_inputs.get("wlans", {})

    def build_wlan_payloads(self) -> List[Dict[str, Any]]:
        payloads = []
        for wlan in self.ap_info.enabled_wlans:
            # Skip hidden OWE transition companion SSIDs — Mist creates them automatically
            # when owe="enabled" is set on the paired open SSID.
            if wlan.hidden and wlan.owe_transition:
                continue
            try:
                payload = self._build_wlan_payload(wlan)
                payloads.append(payload)
            except Exception as exc:
                logger.warning("Skipping WLAN %r: %s", wlan.ssid, exc)
        return payloads

    def build_device_payload(self, device_id: str) -> Dict[str, Any]:
        payload: Dict[str, Any] = {}
        radio_config: Dict[str, Any] = {}
        for radio in self.ap_info.radios:
            entry: Dict[str, Any] = {}
            if radio.channel:
                entry["channel"] = radio.channel
            if radio.power:
                entry["power"] = radio.power
            if radio.disabled:
                entry["disabled"] = True
            if entry:
                radio_config[f"band_{radio.band}"] = entry
        if radio_config:
            payload["radio_config"] = radio_config
        if self.ap_info.ap_name:
            payload["name"] = self.ap_info.ap_name
        return payload

    def _build_wlan_payload(self, wlan: WLANInfo) -> Dict[str, Any]:
        ui = self._wlan_inputs.get(wlan.ssid, {})
        bands = _map_bands(wlan.bands)

        roam_mode = _normalise_roam_mode(wlan.roam_mode)
        payload: Dict[str, Any] = {
            "ssid":          wlan.ssid,
            "enabled":       True,
            "hide_ssid":     wlan.hidden,
            "hostname_ie":   wlan.hostname_ie,
            "no_static_ip":  wlan.no_static_ip,
            "isolation":     wlan.isolation,
            "l2_isolation":  wlan.l2_isolation,
            "bands":         bands,
            "band_steer":    wlan.band_steer,
            "disable_wmm":   wlan.disable_wmm,
            "disable_uapsd": wlan.disable_uapsd,
            "roam_mode":     roam_mode,
            "auth_server_selection": "ordered",
            "disable_11ax":  False,
            "disable_11be":  not wlan.eht_supported,  # False when Wi-Fi 7 (EHT) detected
            "arp_filter":    wlan.arp_filter,
            "limit_bcast":   wlan.limit_bcast,
            "allow_mdns":    wlan.allow_mdns,
            "allow_ssdp":    wlan.allow_ssdp,
            "allow_ipv6_ndp":  wlan.allow_ipv6_ndp,
            "no_static_dns":   False,
            "use_eapol_v1":    ui.get("use_eapol_v1", wlan.use_eapol_v1),
            "limit_probe_response": ui.get("limit_probe_response", wlan.limit_probe_response or wlan.hidden),
            "block_blacklist_clients": ui.get("block_blacklist_clients", wlan.block_blacklist_clients),
            "disable_when_gateway_unreachable": wlan.disable_when_gw_unreachable,
            "dtim":            wlan.dtim_period,
            "max_idletime":    wlan.max_idletime,
            "acct_interim_interval": wlan.acct_interim_interval,
            "enable_local_keycaching": wlan.local_ap_key_cache,
            "apply_to":        "site",
            "interface":       "all",
            # legacy_overds is sent when roam_mode is NONE
            **({"legacy_overds": False} if roam_mode == "NONE" else {}),
            # Always-null cloud tunnel / tag fields
            "mxtunnel_ids":    None,
            "mxtunnel_id":     None,
            "wxtunnel_remote_id": None,
            "wxtunnel_id":     None,
            "wxtag_ids":       None,
            "ap_ids":          None,
        }
        payload.update(_build_rate_limits(wlan.rate_limit))
        payload["auth"] = self._build_auth(wlan, ui)
        payload["dynamic_psk"] = self._build_dynamic_psk(wlan, ui)

        # Only include NAS ID / IP when non-empty — Mist treats the key's
        # presence as authoritative, so omitting it leaves the field unset.
        # Secrets-file values are used only when the source WLAN itself had
        # that field configured (non-empty); otherwise we honour the absence.
        # NAS ID / IP: only set when the source WLAN had them configured.
        nas_id = (ui.get("nas_id", wlan.nas_id) or "") if wlan.nas_id else ""
        nas_ip = (ui.get("nas_ip", wlan.nas_ip) or "") if wlan.nas_ip else ""
        if nas_id:
            payload["auth_servers_nas_id"] = nas_id
        if nas_ip:
            payload["auth_servers_nas_ip"] = nas_ip

        if wlan.radsec.enabled and _all_local(wlan.auth_servers):
            payload["auth_servers"] = []
        else:
            payload["auth_servers"] = _build_radius_list(
                wlan.auth_servers, ui.get("auth_servers", [])
            )

        if wlan.radsec.enabled and _all_local(wlan.acct_servers):
            payload["acct_servers"] = []
        else:
            payload["acct_servers"] = _build_radius_list(
                wlan.acct_servers, ui.get("acct_servers", [])
            )

        payload["radsec"] = _build_radsec(wlan, ui)
        payload.update(_build_vlan_fields(wlan, ui))
        payload["qos"] = _build_qos(wlan.qos_access_class)
        # CoA/DM servers — use operator-supplied values (secrets redacted in ap.config)
        if "coa_servers" in ui:
            payload["coa_servers"] = ui["coa_servers"]
        else:
            payload["coa_servers"] = []

        rateset = _build_rateset(wlan.ratesets, wlan.geofence_rssi)
        # Mist "Data Rates" is a WLAN-level setting, not per-band: when the
        # source configured high-density rates, expand the rateset to all three
        # standard bands (24/5/6) so the UI shows "High Density" for the
        # whole WLAN, regardless of which bands appeared in source RateSets.
        if wlan.high_density_detected:
            _gr = wlan.geofence_rssi or {}
            rateset = {b: {"template": "high-density", "min_rssi": _gr.get(b, 0)}
                       for b in ("24", "5", "6")}
        # User can override high-density if no ratesets were parsed from ap.config
        if not rateset and ui.get("high_density") is True:
            bands = _map_bands(wlan.bands) or ["5"]
            rateset = {b: {"template": "high-density", "min_rssi": 0} for b in bands}
        elif rateset and ui.get("high_density") is False:
            # User explicitly disabled high-density — use compatible template
            bands = list(rateset.keys())
            rateset = {b: {"template": "compatible", "min_rssi": 0} for b in bands}
        if rateset:
            payload["rateset"] = rateset

        # Sub-objects — disabled-by-default cloud features
        payload["airwatch"]   = self._build_airwatch(wlan, ui)
        payload["portal_allowed_subnets"]   = []
        payload["portal_allowed_hostnames"] = []
        payload["portal_denied_hostnames"]  = []
        payload["portal_api_secret"]        = ""
        payload["cisco_cwa"]  = {"enabled": False, "allowed_subnets": [],
                                  "allowed_hostnames": []}
        payload["schedule"]   = ui.get("schedule") or {"enabled": False, "hours": {}}
        payload["app_qos"]    = {
            "enabled": wlan.app_qos_enabled,
            "apps": ui.get("app_qos_apps", {}),
        }
        payload["app_limit"]  = _build_app_limit(wlan.app_rate_rules)
        payload["bonjour"]    = _build_bonjour(wlan)
        payload["mist_nac"]   = {"enabled": False}
        payload["hotspot20"]  = {
            "enabled": ui.get("passpoint_enabled", wlan.passpoint_enabled),
            "operators": ui.get("hotspot20_operators", []),
        }
        # Portal — only send full object when portal is actually enabled.
        # Sending _DEFAULT_PORTAL fields for a non-portal WLAN causes Mist UI
        # to show those defaults as "selected" (e.g. bypass_when_cloud_down,
        # expire, SSO fields) even though the source had none configured.
        _portal_enabled = ui.get("portal_enabled", wlan.portal_enabled)
        if _portal_enabled:
            _portal = dict(_DEFAULT_PORTAL)
            _portal["enabled"] = True
            payload["portal"] = _portal
        else:
            payload["portal"] = {"enabled": False}
        # sle_excluded — cloud-only flag; replicated from source API
        if ui.get("sle_excluded"):
            payload["sle_excluded"] = True
        # dns_server_rewrite: role-based DNS for EAP WLANs
        if wlan.auth_type == "eap":
            dns_groups = ui.get("dns_rewrite_groups") or wlan.role_based_dns
            if dns_groups:
                payload["dns_server_rewrite"] = {
                    "enabled": True,
                    "radius_groups": dns_groups,
                }
            else:
                payload["dns_server_rewrite"] = {"enabled": False, "radius_groups": {}}
        else:
            payload["dns_server_rewrite"] = None

        payload.setdefault("vlan_pooling", False)
        payload.setdefault("vlan_ids", [])
        return payload

    def _build_auth(self, wlan: WLANInfo, ui: Dict[str, Any]) -> Dict[str, Any]:
        # OWE SSIDs always use auth.type="open" in the Mist API;
        # the OWE mode (required/enabled) is expressed via auth.owe.
        effective_auth_type = "open" if wlan.auth_type == "owe" else wlan.auth_type
        auth: Dict[str, Any] = {
            "type":            effective_auth_type,
            "enable_mac_auth": wlan.mac_auth_enabled,
            "keys":            [None, None, None, None],
            "key_idx":         1,
            "multi_psk_only":  wlan.multi_psk_enabled,
            "eap_reauth":      ui.get("eap_reauth", wlan.eap_reauth),
            "private_wlan":    ui.get("private_wlan", wlan.private_wlan),
            "enable_beacon_protection": wlan.enable_beacon_protection,
            "enable_gcmp256":           wlan.enable_gcmp256,
        }
        if wlan.auth_type == "psk" and not wlan.dynamic_psk_enabled:
            psk = str(ui.get("psk", ""))
            if psk:
                auth["psk"] = psk
            # WPA1-only TKIP: pairwise=['wpa1-tkip'] with no WPA2 AKM → auth.type='psk-tkip'
            akm_up = {a.upper() for a in wlan.akm_types}
            has_wpa2 = any("WPA2" in a for a in akm_up)
            if wlan.pairwise_ciphers == ["wpa1-tkip"] and not has_wpa2:
                auth["type"] = "psk-tkip"
                # psk-tkip does not use an explicit pairwise list
            elif wlan.pairwise_ciphers == ["wpa2-tkip"]:
                auth["type"] = "psk-wpa2-tkip"
                # psk-wpa2-tkip does not use an explicit pairwise list; type conveys TKIP
            else:
                pairwise = wlan.pairwise_ciphers or _akm_to_pairwise(wlan.akm_types, wlan.pmf_enabled)
                if pairwise:
                    auth["pairwise"] = pairwise
        elif wlan.auth_type == "psk" and wlan.dynamic_psk_enabled:
            # RPSK: no static PSK on auth, but pairwise (WPA2/WPA3) must still be set
            pairwise = wlan.pairwise_ciphers or _akm_to_pairwise(wlan.akm_types, wlan.pmf_enabled)
            if pairwise:
                auth["pairwise"] = pairwise
        elif wlan.auth_type == "eap":
            pairwise = wlan.pairwise_ciphers or _akm_to_pairwise(wlan.akm_types, wlan.pmf_enabled)
            if pairwise:
                auth["pairwise"] = pairwise
        elif wlan.auth_type == "owe":
            # Standalone OWE-only SSID
            auth["owe"] = "required"
        elif wlan.auth_type == "open" and wlan.owe_transition:
            # OWE transition mode: open SSID paired with a hidden OWE companion
            auth["owe"] = "enabled"
        elif wlan.auth_type == "open" and wlan.owe_required:
            # Fallback: open SSID flagged as OWE-required (JSON format)
            auth["owe"] = "required"
        elif wlan.auth_type == "wep":
            # Populate only as many key slots as the source WLAN had.
            # key_idx is 1-based; source keys fill slots 0..(count-1) in the array.
            provided = list(ui.get("wep_keys") or [])
            # Use the count from the source ap.config; fall back to provided count
            count = wlan.wep_key_count if wlan.wep_key_count > 0 else len(provided)
            count = min(count, 4, len(provided))  # cap at 4 and available keys
            keys: List[Optional[str]] = [None, None, None, None]
            for i in range(count):
                keys[i] = str(provided[i])
            auth["keys"] = keys
            auth["key_idx"] = wlan.wep_key_idx
        return auth

    def _build_dynamic_psk(self, wlan: WLANInfo, ui: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        if not wlan.dynamic_psk_enabled:
            return None
        out: Dict[str, Any] = {
            "enabled":      True,
            "source":       wlan.dynamic_psk_source,
            "private_wlan": wlan.dynamic_psk_private_wlan,
        }
        if wlan.dynamic_psk_default_key_enabled:
            default_psk = str(ui.get("psk", ""))
            if default_psk:
                out["default_psk"] = default_psk
            vid = ui.get("rpsk_default_vlan_id", 0)
            if vid:
                out["default_vlan_id"] = int(vid)
        return out

    def _build_airwatch(self, wlan: WLANInfo, ui: Dict[str, Any]) -> Dict[str, Any]:
        if not wlan.airwatch_enabled:
            return {"enabled": False, "console_url": "", "api_key": "",
                    "username": "", "password": ""}
        aw = ui.get("airwatch", {}) or {}
        return {
            "enabled":     True,
            "console_url": wlan.airwatch_console_url,
            "api_key":     aw.get("api_key", ""),
            "username":    aw.get("username", ""),
            "password":    str(aw.get("password", "")),
        }


def _map_bands(bands: List[str]) -> List[str]:
    result = []
    for b in bands:
        key = b.lower().replace(" ", "")
        norm = _BAND_NORM.get(key, b)
        if norm not in result:
            result.append(norm)
    return result


def _normalise_roam_mode(mode: str) -> str:
    return "11r" if (mode or "").lower() == "11r" else "NONE"


def _all_local(servers: List[RadiusServerInfo]) -> bool:
    return bool(servers) and all(
        s.host in ("127.0.0.1", "::1", "localhost") for s in servers
    )


def _build_radius_list(
    servers: List[RadiusServerInfo],
    ui_servers: List[Dict[str, Any]],
) -> List[Dict[str, Any]]:
    """Build RADIUS server list from user-supplied values (host, port, secret).

    When ui_servers is provided (from secrets file or interactive prompt),
    use ONLY those servers — do not fall back to or merge with ap.config servers.
    Falls back to parsed source servers only when ui_servers is empty
    (e.g. non-interactive / dry-run mode).
    """
    if ui_servers:
        return [
            {
                "host":   s.get("host", ""),
                "port":   s.get("port", 1812),
                "secret": s.get("secret", ""),
            }
            for s in ui_servers
        ]
    # Fallback: use ap.config servers (secrets unknown, left blank)
    return [
        {"host": srv.host, "port": srv.port, "secret": ""}
        for srv in servers
    ]


def _build_radsec(wlan: WLANInfo, ui: Dict[str, Any] = None) -> Dict[str, Any]:  # noqa: B006
    ui = ui or {}
    enabled = ui.get("radsec_enabled", wlan.radsec.enabled)

    # Servers: prefer operator-supplied (from secrets file or interactive prompt)
    # over ap.config parsed addresses (which are internal to the source env).
    if ui.get("radsec_servers"):
        servers = list(ui["radsec_servers"])
    else:
        servers = []
        for addr in (wlan.radsec.addrs or []):
            if ":" in addr:
                host, _, port_s = addr.rpartition(":")
                try:
                    port = int(port_s)
                except ValueError:
                    port = 2083
            else:
                host = addr
                port = 2083
            servers.append({"host": host, "port": port})

    server_name = ui.get("radsec_server_name") or wlan.radsec_server_name

    out: Dict[str, Any] = {
        "enabled":     enabled,
        "server_name": server_name,
        "servers":     servers,
    }
    if ui.get("radsec_ca_cert"):
        out["cacerts"] = [ui["radsec_ca_cert"]]
    if ui.get("radsec_client_cert"):
        out["client_certificate"] = ui["radsec_client_cert"]
    if ui.get("radsec_client_key"):
        out["client_key"] = ui["radsec_client_key"]
    return out


def _build_vlan_fields(wlan: WLANInfo, ui: Dict[str, Any] = None) -> Dict[str, Any]:  # noqa: B006
    vi = wlan.vlan_info
    out: Dict[str, Any] = {}
    ui = ui or {}
    vlan_mode = ui.get("vlan_mode", "")

    if vlan_mode == "untagged":
        out.update({"vlan_enabled": False, "vlan_id": None,
                    "vlan_pooling": False, "vlan_ids": [], "dynamic_vlan": None})

    elif vlan_mode == "tagged":
        pool_ids = ui.get("vlan_pool_ids")
        vlan_id  = ui.get("vlan_id")
        if pool_ids and len(pool_ids) > 1:
            out.update({
                "vlan_enabled": False, "vlan_id": None,
                "vlan_ids":     ",".join(str(v) for v in pool_ids),
                "vlan_pooling": True,  "dynamic_vlan": None,
            })
        elif vlan_id:
            out.update({
                "vlan_enabled": True,  "vlan_id": int(vlan_id),
                "vlan_pooling": False, "vlan_ids": [], "dynamic_vlan": None,
            })
        else:
            out.update({"vlan_enabled": False, "vlan_id": None,
                        "vlan_pooling": False, "vlan_ids": [], "dynamic_vlan": None})

    elif vlan_mode == "dynamic":
        pool = ui.get("vlan_pool") or vi.dynamic_vlan_ids or []
        default_vid = ui.get("default_vlan_id") or vi.default_vlan_id or (
            vi.default_vlan_id_pool[0] if vi.default_vlan_id_pool else 0
        )
        # Use operator-supplied names; fall back to parsed Airespace names; then auto-generate
        vlan_names = ui.get("vlan_names", {})
        vlans_dict = {
            str(vid): vlan_names.get(str(vid),
                       wlan.dynamic_vlan_names.get(str(vid), f"vlan{vid}"))
            for vid in pool
        }
        default_ids = [str(default_vid)] if default_vid else []
        out.update({
            "vlan_enabled": True, "vlan_id": None,
            "dynamic_vlan": {
                "enabled":          True,
                "type":             vi.dynamic_type or "airespace-interface-name",
                "vlans":            vlans_dict,
                "default_vlan_ids": default_ids,
            },
            "vlan_pooling": False, "vlan_ids": [],
        })

    else:
        # No vlan_mode in ui — fall back to parsed source data
        if vi.dynamic_enabled:
            # Use parsed Airespace names or auto-generate
            vlans_dict = {
                str(vid): wlan.dynamic_vlan_names.get(str(vid), f"vlan{vid}")
                for vid in vi.dynamic_vlan_ids
            }
            default_vid_fb = vi.default_vlan_id or (
                vi.default_vlan_id_pool[0] if vi.default_vlan_id_pool else 0
            )
            default_ids = [str(default_vid_fb)] if default_vid_fb else []
            out.update({
                "vlan_enabled": True, "vlan_id": None,
                "dynamic_vlan": {
                    "enabled":          True,
                    "type":             vi.dynamic_type or "airespace-interface-name",
                    "vlans":            vlans_dict,
                    "default_vlan_ids": default_ids,
                },
                "vlan_pooling": False, "vlan_ids": [],
            })
        elif wlan.vlan_pooling and len(vi.vlans) > 1:
            out.update({
                "vlan_enabled": False, "vlan_id": None,
                "vlan_ids":     ",".join(str(v) for v in vi.vlans),
                "vlan_pooling": True,  "dynamic_vlan": None,
            })
        elif vi.vlans:
            try:
                vid = int(vi.vlans[0])
            except (ValueError, TypeError):
                vid = None
            # VLAN 1 is the native/default VLAN in ap.config — treat as untagged in Mist
            effective_vid = None if vid == 1 else vid
            out.update({
                "vlan_enabled": bool(effective_vid),
                "vlan_id": effective_vid,
                "vlan_pooling": False, "vlan_ids": [], "dynamic_vlan": None,
            })
        else:
            out.update({"vlan_enabled": False, "vlan_id": None,
                        "vlan_pooling": False, "vlan_ids": [], "dynamic_vlan": None})
    return out


def _build_qos(access_class: int) -> Dict[str, Any]:
    cls = _QOS_CLASS.get(access_class, "best_effort")
    # overwrite=True whenever source explicitly configured a QoS class (0–3);
    # access_class==4 is the "no override" sentinel (dataclass default).
    overwrite = access_class in _QOS_CLASS
    return {"overwrite": overwrite, "class": cls}


def _build_rate_limits(rate_limit: Dict[str, int]) -> Dict[str, Any]:
    wu = rate_limit.get("wlan_up", 0) or 0
    wd = rate_limit.get("wlan_down", 0) or 0
    cu = rate_limit.get("client_up", 0) or 0
    cd = rate_limit.get("client_down", 0) or 0
    return {
        "wlan_limit_up_enabled":   wu > 0,
        "wlan_limit_up":           wu if wu > 0 else _RL_DEFAULTS["wlan_up"],
        "wlan_limit_down_enabled": wd > 0,
        "wlan_limit_down":         wd if wd > 0 else _RL_DEFAULTS["wlan_down"],
        "client_limit_up_enabled":   cu > 0,
        "client_limit_up":           cu if cu > 0 else _RL_DEFAULTS["client_up"],
        "client_limit_down_enabled": cd > 0,
        "client_limit_down":         cd if cd > 0 else _RL_DEFAULTS["client_down"],
    }


def _akm_to_pairwise(akm_types: List[str], pmf_enabled: bool) -> List[str]:
    """
    Return auth.pairwise list ONLY when WPA3 is involved.

    Rules (from training data):
      WPA2-only PSK / EAP          → [] (API omits pairwise key)
      WPA3 PSK / SAE               → ["wpa3"] or ["wpa3","wpa2-ccmp"]
      WPA2 EAP + PMF (802.11w)     → ["wpa3","wpa2-ccmp"]
    """
    akm_up = {a.upper() for a in akm_types}
    # _extract_akm_types converts underscores to dashes, so match with dashes
    has_wpa2_psk = any("WPA2-PSK" in a or "WPA2_PSK" in a for a in akm_up)
    has_wpa3_psk = any("WPA3-PSK" in a or "WPA3_PSK" in a or "SAE" in a for a in akm_up)
    has_eap      = any("EAP" in a for a in akm_up)

    # Only build pairwise list if WPA3 is involved
    if has_wpa3_psk or (has_eap and pmf_enabled):
        pairwise = ["wpa3"]
        if has_wpa2_psk or has_eap:
            pairwise.append("wpa2-ccmp")
        return pairwise
    return []


def _build_rateset(ratesets: List[Dict[str, Any]], geofence_rssi: Optional[Dict[str, int]] = None) -> Dict[str, Any]:
    if not ratesets:
        return {}
    wlan_compatible = any(
        r in _B_RATES for rs in ratesets for r in rs.get("basic", [])
    )
    result: Dict[str, Any] = {}
    for rs in ratesets:
        band = rs.get("band", "")
        if not band:
            continue
        _min_rssi = (geofence_rssi or {}).get(band, 0) or 0
        if wlan_compatible:
            result[band] = {"template": "compatible", "min_rssi": _min_rssi}
            continue
        basic  = rs.get("basic", [])
        legacy = rs.get("legacy", [])
        all_rates = set(basic) | set(legacy)
        if not all_rates:
            result[band] = {"template": "compatible", "min_rssi": 0}
            continue

        def _rv(r):
            try:
                return float(r)
            except ValueError:
                return 0.0

        min_rate = min(_rv(r) for r in all_rates)
        has_b_anywhere = any(r in _B_RATES for r in all_rates)
        if not has_b_anywhere and min_rate >= 24.0:
            result[band] = {"template": "high-density", "min_rssi": _min_rssi}
        elif not has_b_anywhere:
            legacy_list = _build_legacy_list(basic, legacy)
            if legacy_list:
                result[band] = {"template": "custom", "legacy": legacy_list, "min_rssi": _min_rssi}
            elif all_rates == frozenset({"6", "9", "12", "18", "24", "36", "48", "54"}):
                # Full OFDM set — this is the standard 5GHz compatible profile
                result[band] = {"template": "compatible", "min_rssi": _min_rssi}
            else:
                result[band] = {"template": "no-legacy", "min_rssi": _min_rssi}
        else:
            legacy_list = _build_legacy_list(basic, legacy)
            result[band] = {"template": "custom", "legacy": legacy_list, "min_rssi": _min_rssi}
    return result


def _build_legacy_list(basic: List[str], legacy: List[str]) -> List[str]:
    _FULL_OFDM = frozenset({"6", "9", "12", "18", "24", "36", "48", "54"})
    all_set = set(basic) | set(legacy)
    if all_set == _FULL_OFDM:
        return []

    def _rv(r):
        try:
            return float(r)
        except ValueError:
            return 0.0

    entries = []
    for r in legacy:
        entries.append((_rv(r), r))
    for r in basic:
        entries.append((_rv(r), f"{r}b"))
    entries.sort(key=lambda x: x[0])
    return [e[1] for e in entries]


_BONJOUR_SCOPE = {1: "same_site", 2: "same_map", 4: "mesh"}


def _build_bonjour(wlan: "WLANInfo") -> Dict[str, Any]:
    """Build Mist bonjour object from the WLAN's BonjourGw config."""
    bgw = wlan.bonjour_gw
    if not bgw:
        return {"services": {}, "additional_vlan_ids": ""}

    services: Dict[str, Any] = {}
    for svc_filter in (bgw.get("SvcFilter", []) or []):
        if not isinstance(svc_filter, dict):
            continue
        svc_name = str(svc_filter.get("Service", "") or "").lower()
        if not svc_name:
            continue
        location_mask = int(svc_filter.get("LocationMask", 1) or 1)
        scope = _BONJOUR_SCOPE.get(location_mask, "same_ap")
        services[svc_name] = {
            "disable_local": bool(svc_filter.get("LocalOnly", False)),
            "radius_groups": [],
            "scope": scope,
        }

    # additional_vlan_ids = discovery VLANs beyond the WLAN's own VLANs
    discvr = [str(v) for v in (bgw.get("DscvrVlanIDs", []) or []) if v]
    gw_vlans = {str(v) for v in (bgw.get("VlanIDs", []) or []) if v}
    # include GW VLANs that aren't the primary VLAN (pvid is in wlan.vlan_info.vlans[0])
    primary_vlans = {str(v) for v in wlan.vlan_info.vlans}
    extra_vlans = sorted(set(discvr) | (gw_vlans - primary_vlans), key=lambda x: int(x))
    additional_vlan_ids = ",".join(extra_vlans)

    return {
        "enabled": bool(services),
        "services": services,
        "additional_vlan_ids": additional_vlan_ids,
    }


# Apps that belong to the Mist "all-video-music" aggregate category
_VIDEO_MUSIC_APPS: frozenset = frozenset({
    "amazon-video", "amazon-prime", "apple-audio", "hulu", "netflix",
    "pandora", "vimeo", "twitch", "periscope-stream", "youtube",
    "spotify", "disney-plus", "hbo-go", "espn", "warnermedia",
    "tiktok", "last-fm",
})


def _build_app_limit(app_rate_rules: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Convert AppRateRules (hostname-based) to Mist app_limit.apps dict.

    If a rule maps to 3+ video/music apps, collapse to 'all-video-music'.
    """
    apps: Dict[str, int] = {}
    for rule in app_rate_rules:
        rate = int(rule.get("rate_kbps", 0) or 0)
        if not rate:
            continue
        mapped: set = set()
        for hostname in rule.get("hostnames", []):
            app_key = _HOSTNAME_TO_APP.get(hostname.lower().lstrip("www."))
            if app_key:
                mapped.add(app_key)
        if not mapped:
            continue
        # Collapse to aggregate if all mapped apps are in the video/music category
        if len(mapped) >= 3 and mapped.issubset(_VIDEO_MUSIC_APPS):
            if "all-video-music" not in apps:
                apps["all-video-music"] = rate
        else:
            for app_key in sorted(mapped):
                if app_key not in apps:
                    apps[app_key] = rate
    if apps:
        return {"enabled": True, "apps": apps, "wxtag_ids": {}}
    return {"enabled": False, "apps": {}, "wxtag_ids": {}}


def compare_configs(source: APInfo, deployed_wlans: List[Dict[str, Any]]) -> Dict[str, Any]:
    source_ssids   = {w.ssid for w in source.wlans}
    deployed_ssids = {w.get("ssid", "") for w in deployed_wlans}
    return {
        "matched": sorted(source_ssids & deployed_ssids),
        "missing": sorted(source_ssids - deployed_ssids),
        "extra":   sorted(deployed_ssids - source_ssids),
    }
