# `Azam/Patches` — PNetLab `8.4.7resolute1` Hotfixes, Overlays & Optimizations

Upgrade-safe patch, optimization, and self-healing layer for **PNetLab `8.4.7resolute1`** on Ubuntu `26.04.1 LTS` (Master and Satellite roles).

## Quick Commands

```bash
# Apply software patches + OS/hypervisor optimizations (auto-detects bundle vs --host-only)
sudo bash Azam/Patches/apply-fixes.sh

# Strict drift check (exits non-zero if any patch or optimization is missing)
sudo python3 Azam/Patches/apply-fixes.py --host-only --check
sudo bash Azam/Patches/apply-optimizations.sh --check

# Full 40-point optimization & regression verification suite (Master)
sudo python3 Azam/Patches/scripts/test-suite.py

# Unified 3-layer stack check (Patches + Customization + eve-pnet)
sudo bash Azam/Patches/apply-fixes.sh --verify-all

# Roll back host/bundle patches to .orig / .bak-svg-opacity backups
sudo python3 Azam/Patches/apply-fixes.py --rollback
```

## Directory Layout

| Path | Purpose |
| :--- | :--- |
| `apply-fixes.sh` / `apply-fixes.py` | Orchestrator & master hotfix engine (manifest checks, `webd` ingress reconciliation, `HOST_PATCH_SCRIPTS`, `BIN_PATCH_SCRIPTS`, `DOCKER_PATCH_SCRIPTS`, host script/logrotate/systemd hardening). |
| `apply-optimizations.sh` | OS/hypervisor tuning (`THP=never`, `ZRAM`, sysctl, universal wrappers, KSM boot-burst, systemd timers, role hygiene, Solution 1 self-healing staging into `/usr/local/lib/pnet-azam-patches`). |
| `patch-manifest.json` | Bundle/installer checks (`v2.1.0`, `11` entries targeting `8.4.7resolute1`). |
| `overlays/` | `7` hardened `config_*.py` scripts (incl. `config_cat9kv.py`, IOSv TFTP fix), `createdosdisk*.sh`, `iol-cmd.py`, `pnet-{qemu,docker,nsenter,iol}-wrapper`, `pnet_acldecode.py` (ACL/firewall/syslog matcher), and `7` panel JS/CSS overlays *(incl. native `8.4.7` `pktsim` Own-packet probe drawer, Event search & Copy MD/JSON)*. |
| `scripts/` | `10` UI/canvas/console patchers, `3` `pnetlab-webd` binary patchers, `patch-netdevops-proxy.py`, `test-suite.py`, `compact-overlays.py`, `pnet-ksm-burst.py`, `pnet-sat-orphan-cleanup.py`, `sanitize-labs.py`, `fix-ise-virtio.py`, `optimize-templates.py`, `vios_config_normalizer.py`, `enrich-lab-cards.py`, `promote-redesigned-labs.py`, `harden-host.sh`, `gen-local-ca.sh`, `pnet-backup.sh`, `setup-zram.sh`. |
| `services/` | `13` systemd units (`pnet-azam-postupgrade.*`, `pnet-compact-overlays.*`, `pnet-ksm-burst.*`, `pnet-lab-sanitizer.*`, `pnet-sat-orphan-cleanup.*`, opt-in `pnet-backup.*`). |
| `system/` | Sysctl (`05-pnetlab-coredump.conf`, `99-pnetlab-qemu.conf`), `99-pnet-tap.rules`, `docker-daemon.json`, `kvm.conf`, `transparent-hugepage.conf`, `pnet-ksm-burst-tmpfiles.conf`, `pnet-post-ovfstartup.sh`, `99pnetlabclean/`, `pnet-azam-selfheal`, `pnet-rrsync`. |
| `docker/splunk-pnet/` | Root/`iproute2` Dockerfile for Splunk `9.4` lab nodes. |

## Active `8.4.7` Patch Categories

1. **`pnetlab-webd` Binary Patchers (all 3 active, verified via 4-stage SHA-256 chain):**
   - `patch-path-validator.py` — dots, `&`, parens, and standard symbols in `labname.*` validators.
   - `patch-export-limits.py` — expands legacy workspace archive export/import limits via ELF `.gopclntab`.
   - `patch-webd-sqlite.py` — sets SQLite WAL `SetMaxOpenConns(1)` in `store.Open`.
