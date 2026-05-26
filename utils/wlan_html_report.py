"""
Self-contained HTML table report of all WLANs parsed from an AP support
bundle.  Only enabled features are shown.  Writes to a temp file and
optionally opens it in the default browser.
"""
from __future__ import annotations

import io
import os
import tempfile
import webbrowser
from html import escape as _esc

from typing import Any, Dict, Optional

from parser.ap_config_parser import APInfo, WLANInfo

# ── lookup tables (module-level constants, zero per-call cost) ────────────────
_BAND  = {"24": "2.4 GHz", "5": "5 GHz", "6": "6 GHz"}
_QOS   = {0: "Background", 1: "Best Effort", 2: "Video", 3: "Voice", 4: "Best Effort"}
_AUTH  = {"eap": "802.1X / EAP", "psk": "PSK / WPA",
          "open": "Open", "owe": "OWE (Enhanced Open)"}

# ── CSS (one string constant, never rebuilt) ──────────────────────────────────
_CSS = (
    "*, *::before, *::after{box-sizing:border-box;margin:0;padding:0}"
    "body{font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,"
    "'Helvetica Neue',Arial,sans-serif;background:#fff;color:#111;font-size:14px;"
    "line-height:1.5;padding:40px 32px 80px}"
    ".container{max-width:860px;margin:0 auto}"
    ".page-header{margin-bottom:36px;border-bottom:2px solid #111;padding-bottom:14px}"
    ".page-header h1{font-size:22px;font-weight:700}"
    ".page-header p{font-size:13px;color:#555;margin-top:4px}"
    "section{margin-bottom:40px}"
    "section h2{font-size:15px;font-weight:700;text-transform:uppercase;"
    "letter-spacing:.06em;margin-bottom:10px}"
    "section.wlan-section{border-top:1px solid #ddd;padding-top:28px}"
    "section.wlan-section h3{font-size:17px;font-weight:700;margin-bottom:10px;"
    "display:flex;align-items:baseline;gap:10px}"
    "section.wlan-section.disabled h3{color:#999}"
    "section.wlan-section.disabled table{opacity:.55}"
    ".status{font-size:11px;font-weight:600;text-transform:uppercase;"
    "letter-spacing:.07em;color:#555;border:1px solid #bbb;padding:1px 8px;border-radius:3px}"
    "section.wlan-section.disabled .status{color:#aaa;border-color:#ddd}"
    "table{width:100%;table-layout:fixed;border-collapse:collapse;font-size:13.5px}"
    "th,td{text-align:left;padding:7px 12px;border:1px solid #e0e0e0;vertical-align:top;"
    "word-break:break-word;overflow-wrap:anywhere}"
    "th{width:220px;background:#f7f7f7;color:#333;font-weight:500}"
    "tr:hover td,tr:hover th{background:#fafafa}"
    ".mono{font-family:'SF Mono','Fira Code','Cascadia Code',monospace;font-size:12.5px}"
    # badges used in classification rows / overview table
    ".badge{display:inline-block;font-size:11.5px;font-weight:600;border-radius:3px;"
    "padding:1px 8px;margin:2px 4px 2px 0;vertical-align:middle;white-space:nowrap}"
    ".badge-common{background:#e8f5e9;color:#1b5e20;border:1px solid #a5d6a7}"
    ".badge-uncommon{background:#fff3e0;color:#bf360c;border:1px solid #ffcc80}"
    ".none{color:#aaa;font-style:italic}"
    ".cl-table{table-layout:auto}"
    ".cl-table th:first-child,.cl-table td:first-child{width:200px;white-space:nowrap}"
    ".cl-table th:nth-child(2),.cl-table td:nth-child(2){width:50%}"
    ".warnings-section{background:#fffbea;border:1px solid #f0c040;border-radius:6px;"
    "padding:16px 20px;margin-bottom:32px}"
    ".warnings-section h2{font-size:14px;font-weight:700;text-transform:uppercase;"
    "letter-spacing:.06em;color:#7a5800;margin-bottom:10px}"
    ".warnings-section ul{list-style:none;padding:0;margin:0}"
    ".warnings-section li{font-size:13px;color:#5a3e00;padding:5px 0 5px 24px;"
    "position:relative;border-bottom:1px solid #f0e0a0;line-height:1.5}"
    ".warnings-section li:last-child{border-bottom:none}"
    ".warnings-section li::before{content:'\26A0';position:absolute;left:0;top:5px;"
    "font-size:14px;color:#c07800}"
)

