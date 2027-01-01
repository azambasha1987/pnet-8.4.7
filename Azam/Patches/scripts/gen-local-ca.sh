#!/usr/bin/env bash
# Opt-in AzamLabs Local Root CA + 825-day SAN leaf cert generator for PNetLab 8.4.7 Master/Satellites.
# Usage:
#   gen-local-ca.sh --host-ip 192.168.1.23 --name master [--extra-dns pnetlab.local] [--ca-dir /root/azamlabs-ca] [--install]
set -euo pipefail
umask 077

HOST_IP=""
NAME="master"
EXTRA_DNS=""
CA_DIR="/root/azamlabs-ca"
INSTALL=0

while [ $# -gt 0 ]; do
    case "$1" in
        --host-ip) HOST_IP="$2"; shift 2 ;;
        --name) NAME="$2"; shift 2 ;;
        --extra-dns) EXTRA_DNS="$2"; shift 2 ;;
        --ca-dir) CA_DIR="$2"; shift 2 ;;
        --install) INSTALL=1; shift ;;
        *) echo "Unknown arg: $1" >&2; exit 2 ;;
    esac
done

if [ -z "$HOST_IP" ]; then
    echo "Usage: $0 --host-ip IP [--name NAME] [--extra-dns DNS] [--ca-dir DIR] [--install]" >&2
    exit 2
fi
if command -v python3 >/dev/null 2>&1; then
    if ! python3 -c 'import ipaddress, sys; ipaddress.ip_address(sys.argv[1])' "$HOST_IP" >/dev/null 2>&1; then
        echo "Invalid --host-ip: $HOST_IP" >&2
        exit 2
    fi
elif ! [[ "$HOST_IP" =~ ^([0-9]{1,3}\.){3}[0-9]{1,3}$ ]]; then
    echo "Invalid --host-ip: $HOST_IP" >&2
    exit 2
fi
if ! [[ "$NAME" =~ ^[a-zA-Z0-9._-]+$ ]]; then
    echo "Invalid --name: $NAME" >&2
    exit 2
fi
if [ -n "$EXTRA_DNS" ] && ! [[ "$EXTRA_DNS" =~ ^[a-zA-Z0-9.-]+$ ]]; then
    echo "Invalid --extra-dns: $EXTRA_DNS" >&2
    exit 2
fi

mkdir -p "$CA_DIR"
chmod 0700 "$CA_DIR"

if [ ! -f "$CA_DIR/azamlabs-root-ca.key" ] || [ ! -f "$CA_DIR/azamlabs-root-ca.crt" ]; then
    openssl genrsa -out "$CA_DIR/azamlabs-root-ca.key" 4096
    cat > "$CA_DIR/ca.cnf" <<'EOF'
[req]
distinguished_name = dn
x509_extensions = v3_ca
prompt = no
[dn]
CN = AzamLabs Local Root CA
O = AzamLabs
[v3_ca]
subjectKeyIdentifier = hash
authorityKeyIdentifier = keyid:always,issuer
basicConstraints = critical, CA:TRUE
keyUsage = critical, digitalSignature, cRLSign, keyCertSign
EOF
    openssl req -x509 -new -nodes -key "$CA_DIR/azamlabs-root-ca.key" -sha256 -days 3650 \
        -config "$CA_DIR/ca.cnf" -out "$CA_DIR/azamlabs-root-ca.crt"
fi
chmod 0600 "$CA_DIR/azamlabs-root-ca.key"
chmod 0644 "$CA_DIR/azamlabs-root-ca.crt"

SAN="IP:${HOST_IP},IP:127.0.0.1,DNS:pnetlab,DNS:localhost"
if [ -n "$EXTRA_DNS" ]; then
    SAN="${SAN},DNS:${EXTRA_DNS}"
fi

openssl genrsa -out "$CA_DIR/${NAME}.key" 2048
cat > "$CA_DIR/${NAME}.cnf" <<EOF
[req]
distinguished_name = dn
req_extensions = v3_req
prompt = no
[dn]
CN = ${HOST_IP}
O = AzamLabs
[v3_req]
basicConstraints = critical, CA:FALSE
keyUsage = critical, digitalSignature, keyEncipherment
extendedKeyUsage = serverAuth
subjectAltName = ${SAN}
EOF
openssl req -new -key "$CA_DIR/${NAME}.key" -config "$CA_DIR/${NAME}.cnf" -out "$CA_DIR/${NAME}.csr"
openssl x509 -req -in "$CA_DIR/${NAME}.csr" \
    -CA "$CA_DIR/azamlabs-root-ca.crt" -CAkey "$CA_DIR/azamlabs-root-ca.key" -CAcreateserial \
    -out "$CA_DIR/${NAME}.crt" -days 825 -sha256 \
    -extfile "$CA_DIR/${NAME}.cnf" -extensions v3_req
rm -f "$CA_DIR/${NAME}.csr"
openssl verify -CAfile "$CA_DIR/azamlabs-root-ca.crt" "$CA_DIR/${NAME}.crt"

if [ "$INSTALL" -eq 1 ]; then
    mkdir -p /etc/pnetlab/tls/backup-orig
    if [ ! -f /etc/pnetlab/tls/backup-orig/pnetlab.crt ] && [ -f /etc/pnetlab/tls/pnetlab.crt ]; then
        cp -p /etc/pnetlab/tls/pnetlab.crt /etc/pnetlab/tls/pnetlab.key /etc/pnetlab/tls/backup-orig/
    fi
    cp "$CA_DIR/${NAME}.crt" /etc/pnetlab/tls/pnetlab.crt
    cp "$CA_DIR/${NAME}.key" /etc/pnetlab/tls/pnetlab.key
    chown root:root /etc/pnetlab/tls/pnetlab.crt
    chown root:ssl-cert /etc/pnetlab/tls/pnetlab.key
    chmod 0644 /etc/pnetlab/tls/pnetlab.crt
    chmod 0640 /etc/pnetlab/tls/pnetlab.key
    cp "$CA_DIR/azamlabs-root-ca.crt" /usr/local/share/ca-certificates/azamlabs-root-ca.crt
    update-ca-certificates >/dev/null 2>&1 || true
    echo "[OK] Installed ${NAME} TLS cert into /etc/pnetlab/tls/ (restart pnet-extd or pnetlab-webd if needed)."
fi
