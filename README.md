# Mist AP Config Replicator

Automates end-to-end replication of a Juniper Mist Access Point configuration
from a customer support bundle to a target Mist organisation/site via the
Mist Cloud REST API.

---

## Quick Start

```bash
pip install -r requirements.txt

python main.py \
  --bundle  /path/to/AP47_bundle.tar.bz2 \
  --token   $MIST_API_TOKEN \
  --org-id  <TARGET_ORG_UUID> \
  --site-id <TARGET_SITE_UUID>
```

Add `--dry-run` to preview all API payloads without touching the cloud.

## Streamlit UI

An MVP browser UI is included for local use or internal sharing on macOS/Linux.
It lets you upload a raw `ap.config` file or a full support bundle, review the
parsed WLANs, edit common parameters, preview the Mist API payloads, and deploy
the WLANs to a target site.

```bash
pip install -r requirements.txt
streamlit run streamlit_app.py
```

Or run it in Docker:

```bash
docker compose up --build
```

Then open `http://localhost:8501`.

Notes:

- `docker-compose.yml` maps `./logs` to `/app/logs` so audit logs survive container restarts
- set `MIST_API_TOKEN` in your shell before `docker compose up` if you want the token available inside the container
- this is the easiest path to share the tool with Mac users: they only need Docker Desktop and a browser

The UI supports:

- drag-and-drop upload of `ap.config` or `.tar/.tar.gz/.tar.bz2` bundles
- bulk actions across multiple SSIDs, including enable/disable, band replacement, and copying auth/VLAN/server settings from one WLAN to others
- per-WLAN editing for SSID, auth mode, bands, roaming, VLAN, NAS ID/IP,
  RADIUS/accounting/CoA server lists, and PSK fields
- read-only display of the exact parsed WLAN JSON for comparison
- payload preview before deployment
- changed-fields-only comparison tables, with optional raw unified diff
- deploy result export as JSON or CSV after each run
- full export bundle as a zip with session state, generated payloads, validation output, deploy results, and audit artifacts
- direct WLAN creation/update in Mist using the existing API client

The packaged desktop app supports:

- a native macOS window via WebKit instead of opening the default browser
- branded app icon and polished Finder DMG layout
- optional code signing and notarization when signing credentials are available

## macOS Launcher

For a double-clickable macOS launcher, use the helper scripts under `macos/`.

Run the app directly from Finder-compatible `.command` launcher:

```bash
./macos/run_mist_ap_replicator.command
```

Or build a simple `.app` wrapper that opens Terminal and starts the local UI:

```bash
chmod +x macos/run_mist_ap_replicator.command macos/build_macos_app.sh
./macos/build_macos_app.sh
open "macos/Mist AP Replicator.app"
```

To build a shareable macOS package that does not require a separate repo checkout on the target Mac:

```bash
chmod +x macos/build_portable_macos_bundle.sh
./macos/build_portable_macos_bundle.sh
open "dist/Mist AP Replicator macOS/Mist AP Replicator.app"
```

To build a real standalone macOS `.app` with an embedded payload and then wrap it in a `.dmg`:

```bash
chmod +x macos/build_standalone_macos_app.sh macos/build_dmg_app.sh macos/launch_embedded_app.sh
./macos/build_standalone_macos_app.sh
./macos/build_dmg_app.sh
open "dist/Mist_AP_Replicator.dmg"
```

The standalone builder caches the embedded runtime under `dist/embedded_venv_cache/`, keyed by the embedded Python version and `requirements.txt` hash. Rebuilds reuse that cache instead of reinstalling dependencies every time.

Optional signing and notarization:

```bash
export MIST_CODESIGN_IDENTITY="Developer ID Application: Your Name (TEAMID)"
export MIST_NOTARY_PROFILE="mist-ap-notary"
./macos/build_dmg_app.sh
```

## macOS Release Workflow

Use this flow when you want a DMG that passes Gatekeeper on another Mac.

1. Confirm your Developer ID signing identity is available:

```bash
security find-identity -v -p codesigning
```

2. Store a notarytool profile once on the build machine:

```bash
xcrun notarytool store-credentials "mist-ap-notary" \
  --apple-id "you@example.com" \
  --team-id "TEAMID" \
  --password "app-specific-password"
```

