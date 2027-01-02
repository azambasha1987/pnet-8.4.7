/* pnetlab-bgp-waterfall-enhancements.js — Universal BGP Best-Path Finder Fixes & Enhancements
 * Maintained in Azam/Patches/ for any PNetLab VM (Dark, Light, Solarized Light, Nord, Catppuccin,
 * High Contrast, standalone or cluster, Chrome & Firefox, any .deb release).
 * Fixes:
 *   - BW-BUG-04 / BW-V2-BUG-03: z-index >= 100095, theme-var Light & Solarized Light contrast
 *   - BW-BUG-03: accurate multi-path tiebreak wording vs false "Only candidate"
 *   - BW-V2-BUG-01: dynamic .bw-enh-precheck update/removal across prefix switches
 *   - BW-V2-BUG-02 & 04: DOM extraction fallback + Esc filter/close + viewport resize clamp
 * Zero background timers; zero runtime cost unless .bw-modal is mounted.
 */
(function () {
  'use strict';
  if (window.__pnqBwEnhancerLoaded) return;
  window.__pnqBwEnhancerLoaded = true;

  var STYLE_ID = 'pnq-bw-azam-css';
  var ENH_MARKER = '/* AZAM-PATCH:BW-UI */';
  var latestTable = null;
  var latestPath = null;
  var latestTablesByNode = Object.create(null);
  var latestPathsByKey = Object.create(null);
  var activeChip = 'ALL';
  var activeQuery = '';
  var bwMo = null;
  var bwScanning = false;

  function ensureCss() {
    if (document.getElementById(STYLE_ID)) return;
    var st = document.createElement('style');
    st.id = STYLE_ID;
    st.textContent = [
      ENH_MARKER,
      /* BW-BUG-04: Stay above #pnq-nh-pill / .pnq-undo-bar (100050) and clamp cleanly inside viewport */
      '.bw-modal { z-index: 100095 !important; max-width: calc(100vw - 24px) !important; max-height: calc(100vh - 76px) !important; }',
      '.bw-toast { z-index: 100110 !important; }',
      '.bw-modal.bw-enh-max { left: 16px !important; top: 58px !important; width: calc(100vw - 32px) !important; height: calc(100vh - 74px) !important; }',
      /* Toolbar search + filter bar */
      '.bw-enh-toolbar { display: flex; flex-direction: column; gap: 6px; margin-bottom: 10px; }',
      '.bw-enh-qrow { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }',
      '.bw-enh-q {',
      '  flex: 1 1 200px; min-width: 0; height: 28px; padding: 3px 10px; border-radius: 7px; font-size: 12px;',
      '  background: var(--pnq-input-bg, #0d1117); color: var(--pnq-panel-fg, #e6edf3);',
      '  border: 1px solid var(--pnq-panel-border, rgba(255,255,255,0.18));',
      '}',
      '.bw-enh-qcnt { font-size: 11px; color: var(--pnq-fg-dim, #9fb6cc); white-space: nowrap; }',
      '.bw-enh-chips { display: flex; gap: 5px; flex-wrap: wrap; }',
      '.bw-enh-chip {',
      '  padding: 2px 9px; border-radius: 999px; font-size: 11px; font-weight: 600; cursor: pointer;',
      '  background: var(--pnq-hover-bg, rgba(148,163,184,0.14)); color: var(--pnq-panel-fg, #c9d1d9);',
      '  border: 1px solid var(--pnq-panel-border, rgba(255,255,255,0.16));',
      '}',
      '.bw-enh-chip.is-on { background: var(--pnq-primary-btn-bg, #185fa5); color: var(--pnq-primary-btn-fg, #ffffff); border-color: var(--pnq-accent, #378add); }',
      '.bw-prefix-row.bw-enh-hide { display: none !important; }',
      '.bw-enh-precheck {',
      '  display: flex; align-items: center; gap: 8px; padding: 6px 10px; border-radius: 8px; margin-bottom: 8px;',
      '  font-size: 12px; background: rgba(248, 81, 73, 0.14); color: var(--pnq-danger-fg, #ffaba6);',
      '  border: 1px solid rgba(248, 81, 73, 0.35);',
      '}',
      '.bw-enh-acts { display: flex; gap: 6px; flex-wrap: wrap; margin-left: auto; }',
      /* BW-V2-BUG-03: Theme-variable based Light & Solarized Light overrides */
      'html:not([data-azam-skin]):is(.pnq-light, [data-theme-profile="light"], [data-theme-profile="high-contrast-light"], [data-theme-profile="harbor-blue"]) .bw-modal, html:not([data-azam-skin]).pnq-light .bw-modal, .pnq-theme-light .bw-modal {',
      '  background: var(--pnq-panel-bg, #ffffff) !important; color: var(--pnq-panel-fg, #0f172a) !important; border-color: var(--pnq-panel-border, #cbd5e1) !important;',
      '}',
      'html:not([data-azam-skin]):is(.pnq-light, [data-theme-profile="light"], [data-theme-profile="high-contrast-light"], [data-theme-profile="harbor-blue"]) .bw-bar, html:not([data-azam-skin]).pnq-light .bw-bar, .pnq-theme-light .bw-bar {',
      '  background: var(--pnq-head-bg, #f1f5f9) !important; border-bottom-color: var(--pnq-panel-border, #cbd5e1) !important; color: var(--pnq-panel-fg, #0f172a) !important;',
      '}',
      'html:not([data-azam-skin]):is(.pnq-light, [data-theme-profile="light"], [data-theme-profile="high-contrast-light"], [data-theme-profile="harbor-blue"]) .bw-btn, html:not([data-azam-skin]):is(.pnq-light, [data-theme-profile="light"], [data-theme-profile="high-contrast-light"], [data-theme-profile="harbor-blue"]) .bw-nodes .bw-node, html:not([data-azam-skin]):is(.pnq-light, [data-theme-profile="light"], [data-theme-profile="high-contrast-light"], [data-theme-profile="harbor-blue"]) .bw-enh-chip,',
      'html:not([data-azam-skin]).pnq-light .bw-btn, html:not([data-azam-skin]).pnq-light .bw-nodes .bw-node, html:not([data-azam-skin]).pnq-light .bw-enh-chip,',
      '.pnq-theme-light .bw-btn, .pnq-theme-light .bw-nodes .bw-node, .pnq-theme-light .bw-enh-chip {',
      '  background: var(--pnq-hover-bg, #f8fafc) !important; color: var(--pnq-panel-fg, #0f172a) !important; border-color: var(--pnq-panel-border, #cbd5e1) !important;',
      '}',
      'html:not([data-azam-skin]):is(.pnq-light, [data-theme-profile="light"], [data-theme-profile="high-contrast-light"], [data-theme-profile="harbor-blue"]) .bw-nodes .bw-node.on, html:not([data-azam-skin]):is(.pnq-light, [data-theme-profile="light"], [data-theme-profile="high-contrast-light"], [data-theme-profile="harbor-blue"]) .bw-enh-chip.is-on,',
      'html:not([data-azam-skin]).pnq-light .bw-nodes .bw-node.on, html:not([data-azam-skin]).pnq-light .bw-enh-chip.is-on,',
      '.pnq-theme-light .bw-nodes .bw-node.on, .pnq-theme-light .bw-enh-chip.is-on {',
      '  background: var(--pnq-primary-btn-bg, #1d4ed8) !important; color: var(--pnq-primary-btn-fg, #ffffff) !important; border-color: var(--pnq-primary-btn-bg, #1d4ed8) !important;',
      '}',
      'html:not([data-azam-skin]):is(.pnq-light, [data-theme-profile="light"], [data-theme-profile="high-contrast-light"], [data-theme-profile="harbor-blue"]) .bw-enh-q, html:not([data-azam-skin]):is(.pnq-light, [data-theme-profile="light"], [data-theme-profile="high-contrast-light"], [data-theme-profile="harbor-blue"]) .bw-raw pre,',
      'html:not([data-azam-skin]).pnq-light .bw-enh-q, html:not([data-azam-skin]).pnq-light .bw-raw pre,',
      '.pnq-theme-light .bw-enh-q, .pnq-theme-light .bw-raw pre {',
      '  background: var(--pnq-input-bg, #ffffff) !important; color: var(--pnq-panel-fg, #0f172a) !important; border-color: var(--pnq-panel-border, #cbd5e1) !important;',
      '}',
      'html:not([data-azam-skin]):is(.pnq-light, [data-theme-profile="light"], [data-theme-profile="high-contrast-light"], [data-theme-profile="harbor-blue"]) .bw-prefix-row, html:not([data-azam-skin]):is(.pnq-light, [data-theme-profile="light"], [data-theme-profile="high-contrast-light"], [data-theme-profile="harbor-blue"]) .bw-c-paths, html:not([data-azam-skin]):is(.pnq-light, [data-theme-profile="light"], [data-theme-profile="high-contrast-light"], [data-theme-profile="harbor-blue"]) .bw-chip-id,',
      'html:not([data-azam-skin]).pnq-light .bw-prefix-row, html:not([data-azam-skin]).pnq-light .bw-c-paths, html:not([data-azam-skin]).pnq-light .bw-chip-id,',
      '.pnq-theme-light .bw-prefix-row, .pnq-theme-light .bw-c-paths, .pnq-theme-light .bw-chip-id { color: var(--pnq-panel-fg, #0f172a) !important; }',
      'html:not([data-azam-skin]):is(.pnq-light, [data-theme-profile="light"], [data-theme-profile="high-contrast-light"], [data-theme-profile="harbor-blue"]) .bw-c-prefix, html:not([data-azam-skin]):is(.pnq-light, [data-theme-profile="light"], [data-theme-profile="high-contrast-light"], [data-theme-profile="harbor-blue"]) .bw-crumbs a,',
      'html:not([data-azam-skin]).pnq-light .bw-c-prefix, html:not([data-azam-skin]).pnq-light .bw-crumbs a,',
      '.pnq-theme-light .bw-c-prefix, .pnq-theme-light .bw-crumbs a { color: var(--pnq-accent, #1d4ed8) !important; }',
      'html:not([data-azam-skin]):is(.pnq-light, [data-theme-profile="light"], [data-theme-profile="high-contrast-light"], [data-theme-profile="harbor-blue"]) .bw-lhead, html:not([data-azam-skin]):is(.pnq-light, [data-theme-profile="light"], [data-theme-profile="high-contrast-light"], [data-theme-profile="harbor-blue"]) .bw-c-nh, html:not([data-azam-skin]):is(.pnq-light, [data-theme-profile="light"], [data-theme-profile="high-contrast-light"], [data-theme-profile="harbor-blue"]) .bw-status, html:not([data-azam-skin]):is(.pnq-light, [data-theme-profile="light"], [data-theme-profile="high-contrast-light"], [data-theme-profile="harbor-blue"]) .bw-crumbs,',
      'html:not([data-azam-skin]):is(.pnq-light, [data-theme-profile="light"], [data-theme-profile="high-contrast-light"], [data-theme-profile="harbor-blue"]) .bw-chip .nh, html:not([data-azam-skin]):is(.pnq-light, [data-theme-profile="light"], [data-theme-profile="high-contrast-light"], [data-theme-profile="harbor-blue"]) .bw-chip-b, html:not([data-azam-skin]):is(.pnq-light, [data-theme-profile="light"], [data-theme-profile="high-contrast-light"], [data-theme-profile="harbor-blue"]) .bw-rung-name .sub, html:not([data-azam-skin]):is(.pnq-light, [data-theme-profile="light"], [data-theme-profile="high-contrast-light"], [data-theme-profile="harbor-blue"]) .bw-rung-verdict,',
      'html:not([data-azam-skin]).pnq-light .bw-lhead, html:not([data-azam-skin]).pnq-light .bw-c-nh, html:not([data-azam-skin]).pnq-light .bw-status, html:not([data-azam-skin]).pnq-light .bw-crumbs,',
      'html:not([data-azam-skin]).pnq-light .bw-chip .nh, html:not([data-azam-skin]).pnq-light .bw-chip-b, html:not([data-azam-skin]).pnq-light .bw-rung-name .sub, html:not([data-azam-skin]).pnq-light .bw-rung-verdict,',
      '.pnq-theme-light .bw-lhead, .pnq-theme-light .bw-c-nh, .pnq-theme-light .bw-status, .pnq-theme-light .bw-crumbs,',
      '.pnq-theme-light .bw-chip .nh, .pnq-theme-light .bw-chip-b, .pnq-theme-light .bw-rung-name .sub, .pnq-theme-light .bw-rung-verdict {',
      '  color: var(--pnq-fg-dim, #475569) !important;',
      '}',
      'html:not([data-azam-skin]):is(.pnq-light, [data-theme-profile="light"], [data-theme-profile="high-contrast-light"], [data-theme-profile="harbor-blue"]) .bw-src.ebgp, html:not([data-azam-skin]):is(.pnq-light, [data-theme-profile="light"], [data-theme-profile="high-contrast-light"], [data-theme-profile="harbor-blue"]) .bw-pill.in,',
      'html:not([data-azam-skin]).pnq-light .bw-src.ebgp, html:not([data-azam-skin]).pnq-light .bw-pill.in,',
      '.pnq-theme-light .bw-src.ebgp, .pnq-theme-light .bw-pill.in { background: rgba(29,78,216,0.12) !important; color: #1e40af !important; }',
      'html:not([data-azam-skin]):is(.pnq-light, [data-theme-profile="light"], [data-theme-profile="high-contrast-light"], [data-theme-profile="harbor-blue"]) .bw-src.ibgp, html:not([data-azam-skin]):is(.pnq-light, [data-theme-profile="light"], [data-theme-profile="high-contrast-light"], [data-theme-profile="harbor-blue"]) .bw-pill.out,',
      'html:not([data-azam-skin]).pnq-light .bw-src.ibgp, html:not([data-azam-skin]).pnq-light .bw-pill.out,',
      '.pnq-theme-light .bw-src.ibgp, .pnq-theme-light .bw-pill.out { background: #e2e8f0 !important; color: #334155 !important; }',
      'html:not([data-azam-skin]):is(.pnq-light, [data-theme-profile="light"], [data-theme-profile="high-contrast-light"], [data-theme-profile="harbor-blue"]) .bw-pill.win, html:not([data-azam-skin]):is(.pnq-light, [data-theme-profile="light"], [data-theme-profile="high-contrast-light"], [data-theme-profile="harbor-blue"]) .bw-flag.ecmp,',
      'html:not([data-azam-skin]).pnq-light .bw-pill.win, html:not([data-azam-skin]).pnq-light .bw-flag.ecmp,',
      '.pnq-theme-light .bw-pill.win, .pnq-theme-light .bw-flag.ecmp { background: rgba(21,128,61,0.14) !important; color: #166534 !important; }',
      'html:not([data-azam-skin]):is(.pnq-light, [data-theme-profile="light"], [data-theme-profile="high-contrast-light"], [data-theme-profile="harbor-blue"]) .bw-flag.rib, html:not([data-azam-skin]):is(.pnq-light, [data-theme-profile="light"], [data-theme-profile="high-contrast-light"], [data-theme-profile="harbor-blue"]) .bw-enh-precheck,',
      'html:not([data-azam-skin]).pnq-light .bw-flag.rib, html:not([data-azam-skin]).pnq-light .bw-enh-precheck,',
      '.pnq-theme-light .bw-flag.rib, .pnq-theme-light .bw-enh-precheck { background: rgba(185,28,28,0.12) !important; color: #991b1b !important; }',
      'html:not([data-azam-skin]):is(.pnq-light, [data-theme-profile="light"], [data-theme-profile="high-contrast-light"], [data-theme-profile="harbor-blue"]) .bw-winner .h, html:not([data-azam-skin]):is(.pnq-light, [data-theme-profile="light"], [data-theme-profile="high-contrast-light"], [data-theme-profile="harbor-blue"]) .bw-winner .s, html:not([data-azam-skin]):is(.pnq-light, [data-theme-profile="light"], [data-theme-profile="high-contrast-light"], [data-theme-profile="harbor-blue"]) .bw-winner i,',
      'html:not([data-azam-skin]).pnq-light .bw-winner .h, html:not([data-azam-skin]).pnq-light .bw-winner .s, html:not([data-azam-skin]).pnq-light .bw-winner i,',
      '.pnq-theme-light .bw-winner .h, .pnq-theme-light .bw-winner .s, .pnq-theme-light .bw-winner i { color: #14532d !important; }',
      'html:not([data-azam-skin])[data-theme-profile="solarized-light"] .bw-modal { background: #fdf6e3 !important; color: #073642 !important; border-color: #d6ceb6 !important; }',
      'html:not([data-azam-skin])[data-theme-profile="solarized-light"] .bw-bar { background: #eee8d5 !important; border-bottom-color: #d6ceb6 !important; color: #073642 !important; }',
      'html:not([data-azam-skin])[data-theme-profile="solarized-light"] .bw-btn, html:not([data-azam-skin])[data-theme-profile="solarized-light"] .bw-nodes .bw-node, html:not([data-azam-skin])[data-theme-profile="solarized-light"] .bw-enh-chip, html:not([data-azam-skin])[data-theme-profile="solarized-light"] .bw-enh-q { background: #eee8d5 !important; color: #073642 !important; border-color: #d6ceb6 !important; }',
      'html:not([data-azam-skin])[data-theme-profile="solarized-light"] .bw-nodes .bw-node.on, html:not([data-azam-skin])[data-theme-profile="solarized-light"] .bw-enh-chip.is-on { background: var(--pnq-primary-btn-bg, #1d6fa5) !important; color: var(--pnq-primary-btn-fg, #fdf6e3) !important; border-color: var(--pnq-primary-btn-bg, #1d6fa5) !important; }'
    ].join('\n');
    (document.head || document.documentElement).appendChild(st);
  }

  function wrapFetchOnce() {
    if (typeof window.fetch !== 'function' || window.fetch.__pnqBwWrapped) return;
    var origFetch = window.fetch;
    var wrapped = function (input, init) {
      var url = typeof input === 'string' ? input : (input && input.url) || '';
      var p = origFetch.apply(this, arguments);
      if (url.indexOf('/pnq-bgppath.php') >= 0) {
        p.then(function (resp) {
          try {
            if (!resp || !resp.ok) return;
            resp.clone().json().then(function (j) {
              if (!j || typeof j !== 'object') return;
              var nid = '';
              try {
                var u = new URL(url, location.origin);
                nid = u.searchParams.get('node') || u.searchParams.get('node_id') || '';
              } catch (_) {}
              if (j.node != null && nid === '') nid = String(j.node);
              if (Array.isArray(j.picker)) {
                latestTable = j;
                if (nid) latestTablesByNode[nid] = j;
              }
              if (Array.isArray(j.waterfall) || j.decision) {
                latestPath = j;
                if (j.prefix) latestPathsByKey[(nid || '_') + '::' + j.prefix] = j;
              }
              setTimeout(scanAll, 30);
            }).catch(function () {});
          } catch (_) {}
        }).catch(function () {});
      }
      return p;
    };
    wrapped.__pnqBwWrapped = true;
    window.fetch = wrapped;
  }

  function clampModal(modal) {
    if (!modal || modal.classList.contains('bw-enh-max')) return;
    var r = modal.getBoundingClientRect();
    var vw = window.innerWidth || 1280;
    var vh = window.innerHeight || 720;
    var w = Math.min(r.width || 640, vw - 24);
    var h = Math.min(r.height || 540, vh - 76);
    var left = Math.max(12, Math.min(vw - w - 12, parseFloat(modal.style.left) || r.left || 80));
    var top = Math.max(58, Math.min(vh - Math.min(h, vh - 80), parseFloat(modal.style.top) || r.top || 72));
    if (parseFloat(modal.style.left) !== left) modal.style.left = Math.round(left) + 'px';
    if (parseFloat(modal.style.top) !== top) modal.style.top = Math.round(top) + 'px';
  }

  function bindModalChrome(modal) {
    if (!modal) return;
    if (window.__pnqEnhBus && typeof window.__pnqEnhBus.bindFocusRaise === 'function') {
      window.__pnqEnhBus.bindFocusRaise(modal);
    }
    if (modal.dataset.bwEnhBound === '1') return;
    modal.dataset.bwEnhBound = '1';
    clampModal(modal);

    var bar = modal.querySelector('.bw-bar');
    var closeBtn = modal.querySelector('.bw-close');
    if (bar && !bar.querySelector('.bw-enh-maxbtn') && closeBtn) {
      var maxBtn = document.createElement('button');
      maxBtn.type = 'button';
      maxBtn.className = 'bw-btn bw-enh-maxbtn';
      maxBtn.textContent = '⤢';
      maxBtn.title = 'Maximize / Restore (Esc closes)';
      maxBtn.onclick = function (ev) {
        ev.stopPropagation();
        var on = modal.classList.toggle('bw-enh-max');
        maxBtn.textContent = on ? '⤡' : '⤢';
        if (!on) clampModal(modal);
      };
      bar.insertBefore(maxBtn, closeBtn);
      bar.addEventListener('dblclick', function (ev) {
        if (ev.target.closest('.bw-btn,.bw-node')) return;
        maxBtn.click();
      });
    }

    if (!window.__pnqBwGlobalClampBound) {
      window.__pnqBwGlobalClampBound = true;
      document.addEventListener('mouseup', function () {
        document.querySelectorAll('.bw-modal').forEach(clampModal);
      });
      window.addEventListener('resize', function () {
        document.querySelectorAll('.bw-modal').forEach(clampModal);
      });
    }
  }

  function findNativeSearchInput(modal) {
    return modal.querySelector('.bw-body input:not(.bw-enh-q):not([type="checkbox"]):not([type="radio"])');
  }

  function applyPickerFilter(modal) {
    var list = modal.querySelector('.bw-list');
    if (!list) return;
    var rows = Array.from(list.querySelectorAll('.bw-prefix-row'));
    var nativeIn = findNativeSearchInput(modal);
    var q = (nativeIn ? (nativeIn.value || activeQuery) : activeQuery).trim().toLowerCase();
    var shown = 0;
    rows.forEach(function (row) {
      var pref = (row.querySelector('.bw-c-prefix') && row.querySelector('.bw-c-prefix').textContent || '').trim().toLowerCase();
      var cnt = parseInt((row.querySelector('.bw-c-paths') && row.querySelector('.bw-c-paths').textContent || '0').trim(), 10) || 0;
      var nh = (row.querySelector('.bw-c-nh') && row.querySelector('.bw-c-nh').textContent || '').trim().toLowerCase();
      var isRib = !!row.querySelector('.bw-flag.rib');
      var isEc = !!row.querySelector('.bw-flag.ecmp');

      var chipOk = true;
      if (activeChip === 'MULTI') chipOk = cnt > 1;
      else if (activeChip === 'ECMP') chipOk = isEc;
      else if (activeChip === 'RIB') chipOk = isRib;

      var qOk = !q || pref.indexOf(q) >= 0 || nh.indexOf(q) >= 0;
      var match = chipOk && qOk;
      row.classList.toggle('bw-enh-hide', !match);
      if (match) shown++;
    });
    var cntEl = modal.querySelector('.bw-enh-qcnt');
    var nextCnt = shown + '/' + rows.length + ' shown';
    if (cntEl && cntEl.textContent !== nextCnt) cntEl.textContent = nextCnt;
  }

  function ensurePickerBar(modal) {
    var body = modal.querySelector('.bw-body');
    var list = modal.querySelector('.bw-list');
    if (!body || !list) return;
    var nativeIn = findNativeSearchInput(modal);
    if (nativeIn && nativeIn.dataset.bwEnhLinked !== '1') {
      nativeIn.dataset.bwEnhLinked = '1';
      nativeIn.addEventListener('input', function () {
        activeQuery = nativeIn.value || '';
        applyPickerFilter(modal);
      });
    }
    var bar = body.querySelector('.bw-enh-toolbar');
    if (!bar) {
      bar = document.createElement('div');
      bar.className = 'bw-enh-toolbar';

      var qCnt = document.createElement('span');
      qCnt.className = 'bw-enh-qcnt';

      var chips = document.createElement('div');
      chips.className = 'bw-enh-chips';
      [['ALL', 'All'], ['MULTI', 'Multi-Path (>1)'], ['ECMP', 'ECMP'], ['RIB', 'RIB-Failure']].forEach(function (pair) {
        var b = document.createElement('button');
        b.type = 'button';
        b.className = 'bw-enh-chip' + (activeChip === pair[0] ? ' is-on' : '');
        b.dataset.chip = pair[0];
        b.textContent = pair[1];
        b.onclick = function () {
          activeChip = pair[0];
          Array.from(chips.children).forEach(function (c) { c.classList.toggle('is-on', c.dataset.chip === activeChip); });
          applyPickerFilter(modal);
        };
        chips.appendChild(b);
      });

      if (nativeIn) {
        chips.style.alignItems = 'center';
        qCnt.style.marginLeft = 'auto';
        chips.appendChild(qCnt);
        bar.appendChild(chips);
      } else {
        var qrow = document.createElement('div');
        qrow.className = 'bw-enh-qrow';
        var qIn = document.createElement('input');
        qIn.type = 'search';
        qIn.className = 'bw-enh-q';
        qIn.placeholder = 'Filter prefix or next-hop (e.g. 10.0. or 2001:db8)...';
        qIn.value = activeQuery;
        qIn.oninput = function () {
          activeQuery = qIn.value || '';
          applyPickerFilter(modal);
        };
        qrow.append(qIn, qCnt);
        bar.append(qrow, chips);
      }
      body.insertBefore(bar, list);
    } else if (nativeIn) {
      // If native search input mounted after toolbar, deduplicate the overlay input cleanly.
      var dupRow = bar.querySelector('.bw-enh-qrow');
      var chipsEl = bar.querySelector('.bw-enh-chips');
      var existingCnt = bar.querySelector('.bw-enh-qcnt');
      if (dupRow) {
        if (existingCnt && chipsEl && !chipsEl.contains(existingCnt)) {
          existingCnt.style.marginLeft = 'auto';
          chipsEl.style.alignItems = 'center';
          chipsEl.appendChild(existingCnt);
        }
        dupRow.remove();
      }
    }
    applyPickerFilter(modal);
  }

  function extractPathDomFallback(modal) {
    var pref = (modal.querySelector('.bw-crumbs b') && modal.querySelector('.bw-crumbs b').textContent.trim()) || '';
    var chips = Array.from(modal.querySelectorAll('.bw-chip')).map(function (ch) {
      return {
        id: (ch.querySelector('.bw-chip-id') && ch.querySelector('.bw-chip-id').textContent.trim()) || '',
        next_hop: (ch.querySelector('.nh') && ch.querySelector('.nh').textContent.trim()) || '',
        source: (ch.querySelector('.bw-src:last-child') && ch.querySelector('.bw-src:last-child').textContent.trim()) || '',
        winner: ch.classList.contains('win'),
        detail: (ch.querySelector('.bw-chip-b') && ch.querySelector('.bw-chip-b').textContent.replace(/\s+/g, ' ').trim()) || ''
      };
    });
    var rungs = Array.from(modal.querySelectorAll('.bw-rung')).map(function (rg) {
      return {
        step: (rg.querySelector('.bw-rung-n') && rg.querySelector('.bw-rung-n').textContent.trim()) || '',
        name: (rg.querySelector('.bw-rung-name b') && rg.querySelector('.bw-rung-name b').textContent.trim()) || '',
        verdict: (rg.querySelector('.bw-rung-verdict') && rg.querySelector('.bw-rung-verdict').textContent.trim()) || '',
        decided: rg.classList.contains('decided')
      };
    });
    return { prefix: pref, paths: chips, rungs: rungs };
  }

  function buildWaterfallMarkdown(modal) {
    var pref = (modal.querySelector('.bw-crumbs b') && modal.querySelector('.bw-crumbs b').textContent.trim()) || (latestPath && latestPath.prefix) || 'BGP Prefix';
    var lines = ['# BGP Best-Path Trace: `' + pref + '`', ''];
    var winnerH = modal.querySelector('.bw-winner .h');
    var winnerS = modal.querySelector('.bw-winner .s');
    if (winnerH) lines.push('- **Result:** ' + winnerH.textContent.trim());
    if (winnerS) lines.push('- **Reason:** ' + winnerS.textContent.trim());
    lines.push('');

    var chips = Array.from(modal.querySelectorAll('.bw-chip'));
    if (chips.length) {
      lines.push('## Candidate Paths (' + chips.length + ')');
      chips.forEach(function (ch) {
        var id = (ch.querySelector('.bw-chip-id') && ch.querySelector('.bw-chip-id').textContent.trim()) || '';
        var nh = (ch.querySelector('.nh') && ch.querySelector('.nh').textContent.trim()) || '';
        var src = (ch.querySelector('.bw-src:last-child') && ch.querySelector('.bw-src:last-child').textContent.trim()) || '';
        var body = (ch.querySelector('.bw-chip-b') && ch.querySelector('.bw-chip-b').textContent.replace(/\s+/g, ' ').trim()) || '';
        lines.push('- `' + id + '` (' + src + ', next-hop `' + nh + '`)' + (ch.classList.contains('win') ? ' **[WINNER]**' : '') + ': ' + body);
      });
      lines.push('');
    }

    var rungs = Array.from(modal.querySelectorAll('.bw-rung'));
    if (rungs.length) {
      lines.push('## Decision Ladder');
      rungs.forEach(function (rg) {
        var n = (rg.querySelector('.bw-rung-n') && rg.querySelector('.bw-rung-n').textContent.trim()) || '';
        var name = (rg.querySelector('.bw-rung-name b') && rg.querySelector('.bw-rung-name b').textContent.trim()) || '';
        var verdict = (rg.querySelector('.bw-rung-verdict') && rg.querySelector('.bw-rung-verdict').textContent.trim()) || '';
        var mark = rg.classList.contains('decided') ? ' **[DECIDED]**' : (rg.classList.contains('skip') ? ' *(skipped)*' : '');
        lines.push('- ' + n + '. ' + name + ': ' + verdict + mark);
      });
    }
    return lines.join('\n');
  }

  function enhanceWaterfallView(modal) {
    var crumbs = modal.querySelector('.bw-crumbs');
    var chips = modal.querySelectorAll('.bw-chip');
    var rungsHost = modal.querySelector('.bw-chips');

    /* Fix BW-BUG-03: Never falsely claim "Only candidate — best by default." when 2+ paths exist */
    if (chips.length > 1) {
      var winSub = modal.querySelector('.bw-winner .s');
      if (winSub && winSub.textContent.indexOf('Only candidate') >= 0) {
        winSub.textContent = winSub.textContent.replace(
          'Only candidate — best by default.',
          'All modeled attributes tied — resolved by router tiebreaker (oldest path / lowest neighbor IP).'
        );
      }
    }

    /* Inject Export/Copy buttons once on breadcrumbs row */
    if (crumbs && !crumbs.querySelector('.bw-enh-acts')) {
      crumbs.style.display = 'flex';
      crumbs.style.alignItems = 'center';
      crumbs.style.flexWrap = 'wrap';
      crumbs.style.gap = '6px';

      var acts = document.createElement('span');
      acts.className = 'bw-enh-acts';
      var mdBtn = document.createElement('button');
      mdBtn.type = 'button';
      mdBtn.className = 'bw-btn';
      mdBtn.textContent = 'Copy MD';
      mdBtn.onclick = function () {
        var md = buildWaterfallMarkdown(modal);
        if (navigator.clipboard && navigator.clipboard.writeText) {
          navigator.clipboard.writeText(md).catch(function () {});
        }
        mdBtn.textContent = 'Copied!';
        setTimeout(function () { mdBtn.textContent = 'Copy MD'; }, 1200);
      };

      var jsBtn = document.createElement('button');
      jsBtn.type = 'button';
      jsBtn.className = 'bw-btn';
      jsBtn.textContent = 'Export JSON';
      jsBtn.onclick = function () {
        var curPref = (crumbs.querySelector('b') && crumbs.querySelector('b').textContent.trim()) || '';
        var basePayload = (latestPath && (!curPref || latestPath.prefix === curPref)) ? latestPath : extractPathDomFallback(modal);
        var payload = Object.assign({}, basePayload, { markdown: buildWaterfallMarkdown(modal) });
        var blob = new Blob([JSON.stringify(payload, null, 2)], { type: 'application/json' });
        var url = URL.createObjectURL(blob);
        var a = document.createElement('a');
        a.href = url;
        a.download = 'bgp-bestpath-' + String((payload.prefix || curPref || 'trace').replace(/[^A-Za-z0-9._-]+/g, '_')) + '.json';
        document.body.appendChild(a);
        a.click();
        a.remove();
        setTimeout(function () { URL.revokeObjectURL(url); }, 1000);
      };
      acts.append(mdBtn, jsBtn);
      crumbs.appendChild(acts);
    }

    /* BW-V2-BUG-01: Update OR remove .bw-enh-precheck on EVERY prefix switch instead of keeping stale text */
    var existingPre = modal.querySelector('.bw-enh-precheck');
    var curPrefix = (crumbs && crumbs.querySelector('b') && crumbs.querySelector('b').textContent.trim()) || '';
    var activeNodeEl = modal.querySelector('.bw-nodes .bw-node.on');
    var curNid = (activeNodeEl && (activeNodeEl.getAttribute('data-node') || activeNodeEl.getAttribute('data-id'))) || '';
    var scopedPath = (curNid && curPrefix && latestPathsByKey[curNid + '::' + curPrefix])
      || (curPrefix && latestPathsByKey['_::' + curPrefix])
      || ((latestPath && (!curPrefix || !latestPath.prefix || latestPath.prefix === curPrefix)) ? latestPath : null);
    if (rungsHost && scopedPath && Array.isArray(scopedPath.waterfall)) {
      var bad = scopedPath.waterfall.filter(function (p) { return p && p.valid === false; }).map(function (p) { return p.id; });
      if (bad.length > 0) {
        var nextText = '0 · Next-Hop Reachability Pre-Check: Excluded invalid/unusable path(s): ' + bad.join(', ');
        if (!existingPre) {
          existingPre = document.createElement('div');
          existingPre.className = 'bw-enh-precheck';
          rungsHost.insertAdjacentElement('afterend', existingPre);
        }
        if (existingPre.textContent !== nextText) existingPre.textContent = nextText;
      } else if (existingPre) {
        existingPre.remove();
      }
    } else if (existingPre) {
      existingPre.remove();
    }
  }

  function scanAll() {
    if (bwScanning) return;
    bwScanning = true;
    try {
      ensureCss();
      wrapFetchOnce();
      var allBw = document.querySelectorAll('.bw-modal');
      if (allBw.length > 1) {
        // Prevent duplicate BGP modals from fighting over the same router console session
        for (var d = 0; d < allBw.length - 1; d++) {
          var oldCls = allBw[d].querySelector('.bw-close');
          if (oldCls) oldCls.click();
          else allBw[d].remove();
        }
      }
      document.querySelectorAll('.bw-modal').forEach(function (modal) {
        bindModalChrome(modal);
        if (modal.querySelector('.bw-list')) ensurePickerBar(modal);
        if (modal.querySelector('.bw-crumbs') || modal.querySelector('.bw-chips')) enhanceWaterfallView(modal);
      });
    } finally {
      bwScanning = false;
    }
  }

  // Deduplicate existing .bw-modal synchronously on launch before any new competing request fires
  document.addEventListener('click', function (ev) {
    var tr = ev.target && ev.target.closest && ev.target.closest('.action-bgppath, .action-bgpwaterfall, .bw-launch');
    if (!tr) return;
    document.querySelectorAll('.bw-modal').forEach(function (m) {
      var cls = m.querySelector('.bw-close');
      if (cls) cls.click();
      else m.remove();
    });
  }, true);

  document.addEventListener('keydown', function (ev) {
    if (ev.key !== 'Escape' || ev.defaultPrevented) return;
    var modals = document.querySelectorAll('.bw-modal');
    if (!modals.length) return;
    var topModal = modals[modals.length - 1];
    var active = document.activeElement;
    if (active && active.classList && active.classList.contains('bw-enh-q') && active.value) {
      active.value = '';
      activeQuery = '';
      applyPickerFilter(topModal);
      ev.preventDefault();
      return;
    }
    var cls = topModal.querySelector('.bw-close');
    if (cls) {
      cls.click();
      ev.preventDefault();
    }
  });

  var bwScheduled = false;

  function scheduleScan() {
    if (bwScheduled) return;
    bwScheduled = true;
    setTimeout(function () {
      bwScheduled = false;
      scanAll();
    }, 16);
  }

  function startObserver() {
    if (bwMo || !document.body) return;
    if (window.__pnqEnhBus && typeof window.__pnqEnhBus.subscribe === 'function') {
      window.__pnqEnhBus.subscribe(function () {
        if (document.querySelector('.bw-modal') || document.querySelector('.bw-list')) scheduleScan();
      });
      scanAll();
      return;
    }
    bwMo = new MutationObserver(function (muts) {
      for (var i = 0; i < muts.length; i++) {
        var m = muts[i];
        if (m.type !== 'childList') continue;
        var tgt = m.target;
        if (tgt && tgt.closest && tgt.closest('.bw-enh-toolbar, .bw-enh-acts, .bw-enh-precheck, .bw-enh-qcnt')) continue;
        if (document.querySelector('.bw-modal') || document.querySelector('.bw-list')) {
          scheduleScan();
          return;
        }
      }
    });
    bwMo.observe(document.body, { childList: true, subtree: true });
    scanAll();
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', startObserver);
  } else {
    startObserver();
  }

  window.__pnqBwEnhancer = {
    version: 'azambw2',
    scanAll: scanAll,
    clampModal: clampModal,
    buildWaterfallMarkdown: buildWaterfallMarkdown,
    setMockData: function (tbl, path) { latestTable = tbl || null; latestPath = path || null; },
    getState: function () { return { activeChip: activeChip, activeQuery: activeQuery, modals: document.querySelectorAll('.bw-modal').length }; }
  };
})();
