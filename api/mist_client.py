"""
Mist Cloud API v1 HTTP client.

Features
--------
* Bearer-token authentication (API token from env or explicit arg)
* Per-request ``X-FROM`` header (required by org policy)
* Idempotency: checks for existing WLAN by SSID before creating
* Dry-run mode: shows what *would* be sent without touching the cloud
* Rate-limit awareness: backs off on HTTP 429
* Structured error handling with descriptive exceptions
"""
from __future__ import annotations

import json
import logging
import os
import time
from typing import Any, Dict, List, Optional

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from api.endpoints import url_for

logger = logging.getLogger(__name__)

_DEFAULT_TIMEOUT = 30          # seconds per request
_RATE_LIMIT_BACKOFF = 10       # seconds to wait after HTTP 429
_MAX_RETRIES = 3
_X_FROM = "mist-ap-replicator"


class MistAPIError(Exception):
    """Raised when the Mist API returns an unexpected error response."""
    def __init__(self, status_code: int, message: str, body: Any = None) -> None:
        super().__init__(f"HTTP {status_code}: {message}")
        self.status_code = status_code
        self.body = body


class MistAPIClient:
    """
    Thin wrapper around the Mist Cloud v1 REST API.

    Parameters
    ----------
    api_token : str or None
        Mist API token.  Falls back to ``MIST_API_TOKEN`` env variable.
    org_id : str
        Target organisation UUID.
    site_id : str
        Target site UUID.
    region : str
        Cloud region: ``"global"`` (default), ``"eu"``, or ``"gc1"``.
    dry_run : bool
        When True, log what *would* happen without making any mutating calls.
    timeout : int
        Per-request timeout in seconds.
    """

    def __init__(
        self,
        api_token: Optional[str] = None,
        org_id: str = "",
        site_id: str = "",
        region: str = "global",
        dry_run: bool = False,
        timeout: int = _DEFAULT_TIMEOUT,
    ) -> None:
        token = api_token or os.environ.get("MIST_API_TOKEN", "")
        if not token:
            raise ValueError(
                "No API token supplied. Use --token flag, "
                "set MIST_API_TOKEN env var, or enter it when prompted."
            )
        self.org_id   = org_id
        self.site_id  = site_id
        self.region   = region
        self.dry_run  = dry_run
        self.timeout  = timeout

        self._session = self._build_session(token)

    # ── self / auth ───────────────────────────────────────────────────────────

    def get_self(self) -> Dict[str, Any]:
        """Verify credentials and return the authenticated user/token info."""
        return self._get("self")

    # ── org ───────────────────────────────────────────────────────────────────

    def get_org(self) -> Dict[str, Any]:
        return self._get("org", org_id=self.org_id)

    def get_org_sites(self) -> List[Dict[str, Any]]:
        return self._get("org_sites", org_id=self.org_id)  # type: ignore[return-value]

    # ── site ──────────────────────────────────────────────────────────────────

    def get_site(self) -> Dict[str, Any]:
        return self._get("site", site_id=self.site_id)

    def get_site_devices(self) -> List[Dict[str, Any]]:
        return self._get("site_devices", site_id=self.site_id)  # type: ignore[return-value]

    # ── WLANs ─────────────────────────────────────────────────────────────────

    def get_site_wlans(self) -> List[Dict[str, Any]]:
        """Return all WLANs currently configured on the target site."""
        result = self._get("site_wlans", site_id=self.site_id)
        return result if isinstance(result, list) else []

    def get_wlan_from_site(self, site_id: str, wlan_id: str) -> Optional[Dict[str, Any]]:
        """Fetch a single WLAN from any site by its ID (used to read source config)."""
        try:
            return self._get("site_wlan", site_id=site_id, wlan_id=wlan_id)  # type: ignore[return-value]
        except Exception as exc:
            logger.debug("Could not fetch source WLAN %s from site %s: %s", wlan_id, site_id, exc)
            return None

    def create_wlan(self, payload: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        """
        Create or update a WLAN on the target site (idempotent).

        If a WLAN with the same SSID already exists it is updated (PUT) with
        the full replicated payload so no field is left stale.
        """
        ssid = payload.get("ssid", "")
        existing = self._find_wlan_by_ssid(ssid)
        if existing:
            wlan_id = existing.get("id", "")
            logger.info("WLAN %r already exists (id=%s) — updating with replicated config.",
                        ssid, wlan_id)
            return self.update_wlan(wlan_id, payload)

        if self.dry_run:
            logger.info("[DRY-RUN] Would POST /sites/%s/wlans: %s",
                        self.site_id, json.dumps(payload, indent=2))
            return None

        return self._post("site_wlans", payload, site_id=self.site_id)

    def update_wlan(
        self, wlan_id: str, payload: Dict[str, Any]
    ) -> Optional[Dict[str, Any]]:
        """Update an existing WLAN by ID."""
        if self.dry_run:
            logger.info("[DRY-RUN] Would PUT /sites/%s/wlans/%s: %s",
                        self.site_id, wlan_id, json.dumps(payload, indent=2))
            return None
        return self._put("site_wlan", payload,
                         site_id=self.site_id, wlan_id=wlan_id)

    def delete_wlan(self, wlan_id: str) -> None:
        if self.dry_run:
            logger.info("[DRY-RUN] Would DELETE /sites/%s/wlans/%s",
                        self.site_id, wlan_id)
            return
        self._delete("site_wlan", site_id=self.site_id, wlan_id=wlan_id)

    # ── WLAN Templates (org-level) ────────────────────────────────────────────

    def get_org_templates(self) -> List[Dict[str, Any]]:
        """Return all WLAN templates in the org."""
        result = self._get("org_templates", org_id=self.org_id)
        return result if isinstance(result, list) else []

    def create_org_template(self, name: str) -> Optional[Dict[str, Any]]:
        """Create a new org-level WLAN template with the given name."""
        payload = {"name": name}
        if self.dry_run:
            logger.info("[DRY-RUN] Would POST /orgs/%s/templates: name=%r",
                        self.org_id, name)
            return {"id": "dry-run-template-id", "name": name}
        return self._post("org_templates", payload, org_id=self.org_id)

    def create_template_wlan(
        self, template_id: str, payload: Dict[str, Any]
    ) -> Optional[Dict[str, Any]]:
        """
        Create or update an org-level WLAN associated with *template_id*.

        Mist represents template WLANs as ordinary org-level WLANs
        (POST /orgs/{org_id}/wlans) with a ``template_id`` field set.
        Idempotent: if a WLAN with the same SSID already exists in the
        org and belongs to the same template it is updated (PUT).
        """
        ssid = payload.get("ssid", "")
        # Inject template_id into payload
        wlan_payload = dict(payload)
        wlan_payload["template_id"] = template_id

        # Check if an org-level WLAN with this SSID+template already exists
        existing = self._find_org_template_wlan_by_ssid(template_id, ssid)
        if existing:
            wlan_id = existing.get("id", "")
            logger.info("Org template WLAN %r already exists (id=%s) — updating.",
                        ssid, wlan_id)
            if self.dry_run:
                logger.info("[DRY-RUN] Would PUT org WLAN %r (template=%s)", ssid, template_id)
                return None
            return self._put("org_wlan", wlan_payload,
                             org_id=self.org_id, wlan_id=wlan_id)

        if self.dry_run:
            logger.info("[DRY-RUN] Would POST /orgs/%s/wlans: ssid=%r template_id=%s",
                        self.org_id, ssid, template_id)
            return None
        return self._post("org_wlans", wlan_payload, org_id=self.org_id)

    def attach_template_to_site(
        self, template_id: str, site_id: str
    ) -> Optional[Dict[str, Any]]:
        """
        Attach a WLAN template to a site by updating the template's
        ``applies.site_ids`` list (adds site_id if not already present).
        """
        try:
            tmpl = self._get("org_template", org_id=self.org_id,
                             template_id=template_id)
        except MistAPIError as exc:
            logger.warning("Could not fetch template %s to attach site: %s",
                           template_id, exc)
            return None

        applies = tmpl.get("applies") or {}
        site_ids: List[str] = list(applies.get("site_ids") or [])
        if site_id in site_ids:
            logger.info("Site %s already in template %s applies.", site_id, template_id)
            return tmpl

        site_ids.append(site_id)
        applies["site_ids"] = site_ids
        update_payload = {"applies": applies}

        if self.dry_run:
            logger.info("[DRY-RUN] Would PUT /orgs/%s/templates/%s applies.site_ids=%s",
                        self.org_id, template_id, site_ids)
            return None
        return self._put("org_template", update_payload,
                         org_id=self.org_id, template_id=template_id)

    def _find_org_template_wlan_by_ssid(
        self, template_id: str, ssid: str
    ) -> Optional[Dict[str, Any]]:
        """Return the first org-level WLAN matching *ssid* in *template_id*, or None."""
        try:
            wlans = self._get("org_wlans", org_id=self.org_id)
            if isinstance(wlans, list):
                for w in wlans:
                    if w.get("ssid") == ssid and w.get("template_id") == template_id:
                        return w
        except MistAPIError:
            pass
        return None

    def create_site_psk(self, ssid: str, name: str, passphrase: str,
                        vlan_id: Optional[int] = None) -> Optional[Dict[str, Any]]:
        """Create a single site-level PSK entry for a private WLAN."""
        payload: Dict[str, Any] = {
            "ssid":       ssid,
            "name":       name,
            "passphrase": passphrase,
            "usage":      "multi",
        }
        if vlan_id:
            payload["vlan_id"] = vlan_id
        if self.dry_run:
            logger.info("[DRY-RUN] Would POST /sites/%s/psks: %s",
                        self.site_id, json.dumps(payload))
            return None
        return self._post("site_psks", payload, site_id=self.site_id)

    # ── Device ────────────────────────────────────────────────────────────────

    def update_device(
        self, device_id: str, payload: Dict[str, Any]
    ) -> Optional[Dict[str, Any]]:
        if self.dry_run:
            logger.info("[DRY-RUN] Would PUT /sites/%s/devices/%s: %s",
                        self.site_id, device_id, json.dumps(payload, indent=2))
            return None
        return self._put("site_device", payload,
                         site_id=self.site_id, device_id=device_id)

    # ── helpers ───────────────────────────────────────────────────────────────

    def _find_wlan_by_ssid(self, ssid: str) -> Optional[Dict[str, Any]]:
        """Return the first existing WLAN matching *ssid*, or None."""
        for wlan in self.get_site_wlans():
            if wlan.get("ssid") == ssid:
                return wlan
        return None

    # ── HTTP primitives ───────────────────────────────────────────────────────

    def _get(self, endpoint_key: str, **kwargs: str) -> Any:
        url = url_for(self.region, endpoint_key, **kwargs)
        return self._request("GET", url)

    def _post(
        self, endpoint_key: str, body: Dict[str, Any], **kwargs: str
    ) -> Any:
        url = url_for(self.region, endpoint_key, **kwargs)
        return self._request("POST", url, json=body)

    def _put(
        self, endpoint_key: str, body: Dict[str, Any], **kwargs: str
    ) -> Any:
        url = url_for(self.region, endpoint_key, **kwargs)
        return self._request("PUT", url, json=body)

    def _delete(self, endpoint_key: str, **kwargs: str) -> None:
        url = url_for(self.region, endpoint_key, **kwargs)
        self._request("DELETE", url)

    def _request(
        self, method: str, url: str, **kwargs: Any
    ) -> Any:
        logger.debug("%s %s", method, url)
        for attempt in range(1, _MAX_RETRIES + 1):
            resp = self._session.request(
                method, url, timeout=self.timeout, **kwargs
            )
            if resp.status_code == 429:
                wait = _RATE_LIMIT_BACKOFF * attempt
                logger.warning("Rate-limited (HTTP 429). Waiting %ds …", wait)
                time.sleep(wait)
                continue
            self._raise_for_status(resp)
            if resp.status_code == 204 or not resp.content:
                return None
            return resp.json()

        raise MistAPIError(429, "Rate-limit persists after retries.")

    @staticmethod
    def _raise_for_status(resp: requests.Response) -> None:
        if resp.ok:
            return
        try:
            body = resp.json()
            msg = body.get("detail") or body.get("message") or str(body)
        except Exception:
            msg = resp.text[:200]
        raise MistAPIError(resp.status_code, msg, body=resp.text)

    # ── session factory ───────────────────────────────────────────────────────

    @staticmethod
    def _build_session(token: str) -> requests.Session:
        session = requests.Session()
        session.headers.update({
            "Authorization": f"Token {token}",
            "Content-Type":  "application/json",
            "X-FROM":        _X_FROM,
        })
        retry = Retry(
            total=_MAX_RETRIES,
            backoff_factor=1,
            status_forcelist=[500, 502, 503, 504],
            allowed_methods=["GET", "POST", "PUT", "DELETE"],
            raise_on_status=False,
        )
        adapter = HTTPAdapter(max_retries=retry)
        session.mount("https://", adapter)
        return session