# ── Classification rules ─────────────────────────────────────────────────────
# Each entry is a (predicate, display_label) pair.
# Predicates are evaluated against a WLANInfo object.

def _is_wpa3_sae_transition(w: WLANInfo) -> bool:
    akm_up = {a.upper() for a in w.akm_types}
    return "WPA2-PSK" in akm_up and "WPA3-PSK" in akm_up


def _is_wpa3_eap_transition(w: WLANInfo) -> bool:
    akm_up = {a.upper() for a in w.akm_types}
    return w.auth_type == "eap" and "WPA2-EAP" in akm_up and "WPA3-EAP" in akm_up


_UNCOMMON_RULES = [
    (lambda w: w.radsec.is_configured,                                "RadSec"),
    (lambda w: w.roam_mode.lower() == "okc",                         "OKC Roaming"),
    (lambda w: w.ft_over_ds,                                          "FT over DS"),
    (lambda w: bool(w.nas_id),                                        "NAS Identifier"),
    (lambda w: w.acct_interim_interval > 0,                           "RADIUS Acct Interim Interval"),
    (lambda w: bool(w.role_based_dns),                                "Destination NAT (Role-Based DNS)"),
    (lambda w: bool(w.geofence_rssi),                                 "GeoFence"),
    (lambda w: w.isolation or w.l2_isolation,                         "Client Isolation"),

    (lambda w: w.hidden,                                              "Hidden SSID"),
    (lambda w: w.qos_enabled and w.qos_access_class != 4,            "QoS Override"),
    (lambda w: w.app_qos_enabled,                                     "Application QoS"),
    (lambda w: bool(w.bonjour_gw),                                    "Bonjour Gateway"),
    (lambda w: w.disable_uapsd,                                       "WME APSD disabled"),
    (lambda w: w.block_blacklist_clients,                             "Client Blacklisting"),
    (lambda w: any(v > 0 for v in w.rate_limit.values()),            "Rate Limiting"),
    (lambda w: w.local_ap_key_cache,                                  "Local AP Key Cache"),
    (lambda w: bool(w.app_rate_rules),                                "App Rate Limiting"),
    (lambda w: bool(w.nas_ip),                                        "NAS IP Address"),
    (lambda w: w.multi_psk_enabled,                                   "Multi-PSK (MPSK)"),
    (lambda w: w.mac_auth_enabled,                                    "MAC Authentication"),
    (lambda w: w.coa_enabled,                                         "RADIUS CoA"),
    (lambda w: w.max_idletime != 1800,                                "Non-default Idle Timeout"),
    (lambda w: w.max_sta_allowed not in (0, 512),                     "Max Clients per BSS"),
    (lambda w: w.owe_transition and w.auth_type == "open",            "OWE Transition SSID"),
    (lambda w: w.radius_key_wrap,                                     "RADIUS Key Wrap"),
    (lambda w: w.enable_gcmp256,                                      "GCMP-256 Security"),
    (lambda w: w.enable_beacon_protection,                            "Beacon Protection"),
]

_COMMON_RULES = [
    (lambda w: bool(w.auth_servers),                                  "RADIUS Auth"),
    (lambda w: bool(w.acct_servers),                                  "RADIUS Acct"),
    (lambda w: w.roam_mode.lower() == "11r",                          "Fast BSS Transition (802.11r)"),
    (lambda w: w.pmf_enabled or w.pmf_required,                       "WPA3/PMF"),
    (lambda w: w.mist_vendor_ies_enabled,                             "Mist Vendor IEs"),

    (_is_wpa3_sae_transition,                                         "WPA3 SAE Transition Mode"),
    (_is_wpa3_eap_transition,                                         "WPA3 EAP Transition Mode"),
]


