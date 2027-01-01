# Azam/Customization — 7 Distinct Dark Studio Skins & Default Theme Polish

This folder keeps PNetLab Go's upstream binaries intact and provides **7 unmistakably distinct dark Studio Skins** alongside **10 distinct built-in default themes** (`8.4.7resolute1` added `Harbor Blue`, `Mocha Dune`, and `Titanium OLED`; `Catppuccin Frappe` / `mint-teal` stays hidden) — all running at **`0px` `backdrop-filter` blur** and **`0` workspace CSS animations**.

## Architecture (Option B — Animated Login Halo + Zero-Blur Static Workspace)

- **Same native web stack as stock PNetLab:**
  - Plain hand-written CSS custom properties ([`overlays/pnetlab-azam-skins.css`](overlays/pnetlab-azam-skins.css) and [`overlays/pnetlab-default-themes.css`](overlays/pnetlab-default-themes.css)) — zero Sass/Tailwind/build step.
  - Plain CSP-clean vanilla JavaScript ([`overlays/pnetlab-azam-skins.js`](overlays/pnetlab-azam-skins.js) and [`overlays/pnetlab-default-themes.js`](overlays/pnetlab-default-themes.js)) — zero frameworks, zero `eval`, zero polling loops, debounced `MutationObserver`.
- **Zero Server Host CPU/RAM Overhead:** No extra daemons, services, or background containers. Static cached assets loaded alongside PNetLab's stock stylesheets.
- **Zero-Blur & Zero-Animation Parity (All `10 + 7` Visible Themes):**
  - On **`/login/`**: dot-matrix mesh, optically centered `[data-brand-logo]` inside a circular `90px` halo with GPU-composited `transform`/`opacity` animations (`prefers-reduced-motion` guarded), native `8.4.7` password eye toggle (no double-wrapping; legacy fallback retained), and `Default | HTML5` segmented console selector. Unloads completely after sign-in.
  - Inside **`/main/`**, **`/lab/topology`**, and **`/console/`**: **global `backdrop-filter: none !important`** (including `#lab-sidebar`, `#pnq-buttons`, `.topbar`, `.topnav`, `.subnav`, `.sidebar`, `.modal`, `.dialog`) and **zero active CSS animations** (including `.progress-bar.progress-bar-striped.active`), keeping browser memory and idle CPU minimal across both Studio Skins and built-in default themes.
  - Companion verifier: `Azam/Patches/scripts/patch-zero-blur-ui.py --check` (checks live zero-blur CSS + `document.hidden` guards on `eve-pnet` pollers).
- **Zero-Polling Quick Preview Card (`/main/#/labs`):** When a folder is selected and no individual lab is active, renders a static `#azam-quick-preview` KPI strip + `localStorage` recently-viewed lab list in the empty right inspector pane (hiding the duplicate stock `.pnq-labs__folder-meta` `<dl>` via CSS `:has()`).
- **Default Theme Polish (`html:not([data-azam-skin])`):** `pnetlab-default-themes.{css,js}` hides the overlapping `Catppuccin Frappe` (`mint-teal`) card so `10` distinct built-in themes remain visible (`Light`, `Dark teal`, `Nord`, `Dark`, `Solarized Light`, `High Contrast`, `High Contrast Light`, `Harbor Blue`, `Mocha Dune`, `Titanium OLED`), fixes select chevrons across all `10` themes, solid `#000`/`#fff` High Contrast backgrounds, contrast-safe spinner/alert, Nord Frost `#88c0d0`, and applies global `0px` blur + zero-workspace-animation rules.

## The 7 Distinct Dark Studio Skins (Zero Near-Duplicates)

| ID | Name | Hue Family | Palette Focus |
| :--- | :--- | :--- | :--- |
| `obsidian-linear` *(default)* | **Obsidian Linear** | Neutral Matte Graphite | `#0c0c0f` / `#15151a` + electric cyan (`#38bdf8`) — best contrast for every topology color |
| `cobalt-synth` | **Royal Cobalt Blue** | Deep Sapphire Blue | `#061533` / `#0d2452` + cobalt (`#2563eb` / `#60a5fa`) & warm amber spark (`#f59e0b`) |
| `oled-steel` | **OLED Steel** | Pure `#000000` Monochrome | `#000000` / `#0c0d10` + brushed steel (`#f3f4f6`) & emerald health (`#10b981`) *(renamed from `titanium-oled` to avoid colliding with `8.4.7`'s built-in `Titanium OLED` theme)* |
| `violet-cyber` | **Violet Cyber Horizon** | Purple / Violet | `#070514` / `#110d24` + royal iris (`#7e22ce` / `#c084fc`) & cyan (`#22d3ee`) |
| `crimson-ops` | **Crimson Telemetry** | Red / Rose | `#0a0608` / `#140c10` + ruby (`#be123c` / `#fb7185`) & amber (`#f59e0b`) |
| `amber-forge` | **Sunset Amber Forge** | Gold / Amber | `#0d0a07` / `#18120c` + molten gold (`#f59e0b` / `#fbbf24`) with obsidian ink |
| `acid-matrix` | **Tactical Lime NOC** | Olive / Lime Green | `#070c04` / `#101a0a` + vivid lime (`#a3e635`) & warm yellow (`#facc15`) |

## Installation, Verification & Rollback (on any PNetLab VM)

```bash
# Install overlays, HTML head hooks, stage bundle (/usr/local/lib/pnet-azam-customization), and APT post-upgrade survival hook
python3 Azam/Customization/scripts/install-azam-skins.py --apply

# Set and persist a default Studio skin for fresh/incognito browsers
python3 Azam/Customization/scripts/install-azam-skins.py --apply --default-skin obsidian-linear

# Verify installation and zero-blur / idle-JS guards without modifying files
python3 Azam/Customization/scripts/install-azam-skins.py --check
python3 Azam/Patches/scripts/patch-zero-blur-ui.py --check

# Cleanly remove Azam/Customization hooks and files without touching stock PNetLab or Azam/Patches
python3 Azam/Customization/scripts/install-azam-skins.py --rollback
```

Users and admins can switch live between all **10 visible built-in default themes** and all **7 dark Azam Studio Skins** in **Platform → System → Themes**.
