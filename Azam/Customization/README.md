# Azam/Customization — 7 Distinct Dark Studio Skins & Default Theme Polish

This folder keeps PNetLab Go's upstream binaries intact and provides **7 unmistakably distinct dark Studio Skins** alongside **10 distinct built-in default themes** (`8.4.7resolute1` added `Harbor Blue`, `Mocha Dune`, and `Titanium OLED`; duplicate `Catppuccin Frappe` / `mint-teal` card is deleted from the picker DOM) — all running at **`0px` `backdrop-filter` blur** and **`0` workspace CSS animations**.

## Architecture (Option B — Animated Login Halo + Zero-Blur Static Workspace)

- **Same native web stack as stock PNetLab:**
  - Plain hand-written CSS custom properties ([`overlays/pnetlab-azam-skins.css`](overlays/pnetlab-azam-skins.css) and [`overlays/pnetlab-default-themes.css`](overlays/pnetlab-default-themes.css)) — zero Sass/Tailwind/build step.
  - Plain CSP-clean vanilla JavaScript ([`overlays/pnetlab-azam-skins.js`](overlays/pnetlab-azam-skins.js) and [`overlays/pnetlab-default-themes.js`](overlays/pnetlab-default-themes.js)) — zero frameworks, zero `eval`, zero polling loops, debounced `MutationObserver`.
- **Zero Server Host CPU/RAM Overhead:** No extra daemons, services, or background containers. Static cached assets loaded alongside PNetLab's stock stylesheets.
- **Zero-Blur & Zero-Animation Parity (All `10 + 7` Visible Themes):**
  - On **`/login/`**: dot-matrix mesh, optically centered `[data-brand-logo]` inside a static zero-CPU conic-gradient halo by default (`login_halo = "static"`, optional `"spin"` toggle in **Platform → System → Themes**; `prefers-reduced-motion` guarded), native `8.4.7` password eye toggle, `Default | HTML5` segmented console selector, and **3 admin-selectable server-wide layouts** persisted in `studio-skin.json` (`pnet-extd` `<meta name="azam-login-layout">` injection — zero flash on fresh/incognito browsers): **`Wide Centered`** (`464px` card, default), **`Split Hero Deck`** (`928px` 2-column deck with responsive `< 860px` collapse), and **`Classic Compact`** (`400px` pre-Wave-2 proportions) across both Studio Skins and all `10` visible built-in default themes.
  - Inside **`/main/`**, **`/lab/topology`**, and **`/console/`**: **global `backdrop-filter: none !important`** (strips all `180` stock `8.4.7` blur rules including `#lab-sidebar`, `#pnq-buttons`, `.topbar`, `.topnav`, `.subnav`, `.sidebar`, `.modal`, `.dialog`) and **zero active CSS animations** (including `.progress-bar.progress-bar-striped.active`), keeping browser memory and idle CPU minimal across both Studio Skins and built-in default themes.
- **Futuristic Static HUD — Wave 1 (`#1`–`#7`, `549725a`) & Wave 2 (`#1`–`#7`, 0% CPU / 0 RAM):**
  - Dual-scale `24px`/`120px` CAD blueprint grid + chamfered `clip-path` and corner crosshair brackets on selected non-iso nodes (`.pnq-node.pnq-node--selected:not(.pnq-node--iso)`).
  - Semantic static node rings (`.pnq-node-visual--down` slate / `.pnq-node--busy` amber / `.pnq-node-visual--up` emerald, zero pulse) + color-coded protocol/link micro-pills (`.pnq-edge-badge--{danger,warn,netem}`, `.pnq-edge-util--{warn,hot}`).
  - Chamfered `/login/` card wrapped in a static `1px` L-bracket frame (`.azam-login-frame`) with monospace `tabular-nums` footer.
  - `1px` specular top-edge accent hairlines on `.card`, Labs panels, overlay panel headers, and all `10` visible built-in default themes (`pnetlab-default-themes.css`).
  - Tactile keycap bezels on the `?` shortcuts modal (`.pnq-help`, `.pnq-help__keys kbd`, `.pnq-hint-chip kbd`) and a framed Vector Mini-Map HUD (`.pnq-minimap-panel` top accent hairline + `MINIMAP · LIVE` tag, preserving Svelte Flow's `position: absolute` bottom-right anchor).
  - Pure-CSS miniature NOC wireframe swatches (`58×42px`, 7 stacked gradient layers, zero images/extra DOM) in `Platform → System → Themes`.
  - Monospace interface micro-pills (`.pnq-edge-iflabel`), top-left static HUD legend chip (`● UP · ● SEL · 0px BLUR`), split-console/capture accent sync, and `#pnq-wifi-legend` hint-pill de-overlap.
- **Zero-Polling Clickable Quick Preview Card (`/main/#/labs`):** Records clicked labs via `8.4.7`'s `tr[data-labpath]` / `[data-lab-select]` attributes into `localStorage` (`pnq.azam.recentLabs`) and renders a static `#azam-quick-preview` KPI strip, **Pinned Favorites** (`localStorage` `pnq.azam.pinnedLabs`, max `3`, clickable `★`/`☆` toggle), keyboard `Tab`/`Enter` `:focus-visible` ring, and clickable `Launch →` buttons in the empty right inspector pane (hiding the duplicate stock `.pnq-labs__folder-meta` `<dl>` across both Studio Skins and built-in themes via CSS `:has()`, with theme-adaptive `--pnq-*` fallbacks).
- **Cluster Role Scope (Master vs Satellite):** UI overlays, Studio skins, and `pnet-extd` `studio-skin.json` persistence serve strictly from the **Master** node (`role = master`). Satellites (`role = satellite`) are headless `:9050` compute workers with no browser UI; `install-azam-skins.py` guards against satellite installs (`is_satellite_role` + `--force-satellite`), and `custom-icons/` (`1,148` unique icons) are only needed on the host serving `/images/icons/`.
- **Default Theme Polish (`html:not([data-azam-skin])`):** `pnetlab-azam-skins.js` removes the duplicate `Catppuccin Frappe` (`mint-teal`) card from the picker DOM (and `pnetlab-default-themes.css` drops all `mint-teal` rules) so only `10` distinct built-in themes exist in the UI (`Light`, `Dark teal`, `Nord`, `Dark`, `Solarized Light`, `High Contrast`, `High Contrast Light`, `Harbor Blue`, `Mocha Dune`, `Titanium OLED`); fixes select chevrons across all `10` themes, solid `#000`/`#fff` High Contrast backgrounds, contrast-safe spinner/alert, Nord Frost `#88c0d0`, and applies global `0px` blur + zero-workspace-animation rules.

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

# Verify installation without modifying files
python3 Azam/Customization/scripts/install-azam-skins.py --check

# Cleanly remove Azam/Customization hooks and files without touching stock PNetLab or Azam/Patches
python3 Azam/Customization/scripts/install-azam-skins.py --rollback
```

Users and admins can switch live between all **10 visible built-in default themes** and all **7 dark Azam Studio Skins** in **Platform → System → Themes**.
