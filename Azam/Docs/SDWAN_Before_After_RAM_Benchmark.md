# SD-WAN Optimization: Before vs. After RAM & CPU Benchmark (`8.4.6resolute1`)

> **Historical Baseline Note (`8.4.7` Port):** Measurements below were captured `2026-12-28` on `8.4.6resolute1` and are preserved verbatim; re-benchmarking on a live `8.4.7resolute1` VM is pending. Current `8.4.7` deltas vs. capture metadata: live `Satellite 1` (`192.168.1.18`) is `4` vCPUs / `25 GiB` RAM (was `8`/`12` vCPUs / `60.8 GiB`), `pnet-ksm-burst.py` now uses `HEAVY_MIN_BURST_SEC = 480` / `HEAVY_MAX_BURST_SEC = 1500` / `HEAVY_PLATEAU_STREAK_REQ = 3`, and `sanitize-labs.py` is now `SANITIZER_VERSION = 23`.

**Lab:** `SDWAN - Security & Automation.unl` (`/opt/unetlab/labs/0 - Interview/1a. SDWAN - EI & Sec/SDWAN - Security & Automation.unl`, `29` nodes total: `12` QEMU, `16` IOL, `1` Docker `NETOPS-CTRL`)  
**Host Measured:** `Satellite 1` (`192.168.1.18`, `role = satellite`, `8` vCPUs, `62,282.5 MiB` / `60.8 GiB` VM RAM, `39,333.2 MiB` swap incl. `30.4 GiB` zstd ZRAM, `kernel 7.0.0-56-generic`)  
**Physical Hypervisor (`R7`):** `AMD Ryzen 7 4800H` (`8C / 16T`, `2.90 GHz`), `63.4 GB` DDR4 (`NVMe` `Disk 1 (C:)`)  
**Peer Host (`R9-Master`):** `192.168.1.23` (`0` SD-WAN nodes running — all `29/29` placed on `Satellite 1`)  
**Baseline Date:** `2026-12-28` (`11:37 IST` pre-start → `12:45 IST` `T+20m` → `13:16 IST` pre-fix steady → `13:26 IST` post-fix steady)  
**Companion Reference:** [WLC_AP_Before_After_RAM_Benchmark.md](WLC_AP_Before_After_RAM_Benchmark.md)

---

## 1. Executive Summary

Running **all `29/29` nodes** (`73,968 MiB` / `72.2 GiB` XML nominal RAM) concurrently on `Satellite 1` uncovered **two real code-level optimization fixes** plus confirmed `Manager` must stay at `24,576 MiB`:

| Metric (`Satellite 1`, All `29/29` Nodes) | `T+10m` Peak-Settled (`12:34`) | `T+20m` Pre-Fix (`12:45`) | Pre-Fix Steady (`13:16`) | **Final Post-Fix (`13:26`)** | Net Delta |
| :--- | ---: | ---: | ---: | ---: | ---: |
| **Linux `MemAvailable`** | `1,125.3 MiB` | `3,731.3 MiB` | `4,888.9 MiB` | **`6,969.4 MiB` (`6.81 GiB`)** | **`+5,844.1 MiB` (`+5.71 GiB`)** |
| **Linux `used_calc` (`Total - Avail`)** | `61,157.2 MiB` | `58,551.2 MiB` | `57,393.6 MiB` | **`55,313.1 MiB`** | **`-5,844.1 MiB`** |
| **VMware Host Balloon (`vmmemctl`)** | `~10.4 GiB` | `11,006.5 MiB` (`10.75 GiB`) | `11,006.5 MiB` | **`11,006.5 MiB` (`10.75 GiB`)** | Explains `free -m` vs `AnonPages` |
| **KSM `sharing_mib` (`pages_sharing`)** | `7,689.8 MiB` | `6,132.9 MiB` | `9,143.7 MiB` | **`9,917.5 MiB` (`9.69 GiB`)** | **`+3,784.6 MiB` vs `T+20m`** |
| **KSM Total Profit (`general_profit`)** | — | `15,937.8 MiB` (`15.56 GiB`) | — | **`20,569.8 MiB` (`20.09 GiB`)** | **`+4.53 GiB` more saved** |
| **ZRAM Swap Used (`0 B` disk swap)** | `89.9 MiB` | `1,245.2 MiB` (`3.8×` zstd) | `1,050.2 MiB` | **`785.9 MiB`** | **`-459.3 MiB` reclaimed** |
| **`7× C8K` `PSS` Sum (`28,672 MiB` `-m`)** | `23,057.8 MiB` | `20,825.9 MiB` | `16,324.2 MiB` | **`15,348.1 MiB` (`2.14 GiB` ea)** | **`-7,709.7 MiB` (`-7.53 GiB`)** |
| **`16× IOL` `PSS` Sum (`8,192 MiB` XML)** | `2,100.4 MiB` | `1,116.5 MiB` | `1,321.5 MiB` | **`1,323.8 MiB` (`82.7 MiB` ea)** | **`-83.8%` vs XML nominal** |
| **`CA-Server` (`6,384 → 4,096 MiB`)** | `2,166.7` RSS | `1,805.4` + `255.1` swap | `1,788.3` + `254.6` swap | **`706.1` RSS / `604.6` PSS / `0` swap** | **`-1.06 GiB` RSS / `-2.23 GiB` `-m`** |
| **Linux Load Avg (`8` vCPUs) / `oom_kill`** | `20.67` / `0` | `16.88` / `0` | `11.46` / `0` | **`10.96` / `0`** | **`-47.0%` load / `0` OOM** |

