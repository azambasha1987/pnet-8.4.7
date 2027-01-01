/* pnetlab-topology-overlays-enhancements.js — Universal Topology Overlays Fixes & Enhancements
 * Maintained in Azam/Patches/ for any PNetLab VM (Dark, Light, Solarized Light & High-Contrast themes,
 * standalone or cluster, Chrome & Firefox, any .deb release).
 * Fixes:
 *   - OV-BUG-01 / OV-V2-BUG-03: top >= 58px clearance, viewport clamp, Maximize & Escape close
 *   - OV-BUG-04 / OV-V2-BUG-01: Root refresh syncs BOTH added & stopped nodes
 *   - OV-V2-BUG-02: Clear resets latestResult; open Paths/Costs drawer live-updates on overlay switch
 *   - OV-BUG-05 / OV-V2-BUG-04: Theme-var CSS supporting Light + Solarized Light + Dark uniformly
 */
(function () {
  'use strict';
  if (window.__pnqOvEnhancerLoaded) return;
  window.__pnqOvEnhancerLoaded = true;

  var STYLE_ID = 'pnq-ov-azam-css';
  var ENH_MARKER = '/* AZAM-PATCH:OV-UI */';
  var latestResult = null;
  var latestProto = '';
  var activeChip = 'ALL';
  var activeQuery = '';
  var ovMo = null;
  var ovScanning = false;

  /* Wave 3: Device Tables state inside .pnq-ov-panel (zero idle timers/polls) */
  var dtState = {
    mode: 'overlays', // 'overlays' | 'tables'
    tab: 'routes',    // 'routes' | 'arp' | 'nat' | 'acl'
    nodeId: '',
    nodeName: '',
    nodes: [],
    data: null,
    aclBeforeByNode: {},
    loading: false,
    error: '',
    pktFields: null,
    tapDropped: false,
    hostIPs: [],
    syslogOpen: false,
    syslogActive: false,
    syslogPort: 514,
    syslogBridgeIP: '',
    syslogSnippet: '',
    syslogPush: false, // Decision 2B: ALWAYS unchecked by default!
    syslogLines: 0,
    syslogHits: [],
    syslogMsg: '',
    syslogWarn: '',
    ageTimer: 0,
    pollTimer: 0,
  };
  function dtEsc(s) {
    return String(s == null ? '' : s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
  }

  function ensureCss() {
    if (document.getElementById(STYLE_ID)) return;
    var st = document.createElement('style');
    st.id = STYLE_ID;
    st.textContent = [
      ENH_MARKER,
      /* OV-BUG-01: Clear .pnq-undo-bar & #pnq-nh-pill at top-right */
      '.pnq-ov-panel:not([data-pnq-dragged="1"]):not(.pnq-ov-max) { top: 58px !important; max-height: calc(100vh - 82px) !important; z-index: 100068 !important; }',
      '.pnq-ov-panel { width: 320px !important; max-width: calc(100vw - 24px) !important; }',
      '.pnq-ov-panel.pnq-ov-max { left: 16px !important; top: 58px !important; right: 16px !important; width: auto !important; max-width: none !important; max-height: calc(100vh - 76px) !important; z-index: 100068 !important; }',
      '.pnq-ov-p-hacts { display: inline-flex; align-items: center; gap: 4px; margin-left: auto; }',
      '.pnq-ov-p-maxbtn {',
      '  cursor: pointer; background: transparent; color: inherit; border: 1px solid var(--pnq-panel-border, #444c56);',
      '  border-radius: 5px; padding: 0 5px; font-size: 11px; line-height: 18px;',
      '}',
      '.pnq-ov-p-maxbtn:hover { border-color: var(--pnq-accent, #38bdf8); }',
      /* Root refresh button */
      '.pnq-ov-root-ref {',
      '  flex: 0 0 auto; height: 26px; padding: 0 7px; border-radius: 6px; cursor: pointer;',
      '  background: var(--pnq-hover-bg, rgba(148,163,184,0.16)); color: var(--pnq-chip-fg, #e6edf3);',
      '  border: 1px solid var(--pnq-panel-border, #444c56); font-size: 12px; line-height: 1;',
      '}',
      '.pnq-ov-root-ref:hover { border-color: var(--pnq-accent, #38bdf8); color: var(--pnq-accent, #38bdf8); }',
      /* Picker live search + protocol filter chips */
      '.pnq-ov-enh-pick { margin: 6px 0 4px; display: flex; flex-direction: column; gap: 5px; }',
      '.pnq-ov-q-row { display: flex; align-items: center; gap: 6px; }',
      '.pnq-ov-q {',
      '  flex: 1 1 auto; min-width: 0; height: 25px; padding: 2px 8px; border-radius: 6px; font-size: 11px;',
      '  background: var(--pnq-input-bg, #0d1117); color: var(--pnq-chip-fg, #e6edf3);',
      '  border: 1px solid var(--pnq-panel-border, #444c56);',
      '}',
      '.pnq-ov-q-cnt { font-size: 10px; color: var(--pnq-fg-dim, #8b949e); white-space: nowrap; }',
      '.pnq-ov-chips { display: flex; gap: 4px; flex-wrap: wrap; }',
      '.pnq-ov-chip {',
      '  padding: 1px 7px; border-radius: 999px; font-size: 10px; font-weight: 600; cursor: pointer;',
      '  background: var(--pnq-hover-bg, rgba(148,163,184,0.14)); color: var(--pnq-panel-fg, #c9d1d9);',
      '  border: 1px solid var(--pnq-panel-border, #444c56);',
      '}',
      '.pnq-ov-chip.is-on { background: var(--pnq-primary-btn-bg, #3c708a); color: var(--pnq-primary-btn-fg, #ffffff); border-color: var(--pnq-primary-btn-bg, #3c708a); }',
      '.pnq-ov-p-prow.pnq-ov-enh-hide { display: none !important; }',
      /* Legend distance drawer + export buttons */
      '.pnq-ov-acts { display: flex; gap: 5px; flex-wrap: wrap; margin-top: 6px; }',
      '.pnq-ov-act {',
      '  padding: 2px 8px; border-radius: 5px; font-size: 10.5px; cursor: pointer;',
      '  background: var(--pnq-hover-bg, rgba(148,163,184,0.14)); color: var(--pnq-chip-fg, #e6edf3);',
      '  border: 1px solid var(--pnq-panel-border, #444c56);',
      '}',
      '.pnq-ov-act:hover { border-color: var(--pnq-accent, #38bdf8); }',
      '.pnq-ov-dist {',
      '  margin-top: 6px; padding: 6px 8px; border-radius: 6px; font-size: 10.5px; max-height: 140px; overflow-y: auto;',
      '  background: var(--pnq-input-bg, #0d1117); border: 1px solid var(--pnq-panel-border, #444c56);',
      '  font-family: ui-monospace, "SF Mono", Menlo, monospace;',
      '}',
      '.pnq-ov-dist-row { display: flex; justify-content: space-between; gap: 8px; padding: 1px 0; }',
      /* OV-V2-BUG-04: Theme-variable based Light & Solarized Light readability */
      'html:not([data-azam-skin]):is(.pnq-light, [data-theme-profile="light"], [data-theme-profile="high-contrast-light"], [data-theme-profile="harbor-blue"]) .pnq-ov-panel.pnq-eve-panel-shell, html:not([data-azam-skin]).pnq-light .pnq-ov-panel.pnq-eve-panel-shell, .pnq-theme-light .pnq-ov-panel.pnq-eve-panel-shell { background: var(--pnq-panel-bg, #ffffff) !important; color: var(--pnq-panel-fg, #1f2328) !important; border-color: var(--pnq-panel-border, #cbd5e1) !important; }',
      'html:not([data-azam-skin]):is(.pnq-light, [data-theme-profile="light"], [data-theme-profile="high-contrast-light"], [data-theme-profile="harbor-blue"]) .pnq-ov-p-head.pnq-eve-shell-header, html:not([data-azam-skin]).pnq-light .pnq-ov-p-head.pnq-eve-shell-header, .pnq-theme-light .pnq-ov-p-head.pnq-eve-shell-header { background: var(--pnq-head-bg, #f1f5f9) !important; border-bottom-color: var(--pnq-panel-border, #cbd5e1) !important; }',
      'html:not([data-azam-skin]):is(.pnq-light, [data-theme-profile="light"], [data-theme-profile="high-contrast-light"], [data-theme-profile="harbor-blue"]) .pnq-ov-p-title, html:not([data-azam-skin]):is(.pnq-light, [data-theme-profile="light"], [data-theme-profile="high-contrast-light"], [data-theme-profile="harbor-blue"]) .pnq-ov-p-legtitle, html:not([data-azam-skin]).pnq-light .pnq-ov-p-title, html:not([data-azam-skin]).pnq-light .pnq-ov-p-legtitle, .pnq-theme-light .pnq-ov-p-title, .pnq-theme-light .pnq-ov-p-legtitle { color: var(--pnq-fg-strong, #0f172a) !important; }',
      'html:not([data-azam-skin]):is(.pnq-light, [data-theme-profile="light"], [data-theme-profile="high-contrast-light"], [data-theme-profile="harbor-blue"]) .pnq-ov-p-warn, html:not([data-azam-skin]):is(.pnq-light, [data-theme-profile="light"], [data-theme-profile="high-contrast-light"], [data-theme-profile="harbor-blue"]) .pnq-ov-p-off, html:not([data-azam-skin]):is(.pnq-light, [data-theme-profile="light"], [data-theme-profile="high-contrast-light"], [data-theme-profile="harbor-blue"]) .pnq-ov-p-reason, html:not([data-azam-skin]):is(.pnq-light, [data-theme-profile="light"], [data-theme-profile="high-contrast-light"], [data-theme-profile="harbor-blue"]) .pnq-ov-p-offhead,',
      'html:not([data-azam-skin]).pnq-light .pnq-ov-p-warn, html:not([data-azam-skin]).pnq-light .pnq-ov-p-off, html:not([data-azam-skin]).pnq-light .pnq-ov-p-reason, html:not([data-azam-skin]).pnq-light .pnq-ov-p-offhead,',
      '.pnq-theme-light .pnq-ov-p-warn, .pnq-theme-light .pnq-ov-p-off, .pnq-theme-light .pnq-ov-p-reason, .pnq-theme-light .pnq-ov-p-offhead { color: #9a5b00 !important; }',
      'html:not([data-azam-skin]):is(.pnq-light, [data-theme-profile="light"], [data-theme-profile="high-contrast-light"], [data-theme-profile="harbor-blue"]) .pnq-ov-p-ok, html:not([data-azam-skin]).pnq-light .pnq-ov-p-ok, .pnq-theme-light .pnq-ov-p-ok { color: #15803d !important; }',
      'html:not([data-azam-skin]):is(.pnq-light, [data-theme-profile="light"], [data-theme-profile="high-contrast-light"], [data-theme-profile="harbor-blue"]) .pnq-ov-p-hint, html:not([data-azam-skin]):is(.pnq-light, [data-theme-profile="light"], [data-theme-profile="high-contrast-light"], [data-theme-profile="harbor-blue"]) .pnq-ov-p-pmeta, html:not([data-azam-skin]):is(.pnq-light, [data-theme-profile="light"], [data-theme-profile="high-contrast-light"], [data-theme-profile="harbor-blue"]) .pnq-ov-p-note, html:not([data-azam-skin]):is(.pnq-light, [data-theme-profile="light"], [data-theme-profile="high-contrast-light"], [data-theme-profile="harbor-blue"]) .pnq-ov-q-cnt,',
      'html:not([data-azam-skin]).pnq-light .pnq-ov-p-hint, html:not([data-azam-skin]).pnq-light .pnq-ov-p-pmeta, html:not([data-azam-skin]).pnq-light .pnq-ov-p-note, html:not([data-azam-skin]).pnq-light .pnq-ov-q-cnt,',
      '.pnq-theme-light .pnq-ov-p-hint, .pnq-theme-light .pnq-ov-p-pmeta, .pnq-theme-light .pnq-ov-p-note, .pnq-theme-light .pnq-ov-q-cnt { color: var(--pnq-fg-dim, #475569) !important; }',
      'html:not([data-azam-skin]):is(.pnq-light, [data-theme-profile="light"], [data-theme-profile="high-contrast-light"], [data-theme-profile="harbor-blue"]) .pnq-ov-q, html:not([data-azam-skin]):is(.pnq-light, [data-theme-profile="light"], [data-theme-profile="high-contrast-light"], [data-theme-profile="harbor-blue"]) .pnq-ov-dist, html:not([data-azam-skin]):is(.pnq-light, [data-theme-profile="light"], [data-theme-profile="high-contrast-light"], [data-theme-profile="harbor-blue"]) .pnq-ov-panel select,',
      'html:not([data-azam-skin]).pnq-light .pnq-ov-q, html:not([data-azam-skin]).pnq-light .pnq-ov-dist, html:not([data-azam-skin]).pnq-light .pnq-ov-panel select,',
      '.pnq-theme-light .pnq-ov-q, .pnq-theme-light .pnq-ov-dist, .pnq-theme-light .pnq-ov-panel select { background: var(--pnq-input-bg, #ffffff) !important; color: var(--pnq-panel-fg, #0f172a) !important; border-color: var(--pnq-panel-border, #cbd5e1) !important; }',
      'html:not([data-azam-skin]):is(.pnq-light, [data-theme-profile="light"], [data-theme-profile="high-contrast-light"], [data-theme-profile="harbor-blue"]) .pnq-ov-p-prow, html:not([data-azam-skin]):is(.pnq-light, [data-theme-profile="light"], [data-theme-profile="high-contrast-light"], [data-theme-profile="harbor-blue"]) .pnq-ov-chip, html:not([data-azam-skin]):is(.pnq-light, [data-theme-profile="light"], [data-theme-profile="high-contrast-light"], [data-theme-profile="harbor-blue"]) .pnq-ov-act, html:not([data-azam-skin]):is(.pnq-light, [data-theme-profile="light"], [data-theme-profile="high-contrast-light"], [data-theme-profile="harbor-blue"]) .pnq-ov-root-ref, html:not([data-azam-skin]):is(.pnq-light, [data-theme-profile="light"], [data-theme-profile="high-contrast-light"], [data-theme-profile="harbor-blue"]) .pnq-ov-p-back, html:not([data-azam-skin]):is(.pnq-light, [data-theme-profile="light"], [data-theme-profile="high-contrast-light"], [data-theme-profile="harbor-blue"]) .pnq-ov-p-clear, html:not([data-azam-skin]):is(.pnq-light, [data-theme-profile="light"], [data-theme-profile="high-contrast-light"], [data-theme-profile="harbor-blue"]) .pnq-ov-p-swap, html:not([data-azam-skin]):is(.pnq-light, [data-theme-profile="light"], [data-theme-profile="high-contrast-light"], [data-theme-profile="harbor-blue"]) .pnq-ov-p-legfoot button,',
      'html:not([data-azam-skin]).pnq-light .pnq-ov-p-prow, html:not([data-azam-skin]).pnq-light .pnq-ov-chip, html:not([data-azam-skin]).pnq-light .pnq-ov-act, html:not([data-azam-skin]).pnq-light .pnq-ov-root-ref, html:not([data-azam-skin]).pnq-light .pnq-ov-p-back, html:not([data-azam-skin]).pnq-light .pnq-ov-p-clear, html:not([data-azam-skin]).pnq-light .pnq-ov-p-swap, html:not([data-azam-skin]).pnq-light .pnq-ov-p-legfoot button,',
      '.pnq-theme-light .pnq-ov-p-prow, .pnq-theme-light .pnq-ov-chip, .pnq-theme-light .pnq-ov-act, .pnq-theme-light .pnq-ov-root-ref, .pnq-theme-light .pnq-ov-p-back, .pnq-theme-light .pnq-ov-p-clear, .pnq-theme-light .pnq-ov-p-swap, .pnq-theme-light .pnq-ov-p-legfoot button { background: var(--pnq-hover-bg, #f8fafc) !important; color: var(--pnq-panel-fg, #0f172a) !important; border-color: var(--pnq-panel-border, #cbd5e1) !important; }',
      'html:not([data-azam-skin])[data-theme-profile="solarized-light"] .pnq-ov-panel.pnq-eve-panel-shell { background: #fdf6e3 !important; color: #073642 !important; border-color: #d6ceb6 !important; }',
      'html:not([data-azam-skin])[data-theme-profile="solarized-light"] .pnq-ov-p-head.pnq-eve-shell-header { background: #eee8d5 !important; border-bottom-color: #d6ceb6 !important; }',
      'html:not([data-azam-skin])[data-theme-profile="solarized-light"] .pnq-ov-q, html:not([data-azam-skin])[data-theme-profile="solarized-light"] .pnq-ov-dist, html:not([data-azam-skin])[data-theme-profile="solarized-light"] .pnq-ov-panel select { background: #fdf6e3 !important; color: #073642 !important; border-color: #d6ceb6 !important; }',
      'html:not([data-azam-skin])[data-theme-profile="solarized-light"] .pnq-ov-p-prow, html:not([data-azam-skin])[data-theme-profile="solarized-light"] .pnq-ov-chip, html:not([data-azam-skin])[data-theme-profile="solarized-light"] .pnq-ov-act, html:not([data-azam-skin])[data-theme-profile="solarized-light"] .pnq-ov-root-ref, html:not([data-azam-skin])[data-theme-profile="solarized-light"] .pnq-ov-p-clear { background: #eee8d5 !important; color: #073642 !important; border-color: #d6ceb6 !important; }',
      'html:not([data-azam-skin]):is(.pnq-light, [data-theme-profile="light"], [data-theme-profile="high-contrast-light"], [data-theme-profile="harbor-blue"]) .pnq-ov-chip.is-on, html:not([data-azam-skin]).pnq-light .pnq-ov-chip.is-on, .pnq-theme-light .pnq-ov-chip.is-on { background: var(--pnq-primary-btn-bg, #1d4ed8) !important; color: var(--pnq-primary-btn-fg, #ffffff) !important; border-color: var(--pnq-primary-btn-bg, #1d4ed8) !important; }',
      'html:not([data-azam-skin])[data-theme-profile="solarized-light"] .pnq-ov-chip.is-on { background: var(--pnq-primary-btn-bg, #1d6fa5) !important; color: var(--pnq-primary-btn-fg, #fdf6e3) !important; border-color: var(--pnq-primary-btn-bg, #1d6fa5) !important; }',
      'html:not([data-azam-skin]):is(.pnq-light, [data-theme-profile="light"], [data-theme-profile="high-contrast-light"], [data-theme-profile="harbor-blue"]) .pnq-ov-p-x, html:not([data-azam-skin]).pnq-light .pnq-ov-p-x, .pnq-theme-light .pnq-ov-p-x { color: var(--pnq-fg-dim, #334155) !important; }',
      'html:not([data-azam-skin]):is(.pnq-light, [data-theme-profile="light"], [data-theme-profile="high-contrast-light"], [data-theme-profile="harbor-blue"]) .pnq-ov-p-x:hover, html:not([data-azam-skin]).pnq-light .pnq-ov-p-x:hover, .pnq-theme-light .pnq-ov-p-x:hover { color: var(--pnq-fg-strong, #0f172a) !important; }',
      /* Wave 3: Device Tables inside .pnq-ov-panel (zero blur, zero idle anim, explicit tbody reset) */
      '.pnq-ov-panel.pnq-ov-dt-open:not(.pnq-ov-max) { width: 540px !important; max-width: calc(100vw - 24px) !important; }',
      '.pnq-ov-modetabs { display: flex; gap: 4px; padding: 6px 10px 0; border-bottom: 1px solid var(--pnq-panel-border, rgba(148,163,184,0.28)); }',
      '.pnq-ov-mtab { background: transparent; color: var(--pnq-fg-dim, #94a3b8); border: 1px solid transparent; border-bottom: none; border-radius: 6px 6px 0 0; padding: 4px 10px; font-size: 11px; font-weight: 600; cursor: pointer; }',
      '.pnq-ov-mtab:hover { color: var(--pnq-fg-strong, #f8fafc); }',
      '.pnq-ov-mtab.is-on { color: var(--pnq-fg-strong, #f8fafc); background: var(--pnq-input-bg, rgba(15,23,42,0.5)); border-color: var(--pnq-panel-border, rgba(148,163,184,0.34)); }',
      '.pnq-ov-dt-wrap { display: none; padding: 8px 10px 10px; flex-direction: column; gap: 7px; font-size: 11px; overflow-y: auto; max-height: calc(100vh - 170px); }',
      '.pnq-ov-panel.pnq-ov-dt-open .pnq-ov-dt-wrap { display: flex; }',
      '.pnq-ov-panel.pnq-ov-dt-open > :not(.pnq-ov-p-head):not(.pnq-ov-modetabs):not(.pnq-ov-dt-wrap) { display: none !important; }',
      '.pnq-ov-dt-bar { display: flex; align-items: center; gap: 5px; flex-wrap: wrap; }',
      '.pnq-ov-dt-sel { flex: 1 1 150px; min-width: 120px; height: 26px; padding: 2px 6px; border-radius: 5px; font-size: 11px; background: var(--pnq-input-bg, #0d1117); color: var(--pnq-panel-fg, #e2e8f0); border: 1px solid var(--pnq-panel-border, #444c56); }',
      '.pnq-ov-dt-subtabs { display: flex; gap: 3px; flex-wrap: wrap; align-items: center; }',
      '.pnq-ov-dt-age { margin-left: auto; font-size: 10px; color: var(--pnq-fg-dim, #94a3b8); white-space: nowrap; }',
      '.pnq-ov-dt-scroll { overflow-x: auto; overflow-y: auto; max-height: 290px; border: 1px solid var(--pnq-panel-border, rgba(148,163,184,0.28)); border-radius: 6px; background: var(--pnq-panel-bg, #15151a); }',
      '.pnq-ov-dt-tbl { width: 100%; border-collapse: collapse; margin: 0 !important; font-size: 10.5px; background: var(--pnq-panel-bg, #15151a) !important; color: var(--pnq-panel-fg, #e2e8f0) !important; }',
      '.pnq-ov-dt-tbl thead, .pnq-ov-dt-tbl tbody, .pnq-ov-dt-tbl tfoot, .pnq-ov-dt-tbl tr, .pnq-ov-dt-tbl th, .pnq-ov-dt-tbl td { background: transparent !important; color: var(--pnq-panel-fg, #e2e8f0) !important; }',
      '.pnq-ov-dt-tbl th { text-align: left; font-weight: 600; padding: 4px 7px; border-bottom: 1px solid var(--pnq-panel-border, rgba(148,163,184,0.32)); color: var(--pnq-fg-dim, #94a3b8) !important; white-space: nowrap; position: sticky; top: 0; background: var(--pnq-head-bg, #1f2430) !important; }',
      '.pnq-ov-dt-tbl td { padding: 3px 7px; border-top: 1px solid var(--pnq-hover-bg, rgba(148,163,184,0.14)); font-family: ui-monospace, Consolas, monospace; vertical-align: top; }',
      '.pnq-ov-dt-acl-hdr { padding: 4px 8px; font-weight: 700; font-size: 10.5px; background: var(--pnq-head-bg, rgba(148,163,184,0.12)); color: var(--pnq-fg-strong, #f8fafc); border-top: 1px solid var(--pnq-panel-border, rgba(148,163,184,0.25)); }',
      '.pnq-ov-dt-tbl tr.is-match-permit td { background: rgba(34,197,94,0.20) !important; color: #bbf7d0 !important; font-weight: 600 !important; }',
      '.pnq-ov-dt-tbl tr.is-match-deny td { background: rgba(239,68,68,0.22) !important; color: #fecaca !important; font-weight: 600 !important; }',
      '.pnq-ov-dt-badge { display: inline-block; padding: 1px 6px; border-radius: 999px; font-size: 9.5px; font-weight: 700; margin-right: 4px; vertical-align: middle; }',
      '.pnq-ov-dt-badge.exact { background: rgba(16,185,129,0.20); color: #34d399; border: 1px solid rgba(16,185,129,0.5); }',
      '.pnq-ov-dt-badge.verified { background: rgba(34,197,94,0.18); color: #4ade80; border: 1px solid rgba(34,197,94,0.45); }',
      '.pnq-ov-dt-badge.predicted { background: rgba(245,158,11,0.18); color: #fbbf24; border: 1px solid rgba(245,158,11,0.45); }',
      '.pnq-ov-dt-badge.wire-only { background: rgba(148,163,184,0.18); color: #cbd5e1; border: 1px solid rgba(148,163,184,0.45); }',
      '.pnq-ov-dt-matchbox { padding: 6px 8px; border-radius: 6px; border: 1px solid var(--pnq-panel-border, rgba(148,163,184,0.32)); background: var(--pnq-head-bg, rgba(148,163,184,0.08)); font-size: 10.5px; line-height: 1.45; }',
      '.pnq-ov-dt-syslog { border: 1px solid var(--pnq-panel-border, rgba(148,163,184,0.28)); border-radius: 6px; padding: 5px 8px; background: var(--pnq-head-bg, rgba(148,163,184,0.06)); font-size: 10.5px; }',
      '.pnq-ov-dt-syslog > summary { cursor: pointer; font-weight: 600; color: var(--pnq-fg-strong, #f8fafc); }',
      '.pnq-ov-dt-snip { margin: 5px 0; padding: 5px 7px; border-radius: 4px; font-family: ui-monospace, Consolas, monospace; font-size: 10px; white-space: pre-wrap; background: var(--pnq-input-bg, #0d1117); color: var(--pnq-panel-fg, #e2e8f0); border: 1px solid var(--pnq-panel-border, rgba(148,163,184,0.25)); }',
      '.pnq-ov-dt-pushlbl { display: flex; align-items: flex-start; gap: 6px; margin: 5px 0; cursor: pointer; font-size: 10px; line-height: 1.35; }',
      '.pnq-ov-dt-warn { color: #fbbf24; font-size: 10px; margin-top: 4px; }',
      '.pnq-ov-dt-err { color: #f87171; font-size: 10.5px; }',
      '.pnq-ov-dt-foot { font-size: 9.5px; color: var(--pnq-fg-dim, #94a3b8); padding-top: 2px; }',
      /* Compact link badges & zero-jitter transform container for collision-free parallel links */
      '.pnq-ov-role { font-size: 9.5px !important; line-height: 13px !important; padding: 0 4px !important; }',
      '.pnq-edge-util { font-size: 8.5px !important; line-height: 12px !important; padding: 0 4px !important; }',
      /* Wave 3 Light & Solarized Light overrides (strictly scoped — NO html:not([data-azam-skin]):is(.pnq-light, [data-theme-profile="light"], [data-theme-profile="high-contrast-light"], [data-theme-profile="harbor-blue"]) trap!) */
      'html:not([data-azam-skin]).pnq-light .pnq-ov-mtab.is-on, html:not([data-azam-skin])[data-theme-profile="light"] .pnq-ov-mtab.is-on, html:not([data-azam-skin])[data-theme-profile="harbor-blue"] .pnq-ov-mtab.is-on{ background: #f8fafc !important; color: #0f172a !important; border-color: #cbd5e1 !important; }',
      'html:not([data-azam-skin]).pnq-light .pnq-ov-mtab, html:not([data-azam-skin])[data-theme-profile="light"] .pnq-ov-mtab, html:not([data-azam-skin])[data-theme-profile="harbor-blue"] .pnq-ov-mtab{ color: #475569 !important; }',
      'html:not([data-azam-skin]).pnq-light .pnq-ov-dt-scroll, html:not([data-azam-skin])[data-theme-profile="light"] .pnq-ov-dt-scroll, html:not([data-azam-skin])[data-theme-profile="harbor-blue"] .pnq-ov-dt-scroll, html:not([data-azam-skin]).pnq-light .pnq-ov-dt-tbl, html:not([data-azam-skin])[data-theme-profile="light"] .pnq-ov-dt-tbl, html:not([data-azam-skin])[data-theme-profile="harbor-blue"] .pnq-ov-dt-tbl{ background: #ffffff !important; color: #0f172a !important; border-color: #cbd5e1 !important; }',
      'html:not([data-azam-skin]).pnq-light .pnq-ov-dt-tbl th, html:not([data-azam-skin])[data-theme-profile="light"] .pnq-ov-dt-tbl th, html:not([data-azam-skin])[data-theme-profile="harbor-blue"] .pnq-ov-dt-tbl th{ background: #f1f5f9 !important; color: #334155 !important; border-bottom-color: #cbd5e1 !important; }',
      'html:not([data-azam-skin]).pnq-light .pnq-ov-dt-tbl td, html:not([data-azam-skin])[data-theme-profile="light"] .pnq-ov-dt-tbl td, html:not([data-azam-skin])[data-theme-profile="harbor-blue"] .pnq-ov-dt-tbl td{ color: #0f172a !important; border-top-color: #e2e8f0 !important; }',
      'html:not([data-azam-skin]).pnq-light .pnq-ov-dt-tbl tr.is-match-permit td, html:not([data-azam-skin])[data-theme-profile="light"] .pnq-ov-dt-tbl tr.is-match-permit td, html:not([data-azam-skin])[data-theme-profile="harbor-blue"] .pnq-ov-dt-tbl tr.is-match-permit td{ background: #dcfce7 !important; color: #166534 !important; }',
      'html:not([data-azam-skin]).pnq-light .pnq-ov-dt-tbl tr.is-match-deny td, html:not([data-azam-skin])[data-theme-profile="light"] .pnq-ov-dt-tbl tr.is-match-deny td, html:not([data-azam-skin])[data-theme-profile="harbor-blue"] .pnq-ov-dt-tbl tr.is-match-deny td{ background: #fee2e2 !important; color: #991b1b !important; }',
      'html:not([data-azam-skin]).pnq-light .pnq-ov-dt-badge.exact, html:not([data-azam-skin])[data-theme-profile="light"] .pnq-ov-dt-badge.exact, html:not([data-azam-skin])[data-theme-profile="harbor-blue"] .pnq-ov-dt-badge.exact{ color: #065f46 !important; background: #d1fae5 !important; }',
      'html:not([data-azam-skin]).pnq-light .pnq-ov-dt-badge.verified, html:not([data-azam-skin])[data-theme-profile="light"] .pnq-ov-dt-badge.verified, html:not([data-azam-skin])[data-theme-profile="harbor-blue"] .pnq-ov-dt-badge.verified{ color: #166534 !important; background: #dcfce7 !important; }',
      'html:not([data-azam-skin]).pnq-light .pnq-ov-dt-badge.predicted, html:not([data-azam-skin])[data-theme-profile="light"] .pnq-ov-dt-badge.predicted, html:not([data-azam-skin])[data-theme-profile="harbor-blue"] .pnq-ov-dt-badge.predicted{ color: #92400e !important; background: #fef3c7 !important; }',
      'html:not([data-azam-skin]).pnq-light .pnq-ov-dt-badge.wire-only, html:not([data-azam-skin])[data-theme-profile="light"] .pnq-ov-dt-badge.wire-only, html:not([data-azam-skin])[data-theme-profile="harbor-blue"] .pnq-ov-dt-badge.wire-only{ color: #334155 !important; background: #e2e8f0 !important; }',
      'html:not([data-azam-skin]).pnq-light .pnq-ov-dt-snip, html:not([data-azam-skin])[data-theme-profile="light"] .pnq-ov-dt-snip, html:not([data-azam-skin])[data-theme-profile="harbor-blue"] .pnq-ov-dt-snip, html:not([data-azam-skin]).pnq-light .pnq-ov-dt-sel, html:not([data-azam-skin])[data-theme-profile="light"] .pnq-ov-dt-sel, html:not([data-azam-skin])[data-theme-profile="harbor-blue"] .pnq-ov-dt-sel{ background: #ffffff !important; color: #0f172a !important; border-color: #cbd5e1 !important; }',
      'html:not([data-azam-skin]).pnq-light .pnq-ov-dt-syslog > summary, html:not([data-azam-skin])[data-theme-profile="light"] .pnq-ov-dt-syslog > summary, html:not([data-azam-skin])[data-theme-profile="harbor-blue"] .pnq-ov-dt-syslog > summary, html:not([data-azam-skin]).pnq-light .pnq-ov-dt-acl-hdr, html:not([data-azam-skin])[data-theme-profile="light"] .pnq-ov-dt-acl-hdr, html:not([data-azam-skin])[data-theme-profile="harbor-blue"] .pnq-ov-dt-acl-hdr{ color: #0f172a !important; background: #f1f5f9 !important; }',
      'html:not([data-azam-skin]).pnq-light .pnq-ov-dt-warn, html:not([data-azam-skin])[data-theme-profile="light"] .pnq-ov-dt-warn, html:not([data-azam-skin])[data-theme-profile="harbor-blue"] .pnq-ov-dt-warn{ color: #92400e !important; }',
      'html:not([data-azam-skin]).pnq-light .pnq-ov-dt-err, html:not([data-azam-skin])[data-theme-profile="light"] .pnq-ov-dt-err, html:not([data-azam-skin])[data-theme-profile="harbor-blue"] .pnq-ov-dt-err{ color: #991b1b !important; }',
      'html:not([data-azam-skin])[data-theme-profile="solarized-light"] .pnq-ov-panel.pnq-eve-panel-shell { background: #fdf6e3 !important; color: #073642 !important; border-color: #d6ceb6 !important; }',
      'html:not([data-azam-skin])[data-theme-profile="solarized-light"] .pnq-ov-p-head.pnq-eve-shell-header { background: #eee8d5 !important; color: #073642 !important; border-bottom-color: #d6ceb6 !important; }',
      'html:not([data-azam-skin])[data-theme-profile="solarized-light"] .pnq-ov-p-title { color: #073642 !important; }',
      'html:not([data-azam-skin])[data-theme-profile="solarized-light"] .pnq-ov-mtab.is-on { background: #eee8d5 !important; color: #073642 !important; border-color: #d6ceb6 !important; }',
      'html:not([data-azam-skin])[data-theme-profile="solarized-light"] .pnq-ov-dt-scroll, html:not([data-azam-skin])[data-theme-profile="solarized-light"] .pnq-ov-dt-tbl, html:not([data-azam-skin])[data-theme-profile="solarized-light"] .pnq-ov-dt-sel, html:not([data-azam-skin])[data-theme-profile="solarized-light"] .pnq-ov-dt-snip { background: #fdf6e3 !important; color: #073642 !important; border-color: #d6ceb6 !important; }',
      'html:not([data-azam-skin])[data-theme-profile="solarized-light"] .pnq-ov-dt-tbl th, html:not([data-azam-skin])[data-theme-profile="solarized-light"] .pnq-ov-dt-acl-hdr, html:not([data-azam-skin])[data-theme-profile="solarized-light"] .pnq-ov-dt-syslog > summary { background: #eee8d5 !important; color: #073642 !important; border-color: #d6ceb6 !important; }',
      'html:not([data-azam-skin])[data-theme-profile="solarized-light"] .pnq-ov-dt-tbl td { color: #073642 !important; border-top-color: #e6dec8 !important; }',
      'html:not([data-azam-skin])[data-theme-profile="solarized-light"] .pnq-ov-dt-matchbox, html:not([data-azam-skin])[data-theme-profile="solarized-light"] .pnq-ov-dt-syslog { background: #eee8d5 !important; color: #073642 !important; border-color: #d6ceb6 !important; }'
    ].join('\n');
    (document.head || document.documentElement).appendChild(st);
  }

  function protoToken(meta) {
    var m = String(meta || '').trim().toUpperCase();
    if (!m) return '';
    if (m.indexOf('OSPF') >= 0 || /^O(\b|\*|\s|\/)/.test(m)) return 'O';
    if (m.indexOf('BGP') >= 0 || /^B(\b|\*|\s)/.test(m)) return 'B';
    if (m.indexOf('EIGRP') >= 0 || /^D(\b|\*|\s)/.test(m)) return 'D';
    if (m.indexOf('STATIC') >= 0 || /^S(\b|\*|\s)/.test(m)) return 'S';
    if (m.indexOf('DIRECT') >= 0 || m.indexOf('CONN') >= 0 || /^C(\b|\s)/.test(m)) return 'C';
    return '';
  }

  function applyPickerFilter(panel) {
    if (!panel) return;
    var list = panel.querySelector('.pnq-ov-p-list');
    if (!list) return;
    var rows = list.querySelectorAll('.pnq-ov-p-prow');
    var q = activeQuery.trim().toLowerCase();
    var shown = 0;
    rows.forEach(function (row) {
      var pfx = (row.querySelector('.pnq-ov-p-pfx') && row.querySelector('.pnq-ov-p-pfx').textContent) || '';
      var meta = (row.querySelector('.pnq-ov-p-pmeta') && row.querySelector('.pnq-ov-p-pmeta').textContent) || '';
      var text = (pfx + ' ' + meta).toLowerCase();
      var tok = protoToken(meta);
      var matchQ = !q || text.indexOf(q) >= 0;
      var matchP = activeChip === 'ALL' || tok === activeChip;
      var vis = matchQ && matchP;
      row.classList.toggle('pnq-ov-enh-hide', !vis);
      if (vis) shown++;
    });
    var cnt = panel.querySelector('.pnq-ov-q-cnt');
    var nextCnt = shown + ' / ' + rows.length;
    if (cnt && cnt.textContent !== nextCnt) cnt.textContent = nextCnt;
  }

  function ensurePickerBar(panel) {
    var list = panel.querySelector('.pnq-ov-p-list');
    if (!list) return;
    var bar = panel.querySelector('.pnq-ov-enh-pick');
    if (!bar) {
      bar = document.createElement('div');
      bar.className = 'pnq-ov-enh-pick';
      var qRow = document.createElement('div');
      qRow.className = 'pnq-ov-q-row';
      var inp = document.createElement('input');
      inp.type = 'text';
      inp.className = 'pnq-ov-q';
      inp.placeholder = 'Filter prefix, VLAN, proto, next-hop...';
      inp.value = activeQuery;
      inp.addEventListener('input', function () {
        activeQuery = inp.value;
        applyPickerFilter(panel);
      });
      var cnt = document.createElement('span');
      cnt.className = 'pnq-ov-q-cnt';
      qRow.append(inp, cnt);

      var chips = document.createElement('div');
      chips.className = 'pnq-ov-chips';
      ['ALL', 'O', 'B', 'D', 'S', 'C'].forEach(function (c) {
        var b = document.createElement('button');
        b.type = 'button';
        b.className = 'pnq-ov-chip' + (activeChip === c ? ' is-on' : '');
        b.dataset.chip = c;
        b.textContent = c === 'ALL' ? 'All' : c;
        b.onclick = function () {
          activeChip = c;
          chips.querySelectorAll('.pnq-ov-chip').forEach(function (x) {
            x.classList.toggle('is-on', x.dataset.chip === c);
          });
          applyPickerFilter(panel);
        };
        chips.appendChild(b);
      });
      bar.append(qRow, chips);
      list.parentNode.insertBefore(bar, list);
    }
    var hasProtos = false;
    list.querySelectorAll('.pnq-ov-p-pmeta').forEach(function (m) {
      if (protoToken(m.textContent)) hasProtos = true;
    });
    var chipsWrap = bar.querySelector('.pnq-ov-chips');
    if (chipsWrap) chipsWrap.style.display = hasProtos ? 'flex' : 'none';
    applyPickerFilter(panel);
  }

  /* OV-V2-BUG-01: Sync BOTH newly booted AND stopped/wiped running nodes in #pnq-ov-root */
  function ensureRootRefresh(panel) {
    var sel = panel.querySelector('#pnq-ov-root');
    if (!sel || sel.parentElement.querySelector('.pnq-ov-root-ref')) return;
    var btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'pnq-ov-root-ref';
    btn.title = 'Refresh running console nodes (/pnq-overlay.php?list=1)';
    btn.textContent = '↻';
    btn.onclick = function () {
      btn.disabled = true;
      fetch('/pnq-overlay.php?list=1', { credentials: 'same-origin' })
        .then(function (r) { return r && r.ok ? r.json() : null; })
        .then(function (j) {
          if (!j || !Array.isArray(j.nodes)) return;
          var prev = String(sel.value || '');
          var liveIds = new Set(j.nodes.map(function (n) { return String(n.node_id); }));
          Array.from(sel.options).forEach(function (o) {
            if (!o.value || !liveIds.has(String(o.value))) o.remove();
          });
          var existing = new Set(Array.from(sel.options).map(function (o) { return String(o.value); }));
          j.nodes.forEach(function (n) {
            var id = String(n.node_id);
            if (!existing.has(id)) {
              var opt = document.createElement('option');
              opt.value = id;
              opt.textContent = n.name || ('Node ' + id);
              sel.appendChild(opt);
            }
          });
          if (j.nodes.length === 0) {
            var emptyOpt = document.createElement('option');
            emptyOpt.value = '';
            emptyOpt.textContent = '(no running console nodes)';
            sel.appendChild(emptyOpt);
            sel.value = '';
          } else if (prev && liveIds.has(prev)) {
            sel.value = prev;
          } else {
            sel.value = String(j.nodes[0].node_id);
          }
          sel.dispatchEvent(new Event('change', { bubbles: true }));
        })
        .catch(function () {})
        .finally(function () { btn.disabled = false; });
    };
    sel.insertAdjacentElement('afterend', btn);
  }

  function ensureHeaderTools(panel) {
    var head = panel.querySelector('.pnq-ov-p-head');
    var xBtn = head && head.querySelector('.pnq-ov-p-x');
    if (head && xBtn && !head.querySelector('.pnq-ov-p-maxbtn')) {
      var wrap = document.createElement('span');
      wrap.className = 'pnq-ov-p-hacts';
      var maxBtn = document.createElement('button');
      maxBtn.type = 'button';
      maxBtn.className = 'pnq-ov-p-maxbtn';
      maxBtn.textContent = '⤢';
      maxBtn.title = 'Maximize / Restore Overlays (Esc closes)';
      maxBtn.onclick = function (ev) {
        ev.stopPropagation();
        var on = panel.classList.toggle('pnq-ov-max');
        maxBtn.textContent = on ? '⤡' : '⤢';
      };
      head.insertBefore(wrap, xBtn);
      wrap.append(maxBtn, xBtn);
    }
    var clrBtn = panel.querySelector('.pnq-ov-p-clear');
    if (clrBtn && !clrBtn.dataset.ovResetBound) {
      clrBtn.dataset.ovResetBound = '1';
      clrBtn.addEventListener('click', function () {
        latestResult = null;
        var distDrawer = panel.querySelector('.pnq-ov-dist');
        if (distDrawer) { distDrawer.innerHTML = ''; distDrawer.style.display = 'none'; }
        var distBtn = panel.querySelector('.pnq-ov-act.is-on');
        if (distBtn) distBtn.classList.remove('is-on');
      });
    }
    var backBtn = panel.querySelector('.pnq-ov-p-back');
    if (backBtn && !backBtn.dataset.ovResetBound) {
      backBtn.dataset.ovResetBound = '1';
      backBtn.addEventListener('click', function () {
        latestResult = null;
      });
    }
  }

  function renderDistDrawer(panel) {
    var drawer = panel && panel.querySelector('.pnq-ov-dist');
    if (!drawer || drawer.style.display === 'none') return;
    var res = latestResult || {};
    var sig = '';
    try { sig = JSON.stringify(res); } catch (_) { sig = String(Date.now()); }
    if (drawer.dataset.pnqSig === sig && drawer.childNodes.length > 0) return;
    drawer.dataset.pnqSig = sig;
    drawer.innerHTML = '';
    var dist = res.dist || {};
    var keys = Object.keys(dist);
    if (keys.length) {
      keys.forEach(function (k) {
        var row = document.createElement('div');
        row.className = 'pnq-ov-dist-row';
        var l = document.createElement('span');
        l.textContent = 'Node ' + k;
        var r = document.createElement('strong');
        r.textContent = dist[k] == null ? 'unreachable' : String(dist[k]);
        row.append(l, r);
        drawer.appendChild(row);
      });
    } else if (Array.isArray(res.edges) && res.edges.length) {
      res.edges.filter(function (e) { return e.in_tree || e.in_path || e.forwarding || e.blocked || e.ecmp; }).forEach(function (e) {
        var row = document.createElement('div');
        row.className = 'pnq-ov-dist-row';
        row.textContent = e.a + (e.a_if ? ':' + e.a_if : '') + ' -> ' + e.b + (e.b_if ? ':' + e.b_if : '') + (e.metric != null ? ' (' + e.metric + ')' : '');
        drawer.appendChild(row);
      });
    } else {
      drawer.textContent = 'Active overlay summary loaded from live consoles.';
    }
  }

  function buildMarkdown(panel) {
    var title = (panel && panel.querySelector('.pnq-ov-p-legtitle') && panel.querySelector('.pnq-ov-p-legtitle').textContent.trim()) || 'Topology Overlay';
    var lines = ['# ' + title, ''];
    var res = latestResult || {};
    lines.push('- Protocol: `' + (res.proto || latestProto || 'unknown') + '`');
    lines.push('- Root Node ID: `' + (res.root != null ? res.root : '-') + '`');
    if (res.prefix) lines.push('- Prefix: `' + res.prefix + '`');
    if (res.vlan != null) lines.push('- VLAN: `' + res.vlan + '`');
    if (res.instance != null) lines.push('- MST Instance: `' + res.instance + '`');
    lines.push('');
    var edges = Array.isArray(res.edges) ? res.edges : [];
    if (edges.length) {
      lines.push('## Edges (' + edges.length + ')');
      edges.forEach(function (e) {
        var ifs = (e.a_if || e.b_if) ? ' [' + (e.a_if || '?') + ' <-> ' + (e.b_if || '?') + ']' : '';
        var flags = [];
        if (e.in_tree) flags.push('in_tree');
        if (e.in_path) flags.push('in_path');
        if (e.forwarding) flags.push('forwarding');
        if (e.backup) flags.push('backup');
        if (e.blocked) flags.push('blocked');
        if (e.ecmp || e.lb) flags.push('ECMP');
        lines.push('- Node `' + e.a + '` <-> Node `' + e.b + '`' + ifs + (flags.length ? ' — ' + flags.join(', ') : ''));
      });
      lines.push('');
    }
    if (res.dist && Object.keys(res.dist).length) {
      lines.push('## Distances');
      Object.keys(res.dist).sort().forEach(function (k) {
        lines.push('- Node `' + k + '`: `' + res.dist[k] + '`');
      });
      lines.push('');
    }
    if (Array.isArray(res.notes) && res.notes.length) {
      lines.push('## Notes & Warnings');
      res.notes.forEach(function (n) { lines.push('- ' + n); });
    }
    return lines.join('\n');
  }

  function ensureLegendTools(panel) {
    var leg = panel.querySelector('.pnq-ov-p-legend');
    if (!leg) return;
    var foot = leg.querySelector('.pnq-ov-p-legfoot');
    if (!foot || leg.querySelector('.pnq-ov-acts')) return;

    var acts = document.createElement('div');
    acts.className = 'pnq-ov-acts';

    var distBtn = document.createElement('button');
    distBtn.type = 'button';
    distBtn.className = 'pnq-ov-act';
    distBtn.textContent = 'Paths / Costs';

    var mdBtn = document.createElement('button');
    mdBtn.type = 'button';
    mdBtn.className = 'pnq-ov-act';
    mdBtn.textContent = 'Copy MD';
    mdBtn.onclick = function () {
      var md = buildMarkdown(panel);
      if (navigator.clipboard && navigator.clipboard.writeText) {
        navigator.clipboard.writeText(md).catch(function () {});
      }
      mdBtn.textContent = 'Copied!';
      setTimeout(function () { mdBtn.textContent = 'Copy MD'; }, 1200);
    };

    var jsBtn = document.createElement('button');
    jsBtn.type = 'button';
    jsBtn.className = 'pnq-ov-act';
    jsBtn.textContent = 'Export JSON';
    jsBtn.onclick = function () {
      var blob = new Blob([JSON.stringify(latestResult || {}, null, 2)], { type: 'application/json' });
      var a = document.createElement('a');
      a.href = URL.createObjectURL(blob);
      a.download = 'topology-overlay-' + (latestProto || 'export') + '.json';
      a.click();
      setTimeout(function () { URL.revokeObjectURL(a.href); }, 1000);
    };

    var drawer = document.createElement('div');
    drawer.className = 'pnq-ov-dist';
    drawer.style.display = 'none';

    distBtn.onclick = function () {
      var show = drawer.style.display === 'none';
      drawer.style.display = show ? 'block' : 'none';
      distBtn.classList.toggle('is-on', show);
      if (show) renderDistDrawer(panel);
    };

    acts.append(distBtn, mdBtn, jsBtn);
    leg.insertBefore(acts, foot);
    leg.insertBefore(drawer, foot);
  }

  /* Wave 3: Device Tables (Routes / ARP / NAT / Access lists + Decision 2B ACL Syslog) */
  function dtFormatAge(tsSec) {
    if (!tsSec) return 'Not read yet';
    var d = Math.max(0, Math.floor(Date.now() / 1000 - tsSec));
    if (d < 5) return 'Read from device just now';
    if (d < 60) return 'Read from device ' + d + 's ago';
    return 'Read from device ' + Math.floor(d / 60) + 'm ' + (d % 60) + 's ago';
  }
  function dtLoadNodes(panel) {
    return fetch('/pnq-overlay.php?list=1', { credentials: 'same-origin' })
      .then(function (r) { return r && r.ok ? r.json() : null; })
      .then(function (j) {
        if (!j || !Array.isArray(j.nodes)) return [];
        dtState.nodes = j.nodes;
        if (!dtState.nodeId && dtState.nodeName) {
          var hit = j.nodes.find(function (n) { return String(n.name || '').toLowerCase() === dtState.nodeName.toLowerCase(); });
          if (hit) dtState.nodeId = String(hit.node_id);
        }
        if (!dtState.nodeId && j.nodes.length) {
          dtState.nodeId = String(j.nodes[0].node_id);
          dtState.nodeName = j.nodes[0].name || '';
        }
        dtRender(panel);
        return j.nodes;
      }).catch(function () { return []; });
  }
  function dtFetchTables(panel, tables) {
    if (!dtState.nodeId && !dtState.nodeName) { dtState.error = 'Select a running node first.'; dtRender(panel); return Promise.resolve(null); }
    dtState.loading = true;
    dtState.error = '';
    dtRender(panel);
    var prevAcl = dtState.nodeId && dtState.aclBeforeByNode[dtState.nodeId];
    var body = {
      node_id: dtState.nodeId,
      node_name: dtState.nodeName,
      tables: tables || ['routes', 'arp', 'nat', 'acl'],
      pkt_fields: dtState.pktFields || undefined,
      acl_before: prevAcl || undefined,
      syslog_hits: dtState.syslogHits.length ? dtState.syslogHits : undefined,
      tap_dropped: !!dtState.tapDropped,
    };
    return fetch('/api/ext/device-tables', {
      method: 'POST', credentials: 'same-origin',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    }).then(function (r) {
      return r.json().then(function (j) { return { ok: r.ok, j: j }; });
    }).then(function (res) {
      dtState.loading = false;
      if (!res.ok || !res.j || res.j.status !== 'success') {
        dtState.error = (res.j && (res.j.message || res.j.error)) || 'Failed to read device tables.';
        dtRender(panel);
        return null;
      }
      var d = res.j.data || {};
      if (d.acls && d.acls.length && dtState.nodeId) {
        if (!dtState.data || dtState.data.node_id !== dtState.nodeId) {
          // first snapshot for this node
        }
        // Keep previous snapshot for next delta check while storing latest in data
        dtState.aclBeforeByNode[dtState.nodeId] = (dtState.data && dtState.data.node_id === dtState.nodeId && dtState.data.acls) ? dtState.data.acls : d.acls;
      }
      dtState.data = d;
      if (d.node_id) dtState.nodeId = String(d.node_id);
      if (d.node_name) dtState.nodeName = String(d.node_name);
      if (Array.isArray(d.host_ips) && d.host_ips.length) {
        dtState.hostIPs = d.host_ips;
        if (!dtState.syslogBridgeIP) dtState.syslogBridgeIP = d.host_ips[0];
      }
      if (!dtState.syslogSnippet && dtState.syslogBridgeIP) {
        dtState.syslogSnippet = 'conf t\n logging host ' + dtState.syslogBridgeIP + '\n logging trap informational\nend';
      }
      dtRender(panel);
      return d;
    }).catch(function (err) {
      dtState.loading = false;
      dtState.error = String(err || 'Network error');
      dtRender(panel);
      return null;
    });
  }
  function dtStartSyslog(panel) {
    dtState.syslogWarn = '';
    dtState.syslogMsg = 'Starting UDP listener...';
    dtRender(panel);
    var payload = {
      bridge_ip: dtState.syslogBridgeIP || '',
      max_sec: 60,
      push_config: !!dtState.syslogPush,
      push_node_ids: (dtState.syslogPush && dtState.nodeId) ? [dtState.nodeId] : [],
    };
    return fetch('/api/ext/acl-syslog/start', {
      method: 'POST', credentials: 'same-origin',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    }).then(function (r) { return r.json().then(function (j) { return { ok: r.ok, j: j }; }); })
      .then(function (res) {
        if (!res.ok || !res.j || res.j.status !== 'success') {
          dtState.syslogMsg = '';
          dtState.syslogWarn = (res.j && res.j.message) || 'Failed to start ACL syslog listener.';
          dtRender(panel);
          return false;
        }
        var d = res.j.data || {};
        dtState.syslogActive = true;
        dtState.syslogPort = d.port || 514;
        dtState.syslogBridgeIP = d.bridge_ip || dtState.syslogBridgeIP;
        dtState.syslogSnippet = d.suggested_snippet || dtState.syslogSnippet;
        dtState.syslogLines = 0;
        dtState.syslogHits = [];
        var pushed = Array.isArray(d.pushed_nodes) && d.pushed_nodes.length ? (' · Temp pushed (no save): ' + d.pushed_nodes.join(', ')) : '';
        dtState.syslogMsg = 'Listening UDP/' + dtState.syslogPort + ' on ' + (dtState.syslogBridgeIP || '0.0.0.0') + pushed;
        if (Array.isArray(d.push_errors) && d.push_errors.length) {
          dtState.syslogWarn = d.push_errors.join(' | ');
        }
        if (dtState.pollTimer) clearInterval(dtState.pollTimer);
        dtState.pollTimer = setInterval(function () {
          if (!dtState.syslogActive || !document.querySelector('.pnq-ov-panel')) {
            clearInterval(dtState.pollTimer); dtState.pollTimer = 0; return;
          }
          fetch('/api/ext/acl-syslog/events', { credentials: 'same-origin' })
            .then(function (rr) { return rr && rr.ok ? rr.json() : null; })
            .then(function (jj) {
              if (!jj || !jj.data) return;
              dtState.syslogActive = !!jj.data.active;
              dtState.syslogLines = jj.data.line_count || 0;
              dtState.syslogHits = Array.isArray(jj.data.hits) ? jj.data.hits : [];
              if (Array.isArray(jj.data.revert_warnings) && jj.data.revert_warnings.length) {
                dtState.syslogWarn = jj.data.revert_warnings.join(' | ');
              }
              if (!dtState.syslogActive && dtState.pollTimer) {
                clearInterval(dtState.pollTimer); dtState.pollTimer = 0;
              }
              dtRender(document.querySelector('.pnq-ov-panel'));
            }).catch(function () {});
        }, 1200);
        dtRender(panel);
        return true;
      }).catch(function (e) {
        dtState.syslogWarn = String(e);
        dtRender(panel);
        return false;
      });
  }
  function dtStopSyslog(panel) {
    if (dtState.pollTimer) { clearInterval(dtState.pollTimer); dtState.pollTimer = 0; }
    return fetch('/api/ext/acl-syslog/stop', {
      method: 'POST', credentials: 'same-origin',
      headers: { 'Content-Type': 'application/json' },
      body: '{}',
    }).then(function (r) { return r.json().then(function (j) { return { ok: r.ok, j: j }; }); })
      .then(function (res) {
        dtState.syslogActive = false;
        var d = (res.j && res.j.data) || {};
        dtState.syslogLines = d.line_count || dtState.syslogLines;
        dtState.syslogHits = Array.isArray(d.hits) ? d.hits : dtState.syslogHits;
        var rev = Array.isArray(d.reverted_nodes) && d.reverted_nodes.length ? (' · Reverted (running-config only): ' + d.reverted_nodes.join(', ')) : '';
        dtState.syslogMsg = 'Stopped (' + dtState.syslogLines + ' lines, ' + dtState.syslogHits.length + ' ACL hits)' + rev;
        if (Array.isArray(d.revert_warnings) && d.revert_warnings.length) {
          dtState.syslogWarn = d.revert_warnings.join(' | ');
        }
        dtRender(panel);
        return d;
      }).catch(function (e) {
        dtState.syslogActive = false;
        dtState.syslogWarn = String(e);
        dtRender(panel);
        return null;
      });
  }
  function dtRenderTableHtml(d) {
    if (!d) return '<div style="padding:10px;opacity:0.8">Click <b>Read again</b> to fetch live tables from the selected node via consolemux.</div>';
    if (!d.supported) {
      return '<div style="padding:10px"><span class="pnq-ov-dt-badge wire-only">Wire-only</span> ' +
        'No CLI table parser for this device template. Use Network Watcher TAP capture for wire-only observations.</div>';
    }
    if (dtState.tab === 'routes') {
      var rts = Array.isArray(d.routes) ? d.routes : [];
      if (!rts.length) return '<div style="padding:10px;opacity:0.8">No routes parsed.</div>';
      return '<table class="pnq-ov-dt-tbl"><thead><tr><th>Prefix</th><th>Proto</th><th>AD/Metric</th><th>Next-hop</th><th>Iface</th></tr></thead><tbody>' +
        rts.map(function (r) {
          var adm = (r.ad != null || r.metric != null) ? ((r.ad != null ? r.ad : '-') + '/' + (r.metric != null ? r.metric : '-')) : '-';
          return '<tr><td>' + dtEsc(r.prefix) + '</td><td>' + dtEsc(r.proto) + '</td><td>' + dtEsc(adm) + '</td><td>' + dtEsc(r.via) + '</td><td>' + dtEsc(r.iface) + '</td></tr>';
        }).join('') + '</tbody></table>';
    }
    if (dtState.tab === 'arp') {
      var arps = Array.isArray(d.arp) ? d.arp : [];
      if (!arps.length) return '<div style="padding:10px;opacity:0.8">No ARP entries parsed.</div>';
      return '<table class="pnq-ov-dt-tbl"><thead><tr><th>IP</th><th>MAC</th><th>Age</th><th>Iface</th><th>State</th></tr></thead><tbody>' +
        arps.map(function (a) {
          return '<tr><td>' + dtEsc(a.ip) + '</td><td>' + dtEsc(a.mac) + '</td><td>' + dtEsc(a.age) + '</td><td>' + dtEsc(a.iface) + '</td><td>' + dtEsc(a.state) + '</td></tr>';
        }).join('') + '</tbody></table>';
    }
    if (dtState.tab === 'nat') {
      var nats = Array.isArray(d.nat) ? d.nat : [];
      if (!nats.length) return '<div style="padding:10px;opacity:0.8">No NAT translations active.</div>';
      return '<table class="pnq-ov-dt-tbl"><thead><tr><th>Proto</th><th>Inside global</th><th>Inside local</th><th>Outside local</th><th>Outside global</th></tr></thead><tbody>' +
        nats.map(function (n) {
          return '<tr><td>' + dtEsc(n.proto) + '</td><td>' + dtEsc(n.inside_global) + '</td><td>' + dtEsc(n.inside_local) + '</td><td>' + dtEsc(n.outside_local) + '</td><td>' + dtEsc(n.outside_global) + '</td></tr>';
        }).join('') + '</tbody></table>';
    }
    // Access lists
    var acls = Array.isArray(d.acls) ? d.acls : [];
    var m = d.acl_match || null;
    if (!acls.length) {
      return '<div style="padding:10px"><span class="pnq-ov-dt-badge wire-only">Wire-only</span> No access-lists configured or returned on this device.</div>';
    }
    return acls.map(function (acl) {
      var hdr = '<div class="pnq-ov-dt-acl-hdr">' + dtEsc(acl.name) + ' <span style="opacity:0.75;font-weight:400">(' + dtEsc(acl.kind) + ' · ' + dtEsc(acl.os) + ')</span></div>';
      var rows = (acl.entries || []).map(function (e) {
        var isHit = m && m.acl_name === acl.name && m.seq === e.seq;
        var cls = isHit ? (m.action === 'deny' ? 'is-match-deny' : 'is-match-permit') : '';
        var deltaTxt = (isHit && m.delta_hits != null && m.delta_hits > 0) ? (' (+' + m.delta_hits + ')') : '';
        var badge = '';
        if (isHit && m.confidence) {
          var bcls = String(m.confidence).toLowerCase();
          badge = '<span class="pnq-ov-dt-badge ' + dtEsc(bcls) + '">' + dtEsc(m.confidence) + '</span>';
        }
        return '<tr class="' + cls + '"><td style="width:36px">' + dtEsc(e.seq) + '</td><td>' + badge + dtEsc(e.raw) + '</td><td style="white-space:nowrap;text-align:right">' + dtEsc(e.hits != null ? e.hits : 0) + dtEsc(deltaTxt) + '</td></tr>';
      }).join('');
      return hdr + '<table class="pnq-ov-dt-tbl"><thead><tr><th>Seq</th><th>Rule</th><th style="text-align:right">Hits</th></tr></thead><tbody>' + rows + '</tbody></table>';
    }).join('');
  }
  function dtRender(panel) {
    if (!panel) return;
    panel.classList.toggle('pnq-ov-dt-open', dtState.mode === 'tables');
    panel.querySelectorAll('.pnq-ov-mtab').forEach(function (b) {
      b.classList.toggle('is-on', b.getAttribute('data-mode') === dtState.mode);
    });
    var wrap = panel.querySelector('.pnq-ov-dt-wrap');
    if (!wrap || dtState.mode !== 'tables') return;

    var opts = dtState.nodes.map(function (n) {
      var id = String(n.node_id);
      return '<option value="' + dtEsc(id) + '"' + (id === dtState.nodeId ? ' selected' : '') + '>' + dtEsc(n.name || ('Node ' + id)) + '</option>';
    }).join('') || '<option value="">(no running nodes)</option>';

    var matchHtml = '';
    if (dtState.tab === 'acl' && dtState.data && dtState.data.acl_match) {
      var m = dtState.data.acl_match;
      var bc = String(m.confidence || 'wire-only').toLowerCase();
      matchHtml = '<div class="pnq-ov-dt-matchbox"><span class="pnq-ov-dt-badge ' + dtEsc(bc) + '">' + dtEsc(m.confidence || 'Wire-only') + '</span> ' +
        '<b>' + dtEsc(m.action || '') + '</b>' +
        (m.acl_name ? (' on <code>' + dtEsc(m.acl_name) + (m.seq != null ? ' seq ' + m.seq : '') + '</code>') : '') +
        (m.delta_hits != null && m.delta_hits > 0 ? (' · <b>+' + m.delta_hits + ' hits</b>') : '') +
        '<div style="opacity:0.85;margin-top:2px">' + dtEsc(m.reason || '') + '</div></div>';
    }

    var snip = dtState.syslogSnippet || (dtState.syslogBridgeIP ? ('conf t\n logging host ' + dtState.syslogBridgeIP + '\n logging trap informational\nend') : 'conf t\n logging host <host-ip>\n logging trap informational\nend');
    var syslogHtml = '';
    if (dtState.tab === 'acl') {
      var ipOpts = (dtState.hostIPs.length ? dtState.hostIPs : (dtState.syslogBridgeIP ? [dtState.syslogBridgeIP] : [])).map(function (ip) {
        return '<option value="' + dtEsc(ip) + '"' + (ip === dtState.syslogBridgeIP ? ' selected' : '') + '>' + dtEsc(ip) + '</option>';
      }).join('');
      syslogHtml = '<details class="pnq-ov-dt-syslog"' + (dtState.syslogOpen ? ' open' : '') + '>' +
        '<summary>ACL Syslog (opt-in · UDP/' + dtEsc(dtState.syslogPort) + (dtState.syslogActive ? ' LIVE' : ' idle') + ')</summary>' +
        (ipOpts ? '<div style="display:flex;align-items:center;gap:6px;margin-top:4px;font-size:10px"><span>Host IP:</span><select class="pnq-ov-dt-sel" id="pnq-ov-dt-sysip" style="height:22px;flex:0 1 150px">' + ipOpts + '</select></div>' : '') +
        '<div class="pnq-ov-dt-snip" id="pnq-ov-dt-snip">' + dtEsc(snip) + '</div>' +
        '<div style="display:flex;gap:5px;flex-wrap:wrap;align-items:center">' +
          '<button type="button" class="pnq-ov-act" id="pnq-ov-dt-copysnip">Copy snippet</button>' +
          '<button type="button" class="pnq-ov-act" id="pnq-ov-dt-sysbtn">' + (dtState.syslogActive ? 'Stop Syslog' : 'Start Syslog Listener') + '</button>' +
          '<span style="font-size:10px;opacity:0.8">' + dtState.syslogLines + ' lines · ' + dtState.syslogHits.length + ' hits</span>' +
        '</div>' +
        '<label class="pnq-ov-dt-pushlbl" title="Modifies running-config only (never saves to startup-config). Automatically reverted on Stop or 60s expiry.">' +
          '<input type="checkbox" id="pnq-ov-dt-pushchk"' + (dtState.syslogPush ? ' checked' : '') + ' />' +
          '<span>Temporarily push &amp; auto-revert (no save) — running-config only, never write memory</span>' +
        '</label>' +
        (dtState.syslogMsg ? '<div style="font-size:10px;opacity:0.9">' + dtEsc(dtState.syslogMsg) + '</div>' : '') +
        (dtState.syslogWarn ? '<div class="pnq-ov-dt-warn">' + dtEsc(dtState.syslogWarn) + '</div>' : '') +
        '</details>';
    }

    var subHtml = ['routes', 'arp', 'nat', 'acl'].map(function (t) {
      var lbl = t === 'acl' ? 'Access lists' : (t === 'routes' ? 'Routes' : t.toUpperCase());
      return '<button type="button" class="pnq-ov-chip' + (dtState.tab === t ? ' is-on' : '') + '" data-dtab="' + t + '">' + lbl + '</button>';
    }).join('');

    wrap.innerHTML =
      '<div class="pnq-ov-dt-bar">' +
        '<select class="pnq-ov-dt-sel" id="pnq-ov-dt-node">' + opts + '</select>' +
        '<button type="button" class="pnq-ov-root-ref" id="pnq-ov-dt-nref" title="Refresh running nodes">↻</button>' +
        '<button type="button" class="pnq-ov-act" id="pnq-ov-dt-read"' + (dtState.loading ? ' disabled' : '') + '>' + (dtState.loading ? 'Reading…' : 'Read again') + '</button>' +
      '</div>' +
      '<div class="pnq-ov-dt-subtabs">' + subHtml +
        '<span class="pnq-ov-dt-age" id="pnq-ov-dt-age">' + dtEsc(dtFormatAge(dtState.data && dtState.data.read_at)) + '</span>' +
      '</div>' +
      (dtState.error ? '<div class="pnq-ov-dt-err">' + dtEsc(dtState.error) + '</div>' : '') +
      matchHtml +
      '<div class="pnq-ov-dt-scroll">' + dtRenderTableHtml(dtState.data) + '</div>' +
      syslogHtml +
      '<div class="pnq-ov-dt-foot">Cisco IOS/vIOS/IOL/EOS/ASAv, Linux &amp; VPCS. Other devices: wire-only observations.</div>';

    var sel = wrap.querySelector('#pnq-ov-dt-node');
    if (sel) sel.onchange = function () {
      dtState.nodeId = sel.value;
      var hit = dtState.nodes.find(function (n) { return String(n.node_id) === sel.value; });
      dtState.nodeName = hit ? (hit.name || '') : '';
      dtState.data = null;
      dtFetchTables(panel);
    };
    var nref = wrap.querySelector('#pnq-ov-dt-nref');
    if (nref) nref.onclick = function () { dtLoadNodes(panel); };
    var rbtn = wrap.querySelector('#pnq-ov-dt-read');
    if (rbtn) rbtn.onclick = function () { dtFetchTables(panel); };
    wrap.querySelectorAll('.pnq-ov-chip[data-dtab]').forEach(function (b) {
      b.onclick = function () {
        dtState.tab = b.getAttribute('data-dtab');
        dtRender(panel);
      };
    });
    var det = wrap.querySelector('.pnq-ov-dt-syslog');
    if (det) det.ontoggle = function () { dtState.syslogOpen = det.open; };
    var sysIp = wrap.querySelector('#pnq-ov-dt-sysip');
    if (sysIp) sysIp.onchange = function () {
      dtState.syslogBridgeIP = sysIp.value;
      dtState.syslogSnippet = 'conf t\n logging host ' + sysIp.value + '\n logging trap informational\nend';
      dtRender(panel);
    };
    var cp = wrap.querySelector('#pnq-ov-dt-copysnip');
    if (cp) cp.onclick = function () {
      if (navigator.clipboard && navigator.clipboard.writeText) navigator.clipboard.writeText(snip).catch(function () {});
      cp.textContent = 'Copied!';
      setTimeout(function () { cp.textContent = 'Copy snippet'; }, 1200);
    };
    var pushChk = wrap.querySelector('#pnq-ov-dt-pushchk');
    if (pushChk) pushChk.onchange = function () { dtState.syslogPush = !!pushChk.checked; };
    var sysBtn = wrap.querySelector('#pnq-ov-dt-sysbtn');
    if (sysBtn) sysBtn.onclick = function () {
      if (dtState.syslogActive) dtStopSyslog(panel);
      else dtStartSyslog(panel);
    };
  }
  function ensureDeviceTablesTabs(panel) {
    var head = panel.querySelector('.pnq-ov-p-head');
    if (!head || panel.querySelector('.pnq-ov-modetabs')) return;
    var tabs = document.createElement('div');
    tabs.className = 'pnq-ov-modetabs';
    tabs.innerHTML =
      '<button type="button" class="pnq-ov-mtab' + (dtState.mode === 'overlays' ? ' is-on' : '') + '" data-mode="overlays">Overlays</button>' +
      '<button type="button" class="pnq-ov-mtab' + (dtState.mode === 'tables' ? ' is-on' : '') + '" data-mode="tables">Device Tables</button>';
    var wrap = document.createElement('div');
    wrap.className = 'pnq-ov-dt-wrap';
    head.insertAdjacentElement('afterend', tabs);
    tabs.insertAdjacentElement('afterend', wrap);
    tabs.onclick = function (e) {
      var b = e.target && e.target.closest('.pnq-ov-mtab');
      if (!b) return;
      dtState.mode = b.getAttribute('data-mode');
      dtRender(panel);
      if (dtState.mode === 'tables') {
        if (!dtState.nodes.length) dtLoadNodes(panel).then(function () { if (dtState.nodeId && !dtState.data) dtFetchTables(panel); });
        else if (dtState.nodeId && !dtState.data) dtFetchTables(panel);
        if (!dtState.ageTimer) {
          dtState.ageTimer = setInterval(function () {
            var ageEl = document.getElementById('pnq-ov-dt-age');
            if (!ageEl || !document.querySelector('.pnq-ov-panel.pnq-ov-dt-open')) {
              clearInterval(dtState.ageTimer); dtState.ageTimer = 0; return;
            }
            ageEl.textContent = dtFormatAge(dtState.data && dtState.data.read_at);
          }, 5000);
        }
      } else if (dtState.ageTimer) {
        clearInterval(dtState.ageTimer); dtState.ageTimer = 0;
      }
    };
    if (dtState.mode === 'tables') dtRender(panel);
  }
  window.addEventListener('pagehide', function () {
    if (dtState.syslogActive && navigator.sendBeacon) {
      try { navigator.sendBeacon('/api/ext/acl-syslog/stop', new Blob(['{}'], { type: 'application/json' })); } catch (_) {}
    }
  });

  function enhancePanel(panel) {
    if (!panel) return;
    ensureCss();
    if (window.__pnqEnhBus && typeof window.__pnqEnhBus.bindFocusRaise === 'function') {
      window.__pnqEnhBus.bindFocusRaise(panel);
    }
    var rect = panel.getBoundingClientRect();
    if (rect.height > 0 && rect.top < 54 && panel.getAttribute('data-pnq-dragged') === '1') {
      panel.style.top = '58px';
    }
    ensureHeaderTools(panel);
    ensureDeviceTablesTabs(panel);
    ensureRootRefresh(panel);
    ensurePickerBar(panel);
    ensureLegendTools(panel);
    renderDistDrawer(panel);
  }

  var origFetch = window.fetch;
  if (typeof origFetch === 'function') {
    window.fetch = function (input) {
      var url = typeof input === 'string' ? input : (input && input.url) || '';
      var p = origFetch.apply(this, arguments);
      if (url.indexOf('/pnq-overlay.php') >= 0 && url.indexOf('list=1') < 0) {
        p.then(function (resp) {
          if (!resp || !resp.ok) return;
          resp.clone().json().then(function (j) {
            if (j && !j.error && (Array.isArray(j.edges) || j.dist)) {
              latestResult = j;
              latestProto = j.proto || latestProto;
              renderDistDrawer(document.querySelector('.pnq-ov-panel'));
            }
          }).catch(function () {});
        }).catch(function () {});
      }
      return p;
    };
  }

  /* OV-V2-BUG-03: Escape key closes .pnq-ov-panel cleanly (or clears search input first if non-empty) */
  document.addEventListener('keydown', function (ev) {
    if (ev.key !== 'Escape' || ev.defaultPrevented) return;
    var panel = document.querySelector('.pnq-ov-panel');
    if (!panel) return;
    var active = document.activeElement;
    if (active && active.classList && active.classList.contains('pnq-ov-q') && active.value) {
      active.value = '';
      activeQuery = '';
      applyPickerFilter(panel);
      ev.preventDefault();
      return;
    }
    var closeBtn = panel.querySelector('.pnq-ov-p-x');
    if (closeBtn) {
      closeBtn.click();
      ev.preventDefault();
    }
  });

  function scan() {
    if (ovScanning) return;
    ovScanning = true;
    try {
      ensureCss();
      var panel = document.querySelector('.pnq-ov-panel');
      if (panel) enhancePanel(panel);
    } finally {
      if (ovMo) {
        try { ovMo.takeRecords(); } catch (_) {}
      }
      ovScanning = false;
    }
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', scan);
  } else {
    scan();
  }
  if (typeof MutationObserver !== 'undefined') {
    var ovScanTimer = 0;
    var attachOvObserver = function () {
      if (window.__pnqEnhBus && typeof window.__pnqEnhBus.subscribe === 'function') {
        window.__pnqEnhBus.subscribe(scan);
        return;
      }
      ovMo = new MutationObserver(function () {
        if (ovScanTimer) return;
        ovScanTimer = setTimeout(function () { ovScanTimer = 0; scan(); }, 60);
      });
      ovMo.observe(document.documentElement, { childList: true, subtree: true });
    };
    attachOvObserver();
  }

  window.__pnqOvOpenDeviceTables = function (opts) {
    opts = opts || {};
    dtState.mode = 'tables';
    if (opts.tab) dtState.tab = String(opts.tab);
    if (opts.nodeId) dtState.nodeId = String(opts.nodeId);
    if (opts.nodeName) dtState.nodeName = String(opts.nodeName);
    if (opts.pktFields) dtState.pktFields = opts.pktFields;
    if (opts.tapDropped != null) dtState.tapDropped = !!opts.tapDropped;
    var openAndFetch = function (panel) {
      enhancePanel(panel);
      dtLoadNodes(panel).then(function () {
        if (opts.nodeName) {
          var hit = dtState.nodes.find(function (n) { return String(n.name || '').toLowerCase() === String(opts.nodeName).toLowerCase(); });
          if (hit) { dtState.nodeId = String(hit.node_id); dtState.nodeName = hit.name; }
        }
        dtFetchTables(panel);
      });
    };
    var panel = document.querySelector('.pnq-ov-panel');
    if (panel) {
      openAndFetch(panel);
      return true;
    }
    var btn = document.querySelector('#pnq-overlays, .pnq-ov-toggle, [title*="Topology Overlays"], [aria-label*="Topology Overlays"]');
    if (btn) btn.click();
    var tries = 0;
    var waitTimer = setInterval(function () {
      tries++;
      var p = document.querySelector('.pnq-ov-panel');
      if (p) { clearInterval(waitTimer); openAndFetch(p); }
      else if (tries > 20) clearInterval(waitTimer);
    }, 100);
    return true;
  };

  /* Event-driven, zero-polling collision resolver for .pnq-edge-iflabel / .pnq-ov-role / .pnq-edge-util */
  var _declutterTimer = null;
  var _declutterObs = null;
  var _declutterBound = false;
  function _getViewportScale() {
    var vp = document.querySelector('.svelte-flow__viewport');
    if (!vp) return 1;
    var tr = getComputedStyle(vp).transform;
    if (!tr || tr === 'none') return 1;
    var m = tr.match(/matrix\(([^,]+),/);
    var a = m ? parseFloat(m[1]) : 1;
    return isFinite(a) && Math.abs(a) > 0.1 ? Math.abs(a) : 1;
  }
  function _overlaps(a, b, pad) {
    return !(a.right + pad <= b.left || b.right + pad <= a.left || a.bottom + pad <= b.top || b.bottom + pad <= a.top);
  }
  function _cloneRect(r, dx, dy) {
    return { left: r.left + dx, right: r.right + dx, top: r.top + dy, bottom: r.bottom + dy, w: r.width, h: r.height, cx: r.left + r.width / 2 + dx, cy: r.top + r.height / 2 + dy };
  }
  function declutterEdgeLabels() {
    if (document.hidden) return 0;
    var layer = document.querySelector('.svelte-flow__edge-labels, .svelte-flow__edgelabel-renderer');
    if (!layer) return 0;
    var anchors = Array.prototype.slice.call(layer.querySelectorAll('.pnq-edge-iflabel'));
    var roles = Array.prototype.slice.call(layer.querySelectorAll('.pnq-ov-role'));
    var utils = Array.prototype.slice.call(layer.querySelectorAll('.pnq-edge-util'));
    var movers = roles.concat(utils);
    if (!movers.length) return 0;

    // Reset previous shifts before measuring natural rects
    for (var i = 0; i < movers.length; i++) {
      if (movers[i].dataset.azamShift) {
        movers[i].style.transform = '';
        delete movers[i].dataset.azamShift;
      }
    }
    var scale = _getViewportScale();
    var pad = 2.5;
    var anchorRects = anchors.map(function (el) { return _cloneRect(el.getBoundingClientRect(), 0, 0); });
    var placed = anchorRects.slice();
    var nodeCenters = Array.prototype.slice.call(document.querySelectorAll('.svelte-flow__node')).map(function (el) {
      var r = el.getBoundingClientRect();
      return { cx: r.left + r.width / 2, cy: r.top + r.height / 2 };
    });
    var moved = 0;

    for (var m = 0; m < movers.length; m++) {
      var el = movers[m];
      var isRole = el.classList.contains('pnq-ov-role');
      var raw = el.getBoundingClientRect();
      if (!raw.width || !raw.height) continue;
      var box = _cloneRect(raw, 0, 0);
      var hit = false;
      for (var p = 0; p < placed.length; p++) {
        if (_overlaps(box, placed[p], pad)) { hit = true; break; }
      }
      if (!hit) { placed.push(box); continue; }

      // Pair role badges (placed ~15px ABOVE their anchor) & util pills (placed ~16px BELOW their anchor)
      var targetAnchorY = isRole ? (box.cy + 15) : (box.cy - 16);
      var bestA = null, bestAD = 1e9;
      for (var ai = 0; ai < anchorRects.length; ai++) {
        var ar = anchorRects[ai];
        var d = Math.hypot((ar.cx - box.cx) * 1.5, ar.cy - targetAnchorY);
        if (d < bestAD) { bestAD = d; bestA = ar; }
      }
      var dir = 1, isVertical = false;
      var bestN = null, bestND = 1e9;
      for (var ni = 0; ni < nodeCenters.length; ni++) {
        var nc = nodeCenters[ni];
        var dn = Math.hypot(nc.cx - box.cx, nc.cy - box.cy);
        if (dn < bestND) { bestND = dn; bestN = nc; }
      }
      if (bestN) {
        var nx = box.cx - bestN.cx;
        var ny = box.cy - bestN.cy;
        if (Math.abs(nx) >= Math.abs(ny) * 0.55) {
          dir = nx >= 0 ? 1 : -1;
        } else {
          isVertical = true;
          dir = 1;
        }
      }

      // Align inline with paired anchor on horizontal links, then slide outward from node until clear
      var cand = box;
      var chosenDx = 0, chosenDy = 0, solved = false;
      var baseDy = (!isVertical && bestA && Math.abs(bestA.cy - box.cy) < 28) ? (bestA.cy - box.cy) : 0;
      var step = isVertical ? Math.max(10, box.w * 0.65) : 14;
      var baseAnchorDx = (bestA && !isVertical)
        ? (dir > 0 ? Math.max(0, bestA.right + 4 - box.left) : Math.min(0, bestA.left - 4 - box.right))
        : 0;
      for (var k = 0; k < 14; k++) {
        var tryDx = baseAnchorDx + dir * k * step;
        var tryRect = _cloneRect(raw, tryDx, baseDy);
        var coll = false;
        for (var q = 0; q < placed.length; q++) {
          if (_overlaps(tryRect, placed[q], pad)) { coll = true; break; }
        }
        if (!coll) {
          chosenDx = tryDx; chosenDy = baseDy; cand = tryRect; solved = true; break;
        }
      }
      if (!solved && !isRole) {
        // Fallback: shift purely right past all overlapping vertical pills
        var fx = dir * (box.w + 8);
        chosenDx = fx; chosenDy = 0; cand = _cloneRect(raw, fx, 0);
      }
      if (Math.abs(chosenDx) > 0.5 || Math.abs(chosenDy) > 0.5) {
        el.style.transform = 'translate(' + (chosenDx / scale).toFixed(1) + 'px,' + (chosenDy / scale).toFixed(1) + 'px)';
        el.dataset.azamShift = '1';
        moved++;
      }
      placed.push(cand);
    }
    return moved;
  }
  function scheduleDeclutter(delay) {
    if (document.hidden) return;
    if (_declutterTimer) clearTimeout(_declutterTimer);
    _declutterTimer = setTimeout(function () {
      _declutterTimer = null;
      declutterEdgeLabels();
    }, delay == null ? 110 : delay);
  }
  function bindDeclutterObserver() {
    if (_declutterBound) return;
    var layer = document.querySelector('.svelte-flow__edge-labels, .svelte-flow__edgelabel-renderer');
    if (!layer) return;
    _declutterBound = true;
    _declutterObs = new MutationObserver(function () { scheduleDeclutter(90); });
    _declutterObs.observe(layer, { childList: true });
    scheduleDeclutter(180);
  }
  setTimeout(bindDeclutterObserver, 600);
  setTimeout(bindDeclutterObserver, 2000);
  document.addEventListener('click', function (e) {
    var t = e.target;
    if (t && t.closest && t.closest('.pnq-ov-p-paint, .pnq-ov-p-prow, .pnq-ov-p-clear, .pnq-ov-p-swap, .pnq-overlay-t')) {
      setTimeout(function () { bindDeclutterObserver(); scheduleDeclutter(180); }, 250);
      setTimeout(function () { scheduleDeclutter(120); }, 1800);
      setTimeout(function () { scheduleDeclutter(120); }, 3800);
    }
  }, true);

  window.__pnqOvEnhancer = {
    version: '1.3.1',
    declutterEdgeLabels: declutterEdgeLabels,
    getDeviceTablesState: function () { return dtState; },
    openDeviceTables: window.__pnqOvOpenDeviceTables,
    ingestMockResult: function (res, proto) {
      latestResult = res || null;
      latestProto = proto || (res && res.proto) || '';
      scan();
    },
    applyPickerFilter: function (q, chip) {
      activeQuery = q != null ? String(q) : '';
      if (chip) activeChip = String(chip);
      var p = document.querySelector('.pnq-ov-panel');
      var inp = p && p.querySelector('.pnq-ov-q');
      if (inp) inp.value = activeQuery;
      applyPickerFilter(p);
    },
    buildMarkdown: function () {
      return buildMarkdown(document.querySelector('.pnq-ov-panel'));
    },
  };
})();
