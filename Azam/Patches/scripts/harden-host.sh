#!/usr/bin/env bash
# Opt-in host hardening for PNetLab 8.4.7 VMs (compatible with iptables-persistent; never installs ufw).
# Usage:
#   harden-host.sh --role master|satellite --lan-cidr 192.168.1.0/24 [--master-ip 192.168.1.23] [--allow-lan-password] [--install-backup] [--check]
set -euo pipefail

ROLE=""
LAN_CIDR="192.168.1.0/24"
MASTER_IP=""
ALLOW_LAN_PASSWORD=0
INSTALL_BACKUP=0
CHECK_ONLY=0
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

while [ $# -gt 0 ]; do
    case "$1" in
        --role) ROLE="$2"; shift 2 ;;
        --lan-cidr) LAN_CIDR="$2"; shift 2 ;;
        --master-ip) MASTER_IP="$2"; shift 2 ;;
        --allow-lan-password) ALLOW_LAN_PASSWORD=1; shift ;;
        --install-backup) INSTALL_BACKUP=1; shift ;;
        --check) CHECK_ONLY=1; shift ;;
        *) echo "Unknown arg: $1" >&2; exit 2 ;;
    esac
done

if [ "$ROLE" != "master" ] && [ "$ROLE" != "satellite" ]; then
    echo "Usage: $0 --role master|satellite --lan-cidr CIDR [--master-ip IP] [--allow-lan-password] [--install-backup] [--check]" >&2
    exit 2
fi

