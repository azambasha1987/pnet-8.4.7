#!/usr/bin/env python3
"""
eve-pnet C9800-CL 17.18.03 + cVAP 26.2.1 bootstrap helper.

Applies the verified end-to-end wireless lab configuration over console telnet:
  1. Generates a shared local test CA (EP-CA) with OpenSSL on the host.
  2. Configures C9800-CL with:
       - Management VLAN (default 100, 10.10.100.254/24) + AP DHCP pool w/ option 43
       - Separate client VLAN (default 200, 10.10.200.254/24) + client DHCP pool
         (isolates client traffic; note C9800-CL logs %SWPORT-4-MAC_CONFLICT and
         drops ARP replies targeting its own client-VLAN SVI when FlexConnect
         local-switching frames arrive on Gi1, so L3 client traffic should target
         an upstream router/peer on the client VLAN, not the WLC SVI itself)
       - `ip dhcp ping packets 0` for immediate 4-way DORA
       - FlexConnect site tag + flex profile + policy profile with
         `no central switching`, `no central authentication`, `no central dhcp`
         (required by cVAP 26.2.1: Local mode returns AssocResp status=12, and
         FlexConnect central switching drops client data frames)
       - Enrolls WLC-TEST CSR under EP-CA and binds `wireless management trustpoint EP-CA`
  3. Installs EP-CA-signed certs/keys into /manual_certs/AP_cert.pem,
     /manual_certs/AP_priv_key.pem, and /tmp/certs/cisco-root-cert.cert on each cVAP,
     then restarts capwapd.
  4. Waits for all cVAP nodes to register and assigns them to FLEX-SITE.

Verified topology notes:
  - cVAP 26.2.1 maps virtio NIC id="0" to unused ens2 and id="1" to wired0; connect
    the AP uplink on <interface id="1" name="wired0" .../> (not id="0").
  - cwificlient-1.0 (Ubuntu) ships nmcli, networkctl, wpa_cli, and dhcpcd (no dhclient
    or udhcpc); prefer `nmcli dev wifi connect <SSID> ifname wlan0` (user cisco/cisco).
"""

import argparse
import base64
import os
import re
import shutil
import socket
import subprocess
import time


