#!/usr/bin/env bash
# Complete PNetLab Disaster-Recovery Backup (WAL-safe DB, labs, eve-pnet, branding, cluster, TLS, CA, hardening)
# Optional encryption config in /etc/default/pnet-backup (or environment):
#   PNET_BACKUP_PUBCERT=/etc/pnetlab/backup-encrypt.crt  # Recommended: asymmetric AES-256 CMS (private key stays off-host)
#   PNET_BACKUP_PASS_FILE=/etc/pnetlab/backup.pass       # Alternative: symmetric AES-256-CBC PBKDF2 (600k iter)
#   PNET_BACKUP_REQUIRE_ENCRYPT=1                        # Fail closed if no encryption method is configured
# Decrypt commands:
#   CMS: openssl cms -decrypt -binary -inform DER -in backup.tar.gz.cms -inkey decrypt.key -out backup.tar.gz
#   ENC: openssl enc -d -aes-256-cbc -pbkdf2 -iter 600000 -in backup.tar.gz.enc -pass file:backup.pass -out backup.tar.gz
set -euo pipefail
umask 077

if [ -f /etc/default/pnet-backup ]; then
    # shellcheck source=/dev/null
    . /etc/default/pnet-backup
fi

DEST_DIR="${PNET_BACKUP_DIR:-/root/backups}"
RETENTION_DAYS="${PNET_BACKUP_DAYS:-14}"
PUBCERT="${PNET_BACKUP_PUBCERT:-}"
PASS_FILE="${PNET_BACKUP_PASS_FILE:-}"
REQUIRE_ENCRYPT="${PNET_BACKUP_REQUIRE_ENCRYPT:-0}"
TS="$(date -u +%Y%m%d-%H%M%S)"
STAGE="$(mktemp -d /tmp/pnet-bk.XXXXXX)"
trap 'rm -rf "$STAGE"' EXIT
mkdir -p "$DEST_DIR"

MODE="plain"
OUT_FILE="$DEST_DIR/pnet-backup-${TS}.tar.gz"
if [ -n "$PUBCERT" ]; then
    if [ ! -r "$PUBCERT" ]; then
        echo "ERROR: PNET_BACKUP_PUBCERT not readable: $PUBCERT" >&2
        exit 1
    fi
    MODE="cms"
    OUT_FILE="$DEST_DIR/pnet-backup-${TS}.tar.gz.cms"
elif [ -n "$PASS_FILE" ]; then
    if [ ! -r "$PASS_FILE" ] || [ ! -s "$PASS_FILE" ]; then
        echo "ERROR: PNET_BACKUP_PASS_FILE missing or empty: $PASS_FILE" >&2
        exit 1
    fi
    MODE="enc"
    OUT_FILE="$DEST_DIR/pnet-backup-${TS}.tar.gz.enc"
elif [ "$REQUIRE_ENCRYPT" = "1" ]; then
    echo "ERROR: PNET_BACKUP_REQUIRE_ENCRYPT=1 but neither PNET_BACKUP_PUBCERT nor PNET_BACKUP_PASS_FILE is set." >&2
    exit 1
elif [ -f /root/azamlabs-ca/azamlabs-root-ca.key ]; then
    echo "WARNING: creating unencrypted backup containing azamlabs-root-ca.key (configure /etc/default/pnet-backup)." >&2
fi

# WAL-safe SQLite snapshot via pnetlab-ctl (when running on Master)
if command -v pnetlab-ctl >/dev/null 2>&1 && [ -f /var/lib/pnetlab/db/pnetlab.db ]; then
    pnetlab-ctl db backup "$STAGE/pnetlab.db"
fi

PATHS=()
for rel in \
    opt/unetlab/labs \
    opt/unetlab/data/eve-pnet \
    opt/unetlab/data/branding \
    etc/pnetlab/cluster \
    etc/pnetlab/tls \
    etc/pnetlab/azam-skin.conf \
    etc/pnetlab/backup-encrypt.crt \
    etc/default/pnet-backup \
    root/azamlabs-ca \
    usr/local/sbin/azam-firewall \
    etc/systemd/system/azam-firewall.service \
    etc/ssh/sshd_config.d/01-azamlabs-hardening.conf
do
    [ -e "/$rel" ] && PATHS+=("$rel")
done

TAR_ARGS=(-czf -)
if [ "${#PATHS[@]}" -gt 0 ]; then
    TAR_ARGS+=(-C / "${PATHS[@]}")
fi
if [ -f "$STAGE/pnetlab.db" ]; then
    TAR_ARGS+=(-C "$STAGE" pnetlab.db)
fi
if [ "${#PATHS[@]}" -eq 0 ] && [ ! -f "$STAGE/pnetlab.db" ]; then
    echo "ERROR: no backup paths found." >&2
    exit 1
fi

TMP_OUT="${OUT_FILE}.tmp.$$"
trap 'rm -rf "$STAGE" "$TMP_OUT"' EXIT

case "$MODE" in
    cms)
        tar "${TAR_ARGS[@]}" | openssl cms -encrypt -stream -binary -aes256 -outform DER -out "$TMP_OUT" "$PUBCERT"
        ;;
    enc)
        tar "${TAR_ARGS[@]}" | openssl enc -aes-256-cbc -pbkdf2 -iter 600000 -salt -pass "file:${PASS_FILE}" -out "$TMP_OUT"
        ;;
    plain)
        tar "${TAR_ARGS[@]}" > "$TMP_OUT"
        ;;
esac

chmod 0600 "$TMP_OUT"
mv -f "$TMP_OUT" "$OUT_FILE"

find "$DEST_DIR" -maxdepth 1 \( -name 'pnet-backup-*.tar.gz' -o -name 'pnet-backup-*.tar.gz.cms' -o -name 'pnet-backup-*.tar.gz.enc' \) -type f -mtime +"$RETENTION_DAYS" -delete
echo "pnet-backup OK ($MODE): $OUT_FILE ($(du -h "$OUT_FILE" | awk '{print $1}'))"
