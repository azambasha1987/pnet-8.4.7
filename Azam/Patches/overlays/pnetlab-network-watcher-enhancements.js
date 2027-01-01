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
  // Wave 1 Record / Events / Playback state (zero polling/timers while idle)
  var PROTO_COLORS = {
    ARP: '#b45309', ICMP: '#15803d', ICMPV6: '#15803d', OSPF: '#ea580c',
    BGP: '#2563eb', EIGRP: '#0284c7', 'IS-IS': '#0369a1', STP: '#7c3aed',
    RSTP: '#7c3aed', MSTP: '#7c3aed', 'PVST+': '#7c3aed', 'RAPID PVST+': '#7c3aed',
    TCP: '#1d4ed8', UDP: '#0f766e', DNS: '#0891b2', DHCP: '#4d7c0f',
    DHCPV6: '#4d7c0f', HTTP: '#4f46e5', HTTPS: '#4338ca', RTP: '#be185d',
    CDP: '#dc2626', LLDP: '#0d9488', VRRP: '#d97706', HSRP: '#d97706',
    BFD: '#c2410c', GRE: '#6d28d9', ESP: '#475569', MPLS: '#9333ea', VXLAN: '#0e7490'
  };
  var recState = {
    active: false,
    starting: false,
    watchId: '',
    recId: '',
    startedAt: 0,
    maxEvents: 5000,
    maxSec: 60,
    dropped: 0,
    truncated: false,
    clockOffsetMs: null,
    clockRmsMs: null,
    pollTimer: 0,
    events: [],
    filtered: [],
    cursor: -1,
    playing: false,
    playTimer: 0,
    slideRaf: 0,
    speed: 0.5,
    eventsOpen: false,
    disabledProtos: new Set(),
    aclOnly: false,
    evQuery: '',
    msg: ''
  };

  function escHtml(s) {
    return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) {
      return c === '&' ? '&amp;' : c === '<' ? '&lt;' : c === '>' ? '&gt;' : c === '"' ? '&quot;' : '&#39;';
    });
  }
  function protoColor(p) {
    var k = String(p || '').toUpperCase();
    return PROTO_COLORS[k] || '#475569';
  }
  function isAclInteresting(ev) {
    if (!ev) return false;
    if (ev.acl_match || ev.dropped_at || ev.denied) return true;
    var k = String(ev.kind || '').toLowerCase();
    var p = String(ev.proto || '').toUpperCase();
    return (k === 'unreachable' || k === 'rst' || k === 'time exceeded' || k === 'denied' || (p === 'ESP'));
  }
  function enrichEventDevices(ev) {
    if (!ev) return ev;
    if (ev.last_device && ev.at_device && !/^vunl\d+/.test(ev.last_device) && ev.at_device !== 'Net') return ev;
    var lk = null;
    for (var i = 0; i < latestLinks.length; i++) {
      if (latestLinks[i] && latestLinks[i].tap === ev.tap) { lk = latestLinks[i]; break; }
    }
    if (lk) {
      var sn = (lk.src && lk.src.name) || ev.tap;
      var dn = (lk.dst && lk.dst.name) || ev.at_device || 'Net';
      if (ev.dir === 'out') { ev.last_device = sn; ev.at_device = dn; }
      else { ev.last_device = dn; ev.at_device = sn; }
      if (ev.network_id == null && lk.network_id != null) ev.network_id = lk.network_id;
    }
    return ev;
  }
  function eventTimeSec(ev, t0Ns) {
    if (ev.ts_ns && t0Ns) return (ev.ts_ns - t0Ns) / 1e9;
    if (typeof ev.rel_s === 'number') return ev.rel_s;
    return 0;
  }
  function computeFilteredEvents() {
    var q = recState.evQuery.trim().toLowerCase();
    var out = [];
    for (var i = 0; i < recState.events.length; i++) {
      var ev = recState.events[i];
      var pKey = String(ev.proto || 'Ethernet').toUpperCase();
      if (recState.disabledProtos.has(pKey)) continue;
      if (recState.aclOnly && !isAclInteresting(ev)) continue;
      if (q) {
        var hay = (ev.last_device + ' ' + ev.at_device + ' ' + ev.proto + ' ' + ev.info + ' ' + (ev.src_ip || '') + ' ' + (ev.dst_ip || '')).toLowerCase();
        if (hay.indexOf(q) < 0) continue;
      }
      out.push(ev);
    }
    recState.filtered = out;
    if (out.length === 0) recState.cursor = -1;
    else if (recState.cursor >= out.length) recState.cursor = out.length - 1;
    else if (recState.cursor < 0) recState.cursor = 0;
    return out;
  }
  function ensureEnvLayer() {
    var el = document.getElementById('pnq-nw-env-layer');
    if (!el) {
      el = document.createElement('div');
      el.id = 'pnq-nw-env-layer';
      el.className = 'pnq-nw-env-layer';
      document.body.appendChild(el);
    }
    return el;
  }
  function clearEnvelope() {
    if (recState.slideRaf) { cancelAnimationFrame(recState.slideRaf); recState.slideRaf = 0; }
    var el = document.getElementById('pnq-nw-env-layer');
    if (el) el.remove();
  }
  function findNodeCenter(name) {
    if (!name) return null;
    var nodes = document.querySelectorAll('.svelte-flow__node');
    var target = String(name).trim().toLowerCase();
    for (var i = 0; i < nodes.length; i++) {
      var txt = (nodes[i].textContent || '').trim().toLowerCase();
      if (txt === target || txt.indexOf(target) >= 0) {
        var r = nodes[i].getBoundingClientRect();
        if (r.width > 0 && r.height > 0) return { x: r.left + r.width / 2, y: r.top + r.height / 2 };
      }
    }
    return null;
  }
  function findEdgeForEvent(ev) {
    if (!ev) return null;
    var st = (window.PNQStore && window.PNQStore.state && window.PNQStore.state.links) || {};
    var nodeMap = (window.PNQStore && window.PNQStore.state && window.PNQStore.state.nodes) || {};
    var edges = document.querySelectorAll('.svelte-flow__edge[data-id]');
    var aLow = String(ev.last_device || '').toLowerCase();
    var bLow = String(ev.at_device || '').toLowerCase();
    for (var i = 0; i < edges.length; i++) {
      var id = edges[i].getAttribute('data-id');
      var rec = st[id];
      if (!rec) continue;
      if (ev.network_id != null && String(rec.netId) === String(ev.network_id)) return edges[i];
      var sn = String((nodeMap[rec.source] && nodeMap[rec.source].name) || '').toLowerCase();
      var tn = String((nodeMap[rec.target] && nodeMap[rec.target].name) || '').toLowerCase();
      if ((sn && tn) && ((sn === aLow && tn === bLow) || (sn === bLow && tn === aLow))) return edges[i];
    }
    for (var j = 0; j < latestLinks.length; j++) {
      if (latestLinks[j] && latestLinks[j].tap === ev.tap) return findEdgeElement(latestLinks[j]);
    }
    return null;
  }
  function showEnvelopeForEvent(ev, animateSlide) {
    if (recState.slideRaf) { cancelAnimationFrame(recState.slideRaf); recState.slideRaf = 0; }
    if (!ev) { clearEnvelope(); return; }
    var edgeEl = findEdgeForEvent(ev);
    var path = edgeEl && edgeEl.querySelector('path.svelte-flow__edge-path');
    var p0 = null, p1 = null, svg = null, len = 0, reverse = false;
    if (path && typeof path.getTotalLength === 'function') {
      len = path.getTotalLength();
      svg = edgeEl.ownerSVGElement || edgeEl.closest('svg');
      if (len > 2 && svg && svg.createSVGPoint) {
        var ctm = path.getScreenCTM();
        if (ctm) {
          var spt = path.getPointAtLength(0);
          var ept = path.getPointAtLength(len);
          var pt = svg.createSVGPoint();
          pt.x = spt.x; pt.y = spt.y; var sp = pt.matrixTransform(ctm);
          pt.x = ept.x; pt.y = ept.y; var ep = pt.matrixTransform(ctm);
          var cFrom = findNodeCenter(ev.last_device);
          if (cFrom) {
            var dStart = Math.hypot(sp.x - cFrom.x, sp.y - cFrom.y);
            var dEnd = Math.hypot(ep.x - cFrom.x, ep.y - cFrom.y);
            if (dEnd + 4 < dStart) reverse = true;
          }
          p0 = reverse ? ep : sp;
          p1 = reverse ? sp : ep;
        }
      }
    }
    if (!p0 || !p1) {
      p0 = findNodeCenter(ev.last_device);
      p1 = findNodeCenter(ev.at_device);
    }
    if (!p0 || !p1) { clearEnvelope(); return; }
    var layer = ensureEnvLayer();
    layer.innerHTML = '';
    var env = document.createElement('div');
    env.className = 'pnq-nw-env';
    env.style.background = protoColor(ev.proto);
    env.setAttribute('data-proto', String(ev.proto || ''));
    env.innerHTML = '<span class="pnq-nw-env-icon">&#9993; ' + escHtml(String(ev.proto || 'PKT')) + '</span>';
    layer.appendChild(env);

    var placeAt = function (t) {
      var frac = Math.max(0.08, Math.min(0.92, t));
      var sx = 0, sy = 0;
      if (path && len > 2 && svg && svg.createSVGPoint) {
        var ctm2 = path.getScreenCTM();
        if (ctm2) {
          var pp = path.getPointAtLength((reverse ? (1 - frac) : frac) * len);
          var sp2 = svg.createSVGPoint();
          sp2.x = pp.x; sp2.y = pp.y;
          var sc = sp2.matrixTransform(ctm2);
          sx = sc.x; sy = sc.y;
        }
      } else {
        sx = p0.x + (p1.x - p0.x) * frac;
        sy = p0.y + (p1.y - p0.y) * frac;
      }
      env.style.left = sx.toFixed(1) + 'px';
      env.style.top = sy.toFixed(1) + 'px';
      // Hide envelope while behind the open Network Watcher panel so it never floats over panel controls
      var nwP = document.querySelector('.pnq-nw-panel');
      if (nwP && nwP.offsetParent !== null) {
        var pr = nwP.getBoundingClientRect();
        var inside = sx >= pr.left - 28 && sx <= pr.right + 28 && sy >= pr.top - 16 && sy <= pr.bottom + 16;
        env.style.visibility = inside ? 'hidden' : 'visible';
      } else {
        env.style.visibility = 'visible';
      }
    };

    if (!animateSlide || document.hidden) {
      placeAt(0.5);
      return;
    }
    var durMs = Math.max(220, Math.round(520 / Math.max(0.25, recState.speed)));
    var tStart = performance.now();
    var tick = function (now) {
      var t = Math.min(1, (now - tStart) / durMs);
      placeAt(t);
      if (t < 1 && !document.hidden) recState.slideRaf = requestAnimationFrame(tick);
      else recState.slideRaf = 0;
    };
    recState.slideRaf = requestAnimationFrame(tick);
  }
  function drawScrubber(panel) {
    var cvs = panel.querySelector('.pnq-nw-scrub-cvs');
    if (!cvs) return;
    var rect = cvs.parentElement.getBoundingClientRect();
    var w = Math.max(120, Math.round(rect.width || 360));
    var h = 18;
    var dpr = Math.min(2, window.devicePixelRatio || 1);
    if (cvs.width !== w * dpr || cvs.height !== h * dpr) {
      cvs.width = w * dpr;
      cvs.height = h * dpr;
    }
    var ctx = cvs.getContext('2d');
    if (!ctx) return;
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, w, h);
    var arr = recState.filtered;
    if (!arr.length) return;
    var t0 = arr[0].ts_ns || 0;
    var tN = arr[arr.length - 1].ts_ns || 0;
    var span = (tN > t0) ? (tN - t0) : 0;
    for (var i = 0; i < arr.length; i++) {
      var frac = span > 0 ? ((arr[i].ts_ns - t0) / span) : (arr.length > 1 ? i / (arr.length - 1) : 0.5);
      var x = Math.round(2 + frac * (w - 4));
      ctx.fillStyle = protoColor(arr[i].proto);
      ctx.fillRect(x, 3, 2, h - 6);
    }
    if (recState.cursor >= 0 && recState.cursor < arr.length) {
      var cf = arr.length > 1 ? (recState.cursor / (arr.length - 1)) : 0.5;
      var cx = Math.round(2 + cf * (w - 4));
      ctx.fillStyle = '#38bdf8';
      ctx.fillRect(cx - 1, 0, 3, h);
    }
  }
  function renderRecordUI(panel) {
    if (!panel) return;
    var box = panel.querySelector('.pnq-nw-rec-box');
    if (!box) return;
    computeFilteredEvents();
    var recBtn = box.querySelector('#pnq-nw-rec-btn');
    var playBtn = box.querySelector('#pnq-nw-play-btn');
    var firstBtn = box.querySelector('#pnq-nw-first-btn');
    var prevBtn = box.querySelector('#pnq-nw-prev-btn');
    var nextBtn = box.querySelector('#pnq-nw-next-btn');
    var evToggle = box.querySelector('#pnq-nw-ev-toggle');
    var saveBtn = box.querySelector('#pnq-nw-save-trace');
    var cntEl = box.querySelector('#pnq-nw-ev-cnt');
    var statEl = box.querySelector('#pnq-nw-rec-stat');
    var msgEl = box.querySelector('#pnq-nw-rec-msg');
    var evBox = box.querySelector('.pnq-nw-ev-box');

    if (recBtn) {
      recBtn.classList.toggle('is-rec', recState.active);
      recBtn.disabled = recState.starting;
      var label = recState.starting ? 'Starting...' : (recState.active ? 'Stop' : 'Record');
      recBtn.innerHTML = '<span class="pnq-nw-rec-dot"></span><span>' + label + '</span>';
    }
    if (statEl) {
      if (recState.active) {
        var elapsed = Math.max(0, Math.round((Date.now() - recState.startedAt) / 1000));
        statEl.textContent = 'REC ' + elapsed + 's/' + recState.maxSec + 's · ' + recState.events.length;
      } else {
        statEl.textContent = recState.events.length ? (recState.events.length + ' ev' + (recState.truncated ? ' (cap)' : '')) : 'Idle';
      }
    }
    if (msgEl) { msgEl.textContent = recState.msg || ''; msgEl.style.display = recState.msg ? 'block' : 'none'; }
    var hasEv = recState.filtered.length > 0;
    [firstBtn, prevBtn, playBtn, nextBtn].forEach(function (b) { if (b) b.disabled = !hasEv; });
    if (saveBtn) saveBtn.disabled = recState.events.length === 0;
    var inspBtn2 = box.querySelector('#pnq-nw-ev-inspect');
    if (inspBtn2) inspBtn2.disabled = !(recState.cursor >= 0 && recState.filtered[recState.cursor]);
    if (playBtn) {
      playBtn.classList.toggle('is-play', recState.playing);
      playBtn.textContent = recState.playing ? 'Pause' : 'Play';
    }
    if (evToggle) {
      evToggle.classList.toggle('is-on', recState.eventsOpen);
      evToggle.textContent = 'Events' + (recState.events.length ? ' (' + recState.events.length + ')' : '');
    }
    panel.classList.toggle('pnq-nw-events-open', recState.eventsOpen);
    if (evBox) evBox.classList.toggle('is-open', recState.eventsOpen);
    if (cntEl) cntEl.textContent = (hasEv ? (recState.cursor + 1) : 0) + ' of ' + recState.filtered.length;
    drawScrubber(panel);

    if (!recState.eventsOpen) return;
    var metaEl = box.querySelector('.pnq-nw-ev-meta');
    if (metaEl) {
      var parts = ['<strong>' + recState.filtered.length + ' of ' + recState.events.length + ' events</strong>'];
      if (recState.dropped > 0) parts.push('<span class="pnq-nw-pill warn">dropped ' + recState.dropped + '</span>');
      if (recState.truncated) parts.push('<span class="pnq-nw-pill warn">capped</span>');
      if (recState.clockOffsetMs != null && Math.abs(recState.clockOffsetMs) > 0.05) {
        var multiHost = false;
        var hostSeen = {};
        for (var hi = 0; hi < recState.events.length; hi++) {
          var hnm = recState.events[hi].host || 'master';
          hostSeen[hnm] = true;
        }
        multiHost = Object.keys(hostSeen).length > 1;
        if (multiHost && Math.abs(recState.clockOffsetMs) > 1.0) {
          parts.push('<span class="pnq-nw-pill warn" title="Cross-host NTP skew">~skew ' + recState.clockOffsetMs.toFixed(1) + 'ms</span>');
        } else {
          parts.push('<span class="pnq-nw-pill info" title="Kernel SO_TIMESTAMPNS (single host; NTP offset vs UTC)">NTP ' + (recState.clockOffsetMs >= 0 ? '+' : '') + recState.clockOffsetMs.toFixed(1) + 'ms</span>');
        }
      }
      metaEl.innerHTML = parts.join(' ');
    }
    var chipsEl = box.querySelector('.pnq-nw-ev-chips');
    if (chipsEl) {
      var protosSet = {};
      for (var i = 0; i < recState.events.length; i++) {
        protosSet[String(recState.events[i].proto || 'Ethernet').toUpperCase()] = true;
      }
      var protos = Object.keys(protosSet).sort();
      chipsEl.innerHTML = '';
      var mkChip = function (lbl, cls, on, dotColor, onClick) {
        var b = document.createElement('button');
        b.type = 'button';
        b.className = 'pnq-nw-chip' + (cls ? ' ' + cls : '') + (on ? ' is-on' : '');
        b.innerHTML = (dotColor ? '<span class="pnq-nw-chip-dot" style="background:' + dotColor + '"></span>' : '') + escHtml(lbl);
        b.onclick = onClick;
        chipsEl.appendChild(b);
      };
      mkChip('Show all', '', false, null, function () { recState.disabledProtos.clear(); recState.aclOnly = false; renderRecordUI(panel); });
      mkChip('Show none', '', false, null, function () { protos.forEach(function (pk) { recState.disabledProtos.add(pk); }); renderRecordUI(panel); });
      protos.forEach(function (pk) {
        var on = !recState.disabledProtos.has(pk);
        mkChip(pk, '', on, protoColor(pk), function () {
          if (recState.disabledProtos.has(pk)) recState.disabledProtos.delete(pk);
          else recState.disabledProtos.add(pk);
          renderRecordUI(panel);
        });
      });
      mkChip('ACL filter', 'is-acl', recState.aclOnly, null, function () { recState.aclOnly = !recState.aclOnly; renderRecordUI(panel); });
    }
    var tbody = box.querySelector('#pnq-nw-ev-tbody');
    var emptyEl = box.querySelector('#pnq-nw-ev-empty');
    if (!tbody || !emptyEl) return;
    tbody.innerHTML = '';
    if (!recState.filtered.length) {
      emptyEl.style.display = 'block';
      emptyEl.textContent = recState.events.length ? 'No events match active filters.' : 'Click Record (or Load JSON) to capture live packets across watched links.';
      return;
    }
    emptyEl.style.display = 'none';
    var t0Ns = recState.events[0] && recState.events[0].ts_ns ? recState.events[0].ts_ns : 0;
    var winMax = 400;
    var startIdx = 0;
    if (recState.filtered.length > winMax) {
      startIdx = Math.max(0, Math.min(recState.filtered.length - winMax, recState.cursor - 150));
    }
    var endIdx = Math.min(recState.filtered.length, startIdx + winMax);
    for (var j = startIdx; j < endIdx; j++) {
      (function (idx, ev) {
        var tr = document.createElement('tr');
        if (idx === recState.cursor) tr.className = 'is-cur';
        if (isAclInteresting(ev)) tr.classList.add('is-acl');
        var tStr = eventTimeSec(ev, t0Ns).toFixed(4);
        tr.innerHTML =
          '<td style="font-family:ui-monospace,Consolas,monospace">' + escHtml(tStr) + '</td>' +
          '<td title="' + escHtml(ev.last_device || '') + '">' + escHtml(ev.last_device || '') + '</td>' +
          '<td title="' + escHtml(ev.at_device || '') + '">' + escHtml(ev.at_device || '') + '</td>' +
          '<td><span class="pnq-nw-chip-dot" style="background:' + protoColor(ev.proto) + ';margin-right:4px"></span>' + escHtml(ev.proto || '') + '</td>' +
          '<td title="' + escHtml(ev.info || '') + ' (double-click to inspect)">' + escHtml(ev.info || '') + '</td>';
        tr.onclick = function () { seekEvent(panel, idx, true); };
        tr.ondblclick = function () {
          if (typeof window.__pnqPiOpenEvent === 'function') {
            window.__pnqPiOpenEvent(ev, recState.events, recState.watchId);
          } else {
            recState.msg = 'Protocol Inspector detail drawer not loaded.';
            renderRecordUI(panel);
          }
        };
        tbody.appendChild(tr);
      })(j, recState.filtered[j]);
    }
  }
  function stopPlayback(panel) {
    recState.playing = false;
    if (recState.playTimer) { clearTimeout(recState.playTimer); recState.playTimer = 0; }
    if (recState.slideRaf) { cancelAnimationFrame(recState.slideRaf); recState.slideRaf = 0; }
    if (panel) renderRecordUI(panel);
  }
  function seekEvent(panel, idx, animate) {
    if (!recState.filtered.length) return;
    recState.cursor = Math.max(0, Math.min(recState.filtered.length - 1, idx));
    renderRecordUI(panel);
    showEnvelopeForEvent(recState.filtered[recState.cursor], Boolean(animate));
    var curRow = panel && panel.querySelector('#pnq-nw-ev-tbody tr.is-cur');
    var scrollBox = panel && panel.querySelector('.pnq-nw-ev-scroll');
    if (curRow && scrollBox) {
      var rTop = curRow.offsetTop;
      var rBot = rTop + curRow.offsetHeight;
      if (rTop < scrollBox.scrollTop) scrollBox.scrollTop = rTop;
      else if (rBot > scrollBox.scrollTop + scrollBox.clientHeight) scrollBox.scrollTop = rBot - scrollBox.clientHeight;
    }
  }
  function stepEvent(panel, delta) {
    stopPlayback(panel);
    if (!recState.filtered.length) return;
    seekEvent(panel, recState.cursor + delta, true);
  }
  function scheduleNextPlay(panel) {
    if (!recState.playing || !panel || !panel.isConnected) { stopPlayback(panel); return; }
    var delay = Math.max(240, Math.round(700 / Math.max(0.25, recState.speed)));
    recState.playTimer = setTimeout(function () {
      if (!recState.playing || !panel.isConnected) return;
      if (document.hidden) { scheduleNextPlay(panel); return; }
      if (recState.cursor + 1 >= recState.filtered.length) {
        stopPlayback(panel);
        return;
      }
      seekEvent(panel, recState.cursor + 1, true);
      scheduleNextPlay(panel);
    }, delay);
  }
  function togglePlayback(panel) {
    if (recState.playing) { stopPlayback(panel); return; }
    computeFilteredEvents();
    if (!recState.filtered.length) return;
    if (recState.cursor >= recState.filtered.length - 1) recState.cursor = 0;
    recState.playing = true;
    renderRecordUI(panel);
    showEnvelopeForEvent(recState.filtered[recState.cursor], true);
    scheduleNextPlay(panel);
  }
  function stopRecordPolling() {
    if (recState.pollTimer) { clearInterval(recState.pollTimer); recState.pollTimer = 0; }
  }
  function pollRecordEvents(panel) {
    if (document.hidden || !recState.watchId) return;
    var url = '/api/ext/watch-record/events?watch_id=' + encodeURIComponent(recState.watchId);
    fetch(url, { credentials: 'same-origin' })
      .then(function (r) { return r.ok ? r.json() : null; })
      .then(function (j) {
        if (!j || !j.data) return;
        var d = j.data;
        recState.dropped = Number(d.dropped || 0);
        recState.truncated = Boolean(d.truncated);
        recState.clockOffsetMs = d.clock_offset_ms != null ? Number(d.clock_offset_ms) : null;
        recState.clockRmsMs = d.clock_rms_ms != null ? Number(d.clock_rms_ms) : null;
        if (Array.isArray(d.events)) {
          recState.events = d.events.map(enrichEventDevices);
        }
        if (d.active === false && recState.active) {
          recState.active = false;
          stopRecordPolling();
          recState.msg = recState.truncated ? 'Recording hit safety cap and stopped.' : 'Recording complete.';
          if (recState.events.length && recState.cursor < 0) recState.cursor = 0;
        }
        renderRecordUI(panel);
      })
      .catch(function () {});
  }
  function startRecordWithWatchId(panel, wid) {
    recState.starting = true;
    recState.msg = '';
    recState.watchId = wid;
    renderRecordUI(panel);
    return fetch('/api/ext/watch-record/start', {
      method: 'POST',
      credentials: 'same-origin',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ watch_id: wid, max_events: 5000, max_sec: 60 })
    })
      .then(function (r) { return r.json().then(function (j) { return { ok: r.ok, j: j }; }); })
      .then(function (res) {
        recState.starting = false;
        if (!res.ok) {
          recState.msg = (res.j && res.j.message) || 'Could not start recording.';
          renderRecordUI(panel);
          return false;
        }
        stopPlayback(panel);
        var d = (res.j && res.j.data) || {};
        recState.active = true;
        recState.watchId = d.watch_id || wid || '';
        recState.recId = d.rec_id || '';
        recState.startedAt = Date.now();
        recState.maxEvents = Number(d.max_events || 5000);
        recState.maxSec = Number(d.max_sec || 60);
        recState.clockOffsetMs = d.clock_offset_ms != null ? Number(d.clock_offset_ms) : null;
        recState.events = [];
        recState.filtered = [];
        recState.cursor = -1;
        recState.dropped = 0;
        recState.truncated = false;
        recState.eventsOpen = true;
        clearEnvelope();
        stopRecordPolling();
        recState.pollTimer = setInterval(function () { pollRecordEvents(panel); }, 650);
        renderRecordUI(panel);
        return true;
      })
      .catch(function (e) {
        recState.starting = false;
        recState.msg = 'Record error: ' + (e && e.message ? e.message : e);
        renderRecordUI(panel);
        return false;
      });
  }
  function startRecording(panel) {
    if (recState.active || recState.starting) return Promise.resolve(false);
    var wid = (latestSnap && latestSnap.watch_id) || '';
    var goBtn = panel.querySelector('.pnq-nw-go');
    if (wid || (goBtn && goBtn.classList.contains('pnq-nw-go--run'))) {
      return startRecordWithWatchId(panel, wid);
    }
    if (goBtn && !goBtn.disabled) {
      recState.starting = true;
      recState.msg = 'Starting Network Watcher...';
      renderRecordUI(panel);
      goBtn.click();
      return new Promise(function (resolve) {
        var tries = 0;
        var waitWatch = function () {
          var w = (latestSnap && latestSnap.watch_id) || '';
          if (w || (++tries >= 6 && goBtn.classList.contains('pnq-nw-go--run'))) {
            startRecordWithWatchId(panel, w).then(resolve);
            return;
          }
          if (tries >= 20) {
            recState.starting = false;
            recState.msg = 'Click Start in Network Watcher first.';
            renderRecordUI(panel);
            resolve(false);
            return;
          }
          setTimeout(waitWatch, 220);
        };
        setTimeout(waitWatch, 250);
      });
    }
    recState.msg = 'Click Start in Network Watcher first.';
    renderRecordUI(panel);
    return Promise.resolve(false);
  }
  function stopRecording(panel) {
    stopRecordPolling();
    if (!recState.active || !recState.watchId) {
      recState.active = false;
      renderRecordUI(panel);
      return Promise.resolve(null);
    }
    var wid = recState.watchId;
    recState.active = false;
    recState.msg = 'Finalizing trace...';
    renderRecordUI(panel);
    return fetch('/api/ext/watch-record/stop', {
      method: 'POST',
      credentials: 'same-origin',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ watch_id: wid })
    })
      .then(function () { return fetch('/api/ext/watch-record/events?watch_id=' + encodeURIComponent(wid), { credentials: 'same-origin' }); })
      .then(function (r) { return r.ok ? r.json() : null; })
      .then(function (j) {
        if (j && j.data && Array.isArray(j.data.events)) {
          recState.events = j.data.events.map(enrichEventDevices);
          recState.dropped = Number(j.data.dropped || 0);
          recState.truncated = Boolean(j.data.truncated);
          recState.clockOffsetMs = j.data.clock_offset_ms != null ? Number(j.data.clock_offset_ms) : null;
        }
        recState.msg = recState.events.length ? ('Recorded ' + recState.events.length + ' events.') : 'No packets captured during window.';
        recState.cursor = recState.events.length ? 0 : -1;
        renderRecordUI(panel);
        if (recState.filtered.length) showEnvelopeForEvent(recState.filtered[0], false);
        return recState.events;
      })
      .catch(function () {
        recState.msg = 'Recording stopped.';
        renderRecordUI(panel);
        return null;
      });
  }
  function saveTrace() {
    if (!recState.events.length) return;
    var payload = {
      format: 'pnetlab-trace-v1',
      watch_id: recState.watchId,
      saved_at: new Date().toISOString(),
      clock_offset_ms: recState.clockOffsetMs,
      dropped: recState.dropped,
      truncated: recState.truncated,
      events: recState.events
    };
    var blob = new Blob([JSON.stringify(payload, null, 2)], { type: 'application/json' });
    var a = document.createElement('a');
    a.href = URL.createObjectURL(blob);
    a.download = 'pnetlab-trace-' + (recState.watchId || 'saved') + '-' + Date.now() + '.json';
    document.body.appendChild(a);
    a.click();
    setTimeout(function () { URL.revokeObjectURL(a.href); a.remove(); }, 1500);
  }
  function loadTraceObj(panel, obj) {
    var evs = Array.isArray(obj) ? obj : (obj && Array.isArray(obj.events) ? obj.events : null);
    if (!evs) { recState.msg = 'Invalid trace JSON.'; if (panel) renderRecordUI(panel); return false; }
    stopPlayback(panel);
    stopRecordPolling();
    recState.active = false;
    recState.events = evs.slice(0, 5000).map(enrichEventDevices);
    recState.dropped = Number((obj && obj.dropped) || 0);
    recState.truncated = Boolean(obj && obj.truncated);
    recState.clockOffsetMs = obj && obj.clock_offset_ms != null ? Number(obj.clock_offset_ms) : null;
    recState.disabledProtos.clear();
    recState.aclOnly = false;
    recState.evQuery = '';
    recState.cursor = recState.events.length ? 0 : -1;
    recState.eventsOpen = true;
    recState.msg = 'Loaded ' + recState.events.length + ' events.';
    if (panel) {
      var qIn = panel.querySelector('#pnq-nw-ev-q');
      if (qIn) qIn.value = '';
      renderRecordUI(panel);
      if (recState.filtered.length) showEnvelopeForEvent(recState.filtered[0], false);
    }
    return true;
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
      'body.leftmenu .pnq-nw-panel:not([data-pnq-dragged="1"]):not(.pnq-nw-docked) { left: 190px !important; }',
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
      /* Wave 1: Record / Playback / Events View / Canvas Protocol Envelopes (zero blur, zero idle anim) */
      '.pnq-nw-panel, .pnq-nw-panel * { box-sizing: border-box !important; }',
      '.pnq-nw-panel.svelte-lbi1xc, .pnq-nw-panel { max-height: calc(100vh - 150px) !important; overflow-y: auto !important; overflow-x: hidden !important; }',
      '.pnq-nw-panel .pnq-nw-head { position: sticky !important; top: 0 !important; z-index: 6 !important; background: var(--pnq-head-bg, var(--pnq-panel-bg, #15151a)) !important; }',
      '.pnq-nw-panel.pnq-nw-events-open, .pnq-nw-panel.svelte-lbi1xc.pnq-nw-events-open { width: 680px !important; max-width: calc(100vw - 88px) !important; }',
      '.pnq-nw-panel.pnq-nw-events-open .pnq-nw-bundles, .pnq-nw-panel.pnq-nw-events-open .pnq-nw-prof-bar, .pnq-nw-panel.pnq-nw-events-open .pnq-nw-body { display: none !important; }',
      '.pnq-nw-panel.pnq-nw-events-open .pnq-nw-flows { display: none !important; }',
      '.pnq-nw-panel.pnq-nw-events-open .pnq-nw-ev-scroll { max-height: 240px !important; }',
      /* Fix pre-existing + filter / Speed / Start overlap & VLAN/proto clipping (scoped away from our .pnq-nw-rec-speed slider!) */
      '.pnq-nw-panel .pnq-nw-foot { display: flex !important; align-items: center !important; gap: 6px !important; flex-wrap: nowrap !important; min-width: 0 !important; overflow: visible !important; }',
      '.pnq-nw-panel .pnq-nw-foot > .pnq-nw-add { flex: 0 0 auto !important; white-space: nowrap !important; }',
      '.pnq-nw-panel label.pnq-nw-speed { display: inline-flex !important; align-items: center !important; gap: 5px !important; width: auto !important; max-width: none !important; margin-left: auto !important; flex: 0 0 auto !important; white-space: nowrap !important; }',
      '.pnq-nw-panel label.pnq-nw-speed select { width: auto !important; min-width: 78px !important; max-width: 110px !important; flex: 0 0 auto !important; height: 24px !important; padding: 1px 6px !important; font-size: 11px !important; }',
      '.pnq-nw-panel .pnq-nw-foot > .pnq-nw-go { flex: 0 0 auto !important; margin-left: 0 !important; white-space: nowrap !important; padding: 3px 12px !important; }',
      '.pnq-nw-panel .pnq-nw-vlan { flex: 0 0 104px !important; min-width: 98px !important; }',
      '.pnq-nw-panel .pnq-nw-ipproto { flex: 0 1 102px !important; min-width: 84px !important; }',
      '.pnq-nw-panel .pnq-nw-port { flex: 0 1 60px !important; min-width: 48px !important; }',
      /* Unified slider thumb across Chrome & Firefox (distinct class from stock label.pnq-nw-speed!) */
      '.pnq-nw-rec-speed { width: 64px !important; height: 14px !important; padding: 0 !important; background: transparent !important; border: none !important; accent-color: var(--pnq-primary-btn-bg, #38bdf8); cursor: pointer; -webkit-appearance: none; appearance: none; }',
      '.pnq-nw-rec-speed::-webkit-slider-runnable-track { height: 4px; border-radius: 999px; background: rgba(148,163,184,0.38); }',
      '.pnq-nw-rec-speed::-webkit-slider-thumb { -webkit-appearance: none; appearance: none; width: 12px; height: 12px; margin-top: -4px; border-radius: 50%; background: var(--pnq-primary-btn-bg, #38bdf8); border: 1.5px solid #ffffff; }',
      '.pnq-nw-rec-speed::-moz-range-track { height: 4px; border-radius: 999px; background: rgba(148,163,184,0.38); }',
      '.pnq-nw-rec-speed::-moz-range-thumb { width: 12px; height: 12px; border-radius: 50%; background: var(--pnq-primary-btn-bg, #38bdf8); border: 1.5px solid #ffffff; }',
      '.pnq-nw-rec-box { margin: 4px 10px 6px; padding: 6px 8px; border: 1px solid var(--pnq-panel-border, #444c56); border-radius: 7px; background: var(--pnq-input-bg, rgba(13,17,23,0.55)); display: flex; flex-direction: column; gap: 5px; }',
      '.pnq-nw-rec-row { display: flex; align-items: center; gap: 4px; flex-wrap: wrap; }',
      '.pnq-nw-rec-btn { display: inline-flex; align-items: center; gap: 4px; font-weight: 600; background: var(--pnq-hover-bg, rgba(148,163,184,0.16)); color: var(--pnq-panel-fg, #e2e8f0); border: 1px solid var(--pnq-panel-border, #444c56); border-radius: 4px; font-size: 10px; padding: 2px 7px; cursor: pointer; line-height: 1.4; }',
      '.pnq-nw-rec-btn:disabled { opacity: 0.45; cursor: not-allowed; }',
      '.pnq-nw-rec-btn.is-rec { background: #b91c1c !important; border-color: #ef4444 !important; color: #ffffff !important; }',
      '.pnq-nw-rec-dot { width: 7px; height: 7px; border-radius: 50%; background: #ef4444; display: inline-block; flex: 0 0 auto; }',
      '.pnq-nw-rec-btn.is-rec .pnq-nw-rec-dot { background: #ffffff; }',
      '.pnq-nw-rec-btn.is-play { background: var(--pnq-primary-btn-bg, #2563eb) !important; border-color: var(--pnq-primary-btn-bg, #2563eb) !important; color: #ffffff !important; }',
      '.pnq-nw-rec-stat { font-size: 10px; color: var(--pnq-fg-dim, #94a3b8); margin-left: auto; font-family: ui-monospace, Consolas, monospace; white-space: nowrap; }',
      '.pnq-nw-rec-speed-lbl { font-size: 10px; font-family: ui-monospace, Consolas, monospace; color: var(--pnq-panel-fg, #cbd5e1); min-width: 34px; text-align: right; }',
      '.pnq-nw-scrub-wrap { position: relative; height: 18px; width: 100%; border-radius: 4px; border: 1px solid var(--pnq-panel-border, #444c56); background: var(--pnq-panel-bg, #0d1117); overflow: hidden; cursor: pointer; }',
      '.pnq-nw-scrub-cvs { display: block; width: 100%; height: 100%; }',
      '.pnq-nw-ev-box { display: none; flex-direction: column; gap: 5px; border-top: 1px solid var(--pnq-hover-bg, rgba(148,163,184,0.2)); padding-top: 5px; }',
      '.pnq-nw-ev-box.is-open { display: flex; }',
      '.pnq-nw-ev-meta { display: flex; align-items: center; gap: 6px; font-size: 10px; color: var(--pnq-fg-dim, #94a3b8); flex-wrap: wrap; }',
      '.pnq-nw-ev-meta strong { color: var(--pnq-fg-strong, #f8fafc); }',
      '.pnq-nw-ev-chips { display: flex; align-items: center; gap: 3px; flex-wrap: wrap; }',
      '.pnq-nw-chip { display: inline-flex; align-items: center; gap: 3px; padding: 1px 6px; border-radius: 999px; font-size: 9.5px; font-weight: 600; cursor: pointer; border: 1px solid var(--pnq-panel-border, #444c56); background: var(--pnq-panel-bg, #15151a); color: var(--pnq-panel-fg, #cbd5e1); }',
      '.pnq-nw-chip.is-on { border-color: var(--pnq-accent, #38bdf8); background: rgba(56,189,248,0.16); color: var(--pnq-fg-strong, #f8fafc); }',
      '.pnq-nw-chip.is-acl.is-on { border-color: #f59e0b; background: rgba(245,158,11,0.18); color: #fbbf24; }',
      '.pnq-nw-chip-dot { width: 6px; height: 6px; border-radius: 50%; display: inline-block; }',
      '.pnq-nw-ev-q { flex: 1 1 110px; min-width: 90px; height: 22px !important; font-size: 10px !important; padding: 1px 6px !important; border-radius: 4px; border: 1px solid var(--pnq-panel-border, #444c56); background: var(--pnq-panel-bg, #15151a); color: var(--pnq-panel-fg, #e2e8f0); }',
      '.pnq-nw-ev-scroll { max-height: 190px; overflow: auto; border: 1px solid var(--pnq-panel-border, #444c56); border-radius: 5px; background: var(--pnq-panel-bg, #0d1117); }',
      '.pnq-nw-ev-table { width: 100%; border-collapse: collapse; font-size: 10px; table-layout: fixed; }',
      '.pnq-nw-ev-table th { position: sticky; top: 0; z-index: 1; text-align: left; padding: 4px 5px; background: var(--pnq-head-bg, #1a1f2e); color: var(--pnq-fg-dim, #94a3b8); border-bottom: 1px solid var(--pnq-panel-border, #444c56); font-weight: 600; }',
      '.pnq-nw-ev-table td { padding: 3px 5px; border-bottom: 1px solid var(--pnq-hover-bg, rgba(148,163,184,0.12)); color: var(--pnq-panel-fg, #cbd5e1); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; vertical-align: middle; }',
      '.pnq-nw-ev-table tr { cursor: pointer; }',
      '.pnq-nw-ev-table tbody tr:hover td { background: var(--pnq-hover-bg, rgba(56,189,248,0.08)); }',
      '.pnq-nw-ev-table tbody tr.is-cur td { background: rgba(56,189,248,0.20) !important; color: var(--pnq-fg-strong, #f8fafc) !important; font-weight: 600; }',
      '.pnq-nw-ev-table tbody tr.is-acl td:nth-child(4) { color: #f87171; }',
      '.pnq-nw-ev-empty { padding: 14px; text-align: center; font-size: 10.5px; color: var(--pnq-fg-dim, #94a3b8); }',
      '.pnq-nw-rec-msg { font-size: 10px; color: #f59e0b; }',
      '.pnq-nw-env-layer { position: fixed; inset: 0; pointer-events: none; z-index: 15; overflow: hidden; }',
      '.pnq-nw-env { position: fixed; transform: translate(-50%, -50%); pointer-events: none; display: inline-flex; flex-direction: column; align-items: center; gap: 1px; padding: 2px 6px; border-radius: 5px; font-size: 9.5px; font-weight: 700; color: #ffffff; border: 1.5px solid rgba(255,255,255,0.85); box-shadow: 0 2px 8px rgba(0,0,0,0.45); line-height: 1.15; white-space: nowrap; }',
      '.pnq-nw-env-icon { font-size: 9px; opacity: 0.92; letter-spacing: 0.02em; }',
      /* Light & Solarized Light overrides for Wave 1 */
      'html:not([data-azam-skin]):is(.pnq-light, [data-theme-profile="light"], [data-theme-profile="high-contrast-light"], [data-theme-profile="harbor-blue"]) .pnq-nw-rec-box, html:not([data-azam-skin]).pnq-light .pnq-nw-rec-box, .pnq-theme-light .pnq-nw-rec-box { background: var(--pnq-input-bg, #f8fafc) !important; border-color: #cbd5e1 !important; }',
      'html:not([data-azam-skin]):is(.pnq-light, [data-theme-profile="light"], [data-theme-profile="high-contrast-light"], [data-theme-profile="harbor-blue"]) .pnq-nw-rec-btn, html:not([data-azam-skin]).pnq-light .pnq-nw-rec-btn, .pnq-theme-light .pnq-nw-rec-btn, html:not([data-azam-skin]):is(.pnq-light, [data-theme-profile="light"], [data-theme-profile="high-contrast-light"], [data-theme-profile="harbor-blue"]) .pnq-nw-chip, html:not([data-azam-skin]).pnq-light .pnq-nw-chip, .pnq-theme-light .pnq-nw-chip, html:not([data-azam-skin]):is(.pnq-light, [data-theme-profile="light"], [data-theme-profile="high-contrast-light"], [data-theme-profile="harbor-blue"]) .pnq-nw-ev-q, html:not([data-azam-skin]).pnq-light .pnq-nw-ev-q, .pnq-theme-light .pnq-nw-ev-q { background: #f1f5f9 !important; color: #0f172a !important; border-color: #cbd5e1 !important; }',
      'html:not([data-azam-skin]):is(.pnq-light, [data-theme-profile="light"], [data-theme-profile="high-contrast-light"], [data-theme-profile="harbor-blue"]) .pnq-nw-chip.is-on { background: #dbeafe !important; border-color: var(--pnq-accent, #38bdf8) !important; color: #1e3a8a !important; }',
      'html:not([data-azam-skin]):is(.pnq-light, [data-theme-profile="light"], [data-theme-profile="high-contrast-light"], [data-theme-profile="harbor-blue"]) .pnq-nw-chip.is-acl.is-on { background: #fef3c7 !important; border-color: #d97706 !important; color: #92400e !important; }',
      'html:not([data-azam-skin]):is(.pnq-light, [data-theme-profile="light"], [data-theme-profile="high-contrast-light"], [data-theme-profile="harbor-blue"]) .pnq-nw-scrub-wrap, html:not([data-azam-skin]):is(.pnq-light, [data-theme-profile="light"], [data-theme-profile="high-contrast-light"], [data-theme-profile="harbor-blue"]) .pnq-nw-ev-scroll { background: #ffffff !important; border-color: #cbd5e1 !important; }',
      'html:not([data-azam-skin]):is(.pnq-light, [data-theme-profile="light"], [data-theme-profile="high-contrast-light"], [data-theme-profile="harbor-blue"]) .pnq-nw-ev-table th { background: #f1f5f9 !important; color: #475569 !important; border-color: #cbd5e1 !important; }',
      'html:not([data-azam-skin]):is(.pnq-light, [data-theme-profile="light"], [data-theme-profile="high-contrast-light"], [data-theme-profile="harbor-blue"]) .pnq-nw-ev-table td { color: #0f172a !important; border-color: #e2e8f0 !important; }',
      'html:not([data-azam-skin]):is(.pnq-light, [data-theme-profile="light"], [data-theme-profile="high-contrast-light"], [data-theme-profile="harbor-blue"]) .pnq-nw-ev-table tbody tr.is-cur td { background: #dbeafe !important; color: #1e3a8a !important; }',
      'html:not([data-azam-skin]):is(.pnq-light, [data-theme-profile="light"], [data-theme-profile="high-contrast-light"], [data-theme-profile="harbor-blue"]) .pnq-nw-ev-meta strong, html:not([data-azam-skin]):is(.pnq-light, [data-theme-profile="light"], [data-theme-profile="high-contrast-light"], [data-theme-profile="harbor-blue"]) .pnq-nw-rec-speed-lbl { color: #0f172a !important; }',
      'html:not([data-azam-skin])[data-theme-profile="solarized-light"] .pnq-nw-rec-box, html:not([data-azam-skin])[data-theme-profile="solarized-light"] .pnq-nw-ev-scroll, html:not([data-azam-skin])[data-theme-profile="solarized-light"] .pnq-nw-scrub-wrap { background: #fdf6e3 !important; border-color: #d6ceb6 !important; color: #073642 !important; }',
      'html:not([data-azam-skin])[data-theme-profile="solarized-light"] .pnq-nw-rec-btn, html:not([data-azam-skin])[data-theme-profile="solarized-light"] .pnq-nw-chip, html:not([data-azam-skin])[data-theme-profile="solarized-light"] .pnq-nw-ev-q, html:not([data-azam-skin])[data-theme-profile="solarized-light"] .pnq-nw-ev-table th { background: #eee8d5 !important; color: #073642 !important; border-color: #d6ceb6 !important; }'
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
      if (xBtn) {
        xBtn.addEventListener('click', function () {
          stopPlayback(panel);
          clearEnvelope();
        });
      }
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

    // Wave 1: Record / Playback / Events View inside existing Network Watcher
    if (!panel.querySelector('#pnq-nw-rec-box')) {
      var rbox = document.createElement('div');
      rbox.id = 'pnq-nw-rec-box';
      rbox.className = 'pnq-nw-rec-box';
      rbox.innerHTML =
        '<div class="pnq-nw-rec-row">' +
          '<button type="button" id="pnq-nw-rec-btn" class="pnq-nw-rec-btn"><span class="pnq-nw-rec-dot"></span><span>Record</span></button>' +
          '<button type="button" id="pnq-nw-first-btn" class="pnq-nw-rec-btn" title="First event">|&lt;</button>' +
          '<button type="button" id="pnq-nw-prev-btn" class="pnq-nw-rec-btn" title="Step back">&lt;</button>' +
          '<button type="button" id="pnq-nw-play-btn" class="pnq-nw-rec-btn">Play</button>' +
          '<button type="button" id="pnq-nw-next-btn" class="pnq-nw-rec-btn" title="Step forward">&gt;</button>' +
          '<input type="range" id="pnq-nw-speed" class="pnq-nw-rec-speed" min="0.25" max="1" step="0.25" value="' + recState.speed + '" title="Playback speed">' +
          '<span id="pnq-nw-speed-lbl" class="pnq-nw-rec-speed-lbl">' + recState.speed.toFixed(2) + 'x</span>' +
          '<span id="pnq-nw-rec-stat" class="pnq-nw-rec-stat">Idle</span>' +
        '</div>' +
        '<div class="pnq-nw-scrub-wrap" title="Click or drag to scrub recorded events"><canvas class="pnq-nw-scrub-cvs"></canvas></div>' +
        '<div class="pnq-nw-rec-row">' +
          '<span id="pnq-nw-ev-cnt" style="font-size:10px;font-family:ui-monospace,Consolas,monospace;margin-right:auto;">0 of 0</span>' +
          '<button type="button" id="pnq-nw-ev-toggle" class="pnq-nw-rec-btn">Events</button>' +
          '<button type="button" id="pnq-nw-ev-inspect" class="pnq-nw-rec-btn" disabled title="Open packet detail (OSI / Inbound / Outbound / Journey)">Packet</button>' +
          '<button type="button" id="pnq-nw-save-trace" class="pnq-nw-rec-btn" disabled>Save</button>' +
          '<button type="button" id="pnq-nw-load-trace" class="pnq-nw-rec-btn">Load</button>' +
          '<input type="file" id="pnq-nw-load-file" accept=".json,application/json" style="display:none">' +
        '</div>' +
        '<div id="pnq-nw-rec-msg" class="pnq-nw-rec-msg" style="display:none"></div>' +
        '<div class="pnq-nw-ev-box">' +
          '<div class="pnq-nw-ev-meta"></div>' +
          '<div class="pnq-nw-rec-row">' +
            '<div class="pnq-nw-ev-chips" style="flex:1 1 auto"></div>' +
            '<input id="pnq-nw-ev-q" class="pnq-nw-ev-q" placeholder="Search node/IP/info...">' +
          '</div>' +
          '<div class="pnq-nw-ev-scroll">' +
            '<table class="pnq-nw-ev-table">' +
              '<thead><tr><th style="width:58px">Time (s)</th><th style="width:82px">Last device</th><th style="width:82px">At device</th><th style="width:68px">Type</th><th>Info</th></tr></thead>' +
              '<tbody id="pnq-nw-ev-tbody"></tbody>' +
            '</table>' +
            '<div id="pnq-nw-ev-empty" class="pnq-nw-ev-empty">Click Record (or Load JSON) to capture live packets across watched links.</div>' +
          '</div>' +
        '</div>';
      var flowsEl = panel.querySelector('#pnq-nw-flows');
      if (flowsEl) flowsEl.insertAdjacentElement('afterend', rbox);
      else panel.appendChild(rbox);

      rbox.querySelector('#pnq-nw-rec-btn').onclick = function () {
        if (recState.active) stopRecording(panel);
        else startRecording(panel);
      };
      rbox.querySelector('#pnq-nw-first-btn').onclick = function () { stopPlayback(panel); seekEvent(panel, 0, false); };
      rbox.querySelector('#pnq-nw-prev-btn').onclick = function () { stepEvent(panel, -1); };
      rbox.querySelector('#pnq-nw-play-btn').onclick = function () { togglePlayback(panel); };
      rbox.querySelector('#pnq-nw-next-btn').onclick = function () { stepEvent(panel, 1); };
      var spd = rbox.querySelector('#pnq-nw-speed');
      var spdLbl = rbox.querySelector('#pnq-nw-speed-lbl');
      spd.oninput = function () {
        recState.speed = Math.max(0.25, Math.min(1.0, parseFloat(spd.value) || 0.5));
        spdLbl.textContent = recState.speed.toFixed(2) + 'x';
      };
      var scrub = rbox.querySelector('.pnq-nw-scrub-wrap');
      var scrubTo = function (clientX) {
        if (!recState.filtered.length) return;
        var r = scrub.getBoundingClientRect();
        var frac = Math.max(0, Math.min(1, (clientX - r.left) / Math.max(1, r.width)));
        var idx = Math.round(frac * (recState.filtered.length - 1));
        stopPlayback(panel);
        seekEvent(panel, idx, false);
      };
      var scrubDragging = false;
      scrub.addEventListener('pointerdown', function (e) {
        scrubDragging = true;
        try { scrub.setPointerCapture(e.pointerId); } catch (_) {}
        scrubTo(e.clientX);
      });
      scrub.addEventListener('pointermove', function (e) {
        if (scrubDragging) scrubTo(e.clientX);
      });
      scrub.addEventListener('pointerup', function () { scrubDragging = false; });
      scrub.addEventListener('pointercancel', function () { scrubDragging = false; });
      rbox.querySelector('#pnq-nw-ev-toggle').onclick = function () {
        recState.eventsOpen = !recState.eventsOpen;
        renderRecordUI(panel);
      };
      var pInspBtn = rbox.querySelector('#pnq-nw-ev-inspect');
      if (pInspBtn) pInspBtn.onclick = function () {
        if (recState.cursor < 0 || !recState.filtered[recState.cursor]) return;
        if (typeof window.__pnqPiOpenEvent === 'function') {
          window.__pnqPiOpenEvent(recState.filtered[recState.cursor], recState.events, recState.watchId);
        } else {
          recState.msg = 'Protocol Inspector detail drawer not loaded.';
          renderRecordUI(panel);
        }
      };
      rbox.querySelector('#pnq-nw-save-trace').onclick = saveTrace;
      var fIn = rbox.querySelector('#pnq-nw-load-file');
      rbox.querySelector('#pnq-nw-load-trace').onclick = function () { fIn.click(); };
      fIn.onchange = function () {
        var f = fIn.files && fIn.files[0];
        if (!f) return;
        var reader = new FileReader();
        reader.onload = function () {
          try { loadTraceObj(panel, JSON.parse(String(reader.result || ''))); }
          catch (_) { recState.msg = 'Invalid trace JSON file.'; renderRecordUI(panel); }
        };
        reader.readAsText(f);
        fIn.value = '';
      };
      rbox.querySelector('#pnq-nw-ev-q').oninput = function (e) {
        recState.evQuery = e.target.value || '';
        renderRecordUI(panel);
      };
      renderRecordUI(panel);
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
            stopRecordPolling();
            recState.active = false;
            resetWatchState();
            var spPanel = document.querySelector('.pnq-nw-panel');
            if (spPanel) { renderFlows(spPanel); renderRecordUI(spPanel); }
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
    if (recState.active && recState.watchId && navigator.sendBeacon) {
      try {
        navigator.sendBeacon('/api/ext/watch-record/stop', new Blob([JSON.stringify({ watch_id: recState.watchId })], { type: 'application/json' }));
      } catch (_) {}
    }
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
    if (!panel || panel.offsetParent === null) return;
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
    version: '1.1.0',
    ingestMock: ingestWatchPayload,
    getFlows: function () { return Array.from(flowState.values()); },
    recordStart: function () { var p = document.querySelector('.pnq-nw-panel'); return p ? startRecording(p) : Promise.resolve(false); },
    recordStop: function () { var p = document.querySelector('.pnq-nw-panel'); return p ? stopRecording(p) : Promise.resolve(null); },
    loadTrace: function (obj) { var p = document.querySelector('.pnq-nw-panel'); return loadTraceObj(p, obj); },
    getTrace: function () { return { watch_id: recState.watchId, active: recState.active, dropped: recState.dropped, truncated: recState.truncated, clock_offset_ms: recState.clockOffsetMs, cursor: recState.cursor, filtered_count: recState.filtered.length, events: recState.events }; },
    getEvents: function () { return recState.filtered.slice(); },
    toggleEvents: function (on) { var p = document.querySelector('.pnq-nw-panel'); recState.eventsOpen = typeof on === 'boolean' ? on : !recState.eventsOpen; if (p) renderRecordUI(p); },
    setPlaying: function (on) { var p = document.querySelector('.pnq-nw-panel'); if (!p) return; if (on && !recState.playing) togglePlayback(p); else if (!on && recState.playing) stopPlayback(p); },
    step: function (delta) { var p = document.querySelector('.pnq-nw-panel'); if (p) stepEvent(p, delta || 1); },
    seek: function (idx, anim) { var p = document.querySelector('.pnq-nw-panel'); if (p) seekEvent(p, idx, anim); },
    getEnvelopeRect: function () { var e = document.querySelector('#pnq-nw-env-layer .pnq-nw-env'); return e ? e.getBoundingClientRect().toJSON() : null; },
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
