# Config Wizard

A friendly Mist WLAN creator. Upload an `ap.config` file (or AP support
bundle), connect to your Mist org, pick the WLANs you want, and click
**Deploy**. Config Wizard wraps the proven parser / mapper / API code from
[`mist-ap-replicator`](../mist-ap-replicator) in a polished 3-step wizard.

## Features

- 3-step wizard: **Upload → Connect → Review & Deploy**
- One-click **connection test** (`get_self` + `get_org` + `get_site`)
- WLAN table with **per-WLAN checkboxes** and bulk select/clear
- Side-by-side status pills in the sidebar
- **Dry run by default** — preview every payload before pushing
- Live progress bar, results table, JSON download
- Native macOS `.app` build with embedded payload + auto-updating venv

## Layout

```
config-wizard/
├── config_wizard.py                Streamlit UI (the app itself)
├── desktop.py                      Native macOS window (pywebview)
├── run.command                     Double-click dev launcher
├── requirements.txt
└── macos/
    ├── build_standalone_app.sh     Builds dist/Config Wizard.app
    └── launch_embedded_app.sh      Runs inside the bundled .app
```

## Quick start (local dev)

Open the Finder launcher — it creates `.venv`, installs deps from both
Config Wizard and `mist-ap-replicator`, then opens the native window:

```bash
open /Users/<you>/Documents/config-wizard/run.command
```

Or manually:

```bash
cd config-wizard
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
pip install -r ../mist-ap-replicator/requirements.txt
python desktop.py                  # native window
# or: streamlit run config_wizard.py  # browser only
```

## Build a standalone macOS `.app`

```bash
./macos/build_standalone_app.sh
open "dist/Config Wizard.app"
```

The script embeds **both** `config-wizard` and `mist-ap-replicator` into
the bundle's payload zip. On first launch the app extracts the payload to
`~/Library/Application Support/Config Wizard/app`, creates an embedded
venv, and opens the native window. Subsequent launches reuse the cached
install unless the payload version changes.

Logs are written to `~/Library/Application Support/Config Wizard/logs/`.

If `mist-ap-replicator` isn't a sibling folder of `config-wizard`, set its
path before building:

```bash
MIST_REPLICATOR_DIR=/abs/path/to/mist-ap-replicator ./macos/build_standalone_app.sh
```

## Environment variables (optional)

| Variable               | Effect                                         |
| ---------------------- | ---------------------------------------------- |
| `MIST_REPLICATOR_DIR`  | Override path to the `mist-ap-replicator` repo |
| `MIST_API_TOKEN`       | Pre-fills the API token field                  |
| `MIST_ORG_ID`          | Pre-fills the Org ID field                     |
| `MIST_SITE_ID`         | Pre-fills the Site ID field                    |

Tokens entered in the UI live only in memory and are never written to disk
by Config Wizard.

## Safety notes

- **Dry run is on by default** — uncheck it explicitly to push to Mist.
- WLAN creation goes through `MistAPIClient.create_wlan`, which finds an
  existing WLAN by SSID and updates it (PUT) instead of duplicating.
