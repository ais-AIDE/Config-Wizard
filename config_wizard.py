"""
Config Wizard — friendly Mist WLAN creator with per-WLAN editing.

  Step 1  Upload an ap.config file or a Mist AP support bundle
  Step 2  Connect to your Mist org (with a one-click connection test)
  Step 3  Review each WLAN, edit testbed-specific fields, deploy
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import time
from copy import deepcopy
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List

import streamlit as st


# ─────────────────────────────────────────────────────────────────────────────
# Wire in the sibling / embedded mist-ap-replicator
# ─────────────────────────────────────────────────────────────────────────────
def _resolve_replicator_dir() -> Path:
    env = os.environ.get("MIST_REPLICATOR_DIR", "").strip()
    if env:
        return Path(env).resolve()
    here = Path(__file__).resolve().parent
    embedded = here / "mist-ap-replicator"
    if embedded.exists():
        return embedded
    return (here.parent / "mist-ap-replicator").resolve()


REPLICATOR_DIR = _resolve_replicator_dir()

st.set_page_config(
    page_title="Config Wizard — Mist WLAN Creator",
    page_icon="🤖",
    layout="wide",
    initial_sidebar_state="expanded",
)

if not REPLICATOR_DIR.exists():
    st.error(
        f"Could not find mist-ap-replicator at:\n\n`{REPLICATOR_DIR}`\n\n"
        "Set the `MIST_REPLICATOR_DIR` environment variable to its path."
    )
    st.stop()

if str(REPLICATOR_DIR) not in sys.path:
    sys.path.insert(0, str(REPLICATOR_DIR))

from parser.archive_extractor import ArchiveExtractor  # noqa: E402
from parser.ap_config_parser import APConfigParser  # noqa: E402
from mapper.config_mapper import ConfigMapper  # noqa: E402
from api.mist_client import MistAPIClient, MistAPIError  # noqa: E402


# ─────────────────────────────────────────────────────────────────────────────
# Styling
# ─────────────────────────────────────────────────────────────────────────────
st.html(
    """
    <link
      rel="stylesheet"
      href="https://fonts.googleapis.com/icon?family=Material+Icons|Material+Symbols+Outlined"
    />
    <style>
      /* ── Apple-inspired dark palette ─────────────────────────────────── */
      :root {
        --cw-bg:         #1c1c1e;
        --cw-bg-2:       #242426;
        --cw-surface:    rgba(44,44,46,0.72);   /* translucent for vibrancy */
        --cw-surface-s:  #2c2c2e;               /* solid surface */
        --cw-surface-2:  #3a3a3c;
        --cw-ink:        #f5f5f7;
        --cw-ink-2:      #e5e5ea;
        --cw-muted:      #8e8e93;
        --cw-border:     rgba(255,255,255,0.08);
        --cw-border-2:   rgba(255,255,255,0.14);
        --cw-accent:     #0a84ff;
        --cw-accent-2:   #409cff;
        --cw-success:    #30d158;
        --cw-warning:    #ff9f0a;
        /* 8pt spacing scale */
        --sp-1: 8px;  --sp-2: 16px;  --sp-3: 24px;  --sp-4: 32px;  --sp-5: 40px;
        --r-md: 10px; --r-lg: 14px;
      }

      /* App canvas — Mist-inspired technical backdrop.
         Layers, bottom → top:
           • deep navy → teal vertical gradient (Mist brand mood)
           • PCB / circuit-trace texture (inline SVG, tiled)
           • soft Mist accent blobs (teal, lime, orange — keep tiny)
           • giant WiFi arcs anchored bottom-right (inline SVG)
           • subtle blueprint dot-grid
         All pure CSS+inline SVG — zero network fetches. */
      .stApp,
      [data-testid="stAppViewContainer"] {
        background-color: #0a1620 !important;
        background-image:
          /* dot-grid */
          radial-gradient(rgba(255,255,255,0.05) 1px, transparent 1.4px),
          /* WiFi arcs */
          url("data:image/svg+xml;utf8,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 1600 1000' preserveAspectRatio='xMaxYMax slice'%3E%3Cg fill='none' stroke='%2300b3a4' stroke-opacity='0.22' stroke-width='1.4'%3E%3Ccircle cx='1500' cy='950' r='140'/%3E%3Ccircle cx='1500' cy='950' r='260'/%3E%3Ccircle cx='1500' cy='950' r='400'/%3E%3Ccircle cx='1500' cy='950' r='560'/%3E%3Ccircle cx='1500' cy='950' r='740'/%3E%3Ccircle cx='1500' cy='950' r='940'/%3E%3C/g%3E%3Ccircle cx='1500' cy='950' r='18' fill='%2300b3a4' fill-opacity='0.45'/%3E%3C/svg%3E"),
          /* Mist accent blobs */
          radial-gradient(circle at 14% 18%, rgba(0,179,164,0.20), transparent 42%),
          radial-gradient(circle at 78% 14%, rgba(244,114,22,0.10), transparent 38%),
          radial-gradient(circle at 35% 88%, rgba(107,191,44,0.10), transparent 40%),
          /* PCB trace texture */
          url("data:image/svg+xml;utf8,%3Csvg xmlns='http://www.w3.org/2000/svg' width='220' height='220' viewBox='0 0 220 220'%3E%3Cg fill='none' stroke='%2300b3a4' stroke-opacity='0.10' stroke-width='1'%3E%3Cpath d='M0 40 L60 40 L60 80 L130 80 L130 40 L220 40'/%3E%3Cpath d='M0 160 L40 160 L40 200 L120 200 L120 130 L220 130'/%3E%3Cpath d='M40 0 L40 30 L90 30 L90 110'/%3E%3Cpath d='M170 0 L170 60 L120 60'/%3E%3Cpath d='M180 220 L180 170 L130 170'/%3E%3C/g%3E%3Cg fill='%2300b3a4' fill-opacity='0.22'%3E%3Ccircle cx='60' cy='40' r='2.2'/%3E%3Ccircle cx='130' cy='80' r='2.2'/%3E%3Ccircle cx='40' cy='160' r='2.2'/%3E%3Ccircle cx='120' cy='200' r='2.2'/%3E%3Ccircle cx='170' cy='60' r='2.2'/%3E%3Ccircle cx='90' cy='30' r='2.2'/%3E%3C/g%3E%3C/svg%3E"),
          /* base gradient */
          linear-gradient(180deg, #0d1b29 0%, #07101a 100%) !important;
        background-size:
          24px 24px,
          cover,
          auto, auto, auto,
          220px 220px,
          auto !important;
        background-position:
          0 0,
          right bottom,
          0 0, 0 0, 0 0,
          0 0,
          0 0 !important;
        background-repeat:
          repeat,
          no-repeat,
          no-repeat, no-repeat, no-repeat,
          repeat,
          no-repeat !important;
        background-attachment: fixed !important;
      }
      /* Faint scan-line overlay for the "technical screen" feel. */
      [data-testid="stAppViewContainer"]::before {
        content: "";
        position: fixed; inset: 0; pointer-events: none; z-index: 0;
        background:
          linear-gradient(90deg, rgba(255,255,255,0.025) 1px, transparent 1px) 0 0 / 96px 96px,
          linear-gradient(0deg,  rgba(255,255,255,0.025) 1px, transparent 1px) 0 0 / 96px 96px;
        mask-image: radial-gradient(ellipse at 50% 30%, #000 35%, transparent 78%);
        -webkit-mask-image: radial-gradient(ellipse at 50% 30%, #000 35%, transparent 78%);
        opacity: .45;
      }
      /* A soft vignette to keep content area readable over the artwork. */
      [data-testid="stAppViewContainer"]::after {
        content: "";
        position: fixed; inset: 0; pointer-events: none; z-index: 0;
        background: radial-gradient(ellipse at 30% 40%, transparent 0%, rgba(7,16,26,0.55) 80%);
      }
      /* Stack Streamlit content above the overlays. */
      [data-testid="stMain"] { position: relative; z-index: 1; }
      [data-testid="stHeader"] { background: transparent !important; }

      /* Sidebar — frosted vibrancy. */
      section[data-testid="stSidebar"] {
        background: rgba(28,28,30,0.55) !important;
        backdrop-filter: blur(28px) saturate(180%);
        -webkit-backdrop-filter: blur(28px) saturate(180%);
        border-right: 1px solid var(--cw-border);
        width: 260px !important; min-width: 260px !important;
      }
      section[data-testid="stSidebar"] > div {
        background: transparent !important;
        width: 260px !important;
        padding: var(--sp-3) var(--sp-2) !important;
      }

      /* Typography — SF stack, tight tracking. */
      html, body, .stApp, .stApp * {
        font-family: -apple-system, BlinkMacSystemFont, "SF Pro Text",
                     "SF Pro Display", "Inter", "Helvetica Neue", Arial, sans-serif;
        color: var(--cw-ink);
        -webkit-font-smoothing: antialiased;
      }
      .stApp { letter-spacing: -0.005em; }
      h1, h2, h3, h4 {
        color: var(--cw-ink) !important;
        font-weight: 600; letter-spacing: -0.022em;
      }
      h1 { font-size: 1.6rem; }
      h2 { font-size: 1.3rem; }
      h3 { font-size: 1.05rem; }
      p, label, span, div { color: var(--cw-ink-2); }
      small, .stCaption, [data-testid="stCaptionContainer"],
      [data-testid="stMarkdownContainer"] small { color: var(--cw-muted) !important; }
      code, pre {
        background: rgba(255,255,255,0.06) !important;
        color: var(--cw-ink) !important;
        border-radius: 4px; padding: 1px 6px;
        font-family: ui-monospace, "SF Mono", Menlo, monospace;
        font-size: .82em;
      }

      /* Sidebar typography — tighter, Mac-Settings style. */
      section[data-testid="stSidebar"] h3 {
        font-size: .72rem !important;
        font-weight: 600 !important;
        text-transform: uppercase;
        letter-spacing: 0.06em;
        color: var(--cw-muted) !important;
        margin: var(--sp-2) 0 var(--sp-1) 0 !important;
      }
      section[data-testid="stSidebar"] hr {
        margin: var(--sp-2) 0 !important;
        border-color: var(--cw-border) !important;
      }

      /* Sidebar nav-row buttons (Mail / System Settings style). */
      section[data-testid="stSidebar"] .stButton > button {
        width: 100%;
        text-align: left;
        justify-content: flex-start;
        padding: 10px 12px;
        border-radius: 8px;
        border: 1px solid transparent;
        background: transparent;
        color: var(--cw-ink) !important;
        font-weight: 500;
        font-size: .92rem;
        transition: background .12s ease, color .12s ease;
      }
      section[data-testid="stSidebar"] .stButton > button:hover {
        background: rgba(255,255,255,0.06);
      }
      /* Active nav row (primary kind). */
      section[data-testid="stSidebar"] .stButton > button[kind="primary"] {
        background: var(--cw-accent) !important;
        color: #fff !important;
        border-color: var(--cw-accent) !important;
      }

      /* Page title — flat, Apple-style. */
      .qa-title { margin: 0 0 var(--sp-3) 0; padding: 0; }
      .qa-title h1 {
        margin: 0; padding: 0;
        font-size: 1.9rem; font-weight: 600;
        letter-spacing: -0.022em;
        color: var(--cw-ink);
      }
      .qa-title p {
        margin: 4px 0 0; padding: 0;
        font-size: .92rem; color: var(--cw-muted);
      }

      /* Step cards. */
      .qa-step {
        background: var(--cw-surface-s);
        border: 1px solid var(--cw-border);
        border-radius: var(--r-lg);
        padding: var(--sp-3) var(--sp-3);
        margin-bottom: var(--sp-2);
        box-shadow: 0 1px 0 rgba(255,255,255,0.04) inset,
                    0 6px 16px rgba(0,0,0,0.18);
      }

      /* Status pills — translucent capsules. */
      .qa-pill {
        display: inline-block;
        padding: 4px 10px;
        border-radius: 999px;
        font-size: .72rem;
        font-weight: 500;
        margin-right: 6px;
        margin-bottom: 6px;
        border: 1px solid var(--cw-border-2);
        background: rgba(255,255,255,0.04);
        color: var(--cw-ink-2);
      }
      .qa-pill-ok   { background: rgba(48,209,88,0.18); color: #6dd982; border-color: rgba(48,209,88,0.35); }
      .qa-pill-todo { background: rgba(255,255,255,0.04); color: var(--cw-muted); }
      .qa-edited    { color: var(--cw-warning); font-weight: 600; }

      /* Main-area buttons. */
      [data-testid="stMain"] .stButton > button,
      .stDownloadButton > button {
        border-radius: 8px;
        border: 1px solid var(--cw-border-2);
        background: var(--cw-surface-2);
        color: var(--cw-ink);
        font-weight: 500;
        padding: 8px 16px;
        transition: all .12s ease;
      }
      [data-testid="stMain"] .stButton > button:hover { background: #48484a; border-color: rgba(255,255,255,0.22); }
      [data-testid="stMain"] .stButton > button[kind="primary"] {
        background: var(--cw-accent); color: #fff; border-color: var(--cw-accent);
      }
      [data-testid="stMain"] .stButton > button[kind="primary"]:hover { background: var(--cw-accent-2); border-color: var(--cw-accent-2); }
      .stButton > button:disabled { opacity: .45; }

      /* Inputs — flat surfaces, subtle border, blue focus ring. */
      .stTextInput input,
      .stNumberInput input,
      .stTextArea textarea,
      .stSelectbox div[data-baseweb="select"] > div,
      .stFileUploader [data-testid="stFileUploaderDropzone"] {
        background: var(--cw-surface-2) !important;
        border: 1px solid var(--cw-border-2) !important;
        border-radius: 8px !important;
        color: var(--cw-ink) !important;
      }
      .stTextInput input:focus,
      .stNumberInput input:focus,
      .stTextArea textarea:focus {
        border-color: var(--cw-accent) !important;
        box-shadow: 0 0 0 3px rgba(10,132,255,0.25) !important;
      }
      .stFileUploader [data-testid="stFileUploaderDropzone"] { border-style: dashed !important; }
      .stFileUploader * { color: var(--cw-ink-2) !important; }

      /* Hide the "Press Enter to apply" hint Streamlit overlays inside
         text/number inputs — it overlaps the user's text in long single-line
         fields (Org ID, Site ID, API token, etc.). */
      [data-testid="InputInstructions"],
      .stTextInput [data-testid="InputInstructions"],
      .stNumberInput [data-testid="InputInstructions"],
      .stTextArea  [data-testid="InputInstructions"] {
        display: none !important;
      }
      /* Hide stray Material-icon ligature text that occasionally leaks
         in WebKit before the font finishes loading. */
      .material-symbols-outlined,
      .material-symbols-rounded,
      .material-icons {
        font-family: 'Material Symbols Outlined', 'Material Icons' !important;
        font-feature-settings: 'liga' !important;
        font-variation-settings: 'FILL' 0, 'wght' 400, 'GRAD' 0, 'opsz' 24;
      }
      /* Streamlit renders expander chevrons as raw ligature text in pywebview
         WebKit when the icon font isn't ready. Hide the icon container until
         the font is loaded; the label remains visible and the click target is
         the whole row, so usability is unaffected. */
      [data-testid="stExpander"] summary svg { display: inline-block; }
      [data-testid="stExpander"] summary span[data-testid="stIconMaterial"],
      [data-testid="stExpander"] summary i.material-icons,
      [data-testid="stExpander"] summary i.material-symbols-outlined { display: none !important; }

      /* Tabs — segmented look. */
      .stTabs [data-baseweb="tab-list"] {
        gap: 2px;
        background: var(--cw-surface-2);
        padding: 4px;
        border-radius: var(--r-md);
        border: 1px solid var(--cw-border);
        width: fit-content;
      }
      .stTabs [data-baseweb="tab"] {
        background: transparent; border-radius: 7px;
        padding: 6px 14px; color: var(--cw-muted);
        font-weight: 500;
      }
      .stTabs [aria-selected="true"] {
        color: var(--cw-ink) !important;
        background: #5a5a5e !important;
        box-shadow: 0 1px 2px rgba(0,0,0,0.25);
      }

      /* Alerts. */
      [data-testid="stNotification"] {
        background: var(--cw-surface-s) !important;
        border: 1px solid var(--cw-border-2) !important;
        border-radius: var(--r-md);
      }

      /* DataFrames / data-editors. */
      [data-testid="stDataFrame"], [data-testid="stDataEditor"] {
        background: var(--cw-surface-s) !important;
        border: 1px solid var(--cw-border) !important;
        border-radius: var(--r-md);
      }

      /* Top-right toolbar. */
      [data-testid="stToolbar"] { background: transparent !important; }
      [data-testid="stToolbar"] button { color: var(--cw-ink-2) !important; }
      /* Hide Streamlit's cloud "Deploy" button + kebab menu — not relevant
         inside the desktop app. */
      [data-testid="stToolbar"],
      [data-testid="stDecoration"],
      [data-testid="stStatusWidget"],
      [data-testid="stAppDeployButton"],
      [data-testid="stMainMenu"] { display: none !important; }
      /* Hide the sidebar collapse/expand arrow — the desktop window has a
         fixed sidebar and the Material Symbols ligature ("keyboard_double_
         arrow_left") leaks as text in WebKit before the icon font loads. */
      [data-testid="stSidebarCollapseButton"],
      [data-testid="stSidebarCollapsedControl"],
      [data-testid="collapsedControl"],
      [data-testid="baseButton-headerNoPadding"] { display: none !important; }

      /* Scrollbar (WebKit). */
      ::-webkit-scrollbar { width: 10px; height: 10px; }
      ::-webkit-scrollbar-thumb {
        background: rgba(255,255,255,0.14);
        border-radius: 999px; border: 2px solid var(--cw-bg);
      }
      ::-webkit-scrollbar-thumb:hover { background: rgba(255,255,255,0.22); }

      /* Settings inline panel inside the sidebar. */
      .cw-settings-panel {
        margin-top: var(--sp-1);
        padding: var(--sp-2);
        background: rgba(255,255,255,0.03);
        border: 1px solid var(--cw-border);
        border-radius: var(--r-md);
      }
    </style>
    """
)


# ─────────────────────────────────────────────────────────────────────────────
# Session state
# ─────────────────────────────────────────────────────────────────────────────
def _ss(key: str, default: Any) -> Any:
    if key not in st.session_state:
        st.session_state[key] = default
    return st.session_state[key]


_ss("ap_info", None)
_ss("upload_name", None)
_ss("upload_file_id", None)
_ss("connection_status", None)
_ss("deploy_results", [])
_ss("wlan_edits", {})        # ssid -> dict of edits (sparse)
_ss("selected_ssids", set())  # SSIDs to deploy
_ss("preview_payloads", [])   # rebuilt on each rerun
_ss("radius_profile", "(none)")
_ss("radius_profiles_cache", None)


# ─────────────────────────────────────────────────────────────────────────────
# RADIUS profile store (~/Library/Application Support/Config Wizard/secrets.json)
# ───────────────────────────────────────────────────────────────────────────
def _radius_profiles_path() -> Path:
    if sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support" / "Config Wizard"
    else:
        base = Path.home() / ".config-wizard"
    return base / "secrets.json"


RADIUS_PROFILES_PATH = _radius_profiles_path()


def _load_radius_profiles(force: bool = False) -> Dict[str, Any]:
    if not force and st.session_state.radius_profiles_cache is not None:
        return st.session_state.radius_profiles_cache
    data: Dict[str, Any] = {"profiles": {}}
    try:
        if RADIUS_PROFILES_PATH.exists():
            data = json.loads(RADIUS_PROFILES_PATH.read_text() or "{}")
            if not isinstance(data, dict) or "profiles" not in data:
                data = {"profiles": {}}
    except (OSError, json.JSONDecodeError):
        data = {"profiles": {}}
    st.session_state.radius_profiles_cache = data
    return data


def _save_radius_profiles(data: Dict[str, Any]) -> None:
    RADIUS_PROFILES_PATH.parent.mkdir(parents=True, exist_ok=True)
    RADIUS_PROFILES_PATH.write_text(json.dumps(data, indent=2))
    try:
        os.chmod(RADIUS_PROFILES_PATH, 0o600)
    except OSError:
        pass
    st.session_state.radius_profiles_cache = data


def _active_profile() -> Dict[str, Any]:
    name = st.session_state.radius_profile
    if not name or name == "(none)":
        return {}
    return _load_radius_profiles().get("profiles", {}).get(name, {}) or {}


VLAN_DEFAULT_KEYS = (
    "vlan_mode",
    "vlan_id",
    "vlan_pool_ids",
    "vlan_pool",
    "default_vlan_id",
    "vlan_names",
)


def _active_vlan_defaults() -> Dict[str, Any]:
    """Return the VLAN defaults dict stored on the active profile (or {})."""
    prof = _active_profile()
    vd = prof.get("vlan_defaults") if isinstance(prof, dict) else None
    return vd if isinstance(vd, dict) else {}


def _save_vlan_defaults(name: str, defaults: Dict[str, Any]) -> bool:
    """Persist VLAN defaults onto profile `name`. Returns True if changed."""
    if not name or name == "(none)":
        return False
    data = _load_radius_profiles()
    profiles = data.setdefault("profiles", {})
    prof = profiles.setdefault(name, {})
    cleaned = {k: v for k, v in defaults.items() if k in VLAN_DEFAULT_KEYS and v not in (None, "", [], {})}
    if (prof.get("vlan_defaults") or {}) == cleaned:
        return False
    if cleaned:
        prof["vlan_defaults"] = cleaned
    else:
        prof.pop("vlan_defaults", None)
    _save_radius_profiles(data)
    return True


def _active_radius_meta() -> Dict[str, str]:
    """Return profile-level RADIUS metadata (nas_id, nas_ip)."""
    prof = _active_profile()
    meta = prof.get("radius_meta") if isinstance(prof, dict) else None
    return meta if isinstance(meta, dict) else {}


def _save_radius_meta(name: str, meta: Dict[str, str]) -> bool:
    """Persist RADIUS metadata (nas_id, nas_ip) onto profile `name`."""
    if not name or name == "(none)":
        return False
    data = _load_radius_profiles()
    profiles = data.setdefault("profiles", {})
    prof = profiles.setdefault(name, {})
    cleaned = {
        k: (v or "").strip()
        for k, v in meta.items()
        if k in ("nas_id", "nas_ip") and (v or "").strip()
    }
    if (prof.get("radius_meta") or {}) == cleaned:
        return False
    if cleaned:
        prof["radius_meta"] = cleaned
    else:
        prof.pop("radius_meta", None)
    _save_radius_profiles(data)
    return True


def _profile_secret(host: str, port: int, kind: str) -> str:
    """Look up a shared secret in the active profile by host[:port], case-insensitive host."""
    prof = _active_profile()
    if not prof:
        return ""
    host_l = (host or "").strip().lower()
    for srv in prof.get(kind, []) or []:
        if (srv.get("host") or "").strip().lower() == host_l:
            sp = srv.get("port")
            if sp is None or int(sp) == int(port):
                return srv.get("secret") or ""
    return ""


def _apply_profile_to_seed(
    seed: List[Dict[str, Any]],
    kind: str,
    default_port: int,
) -> List[Dict[str, Any]]:
    """Fill blank secrets in `seed` from the active profile."""
    if not _active_profile():
        return seed
    out = []
    for r in seed:
        host = (r.get("host") or "").strip()
        port = int(r.get("port") or default_port)
        secret = r.get("secret") or ""
        if host and not secret:
            secret = _profile_secret(host, port, kind)
        out.append({"host": host, "port": port, "secret": secret})
    # Also append any profile-only servers not already present (handy for new testbeds).
    have = {((r.get("host") or "").strip().lower(), int(r.get("port") or default_port)) for r in out}
    for srv in _active_profile().get(kind, []) or []:
        key = ((srv.get("host") or "").strip().lower(), int(srv.get("port") or default_port))
        if key[0] and key not in have:
            out.append({
                "host": srv["host"],
                "port": int(srv.get("port") or default_port),
                "secret": srv.get("secret") or "",
            })
    return out


def _collect_secrets_from_edits() -> Dict[str, List[Dict[str, Any]]]:
    """Walk every WLAN edit and return unique {host,port,secret} entries per kind."""
    buckets = {"auth_servers": ({}, 1812), "acct_servers": ({}, 1813)}
    for _e in st.session_state.wlan_edits.values():
        for kind, (bucket, default_port) in buckets.items():
            for r in _e.get(kind) or []:
                host = (r.get("host") or "").strip()
                if not host:
                    continue
                port = int(r.get("port") or default_port)
                key = (host.lower(), port)
                if r.get("secret") or key not in bucket:
                    bucket[key] = {"host": host, "port": port, "secret": r.get("secret") or ""}
    return {k: list(v[0].values()) for k, v in buckets.items()}


def _merge_into_profile(name: str, *, overwrite_empty: bool = False) -> bool:
    """Merge current WLAN-edit secrets into profile `name`.

    Only non-empty secrets overwrite existing entries; empty edits never wipe a
    saved secret. Returns True if the on-disk file changed.
    """
    if not name or name == "(none)":
        return False
    new = _collect_secrets_from_edits()
    data = _load_radius_profiles()
    profiles = data.setdefault("profiles", {})
    existing = profiles.get(name) or {"auth_servers": [], "acct_servers": []}
    changed = False
    for kind in ("auth_servers", "acct_servers"):
        index = {
            ((s.get("host") or "").strip().lower(), int(s.get("port") or 0)): dict(s)
            for s in existing.get(kind) or []
        }
        for srv in new[kind]:
            key = (srv["host"].lower(), int(srv["port"]))
            cur = index.get(key)
            if cur is None:
                if overwrite_empty or srv["secret"]:
                    index[key] = srv
                    changed = True
            elif srv["secret"] and srv["secret"] != cur.get("secret"):
                cur["secret"] = srv["secret"]
                index[key] = cur
                changed = True
        existing[kind] = list(index.values())
    if changed:
        profiles[name] = existing
        _save_radius_profiles(data)
    return changed


ALL_BANDS = ["24", "5", "6"]
ROAM_MODES = ["NONE", "OKC", "11R"]
VLAN_MODES_DEFAULT = ["", "untagged", "tagged", "dynamic", "pool"]


# ─────────────────────────────────────────────────────────────────────────────
# Helpers
# ─────────────────────────────────────────────────────────────────────────────
@dataclass
class ParseOutcome:
    ap_info: Any
    warnings: List[str]


def _save_upload(upload) -> Path:
    suffix = "".join(Path(upload.name).suffixes) or ".bin"
    tmp = tempfile.NamedTemporaryFile(prefix="configwizard_", suffix=suffix, delete=False)
    tmp.write(upload.getbuffer())
    tmp.close()
    return Path(tmp.name)


def _is_bundle(name: str) -> bool:
    return name.lower().endswith(
        (".tar", ".tar.gz", ".tgz", ".tar.bz2", ".tbz", ".tbz2")
    )


def _parse_upload(uploaded_path: Path) -> ParseOutcome:
    parser = APConfigParser()
    if _is_bundle(uploaded_path.name):
        extractor = ArchiveExtractor()
        bundle_root = Path(extractor.extract(str(uploaded_path)))
        config_files = extractor.find_config_files()
        ep_config_path = config_files.get("ep_config")
        hostapd_paths = config_files.get("hostapd_configs") or []
        if not ep_config_path and not hostapd_paths:
            raise FileNotFoundError(
                "No ap.config / hostapd configs found inside the uploaded bundle."
            )
        ap_info = parser.parse(
            ep_config_path=ep_config_path,
            hostapd_paths=hostapd_paths,
            bundle_root=bundle_root,
        )
    else:
        ap_info = parser.parse(ep_config_path=uploaded_path)
    return ParseOutcome(ap_info=ap_info, warnings=list(getattr(ap_info, "parse_warnings", []) or []))


def _reset_upload_state() -> None:
    st.session_state.ap_info = None
    st.session_state.wlan_edits = {}
    st.session_state.selected_ssids = set()
    st.session_state.deploy_results = []
    st.session_state.preview_payloads = []


def _edit_for(ssid: str) -> Dict[str, Any]:
    edits = st.session_state.wlan_edits
    if ssid not in edits:
        edits[ssid] = {}
    return edits[ssid]


def _radius_editor(
    rows: List[Dict[str, Any]],
    *,
    key: str,
    default_port: int = 1812,
) -> List[Dict[str, Any]]:
    """Render an editable RADIUS server table (host / port / shared secret).

    Returns the cleaned list of rows currently in the editor.
    """
    import pandas as pd  # local import: streamlit always ships pandas

    seed = rows or [{"host": "", "port": default_port, "secret": ""}]
    df = pd.DataFrame(
        [
            {
                "Host": r.get("host", ""),
                "Port": int(r.get("port") or default_port),
                "Shared secret": r.get("secret", ""),
            }
            for r in seed
        ]
    )
    edited = st.data_editor(
        df,
        key=key,
        num_rows="dynamic",
        use_container_width=True,
        column_config={
            "Host": st.column_config.TextColumn("Host", required=False),
            "Port": st.column_config.NumberColumn(
                "Port", min_value=1, max_value=65535, step=1, default=default_port
            ),
            "Shared secret": st.column_config.TextColumn(
                "Shared secret",
                help="Required by Mist. Stored in memory only for this session.",
            ),
        },
    )
    out: List[Dict[str, Any]] = []
    for _, row in edited.iterrows():
        host = str(row.get("Host") or "").strip()
        if not host:
            continue
        try:
            port = int(row.get("Port") or default_port)
        except (TypeError, ValueError):
            port = default_port
        secret = str(row.get("Shared secret") or "")
        out.append({"host": host, "port": port, "secret": secret})
    return out


def _parse_vid_list(text: str) -> List[int]:
    """Parse a comma/space-separated list of VLAN IDs into ints."""
    out: List[int] = []
    for tok in (text or "").replace(",", " ").split():
        try:
            out.append(int(tok))
        except ValueError:
            continue
    return out


def _user_inputs_from_edits() -> Dict[str, Any]:
    """Translate config-wizard's per-WLAN edits into mist-ap-replicator user_inputs."""
    wlans: Dict[str, Dict[str, Any]] = {}

    # Seed an entry for every WLAN parsed from the uploaded ap.config so that
    # profile fallbacks (RADIUS servers, VLAN defaults, NAS metadata) get
    # applied even when the user never opened that WLAN's edit tabs.
    ap_info = st.session_state.get("ap_info")
    src_wlans: Dict[str, Any] = {}
    if ap_info is not None:
        for _w in getattr(ap_info, "wlans", []) or []:
            ssid = getattr(_w, "ssid", "")
            if ssid:
                src_wlans[ssid] = _w
                wlans.setdefault(ssid, None)  # placeholder, filled below

    # Union of explicitly-edited SSIDs and all parsed SSIDs.
    all_ssids = set(st.session_state.wlan_edits.keys()) | set(src_wlans.keys())

    for ssid in all_ssids:
        e = st.session_state.wlan_edits.get(ssid, {}) or {}
        ui: Dict[str, Any] = {}
        if "nas_id" in e:
            ui["nas_id"] = e["nas_id"]
        if "nas_ip" in e:
            ui["nas_ip"] = e["nas_ip"]
        if "vlan_mode" in e and e["vlan_mode"]:
            # Mapper recognizes untagged|tagged|dynamic. "pool" is a UX
            # convenience that means "tagged with multiple VIDs".
            mode = e["vlan_mode"]
            ui["vlan_mode"] = "tagged" if mode == "pool" else mode
        if "vlan_id" in e and e["vlan_id"]:
            try:
                ui["vlan_id"] = int(e["vlan_id"])
            except (TypeError, ValueError):
                ui["vlan_id"] = e["vlan_id"]
        # Tagged-with-pool: list of VLAN IDs
        if e.get("vlan_pool_ids"):
            ids = _parse_vid_list(str(e["vlan_pool_ids"]))
            if ids:
                ui["vlan_pool_ids"] = ids
        # Dynamic VLAN: pool + default + optional names map
        if e.get("vlan_pool"):
            ids = _parse_vid_list(str(e["vlan_pool"]))
            if ids:
                ui["vlan_pool"] = ids
        if e.get("default_vlan_id"):
            try:
                ui["default_vlan_id"] = int(e["default_vlan_id"])
            except (TypeError, ValueError):
                pass
        if e.get("vlan_names"):
            names = {str(k): str(v) for k, v in (e["vlan_names"] or {}).items() if str(v).strip()}
            if names:
                ui["vlan_names"] = names
        # Fill any unset VLAN fields from the active profile's vlan_defaults.
        _vd = _active_vlan_defaults()
        if _vd:
            _mode = _vd.get("vlan_mode")
            if _mode and "vlan_mode" not in ui:
                ui["vlan_mode"] = "tagged" if _mode == "pool" else _mode
            if _vd.get("vlan_id") and "vlan_id" not in ui:
                try:
                    ui["vlan_id"] = int(_vd["vlan_id"])
                except (TypeError, ValueError):
                    pass
            if _vd.get("vlan_pool_ids") and "vlan_pool_ids" not in ui:
                ids = [int(x) for x in _vd["vlan_pool_ids"] if str(x).strip().isdigit()]
                if ids:
                    ui["vlan_pool_ids"] = ids
            if _vd.get("vlan_pool") and "vlan_pool" not in ui:
                ids = [int(x) for x in _vd["vlan_pool"] if str(x).strip().isdigit()]
                if ids:
                    ui["vlan_pool"] = ids
            if _vd.get("default_vlan_id") and "default_vlan_id" not in ui:
                try:
                    ui["default_vlan_id"] = int(_vd["default_vlan_id"])
                except (TypeError, ValueError):
                    pass
            if _vd.get("vlan_names") and "vlan_names" not in ui:
                names = {str(k): str(v) for k, v in (_vd["vlan_names"] or {}).items() if str(v).strip()}
                if names:
                    ui["vlan_names"] = names
        # Fill nas_id / nas_ip from the active profile's RADIUS metadata if the
        # WLAN edit didn't set them. This addresses parser notes like "NAS
        # Identifier is blank in ap.config" without forcing per-WLAN edits.
        _rm = _active_radius_meta()
        if _rm:
            if _rm.get("nas_id") and not ui.get("nas_id"):
                ui["nas_id"] = _rm["nas_id"]
            if _rm.get("nas_ip") and not ui.get("nas_ip"):
                ui["nas_ip"] = _rm["nas_ip"]
        if "psk" in e and e["psk"]:
            ui["psk"] = e["psk"]

        # ── RADIUS servers ────────────────────────────────────────────────
        # Build seed from:
        #   1. explicit per-WLAN edit rows (if user opened the RADIUS tab), else
        #   2. servers parsed from the source ap.config for this WLAN
        # Then fill blank secrets / append profile-only servers via the active
        # profile. This makes saved secrets work even when the user never
        # opened the WLAN's RADIUS/NAS edit tab.
        src_w = src_wlans.get(ssid)
        for srv_key, default_port in (("auth_servers", 1812), ("acct_servers", 1813)):
            rows = e.get(srv_key)
            if not rows and src_w is not None:
                parsed = getattr(src_w, srv_key, []) or []
                rows = []
                for s in parsed:
                    # ServerInfo objects parsed from ap.config carry .addrs
                    # (host[:port] list); the first addr is the primary.
                    addrs = getattr(s, "addrs", []) or []
                    host = ""
                    port = default_port
                    if addrs:
                        first = str(addrs[0])
                        if ":" in first:
                            h, _, p = first.rpartition(":")
                            host = h
                            try:
                                port = int(p)
                            except ValueError:
                                port = default_port
                        else:
                            host = first
                    if host:
                        rows.append({"host": host, "port": port, "secret": ""})
            cleaned: List[Dict[str, Any]] = []
            for r in rows or []:
                host = (r.get("host") or "").strip()
                if not host:
                    continue
                try:
                    port = int(r.get("port") or default_port)
                except (TypeError, ValueError):
                    port = default_port
                cleaned.append({
                    "host": host,
                    "port": port,
                    "secret": r.get("secret") or "",
                })
            # Fill blanks and append profile-only servers.
            cleaned = _apply_profile_to_seed(cleaned, srv_key, default_port)
            # Drop entries that still have no secret AFTER profile fallback —
            # we don't want to send Mist a server with an empty shared secret.
            cleaned = [r for r in cleaned if r.get("secret")]
            if cleaned:
                ui[srv_key] = cleaned

        wlans[ssid] = ui
    return {"wlans": wlans}


def _build_payloads(ap_info) -> List[Dict[str, Any]]:
    mapper = ConfigMapper(ap_info, user_inputs=_user_inputs_from_edits())
    payloads = mapper.build_wlan_payloads()
    # Apply config-wizard-only patches (e.g. SSID rename, enabled/hidden/bands overrides).
    edits = st.session_state.wlan_edits
    out = []
    for p in payloads:
        orig_ssid = p.get("ssid", "")
        e = edits.get(orig_ssid, {})
        patched = dict(p)
        if e.get("new_ssid") and e["new_ssid"] != orig_ssid:
            patched["ssid"] = e["new_ssid"]
        if "enabled" in e:
            patched["enabled"] = bool(e["enabled"])
        if "hidden" in e:
            patched["hide_ssid"] = bool(e["hidden"])
        if "bands" in e and e["bands"]:
            patched["bands"] = list(e["bands"])
        if "roam_mode" in e and e["roam_mode"]:
            patched["roam_mode"] = e["roam_mode"]
        out.append(patched)
    return out


def _has_edits(ssid: str) -> bool:
    e = st.session_state.wlan_edits.get(ssid, {})
    return any(v not in (None, "", [], {}) for v in e.values())


# ─────────────────────────────────────────────────────────────────────────────
# Sidebar
# ─────────────────────────────────────────────────────────────────────────────
_ss("nav_section", "guide")  # one of: guide | status | settings

with st.sidebar:
    # Brand row.
    st.markdown(
        "<div style='padding:4px 12px 12px 12px;font-weight:600;font-size:1rem;"
        "letter-spacing:-0.01em;color:var(--cw-ink);'>Config Wizard</div>",
        unsafe_allow_html=True,
    )

    # ── Nav list (Mail / System Settings style) ────────────────────────
    nav_items = [
        ("guide", "How it works"),
        ("status", "Status"),
        ("settings", "Settings"),
    ]
    for key, label in nav_items:
        is_active = st.session_state.nav_section == key
        if st.button(
            label,
            key=f"_nav_{key}",
            use_container_width=True,
            type="primary" if is_active else "secondary",
        ):
            st.session_state.nav_section = key
            st.rerun()

    st.divider()

    section = st.session_state.nav_section

    if section == "guide":
        st.markdown(
            "1. **Upload** an `ap.config` or AP support bundle\n"
            "2. **Connect** to your Mist org/site\n"
            "3. **Review & edit** each WLAN, then click **Deploy**"
        )

    elif section == "status":
        have_file = st.session_state.ap_info is not None
        conn = st.session_state.connection_status
        is_connected = bool(conn and conn[0])
        fp = "qa-pill-ok" if have_file else "qa-pill-todo"
        cp = "qa-pill-ok" if is_connected else "qa-pill-todo"
        sp = "qa-pill-ok" if st.session_state.selected_ssids else "qa-pill-todo"
        st.markdown(
            f"""
            <div>
              <span class="qa-pill {fp}">1 · File</span>
              <span class="qa-pill {cp}">2 · Connection</span>
              <span class="qa-pill {sp}">3 · Selection</span>
            </div>
            """,
            unsafe_allow_html=True,
        )

    elif section == "settings":
        st.markdown("**RADIUS profile**")
        _profiles = _load_radius_profiles().get("profiles", {})
        _names = ["(none)"] + sorted(_profiles.keys())
        # Apply any pending selection (set by Save button on previous run) BEFORE
        # the selectbox widget is instantiated to avoid StreamlitAPIException.
        _pending = st.session_state.pop("_radius_profile_pending", None)
        if _pending and _pending in _names:
            st.session_state.radius_profile = _pending
        if st.session_state.radius_profile not in _names:
            st.session_state.radius_profile = "(none)"
        st.selectbox(
            "Active profile",
            options=_names,
            key="radius_profile",
            help=(
                "Auto-fills shared secrets for matching RADIUS hosts. "
                "Edits made in any WLAN's RADIUS tab are saved back to the "
                "active profile automatically."
            ),
        )

        active = st.session_state.radius_profile
        if active != "(none)":
            # Auto-save: merge current WLAN-tab secrets into the active profile.
            _merge_into_profile(active)
            # Inline editor so the user can change host/port/secret without
            # opening a WLAN's RADIUS tab.
            prof = _load_radius_profiles().get("profiles", {}).get(active, {}) or {}
            for kind, label, default_port in (
                ("auth_servers", "Auth servers (1812)", 1812),
                ("acct_servers", "Acct servers (1813)", 1813),
            ):
                st.markdown(f"**{label}**")
                rows = list(prof.get(kind) or [])
                # Track how many input slots to show for this kind (persisted in
                # session_state). Always show at least one blank slot at the end.
                slots_key = f"_radius_slots_{active}_{kind}"
                base_slots = max(len(rows) + 1, st.session_state.get(slots_key, 1))
                st.session_state[slots_key] = base_slots

                edited_rows: List[Dict[str, Any]] = []
                for i in range(base_slots):
                    cur = rows[i] if i < len(rows) else {"host": "", "port": default_port, "secret": ""}
                    c1, c2 = st.columns([3, 1])
                    host = c1.text_input(
                        "Host" if i == 0 else " ",
                        value=cur.get("host") or "",
                        key=f"radius_{active}_{kind}_host_{i}",
                        placeholder="e.g. 192.168.1.3",
                        label_visibility="visible" if i == 0 else "collapsed",
                    )
                    port = c2.number_input(
                        "Port" if i == 0 else " ",
                        value=int(cur.get("port") or default_port),
                        min_value=1, max_value=65535, step=1,
                        key=f"radius_{active}_{kind}_port_{i}",
                        label_visibility="visible" if i == 0 else "collapsed",
                    )
                    secret = st.text_input(
                        "Shared secret" if i == 0 else " ",
                        value=cur.get("secret") or "",
                        key=f"radius_{active}_{kind}_secret_{i}",
                        type="password",
                        label_visibility="visible" if i == 0 else "collapsed",
                    )
                    edited_rows.append({"host": host, "port": port, "secret": secret})

                bc1, bc2, bc3 = st.columns(3)
                if bc1.button("➕ Add", key=f"radius_{active}_{kind}_add", use_container_width=True):
                    st.session_state[slots_key] = base_slots + 1
                    st.rerun()
                if bc2.button("🧹 Clear", key=f"radius_{active}_{kind}_clear", use_container_width=True):
                    st.session_state[slots_key] = max(len([r for r in edited_rows if (r.get("host") or "").strip()]), 1) + 1
                    st.rerun()

                cleaned = [
                    {
                        "host": (r.get("host") or "").strip(),
                        "port": int(r.get("port") or default_port),
                        "secret": r.get("secret") or "",
                    }
                    for r in edited_rows
                    if (r.get("host") or "").strip()
                ]
                dirty = cleaned != (prof.get(kind) or [])
                if bc3.button(
                    ("💾 Save" if dirty else "✓ Saved"),
                    key=f"radius_{active}_{kind}_save",
                    use_container_width=True,
                    type=("primary" if dirty else "secondary"),
                    disabled=not dirty,
                ):
                    data = _load_radius_profiles()
                    data.setdefault("profiles", {}).setdefault(active, {})[kind] = cleaned
                    _save_radius_profiles(data)
                    st.toast(f"Saved {label}", icon="✅")
                    st.rerun()
                st.divider()

            # ── RADIUS metadata (NAS-ID / NAS-IP) ────────────────────────
            st.markdown("**RADIUS metadata**")
            st.caption(
                "Applied to every WLAN unless overridden in that WLAN's RADIUS tab. "
                "Set NAS-ID here if your `ap.config` left it blank (parser note)."
            )
            _rm = _active_radius_meta()
            mc1, mc2 = st.columns(2)
            new_nas_id = mc1.text_input(
                "NAS ID",
                value=_rm.get("nas_id", ""),
                key=f"radius_meta_nasid_{active}",
                placeholder="e.g. mist-testbed-a",
            )
            new_nas_ip = mc2.text_input(
                "NAS IP",
                value=_rm.get("nas_ip", ""),
                key=f"radius_meta_nasip_{active}",
                placeholder="optional",
            )
            new_meta = {"nas_id": new_nas_id, "nas_ip": new_nas_ip}
            cleaned_meta = {k: (v or "").strip() for k, v in new_meta.items() if (v or "").strip()}
            meta_dirty = cleaned_meta != _rm
            if st.button(
                ("💾 Save RADIUS metadata" if meta_dirty else "✓ RADIUS metadata saved"),
                key=f"radius_meta_save_{active}",
                use_container_width=True,
                type=("primary" if meta_dirty else "secondary"),
                disabled=not meta_dirty,
            ):
                _save_radius_meta(active, new_meta)
                st.toast("Saved RADIUS metadata", icon="✅")
                st.rerun()

            # ── VLAN defaults ─────────────────────────────────────────────
            st.divider()
            st.markdown("**VLAN defaults**")
            st.caption(
                "Applied to every WLAN unless overridden in that WLAN's VLAN tab."
            )
            vd = dict(_active_vlan_defaults())
            vlan_mode_opts = ["", "untagged", "tagged", "pool", "dynamic"]
            cur_mode = vd.get("vlan_mode", "") or ""
            if cur_mode not in vlan_mode_opts:
                cur_mode = ""
            new_mode = st.selectbox(
                "Mode",
                options=vlan_mode_opts,
                index=vlan_mode_opts.index(cur_mode),
                key=f"vlan_def_mode_{active}",
                help="untagged=single VID · tagged=single VID · pool=list of VIDs · dynamic=RADIUS-assigned",
            )

            new_vd: Dict[str, Any] = {}
            if new_mode:
                new_vd["vlan_mode"] = new_mode

            if new_mode in ("untagged", "tagged"):
                vid_txt = st.text_input(
                    "VLAN ID",
                    value=str(vd.get("vlan_id") or ""),
                    key=f"vlan_def_vid_{active}",
                    placeholder="e.g. 100",
                )
                if vid_txt.strip().isdigit():
                    new_vd["vlan_id"] = int(vid_txt.strip())

            if new_mode == "pool":
                pool_txt = st.text_input(
                    "VLAN IDs (comma-separated)",
                    value=", ".join(str(x) for x in (vd.get("vlan_pool_ids") or [])),
                    key=f"vlan_def_pool_ids_{active}",
                    placeholder="e.g. 100, 200, 300",
                )
                ids = _parse_vid_list(pool_txt)
                if ids:
                    new_vd["vlan_pool_ids"] = ids

            if new_mode == "dynamic":
                pool_txt = st.text_input(
                    "Dynamic VLAN pool (comma-separated)",
                    value=", ".join(str(x) for x in (vd.get("vlan_pool") or [])),
                    key=f"vlan_def_dyn_pool_{active}",
                    placeholder="e.g. 10, 20, 30",
                )
                ids = _parse_vid_list(pool_txt)
                if ids:
                    new_vd["vlan_pool"] = ids
                def_vid = st.text_input(
                    "Default VLAN ID",
                    value=str(vd.get("default_vlan_id") or ""),
                    key=f"vlan_def_default_{active}",
                    placeholder="e.g. 1",
                )
                if def_vid.strip().isdigit():
                    new_vd["default_vlan_id"] = int(def_vid.strip())
                st.caption("VLAN name → ID map (optional)")
                names_seed = [
                    {"name": str(k), "vlan_id": int(v) if str(v).strip().isdigit() else v}
                    for k, v in (vd.get("vlan_names") or {}).items()
                ] or [{"name": "", "vlan_id": ""}]
                names_edited = st.data_editor(
                    names_seed,
                    num_rows="dynamic",
                    use_container_width=True,
                    key=f"vlan_def_names_{active}",
                    column_config={
                        "name": st.column_config.TextColumn("Name"),
                        "vlan_id": st.column_config.TextColumn("VLAN ID"),
                    },
                    hide_index=True,
                )
                names_map = {}
                for r in names_edited:
                    nm = (r.get("name") or "").strip()
                    vid = str(r.get("vlan_id") or "").strip()
                    if nm and vid.isdigit():
                        names_map[nm] = int(vid)
                if names_map:
                    new_vd["vlan_names"] = names_map

            # Save button (only enabled when something has changed).
            vlan_dirty = new_vd != vd
            if st.button(
                ("💾 Save VLAN defaults" if vlan_dirty else "✓ VLAN defaults saved"),
                key=f"vlan_def_save_{active}",
                use_container_width=True,
                type=("primary" if vlan_dirty else "secondary"),
                disabled=not vlan_dirty,
            ):
                _save_vlan_defaults(active, new_vd)
                st.toast("Saved VLAN defaults", icon="✅")
                st.rerun()

            # Delete profile (with confirm-once via checkbox).
            st.divider()
            confirm_key = f"_radius_profile_delete_confirm_{active}"
            confirm = st.checkbox(
                f"Confirm delete '{active}'",
                key=confirm_key,
                help="Tick to enable the delete button.",
            )
            if st.button(
                "🗑️ Delete profile",
                use_container_width=True,
                disabled=not confirm,
                type="secondary",
            ):
                data = _load_radius_profiles()
                data.get("profiles", {}).pop(active, None)
                _save_radius_profiles(data)
                st.session_state["_radius_profile_pending"] = "(none)"
                # Clean up the confirm checkbox state so the next profile starts fresh.
                st.session_state.pop(confirm_key, None)
                st.success(f"Deleted profile '{active}'.")
                st.rerun()
        else:
            new_name = st.text_input(
                "Create new profile",
                key="radius_profile_save_name",
                placeholder="e.g. testbed-A",
            )
            if st.button("Save", use_container_width=True, disabled=not new_name.strip()):
                _nm = new_name.strip()
                # Ensure the profile exists on disk even if no secrets are
                # collected yet (so the user can edit it from this panel).
                _data = _load_radius_profiles()
                _profiles = _data.setdefault("profiles", {})
                if _nm not in _profiles:
                    _profiles[_nm] = {"auth_servers": [], "acct_servers": []}
                    _save_radius_profiles(_data)
                # Then merge any in-memory WLAN-tab secrets (no-op on first run).
                _merge_into_profile(_nm, overwrite_empty=True)
                st.session_state["_radius_profile_pending"] = _nm
                st.success(f"Saved profile '{_nm}'.")
                st.rerun()
    st.divider()
    _ss("_show_dev_info", False)
    if st.button(
        ("Hide developer info" if st.session_state._show_dev_info else "Developer info"),
        key="_btn_dev_info",
        use_container_width=True,
    ):
        st.session_state._show_dev_info = not st.session_state._show_dev_info
        st.rerun()
    if st.session_state._show_dev_info:
        st.caption(f"Replicator: `{REPLICATOR_DIR}`")
        st.caption(f"Profiles: `{RADIUS_PROFILES_PATH}`")


# ─────────────────────────────────────────────────────────────────────────────
# Step 1 — Upload
# ─────────────────────────────────────────────────────────────────────────────
st.markdown("### Step 1 · Upload your config")

upload = st.file_uploader(
    "Drop an `ap.config` file or a `.tar.bz2` AP support bundle",
    type=None,
    help="Both raw ap.config files and full Mist AP support bundles are supported.",
    key="upload_widget",
)

if upload is not None and getattr(upload, "file_id", upload.name) != st.session_state.upload_file_id:
    _reset_upload_state()
    st.session_state.upload_name = upload.name
    st.session_state.upload_file_id = getattr(upload, "file_id", upload.name)
    try:
        with st.spinner(f"Parsing **{upload.name}**…"):
            uploaded_path = _save_upload(upload)
            outcome = _parse_upload(uploaded_path)
        st.session_state.ap_info = outcome.ap_info
        # Default selection: enabled WLANs only, but the UI lists all of them.
        st.session_state.selected_ssids = {w.ssid for w in outcome.ap_info.enabled_wlans}
    except Exception as exc:
        st.error(f"Could not parse the uploaded file: {exc}")

if st.session_state.ap_info is not None:
    ap_info = st.session_state.ap_info
    all_wlans = list(getattr(ap_info, "wlans", []) or [])
    enabled = [w for w in all_wlans if w.enabled]
    if not all_wlans:
        st.warning("No WLANs were found in this config.")
    else:
        c1, c2, c3, c4 = st.columns(4)
        c1.metric("AP", ap_info.ap_name or ap_info.ap_id or "—")
        c2.metric("Firmware", ap_info.firmware or "—")
        c3.metric("Total WLANs", len(all_wlans))
        c4.metric("Enabled WLANs", len(enabled))
        warnings = getattr(ap_info, "parse_warnings", []) or []
        # NAS-Identifier-blank notices are now actionable via
        # Settings → RADIUS metadata → NAS ID, so suppress them from the UI to
        # avoid scaring the user. They remain in `ap_info.parse_warnings` for
        # debugging.
        warnings = [w for w in warnings if "NAS Identifier" not in str(w)]
        if warnings:
            with st.expander(f"Parser notes ({len(warnings)})"):
                for w in warnings:
                    st.write(f"• {w}")
else:
    st.info("Drop a file above to get started.")


# ─────────────────────────────────────────────────────────────────────────────
# Step 2 — Connect
# ─────────────────────────────────────────────────────────────────────────────
st.markdown("### Step 2 · Connect to your Mist org")

col_a, col_b = st.columns(2)
with col_a:
    org_id = st.text_input(
        "Organization ID",
        value=os.environ.get("MIST_ORG_ID", ""),
        placeholder="UUID of your target org",
        key="org_id",
    )
    region = st.selectbox(
        "Cloud region",
        options=["global", "eu", "gc1"],
        index=0,
        key="region",
    )
with col_b:
    site_id = st.text_input(
        "Site ID",
        value=os.environ.get("MIST_SITE_ID", ""),
        placeholder="UUID of the target site",
        key="site_id",
    )
    token = st.text_input(
        "API token",
        value=os.environ.get("MIST_API_TOKEN", ""),
        type="password",
        help="Stored in memory only — never written to disk by Config Wizard.",
        key="token",
    )

test_col, status_col = st.columns([1, 3])
with test_col:
    test_clicked = st.button("🔌 Test connection", use_container_width=True)

if test_clicked:
    missing = [
        label
        for label, value in (
            ("Organization ID", org_id),
            ("Site ID", site_id),
            ("API token", token),
        )
        if not value.strip()
    ]
    if missing:
        st.session_state.connection_status = (False, "Missing: " + ", ".join(missing))
    else:
        try:
            client = MistAPIClient(
                api_token=token.strip(),
                org_id=org_id.strip(),
                site_id=site_id.strip(),
                region=region,
                dry_run=True,
            )
            me = client.get_self()
            org = client.get_org()
            site = client.get_site()
            who = me.get("email") or me.get("name") or "token"
            st.session_state.connection_status = (
                True,
                f"Connected as **{who}** → org **{org.get('name', '?')}** · site **{site.get('name', '?')}**",
            )
        except Exception as exc:
            st.session_state.connection_status = (False, f"Failed: {exc}")

with status_col:
    conn = st.session_state.connection_status
    if conn:
        ok, msg = conn
        (st.success if ok else st.error)(msg)


# ─────────────────────────────────────────────────────────────────────────────
# Step 3 — Review, edit, deploy
# ─────────────────────────────────────────────────────────────────────────────
st.markdown("### Step 3 · Review, edit per-WLAN, deploy")

ap_info = st.session_state.ap_info
all_wlans_in_cfg = list(getattr(ap_info, "wlans", []) or []) if ap_info else []
if not ap_info or not all_wlans_in_cfg:
    st.info("Upload a config above to see the WLANs that will be created.")
else:
    show_disabled = st.checkbox(
        "Include disabled WLANs from the config",
        value=True,
        help="Disabled WLANs from ap.config are shown but unchecked by default.",
    )
    enabled_wlans = [w for w in all_wlans_in_cfg if w.enabled or show_disabled]
    enabled_by_ssid = {w.ssid: w for w in enabled_wlans}

    # Build current payloads (reflects any edits).
    try:
        payloads = _build_payloads(ap_info)
    except Exception as exc:
        st.error(f"Could not build Mist payloads: {exc}")
        payloads = []
    payloads_by_ssid = {p.get("ssid", ""): p for p in payloads}
    st.session_state.preview_payloads = payloads

    # Overview table (read-only summary).
    def _summarise_vlan(wlan, edit: Dict[str, Any]) -> tuple[str, str]:
        """Return (mode, ids) strings for the overview row.

        Precedence:
          1. Per-WLAN edit (Step 3 → VLAN tab) — explicit user override
          2. Source ap.config (parsed vlan_info) — what the AP actually had
          3. Active profile vlan_defaults (Settings) — fallback only when the
             source had no VLAN configuration
        """
        vi = getattr(wlan, "vlan_info", None)
        vd = _active_vlan_defaults() or {}

        # 1) explicit edit
        mode = (edit.get("vlan_mode") or "").strip()
        if mode == "untagged":
            vid = edit.get("vlan_id") or vd.get("vlan_id") or getattr(vi, "default_vlan_id", "") or ""
            return "untagged", str(vid) if vid else "—"
        if mode in ("tagged", "pool"):
            ids = edit.get("vlan_pool_ids") or vd.get("vlan_pool_ids") or getattr(vi, "vlans", []) or []
            label = "pool" if mode == "pool" else "tagged"
            return label, ", ".join(str(x) for x in ids) if ids else "—"
        if mode == "dynamic":
            ids = (
                edit.get("vlan_pool")
                or vd.get("vlan_pool")
                or getattr(vi, "dynamic_vlan_ids", [])
                or []
            )
            default = edit.get("default_vlan_id") or vd.get("default_vlan_id") or getattr(vi, "default_vlan_id", "")
            ids_str = ", ".join(str(x) for x in ids) if ids else "—"
            return "dynamic", f"{ids_str} (default {default})" if default else ids_str

        # 2) parsed source — prefer over profile default so per-WLAN reality
        #    isn't masked by a global "untagged" fallback.
        if vi is not None:
            dyn_ids = list(getattr(vi, "dynamic_vlan_ids", []) or [])
            if getattr(vi, "dynamic_enabled", False) or dyn_ids:
                default = getattr(vi, "default_vlan_id", "") or ""
                ids_str = ", ".join(str(x) for x in dyn_ids) if dyn_ids else "—"
                return "dynamic (src)", f"{ids_str} (default {default})" if default else ids_str
            src_vlans = list(getattr(vi, "vlans", []) or [])
            if getattr(wlan, "vlan_pooling", False):
                return "pool (src)", ", ".join(str(x) for x in src_vlans) if src_vlans else "—"
            if len(src_vlans) > 1:
                return "tagged (src)", ", ".join(str(x) for x in src_vlans)
            if src_vlans:
                return "untagged (src)", str(src_vlans[0])
            if getattr(vi, "default_vlan_id", 0):
                return "untagged (src)", str(vi.default_vlan_id)

        # 3) profile default fallback (only when source had nothing)
        vd_mode = (vd.get("vlan_mode") or "").strip()
        if vd_mode == "untagged":
            return "untagged (profile)", str(vd.get("vlan_id") or "—")
        if vd_mode in ("tagged", "pool"):
            ids = vd.get("vlan_pool_ids") or []
            label = "pool" if vd_mode == "pool" else "tagged"
            return f"{label} (profile)", ", ".join(str(x) for x in ids) if ids else "—"
        if vd_mode == "dynamic":
            ids = vd.get("vlan_pool") or []
            default = vd.get("default_vlan_id") or ""
            ids_str = ", ".join(str(x) for x in ids) if ids else "—"
            return "dynamic (profile)", f"{ids_str} (default {default})" if default else ids_str

        return "—", "—"

    rows = []
    for w in enabled_wlans:
        e = st.session_state.wlan_edits.get(w.ssid, {})
        bands = e.get("bands") or w.bands or []
        vlan_mode, vlan_id = _summarise_vlan(w, e)
        rows.append(
            {
                "Deploy": w.ssid in st.session_state.selected_ssids,
                "SSID": e.get("new_ssid") or w.ssid,
                "Source SSID": w.ssid,
                "State": "enabled" if w.enabled else "disabled",
                "Bands": ", ".join(bands) if bands else "—",
                "Auth": ", ".join(getattr(w, "akm_types", []) or []) or w.auth_type or "open",
                "VLAN mode": vlan_mode,
                "VLAN ID": vlan_id,
                "NAS ID": e.get("nas_id") or w.nas_id or "—",
                "Edited": "✎" if _has_edits(w.ssid) else "",
            }
        )

    sel_col, btn_col = st.columns([3, 1])
    with sel_col:
        st.caption("Tick the WLANs you want to create / update. Click a WLAN below to edit it.")
    with btn_col:
        b1, b2 = st.columns(2)
        if b1.button("Select all", use_container_width=True):
            st.session_state.selected_ssids = {w.ssid for w in enabled_wlans}
            st.rerun()
        if b2.button("Clear", use_container_width=True):
            st.session_state.selected_ssids = set()
            st.rerun()

    edited = st.data_editor(
        rows,
        hide_index=True,
        use_container_width=True,
        disabled=["SSID", "Source SSID", "State", "Bands", "Auth", "VLAN mode", "VLAN ID", "NAS ID", "Edited"],
        column_config={
            "Deploy": st.column_config.CheckboxColumn("Deploy", default=True),
            "Edited": st.column_config.TextColumn("✎", help="This WLAN has unsaved edits applied"),
        },
        key="wlan_overview",
    )
    st.session_state.selected_ssids = {r["Source SSID"] for r in edited if r.get("Deploy")}

    st.markdown("#### Per-WLAN configuration")
    st.caption(
        "Expand each WLAN to override testbed-specific fields. Empty fields keep the value from the source config."
    )

    for w in enabled_wlans:
        e = _edit_for(w.ssid)
        is_psk = (w.auth_type or "").lower().startswith("psk") or any(
            "psk" in (a or "").lower() for a in (w.akm_types or [])
        )
        title = f"**{e.get('new_ssid') or w.ssid}**"
        if not w.enabled:
            title += " · _disabled in ap.config_"
        if _has_edits(w.ssid):
            title += " · ✎ edited"
        with st.expander(title, expanded=False):
            tabs = st.tabs(["Basics", "VLAN", "RADIUS / NAS", "Security", "Payload preview"])

            # ── Basics ──
            with tabs[0]:
                c1, c2, c3 = st.columns(3)
                e["new_ssid"] = c1.text_input(
                    "SSID name", value=e.get("new_ssid", w.ssid), key=f"ssid_{w.ssid}"
                )
                e["enabled"] = c2.checkbox(
                    "Enabled", value=bool(e.get("enabled", w.enabled)), key=f"en_{w.ssid}"
                )
                e["hidden"] = c3.checkbox(
                    "Hidden (no beacon)", value=bool(e.get("hidden", w.hidden)),
                    key=f"hi_{w.ssid}",
                )

                c4, c5 = st.columns(2)
                cur_bands = e.get("bands") or list(w.bands or [])
                e["bands"] = c4.multiselect(
                    "Bands", options=ALL_BANDS, default=cur_bands, key=f"bands_{w.ssid}"
                )
                roam_default = (e.get("roam_mode") or w.roam_mode or "NONE").upper()
                if roam_default not in ROAM_MODES:
                    roam_default = "NONE"
                e["roam_mode"] = c5.selectbox(
                    "Roam mode",
                    options=ROAM_MODES,
                    index=ROAM_MODES.index(roam_default),
                    key=f"roam_{w.ssid}",
                )

            # ── VLAN ──
            with tabs[1]:
                vlan_options = VLAN_MODES_DEFAULT
                cur_mode = e.get("vlan_mode", "")
                if cur_mode and cur_mode not in vlan_options:
                    vlan_options = vlan_options + [cur_mode]
                e["vlan_mode"] = st.selectbox(
                    "VLAN mode",
                    options=vlan_options,
                    index=vlan_options.index(cur_mode) if cur_mode in vlan_options else 0,
                    key=f"vlanmode_{w.ssid}",
                    help="Empty = keep value parsed from ap.config",
                )

                vi = getattr(w, "vlan_info", None)
                src_vlans = getattr(vi, "vlans", []) or []
                src_dyn_ids = getattr(vi, "dynamic_vlan_ids", []) or []
                src_default = getattr(vi, "default_vlan_id", None) or (
                    (getattr(vi, "default_vlan_id_pool", []) or [None])[0]
                )

                mode = (e.get("vlan_mode") or "").lower()

                if mode in ("", "untagged"):
                    e["vlan_id"] = st.text_input(
                        "VLAN ID",
                        value=str(e.get("vlan_id", "") or ""),
                        key=f"vlanid_{w.ssid}",
                        help="Single untagged VLAN ID.",
                    )

                elif mode == "tagged":
                    c1, c2 = st.columns(2)
                    e["vlan_id"] = c1.text_input(
                        "Single VLAN ID",
                        value=str(e.get("vlan_id", "") or ""),
                        key=f"vlanid_{w.ssid}",
                        help="Leave blank to use a pool below.",
                    )
                    default_pool = e.get("vlan_pool_ids")
                    if default_pool is None and len(src_vlans) > 1:
                        default_pool = ",".join(str(v) for v in src_vlans)
                    e["vlan_pool_ids"] = c2.text_input(
                        "VLAN pool (comma-separated)",
                        value=str(default_pool or ""),
                        key=f"vlanpool_t_{w.ssid}",
                        help="Two or more VIDs enables vlan_pooling.",
                    )

                elif mode == "pool":
                    default_pool = e.get("vlan_pool_ids")
                    if default_pool is None and src_vlans:
                        default_pool = ",".join(str(v) for v in src_vlans)
                    e["vlan_pool_ids"] = st.text_input(
                        "VLAN pool (comma-separated)",
                        value=str(default_pool or ""),
                        key=f"vlanpool_{w.ssid}",
                        help="List of VLAN IDs to load-balance across.",
                    )

                elif mode == "dynamic":
                    c1, c2 = st.columns([2, 1])
                    default_pool = e.get("vlan_pool")
                    if default_pool is None and src_dyn_ids:
                        default_pool = ",".join(str(v) for v in src_dyn_ids)
                    e["vlan_pool"] = c1.text_input(
                        "Dynamic VLAN pool (comma-separated VIDs)",
                        value=str(default_pool or ""),
                        key=f"vlanpool_d_{w.ssid}",
                        help="RADIUS-assigned VLANs available to clients.",
                    )
                    e["default_vlan_id"] = c2.text_input(
                        "Default VLAN ID",
                        value=str(e.get("default_vlan_id", "") or (src_default or "")),
                        key=f"defvlan_{w.ssid}",
                        help="Used when RADIUS does not return a VLAN.",
                    )
                    # Optional name override per VID.
                    pool_ids = _parse_vid_list(str(e.get("vlan_pool") or ""))
                    if pool_ids:
                        parsed_names = getattr(w, "dynamic_vlan_names", {}) or {}
                        current_names = e.get("vlan_names") or {}
                        rows = [
                            {
                                "VID": vid,
                                "Name": current_names.get(str(vid),
                                         parsed_names.get(str(vid), f"vlan{vid}")),
                            }
                            for vid in pool_ids
                        ]
                        edited = st.data_editor(
                            rows,
                            use_container_width=True,
                            hide_index=True,
                            disabled=["VID"],
                            key=f"vlannames_{w.ssid}",
                        )
                        e["vlan_names"] = {
                            str(r["VID"]): str(r.get("Name") or "").strip()
                            for r in edited if str(r.get("Name") or "").strip()
                        }

                if src_vlans:
                    st.caption(f"Source VLANs in ap.config: `{', '.join(map(str, src_vlans))}`")
                if src_dyn_ids:
                    st.caption(f"Source dynamic VLANs: `{', '.join(map(str, src_dyn_ids))}`")

            # ── RADIUS / NAS ──
            with tabs[2]:
                c1, c2 = st.columns(2)
                e["nas_id"] = c1.text_input(
                    "NAS ID", value=e.get("nas_id", w.nas_id), key=f"nasid_{w.ssid}"
                )
                e["nas_ip"] = c2.text_input(
                    "NAS IP", value=e.get("nas_ip", w.nas_ip), key=f"nasip_{w.ssid}"
                )
                st.markdown("##### RADIUS authentication servers")
                st.caption(
                    "Hosts/ports are pre-filled from ap.config. Add the shared secret "
                    "for each server (required \u2014 secrets are never parsed from the config)."
                )
                auth_seed = e.get("auth_servers")
                if auth_seed is None:
                    auth_seed = [
                        {"host": s.host, "port": int(s.port or 1812), "secret": ""}
                        for s in (w.auth_servers or [])
                    ]
                auth_seed = _apply_profile_to_seed(auth_seed, "auth_servers", 1812)
                auth_rows = _radius_editor(
                    auth_seed,
                    key=f"auth_srv_{w.ssid}",
                    default_port=1812,
                )
                e["auth_servers"] = auth_rows
                if any(r.get("host") and not r.get("secret") for r in auth_rows):
                    st.warning("One or more auth servers are missing a shared secret.")

                st.markdown("##### RADIUS accounting servers")
                acct_seed = e.get("acct_servers")
                if acct_seed is None:
                    acct_seed = [
                        {"host": s.host, "port": int(s.port or 1813), "secret": ""}
                        for s in (w.acct_servers or [])
                    ]
                acct_seed = _apply_profile_to_seed(acct_seed, "acct_servers", 1813)
                acct_rows = _radius_editor(
                    acct_seed,
                    key=f"acct_srv_{w.ssid}",
                    default_port=1813,
                )
                e["acct_servers"] = acct_rows

            # ── Security ──
            with tabs[3]:
                st.text_input(
                    "Auth type (read-only)",
                    value=w.auth_type or "open",
                    disabled=True,
                    key=f"auth_{w.ssid}",
                )
                st.text_input(
                    "AKMs (read-only)",
                    value=", ".join(w.akm_types or []) or "—",
                    disabled=True,
                    key=f"akm_{w.ssid}",
                )
                if is_psk:
                    e["psk"] = st.text_input(
                        "PSK / passphrase",
                        value=e.get("psk", ""),
                        type="password",
                        key=f"psk_{w.ssid}",
                        help="Required for PSK-based SSIDs. Leave empty to skip.",
                    )

            # ── Payload preview ──
            with tabs[4]:
                p = payloads_by_ssid.get(w.ssid)
                if p is None:
                    st.info("No payload was built for this WLAN.")
                else:
                    # Quick RADIUS sanity summary on top.
                    auth = p.get("auth_servers") or []
                    acct = p.get("acct_servers") or []
                    if auth or acct:
                        for kind_label, srvs in (("Auth", auth), ("Acct", acct)):
                            for s in srvs:
                                host = s.get("host", "")
                                port = s.get("port", "")
                                has_secret = bool(s.get("secret"))
                                badge = "✅ secret" if has_secret else "❌ secret missing"
                                st.write(f"• **{kind_label}** `{host}:{port}` — {badge}")
                    st.json(p, expanded=False)

    st.divider()
    opt_col, deploy_col = st.columns([2, 1])
    with opt_col:
        dry_run = st.checkbox(
            "Dry run — preview only, do not create WLANs",
            value=False,
            help="When checked, the app builds & validates the payloads but does NOT call the Mist API. Uncheck to actually create the WLANs.",
        )
        if dry_run:
            st.caption(
                "⚠️ Dry-run is ON — clicking Deploy will only preview the payloads. "
                "Uncheck the box above to push WLANs to Mist."
            )
    with deploy_col:
        deploy_label = "🧪 Preview (dry run)" if dry_run else "🚀 Deploy selected WLANs"
        deploy_clicked = st.button(
            deploy_label,
            type="primary",
            use_container_width=True,
            disabled=not st.session_state.selected_ssids,
        )

    if deploy_clicked:
        st.session_state.deploy_results = []
        missing = [
            label
            for label, value in (
                ("Organization ID", org_id),
                ("Site ID", site_id),
                ("API token", token),
            )
            if not value.strip()
        ]
        if missing:
            st.error("Please fill in: " + ", ".join(missing))
        else:
            try:
                client = MistAPIClient(
                    api_token=token.strip(),
                    org_id=org_id.strip(),
                    site_id=site_id.strip(),
                    region=region,
                    dry_run=dry_run,
                )
            except Exception as exc:
                st.error(f"Could not initialize Mist client: {exc}")
                client = None

            if client is not None:
                selected = [
                    p
                    for p in payloads
                    if (p.get("ssid") in st.session_state.selected_ssids)
                    or (
                        # Account for renamed SSIDs: payload ssid is the new name,
                        # but selected_ssids contains the *source* SSID.
                        next(
                            (
                                src
                                for src, ed in st.session_state.wlan_edits.items()
                                if ed.get("new_ssid") == p.get("ssid")
                                and src in st.session_state.selected_ssids
                            ),
                            None,
                        )
                        is not None
                    )
                ]
                if not selected:
                    payload_ssids = [p.get("ssid", "?") for p in payloads]
                    st.error(
                        "Nothing to deploy — built {n} payload(s) but none matched the {m} selected SSID(s)."
                        .format(n=len(payloads), m=len(st.session_state.selected_ssids))
                    )
                    with st.expander("Debug: payload vs selection", expanded=True):
                        st.write({
                            "selected_source_ssids": sorted(st.session_state.selected_ssids),
                            "built_payload_ssids": payload_ssids,
                            "wlan_edits_keys": sorted(st.session_state.wlan_edits.keys()),
                        })
                results: List[Dict[str, Any]] = []
                prog = st.progress(0.0, text="Starting…")
                started = time.time()
                for i, payload in enumerate(selected, start=1):
                    ssid = payload.get("ssid", f"wlan-{i}")
                    prog.progress(i / max(len(selected), 1), text=f"Deploying `{ssid}`…")
                    try:
                        created = client.create_wlan(payload)
                        results.append(
                            {
                                "SSID": ssid,
                                "Status": "dry-run" if dry_run else "ok",
                                "ID": (created or {}).get("id", "—") if created else "—",
                                "Message": "—",
                            }
                        )
                    except MistAPIError as exc:
                        results.append(
                            {"SSID": ssid, "Status": "error", "ID": "—", "Message": str(exc)}
                        )
                    except Exception as exc:
                        results.append(
                            {"SSID": ssid, "Status": "error", "ID": "—", "Message": str(exc)}
                        )
                prog.empty()
                elapsed = time.time() - started
                st.session_state.deploy_results = results
                ok_count = sum(1 for r in results if r["Status"] != "error")
                err_count = len(results) - ok_count
                verb = "previewed (dry run)" if dry_run else "deployed"
                if err_count == 0:
                    st.success(f"Done — {ok_count} WLAN(s) {verb} in {elapsed:.1f}s.")
                else:
                    st.warning(
                        f"Finished with {ok_count} ok and {err_count} error(s) in {elapsed:.1f}s."
                    )

    if st.session_state.deploy_results:
        st.dataframe(
            st.session_state.deploy_results,
            hide_index=True,
            use_container_width=True,
        )
        st.download_button(
            "Download results (JSON)",
            data=json.dumps(st.session_state.deploy_results, indent=2),
            file_name="config_wizard_results.json",
            mime="application/json",
        )
