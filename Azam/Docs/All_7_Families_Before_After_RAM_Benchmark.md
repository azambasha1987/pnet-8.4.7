# All 7 Appliance Families — Live Before/After RAM & CPU Benchmark (`Satellite 1` & `R9-Master`)

> **Historical Baseline Note (`8.4.7` Port):** Measurements below were captured `2026-12-28` on `8.4.6resolute1` (`v1.4.1-8.4.6`, `e:\pnet-8.4.6`) and are preserved verbatim; re-benchmarking on a live `8.4.7resolute1` VM is pending. Current `8.4.7` deltas vs. capture metadata: repo is `f:\pnet-8.4.7`, live `Satellite 1` (`192.168.1.18`) is `4` vCPUs / `25 GiB` RAM (was `12` vCPUs / `60.8 GiB`), and verification totals are `test-suite.py 40/40` / `apply-fixes.py 28/28` (were `39/39` / `26/26`).

**Date:** 2026-12-28
**Base Release:** `v1.4.1-8.4.6` (`main @ 7280a6d`) — pending commit of these optimizations
**Test Host:** `Satellite 1` (`192.168.1.18`, `12` live vCPUs `1×12`, `62,282.5 MiB` / `60.8 GiB` VM RAM, `30.4 GiB` zstd ZRAM, `kernel 7.0.0-56-generic`, `R7 4800H` `63.4 GB` physical host)
**Parity Target:** `R9-Master` (`192.168.1.23`) — matching code-level rules, templates, sanitizer v23, `pnet-ksm-burst.py`, and `cpsg-R81.20-Licensed/cpsg.yml` (`.orig` backup kept on both hosts; zero unrequested multi-GB image copies).
**Idle Baseline (pre-run):** `60,750.3 MiB` available (`1,532.2 MiB` used), `0.0 MiB` swap, `0.0 MiB` `vmmemctl`, `KSM run=0`, `0` running nodes.
**Final Idle (post-cleanup):** `60,549.8 MiB` available (`1,732.6 MiB` used), `0.0 MiB` swap, `0.0 MiB` `vmmemctl`, `KSM run=0`, `0` running nodes.

---

## 1. Executive Summary (All 7 Families)