### Physical `R7` Windows Hypervisor Baseline (Task Manager)

| State | Memory Used / Total | Available | CPU | Notes |
| :--- | ---: | ---: | ---: | :--- |
| **Pre-Start Idle (`11:37` / `11:45 IST`)** | `9.0 / 63.4 GB` (`14%`) | `~54.4 GB` | `3%` | `Disk 0` (HDD) `0%`, `Disk 1` (NVMe) `0%` |
| **All `29/29` Settled — `8` vCPU Pre-Fix (`12:38` & `12:47 IST`)** | **`60.4 / 63.4 GB` (`95%`)** | **`3.0 GB`** | **`54%`** | `0 MB` compressed, `61.5/71.9 GB` committed; NVMe `Disk 1` `14%` |
| **All `29/29` — `12` vCPU Post-Fix (`14:16 IST`)** | **`56.9 / 63.4 GB` (`90%`)** | **`6.5 GB`** | **`79%`** | **`-3.5 GB` physical RAM / `+117%` free headroom**, `0 MB` compressed, `61.6/71.9 GB` committed; NVMe `Disk 1` `7%` |

### `8`-vCPU Pre-Fix vs. `12`-vCPU Post-Fix (`Satellite 1`, All `29/29` Nodes)

| Metric | `8` vCPU Pre-Fix (`T+20m` `12:45`) | **`12` vCPU Post-Fix (`T+18m` `14:23`)** | Delta |
| :--- | ---: | ---: | ---: |
| **Linux `MemAvailable`** | `3,731.3 MiB` (`3.64 GiB`) | **`14,855.4 MiB` (`14.51 GiB`)** | **`+11,124.1 MiB` (`4.0×` free)** |
| **Linux `used_calc` (`Total - Avail`)** | `58,551.2 MiB` (`57.18 GiB`) | **`47,427.1 MiB` (`46.32 GiB`)** | **`-11,124.1 MiB`** |
| **VMware Host Balloon (`vmmemctl`)** | `11,006.5 MiB` (`10.75 GiB`) | **`277.5 MiB` (`71,052` pages)** | **`-10.48 GiB` eliminated** |
| **ZRAM Swap Used / Disk Swap** | `1,245.2 MiB` / `0 B` | **`0.0 MiB` / `0 B`** | **`-1,245.2 MiB` (`0` swap)** |
| **KSM `sharing_mib` / `general_profit`** | `6,132.9 MiB` / `15.56 GiB` | **`8,047.0 MiB` / `17.81 GiB`** | **`+2.25 GiB` profit (`61` scans)** |
| **`CA-Server` (`6,384 → 4,096 MiB` from `T=0`)** | `1,805.4` RSS + `255.1` swap | **`781.2` RSS / `675.4` PSS / `0.0` swap / `2.2%` CPU** | **`-1,024.2 MiB` RSS / `0` swap** |
| **Linux Load Avg (Load / vCPU)** | `16.88 / 8` (`2.11` / vCPU) | **`11.28 / 12` (`0.94` / vCPU)** | **`-55.5%` load per vCPU** |
| **`pnet-ksm-burst` `heavy_mode`** | `False` (`75s` early exit) | **`True` (`11m 53s` W1 + `10m 11s` W3, `≤7.5M` peak)** | Auto-settled to `2000/20ms` |
| **`oom_kill`** | `0` | **`0`** | Clean |

