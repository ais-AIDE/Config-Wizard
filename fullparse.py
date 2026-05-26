import json, sys, tarfile, tempfile, shutil, re
from pathlib import Path
sys.path.insert(0, '.')
from parser.ap_config_parser import APConfigParser

bundle = "/Users/maheshwarip/Downloads/04cdc0211e8b_20260416_160902_tar.bz2"
tmpdir = tempfile.mkdtemp()

try:
    with tarfile.open(bundle, "r:*") as tf:
        for member in tf.getmembers():
            if member.name == "tmp/ap.config":
                tf.extract(member, tmpdir, filter="data")
                break

    ap_config_path = Path(tmpdir) / "tmp/ap.config"
    content = ap_config_path.read_text(errors="replace")

    # Extract per-WLAN extra fields from raw text using block splitting
    wlan_starts = [m.start() for m in re.finditer(r'^\s+SSID:', content, re.M)]
    raw_extra = {}
    for i, start in enumerate(wlan_starts):
        end = wlan_starts[i+1] if i+1 < len(wlan_starts) else len(content)
        block = content[start:end]
        ssid_m = re.search(r'SSID:(\S+)', block)
        if not ssid_m:
            continue
        ssid = ssid_m.group(1).strip()

        def get(pattern, blk=block):
            m = re.search(pattern, blk, re.M | re.S)
            return m.group(1).strip() if m else None

        raw_extra[ssid] = {
            'coa_enabled':       get(r'COA:\{.*?Enabled:(true|false)'),
            'coa_cloud':         get(r'COA:\{.*?CloudEnabled:(true|false)'),
            'dot11w_enabled':    get(r'Dot11w:\{.*?Enabled:(true|false)'),
            'dot11w_required':   get(r'Dot11w:\{.*?Required:(true|false)'),
            'mac_auth':          get(r'MacAuth:\{.*?Enabled:(true|false)'),
            'acct_interval':     get(r'Acct_Interim_Interval:(\d+)'),
            'nas_ip':            get(r'NasIPAddress:(\S+)'),
            'mdid':              get(r'MDID:(\d+)'),
            'isolation':         get(r'(?<!\w)Isolation:(true|false)'),
            'net_isolation':     get(r'NetIsolation:(true|false)'),
            'radius_timeout_fallback': get(r'SessionFallbackEnable:([01])'),
        }

    ap = APConfigParser().parse(ep_config_path=ap_config_path)

    print("=" * 70)
    print(f"AP Name   : {ap.ap_name}")
    print(f"MAC       : {ap.ap_mac}")
    print(f"AP ID     : {ap.ap_id}")
    print(f"Firmware  : {ap.firmware}")
    print(f"Country   : {ap.country}")
    print(f"Org ID    : {ap.org_id}")
    print(f"Site ID   : {ap.site_id}")

    print("\n── RADIOS ──────────────────────────────────────────────────────")
    for r in ap.radios:
        status = "ENABLED" if not r.disabled else "DISABLED"
        print(f"  {r.band_label:6s}  ch={r.channel:<4}  width={r.width}MHz  power={r.power}dBm  [{status}]")

    print(f"\n── WLANS ({len(ap.wlans)}) ─────────────────────────────────────────────────")
    for w in ap.wlans:
        x = raw_extra.get(w.ssid, {})
        print(f"\n  SSID       : {w.ssid}")
        print(f"  WLAN ID    : {w.wlan_id}")
        print(f"  Enabled    : {w.enabled}   Hidden: {w.hidden}   Bands: {', '.join(w.bands)}")
        print(f"  Auth       : {w.auth_type.upper()}   AKMs: {', '.join(w.akm_types) or 'none'}")
        print(f"  Roaming    : {w.roam_mode}   MDID: {x.get('mdid','?')}")

        # VLANs
        print(f"  VLAN(s)    : {', '.join(w.vlan_info.vlans) or 'none'}")
        if w.vlan_info.dynamic_enabled:
            print(f"  Dyn VLAN   : ENABLED  type={w.vlan_info.dynamic_type}"
                  f"  IDs={w.vlan_info.dynamic_vlan_ids}  default={w.vlan_info.default_vlan_id}")

        # RADIUS auth servers
        if w.auth_servers:
            for s in w.auth_servers:
                print(f"  RADIUS Auth: ENABLED  {s.host}:{s.port}  (secret redacted)")
        else:
            print(f"  RADIUS Auth: none")

        # RADIUS acct servers
        if w.acct_servers:
            interval = x.get('acct_interval', '0')
            for s in w.acct_servers:
                print(f"  RADIUS Acct: ENABLED  {s.host}:{s.port}  interim={interval}s  (secret redacted)")
            if x.get('radius_timeout_fallback') == '1':
                print(f"  RADIUS      : session fallback ENABLED")
        else:
            print(f"  RADIUS Acct: none")

        # RadSec
        if w.radsec.enabled:
            print(f"  RadSec     : ENABLED  addrs={w.radsec.addrs}")
        else:
            print(f"  RadSec     : disabled")

        # CoA
        if x.get('coa_enabled') == 'true' or x.get('coa_cloud') == 'true':
            print(f"  CoA        : ENABLED  cloud={x.get('coa_cloud')}")
        else:
            print(f"  CoA        : disabled")

        # 802.11w PMF
        if x.get('dot11w_enabled') == 'true':
            print(f"  PMF/802.11w: ENABLED  required={x.get('dot11w_required')}")
        else:
            print(f"  PMF/802.11w: disabled")

        # MAC auth
        if x.get('mac_auth') == 'true' or w.mac_auth_enabled:
            print(f"  MAC Auth   : ENABLED")
        else:
            print(f"  MAC Auth   : disabled")

        # Client isolation
        if x.get('isolation') == 'true':
            print(f"  Isolation  : ENABLED")
        if x.get('net_isolation') == 'true':
            print(f"  Net Iso    : ENABLED")

        # NAS IP
        nas = x.get('nas_ip', '::')
        if nas and nas not in ('::', ''):
            print(f"  NAS IP     : {nas}")

        # Rate limits
        rl = w.rate_limit
        if any(rl.values()):
            print(f"  Rate Limit : wlan↑{rl['wlan_up']} wlan↓{rl['wlan_down']}"
                  f" client↑{rl['client_up']} client↓{rl['client_down']} kbps")

    print("\n── MIST EDGE ───────────────────────────────────────────────────")
    print(f"  Enabled: {ap.mist_edge_enabled}  Cluster: {ap.mist_edge_cluster or 'N/A'}")

    if ap.parse_warnings:
        print("\n── WARNINGS ────────────────────────────────────────────────────")
        for warn in ap.parse_warnings:
            print(f"  ! {warn}")

finally:
    shutil.rmtree(tmpdir, ignore_errors=True)