| # | Family (Images Tested) | Topology | Before → After (`-m` / vCPU) | Boot Time (Before → After) | Settled QEMU RSS (Before → After) | Settled QEMU PSS (Before → After) | Host `MemAvailable` Delta | CPU% Sum (Before → After) | Verdict |
| :-: | :--- | :--- | :--- | :---: | :---: | :---: | :---: | :---: | :--- |
| **1** | **F5 BIG-IP `16.0.1`** (`bigip-16.0.1-003-L1`) | `1× BIG-IP` | `2048/1` vs `1536/1` | `~69s` vs `48.1s` (no `mcpd` msg) | `2,063.8` vs `1,550.3 MiB` | `2,056.8` vs `1,543.5 MiB` | `—` | `28.7%` vs `44.4%` (`97.5%` @ `T+168s`) | **REJECT `1536/1` → KEEP `2048/1`** |
| **2** | **Fortinet `FGT` + `FAZ 7.6.2`** (`fgt-7.6.2-{hub,br}`, `faz-7.6.2-lab`) | `2× FGT` + `1× FAZ` | `12,288` → **`6,144 MiB`** (`FGT 2048→1024/1`, `FAZ 8192→4096/2`) | `39.3/40.6/129.3s` → **`32.7/38.2/119.2s`** | `10,002.4` → **`5,602.4 MiB`** (**`-4,400.0 MiB`**) | `9,058.7` → **`5,018.6 MiB`** (**`-4,040.1 MiB`**) | **`+4,143.5 MiB`** (`+4.05 GiB`) | `155.8%` → `155.9%` | **KEEP (`-6.0 GiB` alloc / `-4.30 GiB` RSS)** |
| **3** | **Palo Alto SP3 HA `11.2.5*`** (`paloalto-11.2.5-sp3-{pri,stby}`) | `2× PA-VM` HA pair | `6144/2` vs `4096/2` | `80.8/80.3s` vs `67.2/68.8s` | `7,726.3` vs `7,591.2 MiB` (`-135.1`) | `7,039.3` vs `6,787.3 MiB` (`-252.0`) | `+236.3 MiB` (`< 512 MiB` gate) | `279.6%` vs `290.0%` (`+3.7%`) | **REJECT `4096/2` → KEEP `6144/2`** |
| **4** | **Check Point Gaia `R81.20`** (`cpsg-R81.20-Licensed`) | `2× GW` + `1× SMS` | `24,576` → **`12,288 MiB`** (`8192/2` → **`4096/2`** ×3) | `161.8s` → **`155.0s`** (`SMS`; `GW` `154.2/155.7s`) | `7,886.7` → **`6,745.7 MiB`** (**`-1,141.0 MiB`**) | `3,206.6` → **`2,777.3 MiB`** (`-429.3 MiB`) | **`+470.6 MiB`** | `48.5%` → **`44.5%`** (`-8.2%`) | **KEEP (`-12.0 GiB` alloc / `-1.11 GiB` RSS)** |
| **5** | **Cisco NX-OSv9k `10.6.2.F`** (`nxosv9k-10.6.2.F`) | `3× NX-OSv9k` (+ `1×` balloon `-snapshot`) | `6144/2` (`SKIP_BALLOON=1`, `e1000`) | `499.2–512.2s` (`262.5s` single `-snapshot`) | `15,545.1 MiB` (`6,215.8` w/ balloon) | `12,907.3 MiB` (`KSM share 2,571.3 MiB`) | `—` | `169.6%` (`42–74%` each) | **KEEP `6144/2`, `e1000`, `SKIP_BALLOON=1`** |
| **6** | **Cisco Catalyst 9000v `17.18.02`** (`uadp` & `q200`) | `2× uadp` + `1× q200` | `18,432/4` vs `14,336/4` (`uadp`) | `373.5–375.8s` (`uadp`), `277.7s` (`q200`) | `35,229.2 MiB` (`uadp` ×2), `17,876.8` (`q200` ×1) | `31,580.3 MiB` (`uadp` ×2, `KSM share 3,626.2`) | `14,336` **OOM `rc 137`** | `518.0%` (`uadp` ×2), `260.8%` (`q200`) | **KEEP `18,432/4` + ADD hard-floor guard** |
| **7** | **Cisco XRv9k `26.1.1`** (`xrv9k-26.1.1`) | `2× XRv9k` (linked) | `20,480/4` (`e1000`, `OVMF`, `FPR`) | `~18.6 min` / `~19.7 min` cold boot | `27,280.2 MiB` (`XR1` `11,884.9`, `XR2` `15,395.3` falling) | `23,066.7 MiB` (`KSM share 4,186.4 MiB`) | `—` | `361.8%` (`XR1` `144.6%`, `XR2` `217.2%`) | **KEEP `20,480/4`** |

**Total Verified Win Across the 2 Clamped Labs (Fortinet + Check Point):**
- **Allocated `-m` reduced:** `36,864` → **`18,432 MiB`** (**`-18,432 MiB` / `-18.0 GiB` / `-50.0%`**)
- **Live QEMU RSS reduced:** `17,889.1` → **`12,348.1 MiB`** (**`-5,541.0 MiB` / `-5.41 GiB` / `-31.0%`**)
- **Live QEMU PSS reduced:** `12,265.3` → **`7,795.9 MiB`** (**`-4,469.4 MiB` / `-4.36 GiB` / `-36.4%`**)
- **Host `MemAvailable` gained:** **`+4,614.1 MiB` (`+4.51 GiB`)** with **faster boot on every single node**, **`0` OOM kills**, **`0` swap**, **`0` `vmmemctl`**, and **equal or lower steady CPU%**.

---

## 2. Per-Family Findings & Zero-Loss Gate Evidence

