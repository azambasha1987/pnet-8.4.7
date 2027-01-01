#!/usr/bin/env python3
"""Blueprint-verified Cisco 350-601 DCCOR v1.2 lab definitions (20 new labs, <=24 GiB each, ACI excluded)."""

# Helper config builders for clean, authentic NX-OSv9k 10.6.2.F & Linux startup configs
def nx(host, extra=""):
    return (
        f"!\nhostname {host}\n!\n"
        "no ip domain-lookup\n!\n"
        "line console\n  exec-timeout 0\n!\n"
        + extra.strip()
        + "\n"
    )


def lin_sh(host, cmds):
    return "#!/bin/sh\nhostname " + host + "\nip link set lo up\n" + "\n".join(cmds) + "\n"


def mock_sim_sh(host, app_name, port, title, cli_banner, sample_cmds, json_payload):
    """Self-contained offline Python mock REST + interactive CLI simulator script for hardware-free labs."""
    import json
    py_code = f'''#!/usr/bin/env python3
import http.server, json, sys

DATA = json.loads({json.dumps(json.dumps(json_payload, indent=2))})
CMDS = json.loads({json.dumps(json.dumps(sample_cmds, indent=2))})

class H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_GET(self):
        p = self.path.split("?")[0]
        if p == "/health":
            out = {{"status": "ok", "simulator": {json.dumps(title)}}}
        elif p in ("/", "/api/v1/inventory", "/api/v1/state"):
            out = DATA
        elif p in DATA:
            out = DATA[p]
        else:
            out = {{"endpoints": ["/health", "/api/v1/inventory"] + list(DATA.keys())}}
        b = json.dumps(out, indent=2).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

if "--serve" in sys.argv:
    http.server.ThreadingHTTPServer(("127.0.0.1", {port}), H).serve_forever()
else:
    print({json.dumps(cli_banner)})
    print("REST API: python3 /opt/dccor-sim/{app_name}.py --serve &  -> http://127.0.0.1:{port}/health")
    while True:
        try:
            cmd = input("{host}# ").strip()
        except (EOFError, KeyboardInterrupt):
            break
        if cmd in ("exit", "quit"): break
        if cmd in ("?", "help", "show help"):
            print("Available commands:", ", ".join(CMDS.keys()))
        elif cmd in CMDS:
            print(CMDS[cmd])
        elif cmd:
            print("% Unknown command. Type 'help' to list simulator commands.")
'''
    # Write python file safely using single-quoted heredoc + launch helper
    return (
        f"#!/bin/sh\nhostname {host}\nip link set lo up\nmkdir -p /opt/dccor-sim\n"
        f"cat <<'PYEOF' > /opt/dccor-sim/{app_name}.py\n{py_code}PYEOF\n"
        f"chmod +x /opt/dccor-sim/{app_name}.py\n"
        f"nohup python3 /opt/dccor-sim/{app_name}.py --serve >/var/log/{app_name}.log 2>&1 &\n"
        f"echo 'Simulator ready: python3 /opt/dccor-sim/{app_name}.py | REST http://127.0.0.1:{port}/health'\n"
    )