valid_ipv4() {
    local ip="$1"
    [[ "$ip" =~ ^([0-9]{1,3}\.){3}[0-9]{1,3}$ ]] || return 1
    local IFS='.' o
    for o in $ip; do
        [ "$o" -ge 0 ] && [ "$o" -le 255 ] || return 1
    done
    return 0
}
valid_cidr_v4() {
    local cidr="$1"
    [[ "$cidr" == */* ]] || return 1
    local ip="${cidr%/*}" prefix="${cidr#*/}"
    valid_ipv4 "$ip" || return 1
    [[ "$prefix" =~ ^[0-9]{1,2}$ ]] && [ "$prefix" -ge 0 ] && [ "$prefix" -le 32 ]
}

if [ "$CHECK_ONLY" -eq 1 ]; then
    OK=1
    systemctl is-active --quiet azam-firewall.service && echo "[OK] azam-firewall active" || { echo "[FAIL] azam-firewall inactive"; OK=0; }
    iptables -C INPUT -j AZAM-INPUT 2>/dev/null && echo "[OK] AZAM-INPUT hooked" || { echo "[FAIL] AZAM-INPUT missing in INPUT"; OK=0; }
    ip6tables -C INPUT -j AZAM-INPUT6 2>/dev/null && echo "[OK] AZAM-INPUT6 hooked" || { echo "[FAIL] AZAM-INPUT6 missing in INPUT"; OK=0; }
    [ -f /etc/ssh/sshd_config.d/01-azamlabs-hardening.conf ] && echo "[OK] sshd hardening present" || { echo "[FAIL] sshd hardening missing"; OK=0; }
    if command -v sshd >/dev/null 2>&1; then
        # Check effective non-LAN policy (always key-only even when --allow-lan-password is enabled)
        SSHD_EFF="$(sshd -T -C addr=203.0.113.10,user=root,host=pnetlab 2>/dev/null || true)"
        grep -qi '^passwordauthentication no$' <<< "$SSHD_EFF" && echo "[OK] sshd non-LAN PasswordAuthentication no" || { echo "[FAIL] sshd non-LAN PasswordAuthentication not disabled"; OK=0; }
        grep -Eqi '^permitrootlogin (prohibit-password|without-password|no)$' <<< "$SSHD_EFF" && echo "[OK] sshd non-LAN PermitRootLogin restricted" || { echo "[FAIL] sshd non-LAN PermitRootLogin unrestricted"; OK=0; }
        grep -qi '^subsystem sftp ' <<< "$SSHD_EFF" && echo "[OK] sshd subsystem sftp active" || { echo "[FAIL] sshd subsystem sftp missing"; OK=0; }
        if [ "$ALLOW_LAN_PASSWORD" -eq 1 ]; then
            LAN_TEST_IP="${LAN_CIDR%/*}"
            SSHD_LAN="$(sshd -T -C "addr=${LAN_TEST_IP},user=root,host=pnetlab" 2>/dev/null || true)"
            grep -qi '^passwordauthentication yes$' <<< "$SSHD_LAN" && echo "[OK] sshd LAN PasswordAuthentication yes" || { echo "[FAIL] sshd LAN PasswordAuthentication not enabled"; OK=0; }
            grep -qi '^permitrootlogin yes$' <<< "$SSHD_LAN" && echo "[OK] sshd LAN PermitRootLogin yes" || { echo "[FAIL] sshd LAN PermitRootLogin not enabled"; OK=0; }
        fi
    fi
    if [ "$INSTALL_BACKUP" -eq 1 ]; then
        systemctl is-enabled --quiet pnet-backup.timer && echo "[OK] pnet-backup.timer enabled" || { echo "[FAIL] pnet-backup.timer disabled"; OK=0; }
    fi
    [ "$OK" -eq 1 ] && exit 0 || exit 1
fi

if ! valid_cidr_v4 "$LAN_CIDR"; then
    echo "Invalid --lan-cidr: $LAN_CIDR" >&2
    exit 2
fi

if [ ! -s /root/.ssh/authorized_keys ]; then
    echo "REFUSING to disable SSH password auth: /root/.ssh/authorized_keys is empty." >&2
    exit 1
fi

EXTRA_V4=""
if [ "$ROLE" = "master" ]; then
    EXTRA_V4="iptables -A AZAM-INPUT -s ${LAN_CIDR} -p tcp --dport 8212:8214 -j ACCEPT"
else
    if [ -z "$MASTER_IP" ]; then
        echo "--master-ip required for --role satellite" >&2
        exit 2
    fi
    if ! valid_ipv4 "$MASTER_IP"; then
        echo "Invalid --master-ip: $MASTER_IP" >&2
        exit 2
    fi
    EXTRA_V4="iptables -A AZAM-INPUT -s ${MASTER_IP} -p tcp --dport 9050 -j ACCEPT"
fi

cat > /usr/local/sbin/azam-firewall <<EOF
#!/usr/bin/env bash
set -euo pipefail

iptables -N AZAM-INPUT 2>/dev/null || iptables -F AZAM-INPUT
iptables -A AZAM-INPUT -i lo -j ACCEPT
iptables -A AZAM-INPUT -m conntrack --ctstate ESTABLISHED,RELATED -j ACCEPT
iptables -A AZAM-INPUT -i nat0 -j ACCEPT
iptables -A AZAM-INPUT -i docker0 -j ACCEPT
iptables -A AZAM-INPUT -i pnwg0 -j ACCEPT
iptables -A AZAM-INPUT -p icmp -j ACCEPT
iptables -A AZAM-INPUT -s ${LAN_CIDR} -p tcp --dport 22 -j ACCEPT
iptables -A AZAM-INPUT -s ${LAN_CIDR} -p tcp --dport 80 -j ACCEPT
iptables -A AZAM-INPUT -s ${LAN_CIDR} -p tcp --dport 443 -j ACCEPT
iptables -A AZAM-INPUT -s ${LAN_CIDR} -p udp --dport 4789 -j ACCEPT
iptables -A AZAM-INPUT -s ${LAN_CIDR} -p udp --dport 51820 -j ACCEPT
iptables -A AZAM-INPUT -s ${LAN_CIDR} -p tcp --dport 30000:65535 -j ACCEPT
${EXTRA_V4}
iptables -A AZAM-INPUT -j DROP
iptables -C INPUT -j AZAM-INPUT 2>/dev/null || iptables -I INPUT 1 -j AZAM-INPUT

ip6tables -N AZAM-INPUT6 2>/dev/null || ip6tables -F AZAM-INPUT6
ip6tables -A AZAM-INPUT6 -i lo -j ACCEPT
ip6tables -A AZAM-INPUT6 -m conntrack --ctstate ESTABLISHED,RELATED -j ACCEPT
ip6tables -A AZAM-INPUT6 -p ipv6-icmp -j ACCEPT
ip6tables -A AZAM-INPUT6 -s fe80::/10 -j ACCEPT
ip6tables -A AZAM-INPUT6 -j DROP
ip6tables -C INPUT -j AZAM-INPUT6 2>/dev/null || ip6tables -I INPUT 1 -j AZAM-INPUT6
EOF
chmod 0755 /usr/local/sbin/azam-firewall

cat > /etc/systemd/system/azam-firewall.service <<'EOF'
[Unit]
Description=AzamLabs inbound iptables/ip6tables firewall (AZAM-INPUT)
After=network-online.target docker.service
Wants=network-online.target

[Service]
Type=oneshot
RemainAfterExit=yes
ExecStart=/usr/local/sbin/azam-firewall

[Install]
WantedBy=multi-user.target
EOF

cat > /etc/ssh/sshd_config.d/01-azamlabs-hardening.conf <<'EOF'
# AzamLabs production SSH hardening (global key-only default)
PermitRootLogin prohibit-password
PubkeyAuthentication yes
PasswordAuthentication no
KbdInteractiveAuthentication no
MaxAuthTries 4
EOF
chmod 0644 /etc/ssh/sshd_config.d/01-azamlabs-hardening.conf

# Manage optional LAN-only Match Address block at the END of /etc/ssh/sshd_config
# (must appear after Subsystem sftp and Include lines so OpenSSH never swallows them).
SSHD_BAK="$(mktemp /tmp/sshd_cfg.XXXXXX)"
cp -p /etc/ssh/sshd_config "$SSHD_BAK"
python3 - /etc/ssh/sshd_config "$ALLOW_LAN_PASSWORD" "$LAN_CIDR" <<'PYEOF'
import re, sys
path, allow, cidr = sys.argv[1], sys.argv[2] == "1", sys.argv[3]
txt = open(path, "r", encoding="utf-8").read()
txt = re.sub(r"\n?# AZAM-LAN-PASSWORD-BEGIN\n.*?# AZAM-LAN-PASSWORD-END\n?", "\n", txt, flags=re.S)
txt = txt.rstrip() + "\n"
if allow:
    txt += (
        "\n# AZAM-LAN-PASSWORD-BEGIN\n"
        f"Match Address {cidr}\n"
        "    PermitRootLogin yes\n"
        "    PasswordAuthentication yes\n"
        "    KbdInteractiveAuthentication yes\n"
        "# AZAM-LAN-PASSWORD-END\n"
    )
open(path, "w", encoding="utf-8").write(txt)
PYEOF
if ! sshd -t; then
    cp -p "$SSHD_BAK" /etc/ssh/sshd_config
    rm -f "$SSHD_BAK"
    echo "ERROR: sshd -t failed; restored previous /etc/ssh/sshd_config" >&2
    exit 1
fi
rm -f "$SSHD_BAK"
systemctl daemon-reload
systemctl enable azam-firewall.service
systemctl restart azam-firewall.service
systemctl reload ssh || systemctl reload sshd

if [ "$INSTALL_BACKUP" -eq 1 ]; then
    install -m 0755 "$SCRIPT_DIR/pnet-backup.sh" /usr/local/sbin/pnet-backup
    install -m 0644 "$SCRIPT_DIR/../services/pnet-backup.service" /etc/systemd/system/pnet-backup.service
    install -m 0644 "$SCRIPT_DIR/../services/pnet-backup.timer" /etc/systemd/system/pnet-backup.timer
    systemctl daemon-reload
    systemctl enable --now pnet-backup.timer
fi
echo "[OK] harden-host completed for role=$ROLE lan=$LAN_CIDR"
