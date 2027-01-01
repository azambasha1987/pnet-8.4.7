#!/usr/bin/env python3
"""AZAM-EVE-PNET:AIRMESH-SHIM — delegates /opt/unetlab/scripts/airhandler.py to pure-Go pnet-airmesh."""
import os
import sys

BIN = "/usr/local/sbin/pnet-airmesh"
ENV_FILE = "/etc/eve-pnet/airmesh-relay.env"

if os.path.isfile(ENV_FILE):
    try:
        with open(ENV_FILE, "r", encoding="utf-8") as ef:
            for raw in ef:
                line = raw.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, v = line.split("=", 1)
                k = k.strip()
                v = v.strip().strip('"').strip("'")
                if k and k not in os.environ:
                    os.environ[k] = v
    except OSError:
        pass

if os.path.isfile(BIN) and os.access(BIN, os.X_OK):
    os.execv(BIN, [BIN, "--arbiter"] + sys.argv[1:])
sys.stderr.write("[airhandler-shim] pnet-airmesh missing; restore backup from /var/lib/eve-pnet/backups/\n")
sys.exit(1)