# Each lab spec:
#   domain_dir, name, badge, title, subtitle, bp_refs, ocg_ref, ram_gb, nodes, links, objectives, tasks, verify_cmds, quiz
NEW_LABS = [
    # =========================================================================
    # PHASE 1 — 1-Domain_1_Network (8 new labs; Lab_006 & Lab_007 already live)
    # =========================================================================
    {
        "domain_dir": "1-Domain_1_Network",
        "name": "Lab_001_NXOS_OSPFv2_OSPFv3_Underlay",
        "badge": "OSPFV2 / OSPFV3",
        "title": "NX-OS OSPFv2 & OSPFv3 Dual-Stack Underlay",
        "subtitle": "DCCOR 350-601 v1.2 | Topic 1.1.a | Area 0, BFD, Auth & Point-to-Point",
        "bp_refs": "1.1.a",
        "ocg_ref": "Ch 1 (Implementing Routing in the Data Center)",
        "ram_gb": 12,
        "nodes": [
            {"id": "1", "name": "N9K-R1", "kind": "nxos", "x": 420, "y": 240, "cfg": nx("N9K-R1", """
feature ospf
feature ospfv3
feature bfd
!
interface loopback0
  ip address 10.255.1.1/32
  ipv6 address 2001:db8:255::1/128
  ip router ospf DC area 0.0.0.0
  ipv6 router ospfv3 DC area 0.0.0.0
  no shutdown
!
interface Ethernet1/1
  description TO-N9K-R2-ETH1/1
  no switchport
  mtu 9216
  ip address 10.0.12.1/30
  ipv6 address 2001:db8:12::1/64
  ip router ospf DC area 0.0.0.0
  ip ospf network point-to-point
  ip ospf bfd
  ipv6 router ospfv3 DC area 0.0.0.0
  ospfv3 network point-to-point
  no shutdown
!
interface Ethernet1/2
  description STUB-LOOP-LINK
  no switchport
  ip address 10.1.10.1/24
  ip router ospf DC area 0.0.0.10
  no shutdown
!
router ospf DC
  router-id 10.255.1.1
  bfd
!
router ospfv3 DC
  router-id 10.255.1.1
""")},
            {"id": "2", "name": "N9K-R2", "kind": "nxos", "x": 920, "y": 240, "cfg": nx("N9K-R2", """
feature ospf
feature ospfv3
feature bfd
!
interface loopback0
  ip address 10.255.1.2/32
  ipv6 address 2001:db8:255::2/128
  ip router ospf DC area 0.0.0.0
  ipv6 router ospfv3 DC area 0.0.0.0
  no shutdown
!
interface Ethernet1/1
  description TO-N9K-R1-ETH1/1
  no switchport
  mtu 9216
  ip address 10.0.12.2/30
  ipv6 address 2001:db8:12::2/64
  ip router ospf DC area 0.0.0.0
  ip ospf network point-to-point
  ip ospf bfd
  ipv6 router ospfv3 DC area 0.0.0.0
  ospfv3 network point-to-point
  no shutdown
!
interface Ethernet1/2
  description STUB-LOOP-LINK
  no switchport
  ip address 10.2.20.1/24
  ip router ospf DC area 0.0.0.20
  no shutdown
!
router ospf DC
  router-id 10.255.1.2
  bfd
!
router ospfv3 DC
  router-id 10.255.1.2
""")},
        ],
        "links": [
            {"id": "1", "a": ("1", "1", "Eth1/1"), "b": ("2", "1", "Eth1/1"), "detail": "10.0.12.0/30 | 2001:db8:12::/64 | OSPF A0 + BFD"},
        ],
        "objectives": [
            "1. Verify OSPFv2 and OSPFv3 FULL point-to-point adjacencies on Eth1/1.",
            "2. Confirm BFD session UP protecting both IPv4/IPv6 OSPF neighbors.",
            "3. Configure MD5/SHA authentication and stub area flags for Area 10/20.",
            "4. Validate end-to-end reachability between Lo0 10.255.1.1/32 and 10.255.1.2/32.",
        ],
        "tasks": [
            ("Task-01", "Verify Eth1/1 MTU 9216, dual-stack IPv4/IPv6 addresses, and ping 10.0.12.2 / 2001:db8:12::2."),
            ("Task-02", "Verify OSPFv2/OSPFv3 FULL state, router-ids, and BFD protection via show bfd neighbors."),
            ("Task-03", "Convert Area 10 & Area 20 to stub areas and enable OSPFv2 MD5 authentication on Eth1/1."),
        ],
        "verify": ["show ip ospf neighbors", "show ospfv3 neighbors", "show bfd neighbors", "show ip route ospf", "show ipv6 route ospfv3"],
        "quiz": [
            ("Which NX-OS command enables OSPFv3?", "feature ospfv3"),
            ("Which OSPF network type eliminates DR/BDR election on p2p links?", "ip ospf network point-to-point"),
            ("What must match for two NX-OS OSPF neighbors to reach FULL with MTU check on?", "Interface MTU (e.g., 9216) on both ends"),
            ("Which feature provides sub-second failure detection for OSPF on NX-OS?", "BFD (feature bfd / ip ospf bfd)"),
            ("Which command displays IPv6 OSPFv3 adjacencies on NX-OS?", "show ospfv3 neighbors"),
        ],
    },
    {
        "domain_dir": "1-Domain_1_Network",
        "name": "Lab_002_NXOS_MP_BGP_IPv4_IPv6_Peering",
        "badge": "MP-BGP",
        "title": "NX-OS MP-BGP IPv4/IPv6 & Route Reflector",
        "subtitle": "DCCOR 350-601 v1.2 | Topic 1.1.b | iBGP RR, eBGP, Communities & Route-Maps",
        "bp_refs": "1.1.b",
        "ocg_ref": "Ch 1 (Implementing Routing in the Data Center)",
        "ram_gb": 18,
        "nodes": [
            {"id": "1", "name": "N9K-RR1", "kind": "nxos", "x": 670, "y": 190, "cfg": nx("N9K-RR1", """
feature ospf
feature bgp
!
interface loopback0
  ip address 10.255.2.1/32
  ip router ospf UNDERLAY area 0.0.0.0
  no shutdown
!
interface Ethernet1/1
  no switchport
  ip address 10.0.21.1/30
  ip router ospf UNDERLAY area 0.0.0.0
  ip ospf network point-to-point
  no shutdown
!
interface Ethernet1/2
  no switchport
  ip address 10.0.22.1/30
  ip router ospf UNDERLAY area 0.0.0.0
  ip ospf network point-to-point
  no shutdown
!
router ospf UNDERLAY
  router-id 10.255.2.1
!
router bgp 65100
  router-id 10.255.2.1
  address-family ipv4 unicast
    network 10.255.2.1/32
  neighbor 10.255.2.2
    remote-as 65100
    update-source loopback0
    address-family ipv4 unicast
      route-reflector-client
      send-community both
  neighbor 10.255.2.3
    remote-as 65100
    update-source loopback0
    address-family ipv4 unicast
      route-reflector-client
      send-community both
""")},
            {"id": "2", "name": "N9K-Edge1", "kind": "nxos", "x": 380, "y": 420, "cfg": nx("N9K-Edge1", """
feature ospf
feature bgp
!
interface loopback0
  ip address 10.255.2.2/32
  ip router ospf UNDERLAY area 0.0.0.0
  no shutdown
!
interface loopback10
  ip address 172.20.1.1/24
  no shutdown
!
interface Ethernet1/1
  no switchport
  ip address 10.0.21.2/30
  ip router ospf UNDERLAY area 0.0.0.0
  ip ospf network point-to-point
  no shutdown
!
router ospf UNDERLAY
  router-id 10.255.2.2
!
route-map SET-COMM permit 10
  set community 65100:100
!
router bgp 65100
  router-id 10.255.2.2
  address-family ipv4 unicast
    network 172.20.1.0/24 route-map SET-COMM
  neighbor 10.255.2.1
    remote-as 65100
    update-source loopback0
    address-family ipv4 unicast
      send-community both
""")},
            {"id": "3", "name": "N9K-Edge2", "kind": "nxos", "x": 960, "y": 420, "cfg": nx("N9K-Edge2", """
feature ospf
feature bgp
!
interface loopback0
  ip address 10.255.2.3/32
  ip router ospf UNDERLAY area 0.0.0.0
  no shutdown
!
interface loopback10
  ip address 172.20.2.1/24
  no shutdown
!
interface Ethernet1/1
  no switchport
  ip address 10.0.22.2/30
  ip router ospf UNDERLAY area 0.0.0.0
  ip ospf network point-to-point
  no shutdown
!
router ospf UNDERLAY
  router-id 10.255.2.3
!
router bgp 65100
  router-id 10.255.2.3
  address-family ipv4 unicast
    network 172.20.2.0/24
  neighbor 10.255.2.1
    remote-as 65100
    update-source loopback0
    address-family ipv4 unicast
      send-community both
""")},
        ],
        "links": [
            {"id": "1", "a": ("1", "1", "Eth1/1"), "b": ("2", "1", "Eth1/1"), "detail": "10.0.21.0/30 | OSPF A0 + iBGP RR"},
            {"id": "2", "a": ("1", "2", "Eth1/2"), "b": ("3", "1", "Eth1/1"), "detail": "10.0.22.0/30 | OSPF A0 + iBGP RR"},
        ],
        "objectives": [
            "1. Confirm OSPF underlay reachability between all three Lo0 loopbacks.",
            "2. Verify MP-BGP AS 65100 iBGP peering via N9K-RR1 route-reflector.",
            "3. Inspect community 65100:100 propagated from N9K-Edge1 to N9K-Edge2.",
            "4. Add IPv6 unicast address-family peering using MP-BGP extensions.",
        ],
        "tasks": [
            ("Task-01", "Verify OSPF neighbors and ping between 10.255.2.1, .2, and .3."),
            ("Task-02", "Verify BGP summary on N9K-RR1 and verify 172.20.1.0/24 carries community 65100:100 on N9K-Edge2."),
            ("Task-03", "Activate address-family ipv6 unicast on all peers and advertise 2001:db8:20:1::/64 and 20:2::/64."),
        ],
        "verify": ["show bgp ipv4 unicast summary", "show bgp ipv4 unicast 172.20.1.0/24", "show ip route bgp", "show bgp sessions"],
        "quiz": [
            ("Which NX-OS command reflects iBGP routes to clients?", "route-reflector-client under neighbor address-family"),
            ("What command enables sending standard and extended BGP communities?", "send-community both"),
            ("Why use update-source loopback0 for iBGP peering?", "Resilience across multiple physical underlay paths"),
            ("Which BGP address-family carries IPv6 prefixes over an IPv4 session?", "address-family ipv6 unicast (MP-BGP)"),
            ("What shows all BGP neighbor states and prefix counts?", "show bgp ipv4 unicast summary"),
        ],
    },
    {
        "domain_dir": "1-Domain_1_Network",
        "name": "Lab_003_NXOS_PIM_Multicast_Anycast_RP",
        "badge": "PIM / MULTICAST",
        "title": "NX-OS PIM-SM, Anycast RP & Packet Flow",
        "subtitle": "DCCOR 350-601 v1.2 | Topics 1.1.c & 1.5 | PIM Sparse-Mode, IGMPv2 & MSDP/Anycast RP",
        "bp_refs": "1.1.c, 1.5",
        "ocg_ref": "Ch 1 (Implementing Routing in the Data Center)",
        "ram_gb": 19,
        "nodes": [
            {"id": "1", "name": "N9K-RP1", "kind": "nxos", "x": 470, "y": 210, "cfg": nx("N9K-RP1", """
feature ospf
feature pim
!
ip pim rp-address 10.255.99.1 group-list 239.0.0.0/8
ip pim anycast-rp 10.255.99.1 10.255.3.1
ip pim anycast-rp 10.255.99.1 10.255.3.2
!
interface loopback0
  ip address 10.255.3.1/32
  ip router ospf MC area 0.0.0.0
  ip pim sparse-mode
  no shutdown
!
interface loopback99
  description ANYCAST-RP
  ip address 10.255.99.1/32
  ip router ospf MC area 0.0.0.0
  ip pim sparse-mode
  no shutdown
!
interface Ethernet1/1
  no switchport
  ip address 10.0.31.1/30
  ip router ospf MC area 0.0.0.0
  ip ospf network point-to-point
  ip pim sparse-mode
  no shutdown
!
interface Ethernet1/2
  description TO-MCAST-SRC
  no switchport
  ip address 172.30.1.1/24
  ip router ospf MC area 0.0.0.0
  ip pim sparse-mode
  no shutdown
!
router ospf MC
  router-id 10.255.3.1
""")},
            {"id": "2", "name": "N9K-RP2", "kind": "nxos", "x": 880, "y": 210, "cfg": nx("N9K-RP2", """
feature ospf
feature pim
!
ip pim rp-address 10.255.99.1 group-list 239.0.0.0/8
ip pim anycast-rp 10.255.99.1 10.255.3.1
ip pim anycast-rp 10.255.99.1 10.255.3.2
!
interface loopback0
  ip address 10.255.3.2/32
  ip router ospf MC area 0.0.0.0
  ip pim sparse-mode
  no shutdown
!
interface loopback99
  description ANYCAST-RP
  ip address 10.255.99.1/32
  ip router ospf MC area 0.0.0.0
  ip pim sparse-mode
  no shutdown
!
interface Ethernet1/1
  no switchport
  ip address 10.0.31.2/30
  ip router ospf MC area 0.0.0.0
  ip ospf network point-to-point
  ip pim sparse-mode
  no shutdown
!
interface Ethernet1/2
  no switchport
  ip address 10.0.32.1/30
  ip router ospf MC area 0.0.0.0
  ip ospf network point-to-point
  ip pim sparse-mode
  no shutdown
!
router ospf MC
  router-id 10.255.3.2
""")},
            {"id": "3", "name": "N9K-LHR", "kind": "nxos", "x": 880, "y": 430, "cfg": nx("N9K-LHR", """
feature ospf
feature pim
!
ip pim rp-address 10.255.99.1 group-list 239.0.0.0/8
!
interface loopback0
  ip address 10.255.3.3/32
  ip router ospf MC area 0.0.0.0
  ip pim sparse-mode
  no shutdown
!
interface Ethernet1/1
  no switchport
  ip address 10.0.32.2/30
  ip router ospf MC area 0.0.0.0
  ip ospf network point-to-point
  ip pim sparse-mode
  no shutdown
!
interface Ethernet1/2
  description TO-MCAST-RX
  no switchport
  ip address 172.30.2.1/24
  ip router ospf MC area 0.0.0.0
  ip pim sparse-mode
  no shutdown
!
router ospf MC
  router-id 10.255.3.3
""")},
            {"id": "4", "name": "Mcast-Src", "kind": "alpine", "x": 470, "y": 430, "cfg": lin_sh("Mcast-Src", [
                "ip link set eth0 up",
                "ip addr add 172.30.1.10/24 dev eth0",
                "ip route replace default via 172.30.1.1",
            ])},
            {"id": "5", "name": "Mcast-Rx", "kind": "alpine", "x": 1150, "y": 430, "cfg": lin_sh("Mcast-Rx", [
                "ip link set eth0 up",
                "ip addr add 172.30.2.10/24 dev eth0",
                "ip route replace default via 172.30.2.1",
            ])},
        ],
        "links": [
            {"id": "1", "a": ("1", "1", "Eth1/1"), "b": ("2", "1", "Eth1/1"), "detail": "10.0.31.0/30 | PIM-SM + Anycast RP"},
            {"id": "2", "a": ("2", "2", "Eth1/2"), "b": ("3", "1", "Eth1/1"), "detail": "10.0.32.0/30 | PIM-SM RPT/SPT"},
            {"id": "3", "a": ("1", "2", "Eth1/2"), "b": ("4", "0", "eth0"), "detail": "172.30.1.0/24 (.1 <-> .10) | Source", "style": "dotted"},
            {"id": "4", "a": ("3", "2", "Eth1/2"), "b": ("5", "0", "eth0"), "detail": "172.30.2.0/24 (.1 <-> .10) | Receiver", "style": "dotted"},
        ],
        "objectives": [
            "1. Verify PIM-SM adjacencies and Anycast RP (10.255.99.1/32) redundancy.",
            "2. Confirm RPF path checks via show ip rpf 172.30.1.10.",
            "3. Send IGMP join for 239.1.1.10 from Mcast-Rx and inspect (*,G) & (S,G) trees.",
            "4. Analyze multicast register -> SPT switchover packet flow (Topic 1.5).",
        ],
        "tasks": [
            ("Task-01", "Verify OSPF neighbors, PIM neighbors, and Anycast RP mapping on all 3 NX-OS nodes."),
            ("Task-02", "Simulate static IGMP join (ip igmp join-group 239.1.1.10) on N9K-LHR Eth1/2 and send multicast ping from Mcast-Src."),
            ("Task-03", "Shut down N9K-RP1 Lo99 and verify Anycast RP failover to N9K-RP2 without losing (*,G) state."),
        ],
        "verify": ["show ip pim neighbor", "show ip pim rp", "show ip mroute", "show ip igmp groups", "show ip rpf 172.30.1.10"],
        "quiz": [
            ("What problem does Anycast RP solve in PIM-SM?", "Redundancy and load-sharing of the Rendezvous Point without MSDP when using NX-OS PIM anycast-rp"),
            ("Which entry represents the Shared Tree (RPT) in show ip mroute?", "(*, G)"),
            ("Which check prevents multicast routing loops on every hop?", "Reverse Path Forwarding (RPF) check"),
            ("Which NX-OS command enables PIM-SM without needing MSDP for Anycast RP?", "ip pim anycast-rp <rp-ip> <peer-ip>"),
            ("Which range is Administratively Scoped IPv4 multicast?", "239.0.0.0/8"),
        ],
    },
    {
        "domain_dir": "1-Domain_1_Network",
        "name": "Lab_004_NXOS_FHRP_HSRP_VRRP_with_vPC",
        "badge": "FHRP / HSRP / VRRP",
        "title": "NX-OS HSRP, VRRP & vPC Peer-Gateway",
        "subtitle": "DCCOR 350-601 v1.2 | Topic 1.1.d | Active-Active FHRP over vPC",
        "bp_refs": "1.1.d, 1.2",
        "ocg_ref": "Ch 1–2 (Data Center Routing & vPC)",
        "ram_gb": 13,
        "nodes": [
            {"id": "1", "name": "N9K-A", "kind": "nxos", "x": 420, "y": 230, "cfg": nx("N9K-A", """
feature interface-vlan
feature lacp
feature vpc
feature hsrp
!
vlan 10
  name USERS-V10
!
vpc domain 20
  role priority 100
  peer-keepalive destination 10.1.20.2 source 10.1.20.1 vrf management
  peer-gateway
!
interface mgmt0
  vrf member management
  ip address 10.1.20.1/30
  no shutdown
!
interface Ethernet1/1
  switchport
  switchport mode trunk
  channel-group 1 mode active
  no shutdown
!
interface port-channel1
  switchport
  switchport mode trunk
  vpc peer-link
  no shutdown
!
interface Ethernet1/2
  switchport
  switchport access vlan 10
  no shutdown
!
interface Vlan10
  no shutdown
  ip address 172.16.10.2/24
  hsrp version 2
  hsrp 10
    preempt
    priority 110
    ip 172.16.10.1
""")},
            {"id": "2", "name": "N9K-B", "kind": "nxos", "x": 920, "y": 230, "cfg": nx("N9K-B", """
feature interface-vlan
feature lacp
feature vpc
feature hsrp
!
vlan 10
  name USERS-V10
!
vpc domain 20
  role priority 200
  peer-keepalive destination 10.1.20.1 source 10.1.20.2 vrf management
  peer-gateway
!
interface mgmt0
  vrf member management
  ip address 10.1.20.2/30
  no shutdown
!
interface Ethernet1/1
  switchport
  switchport mode trunk
  channel-group 1 mode active
  no shutdown
!
interface port-channel1
  switchport
  switchport mode trunk
  vpc peer-link
  no shutdown
!
interface Vlan10
  no shutdown
  ip address 172.16.10.3/24
  hsrp version 2
  hsrp 10
    preempt
    priority 100
    ip 172.16.10.1
""")},
            {"id": "3", "name": "Host-1", "kind": "alpine", "x": 670, "y": 460, "cfg": lin_sh("Host-1", [
                "ip link set eth0 up",
                "ip addr add 172.16.10.50/24 dev eth0",
                "ip route replace default via 172.16.10.1",
            ])},
        ],
        "links": [
            {"id": "1", "a": ("1", "0", "mgmt0"), "b": ("2", "0", "mgmt0"), "detail": "10.1.20.0/30 | vPC Peer-Keepalive"},
            {"id": "2", "a": ("1", "1", "Eth1/1"), "b": ("2", "1", "Eth1/1"), "detail": "Po1 Trunk | vPC Peer-Link"},
            {"id": "3", "a": ("1", "2", "Eth1/2"), "b": ("3", "0", "eth0"), "detail": "VLAN 10 | VIP 172.16.10.1", "style": "dotted"},
        ],
        "objectives": [
            "1. Confirm HSRPv2 active/standby election (N9K-A Active, N9K-B Standby) on Vlan10.",
            "2. Verify vPC peer-gateway allows BOTH switches to forward L3 packets to the VIP MAC.",
            "3. Verify Host-1 pings VIP 172.16.10.1 and failover behavior.",
            "4. Migrate Vlan10 to VRRPv3 and compare multicast hello/virtual MAC addresses.",
        ],
        "tasks": [
            ("Task-01", "Verify show hsrp brief and show vpc consistency-parameters global."),
            ("Task-02", "Ping 172.16.10.1 from Host-1 and inspect ARP virtual MAC (0000.0c9f.f00a)."),
            ("Task-03", "Add VRRP group 20 (feature vrrp) on a new Vlan20 SVI with VIP 172.16.20.1."),
        ],
        "verify": ["show hsrp brief", "show vpc brief", "show vpc peer-keepalive", "show vrrp brief"],
        "quiz": [
            ("Why enable peer-gateway under vpc domain?", "So the vPC peer switch can route packets destined to its peer's HSRP/VRRP MAC locally without traversing the peer-link"),
            ("What is the HSRPv2 virtual MAC prefix for IPv4?", "0000.0c9f.fxxx"),
            ("What is the VRRP multicast address for IPv4?", "224.0.0.18"),
            ("Are both HSRP Active and Standby switches forwarding L3 in a vPC pair?", "Yes — NX-OS vPC enables active-active FHRP forwarding"),
            ("Which command enables HSRPv2 on NX-OS?", "hsrp version 2 under the SVI interface"),
        ],
    },
    {
        "domain_dir": "1-Domain_1_Network",
        "name": "Lab_005_NXOS_RSTP_MST_LACP_Bridge_Assurance",
        "badge": "RSTP+ / MST / LACP",
        "title": "NX-OS RSTP+, MST, LACP & Bridge Assurance",
        "subtitle": "DCCOR 350-601 v1.2 | Topic 1.2 | STP Root/BPDU Guard & Port-Channel",
        "bp_refs": "1.2",
        "ocg_ref": "Ch 2 (Implementing Data Center Switching Protocols)",
        "ram_gb": 18,
        "nodes": [
            {"id": "1", "name": "N9K-Core1", "kind": "nxos", "x": 670, "y": 190, "cfg": nx("N9K-Core1", """
feature lacp
vlan 10,20,30
spanning-tree mode mst
spanning-tree mst configuration
  name DCCOR
  revision 1
  instance 1 vlan 10,20
  instance 2 vlan 30
spanning-tree mst 0-1 priority 4096
spanning-tree mst 2 priority 8192
!
interface Ethernet1/1
  switchport
  switchport mode trunk
  spanning-tree port type network
  channel-group 10 mode active
  no shutdown
!
interface Ethernet1/2
  switchport
  switchport mode trunk
  spanning-tree port type network
  no shutdown
!
interface port-channel10
  switchport
  switchport mode trunk
  spanning-tree port type network
  no shutdown
""")},
            {"id": "2", "name": "N9K-Dist1", "kind": "nxos", "x": 380, "y": 420, "cfg": nx("N9K-Dist1", """
feature lacp
vlan 10,20,30
spanning-tree mode mst
spanning-tree mst configuration
  name DCCOR
  revision 1
  instance 1 vlan 10,20
  instance 2 vlan 30
spanning-tree mst 2 priority 4096
!
interface Ethernet1/1
  switchport
  switchport mode trunk
  spanning-tree port type network
  channel-group 10 mode active
  no shutdown
!
interface Ethernet1/2
  switchport
  switchport mode trunk
  spanning-tree port type network
  no shutdown
!
interface port-channel10
  switchport
  switchport mode trunk
  spanning-tree port type network
  no shutdown
""")},
            {"id": "3", "name": "N9K-Dist2", "kind": "nxos", "x": 960, "y": 420, "cfg": nx("N9K-Dist2", """
feature lacp
vlan 10,20,30
spanning-tree mode mst
spanning-tree mst configuration
  name DCCOR
  revision 1
  instance 1 vlan 10,20
  instance 2 vlan 30
!
interface Ethernet1/1
  switchport
  switchport mode trunk
  spanning-tree port type network
  no shutdown
!
interface Ethernet1/2
  switchport
  switchport mode trunk
  spanning-tree port type network
  no shutdown
""")},
        ],
        "links": [
            {"id": "1", "a": ("1", "1", "Eth1/1"), "b": ("2", "1", "Eth1/1"), "detail": "Po10 LACP Trunk | Bridge Assurance"},
            {"id": "2", "a": ("1", "2", "Eth1/2"), "b": ("3", "1", "Eth1/1"), "detail": "MST Trunk | DCCOR Rev 1"},
            {"id": "3", "a": ("2", "2", "Eth1/2"), "b": ("3", "2", "Eth1/2"), "detail": "MST Alternate Path | VLAN 10,20,30"},
        ],
        "objectives": [
            "1. Confirm MST region DCCOR Rev 1 consistency across all 3 Nexus switches.",
            "2. Verify N9K-Core1 is root for MST0/1 and N9K-Dist1 is root for MST2.",
            "3. Verify LACP Port-Channel 10 UP (SU) and Bridge Assurance enabled on network ports.",
            "4. Test Root Guard and BPDU Guard reaction on access/edge ports.",
        ],
        "tasks": [
            ("Task-01", "Verify show spanning-tree mst configuration and show port-channel summary."),
            ("Task-02", "Verify MST Instance 1 & 2 root bridge election and blocked alternate ports."),
            ("Task-03", "Configure Eth1/3 as port type edge + bpduguard enable on N9K-Dist2."),
        ],
        "verify": ["show spanning-tree mst", "show spanning-tree summary", "show port-channel summary", "show lacp neighbor"],
        "quiz": [
            ("What are the 3 parameters that must match for switches to share an MST region?", "Region name, revision number, and VLAN-to-instance mapping digest"),
            ("What happens if a Bridge Assurance port stops receiving BPDUs?", "Port enters BA-inconsistent (blocking) state"),
            ("Which port type enables Bridge Assurance on NX-OS?", "spanning-tree port type network"),
            ("What does (SU) mean in show port-channel summary?", "S = Layer 2 (Switched), U = In use"),
            ("Which guard prevents a downstream switch from becoming STP root?", "spanning-tree guard root"),
        ],
    },
    {
        "domain_dir": "1-Domain_1_Network",
        "name": "Lab_008_NXOS_SPAN_ERSPAN_NetFlow_Packet_Flow",
        "badge": "SPAN / ERSPAN / NETFLOW",
        "title": "NX-OS SPAN, ERSPAN, NetFlow & Packet Flow",
        "subtitle": "DCCOR 350-601 v1.2 | Topics 1.5 & 1.9 | Monitoring & Traffic Capture",
        "bp_refs": "1.5, 1.9",
        "ocg_ref": "Ch 6–7 (Monitoring & Nexus Dashboard)",
        "ram_gb": 16,
        "nodes": [
            {"id": "1", "name": "N9K-Mon1", "kind": "nxos", "x": 420, "y": 240, "cfg": nx("N9K-Mon1", """
feature netflow
!
flow record DC-REC
  match ipv4 source address
  match ipv4 destination address
  match ip protocol
  collect counter bytes
  collect counter packets
!
flow exporter TO-COLLECTOR
  destination 10.50.0.10
  transport udp 2055
  source loopback0
!
flow monitor DC-MON
  record DC-REC
  exporter TO-COLLECTOR
!
interface loopback0
  ip address 10.255.8.1/32
  no shutdown
!
interface Ethernet1/1
  no switchport
  ip address 10.0.81.1/30
  ip flow monitor DC-MON input
  no shutdown
!
interface Ethernet1/2
  no switchport
  ip address 10.50.0.1/24
  no shutdown
!
monitor session 1 type erspan-source
  source interface Ethernet1/1 both
  erspan-id 10
  vrf default
  destination ip 10.50.0.10
  no shut
""")},
            {"id": "2", "name": "N9K-Peer", "kind": "nxos", "x": 920, "y": 240, "cfg": nx("N9K-Peer", """
interface Ethernet1/1
  no switchport
  ip address 10.0.81.2/30
  no shutdown
""")},
            {"id": "3", "name": "Collector", "kind": "ubuntu_srv", "x": 670, "y": 460, "cfg": lin_sh("Collector", [
                "ip link set eth0 up",
                "ip addr add 10.50.0.10/24 dev eth0",
                "ip route replace default via 10.50.0.1",
            ])},
        ],
        "links": [
            {"id": "1", "a": ("1", "1", "Eth1/1"), "b": ("2", "1", "Eth1/1"), "detail": "10.0.81.0/30 | Monitored Transit"},
            {"id": "2", "a": ("1", "2", "Eth1/2"), "b": ("3", "0", "eth0"), "detail": "10.50.0.0/24 (.1 <-> .10) | Collector", "style": "dotted"},
        ],
        "objectives": [
            "1. Inspect ERSPAN Session 1 encapsulating Eth1/1 traffic inside GRE to 10.50.0.10.",
            "2. Verify NetFlow v9/IPFIX record, exporter (UDP 2055), and monitor binding.",
            "3. Generate ping traffic and capture ERSPAN GRE packets on Collector with tcpdump.",
            "4. Compare local SPAN vs RSPAN vs ERSPAN use cases in DC fabrics.",
        ],
        "tasks": [
            ("Task-01", "Verify show monitor session 1 and show flow monitor DC-MON."),
            ("Task-02", "Start tcpdump -i eth0 proto gre or udp port 2055 on Collector while pinging 10.0.81.2."),
            ("Task-03", "Inspect unicast CEF/adjacency lookup flow using show forwarding ipv4 route 10.0.81.2."),
        ],
        "verify": ["show monitor session 1", "show flow exporter TO-COLLECTOR", "show flow monitor DC-MON statistics", "show forwarding ipv4 route"],
        "quiz": [
            ("What encapsulation does ERSPAN use to carry mirrored frames over L3?", "GRE (IP protocol 47)"),
            ("What are the 3 building blocks of Flexible NetFlow on NX-OS?", "Flow record, flow exporter, and flow monitor"),
            ("Which command shows SPAN/ERSPAN session operational state?", "show monitor session all"),
            ("What UDP port is commonly used for NetFlow export?", "UDP 2055"),
            ("Does ERSPAN require a dedicated L2 VLAN across the fabric?", "No — it routes over L3 via GRE"),
        ],
    },
    {
        "domain_dir": "1-Domain_1_Network",
        "name": "Lab_009_NXOS_Config_Mgmt_Rollback_and_Telemetry",
        "badge": "CONFIG MGMT / TELEMETRY",
        "title": "NX-OS Checkpoints, Rollback & Streaming Telemetry",
        "subtitle": "DCCOR 350-601 v1.2 | Topics 1.8 & 1.10 | Assurance & Model-Driven Telemetry",
        "bp_refs": "1.8, 1.10",
        "ocg_ref": "Ch 6–7 (Config Management & Telemetry)",
        "ram_gb": 15,
        "nodes": [
            {"id": "1", "name": "N9K-Tel1", "kind": "nxos", "x": 420, "y": 240, "cfg": nx("N9K-Tel1", """
feature nxapi
feature telemetry
!
interface mgmt0
  vrf member management
  ip address 10.60.0.1/24
  no shutdown
!
interface Ethernet1/1
  no switchport
  ip address 10.0.91.1/30
  no shutdown
!
telemetry
  destination-group 100
    ip address 10.60.0.10 port 57000 protocol gRPC encoding GPB
  sensor-group 100
    data-source NX-API
    path "show interface brief" depth 0
  subscription 100
    dst-grp 100
    snsr-grp 100 sample-interval 10000
""")},
            {"id": "2", "name": "N9K-Tel2", "kind": "nxos", "x": 920, "y": 240, "cfg": nx("N9K-Tel2", """
interface Ethernet1/1
  no switchport
  ip address 10.0.91.2/30
  no shutdown
""")},
            {"id": "3", "name": "NetOps-Col", "kind": "ubuntu_netops", "x": 420, "y": 460, "cfg": lin_sh("NetOps-Col", [
                "ip link set eth0 up",
                "ip addr add 10.60.0.10/24 dev eth0",
            ])},
        ],
        "links": [
            {"id": "1", "a": ("1", "1", "Eth1/1"), "b": ("2", "1", "Eth1/1"), "detail": "10.0.91.0/30 | Fabric Link"},
            {"id": "2", "a": ("1", "0", "mgmt0"), "b": ("3", "0", "eth0"), "detail": "10.60.0.0/24 (.1 <-> .10) | gRPC / NX-API", "style": "dotted"},
        ],
        "objectives": [
            "1. Create named NX-OS checkpoints, modify config, diff, and perform atomic rollback.",
            "2. Verify config-replace and archive diff commands (Topic 1.8).",
            "3. Inspect streaming telemetry destination-group, sensor-group, and subscription (Topic 1.10).",
            "4. Contrast push-based gRPC/GPB telemetry vs pull-based SNMP polling.",
        ],
        "tasks": [
            ("Task-01", "Run 'checkpoint BASELINE', add Loopback55, run 'show diff rollback-patch checkpoint BASELINE running-config'."),
            ("Task-02", "Roll back cleanly using 'rollback running-config checkpoint BASELINE' and verify Lo55 is gone."),
            ("Task-03", "Verify 'show telemetry transport' and 'show telemetry control stats' on N9K-Tel1."),
        ],
        "verify": ["show checkpoint summary", "show telemetry data-source", "show telemetry control stats", "show nxapi"],
        "quiz": [
            ("Which NX-OS feature pushes periodic/event-driven data instead of polling?", "Model-Driven Streaming Telemetry (feature telemetry)"),
            ("Which command previews changes before rolling back to a checkpoint?", "show diff rollback-patch checkpoint <name> running-config"),
            ("What transport/encoding pair is standard for NX-OS MDT?", "gRPC + GPB (or JSON)"),
            ("How do you save a restorable configuration snapshot on NX-OS?", "checkpoint <name>"),
            ("What replaces legacy SNMP for real-time sub-second DC assurance?", "Streaming telemetry (gNMI/gRPC/NX-API)"),
        ],
    },
    {
        "domain_dir": "1-Domain_1_Network",
        "name": "Lab_010_Nexus_Dashboard_OTV_ISSU_and_Cloud_Simulator",
        "badge": "ND / OTV / ISSU / CLOUD",
        "title": "Nexus Dashboard, OTV, ISSU & NIST Cloud Simulator",
        "subtitle": "DCCOR 350-601 v1.2 | Topics 1.3, 1.6, 1.7, 1.11 | Offline Mock (ACI Excluded -> External VM)",
        "bp_refs": "1.3, 1.6, 1.7, 1.11",
        "ocg_ref": "Ch 3, 5, 7, 11 (OTV, Cloud, Nexus Dashboard, ISSU)",
        "ram_gb": 2,
        "nodes": [
            {"id": "1", "name": "ND-Mock-Sim", "kind": "ubuntu_netops", "x": 670, "y": 290, "cfg": mock_sim_sh(
                "ND-Mock-Sim", "nd_ops_sim", 8101,
                "DCCOR Domain 1 Mock (ND/OTV/ISSU/NIST Cloud — Zero ACI)",
                "=== DCCOR Domain 1 Offline Simulator (Topics 1.3 OTV, 1.6 Cloud, 1.7 ISSU, 1.11 ND) ===",
                {
                    "show otv": "OTV Overlay1 | Join-If: Eth1/1 | Control-Group: 239.1.1.1 | Extend-VLAN: 100-110 | Site-ID: 0x0001 | MAC-in-IP over L3",
                    "show install all impact": "Nondisruptive ISSU eligible: NO (EPLD mismatch) | Check: show install all impact nxos bootflash:nxos64.bin",
                    "show nexus-dashboard services": "Nexus Dashboard Services: NDFC (Fabric Controller), NDI (Insights/Assurance), NDO (Orchestrator) [ACI ran on external VM]",
                    "show cloud models": "NIST 800-145 Service: IaaS / PaaS / SaaS | Deployment: Public / Private / Hybrid / Community | 5 chars: On-demand, Broad access, Resource pool, Elasticity, Measured",
                },
                {
                    "/api/v1/nd": {"services": ["NDFC", "NDI", "NDO"], "aci_note": "Excluded per lab plan (external ACI VM)"},
                    "/api/v1/otv": {"overlay": "Overlay1", "site_id": "0x0001", "arp_nd_suppression": True},
                    "/api/v1/issu": {"types": ["disruptive", "nondisruptive", "epld", "smu-patch"], "precheck": "show install all impact"},
                    "/api/v1/cloud": {"standard": "NIST SP 800-145", "models": ["IaaS", "PaaS", "SaaS"], "deployments": ["Public", "Private", "Hybrid", "Community"]},
                },
            )},
        ],
        "links": [],
        "objectives": [
            "1. Practice Nexus Dashboard service capabilities (NDFC, NDI, NDO) via mock CLI/REST.",
            "2. Review OTV DCI concepts (edge device, join interface, AED, ARP suppression).",
            "3. Evaluate NX-OS ISSU disruptive vs nondisruptive, EPLD, and SMU patch impacts.",
            "4. Verify NIST SP 800-145 cloud service/deployment models (Note: ACI 1.4 -> External ACI VM).",
        ],
        "tasks": [
            ("Task-01", "Run python3 /opt/dccor-sim/nd_ops_sim.py and inspect all 4 show commands."),
            ("Task-02", "Query curl -s http://127.0.0.1:8101/api/v1/issu and /api/v1/nd and verify JSON payloads."),
            ("Task-03", "Document when EPLD upgrades require disruptive maintenance windows vs nondisruptive ISSU."),
        ],
        "verify": ["curl -s http://127.0.0.1:8101/health", "curl -s http://127.0.0.1:8101/api/v1/cloud"],
        "quiz": [
            ("Which NX-OS command previews whether an upgrade is disruptive or nondisruptive?", "show install all impact nxos bootflash:<image>"),
            ("What does EPLD stand for?", "Erasable Programmable Logic Device"),
            ("Which OTV role forwards Layer 2 traffic for a given VLAN at a site?", "Authoritative Edge Device (AED)"),
            ("List the 3 NIST 800-145 cloud service models.", "IaaS, PaaS, SaaS"),
            ("Which platform unifies NDFC, NDI, and NDO in Cisco Data Center?", "Cisco Nexus Dashboard"),
        ],
    },

    # =========================================================================
    # PHASE 2 — 2-Domain_2_Compute (25% — 2 Offline REST/CLI Simulators)
    # =========================================================================
    {
        "domain_dir": "2-Domain_2_Compute",
        "name": "Lab_001_Intersight_REST_API_and_UCS_Profile_Validator",
        "badge": "UCS / INTERSIGHT IMM",
        "title": "Intersight REST API & UCS-X IMM Profile Simulator",
        "subtitle": "DCCOR 350-601 v1.2 | Topics 2.1–2.3 | Rack, Blade, Pools, Policies & Templates",
        "bp_refs": "2.1, 2.2.a-e, 2.3",
        "ocg_ref": "Ch 12–14, 17 (UCS & Intersight Managed Mode)",
        "ram_gb": 2,
        "nodes": [
            {"id": "1", "name": "UCS-Intersight-Sim", "kind": "ubuntu_netops", "x": 670, "y": 290, "cfg": mock_sim_sh(
                "UCS-Intersight-Sim", "intersight_sim", 8201,
                "Intersight Managed Mode & UCS Profile Mock API",
                "=== Cisco UCS Rack/Blade/UCS-X IMM Offline REST & CLI Simulator (Topics 2.1-2.3) ===",
                {
                    "show ucs chassis": "Chassis 1: UCS-X9508 (IMM) | Nodes: 4x X210c M7 | FI-A/B: UCS-FI-6536 | Status: Healthy",
                    "show pools": "IP-Pool: KVM-MGMT (10.200.0.10-50) | MAC-Pool-A: 00:25:B5:AA:00:01-FF | WWNN: 20:00:00:25:B5:00:00:00 | WWPN-A: 20:00:00:25:B5:AA:00:01 | UUID-Pool: 100",
                    "show service-profile": "Profile: PROD-ESXI-01 (Updating Template) | vNIC-A(Fabric A, VLAN 10,20) | vHBA-A(VSAN 100) | Boot: SAN-Primary->Local",
                    "show qos": "Platinum(Cos5, No-Drop) | FC(Cos3, No-Drop, MTU 2158) | BestEffort(MTU 1500/9216)",
                },
                {
                    "/api/v1/compute/PhysicalSummaries": {"Chassis": "UCSX-9508", "Mode": "Intersight Managed Mode (IMM)", "Servers": ["UCSC-C240-M7", "UCSX-210C-M7"]},
                    "/api/v1/server/Profiles": [{"Name": "PROD-ESXI-01", "Template": "ESXI-IMM-TMPL", "BootPolicy": "SAN-BOOT", "LanPolicy": "VNIC-AB-FAILOVER", "SanPolicy": "VHBA-VSAN100-200"}],
                    "/api/v1/mac/Pools": {"FabricA": "00:25:B5:AA:00:01-FF", "FabricB": "00:25:B5:BB:00:01-FF"},
                    "/api/v1/fcpool/Pools": {"WWNN": "20:00:00:25:B5:00:00:00", "WWPN_A": "20:00:00:25:B5:AA:00:01", "WWPN_B": "20:00:00:25:B5:BB:00:01"},
                },
            )},
        ],
        "links": [],
        "objectives": [
            "1. Query simulated Intersight REST endpoints for UCS-X9508 IMM, Rack C240, and Blade profiles.",
            "2. Validate MAC, WWNN/WWPN, UUID, and KVM IP pools with Fabric A/B separation.",
            "3. Inspect LAN (VLAN/QoS/no-drop FCoE), SAN (vHBA/VSAN/zoning), and Boot policies.",
            "4. Differentiate UCSM vs Intersight Managed Mode (IMM) architecture.",
        ],
        "tasks": [
            ("Task-01", "Run python3 /opt/dccor-sim/intersight_sim.py and inspect chassis, pools, profile, and QoS."),
            ("Task-02", "Query http://127.0.0.1:8201/api/v1/server/Profiles and /api/v1/fcpool/Pools using curl + jq."),
            ("Task-03", "Write a Python check validating WWPN-A uses AA and WWPN-B uses BB for fabric isolation."),
        ],
        "verify": ["curl -s http://127.0.0.1:8201/health", "curl -s http://127.0.0.1:8201/api/v1/mac/Pools"],
        "quiz": [
            ("What is the difference between WWNN and WWPN in UCS SAN pools?", "WWNN identifies the server/node; WWPN identifies each individual vHBA port"),
            ("Which management mode replaces UCS Manager for UCS-X series?", "Intersight Managed Mode (IMM)"),
            ("What separates Fabric A and Fabric B failover safely in UCS?", "Distinct MAC/WWPN pools & vNIC/vHBA pinned per fabric (no cross-fabric L2 loop)"),
            ("Which UCS QoS class carries FCoE traffic?", "FC class (CoS 3, No-Drop, MTU 2158)"),
            ("What is an Updating vs Initial Service Profile Template?", "Updating propagates policy changes automatically; Initial only copies at creation time"),
        ],
    },
    {
        "domain_dir": "2-Domain_2_Compute",
        "name": "Lab_002_UCS_Firmware_Backup_Monitoring_Simulator",
        "badge": "UCS OPS / FIRMWARE",
        "title": "UCS Firmware, Backup/Restore & Monitoring Simulator",
        "subtitle": "DCCOR 350-601 v1.2 | Topics 2.4–2.6 | Firmware Auto-Install, Backup Types & SPAN",
        "bp_refs": "2.4, 2.5, 2.6",
        "ocg_ref": "Ch 13–15 (UCS Ops, Backup & HyperFlex Overview)",
        "ram_gb": 2,
        "nodes": [
            {"id": "1", "name": "UCS-Ops-Sim", "kind": "ubuntu_netops", "x": 670, "y": 290, "cfg": mock_sim_sh(
                "UCS-Ops-Sim", "ucs_ops_sim", 8202,
                "UCS Firmware, Backup/Restore & Monitoring Mock API",
                "=== UCS Firmware, Backup/Restore & Monitoring Simulator (Topics 2.4-2.6) ===",
                {
                    "show backup types": "1. Full State (binary, disaster recovery, same chassis/FI) | 2. All Config (XML, logical+system) | 3. System Config (XML) | 4. Logical Config (XML, pools/policies/SPs)",
                    "show firmware order": "1. UCSM/Intersight Infra (FI-B subordinate -> FI-A primary, IOM) | 2. Server Bundle (BIOS, CIMC, Adapter via Host Firmware Package + Maint Policy User-Ack)",
                    "show span ucs": "UCS Traffic Monitoring Session: Source vNIC/Uplink -> Dest FI Monitor Port (must be unconfigured ethernet port)",
                    "show hyperflex": "Cisco HyperFlex (Ch 15): HX Data Platform merges local NVMe/SSD across UCS nodes into distributed log-structured datastore (now succeeded by HCI/Compute Ops).",
                },
                {
                    "/api/v1/backup/types": ["Full State (binary)", "All Configuration (XML)", "System Configuration (XML)", "Logical Configuration (XML)"],
                    "/api/v1/firmware/sequence": ["FI-B (subordinate)", "FI-A (primary)", "IOM/IFM", "Host Firmware Package (user-ack)"],
                    "/api/v1/monitoring": {"tools": ["Cisco Intersight", "UCS Eth/FC SPAN", "SNMPv3", "Syslog", "Call Home"]},
                },
            )},
        ],
        "links": [],
        "objectives": [
            "1. Compare the 4 UCS backup types and pick the correct restore scope per failure.",
            "2. Walk through disruptive vs nondisruptive FI/IOM/Host Firmware upgrade order.",
            "3. Configure UCS Ethernet/FC monitoring (SPAN) and Intersight health alerts.",
            "4. Review HyperFlex distributed storage basics (OCG Ch 15).",
        ],
        "tasks": [
            ("Task-01", "Inspect all 4 UCS backup types via the CLI simulator and REST API."),
            ("Task-02", "Trace a nondisruptive FI-B -> FI-A Auto-Install sequence and identify when reboot occurs."),
            ("Task-03", "Match failure scenarios (lost FI vs lost service profile) to Full State vs Logical XML backup."),
        ],
        "verify": ["curl -s http://127.0.0.1:8202/health", "curl -s http://127.0.0.1:8202/api/v1/backup/types"],
        "quiz": [
            ("Which UCS backup type is binary and used for bare-metal disaster recovery?", "Full State backup"),
            ("Which UCS backup type exports pools, policies, and service profiles in XML?", "Logical Configuration backup"),
            ("Which Fabric Interconnect upgrades first during Auto-Install?", "Subordinate FI first, then Primary FI after cluster sync"),
            ("What Maintenance Policy prevents immediate server reboot during firmware updates?", "User Ack (user-ack)"),
            ("Can a Full State backup be restored onto a different hardware model FI?", "No — Full State requires matching hardware/release; use All Config XML otherwise"),
        ],
    },

    # =========================================================================
    # PHASE 3 — 3-Domain_3_Storage_Network (20% — 1 Live iSCSI/NFS + 1 MDS FC Sim)
    # =========================================================================
    {
        "domain_dir": "3-Domain_3_Storage_Network",
        "name": "Lab_001_Data_Center_iSCSI_and_NFS_over_NXOS",
        "badge": "ISCSI / NFS STORAGE",
        "title": "Data Center iSCSI & NFS Storage over NX-OS",
        "subtitle": "DCCOR 350-601 v1.2 | Topic 3.2 | Jumbo MTU 9216, VLAN 100 Storage Fabric",
        "bp_refs": "3.2",
        "ocg_ref": "Ch 10 (NFS, NAS & iSCSI Concepts)",
        "ram_gb": 16,
        "nodes": [
            {"id": "1", "name": "N9K-SAN-A", "kind": "nxos", "x": 420, "y": 230, "cfg": nx("N9K-SAN-A", """
vlan 100
  name STORAGE-ISCSI-NFS
!
interface Ethernet1/1
  description TO-STORAGE-ARRAY
  switchport
  switchport access vlan 100
  mtu 9216
  spanning-tree port type edge
  no shutdown
!
interface Ethernet1/2
  description TO-ESXI-INITIATOR
  switchport
  switchport access vlan 100
  mtu 9216
  spanning-tree port type edge
  no shutdown
!
interface Ethernet1/3
  description ISL-TO-N9K-SAN-B
  switchport
  switchport mode trunk
  switchport trunk allowed vlan 100
  mtu 9216
  no shutdown
""")},
            {"id": "2", "name": "N9K-SAN-B", "kind": "nxos", "x": 920, "y": 230, "cfg": nx("N9K-SAN-B", """
vlan 100
  name STORAGE-ISCSI-NFS
!
interface Ethernet1/3
  description ISL-TO-N9K-SAN-A
  switchport
  switchport mode trunk
  switchport trunk allowed vlan 100
  mtu 9216
  no shutdown
""")},
            {"id": "3", "name": "Storage-Target", "kind": "ubuntu_srv", "x": 380, "y": 460, "cfg": lin_sh("Storage-Target", [
                "ip link set eth0 mtu 9000 up",
                "ip addr add 10.100.0.10/24 dev eth0",
                "echo 'Ready for NFS export (/srv/nfs) & targetcli iSCSI IQN iqn.2026-12.lab:target01 (TCP 3260)'",
            ])},
            {"id": "4", "name": "Host-Initiator", "kind": "ubuntu_srv", "x": 920, "y": 460, "cfg": lin_sh("Host-Initiator", [
                "ip link set eth0 mtu 9000 up",
                "ip addr add 10.100.0.20/24 dev eth0",
                "echo 'Ready for open-iscsi discovery -> 10.100.0.10:3260 & NFS mount 10.100.0.10:/srv/nfs'",
            ])},
        ],
        "links": [
            {"id": "1", "a": ("1", "3", "Eth1/3"), "b": ("2", "3", "Eth1/3"), "detail": "VLAN 100 Trunk | MTU 9216"},
            {"id": "2", "a": ("1", "1", "Eth1/1"), "b": ("3", "0", "eth0"), "detail": "10.100.0.10/24 | iSCSI/NFS Target", "style": "dotted"},
            {"id": "3", "a": ("1", "2", "Eth1/2"), "b": ("4", "0", "eth0"), "detail": "10.100.0.20/24 | Initiator", "style": "dotted"},
        ],
        "objectives": [
            "1. Validate Jumbo MTU (9216 on NX-OS, 9000 on Linux) end-to-end with DF-bit ping.",
            "2. Configure NFS export (/srv/nfs) on Storage-Target and mount from Host-Initiator.",
            "3. Configure iSCSI target LUN (TCP 3260) via targetcli and discover/login via iscsiadm.",
            "4. Contrast block-level iSCSI/FC vs file-level NFS/NAS protocols.",
        ],
        "tasks": [
            ("Task-01", "Run 'ping -M do -s 8972 10.100.0.10' from Host-Initiator to prove end-to-end Jumbo frames."),
            ("Task-02", "Verify VLAN 100 MAC learning and MTU on N9K-SAN-A Eth1/1 and Eth1/2."),
            ("Task-03", "Export /srv/nfs (nfs-kernel-server) and mount it on /mnt/dc-nfs; test iSCSI port 3260 discovery."),
        ],
        "verify": ["show interface Ethernet1/1 | i MTU", "show mac address-table vlan 100", "ping -M do -s 8972 10.100.0.10"],
        "quiz": [
            ("What TCP port does iSCSI target discovery/login use by default?", "TCP 3260"),
            ("Why use -s 8972 with ping -M do to test 9000-byte MTU?", "8972 payload + 20 IP header + 8 ICMP header = 9000 bytes"),
            ("Is iSCSI block-level or file-level storage?", "Block-level (SCSI commands encapsulated over TCP/IP)"),
            ("Is NFS block-level or file-level storage?", "File-level (NAS protocol)"),
            ("What identifies an iSCSI target or initiator uniquely?", "IQN (iSCSI Qualified Name) or EUI"),
        ],
    },
    {
        "domain_dir": "3-Domain_3_Storage_Network",
        "name": "Lab_002_Fibre_Channel_MDS_CLI_and_Zoning_Simulator",
        "badge": "MDS FC / SAN ZONING",
        "title": "Fibre Channel MDS CLI, VSAN, Zoning & FCoE Simulator",
        "subtitle": "DCCOR 350-601 v1.2 | Topics 3.1.a–i, 3.3–3.4 | Offline MDS NX-OS Simulator",
        "bp_refs": "3.1.a-i, 3.3, 3.4",
        "ocg_ref": "Ch 8–9, 11 (FC, FCoE Unified Fabric & SAN Ops)",
        "ram_gb": 2,
        "nodes": [
            {"id": "1", "name": "MDS-SAN-Sim", "kind": "ubuntu_netops", "x": 670, "y": 290, "cfg": mock_sim_sh(
                "MDS-SAN-Sim", "mds_fc_sim", 8301,
                "Cisco MDS Fibre Channel / VSAN / Zoning / FCoE Simulator",
                "=== Cisco MDS NX-OS Fibre Channel & FCoE Simulator (Topics 3.1.a-i, 3.3-3.4) ===",
                {
                    "show vsan": "vsan 1: default | vsan 100: PROD-SAN-A (active, interop default) | vsan 200: PROD-SAN-B (active)",
                    "show flogi database": "fc1/1  100  0x640000  20:00:00:25:b5:aa:00:01  (ESXi-01-HBA1) | fc1/2  100  0x640001  50:00:09:72:00:11:22:01 (ARRAY-CTRL-A)",
                    "show fcns database": "VSAN 100: 0x640000 N 20:00:00:25:b5:aa:00:01 [ESXi-01-HBA1] | 0x640001 N 50:00:09:72:00:11:22:01 [ARRAY-CTRL-A]",
                    "show zoneset active": "zoneset name ZSET-A vsan 100\n  zone name Z-ESXI01-ARRAYA vsan 100\n    * fcid 0x640000 [device-alias ESXi-01-HBA1]\n    * fcid 0x640001 [device-alias ARRAY-CTRL-A]",
                    "show device-alias database": "device-alias name ESXi-01-HBA1 pwwn 20:00:00:25:b5:aa:00:01\ndevice-alias name ARRAY-CTRL-A pwwn 50:00:09:72:00:11:22:01",
                    "show npv status": "NPV: Translates N_Port->F_Port using FDISC/NPIV; avoids consuming Domain IDs on upstream core SAN switch.",
                    "show cfs status": "CFS distributes device-alias, enhanced zoning, and port-security across fabric peers.",
                },
                {
                    "/api/v1/vsans": [1, 100, 200],
                    "/api/v1/fcid_anatomy": {"bits": "24-bit FCID", "structure": "Domain ID (8b) | Area ID (8b) | Port ID (8b)"},
                    "/api/v1/zoning": {"mode": "enhanced", "best_practice": "single-initiator single-target (or smart zoning)", "active_zoneset": "ZSET-A"},
                    "/api/v1/npv_npiv": {"NPV": "Edge blade/FI switch mode (no Domain ID)", "NPIV": "Multiple FCIDs per physical N_Port via FDISC"},
                },
            )},
        ],
        "links": [],
        "objectives": [
            "1. Inspect VSAN isolation, FLOGI login, 24-bit FCID structure, and FCNS name server.",
            "2. Walk through Enhanced Zoning with CFS distribution and device-aliases.",
            "3. Contrast NPV (edge switch) vs NPIV (upstream core switch) login flows.",
            "4. Review FCoE FIP/FCF/CNA concepts and SAN EPLD/ISSU monitoring (3.3–3.4).",
        ],
        "tasks": [
            ("Task-01", "Run python3 /opt/dccor-sim/mds_fc_sim.py and execute all 7 show commands."),
            ("Task-02", "Query http://127.0.0.1:8301/api/v1/fcid_anatomy and /api/v1/npv_npiv."),
            ("Task-03", "Write the exact MDS CLI sequence to create device-alias, zone, add to zoneset, and activate + commit CFS."),
        ],
        "verify": ["curl -s http://127.0.0.1:8301/health", "curl -s http://127.0.0.1:8301/api/v1/zoning"],
        "quiz": [
            ("What are the three 8-bit fields of a 24-bit FCID?", "Domain ID, Area ID, and Port ID"),
            ("What is the difference between FLOGI and FDISC?", "FLOGI gets the first FCID on a link; FDISC requests additional FCIDs under NPIV"),
            ("Which service distributes enhanced zoning and device-aliases across switches?", "CFS (Cisco Fabric Services)"),
            ("Does an NPV switch consume a Fibre Channel Domain ID?", "No — it proxies logins to an upstream NPIV-enabled core switch"),
            ("Which command activates a zoneset in VSAN 100?", "zoneset activate name <name> vsan 100"),
        ],
    },

    # =========================================================================
    # PHASE 4 — 4-Domain_4_Automation_and_AI (15% — 5 Lean Live Labs)
    # =========================================================================
    {
        "domain_dir": "4-Domain_4_Automation_and_AI",
        "name": "Lab_001_NXOS_EEM_Scheduler_Bash_GuestShell_OnBox_Python",
        "badge": "EEM / SCHEDULER / GUESTSHELL",
        "title": "NX-OS EEM, Scheduler, Bash, Guest Shell & On-Box Python",
        "subtitle": "DCCOR 350-601 v1.2 | Topics 4.1.a–c, 4.1.e | On-Box Automation",
        "bp_refs": "4.1.a, 4.1.b, 4.1.c, 4.1.e",
        "ocg_ref": "Ch 16 (Automation and Scripting Tools)",
        "ram_gb": 6,
        "nodes": [
            {"id": "1", "name": "N9K-Auto1", "kind": "nxos", "x": 670, "y": 290, "cfg": nx("N9K-Auto1", """
feature bash-shell
feature scheduler
!
interface loopback0
  ip address 10.255.41.1/32
  no shutdown
!
event manager applet LINK-LOG
  event syslog pattern "IF_DOWN"
  action 1.0 cli command "show interface brief > bootflash:if_down.txt"
  action 2.0 syslog priority warnings msg "EEM captured IF_DOWN snapshot"
!
scheduler job name BACKUP-CFG
  copy running-config bootflash:daily_backup.cfg
  end-job
!
scheduler schedule name DAILY-BACKUP
  job name BACKUP-CFG
  time start now repeat 24:00
""")},
        ],
        "links": [],
        "objectives": [
            "1. Verify EEM applet LINK-LOG triggers automatically on IF_DOWN syslog event.",
            "2. Inspect scheduler job BACKUP-CFG and schedule DAILY-BACKUP execution.",
            "3. Enter bash-shell (run bash) and inspect Guest Shell readiness.",
            "4. Execute on-box Python ('python3 -c \"import cli; print(cli.cli(\\\"show ver\\\")[:120])\"').",
        ],
        "tasks": [
            ("Task-01", "Verify 'show event manager policy state' and trigger LINK-LOG by flapping loopback10."),
            ("Task-02", "Verify 'show scheduler schedule' and inspect bootflash:daily_backup.cfg."),
            ("Task-03", "Run an on-box Python script importing cli/clid to print JSON interface status."),
        ],
        "verify": ["show event manager policy state", "show scheduler schedule", "show guestshell", "dir bootflash:"],
        "quiz": [
            ("Which NX-OS feature enables periodic cron-like CLI jobs?", "feature scheduler"),
            ("What does clid() return compared to cli() in NX-OS on-box Python?", "clid() returns structured JSON string; cli() returns plain CLI text"),
            ("How do you launch Linux bash from NX-OS CLI?", "feature bash-shell, then 'run bash'"),
            ("What isolated Linux container runs natively inside NX-OS?", "Guest Shell (guestshell enable / guestshell)"),
            ("Which EEM event triggers on a console/log message?", "event syslog pattern \"...\""),
        ],
    },
    {
        "domain_dir": "4-Domain_4_Automation_and_AI",
        "name": "Lab_002_NXOS_NXAPI_REST_JSON_XML_and_Python",
        "badge": "NX-API / REST / PYTHON",
        "title": "NX-OS NX-API REST (JSON/XML) & Python Automation",
        "subtitle": "DCCOR 350-601 v1.2 | Topics 4.1.d & 4.2.b | Programmatic APIs",
        "bp_refs": "4.1.d, 4.2.b",
        "ocg_ref": "Ch 16–17 (REST APIs & Python)",
        "ram_gb": 8,
        "nodes": [
            {"id": "1", "name": "N9K-API1", "kind": "nxos", "x": 420, "y": 280, "cfg": nx("N9K-API1", """
feature nxapi
nxapi http port 80
nxapi sandbox
!
interface mgmt0
  vrf member management
  ip address 10.42.0.1/24
  no shutdown
!
interface loopback0
  ip address 10.255.42.1/32
  no shutdown
""")},
            {"id": "2", "name": "NetOps-Dev", "kind": "ubuntu_netops", "x": 920, "y": 280, "cfg": lin_sh("NetOps-Dev", [
                "ip link set eth0 up",
                "ip addr add 10.42.0.10/24 dev eth0",
                "mkdir -p /opt/dccor-api",
            ])},
        ],
        "links": [
            {"id": "1", "a": ("1", "0", "mgmt0"), "b": ("2", "0", "eth0"), "detail": "10.42.0.0/24 (.1 <-> .10) | NX-API HTTP/S", "style": "dotted"},
        ],
        "objectives": [
            "1. Enable & verify NX-API Sandbox + /ins REST endpoint (JSON & XML encodings).",
            "2. Query 'show version' and 'show interface brief' via Python requests (cli_show).",
            "3. Push a new Loopback100 config via NX-API cli_conf JSON-RPC POST.",
            "4. Compare NX-API CLI (json/xml) vs NX-API REST (DME Managed Objects).",
        ],
        "tasks": [
            ("Task-01", "Verify ping 10.42.0.1 from NetOps-Dev and check 'show nxapi' on N9K-API1."),
            ("Task-02", "Send POST http://10.42.0.1/ins with Content-Type: application/json and application/xml."),
            ("Task-03", "Create Loopback100 10.100.42.1/32 via Python requests cli_conf and verify on CLI."),
        ],
        "verify": ["show nxapi", "show feature | i nxapi", "show ip interface brief"],
        "quiz": [
            ("What URI endpoint accepts NX-API CLI JSON/XML payloads?", "http(s)://<switch>/ins"),
            ("What NX-API payload type executes configuration commands?", "cli_conf"),
            ("Which NX-API mode exposes the native DME object tree?", "NX-API REST (/api/mo/sys/...)"),
            ("What two encodings does Topic 4.1.d require for NX-API?", "JSON and XML"),
            ("Which command enables the interactive web tester on NX-OS?", "nxapi sandbox"),
        ],
    },
    {
        "domain_dir": "4-Domain_4_Automation_and_AI",
        "name": "Lab_003_NXOS_Ansible_and_Terraform_IaC",
        "badge": "ANSIBLE / TERRAFORM",
        "title": "NX-OS Ansible & Terraform Infrastructure-as-Code",
        "subtitle": "DCCOR 350-601 v1.2 | Topics 4.2.a & 4.2.f | Idempotent DC Fabric Automation",
        "bp_refs": "4.2.a, 4.2.f",
        "ocg_ref": "Ch 17 (Orchestration Technologies)",
        "ram_gb": 15,
        "nodes": [
            {"id": "1", "name": "N9K-IAC1", "kind": "nxos", "x": 420, "y": 230, "cfg": nx("N9K-IAC1", """
feature nxapi
feature interface-vlan
!
interface mgmt0
  vrf member management
  ip address 10.43.0.11/24
  no shutdown
""")},
            {"id": "2", "name": "N9K-IAC2", "kind": "nxos", "x": 920, "y": 230, "cfg": nx("N9K-IAC2", """
feature nxapi
feature interface-vlan
!
interface mgmt0
  vrf member management
  ip address 10.43.0.12/24
  no shutdown
""")},
            {"id": "3", "name": "IAC-Ctrl", "kind": "ubuntu_netops", "x": 670, "y": 460, "cfg": lin_sh("IAC-Ctrl", [
                "ip link set eth0 up",
                "ip addr add 10.43.0.10/24 dev eth0",
                "mkdir -p /opt/dccor-iac",
                "cat <<'EOF' > /opt/dccor-iac/inventory.ini\n[nxos]\nN9K-IAC1 ansible_host=10.43.0.11\nN9K-IAC2 ansible_host=10.43.0.12\nEOF",
                "cat <<'EOF' > /opt/dccor-iac/vlans.yml\n---\n- name: Declarative NX-OS VLANs\n  hosts: nxos\n  gather_facts: false\n  tasks:\n    - cisco.nxos.nxos_vlans:\n        config:\n          - vlan_id: 110\n            name: PROD-WEB\n          - vlan_id: 120\n            name: PROD-APP\n        state: merged\nEOF",
                "cat <<'EOF' > /opt/dccor-iac/main.tf\n# Terraform CiscoDevNet/nxos sample (terraform init && terraform plan)\nterraform {\n  required_providers {\n    nxos = { source = \"CiscoDevNet/nxos\" }\n  }\n}\nEOF",
            ])},
        ],
        "links": [
            {"id": "1", "a": ("1", "0", "mgmt0"), "b": ("3", "0", "eth0"), "detail": "10.43.0.0/24 (.11 <-> .10) | Ansible/TF", "style": "dotted"},
            {"id": "2", "a": ("2", "0", "mgmt0"), "b": ("3", "0", "eth0"), "detail": "10.43.0.0/24 (.12 <-> .10) | Ansible/TF", "style": "dotted"},
        ],
        "objectives": [
            "1. Run idempotent Ansible playbook (/opt/dccor-iac/vlans.yml) against both Nexus switches.",
            "2. Re-run playbook and confirm changed=0 (idempotency).",
            "3. Inspect Terraform CiscoDevNet/nxos provider workflow (init/plan/apply/destroy).",
            "4. Contrast agentless Ansible push vs declarative state-tracked Terraform.",
        ],
        "tasks": [
            ("Task-01", "Verify connectivity from IAC-Ctrl to 10.43.0.11 and 10.43.0.12."),
            ("Task-02", "Run ansible-playbook -i /opt/dccor-iac/inventory.ini /opt/dccor-iac/vlans.yml twice (verify changed=0)."),
            ("Task-03", "Review /opt/dccor-iac/main.tf and compare state management (terraform.tfstate vs Ansible)."),
        ],
        "verify": ["show vlan brief", "ansible-playbook --version"],
        "quiz": [
            ("Which Ansible collection manages Cisco NX-OS?", "cisco.nxos"),
            ("What does idempotency mean in Ansible?", "Re-running the same playbook produces the same state with changed=0"),
            ("How does Terraform track deployed infrastructure state?", "State file (terraform.tfstate)"),
            ("Is Ansible agentless or agent-based on NX-OS?", "Agentless (uses NX-API or SSH/network_cli)"),
            ("Which Terraform command previews changes without applying them?", "terraform plan"),
        ],
    },
    {
        "domain_dir": "4-Domain_4_Automation_and_AI",
        "name": "Lab_004_NXOS_POAP_Zero_Touch_Provisioning",
        "badge": "POAP / ZTP",
        "title": "NX-OS POAP Zero-Touch Provisioning",
        "subtitle": "DCCOR 350-601 v1.2 | Topic 4.2.c | DHCP Options, TFTP/HTTP & Boot Script",
        "bp_refs": "4.2.c",
        "ocg_ref": "Ch 17 (POAP Automation)",
        "ram_gb": 9,
        "nodes": [
            {"id": "1", "name": "N9K-POAP", "kind": "nxos", "x": 420, "y": 280, "cfg": nx("N9K-POAP", """
interface mgmt0
  vrf member management
  ip address 10.44.0.2/24
  no shutdown
""")},
            {"id": "2", "name": "POAP-Server", "kind": "ubuntu_srv", "x": 920, "y": 280, "cfg": lin_sh("POAP-Server", [
                "ip link set eth0 up",
                "ip addr add 10.44.0.10/24 dev eth0",
                "mkdir -p /srv/poap",
                "echo '#!/bin/env python3\n# Sample NX-OS POAP hook: verify MD5, download cfg, copy to startup' > /srv/poap/poap_script.py",
                "nohup python3 -m http.server 8080 --directory /srv/poap >/var/log/poap_http.log 2>&1 &",
            ])},
        ],
        "links": [
            {"id": "1", "a": ("1", "0", "mgmt0"), "b": ("2", "0", "eth0"), "detail": "10.44.0.0/24 (.2 <-> .10) | DHCP/TFTP/HTTP", "style": "dotted"},
        ],
        "objectives": [
            "1. Walk through the 4 POAP phases: Power-Up -> USB/DHCP -> Script Exec -> Post-Reload.",
            "2. Inspect DHCP Option 66 (TFTP/server) & Option 67 (bootfile script name).",
            "3. Verify HTTP serving /srv/poap/poap_script.py from POAP-Server.",
            "4. Understand MD5 checksum verification before applying image/config.",
        ],
        "tasks": [
            ("Task-01", "Verify reachability 10.44.0.2 <-> 10.44.0.10 and curl http://10.44.0.10:8080/poap_script.py."),
            ("Task-02", "Document the exact dnsmasq dhcp-option=66 and dhcp-option=67 lines required for POAP."),
            ("Task-03", "Inspect how 'write erase' + reload triggers POAP when no startup-config exists."),
        ],
        "verify": ["show startup-config", "curl -s http://10.44.0.10:8080/poap_script.py"],
        "quiz": [
            ("When does a Cisco Nexus switch enter POAP mode?", "When booting without a startup configuration (e.g., factory new or write erase)"),
            ("Which DHCP options tell the switch the server and POAP script name?", "Option 66 (server) and Option 67 (bootfile name)"),
            ("What prevents a corrupted or tampered POAP script from running?", "MD5/SHA256 checksum validation"),
            ("Which protocols can host the POAP script and config?", "TFTP, HTTP, HTTPS, SCP, or SFTP"),
            ("What is the final step after POAP copies the downloaded config?", "copy running-config startup-config (or scheduled config) and reload"),
        ],
    },
    {
        "domain_dir": "4-Domain_4_Automation_and_AI",
        "name": "Lab_005_AI_Fabric_RoCEv2_PFC_ECN_Lossless_Ethernet",
        "badge": "AI / ROCEV2 / PFC / ECN",
        "title": "AI Fabric: RoCEv2, PFC, ECN & Lossless Ethernet",
        "subtitle": "DCCOR 350-601 v1.2 | Topic 4.3 | Soft-RoCE (RDMA) + NX-OS DCQCN QoS",
        "bp_refs": "4.3",
        "ocg_ref": "Ch 22 / v1.2 Exam Update (AI Enabling Technologies)",
        "ram_gb": 15,
        "nodes": [
            {"id": "1", "name": "AI-Leaf1", "kind": "nxos", "x": 420, "y": 230, "cfg": nx("AI-Leaf1", """
interface Ethernet1/1
  description TO-GPU-1-RXE
  no switchport
  mtu 9216
  ip address 10.45.1.1/24
  priority-flow-control mode on
  no shutdown
!
interface Ethernet1/2
  description TO-AI-LEAF2-ISL
  no switchport
  mtu 9216
  ip address 10.45.12.1/30
  priority-flow-control mode on
  no shutdown
""")},
            {"id": "2", "name": "AI-Leaf2", "kind": "nxos", "x": 920, "y": 230, "cfg": nx("AI-Leaf2", """
interface Ethernet1/1
  description TO-GPU-2-RXE
  no switchport
  mtu 9216
  ip address 10.45.2.1/24
  priority-flow-control mode on
  no shutdown
!
interface Ethernet1/2
  description TO-AI-LEAF1-ISL
  no switchport
  mtu 9216
  ip address 10.45.12.2/30
  priority-flow-control mode on
  no shutdown
""")},
            {"id": "3", "name": "GPU-Node-1", "kind": "rxe", "x": 420, "y": 460, "cfg": lin_sh("GPU-Node-1", [
                "ip link set eth0 mtu 9000 up",
                "ip addr add 10.45.1.10/24 dev eth0",
                "ip route replace default via 10.45.1.1",
            ])},
            {"id": "4", "name": "GPU-Node-2", "kind": "rxe", "x": 920, "y": 460, "cfg": lin_sh("GPU-Node-2", [
                "ip link set eth0 mtu 9000 up",
                "ip addr add 10.45.2.10/24 dev eth0",
                "ip route replace default via 10.45.2.1",
            ])},
        ],
        "links": [
            {"id": "1", "a": ("1", "2", "Eth1/2"), "b": ("2", "2", "Eth1/2"), "detail": "10.45.12.0/30 | MTU 9216 PFC"},
            {"id": "2", "a": ("1", "1", "Eth1/1"), "b": ("3", "0", "eth0"), "detail": "10.45.1.0/24 | Soft-RoCE GPU-1", "style": "dotted"},
            {"id": "3", "a": ("2", "1", "Eth1/1"), "b": ("4", "0", "eth0"), "detail": "10.45.2.0/24 | Soft-RoCE GPU-2", "style": "dotted"},
        ],
        "objectives": [
            "1. Verify priority-flow-control (PFC) mode on and MTU 9216 across AI fabric links.",
            "2. Configure DSCP 26 (AF31) / CoS 3 lossless queue + WRED ECN marking policy.",
            "3. Verify Soft-RoCE (RDMA) readiness on linux-rxe-trixie GPU nodes.",
            "4. Explain RoCEv2, PFC, ECN, CNP, and DCQCN role preventing packet drops in AI training.",
        ],
        "tasks": [
            ("Task-01", "Verify 'show interface priority-flow-control' and MTU 9216 on AI-Leaf1 & AI-Leaf2."),
            ("Task-02", "Add static routes on AI-Leaf1/2 so GPU-Node-1 (10.45.1.10) pings GPU-Node-2 (10.45.2.10) with DF MTU 9000."),
            ("Task-03", "Build NX-OS network-qos/queuing policy-map with pause no-drop & random-detect ecn thresholds."),
        ],
        "verify": ["show interface priority-flow-control", "show policy-map system type network-qos", "rdma link show"],
        "quiz": [
            ("What does RoCEv2 encapsulate RDMA frames inside?", "UDP/IP (default UDP destination port 4791)"),
            ("What two mechanisms combine to form DCQCN?", "PFC (lossless pause per CoS) + ECN/CNP (proactive rate backoff)"),
            ("Which DSCP value is commonly mapped to lossless RoCEv2 traffic?", "DSCP 26 (AF31 / CoS 3)"),
            ("Why is packet loss catastrophic for AI GPU collective training (AllReduce)?", "RDMA Go-Back-N retransmission stalls all GPUs waiting on a barrier sync"),
            ("What packet notifies a RoCEv2 sender to slow down after ECN marking?", "CNP (Congestion Notification Packet)"),
        ],
    },

    # =========================================================================
    # PHASE 5 — 5-Domain_5_Security (15% — 3 Live Labs; ACI 5.1.b Excluded)
    # =========================================================================
    {
        "domain_dir": "5-Domain_5_Security",
        "name": "Lab_001_NXOS_AAA_TACACS_RADIUS_and_RBAC",
        "badge": "AAA / TACACS+ / RBAC",
        "title": "NX-OS AAA, TACACS+/RADIUS & Custom RBAC",
        "subtitle": "DCCOR 350-601 v1.2 | Topic 5.1.a | Roles, Rules & Centralized Auth",
        "bp_refs": "5.1.a",
        "ocg_ref": "Ch 18 (Network Security)",
        "ram_gb": 15,
        "nodes": [
            {"id": "1", "name": "N9K-Sec1", "kind": "nxos", "x": 420, "y": 230, "cfg": nx("N9K-Sec1", """
feature tacacs+
!
role name OPS-READONLY
  rule 1 permit command show *
  rule 2 deny command conf *
!
username netops role OPS-READONLY
!
tacacs-server host 10.51.0.10 key 0 PnetTacacs123
aaa group server tacacs+ ISE-TACACS
  server 10.51.0.10
  use-vrf management
!
interface mgmt0
  vrf member management
  ip address 10.51.0.11/24
  no shutdown
""")},
            {"id": "2", "name": "N9K-Sec2", "kind": "nxos", "x": 920, "y": 230, "cfg": nx("N9K-Sec2", """
role name OPS-READONLY
  rule 1 permit command show *
!
interface mgmt0
  vrf member management
  ip address 10.51.0.12/24
  no shutdown
""")},
            {"id": "3", "name": "AAA-Server", "kind": "ubuntu_srv", "x": 670, "y": 460, "cfg": lin_sh("AAA-Server", [
                "ip link set eth0 up",
                "ip addr add 10.51.0.10/24 dev eth0",
            ])},
        ],
        "links": [
            {"id": "1", "a": ("1", "0", "mgmt0"), "b": ("3", "0", "eth0"), "detail": "10.51.0.0/24 (.11 <-> .10) | TACACS+ 49", "style": "dotted"},
            {"id": "2", "a": ("2", "0", "mgmt0"), "b": ("3", "0", "eth0"), "detail": "10.51.0.0/24 (.12 <-> .10) | RADIUS/TACACS+", "style": "dotted"},
        ],
        "objectives": [
            "1. Inspect custom NX-OS RBAC role OPS-READONLY permitting only show commands.",
            "2. Verify TACACS+ server group ISE-TACACS and VRF management reachability.",
            "3. Compare TACACS+ (TCP 49, full payload encrypted, separates AAA) vs RADIUS (UDP 1812/1813).",
            "4. Add local fallback so lockout cannot occur when AAA server is unreachable.",
        ],
        "tasks": [
            ("Task-01", "Verify 'show role name OPS-READONLY' and 'show tacacs-server' on N9K-Sec1."),
            ("Task-02", "Configure aaa authentication login default group ISE-TACACS local."),
            ("Task-03", "Add a second role VLAN-ADMIN permitting only vlan/interface-vlan commands."),
        ],
        "verify": ["show role name OPS-READONLY", "show aaa groups", "show tacacs-server", "show user-account"],
        "quiz": [
            ("Which TCP port does TACACS+ use?", "TCP 49"),
            ("How do TACACS+ and RADIUS differ on encryption?", "TACACS+ encrypts the entire packet payload; RADIUS encrypts only the password"),
            ("What prevents admin lockout if the TACACS+ server goes down?", "Appending 'local' fallback to aaa authentication login"),
            ("Which NX-OS built-in role has full read-write privileges?", "network-admin"),
            ("Which command defines custom command permissions on NX-OS?", "role name <name> followed by rule <num> permit/deny"),
        ],
    },
    {
        "domain_dir": "5-Domain_5_Security",
        "name": "Lab_002_NXOS_First_Hop_Security_DHCP_Snoop_DAI_IPSG_CoPP",
        "badge": "FHS / DAI / IPSG / COPP",
        "title": "NX-OS First-Hop Security & CoPP Hardening",
        "subtitle": "DCCOR 350-601 v1.2 | Topic 5.1.c | DHCP Snooping, DAI, IPSG & CoPP",
        "bp_refs": "5.1.c",
        "ocg_ref": "Ch 18 (Network Security)",
        "ram_gb": 14,
        "nodes": [
            {"id": "1", "name": "N9K-FHS1", "kind": "nxos", "x": 420, "y": 230, "cfg": nx("N9K-FHS1", """
feature dhcp
ip dhcp snooping
ip dhcp snooping vlan 10
ip arp inspection vlan 10
!
vlan 10
  name CLIENT-SECURE
!
interface Ethernet1/1
  description TRUSTED-UPLINK
  switchport
  switchport mode trunk
  ip dhcp snooping trust
  ip arp inspection trust
  no shutdown
!
interface Ethernet1/2
  description UNTRUSTED-HOST
  switchport
  switchport access vlan 10
  ip verify source dhcp-snooping-vlan
  no shutdown
""")},
            {"id": "2", "name": "N9K-GW", "kind": "nxos", "x": 920, "y": 230, "cfg": nx("N9K-GW", """
feature interface-vlan
vlan 10
  name CLIENT-SECURE
!
interface Ethernet1/1
  switchport
  switchport mode trunk
  no shutdown
!
interface Vlan10
  ip address 172.52.10.1/24
  no shutdown
""")},
            {"id": "3", "name": "Client-OK", "kind": "alpine", "x": 380, "y": 460, "cfg": lin_sh("Client-OK", [
                "ip link set eth0 up",
                "ip addr add 172.52.10.20/24 dev eth0",
            ])},
            {"id": "4", "name": "Rogue-Test", "kind": "alpine", "x": 920, "y": 460, "cfg": lin_sh("Rogue-Test", [
                "ip link set eth0 up",
                "ip addr add 172.52.10.99/24 dev eth0",
            ])},
        ],
        "links": [
            {"id": "1", "a": ("1", "1", "Eth1/1"), "b": ("2", "1", "Eth1/1"), "detail": "VLAN 10 Trunk | Trusted"},
            {"id": "2", "a": ("1", "2", "Eth1/2"), "b": ("3", "0", "eth0"), "detail": "VLAN 10 | Untrusted (DAI/IPSG)", "style": "dotted"},
            {"id": "3", "a": ("2", "2", "Eth1/2"), "b": ("4", "0", "eth0"), "detail": "VLAN 10 | Rogue Test", "style": "dotted"},
        ],
        "objectives": [
            "1. Verify DHCP Snooping trust on Eth1/1 and untrusted enforcement on Eth1/2.",
            "2. Confirm Dynamic ARP Inspection (DAI) & IP Source Guard (IPSG) block spoofed traffic.",
            "3. Inspect NX-OS default Control Plane Policing (CoPP) class-maps and drop counters.",
            "4. Understand order of dependency: DHCP Snooping -> DAI & IPSG.",
        ],
        "tasks": [
            ("Task-01", "Run 'show ip dhcp snooping', 'show ip arp inspection vlan 10', and 'show policy-map interface control-plane'."),
            ("Task-02", "Verify static binding entry allows Client-OK (172.52.10.20) while spoofed IP drops."),
            ("Task-03", "Inspect CoPP classes for BGP, OSPF, ICMP, and unauthorized punt traffic."),
        ],
        "verify": ["show ip dhcp snooping", "show ip arp inspection vlan 10", "show ip verify source", "show policy-map interface control-plane"],
        "quiz": [
            ("Which feature builds the binding table relied on by DAI and IPSG?", "DHCP Snooping"),
            ("What does Dynamic ARP Inspection prevent?", "ARP spoofing / Man-in-the-Middle attacks"),
            ("What does Control Plane Policing (CoPP) protect?", "The switch CPU / control plane from DoS floods"),
            ("Should uplinks toward the DHCP server be trusted or untrusted?", "Trusted (ip dhcp snooping trust)"),
            ("What does IPSG verify on ingress untrusted packets?", "Source IP (and optionally MAC) against the DHCP snooping binding table"),
        ],
    },
    {
        "domain_dir": "5-Domain_5_Security",
        "name": "Lab_003_NXOS_Keychain_MACsec_and_Compute_Storage_Sec",
        "badge": "KEYCHAIN / MACSEC / SEC-SIM",
        "title": "NX-OS Keychain Auth + MACsec/Compute/Storage Sec Sim",
        "subtitle": "DCCOR 350-601 v1.2 | Topics 5.1.d–e, 5.2.a, 5.3.a–c | Live + Mock (ACI 5.1.b Excluded)",
        "bp_refs": "5.1.d, 5.1.e, 5.2.a, 5.3.a-c",
        "ocg_ref": "Ch 18–20 (Keychain, MACsec, Compute & Storage Sec)",
        "ram_gb": 14,
        "nodes": [
            {"id": "1", "name": "N9K-Auth1", "kind": "nxos", "x": 420, "y": 230, "cfg": nx("N9K-Auth1", """
feature ospf
feature bgp
!
key chain OSPF-KEYS
  key 1
    key-string 0 DccorKey1!
    cryptographic-algorithm hmac-sha-256
!
interface loopback0
  ip address 10.255.53.1/32
  ip router ospf SEC area 0.0.0.0
  no shutdown
!
interface Ethernet1/1
  no switchport
  ip address 10.0.53.1/30
  ip router ospf SEC area 0.0.0.0
  ip ospf network point-to-point
  ip ospf authentication keychain OSPF-KEYS
  no shutdown
!
router ospf SEC
  router-id 10.255.53.1
""")},
            {"id": "2", "name": "N9K-Auth2", "kind": "nxos", "x": 920, "y": 230, "cfg": nx("N9K-Auth2", """
feature ospf
feature bgp
!
key chain OSPF-KEYS
  key 1
    key-string 0 DccorKey1!
    cryptographic-algorithm hmac-sha-256
!
interface loopback0
  ip address 10.255.53.2/32
  ip router ospf SEC area 0.0.0.0
  no shutdown
!
interface Ethernet1/1
  no switchport
  ip address 10.0.53.2/30
  ip router ospf SEC area 0.0.0.0
  ip ospf network point-to-point
  ip ospf authentication keychain OSPF-KEYS
  no shutdown
!
router ospf SEC
  router-id 10.255.53.2
""")},
            {"id": "3", "name": "Sec-Sim", "kind": "ubuntu_netops", "x": 670, "y": 460, "cfg": mock_sim_sh(
                "Sec-Sim", "dccor_sec_sim", 8501,
                "MACsec / Compute AAA / Storage Fabric-Binding Simulator (ACI Excluded)",
                "=== DCCOR Security Simulator: MACsec (5.1.e), Compute AAA (5.2.a), Storage Sec (5.3.a-c) ===",
                {
                    "show macsec policy": "macsec policy DC-MACSEC: cipher-suite GCM-AES-256 | window-size 148809600 | security-policy must-secure | MKA key-chain",
                    "show ucs security": "UCS AAA/RBAC (5.2.a): Auth Domains (LDAP/TACACS+/RADIUS) + Locales (Org scope) + Roles (read-only, admin, network, storage)",
                    "show san security": "MDS Storage Sec (5.3): AAA/RBAC + FC Port-Security (binds PWWN to fc1/x) + Fabric Binding (locks Domain ID <-> Switch WWN)",
                },
                {
                    "/api/v1/macsec": {"protocol": "IEEE 802.1AE + MKA (802.1X)", "cipher": "GCM-AES-256", "policy": "must-secure vs should-secure"},
                    "/api/v1/compute_sec": {"topic": "5.2.a", "controls": ["Auth Domains", "LDAP/RADIUS/TACACS+", "Locales", "Roles"]},
                    "/api/v1/storage_sec": {"topic": "5.3.a-c", "controls": ["SAN AAA/RBAC", "FC Port-Security (PWWN)", "Fabric Binding (sWWN <-> Domain ID)"]},
                },
            )},
        ],
        "links": [
            {"id": "1", "a": ("1", "1", "Eth1/1"), "b": ("2", "1", "Eth1/1"), "detail": "10.0.53.0/30 | OSPF SHA-256 Keychain"},
        ],
        "objectives": [
            "1. Verify OSPFv2 adjacency authenticated with HMAC-SHA-256 key chain OSPF-KEYS.",
            "2. Perform hitless key rotation by adding key 2 with overlapping accept/send lifetimes.",
            "3. Inspect MACsec (802.1AE / MKA / GCM-AES-256) configuration via Sec-Sim.",
            "4. Review Compute AAA/RBAC (5.2.a) & Storage Port-Security / Fabric Binding (5.3.a–c).",
        ],
        "tasks": [
            ("Task-01", "Verify 'show ip ospf neighbors' FULL and 'show key chain OSPF-KEYS' on N9K-Auth1/2."),
            ("Task-02", "Add key 2 with overlapping send/accept lifetime for zero-downtime key rotation."),
            ("Task-03", "Run python3 /opt/dccor-sim/dccor_sec_sim.py and inspect MACsec, UCS, and SAN security."),
        ],
        "verify": ["show ip ospf neighbors", "show key chain OSPF-KEYS", "curl -s http://127.0.0.1:8501/api/v1/storage_sec"],
        "quiz": [
            ("Which standard defines Layer 2 hop-by-hop link encryption?", "MACsec (IEEE 802.1AE) with MKA key agreement"),
            ("What does FC Fabric Binding prevent?", "Unauthorized switches joining the SAN fabric (locks Domain ID to switch WWN)"),
            ("What does FC Port Security lock down?", "Allowed host/target PWWNs on specific switch FC interfaces"),
            ("Which cipher suite is recommended for NX-OS MACsec?", "GCM-AES-256"),
            ("Why use key chains with accept/send lifetimes instead of a static password?", "Hitless cryptographic key rotation without dropping adjacencies"),
        ],
    },
]