*Per-node `12`-vCPU `T+18m` RSS / PSS / CPU%:* `Manager` `23,346 / 22,162 / 480.7%` • `7× C8K` `23,605 / 18,055 / 1,218.7%` (`162–180%` ea, `0` swap) • `HQ-NGFW` `1,127 / 1,028 / 37.7%` • `Controller` `929 / 769 / 17.9%` • `Validator` `583 / 419 / 15.5%` • `CA-Server` `781 / 675 / 2.2%` • `16× IOL` `5,749 / 2,097 / 51.8%` (`131 MiB` PSS ea, `0` swap) • `NETOPS-CTRL` `372.6 MiB / 0.07%`.

*(Local `R9` hypervisor baseline measured `18.2 / 31.3 GB` used / `13.1 GB` free at `11:39 IST`, which is why placing all `29` nodes on `Satellite 1` avoided thrashing `R9`.)*

---

## 2. Per-Node Before vs. After Breakdown (`Satellite 1`)

| Node | Template (`-m` / vCPU) | `T+20m` Pre-Fix (`RSS` / `PSS` / `CPU%`) | Final Post-Fix (`RSS` / `PSS` / `USS` / `Swap` / `CPU%`) | Live QEMU Flags Verified |
| :--- | :--- | :--- | :--- | :--- |
| **`Manager`** (`3`) | `catmanager` (`24,576 / 4`) | `20,232.9 / 19,028.7 / 259.8%` | `23,299.8 / 22,307.2 / 21,843.8 / 54.4 / 308.0%` | `virtio-net-pci+vhost`, `+invtsc`, `balloon+fpr=on` |
| **`Controller`** (`4`) | `catcontrol` (`1,024 / 1`) | `918.1 / 749.9 / 4.7%` | `920.6 / 751.7 / 660.2 / 13.2 / 8.3%` | `virtio-net-pci+vhost`, `+invtsc`, `balloon+fpr=on` |
| **`Validator`** (`6`) | `catvalid` (`1,024 / 1`) | `612.0 / 440.0 / 3.7%` | `612.7 / 440.3 / 345.1 / 13.7 / 6.4%` | `virtio-net-pci+vhost`, `+invtsc`, `balloon+fpr=on` |
| **`CA-Server`** (`26`) | `winserver` (`6,384 → 4,096 / 2`) | `1,805.4 / 1,613.4 / 2.0%` *(255 swap)* | **`706.1 / 604.6 / 592.2 / 0.0 / 2.6%`** | `e1000`, Hyper-V + `+invtsc`, `SKIP_BALLOON=1`, `RDP 30044` open |
| **`HQ-NGFW`** (`30`) | `asav` (`2,048 / 1`) | `1,130.4 / 1,033.5 / 15.9%` | `1,132.6 / 1,035.0 / 1,012.8 / 10.2 / 29.4%` | `virtio-net-pci`, `+invtsc`, `SKIP_BALLOON=1` |
| **`C8K-HQ`** (`1`) | `catc8k` (`4,096 / 2`) | `3,490.0 / 2,963.1 / 63.1%` | `3,356.4 / 2,211.3 / 1,994.1 / 9.5 / 123.9%` | `virtio-net-pci+vhost`, `+invtsc`, `balloon+fpr=on` |
| **`C8K-BR1-1`** (`28`) | `catc8k` (`4,096 / 2`) | `3,638.0 / 3,065.1 / 154.3%` | `3,332.9 / 2,004.4 / 1,573.9 / 6.7 / 123.2%` | `virtio-net-pci+vhost`, `+invtsc`, `balloon+fpr=on` |
| **`C8K-BR2-1`** (`27`) | `catc8k` (`4,096 / 2`) | `3,740.8 / 3,410.6 / 95.4%` | `3,346.7 / 2,008.4 / 1,577.5 / 6.6 / 123.9%` | `virtio-net-pci+vhost`, `+invtsc`, `balloon+fpr=on` |
| **`C8K-BR2-2`** (`29`) | `catc8k` (`4,096 / 2→1→2` test) | `3,457.2 / 2,520.5 / 72.9%` | `3,458.9 / 2,391.3 / 2,132.6 / 0.0 / 95.1%` | ZTP holdout — A/B `1 vCPU` test, **reverted to `2 vCPU`** (see §4) |
| **`C8K-BR3-1`** (`2`) | `catc8k` (`4,096 / 2`) | `3,465.6 / 2,917.8 / 63.4%` | `3,357.6 / 2,245.7 / 2,043.2 / 10.5 / 118.8%` | `virtio-net-pci+vhost`, `+invtsc`, `balloon+fpr=on` |
| **`C8K-BR3-2`** (`5`) | `catc8k` (`4,096 / 2`) | `3,503.3 / 2,963.4 / 68.8%` | `3,361.7 / 2,240.7 / 2,022.3 / 9.5 / 121.3%` | `virtio-net-pci+vhost`, `+invtsc`, `balloon+fpr=on` |
| **`C8K-BR4-1`** (`7`) | `catc8k` (`4,096 / 2`) | `3,573.2 / 3,085.6 / 64.1%` | `3,355.0 / 2,246.3 / 2,045.2 / 8.4 / 127.0%` | `virtio-net-pci+vhost`, `+invtsc`, `balloon+fpr=on` |
| **`16× IOL`** (`8..21,23,32`) | `iol` (`512` XML ea) | `4,760.6 / 1,116.5 / 23.0%` | `4,976.6 / 1,323.8 / 1,056.3 / 611.7 / 43.1%` | `82.7 MiB` true `PSS`/router |
| **`NETOPS-CTRL`** (`31`) | `netdevops` (`docker`) | `181.0 MiB / 0.05%` | `189.8 MiB / 0.11%` | `rspnet/pnet-netdevops:latest` (`pnet-netdevops:1.0`, patched) |

