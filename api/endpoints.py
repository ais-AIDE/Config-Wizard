"""
Mist Cloud API v1 endpoint constants.

Regions supported:
  global  – api.mist.com          (default)
  eu      – api.eu.mist.com
  gc1     – api.gc1.mist.com
"""
from typing import Dict

_BASES: Dict[str, str] = {
    "global": "https://api.mist.com/api/v1",
    "eu":     "https://api.eu.mist.com/api/v1",
    "gc1":    "https://api.gc1.mist.com/api/v1",
}

DEFAULT_REGION = "global"


def base_url(region: str = DEFAULT_REGION) -> str:
    """Return the API base URL for the given region code."""
    url = _BASES.get(region.lower())
    if url is None:
        raise ValueError(
            f"Unknown region {region!r}. Valid choices: {sorted(_BASES)}"
        )
    return url


# ── Endpoint path templates (formatted with str.format_map) ──────────────────
ENDPOINTS = {
    # Self / authentication
    "self":               "/self",

    # Organisation
    "org":                "/orgs/{org_id}",
    "org_sites":          "/orgs/{org_id}/sites",
    "org_wlans":          "/orgs/{org_id}/wlans",
    "org_wlan":           "/orgs/{org_id}/wlans/{wlan_id}",
    "org_devices":        "/orgs/{org_id}/devices/search",

    # Site
    "site":               "/sites/{site_id}",
    "site_wlans":         "/sites/{site_id}/wlans",
    "site_wlan":          "/sites/{site_id}/wlans/{wlan_id}",
    "site_psks":          "/sites/{site_id}/psks",
    "site_devices":       "/sites/{site_id}/devices",
    "site_device":        "/sites/{site_id}/devices/{device_id}",
    "site_device_stats":  "/sites/{site_id}/stats/devices",
    "site_device_stat":   "/sites/{site_id}/stats/devices/{device_id}",

    # WLAN Templates (org-level)
    # Templates hold applies.site_ids; WLANs are org-level with template_id set
    "org_templates":  "/orgs/{org_id}/templates",
    "org_template":   "/orgs/{org_id}/templates/{template_id}",
}


def url_for(region: str, endpoint_key: str, **kwargs: str) -> str:
    """
    Build a full API URL.

    Example::

        url_for("global", "site_wlans", site_id="abc-123")
        # → https://api.mist.com/api/v1/sites/abc-123/wlans
    """
    path_tmpl = ENDPOINTS[endpoint_key]
    path = path_tmpl.format_map(kwargs)
    return base_url(region).rstrip("/") + path