def _sh(cmd):
    r = subprocess.run(cmd, shell=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    if r.returncode != 0:
        raise RuntimeError(f"command failed ({r.returncode}): {cmd}\n{r.stdout}")
    return r.stdout


class _Telnet:
    def __init__(self, port, host="127.0.0.1"):
        self.s = socket.create_connection((host, port), 5)
        self.s.settimeout(0.3)

    def drain(self, wait=0.5):
        end = time.time() + wait
        out = b""
        while time.time() < end:
            try:
                c = self.s.recv(16384)
                if not c:
                    break
                out += c
                if b"--More--" in out[-100:]:
                    self.s.sendall(b" ")
                    end = max(end, time.time() + 0.5)
            except socket.timeout:
                pass
        return out.decode(errors="ignore")

    def ios(self, line, wait=0.5):
        self.s.sendall((line + "\r").encode())
        return self.drain(wait)

    def send_lines_cr(self, text, delay=0.025):
        for ln in text.splitlines():
            self.s.sendall((ln.strip() + "\r").encode())
            time.sleep(delay)

    def ap(self, line, timeout=2.5):
        self.s.sendall((line + "\r").encode())
        end = time.time() + timeout
        buf = b""
        while time.time() < end:
            try:
                c = self.s.recv(16384)
                if not c:
                    break
                buf += c
                if b"~ #" in buf[-30:]:
                    return buf.decode(errors="ignore")
            except socket.timeout:
                pass
        return buf.decode(errors="ignore")

    def close(self):
        try:
            self.s.close()
        except Exception:
            pass


def _push_ap_file(ap, local_path, remote_path, mode):
    b64 = base64.b64encode(open(local_path, "rb").read()).decode()
    ap.ap(f"rm -f {remote_path}.b64", 1.5)
    for i in range(0, len(b64), 64):
        ap.ap(f"echo '{b64[i:i+64]}' >> {remote_path}.b64", 1.2)
    ap.ap(f"base64 -d {remote_path}.b64 > {remote_path} && rm -f {remote_path}.b64 && chmod {mode} {remote_path}", 2.5)


def _gen_ca_and_ap_certs(workdir, ap_count, mgmt_ip):
    shutil.rmtree(workdir, ignore_errors=True)
    os.makedirs(workdir, exist_ok=True)
    open(f"{workdir}/ca.ext", "w").write(
        "[v3_ca]\nbasicConstraints=critical,CA:TRUE\nkeyUsage=critical,keyCertSign,cRLSign\n"
        "subjectKeyIdentifier=hash\nauthorityKeyIdentifier=keyid:always,issuer\n"
    )
    open(f"{workdir}/leaf.ext", "w").write(
        "[v3_leaf]\nbasicConstraints=CA:FALSE\nkeyUsage=critical,digitalSignature,keyEncipherment\n"
        "extendedKeyUsage=clientAuth,serverAuth\nsubjectKeyIdentifier=hash\nauthorityKeyIdentifier=keyid,issuer\n"
    )
    open(f"{workdir}/wlc.ext", "w").write(
        "[v3_leaf]\nbasicConstraints=CA:FALSE\nkeyUsage=critical,digitalSignature,keyEncipherment\n"
        "extendedKeyUsage=serverAuth,clientAuth\nsubjectKeyIdentifier=hash\nauthorityKeyIdentifier=keyid,issuer\n"
        f"subjectAltName=DNS:WLC-TEST,IP:{mgmt_ip}\n"
    )
    _sh(f"openssl genrsa -out {workdir}/ep-ca.key 2048")
    _sh(f"openssl req -new -sha256 -key {workdir}/ep-ca.key -out {workdir}/ep-ca.csr -subj '/CN=PNetLab-EP-CA/O=PNetLab'")
    _sh(
        f"openssl x509 -req -sha256 -in {workdir}/ep-ca.csr -signkey {workdir}/ep-ca.key "
        f"-out {workdir}/ep-ca.crt -days 365 -extfile {workdir}/ca.ext -extensions v3_ca"
    )
    for idx in range(ap_count):
        nm = f"ap{idx+1}"
        _sh(f"openssl genrsa -out {workdir}/{nm}.key 2048")
        _sh(f"openssl req -new -sha256 -key {workdir}/{nm}.key -out {workdir}/{nm}.csr -subj '/CN=CML-AP-{idx+1}'")
        _sh(
            f"openssl x509 -req -sha256 -in {workdir}/{nm}.csr -CA {workdir}/ep-ca.crt -CAkey {workdir}/ep-ca.key "
            f"-CAcreateserial -out {workdir}/{nm}.crt -days 365 -extfile {workdir}/leaf.ext -extensions v3_leaf"
        )


_ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)")
_IOS_PROMPT_RE = re.compile(r"(?:^|[\r\n])[\w.\-]+(?:\([\w\-]+\))?([>#])\s*$")


def _clean_ios(text):
    return _ANSI_RE.sub("", text or "")


