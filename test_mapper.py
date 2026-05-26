"""
Test the mapper output against the known Mist API response for tmp 337.
"""
import sys, json
sys.path.insert(0, '.')
from pathlib import Path
from parser.ap_config_parser import APConfigParser
from mapper.config_mapper import ConfigMapper

bundle_root = Path("/Users/maheshwarip/Downloads/tmp 337")
ap = APConfigParser().parse(ep_config_path=bundle_root / "ap.config")

print(f"Parsed {len(ap.wlans)} WLANs: {[w.ssid for w in ap.wlans]}")

mapper = ConfigMapper(ap, user_inputs={
    "wlans": {
        "gtk-psk":   {"psk": "12345678"},
        "gablemist": {"auth_server_secrets": ["radius"]},
        "try1":      {"auth_server_secrets": []},
    }
})

payloads = mapper.build_wlan_payloads()

for p in payloads:
    print(f"\n{'='*60}")
    print(f"WLAN: {p['ssid']}")
    
    # Key fields to verify against API
    keys_to_show = [
        'enabled', 'hide_ssid', 'hostname_ie', 'bands', 'band_steer',
        'roam_mode', 'auth_servers_nas_id', 'auth_servers_nas_ip',
        'vlan_enabled', 'vlan_id', 'vlan_pooling', 'vlan_ids',
        'arp_filter', 'limit_bcast', 'allow_mdns', 'allow_ssdp', 'allow_ipv6_ndp',
        'wlan_limit_up_enabled', 'wlan_limit_up',
        'wlan_limit_down_enabled', 'wlan_limit_down',
        'client_limit_up_enabled', 'client_limit_up',
        'client_limit_down_enabled', 'client_limit_down',
        'dtim', 'max_idletime', 'acct_interim_interval',
        'disable_11be', 'apply_to',
    ]
    for k in keys_to_show:
        if k in p:
            print(f"  {k}: {p[k]}")
    
    print(f"  auth: {json.dumps(p.get('auth', {}))}")
    print(f"  qos: {json.dumps(p.get('qos', {}))}")
    
    as_count = len(p.get('auth_servers', []))
    print(f"  auth_servers ({as_count}): {[{'host': s['host'], 'port': s['port']} for s in p.get('auth_servers', [])]}")
    
    rs = p.get('radsec', {})
    print(f"  radsec: enabled={rs.get('enabled')} server_name={rs.get('server_name')} servers={rs.get('servers', [])}")
    
    dv = p.get('dynamic_vlan', {})
    if dv:
        print(f"  dynamic_vlan: enabled={dv.get('enabled')} type={dv.get('type')} vlans={dv.get('vlans')} default_vlan_ids={dv.get('default_vlan_ids')}")
    
    rateset = p.get('rateset', {})
    if rateset:
        print(f"  rateset: {json.dumps(rateset)}")
