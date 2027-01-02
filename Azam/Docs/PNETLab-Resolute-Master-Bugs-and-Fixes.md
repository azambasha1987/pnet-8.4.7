# PNETLab Resolute (`8.4.7resolute1`): Confirmed Bugs, Non-Bug Optimizations & Patches Dossier

**Author / Lead Systems Tester:** Azam Basha (AzamLabs)  
**Target Releases:** `pnetlab-go 8.4.7resolute1` / `pnetlab-go-docker 8.4.7resolute1`  
**Host Platform:** Ubuntu 26.04 LTS ("Resolute")  
**Last Updated:** January 2, 2027 (live-verified on Master `192.168.1.23` and Satellite 1 `192.168.1.18` at `b1543fd` / `f193fb0`; upstream-resolved `8.4.6` bugs `38, 41, 45`, `43` shebangs & `OV-BUG-04` removed from active list; deep-audit Option A Solo-LAN fixes + `3` upstream installer fixes applied and retested; `Azam/eve-pnet` `2.1.4-8.4.7` manifest resealed `90/90`)  

---

## 1. Executive Summary & `8.4.7resolute1` Baseline

PNETLab `8.4.7resolute1` builds on `8.4.6resolute1`'s three native Go binaries (`/usr/sbin/pnetlab-webd`, `/usr/sbin/pnetlab-execd`, `/usr/sbin/pnetlab-ctl`), adding `/usr/sbin/pnetlab-vpcshell`, packet simulation, wireless walls (`airduct-walls.json`, up to `64` walls, `1–60 dB`) and per-node TX power (`[x, y, dbm]`) plus `AIRHANDLER_CPU` pinning in `airhandler.py`, `navlayout.js` (`Default` / `Classic` / `Hybrid` top menu layout), `#/docker-node/*` version details (`docker-node.DTmxH7Io.js`), `start_ready` checks, `line_label` decorations, `prep_lib.sh` FD-pinned security hardening, `opt/ovf/pnet-docker-nat.sh`, `3` new built-in themes (`harbor-blue`, `mocha-dune`, `titanium-oled` — `11` total / `10` visible with `mint-teal` hidden), native `/login/` password eye toggle (`.pw-wrap`/`#password-toggle`), `456` new `Flat-*.svg`/`Flat-*-Mono.svg` icons, `4` new Docker templates (`ctrlsim`, `ejbca`, `intentlab`, `observability`), and a **45-tool MCP server** (`http://127.0.0.1:5701/mcp`, adding `console_send`; moved off `/mcp/` on the web port).

> [!IMPORTANT]
> **Historical Audit & Bug Status Delta (`8.4.6` → `8.4.7`):** Original `Bug N` IDs from the `8.4.6resolute1` audit are retained below so references in `Azam/Patches/` remain valid. Verified directly against the extracted `pnetlab-go_8.4.7resolute1_amd64.deb`:
> - **Resolved Upstream in `8.4.7resolute1` (Removed from Active Lists in `§§2–4` & `§6.2`):** **Bug 38** (all `8` `vjunosevo*.yml` templates now omit `svm=on`), **Bug 41** (`prep_junosvex.sh` rewritten onto `prep_lib.sh`; `cleanup_failed` removed), **Bug 45** (`lab-shell.CAKOCPjq.js` wraps `cX()`/`atob()` in `dX()` with `new TextDecoder("utf-8",{fatal:!0})`), **Bug 43 missing shebangs** (`prep_{cat9kvq200,cat9kvuadp,isrv}.sh` now start with `#!/bin/bash` + `prep_lib.sh`), **Bug 31 `OV-BUG-04`** (fresh list load on reopen), and `intel/vsrxng.yml` (`-cpu host`).
> - **Still Present in `8.4.7resolute1`:** **Bug 11** (`intel/ise.yml` & `amd/ise.yml` still omit `-cpu host`, `+invtsc`, `virtio-balloon-pci`, and ship `ram: 8192`), **Bug 40** (`prep_c8000vcm.sh` uses `prep_lib.sh` but still appends `startup-config` after the closing MIME boundary and mutates `$CFG` — `apply-fixes.py` §15c adapted to preserve `prep_lib.sh`), **Bug 43** (`prep_xrd.sh` unguarded `XR_FIRST_BOOT_CONFIG` append, `nicorder.sh`, `pnetlab-netcfg-firstboot.service`, `pnetlab-go-docker` `postinst`), **Bug 44** (`{intel,amd}/vsrx30.yml` + `amd/vsrxng.yml` omit `+` on `pclmulqdq`, `{intel,amd}/cips.yml` omit `accel=kvm`, `device/vios.yml` `width: 6,`, `macos*.yml` bare `readonly`, `createjundisk.sh`), `/opt/ovf/ovfconfig.sh` (`sed -e -e` / unquoted `rm -rf $FILE`), and all `5` unpatched `labname.*` regexes in `pnetlab-webd`.
> - **Anchor Rebases Completed for `8.4.7`:** `patch-svg-opacity.py` (6/6 identifier-agnostic rules, now wired into `HOST_PATCH_SCRIPTS`), `patch-deco-styles.py` (identifier-agnostic `mW`/`wW`/`R4`/`F4` + `8.4.7` `Iy(d)` guard), `patch-bgp-waterfall.py` (`8.4.7`-aware rebase preserving native `as_path_known` / `confed-internal`/`external` / `reason` codes while adding IPv6, EOS `LocPref`, zone stripping, and `Cluster list`/`Originator`), and `patch-topology-overlays.py` (`OV-PY-V3`).
> - **Integration Hardening:** Unified `eve-pnet-selfheal` onto `/run/lock/pnet-azam-patches.lock` (prevents APT/path races with `pnet-azam-selfheal` and `install-azam-skins.py`); updated `pnet-extd` `handleMCPIntercept` to proxy/merge `wireless_*` tools with native `http://127.0.0.1:5701/mcp` (`EVE_PNET_MCP_UPSTREAM`, JSON + SSE); removed dead `8.4.6`-only handlers §15a/§15d from `apply-fixes.py` (keeping §15k `devices.json` because `8.4.7` still ships `\u00e2\u20ac\u201d`); pruned `456` duplicate/metadata-only icons from `Azam/Customization/custom-icons/`; removed unwired `patch-zero-blur-ui.py` and legacy `.azam-pw-*` fallback.
> - **Historical Installer Note (`INSTALLER_NAT0_POSTUP`):** Fixed to `post-up` in `install-pnetlab-8.4.7-resolute.sh` and removed from `patch-manifest.json` during Pass-1 cleanup (`463d038`) alongside `INSTALLER_LOG_NAME`. Three new installer bugs (`AUD-A-004`, `AUD-A-005`, `AUD-A-006`) were found and fixed in `b1543fd` — see `§8.6`.
> - **`8.4.7` Port Choices:** `Azam/Customization` renames Studio skin `titanium-oled` → `oled-steel` (**OLED Steel**) to avoid colliding with upstream `8.4.7`'s built-in `titanium-oled` (`10+7` themes total); `Azam/eve-pnet` keeps `pnet-airmesh` in **sidecar mode** (`--enable-airmesh-shim` removed in Pass-1 `eve-pnet` cleanup `d6dadb7`) to preserve `8.4.7`'s native wireless walls/TX-power/`AIRHANDLER_CPU`; `mint-teal` stays hidden; `split-workspace.js` aligns capture pane hiding with `8.4.7` `captures-init.js` (`visibility: hidden`).