def _wait_wlc_prompt(wlc_port, secret, timeout=300):
    deadline = time.time() + timeout
    while time.time() < deadline:
        w = _Telnet(wlc_port)
        out = _clean_ios(w.ios("", 1.2))
        low = out.lower()
        wizard = any(k in low for k in (
            "initial configuration", "yes/no", "terminate autoinstall",
            "enter enable secret", "enter your selection", "press return",
            "passwords do not match",
        )) or bool(re.search(r"(?:enter|repeat|confirm)\s+password\s*:", low))
        if wizard:
            cur = out
            for _ in range(45):
                clow = cur.lower()
                tail_ln = ([ln.strip() for ln in cur.splitlines() if ln.strip()] or [""])[-1].lower()
                if "initial configuration" in clow or "yes/no" in clow:
                    cur = _clean_ios(w.ios("no", 2.0))
                elif "terminate autoinstall" in clow:
                    cur = _clean_ios(w.ios("yes", 2.0))
                elif re.search(r"(?:enter\s+enable\s+secret|enter\s+password\s*:)", tail_ln):
                    cur = _clean_ios(w.ios(secret, 1.5))
                elif re.search(r"(?:confirm\s+enable\s+secret|(?:repeat|confirm)\s+password\s*:)", tail_ln):
                    cur = _clean_ios(w.ios(secret, 2.0))
                elif "enter your selection" in clow:
                    cur = _clean_ios(w.ios("2", 3.0))
                elif "press return" in clow:
                    cur = _clean_ios(w.ios("", 1.5))
                elif "password" not in tail_ln and _IOS_PROMPT_RE.search(cur):
                    w.close()
                    return
                else:
                    nxt = _clean_ios(w.drain(2.0))
                    if not nxt:
                        nxt = _clean_ios(w.ios("", 1.5))
                    cur = nxt
            w.close()
            time.sleep(2)
            continue
        tail_ln = ([ln.strip() for ln in out.splitlines() if ln.strip()] or [""])[-1].lower()
        if "password" not in tail_ln and _IOS_PROMPT_RE.search(out):
            w.close()
            return
        w.close()
        time.sleep(10)
    raise RuntimeError("C9800-CL did not reach IOS prompt before timeout")