---

## 3. Code-Level Fixes Locked Into `Azam/Patches/` (Upgrade-Safe)

Every winning change is implemented in repo source, synced across `R9-Master` and `Satellite 1`, re-applied automatically across fresh installs and APT upgrades via `apply-optimizations.sh` / `pnet-azam-selfheal`, and guarded in `test-suite.py`:

1. **`pnet-ksm-burst.py` `8.4.6+` `heavy_mode` Detection Fix (`Test 3` guard):**
   - **Root Cause:** PNetLab `8.4.6` launches QEMU with relative `-drive file=virtioa.qcow2`, so inspecting only `/proc/<pid>/cmdline` returned `heavy_mode=False` for `Manager`, `CA-Server`, `7× C8K` (and `ISE`/`FTD`/`FMC`/`Cat9Kv`/etc.), terminating KSM burst after `75s` instead of running until convergence.
   - **Fix:** [pnet-ksm-burst.py](../Patches/scripts/pnet-ksm-burst.py) adds `_proc_identity_text()` (reads `cmdline`, `cwd` `*.yml`/`*.yaml` filenames, and first `1 KiB` of `qcow2` backing headers), adds `catc8k`/`c8000v`/`cat8000v`/`csr1000v`/`catvedge` tokens, tracks **`pages_sharing + ksm_zero_pages`**, and originally set `HEAVY_MAX_BURST_SEC = 900` (`40s` / `1,024`-page plateau window; **subsequently raised in `8.4.7` to `HEAVY_MIN_BURST_SEC = 480`, `HEAVY_MAX_BURST_SEC = 1500`, `HEAVY_PLATEAU_STREAK_REQ = 3`**).
   - **Verified Live:** `journalctl -u pnet-ksm-burst` logged `heavy_mode=True` (`9m 43s`, `1.02s` CPU / `6.6M` RAM peak, auto-restored `2000/20ms`), driving **`general_profit` to `20.09 GiB`** and **`sharing_mib` to `9,917.5 MiB`**.
