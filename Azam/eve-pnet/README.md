# EVE-NG PE 7.10 & v7.4.0-1 vs PNETLab Go (`8.4.7resolute1`) — Selected Feature Scope

**Reference Benchmarks:**
- `EVE-PE-BOOK-7.10-2026.pdf` (*EVE-NG PE Professional Edition Cookbook, Version 7.10, October 2026*, 289 pages)
- *EVE-NG Professional v7.4.0-1 Official Release Notes* (HTML5 Console Workspace & Smarter Consoles — **not yet documented in the v7.10 Cookbook**)

**Target Baseline:** `pnetlab-go 8.4.7resolute1` / `pnetlab-go-docker 8.4.7resolute1` + `Azam/Patches` (`F:\pnet-8.4.7`)
**Updated:** `v2.1.4-8.4.7` — clean `8.4.7resolute1` baseline (`d6dadb7` + Pass-2 cleanup + `374ae43`/`4f8e496`/`c99876f`/`b1543fd` deep-audit fixes): `pnet-airmesh` runs strictly in **sidecar mode** (`airhandler-shim.py` removed) so `8.4.7`'s native `airhandler.py` retains `airduct-walls.json` (64 walls, 1–60 dB attenuation), per-node TX power (`[x, y, dbm]`), and `AIRHANDLER_CPU` pinning; dead `apache2` reverse-proxy branches, legacy UUID tmp path, `CML.docx` (moved to `Azam/Docs/`), and unreferenced `c9800-*` guest-lab helpers removed; `apply-eve-pnet.py` strips Master-only artifacts on `standalone -> satellite` transitions; `split-workspace.js` aligns capture pane hiding with `8.4.7` `captures-init.js` (`visibility: hidden`); `ext.css` syncs with all `10` visible built-in themes (`harbor-blue`, `mocha-dune`, `titanium-oled` overhauled with distinct palettes; duplicate `mint-teal` deleted from picker DOM and CSS; `.ep-modal-backdrop` reserves `66px` top / `68px` bottom clearance above `#pnq-sysmon`); `3`-way `/login/` layout switcher (`wide-centered`, `split-hero`, `classic`) + static zero-CPU halo persisted in `studio-skin.json`; Azam Studio's `titanium-oled` skin is `oled-steel` (**OLED Steel**); `eve-pnet-selfheal` shares `/run/lock/pnet-azam-patches.lock`; and `pnet-extd` `handleMCPIntercept` proxies/merges `11` `wireless_*` tools with native `http://127.0.0.1:5701/mcp` (`EVE_PNET_MCP_UPSTREAM`, `45` tools incl. `console_send`, JSON + SSE).