3. Export the identity and notary profile, then build the signed and notarized DMG:

```bash
export MIST_CODESIGN_IDENTITY="Developer ID Application: Your Name (TEAMID)"
export MIST_NOTARY_PROFILE="mist-ap-notary"
./macos/build_dmg_app.sh
```

4. Verify the final artifacts:

```bash
chmod +x macos/verify_release_artifacts.sh
./macos/verify_release_artifacts.sh
```

Notes:

- unsigned local builds are ad hoc signed for bundle integrity, but Gatekeeper will still reject them until you sign with a Developer ID certificate and notarize the DMG
- `macos/sign_app.sh` signs the generated `.app` with hardened runtime entitlements from `macos/entitlements.plist`
- `macos/notarize_dmg.sh` submits the DMG, waits for completion, and staples both the `.app` and `.dmg`

To create the keychain profile used above:

```bash
xcrun notarytool store-credentials "mist-ap-notary" \
  --apple-id "you@example.com" \
  --team-id "TEAMID" \
  --password "app-specific-password"
```

Notes:

- the launcher auto-creates `.venv` and installs requirements if needed
- the generated `.app` is a launcher for this repo checkout; share the repo folder together with the app if another Mac will run it
- the portable bundle under `dist/` packages its own app copy, launcher, and source tree for easier sharing between Macs
- the standalone app installs and updates its embedded payload under `~/Library/Application Support/Mist AP Replicator/app`
- the DMG is the cleanest distribution format for another Mac: drag the app to Applications, then launch it normally
- the native desktop window is backed by the local Streamlit service on `127.0.0.1:8501`

---

## Architecture

```
mist-ap-replicator/
├── main.py                    ← CLI entry point / orchestrator
├── parser/
│   ├── archive_extractor.py   ← Safely extracts .tar.bz2 / .tar.gz bundles
│   └── ap_config_parser.py    ← Parses Go struct text ap.config (JSON fallback)
├── mapper/
│   └── config_mapper.py       ← Maps parsed config → Mist API payloads
├── validator/
│   └── config_validator.py    ← Pre-flight compatibility checks
├── prompter/
│   └── user_prompter.py       ← Interactive collection of secrets/choices
├── api/
│   ├── endpoints.py           ← URL constants for all Mist API endpoints
│   └── mist_client.py         ← HTTP client (auth, dry-run, idempotency)
├── logger/
│   └── audit_logger.py        ← Structured NDJSON audit log + report
├── logs/                      ← Audit log output directory (auto-created)
└── utils/
    ├── wlan_html_report.py    ← HTML WLAN feature report (opened after parse)
    └── helpers.py             ← Shared small utilities
```

---

## Execution Flow

```
                  ┌─────────────────────────────┐
                  │  INPUT: .tar.bz2 bundle      │
                  └──────────────┬──────────────┘
                                 │
                  ┌──────────────▼──────────────┐
           Step 1 │   ArchiveExtractor           │
                  │   • Safe tar extraction       │
                  │   • Locate ep_config.json     │
                  │   • Locate hostapd/*.conf     │
                  └──────────────┬──────────────┘
                                 │
                  ┌──────────────▼──────────────┐
           Step 2 │   APConfigParser             │
                  │   • Parse JSON EP config      │
                  │   • Extract WLANs, radios     │
                  │   • Extract VLAN / RADIUS /   │
                  │     RadSec metadata           │
                  │   • NO secrets stored          │
                  └──────────────┬──────────────┘
                                 │  APInfo
                  ┌──────────────▼──────────────┐
           Step 3 │   MistAPIClient              │
                  │   • Authenticate (token)      │
                  │   • Fetch target site info    │
                  │   • Fetch target devices      │
                  └──────────────┬──────────────┘
                                 │
                  ┌──────────────▼──────────────┐
           Step 4 │   ConfigValidator            │
                  │   • AP model compatibility   │
                  │   • WLAN count limits         │
                  │   • RADIUS host present?      │
                  │   • RadSec notes              │
                  │   • Mist Edge availability    │
                  └──────────────┬──────────────┘
                        pass │   │ fail → abort
                             │
                  ┌──────────▼──────────────────┐
           Step 5 │   UserPrompter               │
                  │   • PSK per WLAN              │
                  │   • RADIUS auth secrets       │
                  │   • RADIUS acct secrets       │
                  │   • RadSec CA/client certs    │
                  │   • VLAN mode + IDs           │
                  │   • Mist Edge enablement      │
                  └──────────┬──────────────────┘
                             │  user_inputs dict
                  ┌──────────▼──────────────────┐
           Step 6 │   ConfigMapper               │
                  │   • Build WLAN API payloads   │
                  │   • Build device payload      │
                  │   • Merge secrets             │
                  └──────────┬──────────────────┘
                             │  List[payload]
                  ┌──────────▼──────────────────┐
           Step 7 │   MistAPIClient.create_wlan  │
                  │   • Idempotency check         │
                  │   • POST /sites/{id}/wlans    │
                  │   • PUT  /sites/{id}/devices  │
                  └──────────┬──────────────────┘
                             │
                  ┌──────────▼──────────────────┐
           Step 8 │   compare_configs()          │
                  │   GET current deployed WLANs │
                  │   → matched / missing / extra │
                  └──────────┬──────────────────┘
                             │
                  ┌──────────▼──────────────────┐
                  │   AuditLogger                │
                  │   NDJSON log + Markdown rpt  │
                  └─────────────────────────────┘
```