def _classify_wlan(wlan: WLANInfo):
    """Return (common_labels, uncommon_labels) for all active classification rules."""
    common   = [lbl for fn, lbl in _COMMON_RULES   if fn(wlan)]
    uncommon = [lbl for fn, lbl in _UNCOMMON_RULES if fn(wlan)]
    return common, uncommon


# ── public entry point ────────────────────────────────────────────────────────

def generate_html_report(
    ap_info: APInfo,
    open_browser: bool = True,
    secrets: Optional[Dict[str, Any]] = None,
    output_path: Optional[str] = None,
) -> str:
    buf = io.StringIO()
    _write_page(ap_info, buf, secrets=secrets)
    if output_path:
        path = os.path.abspath(output_path)
        parent = os.path.dirname(path)
        if parent:
            os.makedirs(parent, exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(buf.getvalue())
    else:
        fd, path = tempfile.mkstemp(suffix=".html", prefix="mist_wlan_report_")
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(buf.getvalue())
    if open_browser:
        webbrowser.open(f"file://{path}")
    return path


# ── page writer ───────────────────────────────────────────────────────────────

def _write_page(ap: APInfo, out: io.StringIO, secrets: Optional[Dict[str, Any]] = None) -> None:
    W   = out.write
    ap_id = _esc(ap.ap_name or ap.ap_mac or ap.ap_id or "AP", quote=False)
    n     = len(ap.wlans)

    W(f"<!DOCTYPE html><html lang=en><head><meta charset=utf-8>"
      f"<meta name=viewport content='width=device-width,initial-scale=1'>"
      f"<title>WLAN Report \u2014 {ap_id}</title>"
      f"<style>{_CSS}</style></head><body><div class=container>"
      f"<div class=page-header><h1>WLAN Report \u2014 {ap_id}</h1>"
      f"<p>Parsed from ap.config &nbsp;&middot;&nbsp; {n} WLAN(s)</p></div>")

    _write_ap_section(ap, out)
    _write_warnings_section(ap, out, secrets=secrets)
    _write_classification_section(ap, out)
    for wlan in ap.wlans:
        _write_wlan_section(wlan, out)

    W("</div></body></html>")


# ── AP summary ────────────────────────────────────────────────────────────────

def _write_classification_section(ap: APInfo, out: io.StringIO) -> None:
    """Write a compact overview table showing COMMON/UNCOMMON features per WLAN."""
    W   = out.write
    esc = _esc
    enabled = [w for w in ap.wlans if w.enabled]
    if not enabled:
        return

    W("<section><h2>Configuration Classification</h2>"
      "<table class='cl-table'><thead>"
      "<tr>"
      "<th>SSID</th>"
      "<th>Common</th>"
      "<th>Uncommon</th>"
      "</tr></thead><tbody>")

    for wlan in ap.wlans:
        common, uncommon = _classify_wlan(wlan)
        ssid_cell = esc(wlan.ssid, quote=False)
        if not wlan.enabled:
            ssid_cell = f"<span style='color:#aaa'>{ssid_cell}</span>"

        common_cell = (
            "".join(f"<span class='badge badge-common'>{esc(lbl, quote=False)}</span>"
                    for lbl in common)
            or "<span class=none>\u2014</span>"
        )
        uncommon_cell = (
            "".join(f"<span class='badge badge-uncommon'>{esc(lbl, quote=False)}</span>"
                    for lbl in uncommon)
            or "<span class=none>\u2014</span>"
        )
        W(f"<tr><td>{ssid_cell}</td><td>{common_cell}</td><td>{uncommon_cell}</td></tr>")

    W("</tbody></table></section>")


def _write_warnings_section(
    ap: APInfo,
    out: io.StringIO,
    secrets: Optional[Dict[str, Any]] = None,
) -> None:
    W   = out.write
    esc = _esc

    # Secrets-gap warnings: features present in source but absent from secrets file.
    secrets_gaps: list[str] = []
    if secrets is not None:
        has_coa    = bool(secrets.get("coa"))
        has_radsec = bool((secrets.get("radsec") or {}).get("servers"))
        for wlan in ap.wlans:
            if wlan.coa_enabled and not has_coa:
                secrets_gaps.append(
                    f"WLAN \u2018{wlan.ssid}\u2019: CoA is enabled in the source "
                    "but <code>coa</code> is missing from the secrets file \u2014 "
                    "CoA was <strong>not configured</strong> in the target."
                )
            if wlan.radsec.is_configured and not has_radsec:
                secrets_gaps.append(
                    f"WLAN \u2018{wlan.ssid}\u2019: RadSec is enabled in the source "
                    "but <code>radsec.servers</code> is missing from the secrets file \u2014 "
                    "RadSec servers were <strong>not configured</strong> in the target."
                )

    all_warnings = ap.parse_warnings + secrets_gaps
    if not all_warnings:
        return

    W("<div class=warnings-section><h2>Replication Warnings</h2><ul>")
    for w in ap.parse_warnings:
        W(f"<li>{esc(w, quote=False)}</li>")
    for g in secrets_gaps:
        W(f"<li style='color:#7b1600'>{g}</li>")
    W("</ul></div>")


def _write_ap_section(ap: APInfo, out: io.StringIO) -> None:
    W = out.write
    W("<section class=ap-section><h2>AP Summary</h2><table><tbody>")

    def row(label: str, value: str, mono: bool = False) -> None:
        cls = ' class=mono' if mono else ""
        W(f"<tr><th>{label}</th><td{cls}>{value}</td></tr>")

    row("AP",        _esc(ap.ap_name or ap.ap_mac or ap.ap_id or "—", quote=False), mono=True)
    row("Firmware",  _esc(ap.firmware or "unknown", quote=False), mono=True)
    row("WLANs",     f"{len(ap.enabled_wlans)} enabled / {len(ap.wlans)} total")
    row("Mist Edge", "Yes" if ap.mist_edge_enabled else "No")

    for r in ap.radios:
        label  = _BAND.get(r.band, r.band)
        detail = []
        if r.channel:
            detail.append(f"Ch {r.channel}")
        elif r.rrm_channel:
            detail.append(f"Ch {r.rrm_channel} (auto)")
        else:
            detail.append("Auto")
        if r.width:    detail.append(r.width)
        if r.power:    detail.append(f"{r.power} dBm")
        if r.disabled: detail.append("DISABLED")
        row(label, _esc(", ".join(detail) or "—", quote=False))

    W("</tbody></table></section>")


# ── per-WLAN section ─────────────────────────────────────────────────────────

def _write_wlan_section(wlan: WLANInfo, out: io.StringIO) -> None:
    W   = out.write
    vi  = wlan.vlan_info
    rs  = wlan.radsec
    esc = _esc  # local alias — avoids global lookup on every call

    status_cls = "" if wlan.enabled else " disabled"
    status_lbl = "Enabled" if wlan.enabled else "Disabled"
    W(f"<section class='wlan-section{status_cls}'>"
      f"<h3>{esc(wlan.ssid, quote=False)} <span class=status>{status_lbl}</span></h3>"
      f"<table><tbody>")

    def row(label: str, value: str, mono: bool = False) -> None:
        cls = ' class=mono' if mono else ""
        W(f"<tr><th>{label}</th><td{cls}>{value}</td></tr>")

    # bands & auth
    row("Bands",     esc(", ".join(_BAND.get(b, b) for b in wlan.bands), quote=False))
    row("Auth type", esc(_AUTH.get(wlan.auth_type, wlan.auth_type.upper()), quote=False))
    if wlan.akm_types:
        row("AKMs", esc(", ".join(wlan.akm_types), quote=False))
    if wlan.hidden:
        row("Hidden SSID", "Yes &#x2014; not broadcast")

    # VLAN
    if vi.dynamic_enabled:
        row("VLAN mode", "Dynamic")
        row("VLAN type", esc(vi.dynamic_type or "airespace-interface-name", quote=False))
        row("VLAN IDs",  esc(", ".join(str(v) for v in vi.dynamic_vlan_ids), quote=False), mono=True)
        if vi.default_vlan_id:
            row("Default VLAN", str(vi.default_vlan_id))
        if wlan.dynamic_vlan_names:
            row("VLAN name map",
                esc(", ".join(f"{k} \u2192 {v}" for k, v in sorted(wlan.dynamic_vlan_names.items())), quote=False),
                mono=True)
    elif vi.vlans:
        row("VLAN mode", "Pool" if len(vi.vlans) > 1 else "Tagged")
        row("VLAN IDs",  esc(", ".join(vi.vlans), quote=False), mono=True)
    else:
        row("VLAN mode", "Untagged")
    if wlan.vlan_pooling:
        row("VLAN pooling", "Enabled")

    # RADIUS / AAA
    for s in wlan.auth_servers:
        row("Auth server", esc(f"{s.host}:{s.port}", quote=False), mono=True)
    for s in wlan.acct_servers:
        row("Acct server", esc(f"{s.host}:{s.port}", quote=False), mono=True)
    if wlan.acct_interim_interval:
        row("Acct interim interval", f"{wlan.acct_interim_interval} s")
    if wlan.nas_id:
        row("NAS ID", esc(wlan.nas_id, quote=False), mono=True)
    if wlan.nas_ip:
        row("NAS IP", esc(wlan.nas_ip, quote=False), mono=True)
    if wlan.mac_auth_enabled:
        row("MAC authentication", "Enabled")
    if rs.is_configured:
        row("RadSec (RADIUS/TLS)", "Enabled")
        if rs.addrs:
            row("RadSec addresses", esc(", ".join(rs.addrs), quote=False), mono=True)
    if wlan.use_eapol_v1:
        row("EAPOLv1", "Forced (legacy)")
    if wlan.eap_reauth:
        row("EAP reauth", "On session timeout")
    if wlan.multi_psk_enabled:
        count_str = f" ({wlan.multi_psk_count} key(s) provisioned)" if wlan.multi_psk_count else ""
        row("Multi-PSK", f"Enabled{count_str}")
    if wlan.private_wlan:
        row("Private WLAN", "Enabled")

    # PMF
    if wlan.pmf_required:
        row("PMF (802.11w)", "Required")
    elif wlan.pmf_enabled:
        row("PMF (802.11w)", "Enabled")

    # CoA / DM
    if wlan.coa_enabled:
        row("CoA / Disconnect Messages", "Enabled")
        for s in wlan.coa_servers:
            ip   = s.get("Server") or s.get("Hostname") or s.get("ip") or "?"
            port = s.get("LocalPort") or s.get("port") or 3799
            row("CoA server", esc(f"{ip}:{port}", quote=False), mono=True)
    if wlan.coa_cloud_enabled:
        row("Cloud-initiated CoA", "Enabled")

    # Role-based DNS
    for group, dns_ip in (wlan.role_based_dns or {}).items():
        row(f"Role-based DNS ({esc(group, quote=False)})", esc(dns_ip, quote=False), mono=True)

    # Client policy
    if wlan.block_blacklist_clients:   row("Block blacklisted clients", "Yes")
    if wlan.owe_required:              row("OWE required (Enhanced Open)", "Yes")
    if wlan.no_static_ip:              row("Static IPs blocked", "Yes")
    if wlan.limit_probe_response:      row("Limit probe responses", "Yes")
    if wlan.disable_when_gw_unreachable: row("Disable when gateway unreachable", "Yes")
    if wlan.isolation:                 row("Client isolation (L2)", "Enabled")
    if wlan.l2_isolation:              row("Subnet isolation (NetIsolation)", "Enabled")
    if wlan.band_steer:                row("Band steering", "Enabled")

    # Broadcast / multicast
    if wlan.arp_filter:                row("ARP filter", "Enabled")
    if wlan.limit_bcast:               row("Limit broadcast/multicast", "Enabled")
    if wlan.allow_mdns:                row("mDNS allowed", "Yes")
    if wlan.allow_ssdp:                row("SSDP allowed", "Yes")
    if not wlan.allow_ipv6_ndp:        row("IPv6 NDP", "Blocked")

    # QoS / RF
    # AccessClass 4 is the Mist default (no QoS override) — not shown.
    # Any other class is an explicit user configuration.
    if wlan.qos_enabled and wlan.qos_access_class != 4:
        qos_cls = _QOS.get(wlan.qos_access_class, "Best Effort")
        row("QoS class", qos_cls)
    if wlan.disable_wmm:               row("WMM", "Disabled")
    if wlan.disable_uapsd:             row("U-APSD", "Disabled")
    if wlan.dtim_period and wlan.dtim_period != 2:
        row("DTIM period", str(wlan.dtim_period))
    if wlan.max_idletime and wlan.max_idletime != 1800:
        row("Max idle time", f"{wlan.max_idletime} s")
    if wlan.high_density_detected:     row("High-density mode", "Enabled")
    if wlan.eht_supported:             row("Wi-Fi 7 / EHT (802.11be)", "Supported")
    if wlan.hostname_ie:               row("Hostname IE", "Enabled")
    if wlan.app_qos_enabled:           row("App QoS", "Enabled")
    if wlan.roam_mode and wlan.roam_mode.lower() not in ("none", ""):
        row("Roam mode", esc(wlan.roam_mode, quote=False))
    if wlan.geofence_rssi:
        row("Geofence RSSI",
            esc(", ".join(f"{_BAND.get(b, b)}: {r} dBm"
                          for b, r in wlan.geofence_rssi.items()), quote=False))

    # Rate limits
    rl = wlan.rate_limit
    if any(rl.values()):
        for label, key in (("WLAN upload limit",     "wlan_up"),
                           ("WLAN download limit",   "wlan_down"),
                           ("Client upload limit",   "client_up"),
                           ("Client download limit", "client_down")):
            v = rl.get(key, 0)
            row(label, f"{v} kbps" if v else "unlimited")

    # App rate rules
    for i, rule in enumerate(wlan.app_rate_rules, 1):
        hosts = esc(", ".join(rule.get("hostnames", [])), quote=False)
        row(f"App rate rule #{i}", f"{rule.get('rate_kbps', 0)} kbps &#x2014; {hosts}")

    # Rate sets — skip when all bands use the default Compatible template
    # (any B-rate in basic means Mist chose Compatible / allow-all)
    _B = frozenset({"1", "2", "5.5", "11"})
    _is_compatible = any(
        r in _B for rs in wlan.ratesets for r in rs.get("basic", [])
    )
    if not _is_compatible:
        for rs_item in wlan.ratesets:
            band   = _BAND.get(rs_item.get("band", ""), rs_item.get("band", ""))
            basic  = esc(", ".join(rs_item.get("basic",  [])) or "—", quote=False)
            legacy = esc(", ".join(rs_item.get("legacy", [])) or "—", quote=False)
            row(f"Rate set ({band})", f"basic: {basic}  |  legacy: {legacy}", mono=True)

    # Portal / Passpoint
    if wlan.passpoint_enabled: row("Passpoint / Hotspot 2.0", "Enabled")
    if wlan.portal_enabled:    row("Captive portal", "Enabled")

    # Configuration classification
    _common, _uncommon = _classify_wlan(wlan)
    if _common:
        badges = "".join(f"<span class='badge badge-common'>{esc(lbl, quote=False)}</span>" for lbl in _common)
        W(f"<tr><th>Common config</th><td>{badges}</td></tr>")
    if _uncommon:
        badges = "".join(f"<span class='badge badge-uncommon'>{esc(lbl, quote=False)}</span>" for lbl in _uncommon)
        W(f"<tr><th>Uncommon config</th><td>{badges}</td></tr>")

    W("</tbody></table></section>")
