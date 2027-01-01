# EVE-NG PE 7.10 & v7.4.0-1 vs PNETLab Go (`8.4.6resolute1`) — Selected Feature Scope

**Reference Benchmarks:**
- `EVE-PE-BOOK-7.10-2026.pdf` (*EVE-NG PE Professional Edition Cookbook, Version 7.10, October 2026*, 289 pages)
- *EVE-NG Professional v7.4.0-1 Official Release Notes* (HTML5 Console Workspace & Smarter Consoles — **not yet documented in the v7.10 Cookbook**)

**Target Baseline:** `pnetlab-go 8.4.6resolute1` / `pnetlab-go-docker 8.4.6resolute1` + `Azam/Patches` (`E:\pnet-8.4.6`)
**Updated:** `v1.3.9-8.4.6` (`7dd41d5`) — removed native `8.4.6` overlaps (Multi-Config Sets & IPv6 management UI), scoped `GAP-06` strictly to `nat0` + route collision scanning, scoped `GAP-04` to Vendor OUI presets + Multi-NIC `e1..eN` MAC pinning, added server-authoritative persistence (`v1.3.3`–`v1.3.4`), expanded Studio skins to 8 dark themes (`v1.3.5-8.4.6`), synced `ext.css` with all 8 default themes (`v1.3.6-8.4.6`), fixed Link Hover HUD edge clearance (`v1.3.7-8.4.6`, `caecd4c`), shipped `header-guard.js` + `sanitize-labs.py` v18 for unified pure-XHTML SOP lab headings (`v1.3.8-8.4.6`, `4169ff8`), and polished `bpf-builder.js` stopped-lab placeholder & validation (`v1.3.9-8.4.6`, `7dd41d5`).

