#!/usr/bin/env bash
# Reproducible static Pure-Go builder + SHA-256 manifest generator for eve-pnet/
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
GO_DIR="$SCRIPT_DIR/go"
BIN_DIR="$SCRIPT_DIR/bin"
MANIFEST="$SCRIPT_DIR/eve-pnet-manifest.json"

mkdir -p "$BIN_DIR"

echo "[*] Running Go unit tests (Stage 1 D0)..."
(cd "$GO_DIR" && go vet ./... && go test -v ./...)

echo "[*] Cross-compiling static Linux amd64 binaries (CGO_ENABLED=0)..."
VERSION="2.1.4-8.4.6"
for cmd in pnet-extd pnet-extctl dc pnetctl pnet-airmesh; do
    (cd "$GO_DIR" && CGO_ENABLED=0 GOOS=linux GOARCH=amd64 \
        go build -trimpath -ldflags="-s -w -X main.buildVersion=${VERSION}" -o "$BIN_DIR/$cmd" "./cmd/$cmd")
    chmod 0755 "$BIN_DIR/$cmd"
    echo "[+] Built $BIN_DIR/$cmd ($(du -h "$BIN_DIR/$cmd" | awk '{print $1}'))"
done

echo "[*] Packaging offline /ext/sdk/ downloads..."
python3 - "$SCRIPT_DIR" <<'PYSDK'
import os, shutil, zipfile, sys
root = sys.argv[1]
sdk_out = os.path.join(root, "ui", "sdk")
os.makedirs(sdk_out, exist_ok=True)
gl = os.path.join(root, "overlays", "gitleaks-pnetlab.toml")
if os.path.isfile(gl):
    shutil.copy2(gl, os.path.join(sdk_out, "gitleaks-pnetlab.toml"))
# pnetctl-linux-amd64 is copied directly from bin/pnetctl by apply-eve-pnet.py at deploy time
def zip_dir(src_rel, dst_name):
    src = os.path.join(root, src_rel)
    if not os.path.isdir(src):
        return
    dst = os.path.join(sdk_out, dst_name)
    with zipfile.ZipFile(dst, "w", zipfile.ZIP_DEFLATED) as zf:
        for dp, _, fns in sorted(os.walk(src)):
            for fn in sorted(fns):
                fp = os.path.join(dp, fn)
                if "__pycache__" in fp or fp.endswith(".pyc"):
                    continue
                zf.write(fp, os.path.relpath(fp, src).replace("\\", "/"))
zip_dir("sdk/python", "pnetlab-py.zip")
zip_dir("sdk/terraform", "terraform-provider-pnetlab.zip")
zip_dir("sdk/ansible", "ansible-pnetlab-core.zip")
zip_dir("sdk/ci-templates", "ci-templates.zip")
PYSDK

echo "[*] Generating $MANIFEST SHA-256 inventory..."
python3 - "$SCRIPT_DIR" "$MANIFEST" "$VERSION" <<'PYEOF'
import hashlib, json, os, sys

root = sys.argv[1]
out_path = sys.argv[2]
version = sys.argv[3]
entries = {}
for sub in ("bin", "ui", "overlays", "services", "system", "sdk", "apply-eve-pnet.py", "apply-eve-pnet.sh"):
    p = os.path.join(root, sub)
    if os.path.isfile(p):
        h = hashlib.sha256(open(p, "rb").read()).hexdigest()
        entries[sub] = h
    elif os.path.isdir(p):
        for dp, _, fns in sorted(os.walk(p)):
            for fn in sorted(fns):
                if "__pycache__" in dp or fn.endswith(".pyc"):
                    continue
                fp = os.path.join(dp, fn)
                rel = os.path.relpath(fp, root).replace("\\", "/")
                if rel == "ui/sdk/pnetctl-linux-amd64":
                    continue
                entries[rel] = hashlib.sha256(open(fp, "rb").read()).hexdigest()

with open(out_path, "w", encoding="utf-8") as f:
    json.dump({"version": version, "sha256": entries}, f, indent=2)
    f.write("\n")
print(f"[+] Wrote {len(entries)} SHA-256 entries to {out_path}")
PYEOF