All entries in this dossier were originally audited against the `2,568` regular payload files of `8.4.6resolute1` and diff-audited against `3,267` files in `pnetlab-go_8.4.7resolute1_amd64.deb` plus control scripts:
- **Confirmed Active Upstream `8.4.7resolute1` Bugs (`§§2–4`, `31` numbered entries: `4–5, 9–12, 14–15, 17–26, 28–35, 39–40, 42–44`):** Genuine Go engine, UI, config-script, template, Python 3.14, and host-OS defects still present in the upstream `8.4.7resolute1` `.deb` packages. *(Upstream-resolved `8.4.6` bugs **`38, 41, 45`**, `43` missing shebangs, and `31` `OV-BUG-04` have been removed from the active list; see callout above.)*
- **Borderline / Needs Live Verification (`§4.1`, `3` numbered entries: `1, 2, 36`):** Intentional strict validation/allowlist rules (`1, 2`) that are compatibility/UX asks rather than crashes, and `-device virtio-balloon` (`36`), which needs a live Resolute QEMU 10.x test.
- **Non-Bug Reference Catalog (`§5`):** Optimizations, enhancements, intentional security/design controls, third-party VM/Docker image defects, user `.unl` data mismatches, duplicate entries, and `Azam/` tooling items (`Bugs 3, 6, 7, 8, 13, 16, 27, 37, 46` plus trimmed sub-items from mixed entries), alongside factual corrections from this audit (`§5.5`). Already-resolved historical installer/repo items (`install-pnetlab-8.4.6-resolute.sh` `post-up` line — now fixed directly in `install-pnetlab-8.4.7-resolute.sh` / [SHA256SUMS](file:///F:/pnet-8.4.7/SHA256SUMS), internal `test-suite.py` parity, and `Azam/eve-pnet` cleanup) are excluded.
- **Solution 1 Self-Healing Infrastructure:** Stages `Azam/Patches/` into `/usr/local/lib/pnet-azam-patches/` (plus `Azam/Customization/` and `Azam/eve-pnet/`), triggers automatically via `DPkg::Post-Invoke` + [pnet-azam-postupgrade.path](file:///F:/pnet-8.4.7/Azam/Patches/services/pnet-azam-postupgrade.path) (`PathChanged=/var/lib/dpkg/info/pnetlab-go*.list`), serializes under `/run/lock/pnet-azam-patches.lock`, purges stale `.orig`/`.backup-*` backups via [pnet-azam-selfheal](file:///F:/pnet-8.4.7/Azam/Patches/system/pnet-azam-selfheal), and tracks SHA-256 fingerprints in `/var/lib/pnet-azam-patches/applied.state` so all patches survive future `apt`, `dpkg`, `pnetlab-update`, and Satellite `.deb` syncs.

---

## 2. Confirmed Upstream Go Engine & UI Bugs (`pnetlab-webd`, `pnetlab-execd`, `lab-shell`)

### Bug 4: Fit View Loses `.measured` Dimensions on Off-Screen Node Refresh (`lab-shell.CAKOCPjq.js`)
- **Severity:** MEDIUM
- **Component:** `/opt/unetlab/html/themes/default/islands/js/lab-shell.CAKOCPjq.js` *(formerly `lab-shell.Dbu48uSd.js` in `8.4.6`)*
- **8.4.7resolute1 Status:** **UNFIXED** (Node refreshes rebuild node/decoration objects without preserving `.measured` when `onlyRenderVisibleElements=true`, leaving off-screen nodes unmeasured so Fit View can stall)
- **Applied Fix:** [patch-canvas-fitview.py](file:///F:/pnet-8.4.7/Azam/Patches/scripts/patch-canvas-fitview.py) preserves `.measured` dimensions across node refreshes when `onlyRenderVisibleElements=true`, bumping the `themes/*/index.html` cache-buster to `?v=azam-<sha8>`.

### Bug 5: Multi-Node Cluster `rrsync` Lock Serialization
- **Severity:** HIGH
- **Component:** `/opt/unetlab/scripts/pnet-satellite-join`, `/usr/bin/rrsync`
- **8.4.7resolute1 Status:** **UNFIXED** (`pnet-satellite-join` still sets `RRSYNC = "/usr/bin/rrsync"`)
- **Applied Fix:** [pnet-rrsync](file:///F:/pnet-8.4.7/Azam/Patches/system/pnet-rrsync) (`flock`-serialized wrapper wired into `pnet-satellite-join` and `/root/.ssh/authorized_keys`) prevents concurrent Master-to-Satellite sync lock collisions.

## 3. Confirmed Host OS & Script Defects

### Bug 9: `ovfstartup.sh` Writes to Removed Cgroup v1 `release_agent` Paths
- **Severity:** HIGH (Boot errors on Ubuntu 26.04 cgroup v2)
- **Components:** `/opt/ovf/ovfstartup.sh`, [apply-fixes.py](file:///F:/pnet-8.4.7/Azam/Patches/apply-fixes.py)
- **8.4.7resolute1 Status:** **UNFIXED** (`ovfstartup.sh` lines 334–335 perform unguarded writes to `/sys/fs/cgroup/cpu/release_agent` and `sys/fs/cgroup/memory/release_agent`, which do not exist on cgroup v2; see also `Bug 42` for the missing leading `/`)
- **Applied Fix:** Cgroup v2 guards in `ovfstartup.sh` prevent failing `release_agent` writes on Ubuntu 26.04.

### Bug 10: `config_*.py` / `wrconf_*.py` `pexpect.EOF` 100% CPU Spin Loops & `iol-cmd.py` Handling
- **Severity:** HIGH
- **Components:** `/opt/unetlab/config_scripts/{config,wrconf}_*.py`, [iol-cmd.py](file:///F:/pnet-8.4.7/Azam/Patches/overlays/iol-cmd.py), [apply-fixes.py](file:///F:/pnet-8.4.7/Azam/Patches/apply-fixes.py)
- **8.4.7resolute1 Status:** **UNFIXED** (`32` `config_*.py`/`wrconf_*.py` scripts in stock `8.4.7resolute1` still contain `while ... == -1` expect loops vulnerable to 100% CPU `pexpect.EOF` spins)
- **Applied Fix:** `apply-fixes.py` Step 10 hardens `config_*.py` and `wrconf_*.py` scripts (`while ... == -1`, `while ... in (-1, ...)`, and `TIMEOUT`-only loops) against `pexpect.EOF` 100% CPU spin loops (tracked via `cfgscripts_sig` in `pnet-azam-selfheal`), and hardens `iol-cmd.py` Telnet IAC + pagination handling.

---

## 4. Confirmed Appliance Template, Engine Lifecycle & UI Bugs

### Bug 11: Cisco `ise.yml` Template RAM Sizing (`8192` → `16384` MB) & `+invtsc` / Balloon Tuning
- **Severity:** MEDIUM (Below Cisco's `16384 MB` RAM recommendation; lacks `+invtsc` / `virtio-balloon-pci`)
- **Components:** [optimize-templates.py](file:///F:/pnet-8.4.7/Azam/Patches/scripts/optimize-templates.py), [pnet-qemu-wrapper](file:///F:/pnet-8.4.7/Azam/Patches/overlays/pnet-qemu-wrapper)
- **8.4.7resolute1 Status:** **UNFIXED** (verified directly in extracted `pnetlab-go_8.4.7resolute1_amd64.deb`: both `intel/ise.yml` and `amd/ise.yml` ship `console: telnet`, `cpulimit: 0`, `cpu: 4`, `shutdown: 1`, `qemu_nic: virtio-net-pci`, and `accel=kvm`, **still at `ram: 8192` and omitting `-cpu host`, `+invtsc`, and `virtio-balloon-pci`**)
- **Applied Fix:**
  - `optimize-templates.py` updates `intel/ise.yml` & `amd/ise.yml` to `ram: 16384` and sets `-vga none -nographic -cpu host,+invtsc,migratable=no -device virtio-balloon-pci`.
  - `pnet-qemu-wrapper` injects `-cpu host,+invtsc,migratable=no` at runtime whenever `IS_ISE=1` lacks `-cpu` on x86 KVM.

### Bug 12: SD-WAN Config Script Defects (`config_vtedge.py` `NameError`, `EOF` Loops, & Truncation)
- **Severity:** HIGH (`config_vtedge.py` references undefined `secret` at lines 58 and 94, triggering `NameError`; `EOF` spin loops and `config_c8000vcm.py`/`config_csr1000v.py` handling bugs)
- **Components:** [config_vtedge.py](file:///F:/pnet-8.4.7/Azam/Patches/overlays/config_vtedge.py), [config_c8000vcm.py](file:///F:/pnet-8.4.7/Azam/Patches/overlays/config_c8000vcm.py), [config_csr1000v.py](file:///F:/pnet-8.4.7/Azam/Patches/overlays/config_csr1000v.py)
- **8.4.7resolute1 Status:** **UNFIXED** (`secret` still referenced without initialization in stock `8.4.7resolute1` `config_vtedge.py`)
- **Applied Fix:** Hardened `config_vtedge.py`, `config_c8000vcm.py`, and `config_csr1000v.py` overlays (preserving `RUNNING_FILE`/`get_running`) define `secret = ''` and resolve the `pexpect.EOF` loops, greedy regex truncation, and `commit`/`end` race.

### Bug 14: `pnetlab-execd` Builds Empty `config.iso` for `cvap`
- **Severity:** CRITICAL (Virtual AP PNetLab settings `WLC_IP`, `CAPWAP_VER`, `AP_TYPE`, `RADIO_BASE_MAC`, and `AP_SERIAL` are silently dropped on boot if `apvirtual.env` is not written into `config.iso`)
- **Components:** `/usr/sbin/pnetlab-execd` (`vapPrepare` / `cidataPrepare`), [pnet-qemu-wrapper](file:///F:/pnet-8.4.7/Azam/Patches/overlays/pnet-qemu-wrapper), [test-suite.py](file:///F:/pnet-8.4.7/Azam/Patches/scripts/test-suite.py)
- **8.4.7resolute1 Status:** **UNFIXED** *(Note: `WLC_DHCP_OPT43` does not exist in `pnetlab-execd` — appending `WLC_DHCP_OPT43=1` is an enhancement tracked in `§5.2`.)*
- **Applied Fix:** `pnet-qemu-wrapper` (Pass 3.5) inspects `$PWD/config.iso` whenever `$PWD/apvirtual.env` exists; if `apvirtual.env` is absent from `config.iso`, it appends `WLC_DHCP_OPT43=1` (when unset) and atomically rebuilds `config.iso` with `genisoimage -quiet -volid cidata -joliet -rock`.

### Bug 15: `POST /api/labs/session/nodes/edit` Overwrites `.unl` XML `cluster_host` to `"0"` & Leaves Stale Master Dirs
- **Severity:** HIGH (Editing node attributes resets `cluster_host="2"` back to `"0"` in `.unl` XML while SQLite `cluster_placements` still holds `2`, risking Master OOM if exported/re-imported; migrated nodes also leave stale `/opt/unetlab/tmp/<lid>/<nid>` dirs on Master)
- **Components:** `/usr/sbin/pnetlab-webd` (`nodesedit.WriteDevice` / `EditNode`), [proxy.go](file:///F:/pnet-8.4.7/Azam/eve-pnet/go/internal/proxy/proxy.go) (`OnNodeEditSync`), [sanitize-labs.py](file:///F:/pnet-8.4.7/Azam/Patches/scripts/sanitize-labs.py) (`SANITIZER_VERSION >= 14`)
- **8.4.7resolute1 Status:** **UNFIXED UPSTREAM / FIXED AT PROXY & SANITIZER LAYER**
- **Applied Fix:**
  - When `pnet-extd` fronts `pnetlab-webd`, [proxy.go](file:///F:/pnet-8.4.7/Azam/eve-pnet/go/internal/proxy/proxy.go) (`OnNodeEditSync`) intercepts `POST /api/labs/session/nodes/edit` and `/api/labs/session/cluster/*` and triggers `pnet-sanitize-labs.py` via `systemd-run --no-block --quiet --collect` (outside `pnet-extd`'s `MemoryHigh=48M / MemoryMax=64M` cgroup on `R9-Master`; Satellite unit file lists `32M` while inactive) without stalling request locks.
  - `sanitize-labs.py` (`SANITIZER_VERSION >= 14`, `_get_db_placements()` + `_cleanup_stale_master_placement_dirs()`) queries `/var/lib/pnetlab/db/pnetlab.db` in read-only mode (`mode=ro`, `timeout=1.0`), restores drifted `cluster_host` attributes in active `.unl` files, and removes unheld stopped `/opt/unetlab/tmp/<lab_session>/<node_session>` Master workspace dirs belonging to Satellite-placed nodes.

### Bug 17: Windows Guests Omitting KVM Hyper-V Enlightenments (~32% Idle CPU Burn)
- **Severity:** HIGH (`Corp-PC1` and `Corp-PC2` without per-node `hv_*` options ran with only `-cpu host,+fsgsbase,+invtsc,migratable=no`, pinning `31.4%`–`31.9%` host CPU at idle due to Windows HAL PM-timer/APIC VM-exits; `win10.yml` / `win11.yml` / `winserver.yml` lack `hv_*` enlightenments and several templates retain legacy `qemu_version: 4.1.0`)
- **Components:** [pnet-qemu-wrapper](file:///F:/pnet-8.4.7/Azam/Patches/overlays/pnet-qemu-wrapper), [optimize-templates.py](file:///F:/pnet-8.4.7/Azam/Patches/scripts/optimize-templates.py), [test-suite.py](file:///F:/pnet-8.4.7/Azam/Patches/scripts/test-suite.py)
- **8.4.7resolute1 Status:** **UNFIXED** (Verified in `8.4.7resolute1`: `amd/win.yml`, `{intel,amd}/win10.yml`, `{intel,amd}/win11.yml`, and `{intel,amd}/winserver.yml` still lack `hv_*`; `intel/win.yml` ships `hv_time`/`hv_relaxed` and retains `qemu_version: 4.1.0` alongside `intel/win10.yml` and `intel/winserver.yml`)
- **Applied Fix:**
  - `pnet-qemu-wrapper` `_transform_cpu()` automatically appends `hv_relaxed,hv_spinlocks=0x1fff,hv_vapic,hv_time,hv_vpindex,hv_synic,hv_stimer` whenever `IS_WINDOWS=1` runs on x86 KVM with `-cpu host*` or `-cpu max*` without existing `hv_time`/`hv_relaxed`.
  - `optimize-templates.py` adds `win`, `win10`, and `win11` to `_GRAPHICAL_TUNE_TEMPLATES`, injects Hyper-V enlightenments across all Windows templates (`win`/`win10`/`win11`/`winserver`), and strips legacy `4.1.0` QEMU pins.
  - `sanitize-labs.py` (`SANITIZER_VERSION >= 10`) resolves omitted `console=""` attributes from template YAML defaults (`_get_template_console()`) instead of defaulting to `"telnet"`, preventing Windows/graphical nodes from being rewritten to `-vga none -nographic`.

### Bug 18: `pnetlab-execd` `DockerExec` Runs `/node_shell.sh` Chmod Without `--user 0` on Non-Root Containers
- **Severity:** HIGH (Containers defaulting to a non-root user, e.g., `splunk:9.4` with `User=ansible`, fail `docker exec chmod +x /node_shell.sh`: `Operation not permitted`, `rc=1`)
- **Components:** `/usr/sbin/pnetlab-execd` (`chmod_node_shell` at `0x44a516`), [pnet-docker-wrapper](file:///F:/pnet-8.4.7/Azam/Patches/overlays/pnet-docker-wrapper), [apply-optimizations.sh](file:///F:/pnet-8.4.7/Azam/Patches/apply-optimizations.sh)
- **8.4.7resolute1 Status:** **UNFIXED IN `pnetlab-execd` / FIXED AT RUNTIME BY `pnet-docker-wrapper`**
- **Applied Fix:** [pnet-docker-wrapper](file:///F:/pnet-8.4.7/Azam/Patches/overlays/pnet-docker-wrapper) (`dpkg-divert`ed over `/usr/bin/docker` -> `/usr/bin/docker.real`) intercepts `docker exec` invocations running `chmod` on `/node_shell.sh` without an explicit `-u`/`--user` flag and automatically injects `-u 0` so non-root containers initialize cleanly; upstream `pnetlab-execd` remediation remains tracked in `§6.2`.

### Bug 19: `dockerFamily.Start` (`eth0` Bridge Collision, `mtu: 9000` & Minimal-Container `ip` Dependency)
- **Severity:** HIGH (Containers attached on `docker` `bridge` network fail `guestNameFree`/`netns_move guest="eth0"`: `RTNETLINK answers: File exists`, `rc=254`; minimal images like `splunk:9.4` lack `iproute2`; `device/docker.yml` defaults `mtu: 9000`)
- **Components:** `/usr/sbin/pnetlab-execd`, [pnet-nsenter-wrapper](file:///F:/pnet-8.4.7/Azam/Patches/overlays/pnet-nsenter-wrapper), [pnet-docker-wrapper](file:///F:/pnet-8.4.7/Azam/Patches/overlays/pnet-docker-wrapper), `/opt/unetlab/html/templates/device/docker.yml`, [optimize-templates.py](file:///F:/pnet-8.4.7/Azam/Patches/scripts/optimize-templates.py)
- **8.4.7resolute1 Status:** **UNFIXED IN `pnetlab-execd` / FIXED AT RUNTIME BY WRAPPERS & TEMPLATE HARDENING**
- **Applied Fix:**
  - [pnet-nsenter-wrapper](file:///F:/pnet-8.4.7/Azam/Patches/overlays/pnet-nsenter-wrapper) (`dpkg-divert` `/usr/bin/nsenter -> /usr/bin/nsenter.real`) brings UP `eth0` down before `guestNameFree`'s `ip link set dev eth0 name mgmt*` rename (restoring `UP` on the renamed interface cleanly without `EBUSY`/`File exists`), and strips `-m`/`--mount` when executing `ip` inside minimal containers lacking `/sbin/ip` so host `/usr/sbin/ip` configures the container netns directly.
  - [pnet-docker-wrapper](file:///F:/pnet-8.4.7/Azam/Patches/overlays/pnet-docker-wrapper) falls back to host `nsenter -t <pid> -n` if non-interactive `docker exec <cid> ip ...` exits `126/127` in minimal containers, and `optimize-templates.py` lowers `device/docker.yml` default `mtu` to **`1500`**.

### Bug 20: `pnetlab-execd` Lacks `nodeKillOrphanIol` Parity (`iol_wrapper` / `i86bi_*` Orphan Leaks on Master)
- **Severity:** HIGH (`pnetlab-execd` provides `nodeKillOrphanQemu` only; abnormal stops or `factory/create` teardowns leave stray `iol_wrapper` / `i86bi_*` processes and unheld `vunl*` TAPs on Master)
- **Components:** `/usr/sbin/pnetlab-execd`, [proxy.go](file:///F:/pnet-8.4.7/Azam/eve-pnet/go/internal/proxy/proxy.go) (`OnLabTeardown`), [pnet-sat-orphan-cleanup.py](file:///F:/pnet-8.4.7/Azam/Patches/scripts/pnet-sat-orphan-cleanup.py), [pnet-sat-orphan-cleanup.service](file:///F:/pnet-8.4.7/Azam/Patches/services/pnet-sat-orphan-cleanup.service), [apply-optimizations.sh](file:///F:/pnet-8.4.7/Azam/Patches/apply-optimizations.sh)
- **Applied Fix:**
  - Extended `pnet-sat-orphan-cleanup.py` with `--master-safe` mode (fail-closed read-only SQLite query against `/var/lib/pnetlab/db/pnetlab.db?mode=ro` checking `node_sessions.node_session_running != 0`): only reaps IOL processes (`iol_wrapper`/`i86bi_*`) whose `(lab_session, node_session)` has stopped/vanished and unheld `DOWN` `vunl*` TAPs.
  - [proxy.go](file:///F:/pnet-8.4.7/Azam/eve-pnet/go/internal/proxy/proxy.go) triggers `pnet-sat-orphan-cleanup.py --master-safe --immediate` asynchronously via `systemd-run --no-block` on `2xx` teardown (`nodes/{stop,wipe,delete}`, `factory/destroy`), backed by a `2m` `pnet-sat-orphan-cleanup.timer` sweep (`>=120s` two-sweep confirmation) on both Master and Satellite roles cleanly.

### Bug 21: `pnetlab-webd` `session.LockFile` 25s Contention & Stale `*.lock.flock` Debris
- **Severity:** HIGH (Exclusive per-lab `.lock.flock` acquisition across blocking calls causes 25s HTTP 400 timeouts on `linkstats`/`placements`/`wifi`/`annotations`/`nodes/start` and accumulates zero-byte `*.lock.flock` debris)
- **Components:** `/usr/sbin/pnetlab-webd` (`session.LockFile`), [proxy.go](file:///F:/pnet-8.4.7/Azam/eve-pnet/go/internal/proxy/proxy.go), [sanitize-labs.py](file:///F:/pnet-8.4.7/Azam/Patches/scripts/sanitize-labs.py)
- **Applied Fix:** [proxy.go](file:///F:/pnet-8.4.7/Azam/eve-pnet/go/internal/proxy/proxy.go) eliminates concurrent polling & mutating lock contention via `singleflight` GET coalescing and 64-shard per-session POST serialization; `sanitize-labs.py` (`SANITIZER_VERSION >= 14`) removes aged unlocked zero-byte `*.lock.flock` debris (`>300s`).

### Bug 22: `pnetlab-webd` SQLite `store.Open` `SetMaxOpenConns(8)` (`"sqlite3: database is locked"`)
- **Severity:** HIGH (`store.Open` at `0x4142b6` passes `8` to `SetMaxOpenConns` alongside WAL + `busy_timeout(5000)`, triggering `webauth: session renew failed for "admin": sqlite3: database is locked` under concurrent writer bursts)
- **Components:** `/usr/sbin/pnetlab-webd` (`store.Open`), [patch-webd-sqlite.py](file:///F:/pnet-8.4.7/Azam/Patches/scripts/patch-webd-sqlite.py)
- **8.4.7resolute1 Status:** **UNFIXED UPSTREAM / BINARY-PATCHED BY `patch-webd-sqlite.py`**
- **Applied Fix:** [patch-webd-sqlite.py](file:///F:/pnet-8.4.7/Azam/Patches/scripts/patch-webd-sqlite.py) parses x86-64 `.gopclntab` function boundaries for `pnetlab/go/internal/store.Open`, validates the single `call database/sql.(*DB).SetMaxOpenConns` call site, and atomically patches `mov $8, %ebx` -> `mov $1, %ebx` (`0x4160b7` in `8.4.7resolute1`; `0x4142b7` in `8.4.6`), enforcing single-writer SQLite WAL pool serialization without rebuilding `pnetlab-webd`.

### Bug 23: Cat9Kv Doppler XML `<port_count>` Mismatch (All 6 Scripts) & Missing `shutdown: 1` (`cat9kv*`, `c9800cl`)
- **Severity:** HIGH (All 6 Cat9Kv scripts — `prep_cat9kv.sh` `<port_count>8`, `init_cat9kv.sh` `<port_count>8`, `prep_cat9kvuadp.sh` `<port_count>24`, `init_cat9kvuadp.sh` `<port_count>24`, `prep_cat9kvq200.sh` `<port_count>24`, and `init_cat9kvq200.sh` `<port_count>24` — disagree with `$(seq 1 25)`; `cat9kv`, `cat9kvuadp`, `cat9kvq200`, and `c9800cl` omit `shutdown: 1`)
- **Components:** `/opt/unetlab/config_scripts/{prep,init}_cat9k*.sh`, `/opt/unetlab/html/templates/{intel,amd}/{cat9kv,cat9kvuadp,cat9kvq200,c9800cl}.yml`, [apply-fixes.py](file:///F:/pnet-8.4.7/Azam/Patches/apply-fixes.py), [optimize-templates.py](file:///F:/pnet-8.4.7/Azam/Patches/scripts/optimize-templates.py), [pnet-azam-selfheal](file:///F:/pnet-8.4.7/Azam/Patches/system/pnet-azam-selfheal)
- **8.4.7resolute1 Status:** **UNFIXED** (All 6 scripts still disagree with `25` in `8.4.7resolute1`: `prep_cat9kv.sh` calls `cat9kv_prep 20612 8`, `prep_cat9kvq200.sh` calls `cat9kv_prep 20613 24`, `prep_cat9kvuadp.sh` calls `cat9kv_prep 20612 24`, and `init_cat9k*.sh` inline `<port_count>8` / `<port_count>24`; `cat9kv*` and `c9800cl` still omit `shutdown: 1`)
- **Applied Fix:**
  - `apply-fixes.py` (step 12) enforces `<port_count>25</port_count>` across **all 6** scripts (`prep_cat9kv.sh`, `init_cat9kv.sh`, `prep_cat9kvuadp.sh`, `init_cat9kvuadp.sh`, `prep_cat9kvq200.sh`, `init_cat9kvq200.sh`), verified by `test-suite.py` Test 26.
  - `optimize-templates.py` and `pnet-azam-selfheal` set `shutdown: 1` on `cat9kv`, `cat9kvuadp`, `cat9kvq200`, and `c9800cl`.

### Bug 24: `vios` / `viosl2` Omit `qemu_nic: e1000`, & `asav`/`vios*` Omit `shutdown: 1`
- **Severity:** MEDIUM (`intel/{vios,viosl2}.yml` omit `qemu_nic: e1000`; `vios`/`viosl2`/`asav` lack `shutdown: 1`)
- **Components:** `/opt/unetlab/html/templates/intel/{vios,viosl2,asav}.yml`, [optimize-templates.py](file:///F:/pnet-8.4.7/Azam/Patches/scripts/optimize-templates.py)
- **8.4.7resolute1 Status:** **UNFIXED** (`intel/{vios,viosl2}.yml` still omit `qemu_nic` and `shutdown: 1`; `intel/asav.yml` omits `shutdown: 1`)
- **Applied Fix:** `optimize-templates.py` explicitly sets `qemu_nic: e1000` + `shutdown: 1` on `vios.yml`/`viosl2.yml` and `shutdown: 1` on `asav.yml`.

### Bug 25: `ftd7.yml` `eth_name` Interface Mislabelling (`eth2` Mapped as `G0/2` Instead of `Gi0/0`)
- **Severity:** MEDIUM (`intel/ftd7.yml` still lists `['eth0/mgmt', 'Not in Use']` with `eth_format: G0/{0}`, labeling FTDv's `Gi0/0` data interface `eth2` as `G0/2` while shipping `8.4.6` native `cpu: 4` and `ram: 8192`)
- **Components:** `/opt/unetlab/html/templates/intel/ftd7.yml`, [optimize-templates.py](file:///F:/pnet-8.4.7/Azam/Patches/scripts/optimize-templates.py)
- **8.4.7resolute1 Status:** **UNFIXED** (`eth_name` array still 2 entries with `eth_format: G0/{0}` in `8.4.7resolute1`)
- **Applied Fix:** `optimize-templates.py` (`_set_ftd7_eth_names()`) preserves upstream `8.4.6` `cpu: 4` / `ram: 8192` / `qemu_nic: virtio-net-pci` / `-cpu host` and adds explicit 8-entry PCI-accurate interface labels (`Mgmt0/0 (eth0)`, `Diagnostic0/0 (Unused)`, `Gi0/0 (Data1)` through `Gi0/5 (Data6)`).

### Bug 26: Legacy `8.4.x` IOL NVRAM Script Regexes
- **Severity:** HIGH (`fix_iol_nvram.sh` and `recover_iol_nvram.sh` in `8.4.6` only match legacy `/opt/unetlab/tmp/<pod>/<uuid>/<node_id>/nvram_*` paths and exit `2` on `8.4.x` numeric `/opt/unetlab/tmp/<session>/<node_session>/nvram_*`)
- **Components:** `/opt/unetlab/scripts/fix_iol_nvram.sh`, `/opt/unetlab/scripts/recover_iol_nvram.sh`, [apply-fixes.py](file:///F:/pnet-8.4.7/Azam/Patches/apply-fixes.py)
- **8.4.7resolute1 Status:** **UNFIXED** (`fix_iol_nvram.sh` and `recover_iol_nvram.sh` still match only legacy UUID paths in `8.4.7resolute1`)
- **Applied Fix:** `apply-fixes.py` (step 13) updates `fix_iol_nvram.sh` and `recover_iol_nvram.sh` to handle both `8.4.x` numeric `/opt/unetlab/tmp/<session>/<node_session>/nvram_NNNNN` and legacy UUID paths cleanly.

### Bug 28: Virtual-Switch `virtio-net-pci` TX Checksum Corruption (`Cat9Kv`/`IOL`)
- **Severity:** CRITICAL (QEMU appliances using `virtio-net-pci` with default `VIRTIO_NET_F_CSUM` offload emitted partial TCP checksums `0x8462` across `Cat9Kv`/`IOL`, dropping TCP handshakes — `8.4.6` `pnetlab-execd` only sets `-global virtio-net-pci.guest_csum=off` and related guest RX flags, omitting per-device TX `csum=off,gso=off`)
- **Components:** [pnet-qemu-wrapper](file:///F:/pnet-8.4.7/Azam/Patches/overlays/pnet-qemu-wrapper), [test-suite.py](file:///F:/pnet-8.4.7/Azam/Patches/scripts/test-suite.py)
- **8.4.7resolute1 Status:** **UNFIXED**
- **Applied Fix:** `_maybe_rewrite_nic()` in `pnet-qemu-wrapper` appends `,csum=off,gso=off` to every emitted `virtio-net-pci` device (when `csum=` is absent).

### Bugs 29–34: UI Clipping, ECMP Matching, VLAN Recovery, Parser & Light-Theme Defects (Tests 31–36)
- **Severity:** HIGH / MEDIUM (Cross-theme UI clipping/z-index collisions, ECMP parallel-link label mismatches, stripped VLAN/QinQ tags, IPv6/EOS/FRR parser blind spots, and Light-theme contrast issues on `8.4.6`; companion UX enhancements in the same overlays are excluded here)
- **Components & Applied Fixes (`Azam/Patches/scripts/`):**
  - **Bug 29 — Network Watcher (`patch-network-watcher.py`, Test 31):** Responsive 2-row filter grid, button contrast, and ECMP `e0/0` <-> `Ethernet0/0` normalization (`/* AZAM-PATCH:NW-NORM */`).
  - **Bug 30 — Protocol Inspector (`patch-protocol-inspector.py`, Test 32):** Toolbar clipping fix (`PI-BUG-01`), parallel/ECMP `data-netid` disambiguation (`PI-BUG-02/03`), kernel `PACKET_AUXDATA` VLAN tag recovery, and QinQ/dual-stack IPv6 decode (`PI-BUG-04`).
  - **Bug 31 — Topology Overlays (`patch-topology-overlays.py`, Test 33):** Panel header clearance below top-right controls (`OV-BUG-01`), parallel/ECMP link preservation (`OV-BUG-02`), EOS/FRR/Junos/IPv6 parsing (`OV-BUG-03`), and Light-theme contrast. *(Note: `OV-BUG-04` fresh list load on reopen was resolved upstream in `8.4.7` and removed.)*
  - **Bug 32 — BGP Best-Path Waterfall (`patch-bgp-waterfall.py`, Test 34):** Dual-stack IPv6 prefixes/next-hops in `pnet_bgpparse.py`, EOS/FRR/Confederation parsing, same-neighbor-AS MED/tiebreakers, `.bw-modal` z-index clearance above `100050`, and Light-theme contrast.
  - **Bug 33 — Rack View (`patch-rack-view.py`, Test 35):** `#pnq-rack-panel` z-index/drag-clamp (`RK-BUG-01`), Light/Solarized theme readability (`RK-BUG-02`), multi-vendor `pnet_racklayout.py` classify (`RK-BUG-03`), and per-lab `localStorage` isolation (`RK-BUG-04`).
  - **Bug 34 — Native Panels & Captures (`patch-native-panels.py`, Test 36):** Note `/opt/unetlab/html/console/captures-init.js` is the actual path in `8.4.6`; `pnet_validation_transport.py`'s `0..1472` limit matches standard 1500-byte Ethernet IPv4 MTU (extending it for Jumbo MTU/IPv6 is an enhancement, not a bug).

### Bug 35: Ubuntu 26.04 Python 3.14 Invalid Escape `SyntaxWarning` in Upstream `config_ceos.py` & `config_junosvex.py`
- **Severity:** MEDIUM (Upstream `config_ceos.py` contains 3 unescaped `\$` / `\(` literals and `config_junosvex.py` contains 12 unescaped `\w` regex literals inside double-quoted strings, emitting noisy `SyntaxWarning` diagnostics on every Python 3.14 execution on Ubuntu 26.04)
- **Components:** `/opt/unetlab/config_scripts/config_ceos.py`, `/opt/unetlab/config_scripts/config_junosvex.py`, [apply-fixes.py](file:///F:/pnet-8.4.7/Azam/Patches/apply-fixes.py), [test-suite.py](file:///F:/pnet-8.4.7/Azam/Patches/scripts/test-suite.py)
- **8.4.7resolute1 Status:** **UNFIXED** (`config_ceos.py` still emits `3` and `config_junosvex.py` still emits `12` Python 3.14 `SyntaxWarning`s in `8.4.7resolute1`)
- **Applied Fix:** `apply-fixes.py` (`_normalize_config_script_escapes()`, Step 10) token-safely normalizes invalid escape sequences in non-raw string literals of `config_ceos.py` and `config_junosvex.py` so every config script compiles cleanly under `python3 -W error::SyntaxWarning -m py_compile` (enforced by `test-suite.py` `test_opt18_vios_noshut_and_config_scripts`).

### Bug 39: `init_ceos.sh` Dead `tcp://127.0.0.1:4243` Endpoint & Legacy 3-Segment Docker Naming
- **Severity:** HIGH (`init_ceos.sh` still connects to retired `tcp://127.0.0.1:4243` under `set -euo pipefail`, and both `init_ceos.sh` and `config_ceos.py` build legacy 3-segment container names instead of `8.4.x` `docker<node_session>`)
- **Components:** `/opt/unetlab/config_scripts/init_ceos.sh`, `/opt/unetlab/config_scripts/config_ceos.py`, [apply-fixes.py](file:///F:/pnet-8.4.7/Azam/Patches/apply-fixes.py), [pnet-azam-selfheal](file:///F:/pnet-8.4.7/Azam/Patches/system/pnet-azam-selfheal)
- **8.4.7resolute1 Status:** **UNFIXED** (`init_ceos.sh` still references `tcp://127.0.0.1:4243` and 3-segment naming; `config_ceos.py` still lacks `docker<node_session>` naming)
- **Applied Fix:** `apply-fixes.py` Step 15b patches `init_ceos.sh` to use the local Docker Unix socket and detect `8.4.x` numeric 2-segment paths (`docker<node_session>`) with legacy 3-segment fallback, and Step 15i patches `config_ceos.py` for 2-segment `docker<node_session>` naming and `-i docker_id` forwarding in `config_get()` (tracked in `pnet-azam-selfheal` `cfgscripts_sig`).

### Bug 40: `prep_c8000vcm.sh` Appends `startup-config` After MIME Closing Boundary & Mutates It In Place
- **Severity:** HIGH (`prep_c8000vcm.sh` permanently indents `$CFG` with `sed -i` and appends it *after* `--====================================--` via `\$e cat`, so cloud-init ignores user startup configs)
- **Components:** `/opt/unetlab/config_scripts/prep_c8000vcm.sh`, [apply-fixes.py](file:///F:/pnet-8.4.7/Azam/Patches/apply-fixes.py), [pnet-azam-selfheal](file:///F:/pnet-8.4.7/Azam/Patches/system/pnet-azam-selfheal)
- **8.4.7resolute1 Status:** **UNFIXED** (rewritten onto `prep_lib.sh` in `8.4.7resolute1`, but still runs `sed -i 's/^/  /g' "$CFG"` and `sed -i -e "\$e cat $CFG" "$OUT"`, appending after `--====================================--` and writing `$CFG` back over `startup-config`)
- **Applied Fix:** `apply-fixes.py` Step 15c patches `prep_c8000vcm.sh` (preserving `prep_lib.sh`) to stream indented `startup-config` non-destructively **before** `--====================================--`.

### Bug 42: `ovfstartup.sh` Relative `release_agent` Path, Boot Deletion of `Exports/*`, & `logrotate.d/unetlab` `rotate 0`
- **Severity:** HIGH (`opt/ovf/ovfstartup.sh:335` omits leading `/` on `sys/fs/cgroup/memory/release_agent`; line 144 deletes `/opt/unetlab/data/Exports/*` whenever `OVFSTARTUP_PURGE_LOGS=1` (default when `ovfstartup.conf` is absent); line 251 uses an unquoted `group_fwd_mask` glob; line 284 runs `rm` without `-f`; `/etc/logrotate.d/unetlab` deletes `/opt/unetlab/data/Exports/*.zip` weekly with `rotate 0` and no `su` directive)
- **Components:** `/opt/ovf/ovfstartup.sh`, `/etc/logrotate.d/unetlab`, [apply-fixes.py](file:///F:/pnet-8.4.7/Azam/Patches/apply-fixes.py), [pnet-azam-selfheal](file:///F:/pnet-8.4.7/Azam/Patches/system/pnet-azam-selfheal)
- **8.4.7resolute1 Status:** **UNFIXED** (all 4 `ovfstartup.sh` defects + `logrotate.d/unetlab` `Exports/*.zip` `rotate 0` with `nocreate` confirmed in `8.4.7resolute1`)
- **Applied Fix:** `apply-fixes.py` Step 15e–f fixes the leading `/`, removes `/opt/unetlab/data/Exports/*` from boot cleanup, guards `group_fwd_mask`, adds `rm -f`, and hardens `/etc/logrotate.d/unetlab` (preserving `8.4.7`'s `nocreate`) with `su www-data www-data`, `notifempty`, `maxsize 500M`, `rotate 4`, and `nocompress` (both tracked in `pnet-azam-selfheal` `ovf_sig`).

### Bug 43: `prep_xrd.sh` Duplicate `XR_FIRST_BOOT_CONFIG`, `nicorder.sh`, `pnetlab-netcfg-firstboot.service`, & `pnetlab-go-docker` `postinst`
- **Severity:** HIGH / MEDIUM (`prep_xrd.sh` appends `XR_FIRST_BOOT_CONFIG=/firstboot.cfg` unconditionally; `nicorder.sh` performs unguarded indirect expansion `${!ID_NET_NAME_MAC}`; `pnetlab-netcfg-firstboot.service` orders `After=ovfstartup.service` (nonexistent unit); `pnetlab-go-docker` `postinst` aborts on valid non-object JSON in `/etc/docker/daemon.json`)
- **Components:** `/opt/unetlab/config_scripts/prep_xrd.sh`, `/opt/unetlab/scripts/nicorder.sh`, `pnetlab-netcfg-firstboot.service`, `pnetlab-go-docker` `postinst`, [apply-fixes.py](file:///F:/pnet-8.4.7/Azam/Patches/apply-fixes.py), [pnet-azam-selfheal](file:///F:/pnet-8.4.7/Azam/Patches/system/pnet-azam-selfheal)
- **8.4.7resolute1 Status:** **UNFIXED** *(Missing shebangs on `prep_{cat9kvq200,cat9kvuadp,isrv}.sh` were resolved upstream in `8.4.7resolute1` and removed.)*
- **Applied Fix:** `apply-fixes.py` Step 15g and 15h deduplicate `XR_FIRST_BOOT_CONFIG`, guard `nicorder.sh`, and install a systemd drop-in for `pnetlab-netcfg-firstboot.service` (`After=pnetlab-ovfstartup.service network.target`). `apply-optimizations.sh` refuses overwriting malformed/non-object `/etc/docker/daemon.json`.

### Bug 44: Stock Template Syntax/Flag Defects (`vsrx30/vsrxng` `pclmulqdq`, `cips.yml` Missing KVM, `device/vios.yml` `width: 6,`, `macos*.yml`, `createjundisk.sh`)
- **Severity:** HIGH / MEDIUM (`{intel,amd}/vsrx30.yml` and `amd/vsrxng.yml` omit `+` on `pclmulqdq`; `{intel,amd}/cips.yml` omit `accel=kvm`; `device/vios.yml` contains trailing comma `width: 6,`; `macos*.yml` use deprecated bare `readonly` in `-drive`; `createjundisk.sh` lacks `nbd` check, `partprobe` wait, and cleanup trap)
- **Components:** `/opt/unetlab/html/templates/{intel,amd}/{vsrx30,cips,macos*}.yml`, `amd/vsrxng.yml`, `device/vios.yml`, `/opt/unetlab/scripts/createjundisk.sh`, [optimize-templates.py](file:///F:/pnet-8.4.7/Azam/Patches/scripts/optimize-templates.py), [apply-fixes.py](file:///F:/pnet-8.4.7/Azam/Patches/apply-fixes.py)
- **8.4.7resolute1 Status:** **UNFIXED** *(Note: `intel/vsrxng.yml` already ships `-cpu host` in `8.4.7resolute1`.)*
- **Applied Fix:** `optimize-templates.py` normalizes `pclmulqdq` -> `+pclmulqdq`, appends `,accel=kvm` on `cips.yml`, fixes `device/vios.yml` `width: 6,` -> `width: 6`, and fixes `macos*.yml` `readonly` -> `readonly=on`; `apply-fixes.py` Step 15j hardens `createjundisk.sh` (`nbd` check, `partprobe`, `udevadm settle`, `EXIT` trap). *(Remaining low-severity stock items noted for upstream: duplicate `name`/`description` keys in `device/{vpcs,vpcs-ng}.yml`, deprecated `-nodefconfig` defaults in `device/{vios,qemu,timos*}.yml`, `/opt/ovf/ovfconfig.sh` line 241 `sed -e -e` / line 256 unquoted `rm -rf $FILE` fixed by `apply-fixes.py` §15l, and stale refs in `pnet_info.sh` (`tomcat8`), `pnetlab-node-scope-migrate`, and `opt/unetlab/version` (`6.0.0-103`).)*

### 4.1 Borderline Compatibility Items & Unverified Claims (`Bugs 1, 2, 36`)

These three items are real in the `8.4.7resolute1` payload, but are separated from confirmed bugs because `1–2` are intentional strict validation/security rules (UX/compatibility asks rather than crashes) and `36` requires a live QEMU 10.x test on Ubuntu 26.04:

- **Bug 1 (Legacy `.unl` UUID strict parsing — `Error 20003`):** Confirmed string `"Cannot load lab, invalid XML document (20003)."` at `0xb6ce54` in `pnetlab-webd`. Intentional RFC 4122 `uuid.Parse` validation rejects omitted/empty/numeric `<lab id>` values; mitigated by [sanitize-labs.py](file:///F:/pnet-8.4.7/Azam/Patches/scripts/sanitize-labs.py) injecting UUIDv5 IDs. *Upstream ask:* optionally assign an in-memory UUID for legacy `.unl` imports.
- **Bug 2 (`internal/labname` restrictive allowlists — `Error 60009`):** Confirmed byte-for-byte in `pnetlab-webd`: `NewFolder` (`^[A-Za-z0-9_ -]+\z`, `0xb455cf`), `Browse` (`^[/A-Za-z0-9_ -]*\z`, `0xb46e4b`), `Folder` (`^/[/A-Za-z0-9_ -]*\z`, `0xb48523`), `Name` (`^[A-Za-z0-9_ -]+\.unl\z`, `0xb4cd1e`), and `Secure` (`^[A-Za-z0-9 ._()\[\]+,/-]*\z`, `0xb545d5`). Intentional security allowlist; mitigated by [patch-path-validator.py](file:///F:/pnet-8.4.7/Azam/Patches/scripts/patch-path-validator.py) preserving `HasDots`/`Clean` traversal jailing. *Upstream ask:* consider permitting `.` and `&` safely.
- **Bug 36 (`-device virtio-balloon` on x86_64 without `-pci`):** Confirmed in `{intel,amd}/xrdvr.yml` and `/usr/sbin/pnetlab-execd`. QEMU's `qdev_alias_table` in `qdev-monitor.c` historically maps `virtio-balloon` -> `virtio-balloon-pci` on non-s390x, so verify live on Resolute's QEMU 10.x before treating it as a startup crash. [optimize-templates.py](file:///F:/pnet-8.4.7/Azam/Patches/scripts/optimize-templates.py) and [pnet-qemu-wrapper](file:///F:/pnet-8.4.7/Azam/Patches/overlays/pnet-qemu-wrapper) normalize it to `virtio-balloon-pci` explicitly.

---

## 5. Non-Bug Reference Catalog (Optimizations, Enhancements, Third-Party & Data Issues)

These items are **not** upstream `pnetlab-go 8.4.7resolute1` bugs. They are retained here so operational mitigations and audit history remain separated from `§§2–4`.

### 5.1 Host, Hypervisor & Appliance Optimizations
- **QEMU disk cache & RAM stack *(former `Bug 8`)*:** `pnetlab-execd` uses `cache=writeback` without `MALLOC_ARENA_MAX=2` or an `nxosv9k` `6144 MB` clamp. [pnet-qemu-wrapper](file:///F:/pnet-8.4.7/Azam/Patches/overlays/pnet-qemu-wrapper) applies `cache=none` on disk-backed filesystems (avoiding page-cache double-buffering; note `O_DIRECT` fails on `tmpfs`), `MALLOC_ARENA_MAX=2`, and `6144 MB` clamp as a RAM optimization trade-off.
- **Host kernel/daemon tuning *(former `Bug 9` non-bug portions)*:** `THP=madvise` (intentional KVM practice in `pnetlab-perf-tune.sh`), `pnet-ksm-burst` (upstream already ships static KSM `2000/20ms`, `use_zero_pages=1`, and an idle gate), `ZRAM` (`50%`, `zstd`), `halt_poll_ns=10000` (latency vs idle CPU trade-off), `vfs_cache_pressure=50` / `inotify` / `gc_thresh3`, `pnet-host-tuning` `> 32 GiB` / `size=30%` conservative OOM threshold, Docker `local` vs already-rotated `json-file` (`max-size: 10m`, `max-file: 2`), and LVM `global_filter` for `/dev/nbd*` are host optimizations, not defects.
- **Template resource sizing & NIC/display tuning *(former `Bugs 12, 13, 17, 23, 27, 37`, `Bug 44` fallback note)*:**
  - SD-WAN (`catmanager` `4 vCPU`, `catcontrol`/`catc1k`/`veloorch`/`velogw`/`128T` RAM/vCPU cuts, `vmxnet3`/`e1000` -> `virtio-net-pci`, `-vga std` -> `none`).
  - WLC/AP/WiFi (`c9800cl` `4096 MB / 2 vCPU / cpulimit: 0 / virtio-net-pci`, `cvap`/`cvapvw` `1536 MB`, `wificlient`/`cwificlient` `2048 MB`, stale `qemu_version: 2.12.0`, `ebtables PNETLAB-GW-GUARD` optional hardening).
  - Windows (`win`/`win10` `4/4096` -> `2/2048`), `cat9kv.yml` (`cpulimit: 1`, `-vga std`), `iol`/`i86bi_linux`/`iol2` (`1024 -> 512 MB`), `netdevops` (`4096 -> 2048 MB`), `linux` (`4096 -> 2048 MB`), `asav` (`-display none`), `free-page-reporting=on`, and generic fallback `accel=tcg` in `device/{qemu,vios}.yml` (overridden by `intel/*.yml`).

### 5.2 Enhancements, Feature Requests & Intentional Security/Design Controls
- **ZIP archive caps *(former `Bug 3`)*:** `pnetlab-webd`'s `10,000` record / `64 MiB` entry / `256 MiB` total / `1 GiB` export limits are intentional zip-bomb/DoS defenses. *Caution:* [patch-export-limits.py](file:///F:/pnet-8.4.7/Azam/Patches/scripts/patch-export-limits.py) expanding record/export caps to `0x7fffffff` (`2.14B`) removes the record-count cap.
- **Standalone `:443/:80` socket & `trust_forwarded = no` *(former `Bug 6`)*:** Documented secure default in `etc/pnetlab/webd.conf` (warns that `trust_forwarded = yes` allows local client-IP spoofing). Collisions only arise when fronting `webd` with Apache or `Azam/eve-pnet` `pnet-extd`.
- **Docker template integrity manifest *(former `Bug 27`)*:** `docker-template-manifest.sha256` rejecting edits to `intel/splunk.yml` is an intentional integrity lock.
- **`<svg>` XSS blocklist *(former `Bug 45`)*:** `lab-shell`'s `hW` `"svg"` blocklist and XHTML sanitization are intentional XSS defenses (SOP pure-HTML lab banner migration and `header-guard.js` 3-field editor modal are customizations, not upstream bug fixes).
- **Guarded/intentional OS configs:** `70-eve-*` udev rules (gated by `TEST=="/opt/unetlab/nicorder"` / `TEST=="/opt/unetlab/primary"`, inert unless opted in) and `pnet-token-janitor.service` `ConditionPathExists=/dev/shm/pnet-tokens` (explicitly commented; `tmpfiles.d/pnet-webconsole.conf` creates both token dirs together and `http-tokens` `ExecStart` uses `-`).
- **Feature requests & helper integrations:**
  - `Bug 4`: `#<node_name>` URL fragment for third-party SecureCRT helpers, removing `bk()` padding (which intentionally clears `#pnq-sysmon`/minimap), and relaxing CSS sanitization for `box-shadow`/`box-sizing`.
  - `Bug 5`: hooking `pnet-azam-selfheal`/`eve-pnet-selfheal` into `pnet-satellite-join`.
  - `Bug 10`: auto-injecting `no shutdown` into incomplete IOSv startup configs.
  - `Bug 13`: adding serial `startup-config` push for `c9800cl` in `config_cat9kv.py`.
  - `Bug 14`: adding `WLC_DHCP_OPT43=1` (absent from stock `pnetlab-execd`).
  - `Bug 19` / `Bug 24`: changing `device/docker.yml` `console_2nd: rdp` (UI preference) and `device/vios.yml` `first_nic: ''` (means `'Auto'` / inherit template).
  - `Bugs 29–34`: Quick Bundles, sparklines, PPS↔Kbps toggle, Copy MD/Export JSON, Auto-Group, Maximize, RoCE sibling toolbar, AI Lab Builder, Download PCAP/Stop All, and Jumbo MTU `ping -s 9188` in `pnet_validation_transport.py` (`0..1472` matches standard 1500-byte Ethernet IPv4 MTU).
  - `Bug 43`: adding `*.tar.xz` support to `pnet-host-tuning` `docker_load()`.

### 5.3 Third-Party Vendor Images, User Lab Data & Standard Vendor Behavior
- **Cisco ISE `3.5.0` VirtIO initramfs stall *(former `Bug 11`)*:** Vendor VMware host-only image defect in `Cisco-vISE-300-3.5.0.527.qcow2` (fixed by [fix-ise-virtio.py](file:///F:/pnet-8.4.7/Azam/Patches/scripts/fix-ise-virtio.py)); not a `pnetlab-8.4.6` bug.
- **`splunk:9.4` container image *(former `Bug 27`)*:** Missing `iproute2` and non-root `User=ansible` are third-party container traits (the engine-side defects are tracked under `Bugs 18` and `19`).
- **`winserver-S2012-R2-x64-adcs` missing `NetKVM` *(former `Bug 28`)*:** User Windows Server 2012 R2 image lacking VirtIO drivers (`8.4.6` already mounts `virtio-win-drivers.iso`).
- **IOL L2 `vtp mode transparent` *(former `Bug 26`)*:** Standard Cisco IOS/IOL behavior for storing VLANs in `startup-config`; auto-injecting `vtp mode transparent` silently alters VTP labs.
- **Broken/prefixed icons in 5 user `.unl` labs *(former `Bug 46`)*:** Imported user lab XML data (`01-Cloud-Default.svg` from EVE-NG Pro and `/images/icons/...` prefix); stock `8.4.6` ships both `Cloud.png` and `cloud.png`. *(Note: [pruned-icons.txt](file:///F:/pnet-8.4.7/Azam/Customization/data/pruned-icons.txt) prunes `Cloud.png`, not `cloud.png`.)*

### 5.4 Internal `Azam/` Patch-Stack Items & Packaging Nitpicks
- **`pnet_*.py` library modules without shebangs & `iourc` *(former `Bug 7`)*:** All four `pnet_*.py` files ship `0o644` (non-executable); `pnet_enginedb.py` and `pnet_validation_transport.py` have no `__main__` block and do not need `#!`. `pnetlab-execd` already includes `iolLicenseEnsure` and `CiscoIOUKeygen`.
- **`pnet-lab-sanitizer.path` `.lock` churn *(former `Bug 13`)*:** Bug in `Azam/`'s own systemd path unit, not upstream `8.4.6`.
- **`apply-fixes.py` overlay drift tracking *(former `Bug 16`)*:** Internal patch-infra gap; the `.lock.flock` contention portion of `Bug 16` duplicates `Bug 21`.

### 5.5 Factual Corrections Applied in This Audit
- **`Bug 44` — `Router.png` (False claim removed):** Stock `8.4.6resolute1` ships **both** `/opt/unetlab/html/images/icons/Router.png` and `/opt/unetlab/html/images/icons/router.png` (2,454 bytes each in `data.tar.zst`). *Follow-up:* [optimize-templates.py](file:///F:/pnet-8.4.7/Azam/Patches/scripts/optimize-templates.py#L417-L418) rewrites `Router.png` -> `router.png` unnecessarily.
- **`Bug 44` — `osx.yml` `--machine` (False claim removed):** QEMU parses `-machine` and `--machine` interchangeably.
- **`Bug 13` — `config_cat9kv.py` `Enter your selection:` stall (Stale claim removed):** Upstream `8.4.6` `config_cat9kv.py` already handles `'Enter your selection'` at lines 50 and 324.
- **Counts & metadata corrected:** Header previously claimed `44` bugs (`Bugs 1–44`) while listing `1–46`; `Bug 35` updated from `Python 3.12+` to `Python 3.14` (Resolute's version); `Bug 34` corrected to cite `/opt/unetlab/html/console/captures-init.js`; `Bug 16` deduplicated against `Bug 21`.

---

## 6. Verification Suite & Upstream Remediation Priorities

### 6.1 40-Point Verification Coverage ([test-suite.py](file:///F:/pnet-8.4.7/Azam/Patches/scripts/test-suite.py))
Validates QEMU wrapper & diversions, `vhost_net` + TAP queues, upstream `8.4.7` static KSM + `use_zero_pages=1` + `pnet-ksm-burst`, `pnet-sanitize-labs.py`, ARP neighbor scale, VFS/`swappiness <= 10`, `guacd`, SQLite `www-data` WAL/SHM ownership, Docker `local`/`overlay2`, udev/initramfs cleanliness, `zz-pnetlab-qemu`/KVM/`THP=never`/masks/`host-tune`/dracut, Solution 1 self-healing + `webd`/UI checks, SSH/rrsync hygiene, LVM `/dev/nbd*` isolation, coredump/apport/`ovfstartup`, IOSv `no shutdown` + `config_*.py`/`wrconf_*.py` integrity + Python 3.14 `SyntaxWarning` checks, cluster UI + Master/Satellite orphan cleanup, Cisco ISE VirtIO initramfs + `ise/fmc7/ftd7` templates, SD-WAN optimizations, WLC/AP/WiFi optimizations + lock debounce, Test 21 (`cVAP` empty `config.iso` + `OPT43` self-heal, `cluster_host` DB↔XML sync & overlay parity), Test 22 (Windows KVM Hyper-V enlightenments & `win`/`win10`/`win11`/`winserver` template tuning), Test 23 (`pnet0` `ebtables PNETLAB-GW-GUARD`), Test 24 (`pnq-telemetryd` DB health), Test 25 (`config_*.py` overlay parity), Test 26 (`vios`/`ftd7`/`asav`/`cat9kv`/`cat9kvuadp`/`cat9kvq200`/`c9800cl`/`docker` templates, all 6 `cat9k` XML `<port_count>25</port_count>`, `8.4.x` IOL NVRAM), Test 27 (`sanitizer v11` IOL `vtp mode transparent` + stale `.lock.flock` GC + Master SQLite IOL reaper), Test 28 (`cat9k*`/`asav`/`viosl2`/`iol`/`i86bi_linux`/`xrdvr`/`netdevops`/`linux` templates & wrapper flags), Test 29 (`splunk:9.4` PNetLab image + untouched `splunk.yml` manifest SHA-256), Test 30 (`sanitizer v13` Cert Track XML polish, `winserver -> e1000` & idempotency), **Tests 31–36 (`patch-network-watcher.py`, `patch-protocol-inspector.py`, `patch-topology-overlays.py`, `patch-bgp-waterfall.py`, `patch-rack-view.py`, & `patch-native-panels.py` + `pnet_validation_transport.py`, plus `pnet_routeoverlay.py --test`, `pnet_acldecode.py --selftest`, `pnet_flowstitch.py --selftest`)**, **Test 37 (deep-analysis P0/P1 security, orphan-cleanup cycle, overlay bus, BGP/OSPF/Rack parser, and `fwupd-refresh.timer` mask regressions)**, **Test 38 (`sanitize-labs.py` v18+ SOP pure-HTML lab headings, `lab-shell` allowlist, zero-SVG gate, `header-guard.js` zero-`innerHTML`, & user-edit idempotency guard)**, **Test 39 (`sanitize-labs.py` v19+ icon alias/prefix/case normalization & zero broken/missing/prefixed node or network icons across all labs)**, and **Test 40 (`test_opt41_redesigned_lab_ip_cards_hygiene`, Enriched Lab IP Card Hygiene & Legacy Report — Phase 5)**. Companion suites cover `Azam/Customization` ([test-azam-skins.py](file:///F:/pnet-8.4.7/Azam/Customization/scripts/test-azam-skins.py)) and `Azam/eve-pnet` ([test-eve-pnet.py](file:///F:/pnet-8.4.7/Azam/eve-pnet/test-eve-pnet.py)), all runnable on live VMs via `sudo bash Azam/Patches/apply-fixes.sh --verify-all`.

### 6.2 Upstream Remediation Roadmap for Core Developers
1. **Fix `pnetlab-execd` `vapPrepare`/`cidataPrepare` (`Bug 14`):** write `apvirtual.env` inside the `cidata` `config.iso` rather than leaving it empty.
2. **Fix `pnetlab-webd` `nodesedit`, `unl.LockFileCtx`, & `store.Open` (`Bugs 15, 21, 22`):** preserve XML `cluster_host` during `POST /api/labs/session/nodes/edit`, purge moved-node runtime dirs cleanly, set `SetMaxOpenConns(1)` on SQLite WAL pool, release `.lock.flock` before awaiting Satellite RPCs, and use shared read locks (`RLock`) for UI refreshes.
3. **Fix `pnetlab-execd` Docker, QEMU & IOL Lifecycle (`Bugs 18, 19, 20, 28`):** pass `--user 0` on `/node_shell.sh` `chmod`, skip `veth_attach`/`netns_move guest="eth0"` on Docker `bridge` network or missing `ip`, implement `nodeKillOrphanIol`, and set per-device TX `csum=off,gso=off` on `virtio-net-pci` if confirmed to affect Cat9Kv/IOL.
4. **Fix `.deb` Config Scripts, Templates, Installer & Host Packaging Hygiene (`Bugs 9, 10, 11, 12, 17, 23–26, 35, 39–40, 42–44`, `AUD-A-004..006`, `ovfconfig.sh`):** guard `ovfstartup.sh` cgroup v1 `release_agent` writes + leading `/` + `Exports/*` wipe, fix `/opt/ovf/ovfconfig.sh` (`sed -i -e` + quoted `rm -f -- "$FILE"`), harden `logrotate.d/unetlab` (`su`, `rotate 4`), guard `config_*.py`/`wrconf_*.py` `pexpect.EOF` loops, define `secret` in `config_vtedge.py`, escape Python 3.14 regex literals in `config_ceos.py`/`config_junosvex.py`, fix `init_ceos.sh`/`config_ceos.py` Docker socket & 2-segment naming, fix `prep_c8000vcm.sh` MIME boundary, fix `prep_xrd.sh`/`nicorder.sh`/`createjundisk.sh`, fix `<port_count>25</port_count>` in all 6 `cat9k*.sh` scripts, fix `8.4.x` `fix_iol_nvram.sh`/`recover_iol_nvram.sh`, fix `pnetlab-netcfg-firstboot.service` `After=` & `pnetlab-go-docker` `postinst` non-object JSON check, fix `ise.yml` (`-cpu host`, `ram: 16384`, `+invtsc`, `virtio-balloon-pci`), Windows `hv_*`, `vios`/`viosl2` `qemu_nic`, `cat9kv*`/`c9800cl`/`asav` `shutdown: 1`, `ftd7.yml`, `vsrx30`/`amd/vsrxng` (`+pclmulqdq`), `cips.yml` (`accel=kvm`), `device/vios.yml` (`width: 6`), `device/{vpcs,vpcs-ng}.yml`, `macos*.yml` (`readonly=on`), `pnet_info.sh` (`tomcat8`), and `install-pnetlab-8.4.7-resolute.sh` (`mkdir -p /etc/cloud/cloud.cfg.d`, `set -euo pipefail` guards, parallel `docker load` spinner race).
5. **Fix UI & `lab-shell` Bugs (`Bugs 4, 29–34`):** preserve `.measured` across node refreshes when `onlyRenderVisibleElements=true` and fix clipping/z-index/ECMP/VLAN/parser/light-theme bugs in the native panels.
6. **Optional Compatibility & Verification Items (`§4.1` — `Bugs 1, 2, 36`):** consider tolerating legacy non-UUID `<lab id>` and allowing `.`/`&` in `internal/labname`, and verify `-device virtio-balloon` live on Resolute's QEMU 10.x (replace with `virtio-balloon-pci` if rejected).

---

## 7. `eve-pnet` `1.3.3`–`1.3.6`, Themes, Host Hardening, Local CA & Encrypted DR Backups

### 7.1 Server-Authoritative UI Persistence (`v1.3.3-8.4.6` & `v1.3.4-8.4.6`)
Settings that previously lived only in browser `localStorage` (lost in Private Browsing, new devices, or cleared caches) are now persisted server-side in `/opt/unetlab/data/eve-pnet/` and hydrated automatically on every browser session:

| Endpoint | Store File | Scope & Auth | Persisted Fields |
| :--- | :--- | :--- | :--- |
| `GET`/`POST /api/ext/studio-skin` | `studio-skin.json` | Global (`GET` public/HTML `<head>` meta injection; `POST` admin-only) | `skin`, `explicit`, `updated_by`, `updated_at` (`InjectStudioSkinMeta` writes strictly inside `<head>...</head>` right after opening `<head>` for zero-FOUC first paint; `install-azam-skins.py --default-skin` stays in sync when `root == "/"`) |
| `GET`/`POST /api/ext/ui-prefs` | `ui-prefs.json` | Per-user (`requireUser`, max `256` users, `32 KiB`/user, `0640` atomic writes) | `split_mode`, `split_ratios` (clamped `20..80`), `theme_mode`, `hud_enabled`, `hud_delay` (`0`/`80`/`200`), `nw_docked`, `nw_unit` (`pps`/`kbps`), `nw_idle_min` (`0`/`5`/`15`), `nw_profiles` (max `20` profiles × `6` items, name `<= 48` chars) |
| `GET`/`POST /api/ext/lab-ui` | `lab-ui/<lab_uuid>.json` | Shared per-lab (`GET` `allowReadonly=true`; `POST` `requireUnlockedLabEdit(false)` blocks readonly & locked labs; `64 KiB`/lab) | `link_pins` (no `omitempty` — unset is `null`, explicitly cleared is `[]` to prevent stale `localStorage` pin resurrection), `rack_map` (max `512` keys), `rack_extra` (max `128` items) |

Client hardening in `1.3.4-8.4.6`:
- `loader.js`, `pnetlab-network-watcher-enhancements.js`, and `pnetlab-rack-view-enhancements.js` flush pending `250ms` debounced writes on `pagehide` and hidden `visibilitychange` with `keepalive: true` (when payload `<= 60000` bytes).
- `fetchUserPrefs()` clears its cached promise on `!res.ok`/network failure so callers retry; `split-workspace.js` hydrates `split_ratios` even when `?split=` or `?nodes=` is present.
- `pnetlab-rack-view-enhancements.js` wraps both `Storage.prototype.setItem` and `removeItem`, guards writes by active `labScopeSuffix()`, waits for `hasResolvedLabScope()`, and refreshes from server (throttled `2s`) on `#pnq-rack-panel` open.
- `pnetlab-network-watcher-enhancements.js` replaces `window.prompt()` with an inline Save/Load/Del/JSON profile bar, retries transient GET errors, and reports server errors instead of optimistic save messages.
- `pnetlab-azam-skins.js` dynamically updates `.azam-studio-badge` inside `syncThemeCards()`.

### 7.2 Host Hardening (`Azam/Patches/scripts/harden-host.sh`)
> **Important:** Do **not** install `ufw` on PNetLab `8.4.6` — `ufw` breaks `iptables-persistent` required by `pnetlab-go`. Use `azam-firewall.service` (`AZAM-INPUT`/`AZAM-INPUT6`) instead.

- Refuses to disable SSH password auth if `/root/.ssh/authorized_keys` is empty; validates `--lan-cidr` (IPv4 CIDR) and `--master-ip` (IPv4).
- Applies global key-only SSH (`/etc/ssh/sshd_config.d/01-azamlabs-hardening.conf`), runs `sshd -t`, and runs `systemctl enable` + `restart azam-firewall.service` (re-runs apply updated rules immediately).
- Optional `--allow-lan-password` (commit `e6f7e98`): keeps `01-azamlabs-hardening.conf` strictly key-only globally while managing a `# AZAM-LAN-PASSWORD-BEGIN/END` `Match Address <LAN_CIDR>` block (`PermitRootLogin yes`, `PasswordAuthentication yes`, `KbdInteractiveAuthentication yes`) at the **end** of `/etc/ssh/sshd_config` (after `Include` and `Subsystem sftp`) with `sshd -t` backup/rollback safety.
- `--role master` allows LAN `22,80,443,8212:8214/tcp`, `4789,51820/udp`, `30000:65535/tcp`; `--role satellite --master-ip <ip>` replaces `8212:8214` with `<master-ip> -> 9050/tcp`.
- `--install-backup` installs `/usr/local/sbin/pnet-backup` + daily `pnet-backup.timer`.
- `--check` verifies `azam-firewall.service`, `iptables -C INPUT -j AZAM-INPUT`, `ip6tables -C INPUT -j AZAM-INPUT6`, effective non-LAN `sshd -T` (`PasswordAuthentication no`, `PermitRootLogin` restricted, `subsystem sftp` active), LAN password rules when `--allow-lan-password` is passed, and (with `--install-backup`) `pnet-backup.timer`.

### 7.3 Local Root CA & SAN Leaf Certs (`Azam/Patches/scripts/gen-local-ca.sh`)
- Validates `--host-ip`, `--name`, and optional `--extra-dns`; sets `umask 077` and `0600` on `azamlabs-root-ca.key`.
- Creates/reuses `AzamLabs Local Root CA` (RSA-4096, 10-year validity) in `/root/azamlabs-ca/` and issues 825-day SAN leaf certs (`IP:<host-ip>,IP:127.0.0.1,DNS:pnetlab,DNS:localhost`).
- `--install` backs up original certs once to `/etc/pnetlab/tls/backup-orig/`, installs `0644`/`0640` (`root:ssl-cert`), and registers the Root CA with `update-ca-certificates`. *(Cluster mTLS `:9050` uses a separate cert and is untouched.)*
- On client browsers: import `azamlabs-root-ca.crt` into the OS Root trust store (`Cert:\CurrentUser\Root` on Windows); for Firefox, add `user_pref("security.enterprise_roots.enabled", true);` to `user.js`.

### 7.4 Encrypted DR Backups (`Azam/Patches/scripts/pnet-backup.sh`)
- Backs up WAL-safe `pnetlab.db` (`pnetlab-ctl db backup`), `opt/unetlab/labs`, `opt/unetlab/data/eve-pnet`, `opt/unetlab/data/branding`, `etc/pnetlab/{cluster,tls,azam-skin.conf,backup-encrypt.crt}`, `etc/default/pnet-backup`, `root/azamlabs-ca`, `usr/local/sbin/azam-firewall`, `etc/systemd/system/azam-firewall.service`, and `etc/ssh/sshd_config.d/01-azamlabs-hardening.conf`.
- Reads optional `/etc/default/pnet-backup` (commit `38a4139`):
  - **Asymmetric CMS (recommended — zero decryption key on VM):**
    ```bash
    PNET_BACKUP_PUBCERT=/etc/pnetlab/backup-encrypt.crt
    PNET_BACKUP_REQUIRE_ENCRYPT=1
    ```
    Streams `tar -czf -` directly into `openssl cms -encrypt -stream -binary -aes256 -outform DER` → `pnet-backup-<TS>.tar.gz.cms` (`0600`; plaintext archive never touches disk).
  - **Symmetric fallback:** `PNET_BACKUP_PASS_FILE=/etc/pnetlab/backup.pass` (`openssl enc -aes-256-cbc -pbkdf2 -iter 600000 -salt` → `.tar.gz.enc`).
  - `PNET_BACKUP_REQUIRE_ENCRYPT=1` fails closed if neither method is configured/readable; unencrypted runs print a warning whenever `azamlabs-root-ca.key` exists.
  - Retention (`PNET_BACKUP_DAYS`, default `14`) prunes `*.tar.gz`, `*.tar.gz.cms`, and `*.tar.gz.enc` only after the new backup succeeds.
- **Decrypt commands:**
  ```bash
  # CMS (off-host private key)
  openssl cms -decrypt -binary -inform DER -in pnet-backup-<TS>.tar.gz.cms -inkey azamlabs_backup_decrypt.key -out pnet-backup.tar.gz
  # PBKDF2 symmetric
  openssl enc -d -aes-256-cbc -pbkdf2 -iter 600000 -in pnet-backup-<TS>.tar.gz.enc -pass file:backup.pass -out pnet-backup.tar.gz
  ```
- **Live R9-Master status:** RSA-4096 decryption key stored exclusively off-host on Windows at `C:\Users\azamb\.ssh\azamlabs_backup_decrypt.key` (ACL restricted to current user); verified cross-version decryption (`OpenSSL 4.1.0` decrypting `OpenSSL 3.5.5` CMS stream, `1,919` entries, all 13 DR paths intact); off-host copy stored at `C:\Users\azamb\pnet-backups\`; prior plaintext tarballs removed from `/root/backups/`.

### 7.5 Theme Suite (`v1.3.5-8.4.6` & `v1.3.6-8.4.6`, Historical Baseline)
*(Current `8.4.7` state: `Azam/Customization` ships **7 dark Studio skins** — `obsidian-linear`, `cobalt-synth`, `oled-steel` (renamed from `titanium-oled`), `violet-cyber`, `crimson-ops`, `amber-forge`, `acid-matrix` — alongside **10 visible built-in default themes** (`harbor-blue`, `mocha-dune`, and `titanium-oled` added upstream; `mint-teal` hidden); `Azam/eve-pnet/ui/loader.js` uses `version: 'evepnet203'` and `ext.css?v=evepnet203`, `api-docs-nav.js?v=evepnet202`, and `LoaderTag` / remaining modules `?v=evepnet201`.)*
- **8 Dark Azam Studio Skins (`v1.3.5-8.4.6`, `8f103a7`):**
  - Enhanced S1–S5 (`crimson-ops`, `amber-forge`, `violet-cyber`, `oceanic-jade` shifted to ocean aqua-cyan `#22d3ee` / `#06b6d4` `7.32:1` AAA, `mocha-dune`) to WCAG 2.1 AA/AAA (`4.70:1`–`19.90:1` across body, muted, rest button, and hover button).
  - Added S6–S8 (note: `v1.3.5` originally had 8 skins including `oceanic-jade`/`mocha-dune`/`titanium-oled`; in `8.4.7`, the 7-skin set renames `titanium-oled` → `oled-steel` (**OLED Steel**) in both UI and `proxy.go` `validStudioSkins` / rebuilt `bin/pnet-extd` to avoid colliding with upstream `8.4.7`'s built-in `titanium-oled` theme). Zero light-mode Studio skins.
  - Shared static chrome polish strictly under `html[data-azam-skin]` (zero blur, zero workspace animations): card top-edge bevels, single-glow `:focus-visible` (excluding `checkbox`/`radio`/`range`/`color`/`file`), tables, modals, scrollbars, `::selection`, status tokens, `#ep-split-toolbar` active hover, and 5-chip palette strips on Studio cards only.
  - Fixed `persistServerSkin()` in `pnetlab-azam-skins.js` to sync the live `<meta name="azam-default-skin">` element with a monotonic `persistSeq` race guard; updated `proxy.go` `validStudioSkins`, `install-azam-skins.py` `VALID_SKINS`, and `test-azam-skins.py` `SKINS` (plus explicit `--dry` checks for `pnetlab-default-themes.{css,js}`).
- **8 Built-in Default Themes & `/login/` Polish (`v1.3.6-8.4.6`, `69f7cae`):**
  - Delivered via APT-upgrade-safe overlays `pnetlab-default-themes.{css,js}` strictly scoped to `html:not([data-azam-skin])` (zero upstream CSS edits, zero Studio overlap, managed by `install-azam-skins.py` + `99-azam-customization-skins` APT hook + `--rollback`).
  - `/login/` fixes: per-profile `<select>` chevron SVGs, pure solid `#000000`/`#ffffff` backgrounds on `high-contrast`/`high-contrast-light` (`2px` card/alert borders, `background-attachment: scroll`), `color-mix` `.btn-spin` and `.alert`, explicit `dark` block, Nord Frost `#88c0d0` (`6.24:1` on `#2e3440`), stripped `backdrop-filter: blur(18px/22px)` on `macos-26-dark`, static circular portrait badge, password eye toggle, segmented `Default | HTML5` control, and cross-tab `storage`/`azam:skin-change` reload guard.
  - `Azam/eve-pnet/ui/ext.css` synced across all 8 default profiles: transparent `#eve-pnet-main-pill` inside `.topbar` (`1120px` dock breakpoint), `solarized-light` muted `#526870` (`5.45:1` vs old `2.93:1`), `--ep-border-accent`/`--ep-hud-if-bg`/`--ep-hud-if-fg` on extended profiles, `[data-ep-theme="dark"]`-scoped `high-contrast`, unified `?v=evepnet201` asset cache tag (`CB-014`, commit `3b090dc`; `window.__evePnetLoader.version` in `ui/loader.js` is `'evepnet200'`).

### 7.6 `eve-pnet` 8 Solo-Lab Bug Fixes & Live Status (`2.1.4-8.4.6`, Jan 1, 2027)
*(Historical `8.4.6` snapshot; on `8.4.7`, `eve-pnet` is at `2.1.4-8.4.7` with `90` manifest entries and `evepnet203` — see `§8` for live `8.4.7` cluster verification.)*
Scoped to solo, LAN-only home-lab day-to-day stability and functional defects (multi-user security items `CB-001`, `CB-002`, and `FB-007` are intentionally out of scope). Implemented in commits `3b090dc` and `0c54d90`, rebuilt (`bin/pnet-extd` `SHA-256: 9eecb78ece18316b`, manifest `93/93`), backed up at `/root/backups/pre-8bugs-20270101/`, and deployed to `R9-Master` (`192.168.1.23`, `MemoryHigh=48M / MemoryMax=64M`, `NRestarts=0`, `test-eve-pnet.py --live` **PASS** at `14.56 MiB` RSS, zero drift after refreshing stale staged `ui/ext.css`). `Satellite 1` (`192.168.1.18`) verified untouched (`pnet-extd` inactive, `pnet-airmesh`/`pnetlab-webd`/`pnetlab-execd` active, `apply-eve-pnet.py --check` OK).

| ID | Area & Fix Summary | Live Status (`R9-Master`) |
|---|---|---|
| `CB-003` | `consolemux.go`: added `done` chan + `doneOnce` + `markDone()` to eliminate send-on-closed-channel panic; monotonic `<base>-dup-<seq>` IDs | **PENDING** (booted node / `-race`) — 0 panics in `journalctl`; 0 running nodes, no `go` on VM, no GCC on Windows for `go test -race` |
| `CB-004` | `packet_capture_linux.go` + `packet_flow.go`: reject leading `-` flags, compile with `tcpdump -ddd -y EN10MB -- <expr>` first (24B `DLT_EN10MB` empty pcap header fallback), remove silent unfiltered fallback, return HTTP 400 on compile error | **PASS** (BPF/reject/fail-closed) / **PENDING** (live TAP BGP/OSPF traffic) — live `tcpdump 4.99.6` / `libpcap 1.10.6` probe confirmed `ldh [12]`/`ldh [54]` Ethernet offsets (note: `-r /dev/null` fails with `truncated dump file`, old `-i any` emitted 20B `SLL2` offsets +6B off) |
| `CB-008` | `device_tables.go`: remove `&& !configMode` for `enable` escalation at `Router>`; add `Port` to `pushedNodeRevert` and `iosLoggingHostLine(ip, port)` | **PENDING** (booted IOS node) — 0 running lab nodes currently |
| `CB-010` | `clirunner.go`: add `execConfigBatch()` for `mode="config"` (single subscription/lock, `ConfigEnter`, `do ` prefix, multi-line `ConfigExit` split on `\n`) | **PENDING** (booted router) — 0 running lab nodes currently |
| `CB-012` | `apiv2.go` + `pat.go`: bound `s.idemp` (`512` entries, `64 KiB` max body, expiry/oldest eviction); 5s async `flushLoop()`, `Flush()`, `Close()` wired in `apiv2.Service.Close()` | **PASS** — 600 unique POSTs in `1.09s` (all `200`), newest replayed, oldest evicted, `MemoryCurrent` `6.13 → 8.05 MiB` (`NRestarts=0`), async 5s flush & SIGTERM flush (`AUDIT_COUNT: 607`) verified; clean `{}` files restored |
| `CB-014` | Unified all `21` files referencing `?v=evepnet*` to `?v=evepnet201` (incl. `proxy.go` `LoaderTag` and E2E tests) | **PASS** (assets) / **PENDING** (browser UI) — `/` & `/main/` inject `?v=evepnet201`, `18/18` `/ext/*` files HTTP `200` with single tag; no Chrome/Playwright on VM |
| `FB-005` | `ui/main-ext/tokens-v2.js`: `ep-main-pill` → `ep-pillbar`, appended directly to `document.body` | **PASS** (asset) / **PENDING** (browser UI) — live HTTPS asset verified; incognito `/main/#/tokens` visual check pending |
| `FB-006` | `ui/lab-ext/wireless-studio.js`: read `lk.channel_width_mhz \|\| lk.width_mhz \|\| model.channel_width_mhz` | **PASS** (asset) / **PENDING** (wireless lab UI) — live HTTPS asset verified; live per-AP override check pending |

### 7.7 Fresh-VM Bootstrap Order
1. Install PNetLab `8.4.7` (`sudo bash install-pnetlab-8.4.7-resolute.sh`, which runs `Azam/Patches/apply-fixes.sh`, `install-azam-skins.py --apply`, and `apply-eve-pnet.sh` automatically in sidecar mode) + OS updates.
2. When applying layers manually: `bash Azam/Patches/apply-fixes.sh`, then `python3 Azam/Customization/scripts/install-azam-skins.py --apply` *(auto-skipped on `role = satellite`)*, then `bash Azam/eve-pnet/apply-eve-pnet.sh` *(sidecar mode; `--satellite` on satellites)*.
3. Install SSH key in `/root/.ssh/authorized_keys`, then run `harden-host.sh --role master --lan-cidr <CIDR> --install-backup` (or `--role satellite --master-ip <MASTER_IP>`).
4. Run `gen-local-ca.sh --host-ip <IP> --name <role> --install` (reuse Master's `/root/azamlabs-ca/` when signing Satellite leaf certs).
5. On Master, place **only** the public backup encryption cert at `/etc/pnetlab/backup-encrypt.crt`, configure `/etc/default/pnet-backup` (`PNET_BACKUP_PUBCERT`, `PNET_BACKUP_REQUIRE_ENCRYPT=1`), and run `/usr/local/sbin/pnet-backup` once to verify.
6. Verify with: `apply-fixes.py --host-only --check`, `install-azam-skins.py --check`, `apply-eve-pnet.sh --check`, `harden-host.sh --check`, `test-azam-skins.py`, `test-eve-pnet.py`, and `python3 Azam/Patches/scripts/test-suite.py`.

---

## 8. `8.4.7` `Azam/Patches` Cleanup, `3d` Bug Fixes & Live Cluster Verification (`e989d14`)

### 8.1 Pass 1–3 Cleanup Summary (`83` → `80` files; `81` total with `README.md`, zero drift)
- **Pass 1 (`463d038`, `21 files, +84/-4035`):** Removed dead `apache2` checks (`apply-fixes.py`, `test-suite.py`), legacy `8.4.6` branches (`patch-bgp-waterfall.py`, `patch-deco-styles.py`), stale `8.4.6`/`7+7` unit & comment text (`5` `pnet-*.service` units, `99-pnetlab-qemu.conf`, `pnet-ksm-burst.py`, `test-suite.py`, `patch-manifest.json`), legacy 3-level tmp layout (`compact-overlays.py`), dead `LEGACY_BACKUP` (`patch-path-validator.py`), `3` unreferenced one-off scripts (`build-dccor-v12-curriculum.py`, `dccor_curriculum_data.py`, `upgrade-nexus-labs.py`), misleading `"FIXED": "[UPSTREAM RESOLVED]"` label (now `[ALREADY PATCHED]`), and upstream-resolved branches (`PI-ECMP`, `OV-BUG-04`, `INSTALLER_LOG_NAME`, `INSTALLER_NAT0_POSTUP`).
- **Pass 2 (`a10a6b2`, `7 files, +49/-490`):** Fixed `/etc/logrotate.d/unetlab` `8.4.7` `nocreate` anchor (`B-FIX`), removed dead `8.4.6` `prep_c8000vcm.sh` rewrite, dropped legacy 3-level UUID regex from `fix_iol_nvram.sh` & `recover_iol_nvram.sh`, simplified `init_ceos.sh` to `docker$(basename "$path")`, cleaned stale Apache/manifest/`setup-zram.sh:150` wording, aligned `CACHE_VERSION`/docstrings to `?v=azam-<sha8>`, removed date suffix from `patch-svg-opacity.py` `BACKUP_SUFFIX` (`.bak-svg-opacity`), and deleted unwired `scripts/benchmark-live.py`. Kept `apply-optimizations.sh` defensive guards (`P2-8`) and role parity on `/opt/unetlab/html/` (`P2-10`).
- **Pass 3 Audit Confirmation:** Verified all `80` files against live `.orig` backups, staged `/usr/local/lib/pnet-azam-patches` (`EXTRA_IN_STAGE: []`, `DRIFT_STAGE: []`), `9/9` `system/*` files, `11/11` active `services/*` files, `7/7` `config_*.py` overlays, `iol-cmd.py`, and `12/12` `patch-manifest.json` entries. Confirmed **zero** remaining outdated or upstream-resolved items. Also confirmed `pnetlab-webd` applies all `3` binary patchers via `4` distinct SHA-256 stages (`5bb3f04a...` stock → `d98cc61d...` → `0e81d25a...` → `d23c0e91...` live on both VMs) and `devices.json` TinyLinux mojibake (`\u00e2\u20ac\u201d`) plus `pnetlab-netcfg-firstboot.service` (`After=ovfstartup.service`, nonexistent unit) are still present in stock `8.4.7`.

### 8.2 Live `3d` Bugs Discovered & Fixed (`1dfcfd7`, `1dcf044`, `e989d14`)

| Commit | Severity | Bug & Fix Added to `Azam/Patches` |
| :--- | :--- | :--- |
| **`a10a6b2`** | **Medium** | `/etc/logrotate.d/unetlab` silently skipped because `8.4.7` added `nocreate` inside `Exports/*.zip` (leaving `rotate 0` weekly deletion). Updated `apply-fixes.py` §15f to match and preserve `nocreate` with `su www-data www-data`, `maxsize 500M`, `notifempty`, `rotate 4`, `nocompress`. |
| **`1dfcfd7`** | **Critical** | `pnet_routeoverlay.py` **`trace_bgp()` crashed** (`ValueError: expected 2, got 3`) + `6` BGP regressions because `patch-topology-overlays.py` overwrote stock `8.4.7`'s `edge_idx` 3-tuple `trace_bgp()` with an `8.4.6` body. Preserved stock `8.4.7` `trace_bgp()` with `.orig` auto-repair (`OV-PY-V2`). |
| **`1dcf044`** | **Critical** | `pnet_routeoverlay.py` **`trace_eigrp()` crashed** (`TypeError: unhashable type: 'list'`) from the same `8.4.6` overwrite. Preserved stock `8.4.7` `trace_eigrp()` (`_peer_link` / `lb_edges`) with `.orig` auto-repair (`OV-PY-V3`). |
| **`1dfcfd7`** | **High** | `test-suite.py` passed `40/40` while `pnet_routeoverlay.py --test` crashed. Added `pnet_routeoverlay.py --test`, `pnet_acldecode.py --selftest`, and `pnet_flowstitch.py --selftest` (`stdin=DEVNULL`) into Opt 32/33. |
| **`1dfcfd7`** | **Medium** | `overlays/config_cat9kv.py` left `pexpect.EOF` uncaught in `confirm_prompt`, `apply_saved`, `drain`, and login exec check. Added `pexpect.EOF` handling so disconnected consoles exit cleanly. |
| **`1dfcfd7`** | **Low–Med** | Stock `8.4.7` `/opt/ovf/ovfconfig.sh` had broken `sed -e -e` (missing `-i`) and unquoted `rm -rf $FILE`. Added `apply-fixes.py` §15l (`sed -i -e` + `rm -f -- "$FILE"`). |
| **`e989d14`** | **Critical** | Satellite 1 `R2` IOL boot failed silently (`iol_wrapper ERR: ... is not executable`; API still reported `200`/`status=2`) because synced `/opt/unetlab/addons/iol/bin/*.bin` were `0644`. Added `apply-fixes.py` §14b to check/enforce `0755` on all IOL `.bin` images across Master & Satellite. |

### 8.3 Live Master + Satellite 1 Verification Matrix (`HEAD = e989d14`)

| Check | Master (`192.168.1.23`) | Satellite 1 (`192.168.1.18`) |
| :--- | :--- | :--- |
| `apply-fixes.py --host-only --check` | `0` (`28/28`, `0` warn) | `0` (`28/28`, `0` warn) |
| `apply-optimizations.sh --check` / `apply-eve-pnet.sh --check` | `0` / `0` | `0` / `0` |
| `pnetlab-webd` SHA-256 / SQLite `integrity_check` | `d23c0e91...` / `ok` (`wal`) | `d23c0e91...` / `ok` (`wal`) |
| `pnet_routeoverlay.py --test` / `bgpparse` / `acldecode` / `flowstitch` | `PASS` / `0 fail` / `PASS (9)` / `PASS (7)` | `PASS` / `0 fail` / `PASS (9)` / `PASS (7)` |
| Python/Shell syntax (`/opt/unetlab/{scripts,config_scripts}`, `/opt/ovf`) | `0` err / `0` warn | Clean |
| `test-suite.py` / Core Services / `cluster/api.php?action=status` | `40/40` / `8/8` active / `online` | *(Master-only)* / `8/8` active / `online` |
| Live Multi-Node IOL (`R1` Master ↔ `R2` Sat 1) | `status=2`, console `OK 19B` (`R1`) | `status=2`, console `OK 19B` (`R2`) |
| Live Cross-Host Alpine QEMU VXLAN Ping (`A1` ↔ `A2`, `vx2_1` `mtu 1450`) | `4/4`, `0%` loss, avg `8.785 ms` | `4/4`, `0%` loss, avg `6.772 ms` |
| Live Satellite 1 IOSv (`vios-15.9.3-M12`) TFTP Cold-Boot | *(Verified earlier)* | `57.8s` to `SAT-VIOS1>` via `flash2:ios_config.txt`, `TFTP_ERR=False`, `pnet-ksm-burst` settled |
| Live Satellite 1 Docker (`pnet-capture-web:1.0`) | *(Verified earlier)* | `DOCKER_EXEC_OK 0` |
| Post-Test Hygiene (`error.txt`, `lab_sessions`, orphans) | `0` lines, clean, `0` orphans | `0` lines, clean, `0` orphans |

*Note: Non-blocking upstream `8.4.7` observations — `cluster/api.php?action=overview` `counts.{iol,qemu}` remained `0` during `~65s` smoke tests (while CPU/RAM telemetry updated live), `vxb<sid>_1` bridge stayed `DOWN` (data-plane forwarding worked at `0%` loss), and `pnetlab-execd` reports `Node started (80049)` / `status=2` before verifying `iol_wrapper` didn't exit `1` (§14b prevents the non-executable `.bin` cause).*

### 8.4 `8.4.7` `pktsim` Deduplication & Overlay Consolidation
- **Deleted Waves 1 & 2 (superseded by native `8.4.7` Packet Simulation `/pnq-pktsim.php`):** removed `packet_capture_{linux,other}.go`, `packet_decode.go`, `packet_flow{,_test}.go`, `/api/ext/watch-record/*` routes (`pnet-extd`), `overlays/pnet_flowstitch.py`, `PACKET_FLOW_FLOWSTITCH` (`patch-manifest.json` `12` → `11`), Wave 1 recorder/playback/envelopes from `pnetlab-network-watcher-enhancements.js` (`115 KB` → `67 KB`), and Wave 2 Packet Detail Drawer from `pnetlab-protocol-inspector-enhancements.js`.
- **Slimmed Wave 3 (`Topology Overlays` → `ACL & Firewall`):** removed duplicate Cisco `Routes`/`ARP`/`NAT` tabs and UI rendering (use native `8.4.7` `pktsim` `Tables`), keeping unique ACL syslog (`/api/ext/acl-syslog/*`), `acl_before`/`acl_after` hit-delta verification, and `ASAv`/`EOS`/`iptables`/`nftables` parsing (`pnet_acldecode.py`).
- **Dropped `enhanceNotifHistory()`:** stock `8.4.7` `pnq-nh-*` ships `clear`, `copy`, `filter`, and `find`.
- **Split Wave 4 & enhanced native `8.4.7` `pktsim` (`pnetlab-native-panels-enhancements.js`):** moved **Own packet** probe sender (slimmed to `Verify ACL hit delta automatically` + `Inspect ACLs`) onto `.pnq-sim-bar` as a floating draggable drawer, kept **Challenge Mode** inside Lab Tasks `.pnq-lt-panel`, and added pure-JS **Event List text search** (`.pnq-sim-events`) + **`Copy MD` / `Export JSON`** (`.pnq-sim-packet`).
- **Cleaned dead selectors:** removed `.pnq-nh-head` and `.pi-w2-tab.is-on` from `Azam/Customization/overlays/pnetlab-{azam-skins,default-themes}.css` (added `.pnq-ps-probe-head`).

### 8.5 Post-`ab89b1d` UI Polish, Theme Overhaul & Full-Feature Verification Loop
- **`e3b163e` (Dark-theme `pktsim` probe output fix):** Fixed `.pnq-w4-res pre` white-box background on dark skins in `Azam/Patches/overlays/pnetlab-native-panels.css` (`rgb(12,12,15)` dark / `rgb(248,250,252)` light verified on Chrome + Firefox).
- **`374ae43` (3-way `/login/` redesign & static halo):** Added `wide-centered` (default `464px`), `split-hero` (`928px`), and `classic` (`400px`) `/login/` layouts + `login_halo="static"` zero-CPU default, admin-only wireframe picker in `Platform → System → Themes`, full `S1`–`S7` & 10-theme `/login/` parity, and `studio-skin.json` `<meta>` injection via `pnet-extd` (`proxy.go`).
- **`4f8e496` (Built-in 10-theme overhaul & `mint-teal` deletion):** Removed duplicate `mint-teal` (`Catppuccin Frappe`) from picker DOM (`pnetlab-azam-skins.js`) and CSS (`pnetlab-default-themes.css`), and gave all `10` visible built-in default themes unmistakable `/main/`, `/login/`, canvas, overlay, and primary-button palettes (`stockDomCount == 10`, `hasMintTeal == false`).
- **Full Feature-Testing Loop UI/CSS Fixes (committed in `c99876f`):**
  1. `Azam/Customization/overlays/pnetlab-default-themes.css`: Fixed invisible white-on-white `#lab-sidebar` text on all light built-in themes (`harbor-blue`, `light`, `solarized-light`, `high-contrast-light`) by switching bg to `--pnq-primary` + explicit `--pnq-on-primary` ink, and themed `.pnq-minimap-panel` / `.svelte-flow__minimap` to `var(--pnq-surface)` so the minimap is no longer pitch black on light themes.
  2. `Azam/Patches/overlays/pnetlab-network-watcher-enhancements.js`: Shifted `.pnq-nw-panel` to `left: 204px !important` when `#lab-sidebar` is expanded (`body.leftmenu`) or hovered (`body:has(#lab-sidebar:hover)`) so the left edge is never clipped (`sbRight: 170`, `nwLeft: 204`).
  3. `Azam/eve-pnet/ui/ext.css` (+ resealed `eve-pnet-manifest.json`, `90` entries): Updated `.ep-modal-backdrop` padding to `66px 16px 68px` and `.ep-modal` `max-height: 100%` so `Wireless Studio 2.0` and all `.ep-modal` dialogs clear both the top floating toolbar and bottom `#pnq-sysmon` bar (`modalTop: 66`, `modalBottom: 832`, `sysTop: 838` at `1440×900`).
  4. `Azam/Patches/overlays/pnetlab-bgp-waterfall-enhancements.js`: Deduplicated the second search input on `BGP Best-Path Finder` (`N4_BW`) by linking `applyPickerFilter()` directly to the native `8.4.7` search input (`inputCount: 1`, `hasDupQ: false`, `4` chips + `shown` counter preserved on Chrome + Firefox).
  5. `Azam/eve-pnet/go/internal/apiv2/apiv2.go` (+ `apiv2_test.go`, rebuilt `bin/pnet-extd` `edffe2de91bfb434`): Added `resolveLinkIface(sid, lid)` (`C4`/`C5`) checking direct TAP → `/sys/class/net/vnet<sid>_<lid>/brif/vunl*` → read-only SQLite + `.unl` XML P2P lookup (`iol` direct & swapped `slot*16+port`). Verified live `PUT .../condition` (`tc netem delay 20ms`, `PATCH off` → `fq_codel`) and `POST .../capture/start` (`magic=d4c3b2a1`) **without** passing `"iface"`.
- **Live Merged MCP Verification (`C8`):** Verified live via temporary native `level="console"` token (`/mcp/api.php?action=token_new` → `token_del`, `0` tokens remaining): `POST /mcp` `tools/list` returned **`56` tools** (`45` native + `11` `wireless_*`), `tools/call wireless_get_model` returned `200` (`543 B`).
- **Live Cross-Host Wireless (`8.4.7`):** Verified `WLC1` (`c9800cl-17.18.03`, Master) + `AP1` (`cvap-26.2.1`, Master) + `STA1` (`cwificlient-1.0`, Satellite 1 `host_id=1`) with `airhandler.py` + `pnet-airmesh` sidecars active on both hosts, `416`-cell `5 GHz / 40 MHz` heatmap across glass (`2 dB`) + concrete (`12 dB`) walls, and `100%` console readiness across Master + Satellite 1.

### 8.6 Deep-Audit Resolution (`b1543fd`, `86 files, +5011/-523`) & Post-Commit Live Verification

A 3-shard deep audit + 2-pass independent re-audit/challenger loop ran across `e:\pnet-8.4.7` under user-approved **Option A (Solo-LAN scope)**, fixing `3` upstream installer bugs in `install-pnetlab-8.4.7-resolute.sh` and `36` in-scope bugs (plus Gate 2 Pass 1 edge cases) across `Azam/`. All changes were committed in `b1543fd`, synced to GitHub `origin/main`, deployed to Master (`192.168.1.23`) and Satellite 1 (`192.168.1.18`), and retested to `0` remaining in-scope bugs. *(Upstream `.deb` payloads in `pnetlab-debs/` were kept unmodified.)*

#### Upstream PNetLab Installer Fixes (`install-pnetlab-8.4.7-resolute.sh`, `SHA256SUMS` `13/13`)

| ID | Severity | Location | Root Cause & Verified Fix |
| :--- | :--- | :--- | :--- |
| **`AUD-A-004`** | **High** | `install-pnetlab-8.4.7-resolute.sh:1596` | Wrote `/etc/cloud/cloud.cfg.d/99-disable-network-config.cfg` without `mkdir -p /etc/cloud/cloud.cfg.d`, aborting under `set -euo pipefail` on minimal hosts lacking `cloud-init`. Added `mkdir -p /etc/cloud/cloud.cfg.d`. |
| **`AUD-A-005`** | **Medium** | `install-pnetlab-8.4.7-resolute.sh:142, 724, 1352, 1372-1375` | Four unguarded commands (`stty size`, `ls /boot/vmlinuz-*-generic`, missing `/etc/network/interfaces`, missing `/etc/default/grub`) could abort the installer under `set -euo pipefail`. Guarded all four safely. |
| **`AUD-A-006`** | **Medium** | `install-pnetlab-8.4.7-resolute.sh:1060-1070` | Parallel `docker load` background subshells invoked `log()`/`warn()` -> `stop_spinner`/`start_spinner`, racing on `$SPINNER_FLAG` and spawning orphan spinner processes. Logged directly inside subshells and stopped/summarized spinner state in parent after `wait`. |

#### `Azam/` Layer Fixes in `b1543fd` (Option A — Solo-LAN Scope)

| Layer & IDs | Key Root Causes & Fixes Applied | Verification / Tests Added |
| :--- | :--- | :--- |
| **`Azam/Customization` (`AUD-A-001..003`, `007..010`, `012`)** | Moved `.login-card` inside `.azam-login-pane` on `split-hero` (zero orphaned empty card); synced `#azam-login-picker` on `/main/#/system` from `GET /api/ext/studio-skin` + `proxy.go` `/main` `<meta>` injection; reloaded `/login/` on Studio→Stock cross-tab switch; replaced shared `persistSeq` with per-key `persistSeqByKey`; styled `.nav-item.is-active`; fixed `install-azam-skins.py` (`login_layout`/`login_halo` preservation, rollback `explicit`, `prune-icons.py` error propagation); walked `templates/device/*.yml` + path-prefixed JS icon strings in `prune-icons.py`; aligned `test-azam-skins.py` halo check (`spin` vs `static`). | `test-azam-skins.py --dry` **PASS** (incl. Chrome CDP `AUD-A-001/002/003/010/012`); live `/main/` meta injection + live JS verified. |
| **`Azam/Docs` (`AUD-A-011`, `013`, `AUD-G2-1-001`)** | Fence-aware `## ` section splitting, escaped `\|` table cell parsing, and row-length normalization in `generate_upstream_report.py`; added `pnet-iol-wrapper` and `eve-pnet-relay-fw` to both Step 2 `find` blocks in `generate_doc.py`. | New `Azam/Docs/test_docs_generators.py` (**`4/4` OK**). |
| **`Azam/eve-pnet` Go Core & Console UI (`AUD-B-001..005`, `009..013`, `BASE-001`, Gate 2)** | Rejected leading `-` flags in `ValidateBPF`, validated `sid`/`lid`/non-empty `iface` + `<=15`-char wireless capture default (`mon*`/`wlan*`) in `pcapctl`/`mcpext`; matched exact `"/mcp"` PAT scope in `pat.go`; added `stopOnce`/`stopDone` barrier in `aclSyslogSession.stop()`; resolved TCP-telnet & Satellite SQLite `hosts.host_ip` CLI targets (incl. `pnl_pat_*` Bearer callers); added stateful `iacFilter` across split TCP reads; populated `getTestbedV2`; added 2s timeout on `resolveP2PFromDB` + `PCAP.StopAll()` in `Service.Close()`; reloaded `.rftrace.json` scenarios + paced `ReplayScenario`; bounded `spliceWebSocket` half-close deadline; capped `consolelog.Recorder` at `12 MiB` with disk merge on `Flush()`; pruned stale `arbiter` sessions; fixed `consolemux`/`eventbus` closed-channel races; fixed `pnetctl validate -spec ... -junit-file ...`, exit `2` on bad sub-args & URL escaping; fixed `split-workspace.js` `1x2 → single` pane hiding; fixed `test-eve-pnet.py` Windows Git Bash lookup. | `go vet ./...` clean; Go unit tests **`98` passed, `1` skipped** (POSIX-only on Windows); `-count=3` concurrency pass; `test-eve-pnet.py --dry` & `test-hud-e2e.py --dry` **PASS**. |
| **`Azam/eve-pnet` SDKs & CI (`AUD-B-006..009`, `BASE-002`, Gate 2)** | Python SDK: `run_cli` (`driver`/`mode`/`parse`), `JobStatus.from_dict` (`status`/`results`), `wait_for_job` (`"interrupted"`), HTTP-date `Retry-After`, `download_pcap`, closed `HTTPError` sockets (`0` `ResourceWarning`s). Ansible: `raw_body`/`expect_json`/`driver`/`mode`. Terraform: `DoText`, `PathEscape`, `examples/main.tf` (`estimated_rss_mb`). CI templates & README aligned with `pnetctl validate -spec ... -junit-file ...`. | Terraform **`6/6`**, Python SDK **`3/3` (`0` warnings)**, Ansible **`3/3`**. |
| **`Azam/Patches` (`AUD-C-001..011`)** | Fixed `pnet-docker-wrapper` `-u`/`--` parsing; `apply-fixes.py` `_is_pnet_extd_reverse_proxy()` (checks `override.conf` + `is-enabled`) + Step 11 `.orig` backup & `rollback()` (`ovfconfig.sh` + `config_*.py`/`wrconf_*.py`); `.lock` cleanup (`config_{cat9kv,c8000vcm,csr1000v,vtedge}.py`) & `.decode('utf-8', errors='replace')` (`config_{vios,viosl2,asav,c8000vcm,vtedge}.py`); Network Watcher `Escape` (`position: fixed`), Native Panels drag jump/snap-back (`transform: none` + `dataset.pnqDragged`), Protocol Inspector `Escape` (`dataset.piQuery`); `patch-svg-opacity.py` `index.html` `?v=` sync + atomic rollback + `pnet-azam-selfheal` cleanup; `patch-rack-view.py` rollback + context-managed file handles (`0` `ResourceWarning`s); `pnet_acldecode.py` standard ACL CIDR `X.X.X.X/n` parsing. | New `Azam/Patches/scripts/test-patches-unit.py` (**`12/12` OK, `0` warnings**); `pnet_acldecode.py --selftest` (`10` cases). |

> [!NOTE]
> **Explicitly Out of Scope (Option A Solo-LAN Policy):** Multi-user security sub-items left out as approved — blocking `pnet0`/`eth0`/`lo` on API v2 netem/capture (`AUD-B-001`), `proxy.go` `tools/list` fallback auth tightening & `lab_allowlist` import/export enforcement (`AUD-B-002`), and multi-lab cross-session `aclSyslogMgr` isolation (`AUD-B-003`).

#### Rebuilt Artifacts & Live Cluster Verification (`Jan 2, 2027`)
- **Rebuilt & re-synced:** All `5` Linux `amd64` binaries (`Azam/eve-pnet/bin/*`: `dc`, `pnet-airmesh`, `pnet-extctl`, `pnet-extd`, `pnetctl`), `4` offline SDK zips (`Azam/eve-pnet/ui/sdk/*.zip`), `eve-pnet-manifest.json` (`90/90`), and root `SHA256SUMS` (`13/13`), with LF (`\n`) preserved across all code/config files.
- **Gate 1 + Gate 2 Pass 2 verdicts:** **PASS** across all `10/10` check groups (`72/72` `py_compile`, `22/22` Git Bash `-n`, `6/6` JSON, `0` warnings, `0` `__pycache__`/`.pyc`) and all `5` independent re-audit/challenger shards (**`0` remaining in-scope bugs**).
- **Live cluster deployment & checks (`HEAD = b1543fd` / `f193fb0`):**
  - **Master (`192.168.1.23`):** All `3` layers deployed; `apply-fixes.sh --verify-all` **exit `0`** (`test-suite.py` **`40/40`**, `apply-fixes.py --host-only --check` **`28/28`, `0` warn**, `apply-eve-pnet.sh --check` zero drift, `pnet-extd` RSS `13.34–13.56 MiB`); `pnetlab-webd`, `pnetlab-execd`, `pnet-extd`, `pnet-airmesh` all **`active`**.
  - **Satellite 1 (`192.168.1.18`):** `Azam/Patches` + `Azam/eve-pnet --satellite` deployed (`Azam/Customization` skipped per role); `apply-fixes.py --host-only --check` **`28/28`, `0` warn**, `apply-optimizations.sh --check` **PASS**, `apply-eve-pnet.sh --check` zero drift; `pnet-airmesh`, `pnetlab-webd`, `pnetlab-execd` **`active`**, `pnet-extd` **`inactive`**.
  - **API/UI & Fleet Hygiene:** `C8` `56`-tool merged MCP (`45` native + `11` `wireless_*`, temp token removed → `0` remaining), `C4`/`C5` auto-TAP (`vunl1_0`, `netem` on/off + `magic=d4c3b2a1`), `getTestbedV2` (`4/4` formats `200`), wireless `.rftrace` record/stop/replay (`200`), `/login/` `split-hero` `.login-card` + `/main/#/system` `studio-skin` `<meta>` sync (`azam-login-halo="static"`, `azam-login-layout="split-hero"`), `/console/console.html` `1x2 → 1x1` (`panes: 2, visible: 1`), **`AzamLabs Local Root CA`** TLS 1.3 leaf certs strictly verified on **both** Master (`CN=192.168.1.23`, valid until `2029-04-05`) and Satellite 1 (`CN=192.168.1.18`, valid until `2029-04-06`, Root CA private key kept exclusively on Master), and managed Docker images pulled/tagged on Master (`pnet-netdevops:1.0` patched via `patch-netdevops-proxy.py`, `pnet-netdevops-ospfv2:1.0` alias, `pnet-services:1.0`, `pnet-telemetry:1.0`).