> **Companion Additions:** See [PNETLab-Resolute-Master-Bugs-and-Fixes.md](file:///F:/pnet-8.4.7/Azam/Docs/PNETLab-Resolute-Master-Bugs-and-Fixes.md) Section 7 & 8 for server-side UI persistence (`/api/ext/studio-skin`, `/api/ext/ui-prefs`, `/api/ext/lab-ui`), `7` dark Studio skins (incl. `oled-steel`) + `10` distinct built-in themes via `pnetlab-default-themes.{css,js}`, `3`-way `/login/` layout switcher, theme-synced `ext.css`, and companion `Azam/Patches/scripts/` tools (`harden-host.sh` incl. `--allow-lan-password`, `gen-local-ca.sh`, and encrypted `pnet-backup.sh`).

---

## 1. Purpose

This folder (`Azam/eve-pnet/`) documents the **user-curated subset of 9 remaining EVE-NG Pro feature gaps** (from the v7.10 Cookbook + v7.4.0-1 Release Notes) that remain relevant on top of **PNETLab Go `8.4.7resolute1`** (`pnetlab-webd`, `pnetlab-execd`, `pnetlab-ctl`, `pnetlab-vpcshell`, Svelte islands, dashboard JS, `console/*`, and `Azam/Patches`).

*(Multi-Config Sets (`RUNNING_FILE` / `/api/labs/session/multi_cfg/*`), `docker_net`/`wg_net` System Settings, and `pnet0` IPv6 management shipped natively in `pnetlab-go 8.4.6resolute1` and continue in `8.4.7resolute1`, so all redundant code for those features remains excluded from `Azam/eve-pnet`.)*

Every item recorded here was verified directly against:
- Extracted `pnetlab-go_8.4.7resolute1_amd64.deb` payloads (`opt/unetlab/html/doc/ai/openapi.yaml`, `main/js/*.js`, `themes/default/islands/js/*.js`, `console/*`, `opt/unetlab/scripts/*`, `control/postinst`)
- `usr/sbin/pnetlab-webd`, `usr/sbin/pnetlab-execd`, and `usr/sbin/pnetlab-ctl` symbol/string inspections
- `Azam/Patches/` and `Azam/Docs/PNETLab-Resolute-Master-Bugs-and-Fixes.md`

---

## 2. Documents in This Folder

| File | Description |
| :--- | :--- |
| [README.md](file:///F:/pnet-8.4.7/Azam/eve-pnet/README.md) | Executive summary, curated parity matrix (`9` active gaps: `GAP-02`–`GAP-06` & `GAP-08`–`GAP-11`), and PNETLab-unique strengths to preserve |

---

## 3. Curated Scope Summary (9 Active Items in `v2.1.4-8.4.7`)

- **Remaining Missing / Partial EVE-NG Pro Features Implemented:** `9` (`GAP-02`, `GAP-03`, `GAP-04`, `GAP-05`, `GAP-06`, `GAP-08`, `GAP-09`, `GAP-10`, `GAP-11`)

| Domain | Selected EVE-NG Pro Capabilities | PNETLab Go `8.4.7` Native vs. `Azam/eve-pnet` Scope | Priority |
| :--- | :--- | :--- | :--- |
| **Consoles & User Policy** | Forced Console Mode (`GAP-02`: role defaults + per-protocol overrides) | **Mostly Native in `8.4.7` (~80%)** (`main/js/users.js:410,497` ships per-user `console_mode` `any`/`html5`/`native` + `console_locked`) -> `GAP-02` slimmed to per-**role** and per-protocol (`telnet`/`ssh`/`vnc`/`rdp`/`spice`/`html5-desktop`) overrides only (`scope="user"` removed) | P1 |
| **Lab Canvas & Hardware** | Custom Design Logical Topology Editor (`GAP-03`), Vendor OUI Presets & Multi-NIC MAC Pinning (`GAP-04`) | **Partial** (`pictures` editor removed; `8.4.6+` added single-`eth0` `firstmac` only -> `eve-pnet` adds Vendor OUI presets + multi-NIC `e1..eN` MAC pinning) | P1–P2 |
| **Traffic Filtering** | Arbitrary PCAP/BPF Traffic Filters + Colored Directional Link Overlay (`GAP-05`) | **Partial** (`/pnq-linkwatch.php` supports structured presets only, no raw BPF) | P2 |
| **Networking & Subnets UI** | Customizable `nat0` Subnet & Cross-Interface Collision Scanner (`GAP-06`) | **Partial** (`docker_net` & `wg_net` native in `8.4.6+`; `eve-pnet` provides `nat0` customization + collision scan) | P2–P3 |
| **Docker Ecosystem** | `dind` Stack Builder & Privilege Name Tags (`GAP-08`), UI/CLI Container `Commit`, Image `Save/Load .tar.zst` & `dc` CLI Helper (`GAP-09`) | **Partial** (catalog/ad-hoc pull/`rmi` exist; no `dind` workflow, UI commit, `.tar` save/load, or `dc` helper) | P2 |
| **HTML5 Console Workspace (v7.4.0-1)** | Redesigned HTML5 Console Workspace (`GAP-10`: split views, zero-drop tab drag, unified capture docking) | **Partial (Split View Missing)** — PNETLab already has docked/floating, resize, drag-drop tabs; `eve-pnet` adds multi-pane split views & capture docking | P1 |
| **Smarter Consoles (v7.4.0-1)** | Smarter, Customizable Consoles (`GAP-11`: pane output filters, split output diff, custom highlight triggers, VNC Macro / Scaling) | **Mostly Present (Minor Gaps)** — PNETLab already has 10-profile syntax highlighting, themes/fonts/colors, `vkbd` & paste dialog; `eve-pnet` adds custom triggers, pane filter, split diff & VNC Macro / Scaling | P2 |

---

## 4. PNETLab-Unique Strengths to Preserve

When implementing these selected features, **do not regress or replace** capabilities where PNETLab Go `8.4.7` + `Azam/Patches` already exceeds EVE-NG Pro:
- **Native Go Engine & SQLite WAL:** `/usr/sbin/pnetlab-webd`, `pnetlab-execd`, `pnetlab-ctl`, `pnetlab-vpcshell` (zero PHP runtime overhead).
- **Native `8.4.6+` / `8.4.7` Features:** Multi-Config Sets (`/api/labs/session/multi_cfg/*` + `RUNNING_FILE`), `docker_net`/`wg_net` System Settings, `pnet0` IPv6 management, single-`eth0` `firstmac`, `navlayout.js` (`Default` / `Classic` / `Hybrid`), `docker-node` version details (`#/docker-node/*`), `start_ready` checks, `line_label` decorations, `prep_lib.sh` FD pinning, `pnet-docker-nat.sh`, native `airhandler.py` walls (`airduct-walls.json`) + per-node TX power + `AIRHANDLER_CPU` pinning (preserved via sidecar mode), and `11` built-in themes (incl. `harbor-blue`, `mocha-dune`, `titanium-oled`).
- **AI Lab Builder & 45-Tool MCP Server:** Native `http://127.0.0.1:5701/mcp` (`Authorization: Bearer`, streamable HTTP; adds `console_send`) — `pnet-extd` proxies `/mcp` and `/mcp/` to `EVE_PNET_MCP_UPSTREAM` (default `http://127.0.0.1:5701/mcp`) merging `wireless_*` tools over JSON and SSE — plus `/api/labs/session/ai/{plan,build}` and OpenAPI drift-gated docs (`/doc/ai/`).
- **Observability Suite:** Protocol Inspector (`/pnq-prototrace.php`), BGP Best-Path Waterfall (`/pnq-bgppath.php`), Live Topology Overlays (`ospf`/`bgp`/`eigrp`/`stp`/`mst`/`route`), Live Per-Node Telemetry (`/pnq-telemetry.php`, `/pnq-nodestats.php`), and Wi-Fi RF Painter (`/pnq-wifi.php`).
- **Lab Validation & Assessment Engine:** YAML-backed server-executed node checks (`/api/labs/session/validation`) and Task PDF attachments (`/api/labs/session/tasks/pdf`).
- **Node Disk Commit / Save-As:** `nodes.commit` (`commit` to base image or `save_as` new QEMU image directory).
- **Smart Tag-Driven Annotations:** Hull/rect/pill dynamic group overlays around tagged nodes (`smart_annotations`).
- **Lab PKI & Mail/Self-Service Reset:** Built-in CA/cert issuance (`/pki/api.php`), SMTP templates, and token password resets.
- **Azam/Patches Hypervisor Stack:** `cache=none`, `MALLOC_ARENA_MAX=2`, `THP=never`, `pnet-ksm-burst`, ZRAM, ISE VirtIO initramfs auto-heal, SD-WAN/WLC/Cat9Kv RAM tuning, and Solution 1 `dpkg` self-healing.