def _configure_wlc(args, workdir):
    mgmt_ip = args.mgmt_ip
    mgmt_net = ".".join(mgmt_ip.split(".")[:3]) + ".0"
    cli_ip = args.client_ip
    cli_net = ".".join(cli_ip.split(".")[:3]) + ".0"
    cli_gw = args.client_gw_ip or (args.upstream_gw_ip if args.upstream_gateway else cli_ip)
    w = _Telnet(args.wlc_port)
    cur = _clean_ios(w.ios("", 0.8))
    for _ in range(10):
        tail_ln = ([ln.strip() for ln in cur.splitlines() if ln.strip()] or [""])[-1].lower()
        m = _IOS_PROMPT_RE.search(cur)
        if m and m.group(1) == "#":
            break
        if m and m.group(1) == ">":
            cur = _clean_ios(w.ios("enable", 0.8))
            if "password" in cur.lower():
                cur = _clean_ios(w.ios(args.secret, 1.0))
            continue
        if re.search(r"enter\s+password\s*:|repeat\s+password\s*:|confirm\s+enable\s+secret", tail_ln):
            cur = _clean_ios(w.ios(args.secret, 1.5))
            continue
        cur = _clean_ios(w.ios("", 1.0))
    else:
        raise RuntimeError(f"C9800-CL not at privileged prompt before config:\n{cur[-400:]}")

    cmds = [
        "conf t",
        f"hostname {args.hostname}",
        "no ip domain lookup",
        f"username admin privilege 15 secret {args.secret}",
        "ip dhcp ping packets 0",
        f"vlan {args.mgmt_vlan}",
        "name MGMT-AP",
        "exit",
        f"vlan {args.client_vlan}",
        "name WIRELESS-CLIENTS",
        "exit",
        f"interface {args.uplink}",
        "switchport mode trunk",
        f"switchport trunk native vlan {args.mgmt_vlan}",
        f"switchport trunk allowed vlan {args.mgmt_vlan},{args.client_vlan}",
        "no shutdown",
        "exit",
        f"interface Vlan{args.mgmt_vlan}",
        f"ip address {mgmt_ip} 255.255.255.0",
        "no shutdown",
        "exit",
        f"interface Vlan{args.client_vlan}",
        f"ip address {cli_ip} 255.255.255.0",
        "no shutdown",
        "exit",
        "ip dhcp pool AP-POOL",
        f"network {mgmt_net} 255.255.255.0",
        f"default-router {mgmt_ip}",
        f"option 43 ip {mgmt_ip}",
        "exit",
        "ip dhcp pool CLIENT-POOL",
        f"network {cli_net} 255.255.255.0",
        f"default-router {cli_gw}",
        "exit",
        f"wireless management interface Vlan{args.mgmt_vlan}",
        f"wireless country {args.country}",
        f"wlan {args.ssid} 1 {args.ssid}",
        "no security wpa",
        "no security wpa wpa2",
        "no security wpa wpa2 ciphers aes",
        "no security wpa akm dot1x",
        "no shutdown",
        "exit",
        "wireless profile flex default-flex-profile",
        f"native-vlan-id {args.mgmt_vlan}",
        "vlan-name WIRELESS-CLIENTS",
        f"vlan-id {args.client_vlan}",
        "exit",
        "exit",
        "wireless tag site FLEX-SITE",
        "no local-site",
        "flex-profile default-flex-profile",
        "exit",
        "wireless profile policy default-policy-profile",
        "shutdown",
        f"vlan {args.client_vlan}",
        "no central switching",
        "no central authentication",
        "no central dhcp",
        "no shutdown",
        "exit",
        "wireless tag policy default-policy-tag",
        f"wlan {args.ssid} policy default-policy-profile",
        "exit",
        "crypto pki trustpoint EP-CA",
        "enrollment terminal",
        f"subject-name cn={args.hostname},o=PNetLab",
        "revocation-check none",
        "hash sha256",
        "rsakeypair EP-CA 2048",
        "exit",
    ]
    for c in cmds:
        w.ios(c, 5.0 if "rsakeypair" in c else 0.4)

    ca_pem = open(f"{workdir}/ep-ca.crt").read()
    r_a = w.ios("crypto pki authenticate EP-CA", 1.0)
    if "quit" in r_a.lower():
        w.send_lines_cr(ca_pem)
        r_a2 = w.ios("quit", 1.5)
        if "accept" in r_a2.lower():
            w.ios("yes", 1.5)

    buf_e = w.ios("crypto pki enroll EP-CA", 2.0)
    ans = set()
    for _ in range(20):
        if "---End - This line not part" in buf_e or "-----END CERTIFICATE REQUEST-----" in buf_e:
            break
        low = buf_e.lower()
        if "serial" not in ans and "serial number in the subject name" in low:
            ans.add("serial")
            buf_e += w.ios("no", 1.2)
        elif "ip" not in ans and "ip address in the subject name" in low:
            ans.add("ip")
            buf_e += w.ios("no", 1.2)
        elif "display" not in ans and "display certificate request" in low:
            ans.add("display")
            buf_e += w.ios("yes", 2.5)
        else:
            buf_e += w.drain(0.8)

    m = re.search(r"Certificate Request follows:(.*?)---End - This line", buf_e, re.S)
    if not m:
        raise RuntimeError(f"failed to extract CSR from C9800-CL:\n{buf_e[-1200:]}")
    b64_re = re.compile(r"^[A-Za-z0-9+/=]{1,80}$")
    csr_lines = [ln.strip() for ln in re.sub(r"\r\n?", "\n", m.group(1)).splitlines() if b64_re.match(ln.strip())]
    open(f"{workdir}/wlc.csr", "w").write(
        "-----BEGIN CERTIFICATE REQUEST-----\n" + "\n".join(csr_lines) + "\n-----END CERTIFICATE REQUEST-----\n"
    )
    w.ios("no", 0.5)
    _sh(
        f"openssl x509 -req -sha256 -in {workdir}/wlc.csr -CA {workdir}/ep-ca.crt -CAkey {workdir}/ep-ca.key "
        f"-CAcreateserial -out {workdir}/wlc.crt -days 365 -extfile {workdir}/wlc.ext -extensions v3_leaf"
    )
    r_i = w.ios("crypto pki import EP-CA certificate", 1.2)
    if "quit" in r_i.lower():
        w.send_lines_cr(open(f"{workdir}/wlc.crt").read())
        w.ios("quit", 2.0)
    w.ios("wireless management trustpoint EP-CA", 2.0)
    w.ios("end", 0.5)
    w.close()


