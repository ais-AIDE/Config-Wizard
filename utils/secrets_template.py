"""
Generates and loads a FLAT global secrets YAML file.

The YAML has one shared entry per secret type (psk, radius, vlan) that is
applied to every WLAN that needs it.  Only WLAN-specific secrets that cannot
be shared (RadSec) are still prompted interactively.

Template sections
-----------------
  psk          - shared Wi-Fi passphrase for all PSK WLANs
  radius       - shared RADIUS auth/acct servers + NAS ID/IP
  vlan         - tagged ID, pool IDs, and dynamic config

Usage
-----
  # Generate once from a bundle:
  python3 main.py --bundle <path> ... --generate-secrets-template

  # Deploy without prompts for psk/radius/vlan:
  python3 main.py --bundle <path> ... --secrets-file secrets.yaml
"""
from __future__ import annotations

import json
import sys
from typing import Any, Dict, List

from parser.ap_config_parser import APInfo, WLANInfo


def _qs(v: str) -> str:
    """Quote a YAML scalar value if it contains special chars."""
    if not v or any(c in v for c in ':#{}[],&*?|<>=!%@`\'"'):
        return json.dumps(v)
    return v


# ── template generator ────────────────────────────────────────────────────────

def generate_template(ap_info: APInfo) -> str:
    """
    Return a flat global YAML string.

    Non-secret values (IPs, ports, NAS ID/IP, VLAN IDs) are pre-filled
    from the first WLAN in the bundle that has each setting.
    Secrets are left as CHANGE_ME.
    """
    out: List[str] = []
    wlans = ap_info.enabled_wlans

    out += [
        "# mist-ap-replicator global secrets file",
        "# These values are applied to EVERY WLAN that needs them.",
        "# WLAN-specific values (RadSec) are still prompted interactively.",
        "#",
        f"# Source AP : {ap_info.ap_name or ap_info.ap_id or 'unknown'}",
        f"# Firmware  : {ap_info.firmware or 'unknown'}",
        f"# WLANs     : {len(wlans)} enabled",
        "#",
        "# Usage:",
        "#   python3 main.py --secrets-file secrets.yaml --bundle <path> ...",
        "",
        "# API token — do NOT store here. Use one of these instead:",
        "#   --token <token>          (CLI flag)",
        "#   export MIST_API_TOKEN=.. (environment variable, recommended)",
        "# The tool will prompt securely (input hidden) if neither is set.",
        "",
    ]

    # ── PSK ──────────────────────────────────────────────────────────────────
    out += [
        "# Shared Wi-Fi passphrase — used for ALL PSK/MPSK/RPSK WLANs",
        "psk: 12345678",
        "",
    ]

    rpsk_wlans = [w for w in wlans if w.dynamic_psk_enabled and w.dynamic_psk_default_key_enabled]
    if rpsk_wlans:
        out += [
            "# RPSK default VLAN ID — applied to the default-key fallback client on RPSK WLANs",
            "# Set to 0 or omit to send no default_vlan_id",
            "rpsk_default_vlan_id: 0",
            "",
        ]

    # ── RADIUS ───────────────────────────────────────────────────────────────
    # Pre-fill from the first WLAN that has RADIUS servers
    auth_wlan  = next((w for w in wlans if w.auth_servers), None)
    acct_wlan  = next((w for w in wlans if w.acct_servers), None)

    out.append("# Shared RADIUS configuration — applied to all 802.1X / RADIUS WLANs")
    out.append("radius:")

    if auth_wlan:
        out.append("  auth_servers:")
        for s in auth_wlan.auth_servers:
            out += [
                f"    - host: {_qs(s.host)}",
                f"      port: {s.port}",
                "      secret: CHANGE_ME",
            ]
        out.append(f"  nas_id: {_qs(auth_wlan.nas_id or 'CHANGE_ME')}")
        out.append(f"  nas_ip: {_qs(auth_wlan.nas_ip or 'CHANGE_ME')}")
    else:
        out += [
            "  auth_servers:",
            "    - host: CHANGE_ME",
            "      port: 1812",
            "      secret: CHANGE_ME",
            "  nas_id: CHANGE_ME",
            "  nas_ip: CHANGE_ME",
        ]

    if acct_wlan:
        out.append("  acct_servers:")
        for s in acct_wlan.acct_servers:
            out += [
                f"    - host: {_qs(s.host)}",
                f"      port: {s.port}",
                "      secret: CHANGE_ME",
            ]
    else:
        out += [
            "  acct_servers:",
            "    - host: CHANGE_ME",
            "      port: 1813",
            "      secret: CHANGE_ME",
        ]
    out.append("")

    # ── VLAN ─────────────────────────────────────────────────────────────────
    out.append("# VLAN defaults — applied based on what each WLAN needs")
    out.append("vlan:")
    out.append("  # For tagged WLANs (single VLAN)")
    out.append("  tagged_id: 2202")
    out.append("  # For tagged WLANs with a VLAN pool")
    out.append("  pool_ids: [10, 20, 2202]")
    out.append("  # For dynamic (RADIUS-assigned) VLANs")
    out.append("  dynamic:")
    out.append("    pool: [10, 20, 2202]")
    out.append("    names:")
    out.append("      10: vlan10")
    out.append("      20: vlan20")
    out.append("      2202: vlan2202")
    out.append("    default_id: 1")
    out.append("")

    # ── CoA / DM servers ──────────────────────────────────────────────────────
    coa_wlan = next((w for w in wlans if w.coa_enabled and w.coa_servers), None)
    out += [
        "# CoA / DM servers — applied to all WLANs that have CoA enabled",
        "# Use a list to specify different secrets per server; a single entry applies to all.",
    ]
    out.append("coa:")
    if coa_wlan:
        for srv in coa_wlan.coa_servers:
            src_ip   = str(srv.get("Server", "") or srv.get("Hostname", "") or "CHANGE_ME").strip()
            src_port = int(srv.get("LocalPort", 3799) or 3799)
            out += [
                f"  - ip: {_qs(src_ip)}",
                f"    port: {src_port}",
                "    secret: CHANGE_ME",
            ]
    else:
        out += [
            "  - ip: CHANGE_ME",
            "    port: 3799",
            "    secret: CHANGE_ME",
        ]
    out.append("")

    # ── AirWatch ──────────────────────────────────────────────────────────────
    aw_wlan = next((w for w in wlans if w.airwatch_enabled), None)
    out += [
        "# AirWatch MDM — credentials for WLANs that have AirWatch enabled",
        "# Leave empty (or omit) if no WLAN uses AirWatch.",
    ]
    if aw_wlan:
        out += [
            "airwatch:",
            f"  console_url: {_qs(aw_wlan.airwatch_console_url or 'CHANGE_ME')}",
            "  api_key: CHANGE_ME",
            "  username: CHANGE_ME",
            "  password: CHANGE_ME",
        ]
    else:
        out += [
            "# airwatch:",
            "#   console_url: CHANGE_ME",
            "#   api_key: CHANGE_ME",
            "#   username: CHANGE_ME",
            "#   password: CHANGE_ME",
        ]
    out.append("")

    # ── RadSec ────────────────────────────────────────────────────────────────
    radsec_wlan = next((w for w in wlans if w.radsec.is_configured), None)
    out += [
        "# RadSec (RADIUS over TLS) — fill in only if any WLAN uses RadSec.",
        "# Leave 'enabled: false' (or omit section) if RadSec is not used.",
    ]
    if radsec_wlan:
        first_addr = (radsec_wlan.radsec.addrs or ["CHANGE_ME:2083"])[0]
        if ":" in first_addr:
            rs_host, _, rs_port = first_addr.rpartition(":")
        else:
            rs_host, rs_port = first_addr, "2083"
        out += [
            "radsec:",
            "  enabled: true",
            f"  server_name: {_qs(radsec_wlan.radsec_server_name or rs_host or 'CHANGE_ME')}",
            "  servers:",
            f"    - host: {_qs(rs_host or 'CHANGE_ME')}",
            f"      port: {rs_port}",
        ]
    else:
        out += [
            "# radsec:",
            "#   enabled: false",
            "#   server_name: CHANGE_ME",
            "#   servers:",
            "#     - host: CHANGE_ME",
            "#       port: 2083",
        ]
    out.append("")

    # ── Mist Edge ─────────────────────────────────────────────────────────────
    out += [
        "# Mist Edge tunneling (org-level setting)",
        "mist_edge:",
        f"  enabled: {'true' if ap_info.mist_edge_enabled else 'false'}",
        '  cluster: ""  # hostname or IP; leave blank to configure later',
        "",
    ]

    return "\n".join(out)


# ── loader ────────────────────────────────────────────────────────────────────

def load_secrets(path: str) -> Dict[str, Any]:
    """
    Load the flat global secrets YAML.

    Returns the raw dict — UserPrompter applies values per-WLAN based on
    what each WLAN actually needs.  Requires PyYAML (pip install pyyaml).
    """
    try:
        import yaml  # type: ignore
    except ImportError:
        print("[ERROR] PyYAML is required: pip install pyyaml", file=sys.stderr)
        sys.exit(1)

    with open(path, "r", encoding="utf-8") as fh:
        return yaml.safe_load(fh) or {}