---

## Parsed Config Schema (APInfo)

```json
{
  "ap_id":             "uuid",
  "ap_mac":            "5c:5b:35:xx:xx:xx",
  "ap_name":           "AP-Lobby",
  "ap_model":          "AP43",
  "firmware":          "0.14.28776",
  "org_id":            "uuid",
  "site_id":           "uuid",
  "country":           "US",
  "mist_edge_enabled": false,
  "radios": [
    { "band": "24", "band_label": "2.4GHz", "channel": 6, "power": 17 },
    { "band": "5",  "band_label": "5GHz",   "channel": 36, "power": 17 }
  ],
  "wlans": [
    {
      "ssid":       "CorpWLAN",
      "auth_type":  "eap",
      "bands":      ["24", "5"],
      "akm_types":  ["WPA2-EAP"],
      "auth_servers": [{ "host": "radius.corp.com", "port": 1812, "secret": "" }],
      "acct_servers": [{ "host": "radius.corp.com", "port": 1813, "secret": "" }],
      "radsec":  { "enabled": false, "addrs": [] },
      "vlan":    { "vlans": ["100"], "dynamic_enabled": false, ... },
      "roam_mode": "none"
    }
  ]
}
```

## Example API Payload (WLAN)

```json
{
  "ssid": "CorpWLAN",
  "bands": ["2.4", "5"],
  "auth": { "type": "eap" },
  "auth_servers": [
    { "host": "radius.corp.com", "port": 1812, "secret": "***" }
  ],
  "acct_servers": [
    { "host": "radius.corp.com", "port": 1813, "secret": "***" }
  ],
  "vlan_enabled": true,
  "vlan_id": 100
}
```

---

## Secrets File

Pass `--secrets-file <path>` to pre-populate all credentials and skip interactive
prompts. Generate a template from any bundle with:

```bash
python main.py --bundle /path/to/bundle.tar.bz2 --org-id <UUID> --generate-secrets-template
```

Key fields:

```yaml
mist_api_token: <TOKEN>          # Mist API token for the target org
psk: <passphrase>                # Shared PSK for all PSK/RPSK WLANs
rpsk_default_vlan_id: 1          # Default VLAN for RPSK fallback clients

radius:
  auth_servers:
    - host: 192.168.1.1
      port: 1812
      secret: <secret>
  nas_id: my-nas
  nas_ip: 10.0.0.1
  acct_servers:
    - host: 192.168.1.1
      port: 1813
      secret: <secret>

coa:
  - ip: 10.0.0.1
    port: 3799
    secret: <secret>

radsec:
  enabled: true
  server_name: radsec.example.com
  servers:
    - host: radsec.example.com
      port: 2083

vlan:
  tagged_id: 100
  pool_ids: [10, 20, 100]

mist_edge:
  enabled: false
  cluster: ""
```

