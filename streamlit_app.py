#!/usr/bin/env python3
"""Streamlit UI for the Mist AP Config Replicator."""
from __future__ import annotations

import copy
import csv
import base64
import difflib
import io
import json
import os
import tarfile
import tempfile
import zipfile
from dataclasses import asdict
from pathlib import Path
from typing import Any, Dict, List, Tuple

import streamlit as st

from api.mist_client import MistAPIClient, MistAPIError
from logger.audit_logger import AuditLogger, generate_report
from mapper.config_mapper import ConfigMapper
from parser.ap_config_parser import APConfigParser, APInfo, RadiusServerInfo
from parser.archive_extractor import ArchiveExtractor


APP_ROOT = Path(__file__).resolve().parent
BRAND_ASSET_DIR = APP_ROOT / "macos" / "generated_assets"
BRAND_ICON_PATH = BRAND_ASSET_DIR / "mist.iconset" / "icon_128x128.png"
BRAND_BACKGROUND_PATH = BRAND_ASSET_DIR / "dmg_background.png"


def _radius_server_from_dict(data: Dict[str, Any]) -> RadiusServerInfo:
    return RadiusServerInfo(
        host=str(data.get("host", "") or ""),
        port=int(data.get("port", 1812) or 1812),
    )


def _radio_from_dict(data: Dict[str, Any]) -> Any:
    from parser.ap_config_parser import RadioInfo

    return RadioInfo(
        band=str(data.get("band", "") or ""),
        band_label=str(data.get("band_label", "") or ""),
        channel=int(data.get("channel", 0) or 0),
        rrm_channel=int(data.get("rrm_channel", 0) or 0),
        width=str(data.get("width", "") or ""),
        power=int(data.get("power", 0) or 0),
        disabled=bool(data.get("disabled", False)),
    )


def _wlan_from_dict(data: Dict[str, Any]) -> Any:
    from parser.ap_config_parser import RadSecInfo, VLANInfo, WLANInfo

    wlan = WLANInfo(
        ssid=str(data.get("ssid", "") or ""),
        wlan_id=str(data.get("wlan_id", "") or ""),
        auth_type=str(data.get("auth_type", "open") or "open"),
        bands=list(data.get("bands", []) or []),
        hidden=bool(data.get("hidden", False)),
        enabled=bool(data.get("enabled", True)),
        isolation=bool(data.get("isolation", False)),
        l2_isolation=bool(data.get("l2_isolation", False)),
        akm_types=list(data.get("akm_types", []) or []),
        acct_interim_interval=int(data.get("acct_interim_interval", 0) or 0),
        roam_mode=str(data.get("roam_mode", "none") or "none"),
        mac_auth_enabled=bool(data.get("mac_auth_enabled", False)),
        rate_limit=dict(data.get("rate_limit", {}) or {}),
        nas_id=str(data.get("nas_id", "") or ""),
        nas_ip=str(data.get("nas_ip", "") or ""),
        pmf_enabled=bool(data.get("pmf_enabled", False)),
        pmf_required=bool(data.get("pmf_required", False)),
        arp_filter=bool(data.get("arp_filter", False)),
        limit_bcast=bool(data.get("limit_bcast", False)),
        allow_mdns=bool(data.get("allow_mdns", False)),
        allow_ssdp=bool(data.get("allow_ssdp", False)),
        allow_ipv6_ndp=bool(data.get("allow_ipv6_ndp", True)),
        qos_access_class=int(data.get("qos_access_class", 4) or 4),
        disable_wmm=bool(data.get("disable_wmm", False)),
        disable_uapsd=bool(data.get("disable_uapsd", False)),
        dtim_period=int(data.get("dtim_period", 2) or 2),
        max_idletime=int(data.get("max_idletime", 1800) or 1800),
        hostname_ie=bool(data.get("hostname_ie", False)),
        no_static_ip=bool(data.get("no_static_ip", False)),
        band_steer=bool(data.get("band_steer", False)),
        vlan_pooling=bool(data.get("vlan_pooling", False)),
        owe_required=bool(data.get("owe_required", False)),
        owe_transition=bool(data.get("owe_transition", False)),
        owe_other_ssid=str(data.get("owe_other_ssid", "") or ""),
        radsec_server_name=str(data.get("radsec_server_name", "") or ""),
        ratesets=list(data.get("ratesets", []) or []),
        app_rate_rules=list(data.get("app_rate_rules", []) or []),
        eht_supported=bool(data.get("eht_supported", False)),
        disable_when_gw_unreachable=bool(data.get("disable_when_gw_unreachable", False)),
        geofence_rssi=dict(data.get("geofence_rssi", {}) or {}),
        pairwise_ciphers=list(data.get("pairwise_ciphers", []) or []),
        wep_key_idx=int(data.get("wep_key_idx", 1) or 1),
        wep_key_count=int(data.get("wep_key_count", 0) or 0),
        ft_over_ds=bool(data.get("ft_over_ds", False)),
        qos_enabled=bool(data.get("qos_enabled", False)),
        local_ap_key_cache=bool(data.get("local_ap_key_cache", False)),
        max_sta_allowed=int(data.get("max_sta_allowed", 0) or 0),
        ucast_disassoc_on_bss_down=bool(data.get("ucast_disassoc_on_bss_down", False)),
        mist_vendor_ies_enabled=bool(data.get("mist_vendor_ies_enabled", False)),
        radius_key_wrap=bool(data.get("radius_key_wrap", False)),
        bonjour_gw=dict(data.get("bonjour_gw", {}) or {}),
        role_based_dns=dict(data.get("role_based_dns", {}) or {}),
        coa_enabled=bool(data.get("coa_enabled", False)),
        coa_cloud_enabled=bool(data.get("coa_cloud_enabled", False)),
        coa_servers=list(data.get("coa_servers", []) or []),
        use_eapol_v1=bool(data.get("use_eapol_v1", False)),
        eap_reauth=bool(data.get("eap_reauth", False)),
        multi_psk_enabled=bool(data.get("multi_psk_enabled", False)),
        multi_psk_count=int(data.get("multi_psk_count", 0) or 0),
        private_wlan=bool(data.get("private_wlan", False)),
        enable_beacon_protection=bool(data.get("enable_beacon_protection", False)),
        enable_gcmp256=bool(data.get("enable_gcmp256", False)),
        block_blacklist_clients=bool(data.get("block_blacklist_clients", False)),
        passpoint_enabled=bool(data.get("passpoint_enabled", False)),
        portal_enabled=bool(data.get("portal_enabled", False)),
        limit_probe_response=bool(data.get("limit_probe_response", False)),
        high_density_detected=bool(data.get("high_density_detected", False)),
        dynamic_psk_enabled=bool(data.get("dynamic_psk_enabled", False)),
        dynamic_psk_source=str(data.get("dynamic_psk_source", "local") or "local"),
        dynamic_psk_private_wlan=bool(data.get("dynamic_psk_private_wlan", False)),
        dynamic_psk_default_key_enabled=bool(data.get("dynamic_psk_default_key_enabled", False)),
        dynamic_psk_default_vlan_id=int(data.get("dynamic_psk_default_vlan_id", 0) or 0),
        airwatch_enabled=bool(data.get("airwatch_enabled", False)),
        airwatch_console_url=str(data.get("airwatch_console_url", "") or ""),
        dynamic_vlan_names=dict(data.get("dynamic_vlan_names", {}) or {}),
    )
    wlan.auth_servers = [_radius_server_from_dict(s) for s in data.get("auth_servers", []) or []]
    wlan.acct_servers = [_radius_server_from_dict(s) for s in data.get("acct_servers", []) or []]
    radsec = data.get("radsec", {}) or {}
    wlan.radsec = RadSecInfo(enabled=bool(radsec.get("enabled", False)), addrs=list(radsec.get("addrs", []) or []))
    vlan = data.get("vlan_info", {}) or {}
    wlan.vlan_info = VLANInfo(
        vlans=list(vlan.get("vlans", []) or []),
        dynamic_enabled=bool(vlan.get("dynamic_enabled", False)),
        dynamic_type=str(vlan.get("dynamic_type", "") or ""),
        dynamic_vlan_ids=list(vlan.get("dynamic_vlan_ids", []) or []),
        default_vlan_id=int(vlan.get("default_vlan_id", 0) or 0),
        vlan_id_pools=list(vlan.get("vlan_id_pools", []) or []),
        default_vlan_id_pool=list(vlan.get("default_vlan_id_pool", []) or []),
    )
    return wlan