def _install_ap_certs(ap_ports, workdir):
    for idx, port in enumerate(ap_ports):
        nm = f"ap{idx+1}"
        ap = _Telnet(port)
        ap.ap("", 1.5)
        _push_ap_file(ap, f"{workdir}/{nm}.crt", "/manual_certs/AP_cert.pem", "644")
        _push_ap_file(ap, f"{workdir}/{nm}.key", "/manual_certs/AP_priv_key.pem", "600")
        _push_ap_file(ap, f"{workdir}/ep-ca.crt", "/tmp/certs/cisco-root-cert.cert", "644")
        ap.ap("cp /tmp/certs/cisco-root-cert.cert /etc/ssl/cisco-root-cert.cert && systemctl restart capwapd", 3.5)
        ap.close()


def _assign_flex_and_wait(wlc_port, expected_aps, timeout=180):
    deadline = time.time() + timeout
    assigned = set()
    while time.time() < deadline:
        w = _Telnet(wlc_port)
        w.ios("", 0.3)
        ap_s = w.ios("show ap summary", 1.5)
        if ap_s.count("Registered") >= expected_aps and len(assigned) < expected_aps:
            macs = re.findall(r"\b([0-9a-f]{4}\.[0-9a-f]{4}\.[0-9a-f]{4})\s+[0-9a-f]{4}\.[0-9a-f]{4}\.[0-9a-f]{4}\b", ap_s, re.I)
            if macs:
                w.ios("conf t", 0.5)
                for mac in macs:
                    if mac not in assigned:
                        w.ios(f"ap {mac}", 0.5)
                        w.ios("site-tag FLEX-SITE", 0.8)
                        w.ios("exit", 0.4)
                        assigned.add(mac)
                w.ios("end", 0.5)
                w.close()
                time.sleep(15)
                continue
        if len(assigned) >= expected_aps and ap_s.count("Registered") >= expected_aps:
            w.close()
            return ap_s
        w.close()
        time.sleep(8)
    raise RuntimeError("Timed out waiting for all cVAP nodes to register in FLEX-SITE")


def _configure_upstream_gateway(args):
    """Optionally attach a non-WLC VLAN peer/gateway (avoids C9800-CL self-SVI MAC_CONFLICT)."""
    gw_ip = args.upstream_gw_ip
    if args.upstream_gw_bridge:
        br = args.upstream_gw_bridge
        ns = args.upstream_gw_ns
        _sh(f"ip netns del {ns} 2>/dev/null || true")
        _sh(f"ip link del {ns}_h 2>/dev/null || true")
        _sh(f"ip netns add {ns}")
        _sh(f"ip link add {ns}_h type veth peer name {ns}_g")
        _sh(f"ip link set {ns}_g netns {ns}")
        _sh(f"ip link set {ns}_h master {br} up")
        _sh(f"ip netns exec {ns} ip link set lo up")
        _sh(f"ip netns exec {ns} ip link set {ns}_g up")
        _sh(f"ip netns exec {ns} ip link add link {ns}_g name vlan{args.client_vlan} type vlan id {args.client_vlan}")
        _sh(f"ip netns exec {ns} ip addr add {gw_ip}/24 dev vlan{args.client_vlan}")
        _sh(f"ip netns exec {ns} ip link set vlan{args.client_vlan} up")
        print(f"[+] Upstream VLAN {args.client_vlan} gateway netns '{ns}' ready at {gw_ip}/24 on {br}", flush=True)
    elif args.upstream_gw_port:
        gw = _Telnet(args.upstream_gw_port)
        gw.ap("", 1.2)
        gw.ap(f"ip link add link eth0 name eth0.{args.client_vlan} type vlan id {args.client_vlan} 2>/dev/null || true", 1.5)
        gw.ap(f"ip addr flush dev eth0.{args.client_vlan} 2>/dev/null || true", 1.2)
        gw.ap(f"ip addr add {gw_ip}/24 dev eth0.{args.client_vlan} && ip link set eth0.{args.client_vlan} up", 1.5)
        gw.close()
        print(f"[+] Upstream VLAN {args.client_vlan} companion gateway configured at {gw_ip}/24 on telnet:{args.upstream_gw_port}", flush=True)


