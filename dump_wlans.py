import sys, re
sys.path.insert(0, '/Users/maheshwarip/mist-ap-replicator')
from pathlib import Path

bundle = sys.argv[1] if len(sys.argv) > 1 else "/Users/maheshwarip/Downloads/tmp 338/ap.config"
content = Path(bundle).read_text(errors="replace")

# Extract WLANs:[...] by walking brackets
start = content.find("WLANs:[")
if start == -1:
    print("WLANs block not found"); sys.exit(1)
pos = start + len("WLANs:[")
depth = 1
while pos < len(content) and depth > 0:
    ch = content[pos]
    if ch == "[": depth += 1
    elif ch == "]": depth -= 1
    pos += 1
wlans_block = content[start + len("WLANs:["):pos - 1]

# Split into per-WLAN entries tracking ALL { } chars (not just standalone)
entries = []
entry_chars = []
depth = 0
in_entry = False
for ch in wlans_block:
    if ch == '{':
        depth += 1
        if depth == 1:
            in_entry = True
            entry_chars = [ch]
            continue
    elif ch == '}':
        depth -= 1
        if depth == 0 and in_entry:
            entry_chars.append(ch)
            entries.append("".join(entry_chars))
            entry_chars = []
            in_entry = False
            continue
    if in_entry:
        entry_chars.append(ch)

print(f"Found {len(entries)} WLAN entries")

def get(pattern, text, default=""):
    m = re.search(pattern, text, re.S)
    return m.group(1).strip() if m else default

def get_block(key, text):
    m = re.search(rf'{key}:\{{', text)
    if not m:
        return ""
    pos = m.end()
    depth = 1
    chars = []
    while pos < len(text) and depth > 0:
        ch = text[pos]
        if ch == "{": depth += 1
        elif ch == "}": depth -= 1
        if depth > 0: chars.append(ch)
        pos += 1
    return "".join(chars)

def get_array(key, text):
    m = re.search(rf'{key}:\[', text)
    if not m:
        return []
    pos = m.end()
    depth = 1
    chars = []
    while pos < len(text) and depth > 0:
        ch = text[pos]
        if ch == "[": depth += 1
        elif ch == "]": depth -= 1
        if depth > 0: chars.append(ch)
        pos += 1
    return [l.strip() for l in "".join(chars).splitlines() if l.strip() and l.strip() not in ("{", "}")]

def get_servers(key, text):
    m = re.search(rf'{key}:\[', text)
    if not m:
        return []
    pos = m.end()
    depth = 1
    chars = []
    while pos < len(text) and depth > 0:
        ch = text[pos]
        if ch == "[": depth += 1
        elif ch == "]": depth -= 1
        if depth > 0: chars.append(ch)
        pos += 1
    inner = "".join(chars)
    servers = []
    dep = 0
    sc = []
    for ch in inner:
        if ch == "{": dep += 1; sc.append(ch) if dep > 0 else None
        elif ch == "}":
            dep -= 1
            sc.append(ch)
            if dep == 0:
                blk = "".join(sc)
                h = get(r'Hostname:(\S*)', blk) or get(r'IP:(\S+)', blk)
                p = get(r'Port:(\d+)', blk)
                if h or p: servers.append({"host": h, "port": p})
                sc = []
        elif dep > 0:
            sc.append(ch)
    return servers