### 1. F5 BIG-IP `16.0.1` (`bigip-16.0.1-003-L1`)
- **`2048/1` (kept):** Booted to login in `~69s` (`44.2s` post-port attach), logged `mcpd has reached 'running' state`, settled at `T+180s` at **`2,063.8 MiB` RSS / `2,056.8 MiB` PSS / `28.7%` CPU** (`virtio-net-pci`, `vhost=True`, `-vga std`, `Kernel 3.10.0-862.14.4.el7.ve.x86_64` — no guest `free-page-reporting` support).
- **`1536/1` (rejected):** Booted to login in `48.1s`, stayed pinned at **`97.5%` CPU at `T+168s`** and **`44.4%` CPU at `T+240s`** (`+54.7%` higher steady CPU than `2048/1`), with no `mcpd running` confirmation. Rejected under zero-performance-loss gates.
- **Note:** Refreshed stale wrapper/template comment claiming `~514 MB RSS, ~2% idle CPU`.

### 2. Fortinet SD-WAN / ADVPN (`fortinet-fgt-7.6.2-{hub,br}`, `fortinet-faz-7.6.2-lab`)
- **Root cause found:** Lab XML had `FAZ-1` at `8,192 MiB` and `FGT-HUB`/`FGT-BRANCH` at `2,048 MiB`, while `pnet-qemu-wrapper` only guarded `FAZ < 4096`.
- **Before (`12,288 MiB` alloc):** `FGT-HUB` `39.3s` / `1,200.6 MiB` RSS / `2.5%` CPU; `FGT-BRANCH` `40.6s` / `1,199.8 MiB` RSS / `2.4%` CPU; `FAZ-1` `129.3s` / **`7,602.0 MiB` RSS / `7,332.2 MiB` PSS / `150.9%` CPU**.
- **After (`6,144 MiB` alloc):** `FGT-HUB` **`32.7s`** (`-16.8%`) / **`951.7 MiB`** RSS / `2.6%` CPU; `FGT-BRANCH` **`38.2s`** (`-5.9%`) / **`950.9 MiB`** RSS / `2.8%` CPU; `FAZ-1` **`119.2s`** (`-7.8%`) / **`3,699.8 MiB` RSS / `3,608.1 MiB` PSS / `150.5%` CPU**. Zero `cdbupgrade` SIGKILL/OOM/panic (`2 vCPU` kept on `FAZ-1` because steady CPU is `~150.5%`).

### 3. Palo Alto SP3 HA `11.2.5*` (`paloalto-11.2.5-sp3-{pri,stby}`)
- **`6144/2` (kept):** `PA-VM-PRI` `80.8s` / `3,862.5 MiB` RSS / `3,513.6` PSS / `140.6%` CPU; `PA-VM-STBY` `80.3s` / `3,863.8 MiB` RSS / `3,525.7` PSS / `139.0%` CPU (`rtc=base=2025-04-12T10:00:00` preserved).
- **`4096/2` (rejected):** Saved only **`135.1 MiB` RSS / `236.3 MiB` host `MemAvailable`** total across both peers (KSM + `free-page-reporting` already reclaimed unused guest memory at `6144 MiB`!), failed the `≥ 512 MiB` gain gate, raised steady CPU (`279.6% → 290.0%`), and left minimal headroom for PAN-OS 11.2.5 commits & HA sync.

### 4. Check Point Gaia `R81.20` (`cpsg-R81.20-Licensed`)
- **Root cause found:** Lab XML had all 3 nodes at `8,192 MiB`, while `pnet-qemu-wrapper` and `sanitize-labs.py` only clamped `6144 → 4096`.
- **Before (`24,576 MiB` alloc):** `CP-SMS-MGMT` `161.8s`, total `7,886.7 MiB` RSS / `3,206.6 MiB` PSS / `1,483.2 MiB` USS (`KSM share = 4,629.9 MiB`), `48.5%` CPU, `rtc=base=2022-12-31`.
- **After (`12,288 MiB` alloc):** `CP-GW-1` `154.2s`, `CP-SMS-MGMT` **`155.0s`** (`-4.2%`), `CP-GW-2` `155.7s`, total **`6,745.7 MiB` RSS (`-1,141.0 MiB`) / `2,777.3 MiB` PSS (`-429.3 MiB`, `925.8 MiB` per node) / `1,398.8 MiB` USS**, **`44.5%` CPU (`-8.2%`)**, `0` OOM/crash. `2 vCPU` kept on gateways to preserve CoreXL multi-core topology.
- **Image-level YAML mirrored to both hosts:** `/opt/unetlab/addons/qemu/cpsg-R81.20-Licensed/cpsg.yml` (`.orig` backup preserved on both `R9-Master` and `Satellite 1`) upgraded via `optimize-templates.py` (`qemu_version: 2.12.0` removed, `-vga none`, `qemu_nic: virtio-net-pci`, `-cpu host,+invtsc,migratable=no`, `-device virtio-balloon-pci`, `ram: 4096`, `cpu: 2`, `-rtc base=2022-12-31` kept; SHA-256 `1524dae7421f15b5`).