> **Post-`1.3.0` Additions:** See [PNETLab-Resolute-Master-Bugs-and-Fixes.md](file:///E:/pnet-8.4.6/Azam/Docs/PNETLab-Resolute-Master-Bugs-and-Fixes.md) Section 6 for `v1.3.3-8.4.6`–`v1.3.6-8.4.6` server-side UI persistence (`/api/ext/studio-skin`, `/api/ext/ui-prefs`, `/api/ext/lab-ui`), 8 dark Studio skins + default-theme polish overlays (`pnetlab-default-themes.{css,js}`), theme-synced `ext.css`, and companion `Azam/Patches/scripts/` tools (`harden-host.sh` incl. `--allow-lan-password`, `gen-local-ca.sh`, and encrypted `pnet-backup.sh`). `v1.3.7-8.4.6` (`caecd4c`) ships the Link Hover HUD clearance fix, `v1.3.8-8.4.6` (`4169ff8`) ships `header-guard.js` + `sanitize-labs.py` v18, and `v1.3.9-8.4.6` (`7dd41d5`) ships the stopped-lab `bpf-builder.js` select placeholder/validation (alongside `apply-fixes.py` `devices.json` mojibake fix & Studio file-input CSS; UI/script-only, zero Go rebuild).

---

## 1. Purpose

This folder (`Azam/eve-pnet/`) documents the **user-curated subset of 9 remaining EVE-NG Pro feature gaps** (from the v7.10 Cookbook + v7.4.0-1 Release Notes) that remain relevant on top of **PNETLab Go `8.4.6resolute1`** (`pnetlab-webd`, `pnetlab-execd`, `pnetlab-ctl`, Svelte islands, dashboard JS, `console/*`, and `Azam/Patches`).

*(Multi-Config Sets (`RUNNING_FILE` / `/api/labs/session/multi_cfg/*`), `docker_net`/`wg_net` System Settings, and `pnet0` IPv6 management shipped natively in `pnetlab-go 8.4.6resolute1`, so all redundant code for those features was removed from `Azam/eve-pnet`.)*

Every item recorded here was verified directly against:
- Extracted `pnetlab-go_8.4.6resolute1_amd64.deb` payloads (`opt/unetlab/html/doc/ai/openapi.yaml`, `main/js/*.js`, `themes/default/islands/js/*.js`, `console/*`, `opt/unetlab/scripts/*`, `control/postinst`)
- `usr/sbin/pnetlab-webd`, `usr/sbin/pnetlab-execd`, and `usr/sbin/pnetlab-ctl` symbol/string inspections
- `Azam/Patches/` and `Azam/Docs/PNETLab-Resolute-Master-Bugs-and-Fixes.md`

---

## 2. Documents in This Folder

| File | Description |
| :--- | :--- |
| [README.md](file:///E:/pnet-8.4.6/Azam/eve-pnet/README.md) | Executive summary, curated parity matrix (`9` active gaps: `GAP-02`–`GAP-06` & `GAP-08`–`GAP-11`), and PNETLab-unique strengths to preserve |

---

## 3. Curated Scope Summary (9 Active Items in `v1.3.0-8.4.6`)

- **Remaining Missing / Partial EVE-NG Pro Features Implemented:** `9` (`GAP-02`, `GAP-03`, `GAP-04`, `GAP-05`, `GAP-06`, `GAP-08`, `GAP-09`, `GAP-10`, `GAP-11`)

| Domain | Selected EVE-NG Pro Capabilities | PNETLab Go `8.4.6` Native vs. `Azam/eve-pnet` Scope | Priority |
| :--- | :--- | :--- | :--- |
| **Consoles & User Policy** | Forced Console Mode per User (`GAP-02`: `any` / `native` / `html5` / `html5-desktop`) | **Missing** (users freely toggle `set_html5`) -> enforced by `pnet-extd` + `users-console-policy.js` | P1 |
| **Lab Canvas & Hardware** | Custom Design Logical Topology Editor (`GAP-03`), Vendor OUI Presets & Multi-NIC MAC Pinning (`GAP-04`) | **Partial** (`pictures` editor removed; `8.4.6` added single-`eth0` `firstmac` only -> `eve-pnet` adds Vendor OUI presets + multi-NIC `e1..eN` MAC pinning) | P1–P2 |
| **Traffic Filtering** | Arbitrary PCAP/BPF Traffic Filters + Colored Directional Link Overlay (`GAP-05`) | **Partial** (`/pnq-linkwatch.php` supports structured presets only, no raw BPF) | P2 |
| **Networking & Subnets UI** | Customizable `nat0` Subnet & Cross-Interface Collision Scanner (`GAP-06`) | **Partial** (`docker_net` & `wg_net` native in `8.4.6`; `eve-pnet` provides `nat0` customization + collision scan) | P2–P3 |
| **Docker Ecosystem** | `dind` Stack Builder & Privilege Name Tags (`GAP-08`), UI/CLI Container `Commit`, Image `Save/Load .tar.zst` & `dc` CLI Helper (`GAP-09`) | **Partial** (catalog/ad-hoc pull/`rmi` exist; no `dind` workflow, UI commit, `.tar` save/load, or `dc` helper) | P2 |
| **HTML5 Console Workspace (v7.4.0-1)** | Redesigned HTML5 Console Workspace (`GAP-10`: split views, zero-drop tab drag, unified capture docking) | **Partial (Split View Missing)** — PNETLab already has docked/floating, resize, drag-drop tabs; `eve-pnet` adds multi-pane split views & capture docking | P1 |
| **Smarter Consoles (v7.4.0-1)** | Smarter, Customizable Consoles (`GAP-11`: pane output filters, split output diff, custom highlight triggers, VNC keystroke paste) | **Mostly Present (Minor Gaps)** — PNETLab already has 10-profile syntax highlighting, themes/fonts/colors, `vkbd`; `eve-pnet` adds custom triggers, pane filter, split diff & VNC paste | P2 |

---

## 4. PNETLab-Unique Strengths to Preserve

When implementing these selected features, **do not regress or replace** capabilities where PNETLab Go `8.4.6` + `Azam/Patches` already exceeds EVE-NG Pro:
- **Native Go Engine & SQLite WAL:** `/usr/sbin/pnetlab-webd`, `pnetlab-execd`, `pnetlab-ctl` (zero PHP runtime overhead).
- **Native `8.4.6` Features:** Multi-Config Sets (`/api/labs/session/multi_cfg/*` + `RUNNING_FILE`), `docker_net`/`wg_net` System Settings, `pnet0` IPv6 management, and single-`eth0` `firstmac`.
- **AI Lab Builder & 44-Tool MCP Server:** `/mcp/`, `/api/labs/session/ai/{plan,build}`, OpenAPI drift-gated docs (`/doc/ai/`).
- **Observability Suite:** Protocol Inspector (`/pnq-prototrace.php`), BGP Best-Path Waterfall (`/pnq-bgppath.php`), Live Topology Overlays (`ospf`/`bgp`/`eigrp`/`stp`/`mst`/`route`), Live Per-Node Telemetry (`/pnq-telemetry.php`, `/pnq-nodestats.php`), and Wi-Fi RF Painter (`/pnq-wifi.php`).
- **Lab Validation & Assessment Engine:** YAML-backed server-executed node checks (`/api/labs/session/validation`) and Task PDF attachments (`/api/labs/session/tasks/pdf`).
- **Node Disk Commit / Save-As:** `nodes.commit` (`commit` to base image or `save_as` new QEMU image directory).
- **Smart Tag-Driven Annotations:** Hull/rect/pill dynamic group overlays around tagged nodes (`smart_annotations`).
- **Lab PKI & Mail/Self-Service Reset:** Built-in CA/cert issuance (`/pki/api.php`), SMTP templates, and token password resets.
- **Azam/Patches Hypervisor Stack:** `cache=none`, `MALLOC_ARENA_MAX=2`, `THP=never`, `pnet-ksm-burst`, ZRAM, ISE VirtIO initramfs auto-heal, SD-WAN/WLC/Cat9Kv RAM tuning, and Solution 1 `dpkg` self-healing.