> The `mist_api_token` field in the secrets file is an alternative to `--token` / `MIST_API_TOKEN`.
> Secrets files should **never** be committed to version control.

---

## CLI Reference

| Flag | Description |
|------|-------------|
| `--bundle` / `-b` | Path to `.tar.bz2` support bundle **(required)** |
| `--token` / `-t` | Mist API token (or `MIST_API_TOKEN` env var, or `mist_api_token` in secrets file) |
| `--org-id` / `-o` | Target organisation UUID **(required)** |
| `--site-id` / `-s` | Target site UUID |
| `--region` / `-r` | `global` (default), `eu`, `gc1` |
| `--secrets-file` | YAML file with PSK, RADIUS, VLAN, CoA, RadSec, token |
| `--generate-secrets-template` | Parse bundle, write secrets YAML template, then exit |
| `--wlan-template` | Deploy into an org-level WLAN template instead of directly to a site |
| `--dry-run` | Preview payloads without API calls |

---

## WLAN Templates

Instead of deploying WLANs directly to a site, you can push them into an
**org-level WLAN template**. This is useful when the same WLAN config needs
to be rolled out to multiple sites.

```bash
# Create a new org template called "Branch-Standard" and populate it
python main.py \
  --bundle /path/to/bundle.tar.bz2 \
  --org-id <TARGET_ORG_UUID> \
  --secrets-file preksha_secrets.yaml \
  --wlan-template "Branch-Standard"

# Create the template AND attach it to a specific site
python main.py \
  --bundle /path/to/bundle.tar.bz2 \
  --org-id <TARGET_ORG_UUID> \
  --site-id <TARGET_SITE_UUID> \
  --secrets-file preksha_secrets.yaml \
  --wlan-template "Branch-Standard"
```

**Behaviour:**
- If a template with the given name already exists, its WLANs are updated.
- If it does not exist, a new template is created.
- Combine with `--site-id` to also attach the template to that site after creation.
- Without `--site-id`, the template is created at org level only (no site attachment).

---
| `--non-interactive` | Skip all prompts (CI mode; requires `--secrets-file`) |
| `--check-radius` | TCP-probe RADIUS servers before deploy |
| `--log-dir` | Audit log directory (default: `logs/`) |
| `--report` | Print Markdown report after completion |
| `--dump-parsed` | Print parsed JSON config and exit |
| `--wlans-only` | Skip device-level config push |

---

## Security Notes

* **No customer secrets are ever stored or forwarded.**  PSK values, RADIUS
  shared secrets, and RadSec private keys from the source bundle are
  intentionally discarded.  The operator supplies fresh values for the target
  environment.
* The API token is accepted via env var (`MIST_API_TOKEN`) — never hard-code
  it in scripts or config files.
* Archive extraction is guarded against path-traversal attacks.
* Audit logs contain no secret values; secrets are redacted before writing.

---

## Extensibility

| What | Where |
|------|-------|
| Add a new config field to parse | `parser/ap_config_parser.py` → `_parse_wlan()` |
| Add a new API payload field | `mapper/config_mapper.py` → `_build_wlan_payload()` |
| Add a new validation check | `validator/config_validator.py` → new `_check_*` method |
| Add a new prompt | `prompter/user_prompter.py` → `_collect_wlan()` |
| Add a new Mist API call | `api/mist_client.py` + `api/endpoints.py` |
| Add a secrets file field | `prompter/user_prompter.py` → read from `sec` dict |

---

## Supported WLAN Auth Types

| Source config | Mist API `auth.type` | Notes |
|---|---|---|
| WPA3-PSK (SAE) | `psk` + `pairwise: ["wpa3"]` | SAE transition supported |
| WPA2-PSK | `psk` | Standard AES/CCMP |
| WPA2-PSK TKIP | `psk-wpa2-tkip` | Detected from `Pairwise.TKIP:true` |
| WPA/WPA2 mixed | `psk` + pairwise list | WPA1 ciphers present in source |
| WPA2-EAP (802.1X) | `eap` | RADIUS auth + optional acct |
| Dynamic PSK (RPSK) | `psk` + `dynamic_psk` | RADIUS or Mist cloud PSK lookup |
| Open / OWE | `open` | OWE transition also supported |
| WEP | `wep` | Legacy; key index preserved |