for idx, entry in enumerate(entries):
    ssid      = get(r'SSID:(\S+)', entry)
    wlan_id   = get(r'ID:([0-9a-f\-]{36})', entry)
    enabled   = get(r'\nEnabled:(true|false)', entry)
    hidden    = get(r'Hidden:(true|false)', entry)
    bands     = get_array("Bands", entry)
    roam      = get(r'RoamMode:(\S+)', entry)
    mdid      = get(r'MDID:(\d+)', entry)
    nas_id_raw = get(r'Nas_ID:([^\n]*)', entry)
    nas_id    = nas_id_raw.strip() or "(empty)"
    nas_ip    = get(r'NasIPAddress:(\S+)', entry)
    over_ds   = get(r'OverDS:(true|false)', entry)
    isolation = get(r'\nIsolation:(true|false)', entry)
    net_iso   = get(r'NetIsolation:(true|false)', entry)
    dhcp_ip   = get(r'DhcpLearnIPOnly:(true|false)', entry)
    vlans     = get_array("Vlans", entry)

    auth_blk    = get_block("Auth", entry)
    auth_type   = get(r'Type:(\w+)', auth_blk)
    psk_raw     = get(r'PSK:([^\n,]+)', auth_blk)
    psk_show    = "(set - redacted)" if psk_raw and set(psk_raw.strip()) <= {"*"} else ("(empty)" if not psk_raw.strip() else psk_raw.strip())
    multi_psk   = get(r'Enabled:(true|false)', get_block("MultiPSK", auth_blk))
    akm_blk     = get_block("AKM", auth_blk)
    akms        = [k.replace("_", "-") for k in re.findall(r'(\w+):true', akm_blk)]
    pair_blk    = get_block("Pairwise", auth_blk)
    pairwise    = [k for k in re.findall(r'([A-Z0-9]+):true', pair_blk)]
    group_rekey = get(r'GroupRekeyIntervalSec:(\d+)', auth_blk)
    eapol_ver   = get(r'EAPOLVersion:(\d+)', auth_blk)
    eapol_prio  = get(r'EapolPriority:(\S+)', auth_blk)
    sae_h2e     = get(r'SAEHash2ElementOnly:(true|false)', auth_blk)
    trans_dis   = get(r'TransitionDisableIndication:(true|false)', auth_blk)

    dot11w      = get_block("Dot11w", entry)
    pmf_en      = get(r'Enabled:(true|false)', dot11w)
    pmf_req     = get(r'Required:(true|false)', dot11w)

    owe         = get_block("OWE", entry)
    owe_trans   = get(r'Transition:(true|false)', owe)
    owe_ssid    = get(r'OtherSSID:(\S+)', owe)

    auth_srvs   = get_servers("Auth_servers", entry)
    acct_srvs   = get_servers("Acct_servers", entry)
    acct_int    = get(r'Acct_Interim_Interval:(\d+)', entry)
    rad         = get_block("RadiusTimeout", entry)
    rad_sfb     = get(r'SessionFallbackEnable:(\d+)', rad)
    rad_satt    = get(r'SessionNumAttempts:(\d+)', rad)
    rad_sto     = get(r'SessionMaxTimeout:(\d+)', rad)
    rad_gfb     = get(r'GlobalFallbackEnable:(\d+)', rad)
    rad_upd     = get(r'ServerUpdateInterval:(\d+)', rad)
    rad_pfb     = get(r'PrimaryFallbackInterval:(\d+)', rad)

    coa         = get_block("COA", entry)
    coa_en      = get(r'Enabled:(true|false)', coa)
    coa_cloud   = get(r'CloudEnabled:(true|false)', coa)
    coa_server  = get(r'Server:(\S+)', coa)

    radsec      = get_block("RadSec", entry)
    rs_en       = get(r'Enabled:(true|false)', radsec)
    rs_addrs    = get_array("Addrs", radsec)
    rs_proxy    = get(r'UDPProxyAddr:(\S+)', radsec)
    rs_idle     = get(r'IdleTimeout:(\d+)', radsec)
    rs_dial     = get(r'DialTimeout_ms:(\d+)', radsec)

    dvlan       = get_block("Dynamic_vlan", entry)
    dv_en       = get(r'Enabled:(true|false)', dvlan)
    dv_type     = get(r'Type:(\S+)', dvlan)
    dv_ids      = get_array("Vlan_IDs", dvlan)
    dv_def      = get(r'Default_Vlan_ID:(\d+)', dvlan)

    mac         = get_block("MacAuth", entry)
    mac_en      = get(r'Enabled:(true|false)', mac)
    mac_ttl     = get(r'AclTimeout:(\d+)', mac)

    ppsk        = get_block("Dynamic_ppsk", entry)
    ppsk_en     = get(r'Enabled:(true|false)', ppsk)
    ppsk_lkp    = get(r'PSKLookup:(\S+)', ppsk)

    rl          = get_block("RateLimit", entry)
    rl_wu       = get(r'WlanUp:(\d+)', rl)
    rl_wd       = get(r'WlanDown:(\d+)', rl)
    rl_cu       = get(r'ClientUp:(\d+)', rl)
    rl_cd       = get(r'ClientDown:(\d+)', rl)

    bcast       = get_block("BcastFilter", entry)
    b_arp       = get(r'Arp:(true|false)', bcast)
    b_mcast     = get(r'Mcast:(true|false)', bcast)
    b_dhcp      = get(r'Dhcp:(true|false)', bcast)
    b_mdns      = get(r'Mdns_allow:(true|false)', bcast)
    b_ssdp      = get(r'Ssdp_allow:(true|false)', bcast)
    b_icmpv6    = get(r'AllowICMPv6NeighborDiscovery:(true|false)', bcast)
    b_rag       = get(r'RAGuard_disable:(true|false)', bcast)

    wnm         = get_block("WNM", entry)
    wnm_bssl    = get(r'BSSLoad:(true|false)', wnm)
    wnm_nbr     = get(r'NeighborReport:(true|false)', wnm)
    wnm_btm     = get(r'Passive:(true|false)', get_block("BSSTransitionManagement", wnm))

    dtim        = get(r'Period:(\d+)', get_block("DTIM", entry))
    wme_dis     = get(r'Disabled:(true|false)', get_block("WME", entry))
    wme_apsd    = get(r'DisableApsd:(true|false)', get_block("WME", entry))
    bss_dis     = get(r'Disabled:(true|false)', get_block("BSS", entry))
    max_sta     = get(r'MaxStaAllowed:(\d+)', entry)
    wci_to      = get(r'TimeoutSec:(\d+)', get_block("WCInactivity", entry))
    pp_en       = get(r'Enabled:(true|false)', get_block("Passpoint", entry))
    mesh_blk    = get_block("Mesh", entry)
    mesh_en     = get(r'Enabled:(true|false)', mesh_blk)
    mesh_base   = get(r'Base:(true|false)', mesh_blk)

    SEP = "=" * 70
    print(f"\n{SEP}")
    print(f"WLAN #{idx+1}  SSID: {ssid}")
    print(SEP)
    print(f"\n  [Identity]")
    print(f"    WLAN ID            : {wlan_id}")
    print(f"    Enabled            : {enabled}   Hidden: {hidden}   BSS Disabled: {bss_dis}")
    print(f"    Bands              : {', '.join(bands) or 'none'}")
    print(f"    Roaming            : {roam}   MDID: {mdid}   OverDS: {over_ds}")
    print(f"    NAS ID             : {nas_id}   NAS IP: {nas_ip}")
    print(f"    Client Isolation   : {isolation}   Net Isolation: {net_iso}")
    print(f"    DHCP Learn IP Only : {dhcp_ip}")
    print(f"    VLANs              : {', '.join(vlans) or 'none'}")
    print(f"\n  [Security / Auth]")
    print(f"    Auth Type          : {auth_type.upper()}")
    print(f"    PSK                : {psk_show}")
    print(f"    AKMs               : {', '.join(akms) or 'none'}")
    print(f"    Pairwise Ciphers   : {', '.join(pairwise) or 'none'}")
    print(f"    Group Rekey        : {group_rekey}s")
    print(f"    EAPOL Version      : {eapol_ver}   Priority: {eapol_prio}")
    print(f"    SAE H2E Only       : {sae_h2e}   Transition Disable: {trans_dis}")
    print(f"    MultiPSK           : {multi_psk}")
    print(f"    Dynamic PPSK       : {ppsk_en}   Lookup: {ppsk_lkp or '(none)'}")
    print(f"    PMF/802.11w        : {pmf_en}   Required: {pmf_req}")
    print(f"    OWE Transition     : {owe_trans}   Other SSID: {owe_ssid or '(none)'}")
    print(f"\n  [RADIUS]")
    if auth_srvs:
        for s in auth_srvs:
            print(f"    Auth Server        : {s['host']}:{s['port']}  (secret redacted)")
    else:
        print(f"    Auth Server        : none")
    if acct_srvs:
        for s in acct_srvs:
            print(f"    Acct Server        : {s['host']}:{s['port']}  interim={acct_int}s  (secret redacted)")
    else:
        print(f"    Acct Server        : none")
    print(f"    Session Fallback    : {'ENABLED' if rad_sfb=='1' else 'disabled'}  attempts={rad_satt}  timeout={rad_sto}s")
    print(f"    Global Fallback     : {'ENABLED' if rad_gfb=='1' else 'disabled'}")
    print(f"    Primary Fallback    : {rad_pfb}s   Srv Update: {rad_upd}s")
    print(f"\n  [RadSec]")
    print(f"    Enabled            : {rs_en}")
    if rs_en == "true":
        print(f"    Addresses          : {', '.join(rs_addrs) or 'none'}")
        print(f"    UDP Proxy          : {rs_proxy or '(none)'}")
        print(f"    Idle Timeout       : {rs_idle}ms   Dial Timeout: {rs_dial}ms")
    print(f"\n  [CoA - Change of Authorization]")
    print(f"    Enabled            : {coa_en}   Cloud: {coa_cloud}   Server: {coa_server}")
    print(f"\n  [Dynamic VLAN]")
    print(f"    Enabled            : {dv_en}   Type: {dv_type or '(none)'}")
    if dv_en == "true":
        print(f"    VLAN IDs           : {', '.join(dv_ids)}   Default: {dv_def}")
    print(f"\n  [MAC Auth]")
    print(f"    Enabled            : {mac_en}   ACL Timeout: {mac_ttl}s")
    print(f"\n  [Rate Limits]")
    s1 = "(unlimited)" if rl_wu == "0" else f"{rl_wu} kbps"
    s2 = "(unlimited)" if rl_wd == "0" else f"{rl_wd} kbps"
    s3 = "(unlimited)" if rl_cu == "0" else f"{rl_cu} kbps"
    s4 = "(unlimited)" if rl_cd == "0" else f"{rl_cd} kbps"
    print(f"    WLAN Up/Down       : {s1} / {s2}")
    print(f"    Client Up/Down     : {s3} / {s4}")
    print(f"\n  [Broadcast / Multicast Filter]")
    print(f"    ARP Proxy          : {b_arp}   Mcast Block: {b_mcast}   DHCP Filter: {b_dhcp}")
    print(f"    mDNS Allow         : {b_mdns}   SSDP Allow: {b_ssdp}")
    print(f"    ICMPv6 ND Allow    : {b_icmpv6}   RA Guard Disabled: {b_rag}")
    print(f"\n  [Client / BSS Behavior]")
    print(f"    Max STAs           : {max_sta}")
    print(f"    DTIM Period        : {dtim}")
    print(f"    WMM Disabled       : {wme_dis}   A-PSMD Disabled: {wme_apsd}")
    print(f"    Client Inactivity  : {wci_to}s")
    print(f"    Mesh               : {mesh_en}   Mesh Base: {mesh_base}")
    print(f"\n  [Network Services]")
    print(f"    Passpoint/HS2.0    : {pp_en}")
    print(f"    WNM BSS Load       : {wnm_bssl}   Nbr Report: {wnm_nbr}   BTM: {wnm_btm}")