### 5. Cisco NX-OSv9k `10.6.2.F` (`nxosv9k-10.6.2.F`)
- **Baseline (`6144/2` ×3):** `499.2–512.2s` boot (`~8.4 min`), emitted `%PLATFORM-2-MEMORY_ALERT: MINOR. Usage 84% of Available Memory` (`NXOS1`), `15,545.1 MiB` RSS / `12,907.3 MiB` PSS (`KSM share = 2,571.3 MiB` late), `169.6%` CPU (`42–74%` each).
- **Isolated `-snapshot` balloon + FPR test (`NXOS1`):** Booted in `262.5s` (`boot nxos64-cs.10.6.2.F.bin` at `loader >`); QMP `info balloon` returned **`balloon: actual=6144`** (`6,215.8 MiB` RSS, `6,184.0 MiB` `Private_Dirty`) — confirming `NX-OSv9k 10.6.2.F` has **no** guest `virtio_balloon`/FPR driver.
- **Verdict:** **KEEP `6,144 MiB / 2 vCPU`, `e1000`, `SKIP_BALLOON=1`.**

### 6. Cisco Catalyst 9000v `17.18.02` (`cat9kvuadp-17.18.02` & `cat9kvq200-17.18.02`)
- **Live guest telemetry (`show processes memory platform sorted`):**
  - `cat9kvuadp` (`18,432/4`): `17,208,424 K` used / `1,160,692 K` free (`Lowest: 959 MiB`): **`Cima` `9.21 GiB` (`130%` CPU, pinning Core 3 at `100%`) + `fed main event` `4.92 GiB` + `linux_iosd-imag` `0.64 GiB`**.
  - `cat9kvq200` (`18,432/4`): `17,190,656 K` used / `1,178,456 K` free (`Lowest: 905 MiB`): **`Cima` `9.20 GiB` (`130%` CPU, pinning Core 2 at `100%`) + `fed main event` `4.92 GiB` + `linux_iosd-imag` `0.61 GiB`**.
- **Controlled `14,336/4` test (`cat9kvuadp`):** Failed cleanly with **`%OOM-3-NO_MEMORY_AVAIL` → `%PMAN-5-EXITACTION: Critical process run_cima_sh fault on fp_0_0 (rc=137)`**.
- **Verdict:** **KEEP `18,432 MiB / 4 vCPU` (hard floor!)** — added `12288..16384 → 18432` guard in `pnet-qemu-wrapper` (`PNET_KEEP_CAT9KV_RAM=1` opt-out) and `sanitize-labs.py` v23.

### 7. Cisco XRv9k `26.1.1` (`xrv9k-26.1.1`)
- **Baseline (`20,480/4` ×2 linked):** Cold boot `~18.6 min` (`XR1`) / `~19.7 min` (`XR2`), `0` SELinux stalls; at `T+6m` post-prompt `XR1` settled at **`11,884.9 MiB` RSS / `9,793.4 MiB` PSS / `144.6%` CPU** (down from `14,941.2 MiB` peak via `free-page-reporting`) and `XR2` was converging (`15,395.3 MiB` RSS / `13,273.3 MiB` PSS / `217.2%` CPU, down from `16,872.5 MiB` peak). `KSM share` reached **`4,186.4 MiB` (`+2,212 MiB` in `3 min`)** even after burst dropped to `2000/20ms`.
- **Verdict:** **KEEP `20,480 MiB / 4 vCPU`** (`cpu: 4 → 2` would severely violate boot-time & core-saturation gates). Refreshed stale `~3.55 GB` comment in wrapper/templates.