def _apinfo_from_dict(data: Dict[str, Any]) -> APInfo:
    ap = APInfo(
        ap_id=str(data.get("ap_id", "") or ""),
        ap_mac=str(data.get("ap_mac", "") or ""),
        ap_name=str(data.get("ap_name", "") or ""),
        ap_model=str(data.get("ap_model", "") or ""),
        firmware=str(data.get("firmware", "") or ""),
        org_id=str(data.get("org_id", "") or ""),
        site_id=str(data.get("site_id", "") or ""),
        country=str(data.get("country", "") or ""),
        mist_edge_enabled=bool(data.get("mist_edge_enabled", False)),
        mist_edge_cluster=str(data.get("mist_edge_cluster", "") or ""),
        source_file=str(data.get("source_file", "") or ""),
        parse_warnings=list(data.get("parse_warnings", []) or []),
    )
    ap.radios = [_radio_from_dict(r) for r in data.get("radios", []) or []]
    ap.wlans = [_wlan_from_dict(w) for w in data.get("wlans", []) or []]
    return ap


def _session_blob(parsed_ap: APInfo, editable_ap: APInfo, user_inputs: Dict[str, Any], deploy_settings: Dict[str, Any]) -> str:
    return json.dumps(
        {
            "version": 1,
            "parsed_ap": asdict(parsed_ap),
            "editable_ap": asdict(editable_ap),
            "user_inputs": user_inputs,
            "deploy_settings": deploy_settings,
        },
        indent=2,
    )


def _load_session_blob(raw: bytes) -> Tuple[APInfo, APInfo, Dict[str, Any], Dict[str, Any]]:
    data = json.loads(raw.decode("utf-8"))
    return (
        _apinfo_from_dict(data.get("parsed_ap", {}) or {}),
        _apinfo_from_dict(data.get("editable_ap", {}) or {}),
        data.get("user_inputs", {"wlans": {}}) or {"wlans": {}},
        data.get("deploy_settings", {}) or {},
    )


def _run_mist_preflight(token: str, org_id: str, site_id: str, region: str) -> Dict[str, Any]:
    client = MistAPIClient(api_token=token, org_id=org_id, site_id=site_id, region=region, dry_run=True)
    identity = client.get_self()
    org = client.get_org()
    site = client.get_site()
    devices = client.get_site_devices()
    wlans = client.get_site_wlans()
    return {
        "identity": identity,
        "org": org,
        "site": site,
        "device_count": len(devices),
        "existing_wlan_count": len(wlans),
    }


def _data_uri(path: Path) -> str | None:
    if not path.exists():
        return None
    encoded = base64.b64encode(path.read_bytes()).decode("ascii")
    return f"data:image/png;base64,{encoded}"


def _render_app_chrome() -> None:
    st.markdown(
        """
        <style>
            .stApp {
                background:
                    radial-gradient(circle at top left, rgba(102, 224, 255, 0.08), transparent 22%),
                    linear-gradient(180deg, #f7fbff 0%, #eef5fb 100%);
            }
            .block-container {
                padding-top: 1.2rem;
                padding-bottom: 3rem;
            }
            [data-testid="stMetric"] {
                background: rgba(255, 255, 255, 0.82);
                border: 1px solid rgba(18, 58, 96, 0.08);
                border-radius: 18px;
                padding: 0.9rem 1rem;
                box-shadow: 0 10px 24px rgba(14, 35, 58, 0.06);
            }
            [data-testid="stFileUploader"],
            [data-testid="stExpander"],
            [data-testid="stForm"] {
                background: rgba(255, 255, 255, 0.8);
                border: 1px solid rgba(18, 58, 96, 0.08);
                border-radius: 20px;
                box-shadow: 0 10px 24px rgba(14, 35, 58, 0.05);
            }
            [data-testid="stFileUploader"] {
                padding: 0.4rem 0.6rem;
            }
            [data-testid="stExpander"] {
                overflow: hidden;
            }
            .stButton > button,
            .stDownloadButton > button {
                border-radius: 999px;
                border: 1px solid rgba(21, 72, 122, 0.14);
                box-shadow: 0 8px 18px rgba(14, 35, 58, 0.08);
            }
            .stButton > button[kind="primary"] {
                background: linear-gradient(135deg, #0f5ea8 0%, #123f70 100%);
                border-color: rgba(7, 45, 82, 0.4);
            }
            h3 {
                margin-top: 1.2rem;
                color: #123252;
            }
            [data-testid="stAlert"] {
                border-radius: 18px;
            }
            @media (max-width: 900px) {
                .block-container {
                    padding-top: 0.8rem;
                    padding-left: 0.9rem;
                    padding-right: 0.9rem;
                    padding-bottom: 2rem;
                }
                [data-testid="stMetric"],
                [data-testid="stFileUploader"],
                [data-testid="stExpander"],
                [data-testid="stForm"] {
                    border-radius: 16px;
                }
            }
            @media (max-width: 640px) {
                .block-container {
                    padding-top: 0.55rem;
                    padding-left: 0.7rem;
                    padding-right: 0.7rem;
                }
                p, li, label, [data-testid="stMarkdownContainer"] {
                    line-height: 1.42;
                }
                h3 {
                    margin-top: 0.9rem;
                    font-size: 1.1rem;
                }
            }
        </style>
        """,
        unsafe_allow_html=True,
    )


