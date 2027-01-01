/* pnetlab-protocol-inspector-enhancements.js — Universal Protocol Inspector Fixes & Enhancements
 * Maintained in Azam/Patches/ for any PNetLab VM (standalone or cluster, any theme, future .deb safe).
 * Fixes: toolbar clipping of Close(×)/Pause/Clear/Ghost on narrow/600px modals (PI-BUG-01),
 * quickbar drag overlap & pagehide sendBeacon teardown (PI-BUG-05).
 * Adds: interface pair labels R1 (e0/0), Hide Heartbeats & event search, Copy Markdown /
 * Export JSON trace, Relative/+Clock timestamps + stall alerts (Δ>5s), VLAN <id> chips.
 */
(function () {
  'use strict';
  if (window.__pnqPiEnhancerLoaded) return;
  window.__pnqPiEnhancerLoaded = true;

  var STYLE_ID = 'pnq-pi-azam-css';
  var ENH_MARKER = '/* AZAM-PATCH:PI-UI */';
  var STALL_GAP_SEC = 5.0;

  var cachedLinks = [];
  var activeEventsByNet = {}; // netId -> events[]
  var lastLaunchedMeta = null; // {src, dst, netid, proto, ts}

  function ensureCss() {
    if (document.getElementById(STYLE_ID)) return;
    var st = document.createElement('style');
    st.id = STYLE_ID;
    st.textContent = [
      ENH_MARKER,
      /* PI-BUG-01 + #6b: Keep Close(×), Pause, Clear, Ghost, and "live · N events" unclipped */
      '.pi-modal { width: 740px !important; max-width: 96vw !important; min-width: 440px !important; z-index: 100072 !important; }',
      '.pi-bar { display: flex !important; align-items: center !important; gap: 5px !important; min-width: 0 !important; flex-wrap: nowrap !important; }',
      '.pi-title, .pi-proto, .pi-fsm-badge, .pi-btn { flex: 0 0 auto !important; }',
      '.pi-status { flex: 1 1 128px !important; min-width: 0 !important; overflow: hidden !important; text-overflow: ellipsis !important; white-space: nowrap !important; }',
      '.pi-sp { flex: 0 1 8px !important; min-width: 0 !important; }',
      /* Center empty-state hint cleanly between lifelines with opaque panel backdrop */
      '.pi-empty { position: relative !important; z-index: 2 !important; max-width: 64% !important; margin: 28px auto !important; padding: 14px 18px !important; background: var(--pnq-panel-bg, #15151a) !important; border: 1px solid var(--pnq-panel-border, rgba(148,163,184,0.22)) !important; border-radius: 8px !important; }',
      /* Universal filter & export toolbar row */
      '.pi-enh-bar {',
      '  display: flex; align-items: center; gap: 6px; padding: 5px 11px; flex-wrap: wrap;',
      '  background: var(--pnq-head-bg, rgba(255,255,255,0.04));',
      '  border-bottom: 1px solid var(--pnq-panel-border, rgba(148,163,184,0.22));',
      '  font-size: 11px;',
      '}',
      '.pi-enh-q {',
      '  flex: 1 1 140px; min-width: 110px; height: 22px !important; padding: 2px 7px !important;',
      '  background: var(--pnq-input-bg, #0d1117) !important; color: var(--pnq-panel-fg, #e2e8f0) !important;',
      '  border: 1px solid var(--pnq-panel-border, rgba(148,163,184,0.3)) !important; border-radius: 5px; font-size: 11px !important;',
      '}',
      '.pi-enh-btn {',
      '  background: var(--pnq-hover-bg, rgba(148,163,184,0.14)); color: var(--pnq-panel-fg, #e2e8f0);',
      '  border: 1px solid var(--pnq-panel-border, rgba(148,163,184,0.3)); border-radius: 5px;',
      '  padding: 2px 8px; font-size: 11px; cursor: pointer; line-height: 1.4;',
      '}',
      '.pi-enh-btn.is-on { background: var(--pnq-primary-btn-bg, #3c708a); color: var(--pnq-primary-btn-fg, #ffffff); border-color: var(--pnq-primary-btn-bg, #3c708a); }',
      '.pi-vlan-pill {',
      '  display: inline-block; margin-left: 6px; padding: 0 5px; border-radius: 4px;',
      '  background: rgba(56, 189, 248, 0.18); color: #38bdf8; border: 1px solid rgba(56,189,248,0.45);',
      '  font-size: 9px; font-weight: 700; vertical-align: middle;',
      '}',
      '.pi-stall-div {',
      '  margin: 4px 14%; padding: 2px 8px; text-align: center; font-size: 10px; font-weight: 600;',
      '  color: #f59e0b; background: rgba(245,158,11,0.1); border: 1px dashed rgba(245,158,11,0.4); border-radius: 5px;',
      '}',
      '.pi-evtwrap.pi-enh-hidden { display: none !important; }',
      /* Light & Solarized Light theme readability */
      'html:not([data-azam-skin]):is(.pnq-light, [data-theme-profile="light"], [data-theme-profile="high-contrast-light"], [data-theme-profile="harbor-blue"]) .pi-modal, html:not([data-azam-skin]).pnq-light .pi-modal, .pnq-theme-light .pi-modal { background: var(--pnq-panel-bg, #ffffff) !important; color: var(--pnq-panel-fg, #0f172a) !important; border-color: var(--pnq-panel-border, #cbd5e1) !important; }',
      'html:not([data-azam-skin]):is(.pnq-light, [data-theme-profile="light"], [data-theme-profile="high-contrast-light"], [data-theme-profile="harbor-blue"]) .pi-enh-bar, html:not([data-azam-skin]).pnq-light .pi-enh-bar, .pnq-theme-light .pi-enh-bar { background: var(--pnq-head-bg, #f1f5f9) !important; border-bottom-color: var(--pnq-panel-border, #cbd5e1) !important; }',
      'html:not([data-azam-skin]):is(.pnq-light, [data-theme-profile="light"], [data-theme-profile="high-contrast-light"], [data-theme-profile="harbor-blue"]) .pi-enh-btn, html:not([data-azam-skin]).pnq-light .pi-enh-btn, .pnq-theme-light .pi-enh-btn { background: #f8fafc !important; color: #0f172a !important; border-color: #cbd5e1 !important; }',
      'html:not([data-azam-skin]):is(.pnq-light, [data-theme-profile="light"], [data-theme-profile="high-contrast-light"], [data-theme-profile="harbor-blue"]) .pi-enh-btn.is-on, html:not([data-azam-skin]).pnq-light .pi-enh-btn.is-on, .pnq-theme-light .pi-enh-btn.is-on { background: var(--pnq-primary-btn-bg, #1d4ed8) !important; color: var(--pnq-primary-btn-fg, #ffffff) !important; border-color: var(--pnq-primary-btn-bg, #1d4ed8) !important; }',
      'html:not([data-azam-skin]):is(.pnq-light, [data-theme-profile="light"], [data-theme-profile="high-contrast-light"], [data-theme-profile="harbor-blue"]) .pi-vlan-pill { background: rgba(2,132,199,0.12) !important; color: #0369a1 !important; border-color: rgba(2,132,199,0.4) !important; }',
      'html:not([data-azam-skin]):is(.pnq-light, [data-theme-profile="light"], [data-theme-profile="high-contrast-light"], [data-theme-profile="harbor-blue"]) .pi-stall-div { color: #92400e !important; background: rgba(254,243,199,0.8) !important; border-color: rgba(217,119,6,0.5) !important; }',
      'html:not([data-azam-skin])[data-theme-profile="solarized-light"] .pi-modal { background: #fdf6e3 !important; color: #073642 !important; border-color: #d6ceb6 !important; }',
      'html:not([data-azam-skin])[data-theme-profile="solarized-light"] .pi-enh-bar { background: #eee8d5 !important; border-bottom-color: #d6ceb6 !important; }',
      'html:not([data-azam-skin])[data-theme-profile="solarized-light"] .pi-enh-btn, html:not([data-azam-skin])[data-theme-profile="solarized-light"] .pi-enh-q { background: #eee8d5 !important; color: #073642 !important; border-color: #d6ceb6 !important; }',
      'html:not([data-azam-skin])[data-theme-profile="solarized-light"] .pi-enh-btn.is-on { background: var(--pnq-primary-btn-bg, #1d6fa5) !important; color: var(--pnq-primary-btn-fg, #fdf6e3) !important; border-color: var(--pnq-primary-btn-bg, #1d6fa5) !important; }',
      /* Wave 2: Packet Detail Drawer (OSI layers / Inbound / Outbound / Journey / Conversation) inside .pi-modal */
      '.pi-modal.pnq-pi-detail-shell { width: 490px !important; max-width: calc(100vw - 32px) !important; height: auto !important; max-height: calc(100vh - 150px) !important; min-height: 290px !important; top: 68px; right: 20px; left: auto; z-index: 100074 !important; display: flex; flex-direction: column; backdrop-filter: none !important; }',
      '.pi-w2-sub { font-size: 11px; color: var(--pnq-fg-dim, #94a3b8); padding: 4px 12px 6px; border-bottom: 1px solid var(--pnq-panel-border, rgba(148,163,184,0.2)); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }',
      '.pi-w2-tabs { display: flex; align-items: center; gap: 3px; padding: 6px 10px 0; border-bottom: 1px solid var(--pnq-panel-border, rgba(148,163,184,0.24)); flex-wrap: nowrap; overflow-x: auto; }',
      '.pi-w2-tab { background: transparent; color: var(--pnq-fg-dim, #94a3b8); border: 1px solid transparent; border-bottom: none; border-radius: 6px 6px 0 0; padding: 5px 10px; font-size: 11px; font-weight: 600; cursor: pointer; white-space: nowrap; }',
      '.pi-w2-tab:hover { color: var(--pnq-fg-strong, #f8fafc); }',
      '.pi-w2-tab.is-on { color: var(--pnq-fg-strong, #f8fafc); background: var(--pnq-input-bg, rgba(15,23,42,0.55)); border-color: var(--pnq-panel-border, rgba(148,163,184,0.32)); }',
      '.pi-w2-body { flex: 1 1 auto; overflow-y: auto; padding: 10px 12px; font-size: 11.5px; min-height: 150px; max-height: 360px; }',
      '.pi-w2-layer { border: 1px solid var(--pnq-panel-border, rgba(148,163,184,0.25)); border-radius: 6px; margin-bottom: 7px; overflow: hidden; }',
      '.pi-w2-layer > summary { padding: 5px 9px; cursor: pointer; font-weight: 600; font-size: 11px; background: var(--pnq-head-bg, rgba(148,163,184,0.08)); color: var(--pnq-fg-strong, #f8fafc); list-style: none; }',
      '.pi-w2-kv { width: 100%; border-collapse: collapse; font-size: 10.5px; background: var(--pnq-panel-bg, #15151a) !important; color: var(--pnq-panel-fg, #e2e8f0) !important; margin: 0 !important; }',
      '.pi-w2-kv tbody, .pi-w2-kv thead, .pi-w2-kv tfoot, .pi-w2-kv tr, .pi-w2-kv th, .pi-w2-kv td { background: transparent !important; color: var(--pnq-panel-fg, #e2e8f0) !important; }',
      '.pi-w2-kv td { padding: 3px 9px; border-top: 1px solid var(--pnq-hover-bg, rgba(148,163,184,0.16)); font-family: ui-monospace, Consolas, monospace; vertical-align: top; }',
      '.pi-w2-kv td:first-child { width: 42%; color: var(--pnq-fg-dim, #94a3b8) !important; font-family: inherit; }',
      '.pi-w2-kv tr.is-diff td { background: rgba(245,158,11,0.22) !important; color: #fef08a !important; font-weight: 600 !important; }',
      '.pi-w2-kv tr.is-diff td:first-child { color: #fde047 !important; }',
      '.pi-w2-diff-banner { margin-bottom: 7px; padding: 5px 8px; border-radius: 5px; border: 1px solid rgba(245,158,11,0.45); background: rgba(245,158,11,0.14); color: var(--pnq-panel-fg, #fef3c7); font-size: 10.5px; line-height: 1.4; }',
      '.pi-w2-hop { display: flex; gap: 9px; padding: 6px 8px; border-radius: 6px; border: 1px solid transparent; cursor: pointer; margin-bottom: 4px; align-items: flex-start; }',
      '.pi-w2-hop:hover { background: var(--pnq-hover-bg, rgba(148,163,184,0.1)); }',
      '.pi-w2-hop.is-cur { border-color: var(--pnq-accent, #38bdf8); background: var(--pnq-accent-soft, rgba(56,189,248,0.14)); }',
      '.pi-w2-hop-dot { width: 10px; height: 10px; border-radius: 50%; margin-top: 3px; flex: 0 0 auto; background: #64748b; }',
      '.pi-w2-hop.is-cur .pi-w2-hop-dot { background: var(--pnq-accent, #38bdf8); }',
      '.pi-w2-hop-main { flex: 1 1 auto; min-width: 0; }',
      '.pi-w2-hop-title { font-weight: 600; color: var(--pnq-fg-strong, #f8fafc); }',
      '.pi-w2-hop-meta { font-size: 10px; color: var(--pnq-fg-dim, #94a3b8); font-family: ui-monospace, Consolas, monospace; }',
      '.pi-w2-hop-ms { font-size: 10px; font-family: ui-monospace, Consolas, monospace; color: var(--pnq-fg-dim, #94a3b8); white-space: nowrap; }',
      '.pi-w2-badge { display: inline-block; padding: 1px 6px; border-radius: 999px; font-size: 9.5px; font-weight: 700; margin-left: 5px; }',
      '.pi-w2-badge.diff { background: rgba(245,158,11,0.18); color: #fbbf24; border: 1px solid rgba(245,158,11,0.45); }',
      '.pi-w2-badge.drop { background: rgba(239,68,68,0.18); color: #f87171; border: 1px solid rgba(239,68,68,0.45); }',
      '.pi-w2-badge.info { background: rgba(56,189,248,0.16); color: #38bdf8; border: 1px solid rgba(56,189,248,0.45); }',
      '.pi-w2-conv-row { display: flex; gap: 6px; padding: 4px 7px; border-radius: 4px; font-size: 10.5px; cursor: pointer; border-bottom: 1px solid var(--pnq-hover-bg, rgba(148,163,184,0.12)); align-items: center; }',
      '.pi-w2-conv-row:hover { background: var(--pnq-hover-bg, rgba(148,163,184,0.1)); }',
      '.pi-w2-conv-row.is-cur { background: var(--pnq-accent-soft, rgba(56,189,248,0.18)); font-weight: 600; }',
      '.pi-w2-foot { display: flex; align-items: center; gap: 6px; padding: 7px 10px; border-top: 1px solid var(--pnq-panel-border, rgba(148,163,184,0.22)); background: var(--pnq-head-bg, rgba(255,255,255,0.03)); font-size: 10.5px; }',
      '.pi-w2-ws-btn { margin-left: auto; }',
      'html:not([data-azam-skin]).pnq-light .pi-w2-tab.is-on, html:not([data-azam-skin])[data-theme-profile="light"] .pi-w2-tab.is-on, html:not([data-azam-skin])[data-theme-profile="harbor-blue"] .pi-w2-tab.is-on{ background: #f8fafc !important; color: #0f172a !important; border-color: #cbd5e1 !important; }',
      'html:not([data-azam-skin]).pnq-light .pi-w2-layer > summary, html:not([data-azam-skin])[data-theme-profile="light"] .pi-w2-layer > summary, html:not([data-azam-skin])[data-theme-profile="harbor-blue"] .pi-w2-layer > summary{ background: #f1f5f9 !important; color: #0f172a !important; }',
      'html:not([data-azam-skin]).pnq-light .pi-w2-kv, html:not([data-azam-skin])[data-theme-profile="light"] .pi-w2-kv, html:not([data-azam-skin])[data-theme-profile="harbor-blue"] .pi-w2-kv{ background: #ffffff !important; color: #0f172a !important; }',
      'html:not([data-azam-skin]).pnq-light .pi-w2-kv td, html:not([data-azam-skin])[data-theme-profile="light"] .pi-w2-kv td, html:not([data-azam-skin])[data-theme-profile="harbor-blue"] .pi-w2-kv td{ color: #0f172a !important; border-top-color: #e2e8f0 !important; }',
      'html:not([data-azam-skin]).pnq-light .pi-w2-kv td:first-child, html:not([data-azam-skin])[data-theme-profile="light"] .pi-w2-kv td:first-child, html:not([data-azam-skin])[data-theme-profile="harbor-blue"] .pi-w2-kv td:first-child{ color: #475569 !important; }',
      'html:not([data-azam-skin]).pnq-light .pi-w2-kv tr.is-diff td, html:not([data-azam-skin])[data-theme-profile="light"] .pi-w2-kv tr.is-diff td, html:not([data-azam-skin])[data-theme-profile="harbor-blue"] .pi-w2-kv tr.is-diff td{ background: #fef3c7 !important; color: #92400e !important; }',
      'html:not([data-azam-skin]).pnq-light .pi-w2-kv tr.is-diff td:first-child, html:not([data-azam-skin])[data-theme-profile="light"] .pi-w2-kv tr.is-diff td:first-child, html:not([data-azam-skin])[data-theme-profile="harbor-blue"] .pi-w2-kv tr.is-diff td:first-child{ color: #78350f !important; }',
      'html:not([data-azam-skin]).pnq-light .pi-w2-diff-banner, html:not([data-azam-skin])[data-theme-profile="light"] .pi-w2-diff-banner, html:not([data-azam-skin])[data-theme-profile="harbor-blue"] .pi-w2-diff-banner{ background: #fef3c7 !important; color: #78350f !important; border-color: rgba(217,119,6,0.5) !important; }',
      'html:not([data-azam-skin]).pnq-light .pi-w2-hop-title, html:not([data-azam-skin])[data-theme-profile="light"] .pi-w2-hop-title, html:not([data-azam-skin])[data-theme-profile="harbor-blue"] .pi-w2-hop-title{ color: #0f172a !important; }',
      'html:not([data-azam-skin]).pnq-light .pi-w2-badge.diff, html:not([data-azam-skin])[data-theme-profile="light"] .pi-w2-badge.diff, html:not([data-azam-skin])[data-theme-profile="harbor-blue"] .pi-w2-badge.diff{ color: #92400e !important; background: #fef3c7 !important; }',
      'html:not([data-azam-skin]).pnq-light .pi-w2-badge.drop, html:not([data-azam-skin])[data-theme-profile="light"] .pi-w2-badge.drop, html:not([data-azam-skin])[data-theme-profile="harbor-blue"] .pi-w2-badge.drop{ color: #991b1b !important; background: #fee2e2 !important; }',
      'html:not([data-azam-skin]).pnq-light .pi-w2-badge.info, html:not([data-azam-skin])[data-theme-profile="light"] .pi-w2-badge.info, html:not([data-azam-skin])[data-theme-profile="harbor-blue"] .pi-w2-badge.info{ color: #0369a1 !important; background: #e0f2fe !important; }',
      'html:not([data-azam-skin])[data-theme-profile="solarized-light"] .pi-w2-kv { background: #fdf6e3 !important; color: #073642 !important; }',
      'html:not([data-azam-skin])[data-theme-profile="solarized-light"] .pi-w2-kv td { color: #073642 !important; border-top-color: #e6dec8 !important; }',
      'html:not([data-azam-skin])[data-theme-profile="solarized-light"] .pi-w2-kv td:first-child { color: #586e75 !important; }',
      'html:not([data-azam-skin])[data-theme-profile="solarized-light"] .pi-w2-layer > summary, html:not([data-azam-skin])[data-theme-profile="solarized-light"] .pi-w2-tab.is-on { background: #eee8d5 !important; color: #073642 !important; border-color: #d6ceb6 !important; }',
      'html:not([data-azam-skin])[data-theme-profile="solarized-light"] .pi-modal.pnq-pi-detail-shell { background: #fdf6e3 !important; color: #073642 !important; border-color: #d6ceb6 !important; }',
      'html:not([data-azam-skin])[data-theme-profile="solarized-light"] .pi-modal.pnq-pi-detail-shell .pi-bar, html:not([data-azam-skin])[data-theme-profile="solarized-light"] .pi-modal.pnq-pi-detail-shell .pi-w2-foot { background: #eee8d5 !important; border-color: #d6ceb6 !important; color: #073642 !important; }',
      'html:not([data-azam-skin])[data-theme-profile="solarized-light"] .pi-w2-hop-title { color: #073642 !important; }'
    ].join('\n');
    (document.head || document.documentElement).appendChild(st);
  }

  function isHeartbeatRow(wrapEl) {
    var chip = wrapEl.querySelector('.pi-chip');
    var label = (chip ? chip.textContent : '').trim().toLowerCase();
    var cls = (wrapEl.querySelector('.pi-evt') && wrapEl.querySelector('.pi-evt').className) || '';
    if (cls.indexOf('sev-warn') >= 0 || cls.indexOf('sev-event') >= 0) return false;
    return label === 'keepalive' || label === 'hello' || label === 'iih' || label === 'config bpdu' || label === 'rst bpdu';
  }

  function applyRowFilters(modal) {
    if (!modal || modal._piApplying) return;
    modal._piApplying = true;
    var mo = modal._pnqLadderMo;
    if (mo) {
      try { mo.takeRecords(); mo.disconnect(); } catch (_) {}
    }
    try {
      var hideHb = modal.dataset.piHideHb === '1';
      var q = (modal.dataset.piQuery || '').trim().toLowerCase();
      var clockMode = modal.dataset.piClock === '1';
      var wraps = modal.querySelectorAll('.pi-evtwrap');
      var prevTs = null;

      modal.querySelectorAll('.pi-stall-div').forEach(function (el) { el.remove(); });

      wraps.forEach(function (w) {
        var hidden = false;
        if (hideHb && isHeartbeatRow(w)) hidden = true;
        if (!hidden && q) {
          var txt = (w.textContent || '').toLowerCase();
          if (txt.indexOf(q) < 0) hidden = true;
        }
        w.classList.toggle('pi-enh-hidden', hidden);

        var tsAttr = parseFloat(w.getAttribute('data-ts') || '0');
        var timeEl = w.querySelector('.pi-time');
        if (timeEl && tsAttr > 0) {
          if (!timeEl.dataset.piRel) timeEl.dataset.piRel = timeEl.textContent;
          if (clockMode) {
            var d = new Date(tsAttr * 1000);
            timeEl.textContent = d.toTimeString().slice(0, 8);
          } else {
            timeEl.textContent = timeEl.dataset.piRel;
          }
        }

        if (!hidden && tsAttr > 0) {
          if (prevTs !== null && (tsAttr - prevTs) >= STALL_GAP_SEC) {
            var div = document.createElement('div');
            div.className = 'pi-stall-div';
            div.textContent = '⏸ +' + (tsAttr - prevTs).toFixed(1) + 's silence / stall gap';
            w.parentNode.insertBefore(div, w);
          }
          prevTs = tsAttr;
        }

        // Attach VLAN pill if matched in stored event map for this modal's network_id
        var chip = w.querySelector('.pi-chip');
        if (chip && !chip.querySelector('.pi-vlan-pill') && tsAttr > 0) {
          var ev = findMatchingEvent(modal, tsAttr, chip.textContent);
          if (ev && ev.fields && ev.fields.vlan) {
            var vp = document.createElement('span');
            vp.className = 'pi-vlan-pill';
            vp.textContent = 'VLAN ' + ev.fields.vlan;
            chip.append(' ', vp);
          }
        }
      });
    } finally {
      if (mo && modal._pnqLadderEl) {
        try {
          mo.takeRecords();
          mo.observe(modal._pnqLadderEl, { childList: true });
        } catch (_) {}
      }
      modal._piApplying = false;
    }
  }

  function findMatchingEvent(modal, ts, chipLabel) {
    var netId = (modal && modal.dataset && modal.dataset.piNetId) || '';
    var keys = netId && activeEventsByNet[netId]
      ? [netId]
      : (netId ? [] : Object.keys(activeEventsByNet));
    for (var i = 0; i < keys.length; i++) {
      var arr = activeEventsByNet[keys[i]] || [];
      for (var j = 0; j < arr.length; j++) {
        if (Math.abs((arr[j].ts || 0) - ts) < 0.01 && (!chipLabel || chipLabel.indexOf(arr[j].label) === 0)) {
          return arr[j];
        }
      }
    }
    return null;
  }

  function findLinkForModal(modal) {
    var aEl = modal.querySelector('.pi-head-a');
    var bEl = modal.querySelector('.pi-head-b');
    var aName = aEl ? (aEl.dataset.piBaseName || aEl.textContent.trim()) : '';
    var bName = bEl ? (bEl.dataset.piBaseName || bEl.textContent.trim()) : '';
    if (lastLaunchedMeta && lastLaunchedMeta.netid != null && (Date.now() - lastLaunchedMeta.ts < 8000)) {
      var exact = cachedLinks.find(function (l) { return String(l.network_id) === String(lastLaunchedMeta.netid); });
      if (exact) return exact;
    }
    return cachedLinks.find(function (l) {
      return (l.a === aName && l.b === bName) || (l.a === bName && l.b === aName);
    }) || null;
  }

  function buildMarkdownReport(modal) {
    var title = (modal.querySelector('.pi-title') && modal.querySelector('.pi-title').textContent.trim()) || 'Protocol Inspector';
    var proto = (modal.querySelector('.pi-proto') && modal.querySelector('.pi-proto').value) || '';
    var fsm = (modal.querySelector('.pi-fsm-badge') && modal.querySelector('.pi-fsm-badge').textContent.trim()) || '';
    var aHead = (modal.querySelector('.pi-head-a') && modal.querySelector('.pi-head-a').textContent.trim()) || 'A';
    var bHead = (modal.querySelector('.pi-head-b') && modal.querySelector('.pi-head-b').textContent.trim()) || 'B';
    var lines = ['# ' + title + ' (' + String(proto).toUpperCase() + (fsm ? ' — ' + fsm : '') + ')', ''];
    lines.push('| Time | Direction | Message | Detail |');
    lines.push('| :--- | :--- | :--- | :--- |');
    modal.querySelectorAll('.pi-evtwrap:not(.pi-enh-hidden)').forEach(function (w) {
      var tm = (w.querySelector('.pi-time') && w.querySelector('.pi-time').textContent.trim()) || '';
      var evt = w.querySelector('.pi-evt');
      var dir = evt && evt.classList.contains('ab') ? aHead + ' -> ' + bHead : bHead + ' -> ' + aHead;
      var msg = (w.querySelector('.pi-chip') && w.querySelector('.pi-chip').textContent.replace(/\s+/g, ' ').trim()) || '';
      var why = (w.querySelector('.pi-why') && w.querySelector('.pi-why').textContent.trim()) || '';
      var mdCell = function (v) { return String(v || '').replace(/\|/g, '/'); };
      lines.push('| ' + mdCell(tm) + ' | ' + mdCell(dir) + ' | ' + mdCell(msg) + ' | ' + mdCell(why) + ' |');
    });
    return lines.join('\n');
  }

  function enhanceModal(modal) {
    if (!modal) return;
    if (window.__pnqEnhBus && typeof window.__pnqEnhBus.bindFocusRaise === 'function') {
      window.__pnqEnhBus.bindFocusRaise(modal);
    }
    if (modal.dataset.pnqPiEnhanced === '1') return;
    modal.dataset.pnqPiEnhanced = '1';
    ensureCss();

    // Drag safety clamp below #pnetlab-quickbar (PI-BUG-05)
    var bar = modal.querySelector('.pi-bar');
    if (bar && !window.__pnqPiGlobalClampBound) {
      window.__pnqPiGlobalClampBound = true;
      window.addEventListener('mouseup', function () {
        document.querySelectorAll('.pi-modal').forEach(function (m) {
          if (parseFloat(m.style.top || '99') < 62) m.style.top = '64px';
        });
      });
    }

    // Apply preselected protocol if launched from Network Watcher
    if (lastLaunchedMeta && lastLaunchedMeta.proto && (Date.now() - lastLaunchedMeta.ts < 5000)) {
      var pSel = modal.querySelector('.pi-proto');
      if (pSel) {
        for (var i = 0; i < pSel.options.length; i++) {
          if (pSel.options[i].value === lastLaunchedMeta.proto) {
            pSel.value = lastLaunchedMeta.proto;
            pSel.dispatchEvent(new Event('change', { bubbles: true }));
            break;
          }
        }
      }
    }

    // Inject interface pair subtitles in .pi-head-a / .pi-head-b
    var lk = findLinkForModal(modal);
    var headA = modal.querySelector('.pi-head-a');
    var headB = modal.querySelector('.pi-head-b');
    if (headA && !headA.dataset.piBaseName) headA.dataset.piBaseName = headA.textContent.trim();
    if (headB && !headB.dataset.piBaseName) headB.dataset.piBaseName = headB.textContent.trim();
    if (lk) {
      modal.dataset.piNetId = String(lk.network_id || '');
      var aIf = lk.a_iface || lk.a_if || '';
      var bIf = lk.b_iface || lk.b_if || '';
      var applyHeads = function () {
        if (headA && aIf && headA.textContent.indexOf('(') < 0) headA.textContent = (lk.a || headA.dataset.piBaseName) + ' (' + aIf + ')';
        if (headB && bIf && headB.textContent.indexOf('(') < 0) headB.textContent = (lk.b || headB.dataset.piBaseName) + ' (' + bIf + ')';
      };
      applyHeads();
      setTimeout(applyHeads, 60);
    }

    // Add universal Filter & Export bar between .pi-heads and .pi-fsm/.pi-ladder
    var heads = modal.querySelector('.pi-heads');
    if (heads && !modal.querySelector('.pi-enh-bar')) {
      var eb = document.createElement('div');
      eb.className = 'pi-enh-bar';

      var qIn = document.createElement('input');
      qIn.type = 'text';
      qIn.className = 'pi-enh-q';
      qIn.placeholder = 'Filter IP, RID, AS, error...';
      qIn.oninput = function () {
        modal.dataset.piQuery = qIn.value || '';
        applyRowFilters(modal);
      };

      var hbBtn = document.createElement('button');
      hbBtn.type = 'button';
      hbBtn.className = 'pi-enh-btn';
      hbBtn.textContent = 'Hide Heartbeats';
      hbBtn.title = 'Hide repetitive KEEPALIVE / Hello / steady BPDUs';
      hbBtn.onclick = function () {
        var on = modal.dataset.piHideHb !== '1';
        modal.dataset.piHideHb = on ? '1' : '0';
        hbBtn.classList.toggle('is-on', on);
        applyRowFilters(modal);
      };

      var tmBtn = document.createElement('button');
      tmBtn.type = 'button';
      tmBtn.className = 'pi-enh-btn';
      tmBtn.textContent = '+0.0s';
      tmBtn.title = 'Toggle relative (+0.0s) vs wall-clock (HH:MM:SS) timestamps';
      tmBtn.onclick = function () {
        var on = modal.dataset.piClock !== '1';
        modal.dataset.piClock = on ? '1' : '0';
        tmBtn.classList.toggle('is-on', on);
        tmBtn.textContent = on ? 'Clock' : '+0.0s';
        applyRowFilters(modal);
      };

      var cpBtn = document.createElement('button');
      cpBtn.type = 'button';
      cpBtn.className = 'pi-enh-btn';
      cpBtn.textContent = 'Copy MD';
      cpBtn.onclick = function () {
        var md = buildMarkdownReport(modal);
        if (navigator.clipboard && navigator.clipboard.writeText) {
          navigator.clipboard.writeText(md).catch(function () {});
        }
        cpBtn.textContent = 'Copied!';
        setTimeout(function () { cpBtn.textContent = 'Copy MD'; }, 1200);
      };

      var exBtn = document.createElement('button');
      exBtn.type = 'button';
      exBtn.className = 'pi-enh-btn';
      exBtn.textContent = 'Export JSON';
      exBtn.onclick = function () {
        var keys = Object.keys(activeEventsByNet);
        var nid = modal.dataset.piNetId || (activeEventsByNet['default'] ? 'default' : (keys.length === 1 ? keys[0] : 'default'));
        var data = { title: (modal.querySelector('.pi-title') && modal.querySelector('.pi-title').textContent.trim()) || '', events: activeEventsByNet[nid] || [] };
        var blob = new Blob([JSON.stringify(data, null, 2)], { type: 'application/json' });
        var a = document.createElement('a');
        a.href = URL.createObjectURL(blob);
        a.download = 'prototrace-net' + nid + '.json';
        a.click();
        setTimeout(function () { URL.revokeObjectURL(a.href); }, 1000);
      };

      eb.append(qIn, hbBtn, tmBtn, cpBtn, exBtn);
      heads.insertAdjacentElement('afterend', eb);
    }

    var ladder = modal.querySelector('.pi-ladder');
    if (ladder && typeof MutationObserver !== 'undefined') {
      modal._pnqLadderEl = ladder;
      modal._pnqLadderMo = new MutationObserver(function () { applyRowFilters(modal); });
      modal._pnqLadderMo.observe(ladder, { childList: true });
    }
  }

  // Passive fetch interceptor to capture ?list=1 link metadata and per-event VLAN/fields cleanly
  var origFetch = window.fetch;
  if (typeof origFetch === 'function') {
    window.fetch = function (input, init) {
      var url = typeof input === 'string' ? input : (input && input.url) || '';
      var bodyNid = '';
      if (url.indexOf('/pnq-prototrace.php') >= 0 && init && typeof init.body === 'string') {
        try {
          var reqObj = JSON.parse(init.body);
          if (reqObj && reqObj.network_id != null && Number(reqObj.network_id) > 0) bodyNid = String(reqObj.network_id);
        } catch (_) {}
      }
      var p = origFetch.apply(this, arguments);
      if (url.indexOf('/pnq-prototrace.php') >= 0) {
        p.then(function (resp) {
          if (!resp || !resp.ok) return;
          resp.clone().json().then(function (j) {
            if (!j) return;
            if (Array.isArray(j.links)) cachedLinks = j.links;
            if (Array.isArray(j.events)) {
              var m = url.match(/network_id=(\d+)/);
              var nid = (m && m[1]) || bodyNid || (j.network_id != null ? String(j.network_id) : 'default');
              var cur = activeEventsByNet[nid] || [];
              var seen = new Set(cur.map(function (e) { return e.seq; }));
              j.events.forEach(function (ev) {
                if (ev.seq == null || !seen.has(ev.seq)) {
                  if (ev.seq != null) seen.add(ev.seq);
                  cur.push(ev);
                  if (cur.length > 2000) cur.shift();
                }
              });
              activeEventsByNet[nid] = cur;
              document.querySelectorAll('.pi-modal').forEach(applyRowFilters);
            }
          }).catch(function () {});
        }).catch(function () {});
      }
      return p;
    };
  }

  // Record launch metadata from .action-protoinspect clicks
  document.addEventListener('click', function (ev) {
    var tr = ev.target && ev.target.closest && ev.target.closest('.action-protoinspect');
    if (tr) {
      lastLaunchedMeta = {
        src: tr.getAttribute('data-src'),
        dst: tr.getAttribute('data-dst'),
        netid: tr.getAttribute('data-netid'),
        proto: tr.getAttribute('data-proto') || '',
        ts: Date.now()
      };
    }
  }, true);

  // PI-BUG-05: Stop active pnet-prototrace-* daemon on tab close / navigation (skip invalid network_id=0)
  window.addEventListener('pagehide', function () {
    var active = document.querySelector('.pi-modal .pi-start.on');
    if (active && navigator.sendBeacon) {
      var m = active.closest('.pi-modal');
      var nid = m && m.dataset.piNetId ? parseInt(m.dataset.piNetId, 10) : 0;
      if (nid > 0) {
        try {
          navigator.sendBeacon('/pnq-prototrace.php', new Blob([JSON.stringify({ action: 'stop', network_id: nid })], { type: 'application/json' }));
        } catch (_) {}
      }
    }
  });

  // Close topmost Protocol Inspector modal cleanly on Escape (respecting defaultPrevented stack)
  document.addEventListener('keydown', function (ev) {
    if (ev.key !== 'Escape' || ev.defaultPrevented) return;
    var modals = document.querySelectorAll('.pi-modal');
    if (!modals.length) return;
    var topModal = modals[modals.length - 1];
    var q = topModal.querySelector('.pi-enh-q');
    if (document.activeElement === q && q && q.value) {
      q.value = '';
      applyRowFilters(topModal);
      ev.preventDefault();
      return;
    }
    var closeBtn = Array.prototype.find.call(
      topModal.querySelectorAll('.pi-bar button'),
      function (b) { return /^(×|✕|x|close)$/i.test((b.textContent || '').trim()) || /close/i.test(b.getAttribute('aria-label') || b.title || ''); }
    );
    if (closeBtn) {
      closeBtn.click();
      ev.preventDefault();
    }
  });

  function scan() {
    ensureCss();
    document.querySelectorAll('.pi-modal').forEach(enhanceModal);
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', scan);
  } else {
    scan();
  }
  if (typeof MutationObserver !== 'undefined') {
    var piScanTimer = 0;
    if (window.__pnqEnhBus && typeof window.__pnqEnhBus.subscribe === 'function') {
      window.__pnqEnhBus.subscribe(scan);
    } else {
      new MutationObserver(function () {
        if (piScanTimer) return;
        piScanTimer = setTimeout(function () { piScanTimer = 0; scan(); }, 60);
      }).observe(document.documentElement, { childList: true, subtree: true });
    }
  }

  window.__pnqPiEnhancer = {
    version: '1.1.0',
    applyFiltersNow: function () { document.querySelectorAll('.pi-modal').forEach(applyRowFilters); },
    buildMarkdown: function () {
      var m = document.querySelector('.pi-modal');
      return m ? buildMarkdownReport(m) : '';
    },
    ingestMockEvents: function (nid, evs, links) {
      if (Array.isArray(links)) cachedLinks = links;
      activeEventsByNet[String(nid)] = evs || [];
      document.querySelectorAll('.pi-modal').forEach(applyRowFilters);
    },
    openPacketDetail: openPacketDetailModal,
    stitchJourneys: stitchJourneysJS,
    diffHop: diffHopJS,
    dissectOsiLayers: dissectOsiLayersJS,
    getDetailState: function () { return w2State; }
  };

  // ---- Wave 2: Client-side Journey Stitcher, OSI Layers, Inbound/Outbound Diff & Packet Detail Drawer ----
  var W2_DIFF_FIELDS = [
    ['src_mac', 'Src MAC'], ['dst_mac', 'Dst MAC'], ['outer_vlan', 'Outer VLAN'],
    ['inner_vlan', 'Inner VLAN'], ['mpls_label', 'MPLS Label'], ['mpls_ttl', 'MPLS TTL'],
    ['src_ip', 'Src IP'], ['dst_ip', 'Dst IP'], ['ttl', 'TTL / Hop Limit'],
    ['dscp', 'DSCP'], ['ecn', 'ECN'], ['df', 'DF Flag'], ['ip_cksum', 'IP Checksum'],
    ['sport', 'Src Port'], ['dport', 'Dst Port'], ['vni', 'VXLAN VNI']
  ];
  var w2State = { open: false, tab: 'journey', trace: [], ev: null, watchId: '', journeys: [], journey: null, hopIdx: 0 };

  function w2Esc(s) {
    return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) {
      return c === '&' ? '&amp;' : c === '<' ? '&lt;' : c === '>' ? '&gt;' : c === '"' ? '&quot;' : '&#39;';
    });
  }
  function w2Fields(ev) { return (ev && ev.fields) || {}; }
  function w2TsNs(ev) { return (ev && typeof ev.ts_ns === 'number' && ev.ts_ns > 0) ? ev.ts_ns : 0; }
  function w2IsL2Bcast(ev) {
    var f = w2Fields(ev);
    var p = String((ev && ev.proto) || '').toUpperCase();
    return /^(ARP|STP|RSTP|MSTP|PVST\+|RAPID PVST\+|LLDP|CDP)$/.test(p) || String(f.dst_mac || '').toLowerCase() === 'ff:ff:ff:ff:ff:ff';
  }
  function diffHopJS(inEv, outEv) {
    var fa = w2Fields(inEv), fb = w2Fields(outEv), changes = [];
    for (var i = 0; i < W2_DIFF_FIELDS.length; i++) {
      var k = W2_DIFF_FIELDS[i][0], lbl = W2_DIFF_FIELDS[i][1];
      var va = fa[k], vb = fb[k];
      if (va == null && vb == null) continue;
      if (String(va) !== String(vb)) changes.push({ field: k, label: lbl, before: va, after: vb });
    }
    return { changes: changes, changed_count: changes.length };
  }
  function w2CorrKey(ev) {
    var f = w2Fields(ev), p = String((ev && ev.proto) || '').toUpperCase();
    if (f.encrypted || p === 'ESP') return ['esp', f.esp_spi, f.esp_seq].join('|');
    if (w2IsL2Bcast(ev)) return ['l2', p, f.eth_type, f.arp_op, f.arp_spa, f.arp_tpa, f.payload_sha1_8].join('|');
    if (f.ip_version === 4 || f.ip_version === 6) {
      var ipP = f.ip_proto;
      if ((ipP === 1 || ipP === 58) && f.icmp_id != null) return ['icmp', f.src_ip, f.dst_ip, f.icmp_type, f.icmp_id, f.icmp_seq, f.payload_sha1_8].join('|');
      if (ipP === 6 && f.sport != null) return ['tcp', f.src_ip, f.dst_ip, f.sport, f.dport, f.tcp_seq, f.tcp_ack, f.payload_sha1_8].join('|');
      if (ipP === 17 && f.sport != null) return ['udp', f.src_ip, f.dst_ip, f.sport, f.dport, f.vni, f.payload_sha1_8].join('|');
      if (f.ip_id != null) return ['ip4', f.src_ip, f.dst_ip, ipP, f.ip_id, f.payload_sha1_8].join('|');
      return ['ip', f.src_ip, f.dst_ip, ipP, f.payload_sha1_8].join('|');
    }
    return ['raw', f.eth_type, f.src_mac, f.dst_mac, f.payload_sha1_8].join('|');
  }
  function w2ConvKey(ev) {
    var f = w2Fields(ev);
    if (f.ip_version === 4 || f.ip_version === 6) {
      var a = (f.src_ip || '') + ':' + (f.sport || 0), b = (f.dst_ip || '') + ':' + (f.dport || 0);
      return [f.ip_proto].concat([a, b].sort()).join('|');
    }
    if (f.arp_spa || f.arp_tpa) return ['ARP'].concat([f.arp_spa || '', f.arp_tpa || ''].sort()).join('|');
    return [ev.proto || 'ETH'].concat([f.src_mac || '', f.dst_mac || ''].sort()).join('|');
  }
  function stitchJourneysJS(events, clockSkewMs) {
    if (!Array.isArray(events) || !events.length) return [];
    var hostSet = {};
    events.forEach(function (e) { hostSet[e.host || 'master'] = true; });
    var skewWarn = Object.keys(hostSet).length > 1 && Math.abs(clockSkewMs || 0) > 1.0;
    var ordered = events.slice().sort(function (a, b) {
      return (w2TsNs(a) - w2TsNs(b)) || ((a.seq || 0) - (b.seq || 0));
    });
    var journeys = [];
    for (var i = 0; i < ordered.length; i++) {
      var ev = ordered[i], tNs = w2TsNs(ev), ck = w2CorrKey(ev);
      var win = w2IsL2Bcast(ev) ? 50000000 : 250000000;
      var matched = null;
      for (var j = journeys.length - 1; j >= 0; j--) {
        var jr = journeys[j], last = jr.events[jr.events.length - 1];
        var dt = (tNs && w2TsNs(last)) ? (tNs - w2TsNs(last)) : 0;
        if (dt > win && !skewWarn) continue;
        if (jr.key !== ck) continue;
        if (last.tap === ev.tap && last.dir === ev.dir) continue;
        matched = jr;
        break;
      }
      if (!matched) {
        journeys.push({ id: journeys.length, key: ck, proto: ev.proto || 'Ethernet', encrypted: !!w2Fields(ev).encrypted, skew_warn: skewWarn, dropped_at: null, events: [ev], hops: [] });
      } else {
        matched.events.push(ev);
      }
    }
    journeys.forEach(function (jr) {
      var t0 = w2TsNs(jr.events[0]);
      jr.hops = jr.events.map(function (cur, idx) {
        var prev = idx > 0 ? jr.events[idx - 1] : null;
        var dms = (prev && w2TsNs(cur) && w2TsNs(prev) && !skewWarn) ? (w2TsNs(cur) - w2TsNs(prev)) / 1e6 : 0;
        var tms = (w2TsNs(cur) && t0 && !skewWarn) ? (w2TsNs(cur) - t0) / 1e6 : 0;
        var df = prev ? diffHopJS(prev, cur) : { changes: [], changed_count: 0 };
        return {
          hop: idx + 1, seq: cur.seq, from: cur.last_device || '', to: cur.at_device || '',
          tap: cur.tap || '', dir: cur.dir || '', vlan: cur.vlan || w2Fields(cur).outer_vlan || '',
          delta_ms: Math.round(dms * 1000) / 1000, total_ms: Math.round(tms * 1000) / 1000,
          changes: df.changes, changed_count: df.changed_count, inbound: prev, outbound: cur
        };
      });
    });
    return journeys;
  }
  function dissectOsiLayersJS(ev) {
    var f = w2Fields(ev), out = [];
    var push = function (layer, title, rows) {
      var filt = rows.filter(function (r) { return r[1] !== undefined && r[1] !== null && r[1] !== ''; });
      if (filt.length) out.push({ layer: layer, title: title, fields: filt });
    };
    push('L2', 'Layer 2 — Data Link', [
      ['Src MAC', f.src_mac], ['Dst MAC', f.dst_mac], ['EtherType', f.eth_type],
      ['Outer VLAN', f.outer_vlan], ['Inner VLAN', f.inner_vlan],
      ['MPLS Label', f.mpls_label], ['MPLS TTL', f.mpls_ttl],
      ['Wire length', f.wirelen != null ? f.wirelen + ' B' : null]
    ]);
    if (f.arp_op != null) {
      push('L3', 'Layer 2/3 — ARP', [
        ['Opcode', f.arp_op === 1 ? 'Request (1)' : (f.arp_op === 2 ? 'Reply (2)' : f.arp_op)],
        ['Sender MAC', f.arp_sha], ['Sender IP', f.arp_spa], ['Target MAC', f.arp_tha], ['Target IP', f.arp_tpa]
      ]);
    } else if (f.ip_version === 4 || f.ip_version === 6) {
      push('L3', 'Layer 3 — Network (IPv' + f.ip_version + ')', [
        ['Version', 'IPv' + f.ip_version], ['Src IP', f.src_ip], ['Dst IP', f.dst_ip],
        ['TTL / Hop Limit', f.ttl], ['IP ID', f.ip_id], ['DF Flag', f.df],
        ['DSCP', f.dscp], ['ECN', f.ecn], ['Protocol', f.ip_proto], ['Header Checksum', f.ip_cksum]
      ]);
    }
    if (f.sport != null || f.icmp_type != null || f.esp_spi) {
      push('L4', 'Layer 4 — Transport / Control', [
        ['Src Port', f.sport], ['Dst Port', f.dport], ['TCP Seq', f.tcp_seq],
        ['TCP Ack', f.tcp_ack], ['TCP Flags', f.tcp_flags], ['TCP Window', f.tcp_win],
        ['ICMP Type', f.icmp_type], ['ICMP Code', f.icmp_code], ['ICMP ID', f.icmp_id], ['ICMP Seq', f.icmp_seq],
        ['ESP SPI', f.esp_spi], ['ESP Seq', f.esp_seq], ['VXLAN VNI', f.vni], ['Payload SHA1-8', f.payload_sha1_8]
      ]);
    }
    push('L7', 'Summary / Application', [
      ['Protocol', ev.proto], ['Kind', ev.kind || '—'], ['Info', ev.info || '']
    ]);
    return out;
  }
  function makeDraggableDetail(modal, bar) {
    if (!bar || bar.dataset.w2Drag === '1') return;
    bar.dataset.w2Drag = '1';
    var drag = null;
    bar.addEventListener('pointerdown', function (e) {
      if (e.target && e.target.closest('button')) return;
      var r = modal.getBoundingClientRect();
      drag = { dx: e.clientX - r.left, dy: e.clientY - r.top };
      try { bar.setPointerCapture(e.pointerId); } catch (_) {}
    });
    bar.addEventListener('pointermove', function (e) {
      if (!drag) return;
      var x = Math.max(8, Math.min(window.innerWidth - modal.offsetWidth - 8, e.clientX - drag.dx));
      var y = Math.max(62, Math.min(window.innerHeight - 100, e.clientY - drag.dy));
      modal.style.left = x + 'px';
      modal.style.right = 'auto';
      modal.style.top = y + 'px';
    });
    bar.addEventListener('pointerup', function () { drag = null; });
    bar.addEventListener('pointercancel', function () { drag = null; });
  }
  function ensureDetailModal() {
    var m = document.getElementById('pnq-pi-detail-modal');
    if (m) return m;
    ensureCss();
    m = document.createElement('div');
    m.id = 'pnq-pi-detail-modal';
    m.className = 'pi-modal pnq-pi-detail-shell';
    m.innerHTML =
      '<div class="pi-bar">' +
        '<span class="pi-title" id="pi-w2-title">Packet</span>' +
        '<span class="pi-sp"></span>' +
        '<button type="button" class="pi-btn" id="pi-w2-prev" title="Previous packet">&lt; Prev</button>' +
        '<button type="button" class="pi-btn" id="pi-w2-next" title="Next packet">Next &gt;</button>' +
        '<button type="button" class="pi-btn" id="pi-w2-close" title="Close">×</button>' +
      '</div>' +
      '<div class="pi-w2-sub" id="pi-w2-sub"></div>' +
      '<div class="pi-w2-tabs" id="pi-w2-tabs">' +
        '<button type="button" class="pi-w2-tab" data-tab="osi">OSI layers</button>' +
        '<button type="button" class="pi-w2-tab" data-tab="inbound">Inbound</button>' +
        '<button type="button" class="pi-w2-tab" data-tab="outbound">Outbound</button>' +
        '<button type="button" class="pi-w2-tab" data-tab="journey">Journey</button>' +
        '<button type="button" class="pi-w2-tab" data-tab="conversation">Conversation</button>' +
      '</div>' +
      '<div class="pi-w2-body" id="pi-w2-body"></div>' +
      '<div class="pi-w2-foot">' +
        '<button type="button" class="pi-enh-btn" id="pi-w2-hprev">&lt;</button>' +
        '<span id="pi-w2-hopcnt" style="font-family:ui-monospace,Consolas,monospace">Hop 1 of 1</span>' +
        '<button type="button" class="pi-enh-btn" id="pi-w2-hnext">&gt;</button>' +
        '<span id="pi-w2-diffbadge" class="pi-w2-badge diff" style="display:none"></span>' +
        '<button type="button" class="pi-enh-btn" id="pi-w2-acl" title="Open Device Tables / Access lists in Topology Overlays">ACL / Tables</button>' +
        '<button type="button" class="pi-enh-btn pi-w2-ws-btn" id="pi-w2-ws">Open in Wireshark</button>' +
      '</div>';
    document.body.appendChild(m);
    if (window.__pnqEnhBus && typeof window.__pnqEnhBus.bindFocusRaise === 'function') {
      window.__pnqEnhBus.bindFocusRaise(m);
    }
    makeDraggableDetail(m, m.querySelector('.pi-bar'));
    m.querySelector('#pi-w2-close').onclick = function () { m.remove(); w2State.open = false; };
    m.querySelector('#pi-w2-tabs').onclick = function (e) {
      var tb = e.target && e.target.closest('.pi-w2-tab');
      if (!tb) return;
      w2State.tab = tb.getAttribute('data-tab');
      renderPacketDetailModal();
    };
    m.querySelector('#pi-w2-hprev').onclick = function () {
      if (w2State.hopIdx > 0) { w2State.hopIdx--; renderPacketDetailModal(); }
    };
    m.querySelector('#pi-w2-hnext').onclick = function () {
      if (w2State.journey && w2State.hopIdx < w2State.journey.hops.length - 1) { w2State.hopIdx++; renderPacketDetailModal(); }
    };
    m.querySelector('#pi-w2-prev').onclick = function () { stepDetailEvent(-1); };
    m.querySelector('#pi-w2-next').onclick = function () { stepDetailEvent(1); };
    m.querySelector('#pi-w2-acl').onclick = function () {
      var ev = w2State.ev || {};
      var jr = w2State.journey || {};
      var nodeName = jr.dropped_at || ev.at_device || ev.last_device || '';
      var f = Object.assign({}, ev.fields || {});
      if (ev.proto && !f.proto) f.proto = String(ev.proto).toLowerCase();
      if (ev.src_ip && !f.src_ip) f.src_ip = ev.src_ip;
      if (ev.dst_ip && !f.dst_ip) f.dst_ip = ev.dst_ip;
      if (typeof window.__pnqOvOpenDeviceTables === 'function') {
        window.__pnqOvOpenDeviceTables({
          nodeName: nodeName,
          tab: 'acl',
          pktFields: f,
          tapDropped: !!jr.dropped_at,
          watchId: w2State.watchId || ''
        });
      }
    };
    m.querySelector('#pi-w2-ws').onclick = function () {
      var seqs = w2State.journey ? w2State.journey.events.map(function (x) { return x.seq; }).join(',') : String(w2State.ev && w2State.ev.seq != null ? w2State.ev.seq : '');
      if (w2State.watchId) {
        var url = '/api/ext/watch-record/pcap?watch_id=' + encodeURIComponent(w2State.watchId) + (seqs ? '&seqs=' + encodeURIComponent(seqs) : '');
        window.open(url, '_blank');
      } else {
        var blob = new Blob([JSON.stringify({ journey: w2State.journey, event: w2State.ev }, null, 2)], { type: 'application/json' });
        var a = document.createElement('a');
        a.href = URL.createObjectURL(blob);
        a.download = 'pnetlab-packet-' + Date.now() + '.json';
        a.click();
        setTimeout(function () { URL.revokeObjectURL(a.href); }, 1000);
      }
    };
    return m;
  }
  function stepDetailEvent(delta) {
    if (!w2State.trace.length || !w2State.ev) return;
    var idx = w2State.trace.findIndex(function (x) { return x.seq === w2State.ev.seq; });
    if (idx < 0) return;
    var next = Math.max(0, Math.min(w2State.trace.length - 1, idx + delta));
    if (next === idx) return;
    openPacketDetailModal(w2State.trace[next], w2State.trace, w2State.watchId);
    if (window.__pnqNwEnhancer && typeof window.__pnqNwEnhancer.seek === 'function') {
      window.__pnqNwEnhancer.seek(next, true);
    }
  }
  function renderLayersHtml(ev, diffSet) {
    var layers = dissectOsiLayersJS(ev);
    return layers.map(function (ly) {
      var rows = ly.fields.map(function (pair) {
        var isDiff = diffSet && diffSet[pair[0]];
        return '<tr class="' + (isDiff ? 'is-diff' : '') + '"><td>' + w2Esc(pair[0]) + '</td><td>' + w2Esc(String(pair[1])) + '</td></tr>';
      }).join('');
      return '<details class="pi-w2-layer" open><summary>' + w2Esc(ly.title) + '</summary><table class="pi-w2-kv">' + rows + '</table></details>';
    }).join('');
  }
  function renderPacketDetailModal() {
    var m = ensureDetailModal();
    var ev = w2State.ev;
    var jr = w2State.journey;
    if (!ev) return;
    var curHop = (jr && jr.hops[w2State.hopIdx]) || null;
    m.querySelector('#pi-w2-title').textContent = (ev.proto || 'Packet') + ' at ' + (curHop ? curHop.to : (ev.at_device || 'node'));
    var t0 = w2State.trace.length ? w2TsNs(w2State.trace[0]) : 0;
    var relS = (w2TsNs(ev) && t0) ? ((w2TsNs(ev) - t0) / 1e9).toFixed(4) + ' s' : '';
    m.querySelector('#pi-w2-sub').textContent = (ev.info || '') + (relS ? ' · ' + relS : '');
    m.querySelectorAll('.pi-w2-tab').forEach(function (tb) { tb.classList.toggle('is-on', tb.getAttribute('data-tab') === w2State.tab); });

    var totalHops = jr ? jr.hops.length : 1;
    m.querySelector('#pi-w2-hopcnt').textContent = 'Hop ' + (w2State.hopIdx + 1) + ' of ' + totalHops;
    m.querySelector('#pi-w2-hprev').disabled = w2State.hopIdx <= 0;
    m.querySelector('#pi-w2-hnext').disabled = w2State.hopIdx >= totalHops - 1;
    var dBadge = m.querySelector('#pi-w2-diffbadge');
    if (curHop && curHop.changed_count > 0) {
      dBadge.style.display = 'inline-block';
      dBadge.textContent = curHop.changed_count + ' field' + (curHop.changed_count === 1 ? '' : 's') + ' changed';
    } else {
      dBadge.style.display = 'none';
    }

    var body = m.querySelector('#pi-w2-body');
    if (w2State.tab === 'osi') {
      body.innerHTML = renderLayersHtml(curHop ? curHop.outbound : ev, null);
    } else if (w2State.tab === 'inbound') {
      var inEv = (curHop && curHop.inbound) || ev;
      var noteIn = (curHop && curHop.inbound)
        ? '<div style="margin-bottom:6px;font-size:10.5px;color:var(--pnq-fg-dim,#94a3b8)">Inbound frame arriving from <strong>' + w2Esc(curHop.inbound.last_device) + '</strong> (' + w2Esc(curHop.inbound.tap) + ')</div>'
        : '<div style="margin-bottom:6px;font-size:10.5px;color:var(--pnq-fg-dim,#94a3b8)">First observed hop (originated at <strong>' + w2Esc(ev.last_device) + '</strong>).</div>';
      body.innerHTML = noteIn + renderLayersHtml(inEv, null);
    } else if (w2State.tab === 'outbound') {
      var diffMap = {};
      var labelToField = {};
      W2_DIFF_FIELDS.forEach(function (pair) { labelToField[pair[0]] = pair[1]; });
      if (curHop && curHop.changes.length) {
        curHop.changes.forEach(function (c) { diffMap[c.label] = true; });
      }
      var diffList = (curHop && curHop.changes.length)
        ? '<div class="pi-w2-diff-banner"><strong>Changed on hop:</strong> ' +
          curHop.changes.map(function (c) { return w2Esc(c.label + ': ' + String(c.before) + ' → ' + String(c.after)); }).join(' · ') + '</div>'
        : '<div style="margin-bottom:6px;font-size:10.5px;color:var(--pnq-fg-dim,#94a3b8)">' + (curHop && curHop.inbound ? 'Zero header fields changed on this hop.' : 'Select Hop 2+ to compare Inbound vs Outbound changes.') + '</div>';
      body.innerHTML = diffList + renderLayersHtml(curHop ? curHop.outbound : ev, diffMap);
    } else if (w2State.tab === 'journey') {
      if (!jr) { body.innerHTML = '<div>Single packet observed.</div>'; return; }
      var html = '';
      if (jr.encrypted) html += '<div class="pi-w2-badge info" style="margin:0 0 8px 0">Encrypted (ESP) — inner headers opaque</div>';
      if (jr.skew_warn) html += '<div class="pi-w2-badge diff" style="margin:0 0 8px 0">Cross-host NTP skew — ordered causally</div>';
      html += jr.hops.map(function (h, idx) {
        var badges = [];
        if (h.vlan) badges.push('<span class="pi-w2-badge info">VLAN ' + w2Esc(String(h.vlan)) + '</span>');
        if (h.changed_count > 0) badges.push('<span class="pi-w2-badge diff">' + h.changed_count + ' changed</span>');
        return '<div class="pi-w2-hop' + (idx === w2State.hopIdx ? ' is-cur' : '') + '" data-hop="' + idx + '">' +
          '<span class="pi-w2-hop-dot"></span>' +
          '<div class="pi-w2-hop-main"><div class="pi-w2-hop-title">' + w2Esc(h.from) + ' to ' + w2Esc(h.to) + badges.join('') + '</div>' +
          '<div class="pi-w2-hop-meta">' + w2Esc(h.tap) + ' (' + w2Esc(h.dir) + ')</div></div>' +
          '<span class="pi-w2-hop-ms">+' + h.delta_ms.toFixed(2) + ' ms</span></div>';
      }).join('');
      if (jr.dropped_at) {
        html += '<div class="pi-w2-hop"><span class="pi-w2-hop-dot" style="background:#ef4444"></span><div class="pi-w2-hop-main"><div class="pi-w2-hop-title">Dropped at ' + w2Esc(jr.dropped_at) + '<span class="pi-w2-badge drop">no egress</span></div></div></div>';
      } else {
        var lastH = jr.hops[jr.hops.length - 1];
        html += '<div class="pi-w2-hop" style="cursor:default;opacity:0.85"><span class="pi-w2-hop-dot" style="background:#22c55e"></span><div class="pi-w2-hop-main"><div class="pi-w2-hop-title">Observed at ' + w2Esc(lastH.to) + '</div></div></div>';
      }
      body.innerHTML = html;
      body.querySelectorAll('.pi-w2-hop[data-hop]').forEach(function (el) {
        el.onclick = function () {
          w2State.hopIdx = parseInt(el.getAttribute('data-hop'), 10) || 0;
          renderPacketDetailModal();
        };
      });
    } else if (w2State.tab === 'conversation') {
      var ck = w2ConvKey(ev);
      var rows = w2State.trace.filter(function (x) { return w2ConvKey(x) === ck; })
        .slice()
        .sort(function (a, b) { return (w2TsNs(a) - w2TsNs(b)) || ((a.seq || 0) - (b.seq || 0)); });
      body.innerHTML = rows.map(function (x) {
        var rel = (w2TsNs(x) && t0) ? ((w2TsNs(x) - t0) / 1e9).toFixed(4) : '';
        return '<div class="pi-w2-conv-row' + (x.seq === ev.seq ? ' is-cur' : '') + '" data-seq="' + x.seq + '">' +
          '<span style="font-family:ui-monospace,Consolas,monospace;color:var(--pnq-fg-dim,#94a3b8);width:52px">' + w2Esc(rel) + '</span>' +
          '<span style="font-weight:600;white-space:nowrap">' + w2Esc(x.last_device + ' → ' + x.at_device) + '</span>' +
          '<span style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap;flex:1 1 auto">' + w2Esc(x.info || '') + '</span></div>';
      }).join('') || '<div>No related conversation packets.</div>';
      body.querySelectorAll('.pi-w2-conv-row[data-seq]').forEach(function (el) {
        el.onclick = function () {
          var sq = parseInt(el.getAttribute('data-seq'), 10);
          var hit = w2State.trace.find(function (x) { return x.seq === sq; });
          if (hit) openPacketDetailModal(hit, w2State.trace, w2State.watchId);
        };
      });
    }
  }
  function openPacketDetailModal(ev, traceEvents, watchId) {
    if (!ev) return;
    w2State.open = true;
    w2State.ev = ev;
    w2State.trace = Array.isArray(traceEvents) && traceEvents.length ? traceEvents : [ev];
    if (watchId != null) w2State.watchId = String(watchId);
    w2State.journeys = stitchJourneysJS(w2State.trace, 0);
    var found = null, hIdx = 0;
    for (var i = 0; i < w2State.journeys.length; i++) {
      var jr = w2State.journeys[i];
      for (var k = 0; k < jr.events.length; k++) {
        if (jr.events[k].seq === ev.seq) { found = jr; hIdx = k; break; }
      }
      if (found) break;
    }
    w2State.journey = found || { id: 0, proto: ev.proto, events: [ev], hops: [{ hop: 1, seq: ev.seq, from: ev.last_device, to: ev.at_device, tap: ev.tap, dir: ev.dir, delta_ms: 0, total_ms: 0, changes: [], changed_count: 0, inbound: null, outbound: ev }] };
    w2State.hopIdx = hIdx;
    renderPacketDetailModal();
  }
  window.__pnqPiOpenEvent = openPacketDetailModal;
  document.addEventListener('keydown', function (ev) {
    if (ev.key !== 'Escape' || ev.defaultPrevented) return;
    var dm = document.getElementById('pnq-pi-detail-modal');
    if (dm) { dm.remove(); w2State.open = false; ev.preventDefault(); }
  });
})();