def main():
    p = argparse.ArgumentParser(description="Bootstrap C9800-CL + cVAP 26.2.1 (EP-CA + FlexConnect + dedicated client VLAN)")
    p.add_argument("--wlc-port", type=int, required=True)
    p.add_argument("--ap-ports", required=True, help="Comma-separated cVAP telnet ports")
    p.add_argument("--hostname", default="WLC-TEST")
    p.add_argument("--secret", default="PnetTest1234")
    p.add_argument("--uplink", default="GigabitEthernet1")
    p.add_argument("--mgmt-vlan", type=int, default=100)
    p.add_argument("--mgmt-ip", default="10.10.100.254")
    p.add_argument("--client-vlan", type=int, default=200)
    p.add_argument("--client-ip", default="10.10.200.254")
    p.add_argument("--client-gw-ip", default="", help="Override DHCP default-router for client pool")
    p.add_argument("--upstream-gateway", action="store_true", help="Provision a non-WLC client-VLAN peer/gateway to avoid C9800-CL self-SVI MAC_CONFLICT")
    p.add_argument("--upstream-gw-ip", default="10.10.200.253", help="IPv4 address of optional non-WLC client-VLAN gateway")
    p.add_argument("--upstream-gw-bridge", default="", help="Host Linux bridge (e.g. vnet18_1) to attach netns gateway")
    p.add_argument("--upstream-gw-ns", default="ep-vlan-gw", help="Network namespace name when using --upstream-gw-bridge")
    p.add_argument("--upstream-gw-port", type=int, default=0, help="Telnet port of a companion Linux node to configure as client-VLAN gateway")
    p.add_argument("--ssid", default="PNET-TEST")
    p.add_argument("--country", default="US")
    p.add_argument("--workdir", default="/tmp/ep-c9800-ca")
    args = p.parse_args()

    ap_ports = [int(x.strip()) for x in args.ap_ports.split(",") if x.strip()]
    if not ap_ports:
        raise SystemExit("no --ap-ports provided")

    print(f"[1/5] Generating EP-CA and {ap_count if (ap_count := len(ap_ports)) else 0} AP cert(s) in {args.workdir}...", flush=True)
    _gen_ca_and_ap_certs(args.workdir, len(ap_ports), args.mgmt_ip)
    print(f"[2/5] Waiting for C9800-CL prompt on telnet:{args.wlc_port}...", flush=True)
    _wait_wlc_prompt(args.wlc_port, args.secret)
    print("[3/5] Configuring C9800-CL (VLANs, DHCP, FlexConnect, EP-CA trustpoint)...", flush=True)
    _configure_wlc(args, args.workdir)
    if args.upstream_gateway:
        _configure_upstream_gateway(args)
    print(f"[4/5] Installing EP-CA certs and restarting capwapd on {len(ap_ports)} cVAP(s)...", flush=True)
    _install_ap_certs(ap_ports, args.workdir)
    print("[5/5] Waiting for cVAP CAPWAP join and assigning FLEX-SITE...", flush=True)
    ap_summary = _assign_flex_and_wait(args.wlc_port, len(ap_ports))
    print(ap_summary, flush=True)
    gw_note = (
        f"Upstream non-WLC gateway ready at {args.upstream_gw_ip}/24 on VLAN {args.client_vlan}."
        if args.upstream_gateway and (args.upstream_gw_bridge or args.upstream_gw_port)
        else f"Note: point L3 client pings/gateways at a non-WLC peer on VLAN {args.client_vlan} (not the WLC's own Vlan{args.client_vlan} SVI)."
    )
    print(
        f"[OK] {len(ap_ports)} cVAP node(s) Registered in FLEX-SITE "
        f"(mgmt VLAN {args.mgmt_vlan}, client VLAN {args.client_vlan}, SSID {args.ssid}). "
        f"{gw_note}",
        flush=True,
    )


if __name__ == "__main__":
    main()