2. **UI, Canvas & Observability Patchers (`10` scripts):**
   - `patch-console-names.py`, `patch-canvas-fitview.py`, `patch-deco-styles.py` (v1–v3), `patch-svg-opacity.py` (`.bak-svg-opacity`), `patch-network-watcher.py` *(Wave 1 recorder removed — use `8.4.7` `pktsim`)*, `patch-protocol-inspector.py` *(Wave 2 drawer & `pnet_flowstitch.py` removed — use `8.4.7` `pktsim`)*, `patch-topology-overlays.py` (`OV-PY-V3`, preserves native `8.4.7` `trace_bgp()` & `trace_eigrp()`, Wave 3 slimmed to `ACL & Firewall` — syslog, hit deltas & `ASAv`/`EOS`/`iptables`/`nftables`), `patch-bgp-waterfall.py` (`8.4.7+` only), `patch-rack-view.py`, `patch-native-panels.py` *(Challenge Mode in Lab Tasks; Own-packet probe drawer, Event search & Copy MD/Export JSON overlaid onto native `8.4.7` `pktsim`; `enhanceNotifHistory()` dropped)*.
3. **Host Scripts, Configs & Services (`apply-fixes.py`):**
   - `31` `config_*.py` `pexpect.EOF` spin guards + `7` full overlays (incl. IOSv/IOSvL2 TFTP fix via `vios_config_normalizer.py` & `config_cat9kv.py` `pexpect.EOF` handling).
   - `init_cat9k*.sh` (`<port_count>25</port_count>`), `init_ceos.sh` (`docker<session>` + local Unix socket), `prep_c8000vcm.sh` (MIME boundary fix preserving `prep_lib.sh`), `prep_xrd.sh` (idempotent `XR_FIRST_BOOT_CONFIG`), `nicorder.sh`, `createjundisk.sh`, `fix_iol_nvram.sh` & `recover_iol_nvram.sh` (strict `8.4.7` 2-level paths), `ovfstartup.sh` (cgroup v2 + `Exports/` protection), `ovfconfig.sh` (`sed -i -e` + quoted `rm -f -- "$FILE"`), `/etc/logrotate.d/unetlab` (`su www-data`, `nocreate`, `rotate 4`), `devices.json` TinyLinux UTF-8 mojibake fix, `iourc` generation, and `§14b` executable bit (`0755`) check on `/opt/unetlab/addons/iol/bin/*.bin`.
   - `2` systemd drop-ins: `pnetlab-netcfg-firstboot.service` (`After=pnetlab-ovfstartup.service`) and `pnet-token-janitor.service` (clears `ConditionPathExists=/dev/shm/pnet-tokens`).

## Master vs Satellite Roles

- **Master (`role = master`):** Runs full patch/optimization stack, `pnet-lab-sanitizer.timer`, `pnet-sat-orphan-cleanup.timer --master-safe`, and `test-suite.py` (`40/40`).
- **Satellite (`role = satellite`):** Disables `pnet-lab-sanitizer` timer/path, runs `pnet-sat-orphan-cleanup.timer` for stale TAP/VXLAN/bridge/dead-container reaping, wires `/usr/local/sbin/pnet-rrsync` (`flock`-serialized rsync), enforces `0755` on synced IOL `.bin` images (`§14b`), and keeps `/opt/unetlab/html/` parity (while `Azam/Customization` skins stay skipped on satellites).

## Self-Healing & Backup Notes

- `apply-optimizations.sh` stages `Azam/Patches/` into `/usr/local/lib/pnet-azam-patches/` and activates `pnet-azam-postupgrade.path` + `DPkg::Post-Invoke` serialized under `/run/lock/pnet-azam-patches.lock`.
- `pnet-backup.{service,timer}` are installed only when explicitly requested via `scripts/harden-host.sh --install-backup`.
- Live baseline & full bug history: see [PNETLab-Resolute-Master-Bugs-and-Fixes.md](../Docs/PNETLab-Resolute-Master-Bugs-and-Fixes.md).