2. **Role `winserver` (`CA-Server` / AD DS / Root CA / `interview`) `4,096 MiB` Clamp (`Test 22` guard):**
   - **Fix:** [pnet-qemu-wrapper](../Patches/overlays/pnet-qemu-wrapper) clamps `IS_WINSERVER_ROLE=1` `4097..8192 MiB → 4096 MiB` (`PNET_KEEP_WINSERVER_RAM=1` opt-out); [sanitize-labs.py](../Patches/scripts/sanitize-labs.py) (`SANITIZER_VERSION = 22` at capture; **now `23` in `8.4.7`**) mirrors the clamp in `.unl` XML.
   - **Verified Live:** `CA-Server` (`winserver-S2012-R2-x64-interview`) booted cleanly at `4,096 MiB` with `RDP 30044` open, `706.1 MiB` RSS / `604.6 MiB` PSS / `0.0` swap / `2.6%` CPU (saves **`-2,288 MiB`** allocated vs `6,384 MiB`).
3. **`patch-netdevops-proxy.py` Python 3.14 Regex Fix:**
   - **Root Cause:** Pulling `rspnet/pnet-netdevops:latest` (`pnet-netdevops:1.0`) exposed a latent Python 3.14 `re.PatternError` (inline `(?ms)` mid-alternation at lines `76`, `132`, `223`).
   - **Fix:** [patch-netdevops-proxy.py](../Patches/scripts/patch-netdevops-proxy.py) moves `(?ms)` to the front of each regex; patched `pnet-netdevops:1.0` cleanly on `Satellite 1` (`--check` `[FIXED]`).

---

## 4. Rejected / Deferred Tests (What *Not* to Change)

| Candidate Tested | Result | Decision |
| :--- | :--- | :--- |
| **KSM `advisor_mode=scan-time` (default `200s` target)** | Throttled `pages_to_scan` `2000 → 500`, lost **`-276 MiB`** profit (`18,277 → 18,001 MiB`) | **REJECTED** — stay on `static` + `pnet-ksm-burst.py` |
| **`Manager` (`catmanager`) `24,576 → 20,480 MiB`** | Live resident usage reached **`23,299.8 MiB` RSS / `22,307.2 MiB` PSS** at `308%` CPU | **REJECTED** — **KEEP `24,576 MiB`** (`server_configs.json` pre-tuned for `24 GiB`) |
| **`C8K` (`catc8k`) `2 → 1 vCPU`** (`C8K-BR2-2` holdout test) | Host CPU dropped `132.2% → 95.1%` (`-28%`), **but** pinned `1` vCPU at `95.1%` | **REVERTED to `2 vCPU`** — `Satellite 1` VM bumped **`8 → 12` vCPUs** (`1×12`, verified live `nproc=12`) |
| **Permanent `8000/10ms` KSM** | Gained **`+978 MiB`** in `80s` then plateaued while burning `77.5%` of 1 core | **SUPERSEDED** by fixed `pnet-ksm-burst.py` (`heavy_mode=True`) |

---

## 5. Verification & Operational Notes

- **Pre-Start Backups & Placement:** Lab XML backed up to `/root/backups/SDWAN-Security-Automation-pre-sat1-20261228.unl`; `asav-9.24.1` (`ff1a6251…92d6c`) and `winserver-S2012-R2-x64-interview` (`cf206026…c712`) copied & SHA-256 verified on `Satellite 1`; all `29/29` nodes assigned to `Satellite 1` (`cluster_host=1`).
- **Pre-Shutdown Reminder:** Always run `request nms all stop` → `poweroff` inside `Manager` (and `Controller` / `Validator`) CLI before stopping nodes in PNetLab so Neo4j/Vault flush cleanly.
- **Applies Automatically to Other SD-WAN Labs:** `SDWAN.unl`, `0-SD-WAN - Default.unl`, `SDWAN-CCIE-EI-Topology.unl`, and Fortinet SD-WAN labs all inherit the `pnet-ksm-burst.py` `heavy_mode` fix and `winserver` role `4,096 MiB` clamp automatically.