def _render_brand_header() -> None:
    icon_uri = _data_uri(BRAND_ICON_PATH)
    st.markdown(
        f"""
        <style>
            .mist-brand-shell {{
                margin: 0.25rem 0 1.25rem 0;
                border-radius: 28px;
                overflow: hidden;
                border: 1px solid rgba(128, 226, 255, 0.2);
                box-shadow: 0 18px 44px rgba(5, 10, 20, 0.18);
                background:
                    radial-gradient(circle at top left, rgba(100, 224, 255, 0.22), transparent 32%),
                    radial-gradient(circle at bottom right, rgba(104, 242, 176, 0.18), transparent 30%),
                    linear-gradient(135deg, #09111f 0%, #10233f 52%, #17365f 100%);
            }}
            .mist-brand-header {{
                display: flex;
                align-items: center;
                gap: 1.25rem;
                padding: 1.4rem 1.5rem 0.8rem 1.5rem;
                flex-wrap: wrap;
            }}
            .mist-brand-copy {{
                flex: 1 1 24rem;
                min-width: 0;
            }}
            .mist-brand-title {{
                margin: 0;
                display: flex;
                flex-direction: column;
                gap: 0.05rem;
                font-size: clamp(1.7rem, 3.4vw, 2.7rem);
                line-height: 0.98;
                font-weight: 800;
                letter-spacing: -0.04em;
                color: #f6fbff;
            }}
            .mist-brand-title span {{
                display: block;
                color: #f6fbff;
            }}
            .mist-brand-caption {{
                margin: 0.55rem 0 0 0;
                font-size: 1rem;
                line-height: 1.5;
                color: rgba(230, 243, 255, 0.9);
                max-width: 42rem;
            }}
            .mist-brand-icon {{
                width: clamp(80px, 11vw, 120px);
                height: clamp(80px, 11vw, 120px);
                border-radius: 22px;
                flex: 0 0 auto;
                box-shadow: 0 12px 28px rgba(2, 6, 18, 0.28);
            }}
            .mist-brand-banner {{
                padding: 0 1.5rem 1.5rem 1.5rem;
            }}
            .mist-brand-callout {{
                display: inline-block;
                max-width: 42rem;
                border-radius: 22px;
                padding: 0.95rem 1.1rem;
                background: rgba(9, 20, 38, 0.42);
                border: 1px solid rgba(128, 226, 255, 0.2);
                color: rgba(230, 243, 255, 0.94);
                line-height: 1.45;
                backdrop-filter: blur(6px);
            }}
            .mist-brand-callout strong {{
                display: block;
                margin-bottom: 0.35rem;
                font-size: 1.02rem;
                color: #f6fbff;
            }}
        </style>
        <div class="mist-brand-shell">
            <div class="mist-brand-header">
                {f'<img src="{icon_uri}" alt="Mist AP Replicator logo" class="mist-brand-icon" />' if icon_uri else ''}
                <div class="mist-brand-copy">
                    <div class="mist-brand-title"><span>Mist AP</span><span>Replicator</span></div>
                    <p class="mist-brand-caption">Upload, edit, preview, and deploy Mist WLANs.</p>
                </div>
            </div>
            <div class="mist-brand-banner">
                <div class="mist-brand-callout">
                    <strong>Built for fast AP-to-Mist migration</strong>
                    Parse configs, adjust WLAN fields, and ship payloads from one desktop workflow.
                </div>
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )
    return

    st.title("Mist AP Replicator")
    st.caption("Upload an AP config or support bundle, edit WLANs, preview payloads, and deploy them to Mist.")


def _render_diff_view(source_ap: APInfo, current_ap: APInfo, payloads: List[Dict[str, Any]]) -> None:
    st.subheader("Source vs generated diff")
    diff_mode = st.radio(
        "Comparison view",
        ["Changed fields only", "All fields"],
        horizontal=True,
        key="diff_mode",
    )
    show_raw_diff = st.checkbox("Show raw unified diff", value=False, key="show_raw_diff")
    source_by_ssid = {w.ssid: w for w in source_ap.wlans}
    current_by_ssid = {w.ssid: w for w in current_ap.wlans}
    for payload in payloads:
        ssid = payload.get("ssid", "unnamed WLAN")
        source_wlan = source_by_ssid.get(ssid)
        current_wlan = current_by_ssid.get(ssid)
        summary_rows = [
            {"field": "SSID", "source": getattr(source_wlan, "ssid", ""), "edited": getattr(current_wlan, "ssid", ""), "payload": payload.get("ssid", "")},
            {"field": "Enabled", "source": getattr(source_wlan, "enabled", ""), "edited": getattr(current_wlan, "enabled", ""), "payload": payload.get("enabled", "")},
            {"field": "Hidden", "source": getattr(source_wlan, "hidden", ""), "edited": getattr(current_wlan, "hidden", ""), "payload": payload.get("hide_ssid", "")},
            {"field": "Bands", "source": ", ".join(getattr(source_wlan, "bands", []) or []), "edited": ", ".join(getattr(current_wlan, "bands", []) or []), "payload": ", ".join(payload.get("bands", []) or [])},
            {"field": "Auth type", "source": getattr(source_wlan, "auth_type", ""), "edited": getattr(current_wlan, "auth_type", ""), "payload": (payload.get("auth", {}) or {}).get("type", "")},
            {"field": "Roam mode", "source": getattr(source_wlan, "roam_mode", ""), "edited": getattr(current_wlan, "roam_mode", ""), "payload": payload.get("roam_mode", "")},
            {"field": "NAS ID", "source": getattr(source_wlan, "nas_id", ""), "edited": getattr(current_wlan, "nas_id", ""), "payload": payload.get("auth_servers_nas_id", "")},
            {"field": "NAS IP", "source": getattr(source_wlan, "nas_ip", ""), "edited": getattr(current_wlan, "nas_ip", ""), "payload": payload.get("auth_servers_nas_ip", "")},
            {"field": "Auth servers", "source": len(getattr(source_wlan, "auth_servers", []) or []), "edited": len(getattr(current_wlan, "auth_servers", []) or []), "payload": len(payload.get("auth_servers", []) or [])},
            {"field": "Acct servers", "source": len(getattr(source_wlan, "acct_servers", []) or []), "edited": len(getattr(current_wlan, "acct_servers", []) or []), "payload": len(payload.get("acct_servers", []) or [])},
            {"field": "CoA servers", "source": len(getattr(source_wlan, "coa_servers", []) or []), "edited": len(getattr(current_wlan, "coa_servers", []) or []), "payload": len(payload.get("coa_servers", []) or [])},
            {"field": "VLAN enabled", "source": bool(getattr(source_wlan, "vlan_info", None) and getattr(source_wlan.vlan_info, "vlans", [])), "edited": bool(getattr(current_wlan, "vlan_info", None) and getattr(current_wlan.vlan_info, "vlans", [])), "payload": payload.get("vlan_enabled", "")},
            {"field": "VLAN ID", "source": ", ".join(getattr(getattr(source_wlan, "vlan_info", None), "vlans", []) or []), "edited": ", ".join(getattr(getattr(current_wlan, "vlan_info", None), "vlans", []) or []), "payload": json.dumps(payload.get("dynamic_vlan", {}) or payload.get("vlan_id", ""), sort_keys=True)},
        ]
        if diff_mode == "Changed fields only":
            summary_rows = [row for row in summary_rows if len({str(row["source"]), str(row["edited"]), str(row["payload"])}) > 1]
        if not summary_rows:
            summary_rows = [{"field": "No changed fields", "source": "", "edited": "", "payload": ""}]
        summary_rows = [
            {
                "field": str(row["field"]),
                "source": str(row["source"]),
                "edited": str(row["edited"]),
                "payload": str(row["payload"]),
            }
            for row in summary_rows
        ]
        with st.expander(f"Summary: {ssid}", expanded=False):
            st.dataframe(summary_rows, width="stretch", hide_index=True)
        left = json.dumps(asdict(source_wlan), indent=2, sort_keys=True) if source_wlan else "{}"
        right = json.dumps(payload, indent=2, sort_keys=True)
        diff = "\n".join(
            difflib.unified_diff(
                left.splitlines(),
                right.splitlines(),
                fromfile=f"source::{ssid}",
                tofile=f"payload::{ssid}",
                lineterm="",
            )
        )
        if show_raw_diff:
            with st.expander(f"Diff: {ssid}", expanded=False):
                if diff:
                    st.code(diff, language="diff")
                else:
                    st.info("No diff between source WLAN snapshot and generated payload view.")


def _current_deploy_settings() -> Dict[str, Any]:
    return {
        "org_id": st.session_state.get("deploy_org_id", ""),
        "site_id": st.session_state.get("deploy_site_id", ""),
        "region": st.session_state.get("deploy_region", "global"),
        "dry_run": bool(st.session_state.get("deploy_dry_run", False)),
    }


def _apply_deploy_settings(settings: Dict[str, Any]) -> None:
    if not settings:
        return
    st.session_state["deploy_org_id"] = settings.get("org_id", "")
    st.session_state["deploy_site_id"] = settings.get("site_id", "")
    st.session_state["deploy_region"] = settings.get("region", "global")
    st.session_state["deploy_dry_run"] = bool(settings.get("dry_run", False))


def _deploy_results_json(results: List[Dict[str, Any]]) -> str:
    return json.dumps(results, indent=2)


def _deploy_results_csv(results: List[Dict[str, Any]]) -> str:
    output = io.StringIO()
    fieldnames = ["ssid", "action", "status", "wlan_id", "message"]
    writer = csv.DictWriter(output, fieldnames=fieldnames)
    writer.writeheader()
    for row in results:
        writer.writerow({name: row.get(name, "") for name in fieldnames})
    return output.getvalue()


def _full_export_bundle(
    parsed_ap: APInfo,
    editable_ap: APInfo,
    user_inputs: Dict[str, Any],
    deploy_settings: Dict[str, Any],
    payloads: List[Dict[str, Any]],
    validation_errors: List[str],
    validation_warnings: List[str],
    deploy_results: List[Dict[str, Any]],
    audit_log: str | None,
) -> bytes:
    bundle = io.BytesIO()
    with zipfile.ZipFile(bundle, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("session/session.json", _session_blob(parsed_ap, editable_ap, user_inputs, deploy_settings))
        archive.writestr("session/parsed_ap.json", json.dumps(asdict(parsed_ap), indent=2))
        archive.writestr("session/editable_ap.json", json.dumps(asdict(editable_ap), indent=2))
        archive.writestr("session/user_inputs.json", json.dumps(user_inputs, indent=2))
        archive.writestr("payloads/generated_wlans.json", json.dumps(payloads, indent=2))
        archive.writestr(
            "validation/validation.json",
            json.dumps({"errors": validation_errors, "warnings": validation_warnings}, indent=2),
        )
        archive.writestr("deploy/deploy_settings.json", json.dumps(deploy_settings, indent=2))
        archive.writestr("deploy/deploy_results.json", _deploy_results_json(deploy_results))
        archive.writestr("deploy/deploy_results.csv", _deploy_results_csv(deploy_results))
        archive.writestr(
            "README.txt",
            "Mist AP Replicator export bundle\n"
            "\n"
            "This archive contains the parsed source config, current edited state, generated Mist payloads,\n"
            "validation output, deploy settings without API token, and deploy results.\n",
        )
        if audit_log and Path(audit_log).exists():
            archive.writestr("audit/audit_report.md", generate_report(audit_log))
            archive.writestr("audit/audit_log.jsonl", Path(audit_log).read_text(encoding="utf-8"))
    return bundle.getvalue()


def _ssid_inputs(user_inputs: Dict[str, Any], ssid: str) -> Dict[str, Any]:
    return user_inputs.setdefault("wlans", {}).setdefault(ssid, {"vlan_mode": "untagged"})


def _sync_widget_state(ap_info: APInfo, user_inputs: Dict[str, Any]) -> None:
    for idx, wlan in enumerate(ap_info.wlans):
        per_wlan = _ssid_inputs(user_inputs, wlan.ssid)
        st.session_state[f"enabled_{idx}"] = wlan.enabled
        st.session_state[f"hidden_{idx}"] = wlan.hidden
        st.session_state[f"band_steer_{idx}"] = wlan.band_steer
        st.session_state[f"ssid_{idx}"] = wlan.ssid
        st.session_state[f"auth_{idx}"] = wlan.auth_type
        st.session_state[f"bands_{idx}"] = list(wlan.bands or ["24", "5"])
        st.session_state[f"roam_{idx}"] = wlan.roam_mode if wlan.roam_mode in {"none", "11r"} else "none"
        st.session_state[f"iso_{idx}"] = wlan.isolation
        st.session_state[f"l2_iso_{idx}"] = wlan.l2_isolation
        st.session_state[f"mac_auth_{idx}"] = wlan.mac_auth_enabled
        st.session_state[f"pmf_en_{idx}"] = wlan.pmf_enabled
        st.session_state[f"pmf_req_{idx}"] = wlan.pmf_required
        st.session_state[f"acct_int_{idx}"] = int(wlan.acct_interim_interval or 0)
        st.session_state[f"nas_id_{idx}"] = wlan.nas_id
        st.session_state[f"nas_ip_{idx}"] = wlan.nas_ip

        vlan_mode = per_wlan.get("vlan_mode", _vlan_mode_for(wlan))
        st.session_state[f"vlan_mode_{idx}"] = vlan_mode
        if vlan_mode == "tagged":
            tagged_id = int(per_wlan.get("vlan_id", 0) or 0)
            if not tagged_id and wlan.vlan_info.vlans:
                try:
                    tagged_id = int(wlan.vlan_info.vlans[0])
                except ValueError:
                    tagged_id = 0
            st.session_state[f"tagged_id_{idx}"] = tagged_id
            pool_ids = per_wlan.get("vlan_pool_ids", _parse_int_list(",".join(wlan.vlan_info.vlans[1:] if len(wlan.vlan_info.vlans) > 1 else [])))
            st.session_state[f"tagged_pool_{idx}"] = ",".join(str(value) for value in pool_ids)
        if vlan_mode == "dynamic":
            st.session_state[f"dyn_pool_{idx}"] = ",".join(str(v) for v in per_wlan.get("vlan_pool", wlan.vlan_info.dynamic_vlan_ids or []))
            st.session_state[f"dyn_default_{idx}"] = int(per_wlan.get("default_vlan_id", wlan.vlan_info.default_vlan_id or 0) or 0)

        st.session_state[f"psk_{idx}"] = per_wlan.get("psk", "")

        auth_servers = per_wlan.get("auth_servers", _seed_radius_servers(wlan.auth_servers, 1812))
        st.session_state[f"auth_servers_{idx}_count"] = len(auth_servers)
        for server_idx, server in enumerate(auth_servers):
            st.session_state[f"auth_servers_{idx}_host_{server_idx}"] = server.get("host", "")
            st.session_state[f"auth_servers_{idx}_port_{server_idx}"] = int(server.get("port", 1812) or 1812)
            st.session_state[f"auth_servers_{idx}_secret_{server_idx}"] = server.get("secret", "")

        acct_servers = per_wlan.get("acct_servers", _seed_radius_servers(wlan.acct_servers, 1813))
        st.session_state[f"acct_servers_{idx}_count"] = len(acct_servers)
        for server_idx, server in enumerate(acct_servers):
            st.session_state[f"acct_servers_{idx}_host_{server_idx}"] = server.get("host", "")
            st.session_state[f"acct_servers_{idx}_port_{server_idx}"] = int(server.get("port", 1813) or 1813)
            st.session_state[f"acct_servers_{idx}_secret_{server_idx}"] = server.get("secret", "")

        coa_servers = per_wlan.get("coa_servers", _seed_coa_servers(wlan.coa_servers))
        st.session_state[f"coa_servers_{idx}_count"] = len(coa_servers)
        for server_idx, server in enumerate(coa_servers):
            st.session_state[f"coa_servers_{idx}_ip_{server_idx}"] = server.get("ip", "")
            st.session_state[f"coa_servers_{idx}_port_{server_idx}"] = int(server.get("port", 3799) or 3799)
            st.session_state[f"coa_servers_{idx}_secret_{server_idx}"] = server.get("secret", "")
            st.session_state[f"coa_servers_{idx}_enabled_{server_idx}"] = bool(server.get("enabled", True))
            st.session_state[f"coa_servers_{idx}_disable_ts_{server_idx}"] = bool(server.get("disable_event_timestamp_check", False))


def _apply_bulk_actions(ap_info: APInfo, user_inputs: Dict[str, Any]) -> None:
    st.subheader("Bulk actions")
    ssids = [wlan.ssid for wlan in ap_info.wlans]
    target_ssids = st.multiselect(
        "Target SSIDs",
        ssids,
        key="bulk_targets",
        help="Select one or more WLANs to update together.",
    )
    quick1, quick2, quick3 = st.columns(3)
    enabled_action = quick1.selectbox("Enabled state", ["no change", "enable", "disable"], key="bulk_enabled_action")
    hidden_action = quick2.selectbox("Hidden state", ["no change", "show", "hide"], key="bulk_hidden_action")
    band_choices = quick3.multiselect("Replace bands", ["24", "5", "6"], key="bulk_bands_action")

    copy_source = st.selectbox("Copy settings from source WLAN", [""] + ssids, key="bulk_copy_source")
    copy1, copy2, copy3, copy4 = st.columns(4)
    copy_auth = copy1.checkbox("Auth + roam", value=True, key="bulk_copy_auth")
    copy_nas = copy2.checkbox("NAS ID/IP", value=False, key="bulk_copy_nas")
    copy_vlan = copy3.checkbox("VLAN mode", value=True, key="bulk_copy_vlan")
    copy_psk = copy4.checkbox("PSK", value=False, key="bulk_copy_psk")
    copy5, copy6, copy7 = st.columns(3)
    copy_auth_servers = copy5.checkbox("Auth servers", value=True, key="bulk_copy_auth_servers")
    copy_acct_servers = copy6.checkbox("Acct servers", value=True, key="bulk_copy_acct_servers")
    copy_coa_servers = copy7.checkbox("CoA servers", value=True, key="bulk_copy_coa_servers")

    act1, act2 = st.columns(2)
    apply_quick = act1.button("Apply bulk field updates")
    apply_copy = act2.button("Copy selected settings to targets")

    if not apply_quick and not apply_copy:
        return
    if not target_ssids:
        st.error("Select at least one target SSID for bulk actions.")
        return

    updated_ap = copy.deepcopy(ap_info)
    updated_inputs = copy.deepcopy(user_inputs)
    by_ssid = {wlan.ssid: wlan for wlan in updated_ap.wlans}

    if apply_quick:
        for ssid in target_ssids:
            wlan = by_ssid.get(ssid)
            if not wlan:
                continue
            if enabled_action == "enable":
                wlan.enabled = True
            elif enabled_action == "disable":
                wlan.enabled = False
            if hidden_action == "show":
                wlan.hidden = False
            elif hidden_action == "hide":
                wlan.hidden = True
            if band_choices:
                wlan.bands = list(band_choices)

    if apply_copy:
        if not copy_source:
            st.error("Choose a source WLAN before copying settings.")
            return
        source_wlan = by_ssid.get(copy_source)
        if not source_wlan:
            st.error("The selected source WLAN no longer exists in the current session.")
            return
        source_inputs = copy.deepcopy(_ssid_inputs(updated_inputs, copy_source))
        for ssid in target_ssids:
            if ssid == copy_source:
                continue
            target_wlan = by_ssid.get(ssid)
            if not target_wlan:
                continue
            target_inputs = _ssid_inputs(updated_inputs, ssid)
            if copy_auth:
                target_wlan.auth_type = source_wlan.auth_type
                target_wlan.roam_mode = source_wlan.roam_mode
                target_wlan.bands = list(source_wlan.bands)
                target_wlan.band_steer = source_wlan.band_steer
            if copy_nas:
                target_wlan.nas_id = source_wlan.nas_id
                target_wlan.nas_ip = source_wlan.nas_ip
            if copy_vlan:
                target_wlan.vlan_info = copy.deepcopy(source_wlan.vlan_info)
                target_wlan.vlan_pooling = source_wlan.vlan_pooling
                for field in ("vlan_mode", "vlan_id", "vlan_pool_ids", "vlan_pool", "default_vlan_id"):
                    if field in source_inputs:
                        target_inputs[field] = copy.deepcopy(source_inputs[field])
                    else:
                        target_inputs.pop(field, None)
                target_inputs.setdefault("vlan_mode", _vlan_mode_for(source_wlan))
            if copy_auth_servers:
                target_wlan.auth_servers = copy.deepcopy(source_wlan.auth_servers)
                target_inputs["auth_servers"] = copy.deepcopy(source_inputs.get("auth_servers", _seed_radius_servers(source_wlan.auth_servers, 1812)))
            if copy_acct_servers:
                target_wlan.acct_servers = copy.deepcopy(source_wlan.acct_servers)
                target_inputs["acct_servers"] = copy.deepcopy(source_inputs.get("acct_servers", _seed_radius_servers(source_wlan.acct_servers, 1813)))
            if copy_coa_servers:
                target_wlan.coa_servers = copy.deepcopy(source_wlan.coa_servers)
                target_inputs["coa_servers"] = copy.deepcopy(source_inputs.get("coa_servers", _seed_coa_servers(source_wlan.coa_servers)))
            if copy_psk:
                target_inputs["psk"] = source_inputs.get("psk", "")

    st.session_state["editable_ap"] = updated_ap
    st.session_state["user_inputs"] = updated_inputs
    _sync_widget_state(updated_ap, updated_inputs)
    st.rerun()


def _default_server_text(servers: List[RadiusServerInfo]) -> str:
    return json.dumps(
        [{"host": s.host, "port": s.port, "secret": ""} for s in servers],
        indent=2,
    )


def _default_coa_text(servers: List[Dict[str, Any]]) -> str:
    normalized = []
    for server in servers:
        normalized.append(
            {
                "ip": server.get("Server") or server.get("Hostname") or "",
                "port": int(server.get("LocalPort", 3799) or 3799),
                "secret": "",
                "enabled": True,
                "disable_event_timestamp_check": False,
            }
        )
    return json.dumps(normalized, indent=2)


def _parse_json_list(raw: str, label: str) -> Tuple[List[Dict[str, Any]], str | None]:
    raw = raw.strip()
    if not raw:
        return [], None
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        return [], f"{label}: invalid JSON ({exc.msg})"
    if not isinstance(data, list):
        return [], f"{label}: expected a JSON list"
    normalized: List[Dict[str, Any]] = []
    for idx, item in enumerate(data, start=1):
        if not isinstance(item, dict):
            return [], f"{label}: entry {idx} must be an object"
        normalized.append(dict(item))
    return normalized, None


def _parse_int_list(raw: str) -> List[int]:
    values: List[int] = []
    for part in raw.split(","):
        part = part.strip()
        if not part:
            continue
        try:
            values.append(int(part))
        except ValueError:
            continue
    return values


def _seed_radius_servers(servers: List[RadiusServerInfo], default_port: int) -> List[Dict[str, Any]]:
    seeded = [{"host": s.host, "port": s.port, "secret": ""} for s in servers]
    return seeded or [{"host": "", "port": default_port, "secret": ""}]


def _seed_coa_servers(servers: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    seeded = []
    for server in servers:
        seeded.append(
            {
                "ip": server.get("Server") or server.get("Hostname") or "",
                "port": int(server.get("LocalPort", 3799) or 3799),
                "secret": "",
                "enabled": True,
                "disable_event_timestamp_check": False,
            }
        )
    return seeded or [{"ip": "", "port": 3799, "secret": "", "enabled": True, "disable_event_timestamp_check": False}]


def _render_radius_servers_editor(label: str, prefix: str, default_servers: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    st.markdown(f"**{label}**")
    count = int(st.number_input(f"{label} count", min_value=0, max_value=8, value=len(default_servers), key=f"{prefix}_count"))
    results: List[Dict[str, Any]] = []
    for idx in range(count):
        seed = default_servers[idx] if idx < len(default_servers) else {"host": "", "port": 1812, "secret": ""}
        col1, col2, col3 = st.columns([3, 1, 2])
        host = col1.text_input(f"Host {idx + 1}", value=seed.get("host", ""), key=f"{prefix}_host_{idx}")
        port = int(col2.number_input(f"Port {idx + 1}", min_value=1, max_value=65535, value=int(seed.get("port", 1812) or 1812), key=f"{prefix}_port_{idx}"))
        secret = col3.text_input(f"Secret {idx + 1}", value=seed.get("secret", ""), type="password", key=f"{prefix}_secret_{idx}")
        results.append({"host": host.strip(), "port": port, "secret": secret})
    return results


def _render_coa_servers_editor(prefix: str, default_servers: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    st.markdown("**CoA servers**")
    count = int(st.number_input("CoA server count", min_value=0, max_value=8, value=len(default_servers), key=f"{prefix}_count"))
    results: List[Dict[str, Any]] = []
    for idx in range(count):
        seed = default_servers[idx] if idx < len(default_servers) else {
            "ip": "",
            "port": 3799,
            "secret": "",
            "enabled": True,
            "disable_event_timestamp_check": False,
        }
        col1, col2, col3, col4, col5 = st.columns([3, 1, 2, 1, 1])
        ip = col1.text_input(f"IP {idx + 1}", value=seed.get("ip", ""), key=f"{prefix}_ip_{idx}")
        port = int(col2.number_input(f"Port {idx + 1}", min_value=1, max_value=65535, value=int(seed.get("port", 3799) or 3799), key=f"{prefix}_port_{idx}"))
        secret = col3.text_input(f"Secret {idx + 1}", value=seed.get("secret", ""), type="password", key=f"{prefix}_secret_{idx}")
        enabled = col4.checkbox(f"Enabled {idx + 1}", value=bool(seed.get("enabled", True)), key=f"{prefix}_enabled_{idx}")
        disable_ts = col5.checkbox(f"Ignore TS {idx + 1}", value=bool(seed.get("disable_event_timestamp_check", False)), key=f"{prefix}_disable_ts_{idx}")
        results.append(
            {
                "ip": ip.strip(),
                "port": port,
                "secret": secret,
                "enabled": enabled,
                "disable_event_timestamp_check": disable_ts,
            }
        )
    return results


def _validate_payloads(ap_info: APInfo, payloads: List[Dict[str, Any]]) -> Tuple[List[str], List[str]]:
    errors: List[str] = []
    warnings: List[str] = []
    enabled_wlans = [w for w in ap_info.wlans if w.enabled]

    if not enabled_wlans:
        errors.append("No enabled WLANs remain after editing.")

    seen_ssids: set[str] = set()
    for wlan in enabled_wlans:
        if not wlan.ssid.strip():
            errors.append("A WLAN has an empty SSID.")
        elif wlan.ssid in seen_ssids:
            errors.append(f"Duplicate SSID detected: {wlan.ssid}")
        else:
            seen_ssids.add(wlan.ssid)
        if not wlan.bands:
            errors.append(f"{wlan.ssid}: at least one band must be selected.")

    for payload in payloads:
        ssid = payload.get("ssid", "unnamed WLAN")
        auth = payload.get("auth", {}) or {}
        auth_type = auth.get("type", "open")

        if auth_type == "psk" and not auth.get("psk") and not payload.get("dynamic_psk"):
            errors.append(f"{ssid}: PSK is required for PSK WLANs.")

        for section in ("auth_servers", "acct_servers"):
            for idx, server in enumerate(payload.get(section, []), start=1):
                if not server.get("host"):
                    errors.append(f"{ssid}: {section} entry {idx} is missing a host.")
                if not server.get("secret"):
                    errors.append(f"{ssid}: {section} entry {idx} is missing a secret.")

        for idx, server in enumerate(payload.get("coa_servers", []), start=1):
            if not server.get("ip"):
                errors.append(f"{ssid}: CoA server {idx} is missing an IP.")
            if not server.get("secret"):
                errors.append(f"{ssid}: CoA server {idx} is missing a secret.")

        dynamic_vlan = payload.get("dynamic_vlan") or {}
        if dynamic_vlan.get("enabled") and not dynamic_vlan.get("vlans"):
            errors.append(f"{ssid}: dynamic VLAN mode requires at least one VLAN mapping.")

        if payload.get("vlan_enabled") and not payload.get("vlan_id") and not dynamic_vlan.get("enabled"):
            errors.append(f"{ssid}: tagged VLAN mode requires a VLAN ID.")

        if auth_type == "eap" and not payload.get("auth_servers"):
            warnings.append(f"{ssid}: EAP WLAN has no auth servers configured.")

    if not payloads:
        errors.append("No Mist payloads were generated from the current edits.")

    return errors, warnings


def _vlan_mode_for(wlan: Any) -> str:
    if wlan.vlan_info.dynamic_enabled:
        return "dynamic"
    if wlan.vlan_pooling or len(wlan.vlan_info.vlans) > 1:
        return "tagged"
    if wlan.vlan_info.vlans:
        try:
            if int(wlan.vlan_info.vlans[0]) != 1:
                return "tagged"
        except ValueError:
            return "tagged"
    return "untagged"


def _save_uploaded_file(uploaded_file: Any) -> Path:
    suffix = "".join(Path(uploaded_file.name).suffixes)
    with tempfile.NamedTemporaryFile(delete=False, suffix=suffix or ".tmp") as handle:
        handle.write(uploaded_file.getvalue())
        return Path(handle.name)


def _parse_upload(uploaded_file: Any) -> APInfo:
    tmp_path = _save_uploaded_file(uploaded_file)
    extractor = ArchiveExtractor()
    try:
        if tarfile.is_tarfile(tmp_path):
            bundle_root = extractor.extract(str(tmp_path))
            files = extractor.find_config_files()
            ap_info = APConfigParser().parse(
                ep_config_path=files["ep_config"],
                hostapd_paths=files["hostapd_configs"],
                bundle_root=bundle_root,
            )
        else:
            ap_info = APConfigParser().parse(
                ep_config_path=tmp_path,
                hostapd_paths=None,
                bundle_root=tmp_path.parent,
            )
        return ap_info
    finally:
        extractor.cleanup()
        try:
            os.unlink(tmp_path)
        except OSError:
            pass


def _build_payloads(ap_info: APInfo, user_inputs: Dict[str, Any]) -> List[Dict[str, Any]]:
    mapper = ConfigMapper(ap_info, user_inputs)
    return mapper.build_wlan_payloads()


def _collect_editor_state(ap_info: APInfo) -> Tuple[APInfo, Dict[str, Any], List[str]]:
    working = copy.deepcopy(ap_info)
    user_inputs: Dict[str, Any] = {"wlans": {}}
    errors: List[str] = []

    with st.form("wlan_editor"):
        st.subheader("WLAN editor")
        st.caption("Edit common fields, preview the resulting Mist payloads, then deploy.")

        for idx, wlan in enumerate(working.wlans):
            with st.expander(f"{wlan.ssid} ({wlan.auth_type})", expanded=idx == 0):
                col1, col2, col3 = st.columns(3)
                wlan.enabled = col1.checkbox("Enabled", value=wlan.enabled, key=f"enabled_{idx}")
                wlan.hidden = col2.checkbox("Hidden", value=wlan.hidden, key=f"hidden_{idx}")
                wlan.band_steer = col3.checkbox("Band steer", value=wlan.band_steer, key=f"band_steer_{idx}")

                wlan.ssid = st.text_input("SSID", value=wlan.ssid, key=f"ssid_{idx}").strip() or wlan.ssid

                col4, col5, col6 = st.columns(3)
                wlan.auth_type = col4.selectbox(
                    "Auth type",
                    ["open", "psk", "eap", "owe", "wep"],
                    index=["open", "psk", "eap", "owe", "wep"].index(wlan.auth_type if wlan.auth_type in {"open", "psk", "eap", "owe", "wep"} else "open"),
                    key=f"auth_{idx}",
                )
                selected_bands = col5.multiselect(
                    "Bands",
                    ["24", "5", "6"],
                    default=wlan.bands or ["24", "5"],
                    key=f"bands_{idx}",
                )
                wlan.bands = selected_bands or ["24", "5"]
                roam_options = ["none", "11r"]
                current_roam = wlan.roam_mode if wlan.roam_mode in roam_options else "none"
                wlan.roam_mode = col6.selectbox(
                    "Roam mode",
                    roam_options,
                    index=roam_options.index(current_roam),
                    key=f"roam_{idx}",
                )

                col7, col8, col9 = st.columns(3)
                wlan.isolation = col7.checkbox("Client isolation", value=wlan.isolation, key=f"iso_{idx}")
                wlan.l2_isolation = col8.checkbox("L2 isolation", value=wlan.l2_isolation, key=f"l2_iso_{idx}")
                wlan.mac_auth_enabled = col9.checkbox("MAC auth", value=wlan.mac_auth_enabled, key=f"mac_auth_{idx}")

                col10, col11, col12 = st.columns(3)
                wlan.pmf_enabled = col10.checkbox("PMF enabled", value=wlan.pmf_enabled, key=f"pmf_en_{idx}")
                wlan.pmf_required = col11.checkbox("PMF required", value=wlan.pmf_required, key=f"pmf_req_{idx}")
                wlan.acct_interim_interval = int(col12.number_input(
                    "Acct interim interval",
                    min_value=0,
                    step=60,
                    value=int(wlan.acct_interim_interval or 0),
                    key=f"acct_int_{idx}",
                ))

                col13, col14 = st.columns(2)
                wlan.nas_id = col13.text_input("NAS ID", value=wlan.nas_id, key=f"nas_id_{idx}")
                wlan.nas_ip = col14.text_input("NAS IP", value=wlan.nas_ip, key=f"nas_ip_{idx}")

                vlan_mode = st.selectbox(
                    "VLAN mode",
                    ["untagged", "tagged", "dynamic"],
                    index=["untagged", "tagged", "dynamic"].index(_vlan_mode_for(wlan)),
                    key=f"vlan_mode_{idx}",
                )
                user_inputs["wlans"][wlan.ssid] = {"vlan_mode": vlan_mode}

                if vlan_mode == "tagged":
                    default_tag = 0
                    if wlan.vlan_info.vlans:
                        try:
                            default_tag = int(wlan.vlan_info.vlans[0])
                        except ValueError:
                            default_tag = 0
                    col15, col16 = st.columns(2)
                    tagged_id = int(col15.number_input(
                        "Tagged VLAN ID",
                        min_value=0,
                        step=1,
                        value=default_tag,
                        key=f"tagged_id_{idx}",
                    ))
                    pool_ids = col16.text_input(
                        "Tagged VLAN pool (comma separated)",
                        value=",".join(wlan.vlan_info.vlans[1:] if len(wlan.vlan_info.vlans) > 1 else []),
                        key=f"tagged_pool_{idx}",
                    )
                    pool_values = _parse_int_list(pool_ids)
                    if len(pool_values) > 1:
                        user_inputs["wlans"][wlan.ssid]["vlan_pool_ids"] = pool_values
                    elif tagged_id > 0:
                        user_inputs["wlans"][wlan.ssid]["vlan_id"] = tagged_id
                elif vlan_mode == "dynamic":
                    col17, col18 = st.columns(2)
                    dyn_pool = col17.text_input(
                        "Dynamic VLAN IDs (comma separated)",
                        value=",".join(str(v) for v in (wlan.vlan_info.dynamic_vlan_ids or [])),
                        key=f"dyn_pool_{idx}",
                    )
                    default_dyn = int(col18.number_input(
                        "Dynamic default VLAN ID",
                        min_value=0,
                        step=1,
                        value=int(wlan.vlan_info.default_vlan_id or 0),
                        key=f"dyn_default_{idx}",
                    ))
                    user_inputs["wlans"][wlan.ssid]["vlan_pool"] = _parse_int_list(dyn_pool)
                    user_inputs["wlans"][wlan.ssid]["default_vlan_id"] = default_dyn

                if wlan.auth_type == "psk" or wlan.dynamic_psk_default_key_enabled:
                    user_inputs["wlans"][wlan.ssid]["psk"] = st.text_input(
                        "PSK / default RPSK",
                        value="",
                        type="password",
                        key=f"psk_{idx}",
                    )

                auth_servers = _render_radius_servers_editor(
                    "Auth servers",
                    f"auth_servers_{idx}",
                    _seed_radius_servers(wlan.auth_servers, 1812),
                )
                acct_servers = _render_radius_servers_editor(
                    "Accounting servers",
                    f"acct_servers_{idx}",
                    _seed_radius_servers(wlan.acct_servers, 1813),
                )
                coa_servers = _render_coa_servers_editor(
                    f"coa_servers_{idx}",
                    _seed_coa_servers(wlan.coa_servers),
                )
                user_inputs["wlans"][wlan.ssid]["auth_servers"] = auth_servers
                user_inputs["wlans"][wlan.ssid]["acct_servers"] = acct_servers
                user_inputs["wlans"][wlan.ssid]["coa_servers"] = coa_servers

                with st.expander("Parsed WLAN JSON", expanded=False):
                    st.json(wlan.to_dict())

        submitted = st.form_submit_button("Apply edits and refresh payload preview")

    if submitted:
        return working, user_inputs, errors
    return ap_info, st.session_state.get("user_inputs", {"wlans": {}}), []


def _deploy_payloads(payloads: List[Dict[str, Any]], token: str, org_id: str, site_id: str, region: str, dry_run: bool) -> Tuple[List[Dict[str, Any]], str | None]:
    audit = AuditLogger(log_dir="logs", dry_run=dry_run)
    audit.log_session_start("streamlit_upload", org_id, site_id, region)
    results_out: List[Dict[str, Any]] = []
    try:
        client = MistAPIClient(
            api_token=token,
            org_id=org_id,
            site_id=site_id,
            region=region,
            dry_run=dry_run,
        )
        client.get_self()
        existing_by_ssid = {w.get("ssid", ""): w for w in client.get_site_wlans()}
        for payload in payloads:
            ssid = payload.get("ssid", "")
            existing = existing_by_ssid.get(ssid)
            action = "updated" if existing else "created"
            try:
                result = client.create_wlan(payload)
                wlan_id = (result or {}).get("id", "")
                audit.log_wlan_created(ssid, wlan_id=wlan_id, auth_type=payload.get("auth", {}).get("type", ""), skipped=dry_run)
                if dry_run:
                    results_out.append({"ssid": ssid, "status": "previewed", "action": action, "wlan_id": existing.get("id", "") if existing else "", "message": "dry-run, no cloud changes"})
                else:
                    results_out.append({"ssid": ssid, "status": "success", "action": action, "wlan_id": wlan_id or existing.get("id", "") if existing else wlan_id, "message": "deployed"})
            except MistAPIError as exc:
                audit.log_wlan_error(ssid, str(exc))
                results_out.append({"ssid": ssid, "status": "error", "action": action, "wlan_id": existing.get("id", "") if existing else "", "message": str(exc)})
        audit.log_session_end(total_wlans=len(payloads), errors=sum(1 for item in results_out if item.get("status") == "error"))
        return results_out, str(audit.log_path)
    finally:
        audit.close()


def main() -> None:
    st.set_page_config(page_title="Mist AP Replicator", page_icon=str(BRAND_ICON_PATH) if BRAND_ICON_PATH.exists() else "WiFi", layout="wide")
    _render_app_chrome()
    _render_brand_header()

    saved_session = st.file_uploader(
        "Load saved editing session",
        type=["json"],
        help="Upload a previously downloaded session file to restore the parsed source and your edits.",
        key="session_loader",
    )
    if saved_session and st.button("Load session"):
        try:
            parsed_ap, editable_ap, user_inputs, deploy_settings = _load_session_blob(saved_session.getvalue())
        except Exception as exc:  # noqa: BLE001
            st.error(f"Session load failed: {exc}")
        else:
            st.session_state["parsed_ap"] = parsed_ap
            st.session_state["editable_ap"] = editable_ap
            st.session_state["user_inputs"] = user_inputs
            st.session_state["deploy_results"] = []
            st.session_state["deploy_audit_log"] = None
            _apply_deploy_settings(deploy_settings)
            _sync_widget_state(editable_ap, user_inputs)
            st.success("Saved session restored.")

    uploaded = st.file_uploader(
        "AP config or support bundle",
        type=["config", "json", "tar", "gz", "bz2"],
        help="Supports raw ap.config files and .tar/.tar.gz/.tar.bz2 support bundles.",
    )

    if uploaded and st.button("Parse upload", type="primary"):
        try:
            parsed = _parse_upload(uploaded)
        except Exception as exc:  # noqa: BLE001
            st.error(f"Parse failed: {exc}")
        else:
            st.session_state["parsed_ap"] = parsed
            st.session_state["editable_ap"] = copy.deepcopy(parsed)
            st.session_state["user_inputs"] = {"wlans": {}}
            st.session_state["deploy_results"] = []
            st.session_state["deploy_audit_log"] = None
            st.success(f"Parsed {len(parsed.wlans)} WLANs from {uploaded.name}")

    ap_info = st.session_state.get("editable_ap")
    if not ap_info:
        st.info("Upload a file and click 'Parse upload' to begin.")
        return

    parsed_ap = st.session_state.get("parsed_ap", copy.deepcopy(ap_info))

    col1, col2, col3, col4 = st.columns(4)
    col1.metric("AP name", ap_info.ap_name or "unknown")
    col2.metric("Model", ap_info.ap_model or "unknown")
    col3.metric("Enabled WLANs", len(ap_info.enabled_wlans))
    col4.metric("Firmware", ap_info.firmware or "unknown")

    _apply_bulk_actions(ap_info, st.session_state.get("user_inputs", {"wlans": {}}))

    edited_ap, user_inputs, errors = _collect_editor_state(ap_info)
    if errors:
        for err in errors:
            st.error(err)
    else:
        st.session_state["editable_ap"] = edited_ap
        st.session_state["user_inputs"] = user_inputs

    current_ap = st.session_state.get("editable_ap")
    current_inputs = st.session_state.get("user_inputs", {"wlans": {}})
    current_parsed_ap = st.session_state.get("parsed_ap", parsed_ap)
    payloads = _build_payloads(current_ap, current_inputs)
    validation_errors, validation_warnings = _validate_payloads(current_ap, payloads)

    st.download_button(
        "Download current session",
        data=_session_blob(current_parsed_ap, current_ap, current_inputs, _current_deploy_settings()),
        file_name=f"{(current_ap.ap_name or 'mist_ap_replicator').replace(' ', '_')}_session.json",
        mime="application/json",
    )
    st.download_button(
        "Download full export bundle",
        data=_full_export_bundle(
            current_parsed_ap,
            current_ap,
            current_inputs,
            _current_deploy_settings(),
            payloads,
            validation_errors,
            validation_warnings,
            st.session_state.get("deploy_results", []),
            st.session_state.get("deploy_audit_log"),
        ),
        file_name=f"{(current_ap.ap_name or 'mist_ap_replicator').replace(' ', '_')}_export_bundle.zip",
        mime="application/zip",
    )

    st.subheader("Validation")
    if validation_errors:
        for err in validation_errors:
            st.error(err)
    else:
        st.success("No blocking validation errors found.")
    for warn in validation_warnings:
        st.warning(warn)

    st.subheader("Mist payload preview")
    for payload in payloads:
        with st.expander(payload.get("ssid", "unnamed WLAN"), expanded=False):
            st.json(payload)

    _render_diff_view(current_parsed_ap, current_ap, payloads)

    st.subheader("Deploy to Mist")
    dep1, dep2, dep3, dep4 = st.columns(4)
    token = dep1.text_input("Mist API token", type="password", key="deploy_token")
    org_id = dep2.text_input("Org ID", key="deploy_org_id")
    site_id = dep3.text_input("Site ID", key="deploy_site_id")
    region_choices = ["global", "eu", "gc1"]
    saved_region = st.session_state.get("deploy_region", "global")
    region = dep4.selectbox("Region", region_choices, index=region_choices.index(saved_region if saved_region in region_choices else "global"), key="deploy_region")
    dry_run = st.checkbox(
        "Dry-run deploy",
        value=bool(st.session_state.get("deploy_dry_run", False)),
        help="When enabled, the app only previews the Mist API calls and does not create or update WLANs.",
        key="deploy_dry_run",
    )
    if dry_run:
        st.warning("Dry-run is enabled. Clicking deploy will not create WLANs in Mist.")

    st.markdown("**Mist preflight**")
    preflight_col1, preflight_col2 = st.columns([1, 3])
    if preflight_col1.button("Run Mist preflight"):
        if not token or not org_id or not site_id:
            st.error("Mist API token, org ID, and site ID are required to run preflight.")
        else:
            try:
                st.session_state["mist_preflight"] = _run_mist_preflight(token, org_id, site_id, region)
                st.success("Mist preflight succeeded.")
            except (MistAPIError, ValueError) as exc:
                st.session_state["mist_preflight"] = {"error": str(exc)}
                st.error(f"Mist preflight failed: {exc}")

    preflight_result = st.session_state.get("mist_preflight")
    if preflight_result:
        if preflight_result.get("error"):
            st.error(f"Preflight error: {preflight_result['error']}")
        else:
            preflight_col2.json(
                {
                    "authenticated_as": preflight_result["identity"].get("email") or preflight_result["identity"].get("name") or "unknown",
                    "org_name": preflight_result["org"].get("name", "unknown"),
                    "site_name": preflight_result["site"].get("name", "unknown"),
                    "site_device_count": preflight_result["device_count"],
                    "existing_site_wlans": preflight_result["existing_wlan_count"],
                }
            )

    if st.button("Deploy WLANs to Mist", disabled=bool(validation_errors)):
        if not token or not org_id or not site_id:
            st.error("Mist API token, org ID, and site ID are required for deployment.")
            return
        if validation_errors:
            st.error("Fix the validation errors before deploying to Mist.")
            return
        if not payloads:
            st.error("No WLAN payloads were generated. Parse a file and verify at least one WLAN is enabled.")
            return
        with st.spinner("Deploying WLANs..."):
            try:
                preflight_result = _run_mist_preflight(token, org_id, site_id, region)
                st.session_state["mist_preflight"] = preflight_result
                deploy_results, audit_log = _deploy_payloads(payloads, token, org_id, site_id, region, dry_run)
                st.session_state["deploy_results"] = deploy_results
                st.session_state["deploy_audit_log"] = audit_log
            except (MistAPIError, ValueError) as exc:
                st.error(f"Deploy failed before WLAN creation: {exc}")
                return
    deploy_results = st.session_state.get("deploy_results", [])
    audit_log = st.session_state.get("deploy_audit_log")
    if deploy_results:
        st.subheader("Deploy results")
        st.dataframe(deploy_results, width="stretch", hide_index=True)
        exp1, exp2 = st.columns(2)
        exp1.download_button(
            "Download deploy results (JSON)",
            data=_deploy_results_json(deploy_results),
            file_name="mist_deploy_results.json",
            mime="application/json",
        )
        exp2.download_button(
            "Download deploy results (CSV)",
            data=_deploy_results_csv(deploy_results),
            file_name="mist_deploy_results.csv",
            mime="text/csv",
        )
        for item in deploy_results:
            summary = f"{item['ssid']}: {item['action']} ({item['status']})"
            if item.get("wlan_id"):
                summary += f" [id={item['wlan_id']}]"
            if item.get("message"):
                summary += f" - {item['message']}"
            if item["status"] == "error":
                st.error(summary)
            elif item["status"] == "previewed":
                st.info(summary)
            else:
                st.success(summary)
        if audit_log:
            st.caption(f"Audit log: {audit_log}")
            with st.expander("Audit report", expanded=False):
                st.markdown(generate_report(audit_log))


if __name__ == "__main__":
    main()