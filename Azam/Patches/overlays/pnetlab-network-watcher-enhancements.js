/* pnetlab-network-watcher-enhancements.js — Universal UI Fixes & Telemetry Enhancements
 * Maintained in Azam/Patches/ for any PNetLab VM (standalone or cluster, any theme).
 * Fixes: quickbar/sidebar clearance, 2-row readable IP filter grid, button contrast,
 * ECMP/tab-close lifecycle; Adds: Quick Bundles, Live Active Flows (1-WAY, inline sample,
 * alarms, VLAN/DSCP/DROP badges, 15s sparkline, PPS<->Kbps, Inspect, Search/Sort),
 * Per-filter Eye mute, JSON profiles, Idle Auto-Stop, Dock<->Float, Row validation.
 */
(function () {
  'use strict';
  if (window.__pnqNwEnhancerLoaded) return;
  window.__pnqNwEnhancerLoaded = true;

  var DOCK_KEY = 'pnq.nw.docked_v1';
  var PROFILES_KEY = 'pnq.nw.profiles_v1';
  var UNIT_KEY = 'pnq.nw.unit_v1';
  var IDLE_KEY = 'pnq.nw.idle_min_v1';
  var STYLE_ID = 'pnq-nw-azam-fixes-css';
  var MUTE_STYLE_ID = 'pnq-nw-mute-css';
  var ENH_MARKER = '/* AZAM-PATCH:NW-UI */';

  var mutedFilterIds = new Set(); // stable canonical filter keys (expr#occ)
  var activeFilterKeysByFid = new Map(); // backend fid -> canonical filter key
  var flowState = new Map(); // key -> flow telemetry record
  var latestLinks = [];
  var latestSnap = null;
  var flowSort = 'pps'; // pps | total | alarms
  var flowUnit = 'pps'; // pps | kbps
  var flowQuery = '';
  var idleMinutes = 0; // 0 = off, 5, 15
  var lastTrafficAt = Date.now();
  var watchStartedAt = 0;
  var knownRunningCount = -1;
  var rearmBusy = false;
  var lastLabScope = '';
  function escHtml(s) {
    return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) {
      return c === '&' ? '&amp;' : c === '<' ? '&lt;' : c === '>' ? '&gt;' : c === '"' ? '&quot;' : '&#39;';
    });
  }
  var nwLabKey = function () {
    return String(window.LAB || (window.PNQStore && window.PNQStore.state && window.PNQStore.state.labId) || location.pathname + location.hash || 'default');
  };
  var resetWatchState = function () {
    flowState.clear();
    latestLinks = [];
    latestSnap = null;
    activeFilterKeysByFid.clear();
    watchStartedAt = 0;
  };

  try { flowUnit = localStorage.getItem(UNIT_KEY) === 'kbps' ? 'kbps' : 'pps'; } catch (_) {}
  try { idleMinutes = parseInt(localStorage.getItem(IDLE_KEY) || '0', 10) || 0; } catch (_) {}

  var nwPrefsPatch = {};
  var nwPrefsTimer = 0;
  var nwPrefsCallbacks = [];
  var nwPrefsLoaded = false;
  var nwPrefsLoading = false;
  var nwProfilesCache = null;

  function readNWProfilesLocal() {
    if (nwProfilesCache && typeof nwProfilesCache === 'object') return nwProfilesCache;
    try { return JSON.parse(localStorage.getItem(PROFILES_KEY) || '{}') || {}; } catch (_) { return {}; }
  }
  function writeNWProfilesLocal(profs) {
    nwProfilesCache = profs;
    try { localStorage.setItem(PROFILES_KEY, JSON.stringify(profs)); } catch (_) {}
  }
  function postNWPrefsNow(body, cbs, keepalive) {
    if (typeof fetch !== 'function') return;
    var payload = JSON.stringify(body);
    var opts = {
      method: 'POST',
      credentials: 'same-origin',
      headers: { 'Content-Type': 'application/json' },
      body: payload
    };
    if (keepalive && payload.length <= 60000) opts.keepalive = true;
    fetch('/api/ext/ui-prefs', opts)
      .then(function (res) {
        return res.json().catch(function () { return null; }).then(function (j) {
          var err = res.ok ? null : ((j && j.message) || ('HTTP ' + res.status));
          (cbs || []).forEach(function (fn) { try { fn(err, j); } catch (_) {} });
        });
      })
      .catch(function (e) {
        var err = (e && e.message) || 'network error';
        (cbs || []).forEach(function (fn) { try { fn(err, null); } catch (_) {} });
      });
  }
  function flushNWPrefs() {
    if (nwPrefsTimer) {
      clearTimeout(nwPrefsTimer);
      nwPrefsTimer = 0;
    }
    if (Object.keys(nwPrefsPatch).length === 0) return;
    var body = nwPrefsPatch;
    var cbs = nwPrefsCallbacks;
    nwPrefsPatch = {};
    nwPrefsCallbacks = [];
    postNWPrefsNow(body, cbs, true);
  }
  window.addEventListener('pagehide', flushNWPrefs);
  document.addEventListener('visibilitychange', function () {
    if (document.visibilityState === 'hidden') flushNWPrefs();
  });
  function saveNWPrefs(patch, cb) {
    Object.assign(nwPrefsPatch, patch);
    if (typeof cb === 'function') nwPrefsCallbacks.push(cb);
    if (nwPrefsTimer) clearTimeout(nwPrefsTimer);
    nwPrefsTimer = setTimeout(function () {
      var body = nwPrefsPatch;
      var cbs = nwPrefsCallbacks;
      nwPrefsPatch = {};
      nwPrefsCallbacks = [];
      nwPrefsTimer = 0;
      postNWPrefsNow(body, cbs, true);
    }, 250);
  }
  function hydrateNWPrefs(panel) {
    if (nwPrefsLoaded || nwPrefsLoading || typeof fetch !== 'function') return;
    nwPrefsLoading = true;
    fetch('/api/ext/ui-prefs', { credentials: 'same-origin' })
      .then(function (res) { return res.ok ? res.json() : null; })
      .then(function (j) {
        var p = j && j.data;
        if (!p || typeof p !== 'object') return;
        nwPrefsLoaded = true;
        if (typeof p.nw_docked === 'boolean') {
          try { localStorage.setItem(DOCK_KEY, p.nw_docked ? '1' : '0'); } catch (_) {}
          if (panel) {
            panel.classList.toggle('pnq-nw-docked', p.nw_docked);
            if (p.nw_docked) delete panel.dataset.pnqDragged;
            var db = panel.querySelector('.pnq-nw-hbtn');
            if (db) { db.textContent = p.nw_docked ? 'Float' : '⇄ Dock'; db.classList.toggle('is-on', p.nw_docked); }
          }
        }
        if (p.nw_unit === 'kbps' || p.nw_unit === 'pps') {
          flowUnit = p.nw_unit;
          try { localStorage.setItem(UNIT_KEY, flowUnit); } catch (_) {}
          var ub = panel && panel.querySelector('#pnq-nw-unit-btn');
          if (ub) ub.textContent = flowUnit === 'kbps' ? 'Kbps' : 'PPS';
        }
        if (typeof p.nw_idle_min === 'number' && [0, 5, 15].indexOf(p.nw_idle_min) >= 0) {
          idleMinutes = p.nw_idle_min;
          try { localStorage.setItem(IDLE_KEY, String(idleMinutes)); } catch (_) {}
          var isel = panel && panel.querySelector('.pnq-nw-idle-sel');
          if (isel) isel.value = String(idleMinutes);
        }
        if (p.nw_profiles && typeof p.nw_profiles === 'object') {
          writeNWProfilesLocal(p.nw_profiles);
          var psel = panel && panel.querySelector('.pnq-nw-prof-sel');
          if (psel && typeof psel._refreshProfiles === 'function') psel._refreshProfiles();
        }
        if (panel) renderFlows(panel);
      })
      .catch(function () {})
      .finally(function () { nwPrefsLoading = false; });
  }

  function ensureCss() {
    if (document.getElementById(STYLE_ID)) return;
    var st = document.createElement('style');
    st.id = STYLE_ID;
    st.textContent = [
      ENH_MARKER,
      /* NW-BUG-01: Never sit under #pnetlab-quickbar (top ~58px) or #lab-sidebar */
      '.pnq-nw-panel.svelte-lbi1xc, .pnq-nw-panel {',
      '  width: 416px !important;',
      '  max-width: calc(100vw - 96px) !important;',
      '  max-height: calc(100vh - 84px) !important;',
      '  z-index: 100065 !important;',
      '}',
      '.pnq-nw-panel:not([data-pnq-dragged="1"]):not(.pnq-nw-docked) {',
      '  top: 68px !important;',
      '}',
      'body.leftmenu .pnq-nw-panel:not([data-pnq-dragged="1"]):not(.pnq-nw-docked),',
      'body:has(#lab-sidebar:hover) .pnq-nw-panel:not([data-pnq-dragged="1"]):not(.pnq-nw-docked) { left: 204px !important; }',
      'body:not(.leftmenu) .pnq-nw-panel:not([data-pnq-dragged="1"]):not(.pnq-nw-docked) { left: 64px !important; }',
      '.pnq-nw-panel.pnq-nw-docked {',
      '  position: fixed !important;',
      '  top: 68px !important;',
      '  right: 12px !important;',
      '  left: auto !important;',
      '}',
      /* NW-BUG-02 & NW-BUG-04: 2-line filter grid with readable IP inputs, zero horizontal scroll */
      '.pnq-nw-body { overflow-x: hidden !important; }',
      '.pnq-nw-adv {',
      '  display: flex !important;',
      '  flex-wrap: wrap !important;',
      '  gap: 5px !important;',
      '  padding-left: 22px !important;',
      '  overflow: visible !important;',
      '}',
      '.pnq-nw-ip {',
      '  flex: 1 1 140px !important;',
      '  min-width: 112px !important;',
      '  height: 24px !important;',
      '  font-size: 11px !important;',
      '}',
      '.pnq-nw-port, .pnq-nw-vlan, .pnq-nw-ipproto, .pnq-nw-proto, .pnq-nw-ver, .pnq-nw-sub, .pnq-nw-arg {',
      '  height: 24px !important;',
      '  font-size: 11px !important;',
      '}',
      '.pnq-nw-row select, .pnq-nw-row input { height: 24px !important; font-size: 11px !important; padding: 2px 5px !important; }',
      '.pnq-nw-row input[type="number"], .pnq-nw-adv input[type="number"] { -moz-appearance: textfield; appearance: textfield; }',
      '.pnq-nw-motion, .pnq-nw-inspector { margin-left: 0 !important; margin-right: 0 !important; }',
      '.pnq-nw-pause input[type="checkbox"] { accent-color: var(--pnq-primary-btn-bg, #3c708a); width: 13px; height: 13px; cursor: pointer; }',
      /* NW-BUG-03: Crisp button foreground contrast across Dark/Light/Solarized */
      '.pnq-nw-go { background: var(--pnq-primary-btn-bg, #3c708a) !important; color: var(--pnq-primary-btn-fg, #ffffff) !important; border-color: var(--pnq-primary-btn-bg, #3c708a) !important; }',
      '.pnq-nw-go.pnq-nw-go--run { background: #b62324 !important; border-color: #da3633 !important; color: #ffffff !important; }',
      '.pnq-nw-head-acts { display: inline-flex; align-items: center; gap: 4px; margin-left: auto; }',
      '.pnq-nw-hbtn, .pnq-nw-mbtn {',
      '  background: var(--pnq-hover-bg, rgba(148,163,184,0.16));',
      '  color: var(--pnq-panel-fg, #c9d1d9);',
      '  border: 1px solid var(--pnq-panel-border, #444c56);',
      '  border-radius: 4px;',
      '  font-size: 10px;',
      '  padding: 1px 6px;',
      '  cursor: pointer;',
      '  line-height: 1.4;',
      '}',
      '.pnq-nw-hbtn:hover, .pnq-nw-mbtn:hover { border-color: var(--pnq-accent, #3c708a); }',
      '.pnq-nw-hbtn.is-on, .pnq-nw-mbtn.is-on { background: var(--pnq-primary-btn-bg, #3c708a); color: var(--pnq-primary-btn-fg, #ffffff); border-color: var(--pnq-primary-btn-bg, #3c708a); }',
      '.pnq-nw-bundles { display: flex; align-items: center; gap: 5px; padding: 6px 10px 2px; flex-wrap: wrap; border-bottom: 1px solid var(--pnq-hover-bg, rgba(148,163,184,0.15)); }',
      '.pnq-nw-bundles span { font-size: 10px; color: var(--pnq-fg-dim, #8b949e); }',
      '.pnq-nw-eye { background: transparent; border: 1px solid var(--pnq-panel-border, #444c56); color: var(--pnq-panel-fg, #c9d1d9); border-radius: 4px; width: 20px; height: 20px; padding: 0; font-size: 11px; cursor: pointer; flex: 0 0 auto; }',
      '.pnq-nw-eye.is-muted { opacity: 0.45; border-style: dashed; }',
      '.pnq-nw-row-muted, .pnq-nw-row-muted + .pnq-nw-adv { opacity: 0.45; }',
      '.pnq-nw-row-invalid input, .pnq-nw-row-invalid select { border-color: #ef4444 !important; box-shadow: 0 0 0 1px rgba(239,68,68,0.45) !important; }',
      '.pnq-nw-row-err { color: #f87171; font-size: 10px; padding: 0 0 4px 22px; }',
      /* Live Active Flows telemetry table */
      '.pnq-nw-flows { margin: 4px 10px 6px; padding: 7px 8px; border: 1px solid var(--pnq-panel-border, #444c56); border-radius: 7px; background: var(--pnq-input-bg, rgba(13,17,23,0.55)); }',
      '.pnq-nw-flows-bar { display: flex; align-items: center; gap: 3px; margin-bottom: 6px; flex-wrap: nowrap; }',
      '.pnq-nw-flows-bar strong { font-size: 10.5px; color: var(--pnq-fg-strong, #f0f6fc); margin-right: auto; white-space: nowrap; }',
      '.pnq-nw-flows-q { width: 84px !important; flex: 0 1 84px; height: 20px !important; font-size: 10px !important; padding: 1px 4px !important; border-radius: 4px; border: 1px solid var(--pnq-panel-border, #444c56); background: var(--pnq-panel-bg, #21262d); color: var(--pnq-panel-fg, #c9d1d9); }',
      '.pnq-nw-flows-list { max-height: 170px; overflow-y: auto; display: flex; flex-direction: column; gap: 4px; }',
      '.pnq-nw-flow-item { padding: 5px 6px; border: 1px solid var(--pnq-hover-bg, #30363d); border-radius: 5px; cursor: pointer; display: flex; flex-direction: column; gap: 2px; background: var(--pnq-panel-bg, rgba(33,38,45,0.75)); }',
      '.pnq-nw-flow-item:hover { border-color: var(--pnq-accent, #6ba3bf); }',
      '.pnq-nw-flow-top { display: flex; align-items: center; gap: 5px; font-size: 11px; }',
      '.pnq-nw-flow-dot { width: 7px; height: 7px; border-radius: 50%; flex: 0 0 auto; }',
      '.pnq-nw-flow-name { font-weight: 600; color: var(--pnq-fg-strong, #f0f6fc); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; flex: 1 1 auto; }',
      '.pnq-nw-flow-rate { font-family: ui-monospace, Consolas, monospace; font-size: 10px; font-weight: 700; color: var(--pnq-accent, #6ba3bf); white-space: nowrap; }',
      '.pnq-nw-flow-meta { display: flex; align-items: center; gap: 4px; flex-wrap: wrap; font-size: 9.5px; color: var(--pnq-fg-dim, #8b949e); }',
      '.pnq-nw-pill { padding: 0 4px; border-radius: 3px; font-weight: 600; font-size: 9px; border: 1px solid var(--pnq-panel-border, #444c56); }',
      '.pnq-nw-pill.warn { color: #fbbf24; border-color: rgba(245,158,11,0.55); background: rgba(245,158,11,0.12); }',
      '.pnq-nw-pill.alarm { color: #f87171; border-color: rgba(239,68,68,0.55); background: rgba(239,68,68,0.14); }',
      '.pnq-nw-pill.info { color: #38bdf8; border-color: rgba(56,189,248,0.45); background: rgba(56,189,248,0.12); }',
      '.pnq-nw-spark { width: 42px; height: 12px; flex: 0 0 auto; }',
      '.pnq-nw-sample-ln { font-family: ui-monospace, Consolas, monospace; font-size: 9.5px; color: var(--pnq-panel-fg, #c9d1d9); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }',
      '.pnq-nw-cluster-bar { padding: 2px 10px 4px; font-size: 10px; color: var(--pnq-fg-dim, #8b949e); display: flex; align-items: center; justify-content: space-between; gap: 6px; }',
      '.pnq-nw-prof-bar { display: flex; align-items: center; gap: 5px; padding: 4px 10px; border-top: 1px solid var(--pnq-hover-bg, #30363d); font-size: 10.5px; flex-wrap: wrap; }',
      /* Light & Solarized Light theme readability */
      'html:not([data-azam-skin]):is(.pnq-light, [data-theme-profile="light"], [data-theme-profile="high-contrast-light"], [data-theme-profile="harbor-blue"]) .pnq-nw-panel, html:not([data-azam-skin]).pnq-light .pnq-nw-panel, .pnq-theme-light .pnq-nw-panel { background: var(--pnq-panel-bg, #ffffff) !important; color: var(--pnq-panel-fg, #0f172a) !important; border-color: var(--pnq-panel-border, #cbd5e1) !important; }',
      'html:not([data-azam-skin]):is(.pnq-light, [data-theme-profile="light"], [data-theme-profile="high-contrast-light"], [data-theme-profile="harbor-blue"]) .pnq-nw-flows, html:not([data-azam-skin]).pnq-light .pnq-nw-flows, .pnq-theme-light .pnq-nw-flows { background: var(--pnq-input-bg, #f8fafc) !important; border-color: var(--pnq-panel-border, #cbd5e1) !important; }',
      'html:not([data-azam-skin]):is(.pnq-light, [data-theme-profile="light"], [data-theme-profile="high-contrast-light"], [data-theme-profile="harbor-blue"]) .pnq-nw-flow-item, html:not([data-azam-skin]).pnq-light .pnq-nw-flow-item, .pnq-theme-light .pnq-nw-flow-item { background: #ffffff !important; border-color: #cbd5e1 !important; color: #0f172a !important; }',
      'html:not([data-azam-skin]):is(.pnq-light, [data-theme-profile="light"], [data-theme-profile="high-contrast-light"], [data-theme-profile="harbor-blue"]) .pnq-nw-flow-name, html:not([data-azam-skin]):is(.pnq-light, [data-theme-profile="light"], [data-theme-profile="high-contrast-light"], [data-theme-profile="harbor-blue"]) .pnq-nw-flows-bar strong, html:not([data-azam-skin]):is(.pnq-light, [data-theme-profile="light"], [data-theme-profile="high-contrast-light"], [data-theme-profile="harbor-blue"]) .pnq-nw-sample-ln { color: #0f172a !important; }',
      'html:not([data-azam-skin]):is(.pnq-light, [data-theme-profile="light"], [data-theme-profile="high-contrast-light"], [data-theme-profile="harbor-blue"]) .pnq-nw-nodes-head, html:not([data-azam-skin]).pnq-light .pnq-nw-nodes-head, .pnq-theme-light .pnq-nw-nodes-head, html:not([data-azam-skin]):is(.pnq-light, [data-theme-profile="light"], [data-theme-profile="high-contrast-light"], [data-theme-profile="harbor-blue"]) .pnq-nw-nodes-label, html:not([data-azam-skin]).pnq-light .pnq-nw-nodes-label { color: #334155 !important; font-weight: 600 !important; }',
      'html:not([data-azam-skin]):is(.pnq-light, [data-theme-profile="light"], [data-theme-profile="high-contrast-light"], [data-theme-profile="harbor-blue"]) .pnq-nw-panel .pnq-nw-head, html:not([data-azam-skin]).pnq-light .pnq-nw-panel .pnq-nw-head { background: var(--pnq-head-bg, #f1f5f9) !important; color: #0f172a !important; }',
      'html:not([data-azam-skin]):is(.pnq-light, [data-theme-profile="light"], [data-theme-profile="high-contrast-light"], [data-theme-profile="harbor-blue"]) .pnq-nw-panel .pnq-nw-head span, html:not([data-azam-skin]).pnq-light .pnq-nw-panel .pnq-nw-head span, html:not([data-azam-skin]):is(.pnq-light, [data-theme-profile="light"], [data-theme-profile="high-contrast-light"], [data-theme-profile="harbor-blue"]) .pnq-nw-panel .pnq-nw-head strong, html:not([data-azam-skin]).pnq-light .pnq-nw-panel .pnq-nw-head strong { color: #0f172a !important; }',
      'html:not([data-azam-skin])[data-theme-profile="solarized-light"] .pnq-nw-panel .pnq-nw-head, html:not([data-azam-skin])[data-theme-profile="solarized-light"] .pnq-nw-panel .pnq-nw-head span, html:not([data-azam-skin])[data-theme-profile="solarized-light"] .pnq-nw-panel .pnq-nw-head strong { background: #eee8d5 !important; color: #073642 !important; }',
      'html:not([data-azam-skin]):is(.pnq-light, [data-theme-profile="light"], [data-theme-profile="high-contrast-light"], [data-theme-profile="harbor-blue"]) .pnq-nw-cluster-bar, html:not([data-azam-skin]).pnq-light .pnq-nw-cluster-bar { color: #475569 !important; }',
      'html:not([data-azam-skin])[data-theme-profile="solarized-light"] .pnq-nw-nodes-head, html:not([data-azam-skin])[data-theme-profile="solarized-light"] .pnq-nw-nodes-label, html:not([data-azam-skin])[data-theme-profile="solarized-light"] .pnq-nw-cluster-bar { color: #586e75 !important; font-weight: 600 !important; }',
      'html:not([data-azam-skin]):is(.pnq-light, [data-theme-profile="light"], [data-theme-profile="high-contrast-light"], [data-theme-profile="harbor-blue"]) .pnq-nw-hbtn, html:not([data-azam-skin]):is(.pnq-light, [data-theme-profile="light"], [data-theme-profile="high-contrast-light"], [data-theme-profile="harbor-blue"]) .pnq-nw-mbtn, html:not([data-azam-skin]):is(.pnq-light, [data-theme-profile="light"], [data-theme-profile="high-contrast-light"], [data-theme-profile="harbor-blue"]) .pnq-nw-eye, html:not([data-azam-skin]):is(.pnq-light, [data-theme-profile="light"], [data-theme-profile="high-contrast-light"], [data-theme-profile="harbor-blue"]) .pnq-nw-flows-q { background: #f1f5f9 !important; color: #0f172a !important; border-color: #cbd5e1 !important; }',
      'html:not([data-azam-skin]):is(.pnq-light, [data-theme-profile="light"], [data-theme-profile="high-contrast-light"], [data-theme-profile="harbor-blue"]) .pnq-nw-hbtn.is-on, html:not([data-azam-skin]):is(.pnq-light, [data-theme-profile="light"], [data-theme-profile="high-contrast-light"], [data-theme-profile="harbor-blue"]) .pnq-nw-mbtn.is-on { background: var(--pnq-primary-btn-bg, #1d4ed8) !important; color: var(--pnq-primary-btn-fg, #ffffff) !important; border-color: var(--pnq-primary-btn-bg, #1d4ed8) !important; }',
      'html:not([data-azam-skin]):is(.pnq-light, [data-theme-profile="light"], [data-theme-profile="high-contrast-light"], [data-theme-profile="harbor-blue"]) .pnq-nw-pill.warn { color: #92400e !important; border-color: rgba(217,119,6,0.45) !important; background: rgba(254,243,199,0.9) !important; }',
      'html:not([data-azam-skin]):is(.pnq-light, [data-theme-profile="light"], [data-theme-profile="high-contrast-light"], [data-theme-profile="harbor-blue"]) .pnq-nw-pill.alarm, html:not([data-azam-skin]):is(.pnq-light, [data-theme-profile="light"], [data-theme-profile="high-contrast-light"], [data-theme-profile="harbor-blue"]) .pnq-nw-row-err { color: #991b1b !important; }',
      'html:not([data-azam-skin]):is(.pnq-light, [data-theme-profile="light"], [data-theme-profile="high-contrast-light"], [data-theme-profile="harbor-blue"]) .pnq-nw-pill.info { color: #0369a1 !important; border-color: rgba(2,132,199,0.35) !important; background: rgba(224,242,254,0.9) !important; }',
      'html:not([data-azam-skin])[data-theme-profile="solarized-light"] .pnq-nw-panel, html:not([data-azam-skin])[data-theme-profile="solarized-light"] .pnq-nw-flows { background: #fdf6e3 !important; color: #073642 !important; border-color: #d6ceb6 !important; }',
      'html:not([data-azam-skin])[data-theme-profile="solarized-light"] .pnq-nw-flow-item, html:not([data-azam-skin])[data-theme-profile="solarized-light"] .pnq-nw-hbtn, html:not([data-azam-skin])[data-theme-profile="solarized-light"] .pnq-nw-mbtn, html:not([data-azam-skin])[data-theme-profile="solarized-light"] .pnq-nw-eye, html:not([data-azam-skin])[data-theme-profile="solarized-light"] .pnq-nw-flows-q { background: #eee8d5 !important; color: #073642 !important; border-color: #d6ceb6 !important; }',
      'html:not([data-azam-skin])[data-theme-profile="solarized-light"] .pnq-nw-hbtn.is-on, html:not([data-azam-skin])[data-theme-profile="solarized-light"] .pnq-nw-mbtn.is-on { background: var(--pnq-primary-btn-bg, #1d6fa5) !important; color: var(--pnq-primary-btn-fg, #fdf6e3) !important; border-color: var(--pnq-primary-btn-bg, #1d6fa5) !important; }',
      /* Panel scroll & sticky header + pre-existing filter/foot overlap fixes */
      '.pnq-nw-panel, .pnq-nw-panel * { box-sizing: border-box !important; }',
      '.pnq-nw-panel.svelte-lbi1xc, .pnq-nw-panel { max-height: calc(100vh - 150px) !important; overflow-y: auto !important; overflow-x: hidden !important; }',
      '.pnq-nw-panel .pnq-nw-head { position: sticky !important; top: 0 !important; z-index: 6 !important; background: var(--pnq-head-bg, var(--pnq-panel-bg, #15151a)) !important; }',
      /* Fix pre-existing + filter / Speed / Start overlap & VLAN/proto clipping (scoped away from our .pnq-nw-rec-speed slider!) */
      '.pnq-nw-panel .pnq-nw-foot { display: flex !important; align-items: center !important; gap: 6px !important; flex-wrap: nowrap !important; min-width: 0 !important; overflow: visible !important; }',
      '.pnq-nw-panel .pnq-nw-foot > .pnq-nw-add { flex: 0 0 auto !important; white-space: nowrap !important; }',
      '.pnq-nw-panel label.pnq-nw-speed { display: inline-flex !important; align-items: center !important; gap: 5px !important; width: auto !important; max-width: none !important; margin-left: auto !important; flex: 0 0 auto !important; white-space: nowrap !important; }',
      '.pnq-nw-panel label.pnq-nw-speed select { width: auto !important; min-width: 78px !important; max-width: 110px !important; flex: 0 0 auto !important; height: 24px !important; padding: 1px 6px !important; font-size: 11px !important; }',
      '.pnq-nw-panel .pnq-nw-foot > .pnq-nw-go { flex: 0 0 auto !important; margin-left: 0 !important; white-space: nowrap !important; padding: 3px 12px !important; }',
      '.pnq-nw-panel .pnq-nw-vlan { flex: 0 0 104px !important; min-width: 98px !important; }',
      '.pnq-nw-panel .pnq-nw-ipproto { flex: 0 1 102px !important; min-width: 84px !important; }',
      '.pnq-nw-panel .pnq-nw-port { flex: 0 1 60px !important; min-width: 48px !important; }'
    ].join('\n');
    (document.head || document.documentElement).appendChild(st);
  }

  function canonicalFilterSig(spec) {
    if (!spec || typeof spec !== 'object') return '';
    var proto = String(spec.proto || '').trim().toLowerCase();
    if (proto === 'any') proto = '';
    var ipProto = spec.ip_proto == null ? '' : String(spec.ip_proto).trim();
    return [
      String(spec.preset || '').trim().toLowerCase(),
      String(spec.version || '').trim().toLowerCase(),
      String(spec.subtype || '').trim().toLowerCase(),
      String(spec.subtype_arg || '').trim().toLowerCase(),
      String(spec.src_ip || '').trim().toLowerCase(),
      String(spec.dst_ip || '').trim().toLowerCase(),
      spec.port == null ? '' : String(spec.port).trim(),
      spec.vlan_id == null ? '' : String(spec.vlan_id).trim(),
      ipProto,
      proto
    ].join('|');
  }

  function readRowFilterSpec(row) {
    var adv = row.nextElementSibling && row.nextElementSibling.classList.contains('pnq-nw-adv')
      ? row.nextElementSibling : null;
    var val = function (root, sel) {
      var el = root ? root.querySelector(sel) : null;
      return el && el.value != null ? String(el.value).trim() : '';
    };
    var ips = adv ? adv.querySelectorAll('.pnq-nw-ip') : [];
    return {
      preset: val(row, '.pnq-nw-preset'),
      version: val(row, '.pnq-nw-ver'),
      subtype: val(row, '.pnq-nw-sub'),
      subtype_arg: val(row, '.pnq-nw-arg'),
      src_ip: ips[0] && ips[0].value != null ? String(ips[0].value).trim() : '',
      dst_ip: ips[1] && ips[1].value != null ? String(ips[1].value).trim() : '',
      port: val(adv, '.pnq-nw-port'),
      vlan_id: val(adv, '.pnq-nw-vlan'),
      ip_proto: val(adv, '.pnq-nw-ipproto'),
      proto: val(adv, '.pnq-nw-proto')
    };
  }

  function syncActiveFilterMap(filters) {
    if (!Array.isArray(filters)) return;
    var next = new Map();
    var occ = Object.create(null);
    filters.forEach(function (spec, i) {
      if (!spec || typeof spec !== 'object') return;
      var fid = spec.id ? String(spec.id) : ('f' + i);
      var sig = canonicalFilterSig(spec);
      var n = occ[sig] || 0;
      occ[sig] = n + 1;
      next.set(fid, sig + '#' + n);
    });
    if (next.size > 0) activeFilterKeysByFid = next;
  }

  function rowFilterKeyMap(panel) {
    var map = new Map();
    var occ = Object.create(null);
    panel.querySelectorAll('.pnq-nw-row').forEach(function (row) {
      var sig = canonicalFilterSig(readRowFilterSpec(row));
      var n = occ[sig] || 0;
      occ[sig] = n + 1;
      map.set(row, sig + '#' + n);
    });
    return map;
  }

  function escapeCssAttr(val) {
    var s = String(val == null ? '' : val);
    if (typeof CSS !== 'undefined' && typeof CSS.escape === 'function') return CSS.escape(s);
    return s.replace(/["\\]/g, '\\$&');
  }

  function updateMuteCss() {
    var st = document.getElementById(MUTE_STYLE_ID);
    if (!st) {
      st = document.createElement('style');
      st.id = MUTE_STYLE_ID;
      (document.head || document.documentElement).appendChild(st);
    }
    var rules = [];
    mutedFilterIds.forEach(function (fidKey) {
      rules.push('.pnq-nw-row[data-pnq-fid="' + escapeCssAttr(fidKey) + '"] { opacity: 0.45; }');
    });
    st.textContent = rules.join('\n');
  }

  function syncRowMuteState(row, fidKey) {
    var muted = Boolean(fidKey) && mutedFilterIds.has(fidKey);
    var eye = row.querySelector('.pnq-nw-eye');
    if (eye) eye.classList.toggle('is-muted', muted);
    row.classList.toggle('pnq-nw-row-muted', muted);
  }

  function setNativeVal(el, val) {
    if (!el) return;
    el.value = String(val);
    el.dispatchEvent(new Event('input', { bubbles: true }));
    el.dispatchEvent(new Event('change', { bubbles: true }));
  }

  function validateAdvContainer(rowEl, advEl) {
    if (!rowEl || !advEl) return true;
    var errMsg = '';
    var ips = advEl.querySelectorAll('.pnq-nw-ip');
    var isValidIpOrCidr = function (raw) {
      var parts = raw.split('/');
      if (parts.length > 2) return false;
      var addr = parts[0];
      var pfx = parts.length === 2 ? parts[1] : null;
      if (addr.indexOf(':') >= 0) {
        if (!/^[0-9a-fA-F:]+$/.test(addr) || addr.indexOf(':::') >= 0 || !/[0-9a-fA-F]/.test(addr)) return false;
        if (pfx !== null && (!/^\d{1,3}$/.test(pfx) || Number(pfx) > 128)) return false;
        return true;
      }
      var octs = addr.split('.');
      if (octs.length !== 4) return false;
      for (var k = 0; k < 4; k++) {
        if (!/^\d{1,3}$/.test(octs[k]) || Number(octs[k]) > 255) return false;
      }
      if (pfx !== null && (!/^\d{1,2}$/.test(pfx) || Number(pfx) > 32)) return false;
      return true;
    };
    for (var i = 0; i < ips.length; i++) {
      var v = (ips[i].value || '').trim();
      if (v && !isValidIpOrCidr(v)) {
        errMsg = 'Invalid IP/CIDR: ' + v;
        break;
      }
    }
    var portEl = advEl.querySelector('.pnq-nw-port');
    if (!errMsg && portEl && portEl.value.trim() !== '') {
      var p = Number(portEl.value);
      if (!Number.isInteger(p) || p < 1 || p > 65535) errMsg = 'Port must be 1-65535';
    }
    var vlanEl = advEl.querySelector('.pnq-nw-vlan');
    if (!errMsg && vlanEl && vlanEl.value.trim() !== '') {
      var vl = Number(vlanEl.value);
      if (!Number.isInteger(vl) || vl < 1 || vl > 4094) errMsg = 'VLAN ID must be 1-4094';
    }
    var ipProtoEl = advEl.querySelector('.pnq-nw-ipproto');
    var l4El = advEl.querySelector('.pnq-nw-proto');
    if (!errMsg && ipProtoEl && ipProtoEl.value.trim() !== '') {
      var ipP = Number(ipProtoEl.value);
      if (!Number.isInteger(ipP) || ipP < 0 || ipP > 255) errMsg = 'IP proto must be 0-255';
      else if (l4El && l4El.value !== 'any') errMsg = 'Clear L4 proto when IP proto is set';
    }

    rowEl.classList.toggle('pnq-nw-row-invalid', !!errMsg);
    advEl.classList.toggle('pnq-nw-row-invalid', !!errMsg);
    var errNode = advEl.nextElementSibling && advEl.nextElementSibling.classList.contains('pnq-nw-row-err')
      ? advEl.nextElementSibling : null;
    if (errMsg) {
      if (!errNode) {
        errNode = document.createElement('div');
        errNode.className = 'pnq-nw-row-err';
        advEl.insertAdjacentElement('afterend', errNode);
      }
      errNode.textContent = errMsg;
    } else if (errNode) {
      errNode.remove();
    }
    return !errMsg;
  }

  function enhanceFilterRows(panel) {
    var rows = panel.querySelectorAll('.pnq-nw-row');
    var keyMap = rowFilterKeyMap(panel);
    rows.forEach(function (row) {
      var adv = row.nextElementSibling && row.nextElementSibling.classList.contains('pnq-nw-adv')
        ? row.nextElementSibling : null;

      // #17 Clearer placeholders
      if (adv) {
        var ips = adv.querySelectorAll('.pnq-nw-ip');
        if (ips[0] && ips[0].placeholder === 'src IP') ips[0].placeholder = 'src IP / CIDR';
        if (ips[1] && ips[1].placeholder === 'dst IP') ips[1].placeholder = 'dst IP / CIDR';
        var vl = adv.querySelector('.pnq-nw-vlan');
        if (vl) vl.placeholder = 'VLAN 1-4094';
        var ipP = adv.querySelector('.pnq-nw-ipproto');
        if (ipP) ipP.placeholder = '89 OSPF/47';

        if (!adv.dataset.pnqValBound) {
          adv.dataset.pnqValBound = '1';
          adv.addEventListener('input', function () { validateAdvContainer(row, adv); });
          adv.addEventListener('change', function () { validateAdvContainer(row, adv); });
        }
        validateAdvContainer(row, adv);
      }

      // #5 Per-filter mute Eye button keyed by stable expression signature (immune to row deletion shifts)
      var fidKey = keyMap.get(row) || '';
      row.setAttribute('data-pnq-fid', fidKey);
      if (!row.dataset.pnqKeyBound) {
        row.dataset.pnqKeyBound = '1';
        var onUserEdit = function (ev) {
          if (!ev || !ev.isTrusted) return;
          var prevKey = row.getAttribute('data-pnq-fid') || '';
          var nextKey = rowFilterKeyMap(panel).get(row) || '';
          if (prevKey && nextKey && prevKey !== nextKey && mutedFilterIds.has(prevKey)) {
            mutedFilterIds.delete(prevKey);
            mutedFilterIds.add(nextKey);
          }
          enhanceFilterRows(panel);
        };
        row.addEventListener('input', onUserEdit);
        row.addEventListener('change', onUserEdit);
        if (adv) {
          adv.addEventListener('input', onUserEdit);
          adv.addEventListener('change', onUserEdit);
        }
      }
      if (!row.querySelector('.pnq-nw-eye')) {
        var eye = document.createElement('button');
        eye.type = 'button';
        eye.className = 'pnq-nw-eye';
        eye.textContent = '👁';
        eye.title = 'Mute/unmute this filter visually without deleting it';
        var del = row.querySelector('.pnq-nw-del');
        if (del) row.insertBefore(eye, del);
        else row.appendChild(eye);

        eye.onclick = function (ev) {
          ev.stopPropagation();
          var curKey = row.getAttribute('data-pnq-fid') || '';
          if (!curKey) return;
          if (mutedFilterIds.has(curKey)) mutedFilterIds.delete(curKey);
          else mutedFilterIds.add(curKey);
          syncRowMuteState(row, curKey);
          updateMuteCss();
          renderFlows(panel);
        };
      }
      syncRowMuteState(row, fidKey);
    });
    updateMuteCss();
  }

  function applyQuickBundle(panel, specs) {
    var addBtn = panel.querySelector('.pnq-nw-add');
    if (!addBtn) return;
    // Remove extra existing rows beyond 1
    var safety = 0;
    while (panel.querySelectorAll('.pnq-nw-row').length > 1 && safety++ < 10) {
      var dels = panel.querySelectorAll('.pnq-nw-del');
      var lastDel = dels[dels.length - 1];
      if (!lastDel || lastDel.disabled) break;
      lastDel.click();
    }
    var ensureRows = function () {
      var rows = panel.querySelectorAll('.pnq-nw-row');
      if (rows.length < specs.length && !addBtn.disabled && safety++ < 12) {
        addBtn.click();
        setTimeout(ensureRows, 30);
        return;
      }
      var finalRows = panel.querySelectorAll('.pnq-nw-row');
      finalRows.forEach(function (r, i) {
        var sp = specs[i];
        if (!sp || !r) return;
        if (sp.preset != null) setNativeVal(r.querySelector('.pnq-nw-preset'), sp.preset);
        var colIn = r.querySelector('input[type="color"]');
        if (colIn && sp.color) setNativeVal(colIn, sp.color);
        if (sp.version != null) setNativeVal(r.querySelector('.pnq-nw-ver'), sp.version);
        if (sp.subtype != null) setNativeVal(r.querySelector('.pnq-nw-sub'), sp.subtype);
        if (sp.subtype_arg != null) setNativeVal(r.querySelector('.pnq-nw-arg'), sp.subtype_arg);
        var adv = r.nextElementSibling && r.nextElementSibling.classList.contains('pnq-nw-adv') ? r.nextElementSibling : null;
        if (adv) {
          var ips = adv.querySelectorAll('.pnq-nw-ip');
          if (ips[0] && sp.src_ip != null) setNativeVal(ips[0], sp.src_ip);
          if (ips[1] && sp.dst_ip != null) setNativeVal(ips[1], sp.dst_ip);
          if (sp.port != null) setNativeVal(adv.querySelector('.pnq-nw-port'), sp.port);
          if (sp.vlan_id != null) setNativeVal(adv.querySelector('.pnq-nw-vlan'), sp.vlan_id);
          if (sp.ip_proto != null) setNativeVal(adv.querySelector('.pnq-nw-ipproto'), sp.ip_proto);
          if (sp.proto != null) setNativeVal(adv.querySelector('.pnq-nw-proto'), sp.proto);
        }
      });
      enhanceFilterRows(panel);
    };
    ensureRows();
  }

  function detectAlarm(sample) {
    if (!sample) return '';
    var p = String(sample.protocol || '').toLowerCase();
    var k = String(sample.kind || '').toLowerCase();
    if (p === 'tcp' && k === 'rst') return 'TCP RST';
    if (p === 'bgp' && k === 'notification') return 'BGP NOTIF';
    if (p.indexOf('icmp') >= 0 && (k.indexOf('unreach') >= 0 || k.indexOf('exceeded') >= 0)) return 'ICMP ERR';
    if ((p.indexOf('stp') >= 0 || p.indexOf('pvst') >= 0) && (k === 'tcn' || k === 'tc')) return 'STP TCN';
    return '';
  }

  function formatRate(rec) {
    if (flowUnit === 'kbps') {
      var k = Number(rec.kbps || 0);
      return k >= 1000 ? (k / 1000).toFixed(2) + ' Mbps' : k.toFixed(1) + ' Kbps';
    }
    return Number(rec.pps || 0).toFixed(1) + ' pps';
  }

  function sparklineSvg(hist, color) {
    var vals = hist && hist.length ? hist : [0];
    var max = Math.max(1, Math.max.apply(null, vals));
    var w = 42, h = 12;
    var pts = vals.map(function (v, idx) {
      var x = vals.length <= 1 ? w : (idx / (vals.length - 1)) * w;
      var y = h - 1 - (Math.min(max, v) / max) * (h - 2);
      return x.toFixed(1) + ',' + y.toFixed(1);
    }).join(' ');
    return '<svg class="pnq-nw-spark" viewBox="0 0 ' + w + ' ' + h + '"><polyline fill="none" stroke="' + (color || '#38bdf8') + '" stroke-width="1.4" points="' + pts + '"/></svg>';
  }

  function resolveClusterSummary() {
    var nodes = (window.PNQStore && window.PNQStore.state && window.PNQStore.state.nodes) || {};
    var keys = Object.keys(nodes);
    if (!keys.length) return 'Ready (Local TAPs)';
    var satCount = 0;
    for (var i = 0; i < keys.length; i++) {
      var h = Number(nodes[keys[i]].cluster_host || 0);
      if (h > 0 && Number(nodes[keys[i]].status) === 2) satCount++;
    }
    return satCount > 0 ? 'Cluster: Master TAPs + ' + satCount + ' Sat running' : 'Master Local TAPs';
  }

  function findEdgeElement(link) {
    if (!link) return null;
    var edges = document.querySelectorAll('.svelte-flow__edge[data-id]');
    var st = window.PNQStore && window.PNQStore.state && window.PNQStore.state.links;
    if (!st) return null;
    var srcId = link.src && link.src.node_id != null ? String(link.src.node_id) : '';
    var dstId = link.dst && link.dst.node_id != null ? String(link.dst.node_id) : '';
    for (var i = 0; i < edges.length; i++) {
      var id = edges[i].getAttribute('data-id');
      var rec = st[id];
      if (!rec) continue;
      if ((String(rec.source) === srcId && String(rec.target) === dstId) ||
          (String(rec.target) === srcId && String(rec.source) === dstId) ||
          (link.network_id != null && String(rec.netId) === String(link.network_id))) {
        return edges[i];
      }
    }
    return null;
  }

  function ingestWatchPayload(links, snap) {
    if (Array.isArray(links) && links.length) latestLinks = links;
    if (!snap || !snap.taps) return;
    latestSnap = snap;
    var nowMs = Date.now();
    var anyTraffic = false;
    var taps = snap.taps || {};
    var linkByTap = {};
    latestLinks.forEach(function (lk) { if (lk && lk.tap) linkByTap[lk.tap] = lk; });

    Object.keys(taps).forEach(function (tapName) {
      var lk = linkByTap[tapName] || { tap: tapName, src: { name: tapName, iface: '' }, dst: { name: '' } };
      var perFid = taps[tapName] || {};
      var tapDrop = (snap.drops && snap.drops[tapName]) || 0;
      var isCapped = Boolean(snap.capped && snap.capped[tapName]);

      var snapFids = Array.isArray(snap.filters) ? snap.filters : [];
      if (snapFids.length && typeof snapFids[0] === 'object') syncActiveFilterMap(snapFids);
      Object.keys(perFid).forEach(function (fid, sparseIdx) {
        var fPos = snapFids.length && typeof snapFids[0] !== 'object' ? snapFids.indexOf(fid) : sparseIdx;
        var fIdx = fPos >= 0 ? fPos : sparseIdx;
        var fKey = activeFilterKeysByFid.get(fid) || fid;
        var dirObj = perFid[fid] || {};
        var o = dirObj.out || {};
        var i = dirObj.in || {};
        var outPps = Number(o.pps || 0);
        var inPps = Number(i.pps || 0);
        var tot = Number(o.total || 0) + Number(i.total || 0);
        var kbps = Number(o.kbps || 0) + Number(i.kbps || 0);
        var best = (Number(o.last_ts || 0) >= Number(i.last_ts || 0)) ? o : i;
        var pps = outPps + inPps;
        if (pps > 0) anyTraffic = true;

        var key = tapName + '|' + fid;
        var cur = flowState.get(key) || {
          key: key, tap: tapName, fid: fid, fIdx: fIdx, fKey: fKey, link: lk,
          hist: [], peakPps: 0, peakKbps: 0, oneWaySince: 0, resetBase: 0
        };
        cur.fIdx = fIdx;
        cur.fKey = fKey;
        cur.link = lk;
        cur.pps = pps;
        cur.outPps = outPps;
        cur.inPps = inPps;
        cur.kbps = kbps;
        cur.total = Math.max(0, tot - cur.resetBase);
        cur.rawTotal = tot;
        cur.lastTs = Number(best.last_ts || 0);
        cur.sample = best.sample || null;
        cur.last = best.last || '';
        cur.alarm = detectAlarm(cur.sample);
        cur.vlan = cur.sample && cur.sample.vlan ? String(cur.sample.vlan) : '';
        cur.dscp = cur.sample && cur.sample.dscp ? String(cur.sample.dscp) : '';
        cur.drops = tapDrop;
        cur.capped = isCapped;

        // #1 Asymmetric 1-WAY detector (> 3s one direction active & reverse idle)
        var oneWay = (outPps > 0 && inPps === 0) || (inPps > 0 && outPps === 0);
        if (oneWay) {
          if (!cur.oneWaySince) cur.oneWaySince = nowMs;
          cur.oneWay = (nowMs - cur.oneWaySince) >= 3000;
          cur.oneWayDir = outPps > 0 ? '→' : '←';
        } else {
          cur.oneWaySince = 0;
          cur.oneWay = false;
        }

        cur.peakPps = Math.max(cur.peakPps, pps);
        cur.peakKbps = Math.max(cur.peakKbps, kbps);
        cur.hist.push(flowUnit === 'kbps' ? kbps : pps);
        if (cur.hist.length > 15) cur.hist.shift();
        flowState.set(key, cur);
      });
    });

    if (anyTraffic) lastTrafficAt = nowMs;

    // #9 Idle Auto-Stop Guard
    if (idleMinutes > 0 && watchStartedAt > 0 && (nowMs - lastTrafficAt) >= idleMinutes * 60000) {
      var stopBtn = document.querySelector('.pnq-nw-panel .pnq-nw-go--run');
      if (stopBtn) stopBtn.click();
    }

    var p = document.querySelector('.pnq-nw-panel');
    if (p) renderFlows(p);
  }

  function renderFlows(panel) {
    var box = panel.querySelector('#pnq-nw-flows-list');
    if (!box) return;
    var items = [];
    var rowColors = [];
    var rowColorByKey = new Map();
    panel.querySelectorAll('.pnq-nw-row').forEach(function (r) {
      var cb = r.querySelector('.pnq-nw-color');
      var c = (cb && cb.style.backgroundColor) || '#607d8b';
      rowColors.push(c);
      var k = r.getAttribute('data-pnq-fid') || '';
      if (k && !rowColorByKey.has(k)) rowColorByKey.set(k, c);
    });
    flowState.forEach(function (rec) {
      var fKey = rec.fKey || activeFilterKeysByFid.get(rec.fid) || rec.fid;
      if (mutedFilterIds.has(fKey)) return;
      var srcN = (rec.link.src && rec.link.src.name) || rec.tap;
      var dstN = (rec.link.dst && rec.link.dst.name) || 'Net';
      var lbl = srcN + ' ' + ((rec.link.src && rec.link.src.iface) || '') + ' ' + dstN + ' ' + ((rec.link.dst && rec.link.dst.iface) || '') + ' ' + (rec.last || '');
      if (flowQuery && lbl.toLowerCase().indexOf(flowQuery.toLowerCase()) < 0) return;
      items.push(rec);
    });

    items.sort(function (a, b) {
      if (flowSort === 'alarms') {
        var aa = (a.alarm ? 4 : 0) + (a.oneWay ? 2 : 0) + (a.drops > 0 ? 1 : 0);
        var bb = (b.alarm ? 4 : 0) + (b.oneWay ? 2 : 0) + (b.drops > 0 ? 1 : 0);
        if (bb !== aa) return bb - aa;
      } else if (flowSort === 'total') {
        if (b.total !== a.total) return b.total - a.total;
      }
      return (b.pps - a.pps) || (b.total - a.total);
    });

    if (!items.length) {
      box.innerHTML = '<div style="font-size:10px;color:var(--pnq-fg-dim,#8b949e);padding:4px 2px;">Start capture or send traffic to see live flows.</div>';
      return;
    }

    box.innerHTML = '';
    items.slice(0, 24).forEach(function (rec) {
      var fKey = rec.fKey || activeFilterKeysByFid.get(rec.fid) || rec.fid;
      var rawCol = String(rowColorByKey.get(fKey) || rowColors[rec.fIdx] || '#38bdf8');
      var col = /^(?:#[0-9a-fA-F]{3,8}|rgba?\(\s*\d{1,3}\s*,\s*\d{1,3}\s*,\s*\d{1,3}(?:\s*,\s*(?:0|1|0?\.\d+))?\s*\))$/.test(rawCol.trim()) ? rawCol.trim() : '#38bdf8';
      var srcStr = ((rec.link.src && rec.link.src.name) || rec.tap) + (rec.link.src && rec.link.src.iface ? ' ' + rec.link.src.iface : '');
      var dstStr = ((rec.link.dst && rec.link.dst.name) || 'Net') + (rec.link.dst && rec.link.dst.iface ? ' ' + rec.link.dst.iface : '');
      var ageSec = rec.lastTs > 0 ? Math.max(0, Math.round((Date.now() / 1000) - rec.lastTs)) + 's' : '-';
      var row = document.createElement('div');
      row.className = 'pnq-nw-flow-item';

      var badges = [];
      if (rec.oneWay) badges.push('<span class="pnq-nw-pill warn">1-WAY ' + escHtml(rec.oneWayDir) + '</span>');
      if (rec.alarm) badges.push('<span class="pnq-nw-pill alarm">' + escHtml(rec.alarm) + '</span>');
      if (rec.vlan) badges.push('<span class="pnq-nw-pill info">VLAN ' + escHtml(rec.vlan) + '</span>');
      if (rec.dscp) badges.push('<span class="pnq-nw-pill info">DSCP ' + escHtml(rec.dscp) + '</span>');
      if (rec.drops > 0) badges.push('<span class="pnq-nw-pill alarm">DROP +' + escHtml(rec.drops) + '</span>');
      if (rec.capped) badges.push('<span class="pnq-nw-pill warn">Flood capped</span>');

      row.innerHTML =
        '<div class="pnq-nw-flow-top">' +
          '<span class="pnq-nw-flow-dot" style="background:' + col + '"></span>' +
          '<span class="pnq-nw-flow-name">' + escHtml(srcStr) + ' ↔ ' + escHtml(dstStr) + '</span>' +
          sparklineSvg(rec.hist, col) +
          '<span class="pnq-nw-flow-rate">' + escHtml(formatRate(rec)) + '</span>' +
        '</div>' +
        '<div class="pnq-nw-flow-meta">' +
          '<span>' + escHtml(rec.total) + ' pkts · peak ' + escHtml(flowUnit === 'kbps' ? rec.peakKbps.toFixed(1) + 'K' : rec.peakPps.toFixed(1)) + ' · ' + escHtml(ageSec) + '</span>' +
          badges.join('') +
          '<button type="button" class="pnq-nw-mbtn pnq-nw-inspect-btn" style="margin-left:auto" title="Open in Protocol Inspector">Inspect</button>' +
        '</div>' +
        (rec.last ? '<div class="pnq-nw-sample-ln">' + escHtml(rec.last) + '</div>' : '');

      row.onclick = function (ev) {
        if (ev.target && ev.target.closest && ev.target.closest('.pnq-nw-inspect-btn')) return;
        var edge = findEdgeElement(rec.link);
        if (edge) {
          edge.scrollIntoView({ behavior: 'smooth', block: 'center', inline: 'center' });
          edge.classList.add('pnq-nw-pick-link');
          setTimeout(function () { edge.classList.remove('pnq-nw-pick-link'); }, 1800);
        }
      };

      var insp = row.querySelector('.pnq-nw-inspect-btn');
      if (insp) {
        insp.onclick = function (ev) {
          ev.stopPropagation();
          var srcId = rec.link && rec.link.src && rec.link.src.node_id != null ? String(rec.link.src.node_id) : '';
          var dstId = rec.link && rec.link.dst && rec.link.dst.node_id != null ? String(rec.link.dst.node_id) : '';
          var netId = rec.link && rec.link.network_id != null ? String(rec.link.network_id) : '';
          var protoGuess = String((rec.sample && rec.sample.protocol) || '').toLowerCase();
          if (srcId && dstId) {
            var a = document.createElement('a');
            a.className = 'action-protoinspect';
            a.href = 'javascript:void(0)';
            a.setAttribute('data-src', srcId);
            a.setAttribute('data-dst', dstId);
            if (netId) a.setAttribute('data-netid', netId);
            if (/^(bgp|ospf|eigrp|isis|stp|gre)$/.test(protoGuess)) a.setAttribute('data-proto', protoGuess);
            a.style.display = 'none';
            document.body.appendChild(a);
            a.dispatchEvent(new MouseEvent('click', { bubbles: true, cancelable: true }));
            setTimeout(function () { if (a.parentNode) a.remove(); }, 2000);
          } else {
            window.open('/pnq-prototrace.php?network_id=' + encodeURIComponent(netId), '_blank');
          }
        };
      }
      box.appendChild(row);
    });
  }

  function enhancePanel(panel) {
    if (!panel) return;
    if (window.__pnqEnhBus && typeof window.__pnqEnhBus.bindFocusRaise === 'function') {
      window.__pnqEnhBus.bindFocusRaise(panel);
    }
    if (panel.dataset.pnqNwEnhanced === '1') return;
    panel.dataset.pnqNwEnhanced = '1';
    ensureCss();

    // Restore Docked state (#15)
    try {
      if (localStorage.getItem(DOCK_KEY) === '1') panel.classList.add('pnq-nw-docked');
    } catch (_) {}

    // Track drag so quickbar-safe top clamping always holds
    var head = panel.querySelector('.pnq-nw-head');
    if (head) {
      head.addEventListener('pointerdown', function () {
        if (!panel.classList.contains('pnq-nw-docked')) panel.dataset.pnqDragged = '1';
      });
      if (!window.__pnqNwGlobalClampBound) {
        window.__pnqNwGlobalClampBound = true;
        window.addEventListener('pointerup', function () {
          document.querySelectorAll('.pnq-nw-panel').forEach(function (p) {
            if (p.dataset.pnqDragged === '1' && parseFloat(p.style.top || '99') < 62) {
              p.style.top = '64px';
            }
          });
        });
      }

      // Add ⇄ Dock button next to Close ×
      var xBtn = head.querySelector('.pnq-nw-x');
      var acts = document.createElement('span');
      acts.className = 'pnq-nw-head-acts';
      var dockBtn = document.createElement('button');
      dockBtn.type = 'button';
      dockBtn.className = 'pnq-nw-hbtn';
      var syncDock = function () {
        var on = panel.classList.contains('pnq-nw-docked');
        dockBtn.textContent = on ? 'Float' : '⇄ Dock';
        dockBtn.classList.toggle('is-on', on);
      };
      syncDock();
      dockBtn.onclick = function (ev) {
        ev.stopPropagation();
        var next = !panel.classList.contains('pnq-nw-docked');
        panel.classList.toggle('pnq-nw-docked', next);
        if (next) delete panel.dataset.pnqDragged;
        try { localStorage.setItem(DOCK_KEY, next ? '1' : '0'); } catch (_) {}
        saveNWPrefs({ nw_docked: next });
        syncDock();
      };
      acts.appendChild(dockBtn);
      if (xBtn) {
        head.insertBefore(acts, xBtn);
        acts.appendChild(xBtn);
      } else {
        head.appendChild(acts);
      }
    }

    // Quick Debug Bundles Strip
    var body = panel.querySelector('.pnq-nw-body');
    if (body && !panel.querySelector('.pnq-nw-bundles')) {
      var bun = document.createElement('div');
      bun.className = 'pnq-nw-bundles';
      bun.innerHTML = '<span>Bundles:</span>';
      [
        ['OSPF+BGP', [{ preset: 'ospf', color: '#ff9800' }, { preset: 'bgp', color: '#2196f3' }]],
        ['STP+CDP+LLDP', [{ preset: 'stp', color: '#9c27b0' }, { preset: 'cdp', color: '#ff5722' }, { preset: 'lldp', color: '#26a69a' }]],
        ['ARP+ICMP', [{ preset: 'arp', color: '#795548' }, { preset: 'icmp', color: '#4caf50' }]],
      ].forEach(function (item) {
        var b = document.createElement('button');
        b.type = 'button';
        b.className = 'pnq-nw-mbtn';
        b.textContent = item[0];
        b.onclick = function () { applyQuickBundle(panel, item[1]); };
        bun.appendChild(b);
      });
      panel.insertBefore(bun, body);
    }

    // #7 Cluster Transparency + #9 Idle Auto-Stop + #8 JSON Profiles bar
    var statusEl = panel.querySelector('.pnq-nw-status');
    if (statusEl && !panel.querySelector('.pnq-nw-cluster-bar')) {
      var cbar = document.createElement('div');
      cbar.className = 'pnq-nw-cluster-bar';
      var cTxt = document.createElement('span');
      cTxt.textContent = resolveClusterSummary();
      var idleSel = document.createElement('select');
      idleSel.className = 'pnq-nw-mbtn pnq-nw-idle-sel';
      idleSel.title = 'Idle auto-stop timeout';
      [['0', 'Auto-Stop: Off'], ['5', 'Auto-Stop: 5m'], ['15', 'Auto-Stop: 15m']].forEach(function (opt) {
        var o = document.createElement('option');
        o.value = opt[0]; o.textContent = opt[1];
        if (String(idleMinutes) === opt[0]) o.selected = true;
        idleSel.appendChild(o);
      });
      idleSel.onchange = function () {
        idleMinutes = parseInt(idleSel.value, 10) || 0;
        try { localStorage.setItem(IDLE_KEY, String(idleMinutes)); } catch (_) {}
        saveNWPrefs({ nw_idle_min: idleMinutes });
      };
      cbar.append(cTxt, idleSel);
      statusEl.insertAdjacentElement('beforebegin', cbar);
    }

    // #8 Inline Save / Load / Delete Filter Profiles (server-persisted via /api/ext/ui-prefs)
    var foot = panel.querySelector('.pnq-nw-foot');
    if (foot && !panel.querySelector('.pnq-nw-prof-bar')) {
      var pbar = document.createElement('div');
      pbar.className = 'pnq-nw-prof-bar';
      pbar.style.flexWrap = 'wrap';
      var nameIn = document.createElement('input');
      nameIn.type = 'text';
      nameIn.className = 'pnq-nw-input pnq-nw-prof-name';
      nameIn.placeholder = 'Profile name';
      nameIn.style.cssText = 'flex:1 1 90px;min-width:80px;';
      var expBtn = document.createElement('button');
      expBtn.type = 'button'; expBtn.className = 'pnq-nw-mbtn'; expBtn.textContent = 'Save Profile';
      var profSel = document.createElement('select');
      profSel.className = 'pnq-nw-mbtn pnq-nw-prof-sel';
      profSel.style.maxWidth = '130px';
      var loadBtn = document.createElement('button');
      loadBtn.type = 'button'; loadBtn.className = 'pnq-nw-mbtn'; loadBtn.textContent = 'Load';
      var delBtn = document.createElement('button');
      delBtn.type = 'button'; delBtn.className = 'pnq-nw-mbtn'; delBtn.textContent = 'Del';
      var jsonBtn = document.createElement('button');
      jsonBtn.type = 'button'; jsonBtn.className = 'pnq-nw-mbtn'; jsonBtn.textContent = 'JSON';
      var jsonBox = document.createElement('textarea');
      jsonBox.rows = 3;
      jsonBox.className = 'pnq-nw-input';
      jsonBox.placeholder = 'Paste filter JSON array and click Load';
      jsonBox.style.cssText = 'display:none;width:100%;margin-top:4px;font-family:monospace;font-size:10px;';
      var profMsg = document.createElement('span');
      profMsg.style.cssText = 'font-size:10px;opacity:0.85;';

      var refreshProfiles = function () {
        var profs = readNWProfilesLocal();
        profSel.innerHTML = '';
        var ph = document.createElement('option');
        ph.value = ''; ph.textContent = 'Profiles...';
        profSel.appendChild(ph);
        Object.keys(profs).sort().forEach(function (k) {
          var o = document.createElement('option');
          o.value = k; o.textContent = k;
          profSel.appendChild(o);
        });
      };
      profSel._refreshProfiles = refreshProfiles;
      refreshProfiles();

      expBtn.onclick = function () {
        var raw = localStorage.getItem('pnq.canvasflow.watch') || '[]';
        var pname = (nameIn.value || profSel.value || '').trim();
        if (!pname) { profMsg.textContent = 'Enter a profile name.'; return; }
        if (pname.length > 48) { profMsg.textContent = 'Profile name max 48 chars.'; return; }
        try {
          var parsed = JSON.parse(raw);
          if (!Array.isArray(parsed)) throw new Error('must be array');
          var profs = Object.assign({}, readNWProfilesLocal());
          if (!Object.prototype.hasOwnProperty.call(profs, pname) && Object.keys(profs).length >= 20) {
            profMsg.textContent = 'Profile limit reached (max 20).';
            return;
          }
          profs[pname] = parsed.slice(0, 6);
          writeNWProfilesLocal(profs);
          refreshProfiles();
          profSel.value = pname;
          profMsg.textContent = 'Saving ' + pname + '...';
          saveNWPrefs({ nw_profiles: profs }, function (err) {
            profMsg.textContent = err ? ('Saved locally; sync failed: ' + err) : ('Saved ' + pname);
          });
        } catch (e) {
          profMsg.textContent = 'Invalid JSON: ' + (e && e.message ? e.message : e);
        }
      };
      loadBtn.onclick = function () {
        var profs = readNWProfilesLocal();
        var rawTxt = (jsonBox.style.display !== 'none' && jsonBox.value.trim()) ? jsonBox.value.trim() : '';
        try {
          var arr = rawTxt ? JSON.parse(rawTxt) : (profs[profSel.value] || null);
          if (Array.isArray(arr) && arr.length) {
            applyQuickBundle(panel, arr.slice(0, 6));
            profMsg.textContent = 'Loaded ' + (rawTxt ? 'JSON' : profSel.value);
          } else {
            profMsg.textContent = 'Pick a profile or paste JSON.';
          }
        } catch (_) {
          profMsg.textContent = 'Invalid JSON.';
        }
      };
      delBtn.onclick = function () {
        var k = profSel.value;
        if (!k) return;
        var profs = Object.assign({}, readNWProfilesLocal());
        delete profs[k];
        writeNWProfilesLocal(profs);
        refreshProfiles();
        profMsg.textContent = 'Deleting ' + k + '...';
        saveNWPrefs({ nw_profiles: profs }, function (err) {
          profMsg.textContent = err ? ('Deleted locally; sync failed: ' + err) : ('Deleted ' + k);
        });
      };
      jsonBtn.onclick = function () {
        var open = jsonBox.style.display === 'none';
        jsonBox.style.display = open ? 'block' : 'none';
        if (open) jsonBox.value = localStorage.getItem('pnq.canvasflow.watch') || '[]';
      };

      pbar.append(nameIn, expBtn, profSel, loadBtn, delBtn, jsonBtn, profMsg, jsonBox);
      foot.insertAdjacentElement('afterend', pbar);
    }

    // Live Active Flows telemetry container (#1, #2, #3, #4, #6, #10, #12, #13, #14)
    if (!panel.querySelector('#pnq-nw-flows')) {
      var flows = document.createElement('div');
      flows.id = 'pnq-nw-flows';
      flows.className = 'pnq-nw-flows';
      flows.innerHTML =
        '<div class="pnq-nw-flows-bar">' +
          '<strong>Live Active Flows</strong>' +
          '<input id="pnq-nw-flow-q" class="pnq-nw-flows-q" placeholder="Filter node/if...">' +
          '<button type="button" id="pnq-nw-unit-btn" class="pnq-nw-mbtn">' + (flowUnit === 'kbps' ? 'Kbps' : 'PPS') + '</button>' +
          '<button type="button" id="pnq-nw-sort-btn" class="pnq-nw-mbtn">Sort: PPS</button>' +
          '<button type="button" id="pnq-nw-reset-btn" class="pnq-nw-mbtn">Reset</button>' +
          '<button type="button" id="pnq-nw-copy-btn" class="pnq-nw-mbtn">Copy</button>' +
        '</div>' +
        '<div id="pnq-nw-flows-list" class="pnq-nw-flows-list"></div>';
      var statusNode = panel.querySelector('.pnq-nw-status');
      if (statusNode) statusNode.insertAdjacentElement('beforebegin', flows);
      else panel.appendChild(flows);

      flows.querySelector('#pnq-nw-flow-q').oninput = function (e) {
        flowQuery = e.target.value || '';
        renderFlows(panel);
      };
      flows.querySelector('#pnq-nw-unit-btn').onclick = function (e) {
        flowUnit = flowUnit === 'kbps' ? 'pps' : 'kbps';
        e.target.textContent = flowUnit === 'kbps' ? 'Kbps' : 'PPS';
        try { localStorage.setItem(UNIT_KEY, flowUnit); } catch (_) {}
        saveNWPrefs({ nw_unit: flowUnit });
        renderFlows(panel);
      };
      hydrateNWPrefs(panel);
      var sortModes = ['pps', 'total', 'alarms'];
      flows.querySelector('#pnq-nw-sort-btn').onclick = function (e) {
        flowSort = sortModes[(sortModes.indexOf(flowSort) + 1) % sortModes.length];
        e.target.textContent = 'Sort: ' + flowSort.toUpperCase();
        renderFlows(panel);
      };
      flows.querySelector('#pnq-nw-reset-btn').onclick = function () {
        flowState.forEach(function (rec) {
          rec.resetBase = rec.rawTotal || 0;
          rec.total = 0; rec.peakPps = 0; rec.peakKbps = 0; rec.hist = [];
        });
        renderFlows(panel);
      };
      flows.querySelector('#pnq-nw-copy-btn').onclick = function (e) {
        var lines = [];
        flowState.forEach(function (rec) {
          var s = (rec.link.src && rec.link.src.name) || rec.tap;
          var d = (rec.link.dst && rec.link.dst.name) || 'Net';
          lines.push(s + ' <-> ' + d + ' | ' + formatRate(rec) + ' | total=' + rec.total + (rec.last ? ' | ' + rec.last : ''));
        });
        if (navigator.clipboard && navigator.clipboard.writeText) {
          navigator.clipboard.writeText(lines.join('\n')).catch(function () {});
        }
        e.target.textContent = 'Copied!';
        setTimeout(function () { e.target.textContent = 'Copy'; }, 1200);
      };
      renderFlows(panel);
    }

    enhanceFilterRows(panel);
    if (typeof MutationObserver !== 'undefined') {
      var nwRowTimer = 0;
      new MutationObserver(function () {
        if (nwRowTimer) return;
        nwRowTimer = setTimeout(function () { nwRowTimer = 0; enhanceFilterRows(panel); }, 60);
      }).observe(panel.querySelector('.pnq-nw-body') || panel, { childList: true });
    }
  }

  // Intercept /pnq-linkwatch.php responses passively (feeds Live Active Flows + #5 Per-Filter Mute)
  var origFetch = window.fetch;
  if (typeof origFetch === 'function') {
    window.fetch = function (input, init) {
      var url = typeof input === 'string' ? input : (input && input.url) || '';
      if (url.indexOf('/pnq-linkwatch.php') >= 0 && init && typeof init.body === 'string') {
        try {
          var reqBody = JSON.parse(init.body);
          if (reqBody && reqBody.action === 'start' && Array.isArray(reqBody.filters)) {
            syncActiveFilterMap(reqBody.filters);
          }
        } catch (_) {}
      }
      var p = origFetch.apply(this, arguments);
      if (url.indexOf('/pnq-linkwatch.php') < 0) return p;
      return p.then(function (resp) {
        if (!resp || !resp.ok) return resp;
        return resp.clone().json().then(function (j) {
          if (!j) return resp;
          if (j.status === 'started') {
            watchStartedAt = Date.now();
            lastTrafficAt = watchStartedAt;
          } else if (j.status === 'stopped') {
            resetWatchState();
            var spPanel = document.querySelector('.pnq-nw-panel');
            if (spPanel) { renderFlows(spPanel); }
          }
          if (j.watch_id && !j.snapshot) {
            latestSnap = Object.assign({}, latestSnap || {}, { watch_id: j.watch_id });
          }
          if (Array.isArray(j.links) || j.snapshot) {
            ingestWatchPayload(j.links || null, j.snapshot || null);
          }
          if (mutedFilterIds.size > 0 && j.snapshot && j.snapshot.taps) {
            var taps = j.snapshot.taps;
            var changed = false;
            Object.keys(taps).forEach(function (t) {
              Object.keys(taps[t]).forEach(function (fid) {
                var fKey = activeFilterKeysByFid.get(fid) || fid;
                if (mutedFilterIds.has(fKey)) {
                  delete taps[t][fid];
                  changed = true;
                }
              });
            });
            if (changed) {
              var newHdrs = new Headers(resp.headers);
              newHdrs.delete('content-length');
              newHdrs.delete('content-encoding');
              return new Response(JSON.stringify(j), { status: resp.status, statusText: resp.statusText, headers: newHdrs });
            }
          }
          return resp;
        }).catch(function () { return resp; });
      });
    };
  }

  // NW-BUG-05: Instant sendBeacon cleanup when tab closes while watch or record is active
  window.addEventListener('pagehide', function () {
    var running = Boolean(document.querySelector('.pnq-nw-go--run'));
    if (running && navigator.sendBeacon) {
      try {
        navigator.sendBeacon('/pnq-linkwatch.php', new Blob([JSON.stringify({ action: 'stop' })], { type: 'application/json' }));
      } catch (_) {}
    }
  });

  // #11 Auto-Pick Up Newly Booted Routers when "Watch All nodes" is running
  function bindNodeBootWatcher() {
    if (!window.PNQStore || typeof window.PNQStore.subscribe !== 'function') return;
    window.PNQStore.subscribe(function () {
      var curLab = nwLabKey();
      if (lastLabScope && curLab !== lastLabScope) {
        resetWatchState();
        var lp = document.querySelector('.pnq-nw-panel');
        if (lp) renderFlows(lp);
      }
      lastLabScope = curLab;
      var nodes = (window.PNQStore.state && window.PNQStore.state.nodes) || {};
      var runCnt = 0;
      Object.keys(nodes).forEach(function (k) { if (Number(nodes[k].status) === 2) runCnt++; });
      if (knownRunningCount >= 0 && runCnt > knownRunningCount && !rearmBusy) {
        var panel = document.querySelector('.pnq-nw-panel');
        var isRunning = panel && panel.querySelector('.pnq-nw-go--run');
        var pickText = panel && panel.querySelector('.pnq-nw-nodes-label') && panel.querySelector('.pnq-nw-nodes-label').textContent;
        if (isRunning && pickText && pickText.indexOf('All nodes') >= 0) {
          rearmBusy = true;
          var btn = panel.querySelector('.pnq-nw-go--run');
          if (btn) {
            btn.click();
            var tries = 0;
            var waitStop = function () {
              if (!panel.isConnected) { rearmBusy = false; return; }
              if (!panel.querySelector('.pnq-nw-go--run')) {
                var goBtn = panel.querySelector('.pnq-nw-go');
                if (goBtn && !goBtn.disabled) goBtn.click();
                setTimeout(function () { rearmBusy = false; }, 800);
                return;
              }
              if (++tries < 20) setTimeout(waitStop, 150);
              else rearmBusy = false;
            };
            setTimeout(waitStop, 120);
          } else {
            rearmBusy = false;
          }
        }
      }
      knownRunningCount = runCnt;
    });
  }

  // Close Network Watcher cleanly on Escape (respecting defaultPrevented stack)
  document.addEventListener('keydown', function (ev) {
    if (ev.key !== 'Escape' || ev.defaultPrevented) return;
    var panel = document.querySelector('.pnq-nw-panel');
    if (!panel || panel.hidden) return;
    var pst = getComputedStyle(panel);
    if (pst.display === 'none' || pst.visibility === 'hidden' || panel.getClientRects().length === 0) return;
    var active = document.activeElement;
    if (active && active.id === 'pnq-nw-flow-q' && active.value) {
      active.value = '';
      flowQuery = '';
      renderFlows(panel);
      ev.preventDefault();
      return;
    }
    var closeBtn = panel.querySelector('.pnq-nw-head .pnq-nw-x');
    if (closeBtn) {
      closeBtn.click();
      ev.preventDefault();
    }
  });

  function scan() {
    ensureCss();
    var panel = document.querySelector('.pnq-nw-panel');
    if (panel) enhancePanel(panel);
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', function () {
      scan();
      bindNodeBootWatcher();
    });
  } else {
    scan();
    bindNodeBootWatcher();
  }

  if (typeof MutationObserver !== 'undefined') {
    var nwScanTimer = 0;
    if (window.__pnqEnhBus && typeof window.__pnqEnhBus.subscribe === 'function') {
      window.__pnqEnhBus.subscribe(scan);
    } else {
      new MutationObserver(function () {
        if (nwScanTimer) return;
        nwScanTimer = setTimeout(function () { nwScanTimer = 0; scan(); }, 60);
      }).observe(document.documentElement, { childList: true, subtree: true });
    }
  }

  window.__pnqNwEnhancer = {
    version: '1.2.0',
    ingestMock: ingestWatchPayload,
    getFlows: function () { return Array.from(flowState.values()); },
    validatePanel: function () {
      var p = document.querySelector('.pnq-nw-panel');
      if (p) enhanceFilterRows(p);
      return p ? !p.querySelector('.pnq-nw-row-invalid') : false;
    },
    setUnit: function (u) {
      flowUnit = u === 'kbps' ? 'kbps' : 'pps';
      var b = document.getElementById('pnq-nw-unit-btn');
      if (b) b.textContent = flowUnit === 'kbps' ? 'Kbps' : 'PPS';
      var p = document.querySelector('.pnq-nw-panel');
      if (p) renderFlows(p);
    },
  };
})();