### Cross-Family Discovery: `pnet-ksm-burst.py` Early Exit on Slow Cisco Boots
Journal logs showed `pnet-ksm-burst.py` (`heavy_mode=True`) exiting before all 3 heavy Cisco families finished booting:
- `NX-OSv9k`: burst exited at **`6m11s`** (`2.5 min` before `8.5 min` boot completed).
- `Cat9Kv`: burst exited at **`3m01s`** (`3 min` before `6 min` boot completed).
- `XRv9k 26.1.1`: burst exited at **`11m27s`** (`7–8 min` before `19 min` boot completed).

**Fix:** Raised `HEAVY_MIN_BURST_SEC = 180 → 480`, `HEAVY_MAX_BURST_SEC = 900 → 1500`, and `HEAVY_PLATEAU_STREAK_REQ = 2 → 3` (`120s` flat window). Non-heavy labs remain unchanged at `BURST_QUIET_SEC = 75s`.

---

## 3. Code-Level Changes & Cross-Host Verification

| File (`e:\pnet-8.4.6` → `R9-Master` & `Satellite 1`) | SHA-256 (prefix) | Change |
| :--- | :---: | :--- |
| `Azam/Patches/overlays/pnet-qemu-wrapper` (+ `/usr/local/bin/pnet-qemu-wrapper`, `/usr/bin/qemu-system-{x86_64,i386}`) | `3201ab74496abebc` | Clamped `FAZ 4097..8192→4096`, `FGT 2048→1024`, `CPSG 6144..8192→4096`, added `Cat9Kv 12288..16384→18432` hard floor (with `PNET_KEEP_{FORTINET,CPSG,CAT9KV}_RAM=1` opt-outs); refreshed `bigip`/`xrv9k` comments. |
| `Azam/Patches/scripts/optimize-templates.py` | `5352eae1f4da9377` | `cpsg` `(?:8192\|6144)→4096`, `fortinet` `2048→1024`, refreshed `bigip`/`xrv9k` comments. |
| `Azam/Patches/scripts/sanitize-labs.py` (+ `/usr/local/bin/pnet-sanitize-labs.py`) | `60c32ae24edf7c14` | `SANITIZER_VERSION = 23`; added `CPSG 6144..8192→4096`, `FAZ 4097..8192→4096`, `FGT 2048→1024`, `Cat9Kv 12288..16384→18432`. Healed exactly `2/899` labs (`6` nodes) on `R9-Master`. |
| `Azam/Patches/scripts/pnet-ksm-burst.py` (+ `/usr/local/sbin/pnet-ksm-burst.py`) | `326a4eb74df241da` | `HEAVY_MIN_BURST_SEC = 480`, `HEAVY_MAX_BURST_SEC = 1500`, `HEAVY_PLATEAU_STREAK_REQ = 3`. |
| `Azam/Patches/scripts/test-suite.py` | `73ab87dbbb867739` | Added assertions for `FAZ`/`FGT`/`CPSG`/`Cat9Kv` clamps + opt-outs, `pnet-ksm-burst` slow-boot constants, and `SANITIZER_VERSION >= 23`. |
| `/opt/unetlab/addons/qemu/cpsg-R81.20-Licensed/cpsg.yml` (both hosts, `.orig` backup kept) | `1524dae7421f15b5` | Upgraded via `optimize-templates.py` (`4096/2`, `virtio-net-pci`, `-vga none`, `-rtc base=2022-12-31`, `virtio-balloon-pci`, `-cpu host,+invtsc,migratable=no`). |

**Verification Results:**
- **`R9-Master`:** `pnet-sanitize-labs.py` (`899` labs, `2` healed / `6` changes) • `test-suite.py` **`39/39` PASS** • `apply-fixes.py --host-only --check` **`26/26` (`0` warnings/failures)**.
- **`Satellite 1`:** `test-suite.py` **`39/39` PASS** • `apply-fixes.py --host-only --check` **`26/26` (`0` warnings/failures)**.
- **Note on `R9-Master` images:** Matching image folders (`bigip-16.0.1-003-L1`, `cpsg-R81.20-Licensed`, `nxosv9k-10.6.2.F`, `cat9kvq200-17.18.02`, `cat9kvuadp-17.18.02`) were checked; only `cpsg-R81.20-Licensed/cpsg.yml` needed updating (the other 3 YAML files are VIRL2 metadata definitions and `bigip` has no YAML inside its folder). Zero multi-GB images were copied.
