/* AZAM-PATCH:NP-JS — Universal Enhancements for Native PNetLab Panels
 * Enhances Node Resource Graph (.pnq-ns-panel), AI Lab Builder (#pnq-ai-panel),
 * Lab Tasks/Validation Challenge Mode (.pnq-lt-panel / .pnq-vw-content),
 * Packet Simulation Own-Packet Probe + Event Search + Copy MD/Export JSON (.pnq-sim-*),
 * Smart Annotations (.pnq-sa-panel), NetEm WAN (#pnq-netem-panel), and RoCE Lab (#pnq-roce-modal).
 * (Notification History enhancement removed — stock 8.4.7 pnq-nh-* ships clear/copy/filter/find.)
 * 100% pure Vanilla JS, zero background polling, Chrome & Firefox compatible.
 */
(function () {
  'use strict';
  if (window.__pnqNativePanels) return;

  var TOP_MIN = 58;

  /* Unified Overlay Runtime Bus: shared debounced MutationObserver, focus z-index stack,
   * and defaultPrevented-aware Escape coordination across Azam enhancement overlays. */
  if (!window.__pnqEnhBus) {
    var busSubs = [];
    var busZ = 100095;
    var busTimer = 0;
    var busMo = null;
    var ensureBusMo = function () {
      if (busMo || typeof MutationObserver === 'undefined' || !document.body) return;
      busMo = new MutationObserver(function () {
        if (busTimer) return;
        busTimer = setTimeout(function () {
          busTimer = 0;
          for (var i = 0; i < busSubs.length; i++) {
            try { busSubs[i](); } catch (_) {}
          }
        }, 45);
      });
      busMo.observe(document.body, { childList: true, subtree: true });
    };
    window.__pnqEnhBus = {
      version: '1.0.0',
      subscribe: function (cb) {
        if (typeof cb === 'function' && busSubs.indexOf(cb) < 0) busSubs.push(cb);
        ensureBusMo();
      },
      bindFocusRaise: function (el) {
        if (!el || el.dataset.pnqFocusBound === '1') return;
        el.dataset.pnqFocusBound = '1';
        el.addEventListener('pointerdown', function () {
          if (busZ >= 100175) {
            var bound = Array.prototype.slice.call(document.querySelectorAll('[data-pnq-focus-bound="1"]'))
              .sort(function (a, b) { return (parseInt(a.style.zIndex, 10) || 100095) - (parseInt(b.style.zIndex, 10) || 100095); });
            for (var k = 0; k < bound.length; k++) {
              bound[k].style.zIndex = String(100095 + k);
            }
            busZ = 100095 + bound.length;
          } else {
            busZ = busZ + 1;
          }
          el.style.zIndex = String(busZ);
        }, true);
      },
      topZ: function () { return busZ; }
    };
    if (document.body) ensureBusMo();
    else document.addEventListener('DOMContentLoaded', ensureBusMo);
  }

  function makeEl(tag, cls, text) {
    var el = document.createElement(tag);
    if (cls) el.className = cls;
    if (text != null) el.textContent = text;
    return el;
  }

  function copyText(text, btn) {
    var done = function () {
      if (!btn) return;
      var orig = btn.dataset.origLabel || btn.textContent;
      btn.dataset.origLabel = orig;
      btn.textContent = 'Copied!';
      setTimeout(function () {
        if (btn && btn.isConnected) btn.textContent = orig;
      }, 1400);
    };
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(text).then(done, function () {
        fallbackCopy(text);
        done();
      });
    } else {
      fallbackCopy(text);
      done();
    }
  }

  function fallbackCopy(text) {
    var ta = document.createElement('textarea');
    ta.value = text;
    ta.style.cssText = 'position:fixed;left:-9999px;top:-9999px;opacity:0;';
    document.body.appendChild(ta);
    ta.select();
    try { document.execCommand('copy'); } catch (e) {}
    ta.remove();
  }

  function downloadFile(filename, mime, text) {
    var blob = new Blob([text], { type: mime });
    var url = URL.createObjectURL(blob);
    var a = document.createElement('a');
    a.href = url;
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(function () { URL.revokeObjectURL(url); }, 1500);
  }

  function clampTop(panel) {
    if (!panel || !panel.isConnected) return;
    var r = panel.getBoundingClientRect();
    if (r.width === 0 && r.height === 0) return;
    if (r.top < TOP_MIN) {
      var curTop = parseFloat(panel.style.top);
      panel.style.top = (Number.isFinite(curTop) ? Math.max(TOP_MIN, curTop) : TOP_MIN) + 'px';
    }
  }

  function makeDraggable(panel, handleSelector, ignoreSelector) {
    if (!panel || panel.dataset.npDrag === '1') return;
    var handle = panel.querySelector(handleSelector);
    if (!handle) return;
    panel.dataset.npDrag = '1';
    handle.addEventListener('mousedown', function (e) {
      if (e.button !== 0) return;
      if (ignoreSelector && e.target.closest(ignoreSelector)) return;
      e.preventDefault();
      var r = panel.getBoundingClientRect();
      var startX = e.clientX;
      var startY = e.clientY;
      var baseLeft = r.left;
      var baseTop = Math.max(TOP_MIN, r.top);
      panel.style.transform = 'none';
      panel.style.right = 'auto';
      panel.style.bottom = 'auto';
      panel.style.left = baseLeft + 'px';
      panel.style.top = baseTop + 'px';
      function onMove(ev) {
        panel.dataset.pnqDragged = '1';
        var nx = Math.max(8, Math.min(window.innerWidth - Math.min(r.width, 160), baseLeft + (ev.clientX - startX)));
        var ny = Math.max(TOP_MIN, Math.min(window.innerHeight - 44, baseTop + (ev.clientY - startY)));
        panel.style.left = nx + 'px';
        panel.style.top = ny + 'px';
      }
      function onUp() {
        document.removeEventListener('mousemove', onMove);
        document.removeEventListener('mouseup', onUp);
      }
      document.addEventListener('mousemove', onMove);
      document.addEventListener('mouseup', onUp);
    });
  }

  function attachTopClampObserver(panel) {
    if (!panel || panel.dataset.npClamp === '1') return;
    panel.dataset.npClamp = '1';
    clampTop(panel);
    if (!window.__pnqNpGlobalClampBound) {
      window.__pnqNpGlobalClampBound = true;
      var clampAll = function () {
        document.querySelectorAll('.pnq-ns-panel, .pnq-lt-panel, .pnq-sa-panel').forEach(clampTop);
      };
      document.addEventListener('mouseup', clampAll);
      document.addEventListener('pointerup', clampAll);
    }
  }

  function syncSingleSampleDots(nsPanel) {
    var svgs = nsPanel.querySelectorAll('.pnq-ns-chart svg');
    svgs.forEach(function (svg) {
      var pl = svg.querySelector('polyline');
      var pts = pl ? String(pl.getAttribute('points') || '').trim().split(/\s+/).filter(Boolean) : [];
      var existing = svg.querySelector('.pnq-ns-dot');
      if (pts.length === 1) {
        var xy = pts[0].split(',');
        if (xy.length === 2) {
          var isMem = pl.classList.contains('pnq-ns-line--mem');
          var wantCls = 'pnq-ns-dot ' + (isMem ? 'pnq-ns-dot--mem' : 'pnq-ns-dot--cpu');
          if (existing && existing.getAttribute('cx') === xy[0] && existing.getAttribute('cy') === xy[1] && existing.getAttribute('class') === wantCls) {
            return;
          }
          if (existing) existing.remove();
          var dot = document.createElementNS('http://www.w3.org/2000/svg', 'circle');
          dot.setAttribute('class', wantCls);
          dot.setAttribute('cx', xy[0]);
          dot.setAttribute('cy', xy[1]);
          dot.setAttribute('r', '3.5');
          svg.appendChild(dot);
          return;
        }
      }
      if (existing) existing.remove();
    });
  }

  function enhanceNodeResourceGraph(panel) {
    if (!panel || panel.dataset.npEnh === '1') return;
    panel.dataset.npEnh = '1';
    attachTopClampObserver(panel);

    var bar = makeEl('div', 'pnq-np-bar');
    var btnRef = makeEl('button', 'pnq-np-btn', '↻ Refresh');
    btnRef.type = 'button';
    btnRef.title = 'Trigger active range refresh';
    var btnCsv = makeEl('button', 'pnq-np-btn', 'Export CSV');
    btnCsv.type = 'button';
    var btnJson = makeEl('button', 'pnq-np-btn', 'JSON');
    btnJson.type = 'button';
    var meta = makeEl('span', 'pnq-np-meta', '');
    bar.append(btnRef, btnCsv, btnJson, meta);

    var ranges = panel.querySelector('.pnq-ns-ranges');
    if (ranges && ranges.parentNode) {
      ranges.parentNode.insertBefore(bar, ranges.nextSibling);
    } else {
      panel.appendChild(bar);
    }

    function readSnapshot() {
      var titleEl = panel.querySelector('.pnq-ns-title');
      var nodeName = titleEl ? titleEl.textContent.trim() : 'node';
      var activeChip = panel.querySelector('.pnq-ns-chip--on');
      var range = activeChip ? activeChip.textContent.trim() : '15m';
      var metrics = [];
      panel.querySelectorAll('.pnq-ns-chart').forEach(function (ch) {
        var name = (ch.querySelector('.pnq-ns-metric') || {}).textContent || '';
        var now = (ch.querySelector('.pnq-ns-now') || {}).textContent || '';
        var peak = (ch.querySelector('.pnq-ns-peak') || {}).textContent || '';
        var pl = ch.querySelector('polyline');
        var ptsArr = pl ? String(pl.getAttribute('points') || '').trim().split(/\s+/).filter(Boolean) : [];
        var peakNum = parseFloat(String(peak).replace(/[^0-9.]+/g, ''));
        var avgStr = '';
        if (ptsArr.length > 0 && Number.isFinite(peakNum) && peakNum > 0) {
          var ys = ptsArr.map(function (pt) { return parseFloat((pt.split(',')[1] || '')); }).filter(Number.isFinite);
          if (ys.length > 0) {
            var vb = (ch.querySelector('svg') && ch.querySelector('svg').getAttribute('viewBox')) || '';
            var vbParts = vb.trim().split(/\s+/);
            var vy = parseFloat(vbParts[1] || '0') || 0;
            var vh = parseFloat(vbParts[3] || '48') || 48;
            var meanY = ys.reduce(function (a, b) { return a + b; }, 0) / ys.length;
            var normFrac = Math.max(0, Math.min(1, ((vy + vh) - meanY) / Math.max(1, vh)));
            var est = normFrac * peakNum;
            avgStr = est.toFixed(1);
          }
        }
        metrics.push({ metric: name.trim(), current: now.trim(), peak: peak.trim(), avg: avgStr, points: ptsArr.length });
      });
      return { node: nodeName, range: range, capturedAt: new Date().toISOString(), metrics: metrics };
    }

    var updating = false;
    function updateDetails() {
      if (updating) return;
      updating = true;
      try {
        syncSingleSampleDots(panel);
        var snap = readSnapshot();
        var pts = snap.metrics.length ? snap.metrics[0].points : 0;
        var avgs = snap.metrics.filter(function (m) { return m.avg; }).map(function (m) {
          return (m.metric.split(/\s+/)[0] || '') + ' avg ' + m.avg;
        }).join(' · ');
        var nextMeta = pts ? ((avgs ? avgs + ' · ' : '') + pts + ' pt' + (pts === 1 ? '' : 's')) : 'idle';
        if (meta.textContent !== nextMeta) meta.textContent = nextMeta;
        var empty = panel.querySelector('.pnq-ns-empty');
        if (empty && !empty.querySelector('.pnq-np-hint')) {
          var hint = makeEl('div', 'pnq-np-hint', 'Note: Host telemetry polls master-hosted QEMU/Docker nodes every 30s (satellite nodes omit proc telemetry).');
          empty.appendChild(hint);
        }
      } finally {
        updating = false;
      }
    }

    btnRef.addEventListener('click', function () {
      var chips = Array.prototype.slice.call(panel.querySelectorAll('.pnq-ns-chip'));
      var onIdx = chips.findIndex(function (c) { return c.classList.contains('pnq-ns-chip--on'); });
      if (onIdx >= 0 && chips[onIdx]) {
        btnRef.textContent = 'Refreshing...';
        chips[onIdx].click();
        setTimeout(function () { if (btnRef && btnRef.isConnected) btnRef.textContent = '↻ Refresh'; }, 600);
      }
    });

    btnCsv.addEventListener('click', function () {
      var s = readSnapshot();
      var csvEsc = function (v) {
        var str = String(v == null ? '' : v);
        // Guard against spreadsheet formula injection (CWE-1236)
        if (/^[=+\-@\t\r]/.test(str)) str = "'" + str;
        return /[",\r\n]/.test(str) ? '"' + str.replace(/"/g, '""') + '"' : str;
      };
      var lines = ['node,range,captured_at,metric,current,peak,avg,samples'];
      s.metrics.forEach(function (m) {
        lines.push([s.node, s.range, s.capturedAt, m.metric, m.current, m.peak, m.avg, m.points].map(csvEsc).join(','));
      });
      downloadFile('telemetry-' + (s.node.replace(/[^\w.-]+/g, '_') || 'node') + '.csv', 'text/csv', lines.join('\n') + '\n');
    });

    btnJson.addEventListener('click', function () {
      var s = readSnapshot();
      downloadFile('telemetry-' + (s.node.replace(/[^\w.-]+/g, '_') || 'node') + '.json', 'application/json', JSON.stringify(s, null, 2));
    });

    var nsObsTimer = 0;
    var obs = new MutationObserver(function () {
      if (nsObsTimer) return;
      nsObsTimer = setTimeout(function () { nsObsTimer = 0; updateDetails(); }, 80);
    });
    obs.observe(panel, { childList: true, subtree: true, attributes: true, attributeFilter: ['points'] });
    updateDetails();
  }

  function enhanceAiBuilder(panel) {
    if (!panel || panel.dataset.npEnh === '1') return;
    panel.dataset.npEnh = '1';
    makeDraggable(panel, 'header', 'button, span.x, span.det, .pnq-np-headbtn');

    var hdr = panel.querySelector('header');
    var det = panel.querySelector('#pnq-ai-details');
    if (hdr) {
      var copyBtn = makeEl('button', 'pnq-np-headbtn', 'Copy');
      copyBtn.type = 'button';
      copyBtn.title = 'Copy AI build log';
      var clrBtn = makeEl('button', 'pnq-np-headbtn', 'Clear');
      clrBtn.type = 'button';
      clrBtn.title = 'Clear displayed log';
      copyBtn.addEventListener('click', function (e) {
        e.stopPropagation();
        var logEl = panel.querySelector('#pnq-ai-log');
        copyText(logEl ? logEl.innerText.trim() : '', copyBtn);
      });
      clrBtn.addEventListener('click', function (e) {
        e.stopPropagation();
        var logEl = panel.querySelector('#pnq-ai-log');
        if (logEl) logEl.textContent = '';
      });
      if (det && det.parentNode === hdr) {
        hdr.insertBefore(copyBtn, det);
        hdr.insertBefore(clrBtn, det);
      } else {
        hdr.append(copyBtn, clrBtn);
      }
    }

    var foot = panel.querySelector('#pnq-ai-foot');
    var ta = panel.querySelector('#pnq-ai-prompt');
    if (foot && ta) {
      var presets = [
        ['OSPF', '3-router OSPF area 0 topology on R1-R3 with loopbacks and point-to-point /30 links; verify adjacency and routes.'],
        ['BGP', '2-AS eBGP topology (AS 65001, AS 65002) with loopback peering and advertised /24 prefixes.'],
        ['Dual-Stack', '2-router dual-stack IPv4 + IPv6 topology with OSPFv2 and OSPFv3 over connected links.'],
        ['Security', 'DMZ firewall topology with Inside LAN, DMZ server, and Outside ISP router with NAT/ACL policy.']
      ];
      var row = makeEl('div', 'pnq-np-presets');
      presets.forEach(function (pair) {
        var b = makeEl('button', 'pnq-np-btn', pair[0]);
        b.type = 'button';
        b.title = pair[1];
        b.addEventListener('click', function () {
          ta.value = pair[1];
          ta.dispatchEvent(new Event('input', { bubbles: true }));
          ta.focus();
        });
        row.appendChild(b);
      });
      foot.insertBefore(row, ta);

      ta.addEventListener('keydown', function (e) {
        if ((e.ctrlKey || e.metaKey) && e.key === 'Enter') {
          e.preventDefault();
          var targetBtn = e.shiftKey ? panel.querySelector('#pnq-ai-build') : panel.querySelector('#pnq-ai-plan');
          if (targetBtn && !targetBtn.disabled) targetBtn.click();
        }
      });
    }
  }

  /* Own packets probe sender (mounted on 8.4.7 Packet Simulation .pnq-sim-bar)
   * & Challenge mode (kept inside Lab Tasks .pnq-lt-panel). Zero idle timers/polls. */
  var w4State = {
    open: false,
    challenge: false,
    attempts: 0,
    targets: [],
    srcId: '',
    aclNodeId: '',
    dst: '',
    proto: 'icmp',
    port: '80',
    size: '',
    count: '2',
    df: false,
    autoVerify: true,
    busy: false,
    lastProbe: null,
    lastAcl: null,
    lastError: '',
  };

  function w4LoadTargets(scopeEl) {
    return fetch('/api/ext/probe/targets', { credentials: 'same-origin' })
      .then(function (r) { return r && r.ok ? r.json() : null; })
      .then(function (j) {
        var list = (j && j.data && Array.isArray(j.data.nodes)) ? j.data.nodes : [];
        w4State.targets = list;
        if (!w4State.srcId && list.length) {
          var pref = list.find(function (n) { return n.os_hint === 'vpcs' || n.os_hint === 'linux'; }) || list[0];
          w4State.srcId = String(pref.node_id);
        }
        if (!w4State.aclNodeId && list.length) {
          var rtr = list.find(function (n) { return n.os_hint === 'ios' || n.os_hint === 'asa' || n.os_hint === 'nxos' || n.os_hint === 'eos'; });
          if (rtr) w4State.aclNodeId = String(rtr.node_id);
        }
        if (scopeEl) w4SyncControls(scopeEl);
        return list;
      }).catch(function () { return []; });
  }

  function w4UpdateScore(panel) {
    var scoreEl = panel && panel.querySelector('.pnq-w4-score');
    if (!scoreEl) return;
    var arts = panel.querySelectorAll('.pnq-vw-content article');
    var passed = 0;
    arts.forEach(function (a) {
      var st = ((a.querySelector('.pnq-vw-check-state') || {}).textContent || '').toLowerCase();
      if (st.indexOf('pass') >= 0 || a.classList.contains('pnq-vw-check--passed')) passed++;
    });
    var next = 'Passed ' + passed + ' / ' + arts.length + ' · Attempts: ' + w4State.attempts;
    if (scoreEl.textContent !== next) scoreEl.textContent = next;
  }

  function w4ApplyChallengeMasks(panel) {
    panel.classList.toggle('pnq-w4-challenge', !!w4State.challenge);
    panel.querySelectorAll('.pnq-vw-content article').forEach(function (art) {
      var existing = art.querySelector('.pnq-w4-mask');
      if (!w4State.challenge) {
        if (existing) existing.remove();
        art.classList.remove('pnq-w4-revealed');
        return;
      }
      if (existing || art.classList.contains('pnq-w4-revealed')) return;
      var mask = makeEl('div', 'pnq-w4-mask');
      mask.appendChild(makeEl('span', '', 'Hint masked (Challenge mode)'));
      var rev = makeEl('button', 'pnq-np-btn', 'Reveal hint');
      rev.type = 'button';
      rev.addEventListener('click', function () {
        art.classList.add('pnq-w4-revealed');
        mask.remove();
      });
      mask.appendChild(rev);
      var h3 = art.querySelector('h3');
      if (h3 && h3.parentNode) h3.parentNode.insertBefore(mask, h3.nextSibling);
      else art.appendChild(mask);
    });
    w4UpdateScore(panel);
  }

  function w4RenderResult(scopeEl) {
    var box = scopeEl && scopeEl.querySelector('.pnq-w4-res-slot');
    if (!box) return;
    box.innerHTML = '';
    if (!w4State.lastProbe && !w4State.lastError && !w4State.busy) return;
    var card = makeEl('div', 'pnq-w4-res');
    if (w4State.busy) {
      card.appendChild(makeEl('span', 'pnq-w4-badge info', 'Running'));
      card.appendChild(document.createTextNode('Sending probe & checking ACL hit delta...'));
      box.appendChild(card);
      return;
    }
    if (w4State.lastError) {
      card.appendChild(makeEl('span', 'pnq-w4-badge fail', 'Error'));
      card.appendChild(document.createTextNode(w4State.lastError));
      box.appendChild(card);
      return;
    }
    var p = w4State.lastProbe;
    var hasPort = p.port && (p.proto === 'tcp' || p.proto === 'udp' || p.proto === 'http');
    var hdr = makeEl('div', 'pnq-w4-row');
    hdr.appendChild(makeEl('span', 'pnq-w4-badge ' + (p.ok ? 'ok' : 'fail'), p.ok ? 'PASS' : 'NO REPLY'));
    hdr.appendChild(makeEl('strong', '', p.src_name + ' → ' + p.dst + ' (' + String(p.proto || '').toUpperCase() + (hasPort ? ':' + p.port : '') + ')'));
    hdr.appendChild(makeEl('span', '', (p.duration_ms || 0) + ' ms'));
    if (w4State.lastAcl && w4State.lastAcl.acl_match) {
      var am = w4State.lastAcl.acl_match;
      var cls = (am.action === 'deny') ? 'fail' : (am.confidence === 'Verified' || am.confidence === 'Exact' ? 'ok' : 'info');
      hdr.appendChild(makeEl('span', 'pnq-w4-badge ' + cls, 'ACL: ' + am.confidence + (am.delta_hits > 0 ? ' +' + am.delta_hits : '')));
    }
    card.appendChild(hdr);
    if (p.output) {
      card.appendChild(makeEl('pre', '', String(p.output).slice(0, 600)));
    }
    if (w4State.aclNodeId && typeof window.__pnqOvOpenDeviceTables === 'function') {
      var acts = makeEl('div', 'pnq-w4-row');
      acts.style.marginTop = '5px';
      var aBtn = makeEl('button', 'pnq-np-btn', 'Inspect ACLs');
      aBtn.type = 'button';
      aBtn.onclick = function () {
        window.__pnqOvOpenDeviceTables({
          nodeId: w4State.aclNodeId,
          tab: 'acl',
          pktFields: {
            proto: p.proto === 'trace' ? 'icmp' : p.proto,
            dst_ip: p.dst,
            dport: hasPort ? parseInt(p.port, 10) : undefined
          },
          tapDropped: !p.ok,
        });
      };
      acts.appendChild(aBtn);
      card.appendChild(acts);
    }
    box.appendChild(card);
  }

  function w4SyncControls(scopeEl) {
    var srcSel = scopeEl.querySelector('#pnq-w4-src');
    var aclSel = scopeEl.querySelector('#pnq-w4-acl-node');
    var buildOpts = function (sel, cur, includeNone) {
      if (!sel) return;
      sel.innerHTML = '';
      if (includeNone) {
        var o0 = document.createElement('option');
        o0.value = ''; o0.textContent = '(none)';
        sel.appendChild(o0);
      }
      if (!w4State.targets.length) {
        var oe = document.createElement('option');
        oe.value = ''; oe.textContent = '(no running nodes)';
        sel.appendChild(oe);
        return;
      }
      w4State.targets.forEach(function (n) {
        var opt = document.createElement('option');
        opt.value = String(n.node_id);
        opt.textContent = n.name + ' (' + n.os_hint + ')';
        if (String(n.node_id) === String(cur)) opt.selected = true;
        sel.appendChild(opt);
      });
    };
    buildOpts(srcSel, w4State.srcId, false);
    buildOpts(aclSel, w4State.aclNodeId, true);
    var portWrap = scopeEl.querySelector('.pnq-w4-port-wrap');
    if (portWrap) portWrap.style.display = (w4State.proto === 'tcp' || w4State.proto === 'udp' || w4State.proto === 'http') ? '' : 'none';
  }

  function w4SendProbe(scopeEl) {
    if (w4State.busy) return Promise.resolve(null);
    if (!w4State.srcId || !w4State.dst.trim()) {
      w4State.lastError = 'Choose a source node and destination IP/hostname.';
      w4RenderResult(scopeEl);
      return Promise.resolve(null);
    }
    w4State.busy = true;
    w4State.lastError = '';
    w4State.lastProbe = null;
    w4State.lastAcl = null;
    w4State.attempts++;
    var ltPanel = document.querySelector('.pnq-lt-panel');
    if (ltPanel) w4UpdateScore(ltPanel);
    w4RenderResult(scopeEl);

    var aclBefore = null;
    var fetchAcl = function (before) {
      if (!w4State.aclNodeId) return Promise.resolve(null);
      var wantPort = (w4State.proto === 'tcp' || w4State.proto === 'udp' || w4State.proto === 'http') ? (parseInt(w4State.port, 10) || 80) : undefined;
      return fetch('/api/ext/device-tables', {
        method: 'POST', credentials: 'same-origin',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          node_id: w4State.aclNodeId,
          tables: ['acl'],
          pkt_fields: {
            proto: w4State.proto === 'trace' ? 'icmp' : w4State.proto,
            dst_ip: w4State.dst.trim(),
            dport: wantPort
          },
          acl_before: before || undefined,
          tap_dropped: !!(w4State.lastProbe && !w4State.lastProbe.ok),
        }),
      }).then(function (r) { return r && r.ok ? r.json() : null; })
        .then(function (j) { return (j && j.data) ? j.data : null; })
        .catch(function () { return null; });
    };

    var preStep = (w4State.autoVerify && w4State.aclNodeId)
      ? fetchAcl(null).then(function (d) { if (d && d.acls) aclBefore = d.acls; })
      : Promise.resolve(null);

    return preStep.then(function () {
      return fetch('/api/ext/probe', {
        method: 'POST', credentials: 'same-origin',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          src_node_id: w4State.srcId,
          dst: w4State.dst.trim(),
          proto: w4State.proto,
          port: parseInt(w4State.port, 10) || 0,
          count: parseInt(w4State.count, 10) || 2,
          size: parseInt(w4State.size, 10) || 0,
          df: !!w4State.df,
        }),
      });
    }).then(function (r) {
      return r.json().then(function (j) { return { ok: r.ok, j: j }; });
    }).then(function (res) {
      if (!res.ok || !res.j || res.j.status !== 'success') {
        w4State.lastError = (res.j && (res.j.message || res.j.error)) || 'Probe failed.';
        return null;
      }
      w4State.lastProbe = res.j.data || {};
      if (w4State.autoVerify && w4State.aclNodeId) {
        return fetchAcl(aclBefore).then(function (d) { w4State.lastAcl = d; return w4State.lastProbe; });
      }
      return w4State.lastProbe;
    }).catch(function (err) {
      w4State.lastError = String(err || 'Network error');
      return null;
    }).finally(function () {
      w4State.busy = false;
      w4RenderResult(scopeEl);
    });
  }

  function ensurePktsimProbeDrawer() {
    var existing = document.getElementById('pnq-ps-probe-drawer');
    if (existing) return existing;
    var wrap = makeEl('div', 'pnq-ps-probe-drawer pnq-w4-drawer');
    wrap.id = 'pnq-ps-probe-drawer';
    wrap.hidden = !w4State.open;
    wrap.innerHTML =
      '<div class="pnq-ps-probe-head">' +
        '<span>Own packet probe</span>' +
        '<button type="button" class="pnq-np-headbtn pnq-ps-probe-close" aria-label="Close">×</button>' +
      '</div>' +
      '<div class="pnq-w4-grid">' +
        '<label class="pnq-w4-field">Source node<select class="pnq-w4-ctrl" id="pnq-w4-src"></select></label>' +
        '<label class="pnq-w4-field">Destination IP<input class="pnq-w4-ctrl" id="pnq-w4-dst" list="pnq-w4-ips" placeholder="10.10.2.10" value="' + (w4State.dst || '') + '" /></label>' +
        '<label class="pnq-w4-field">Protocol<select class="pnq-w4-ctrl" id="pnq-w4-proto">' +
          '<option value="icmp">ICMP</option><option value="tcp">TCP</option><option value="udp">UDP</option>' +
          '<option value="dns">DNS</option><option value="http">HTTP</option><option value="trace">Trace</option>' +
        '</select></label>' +
        '<label class="pnq-w4-field pnq-w4-port-wrap" style="display:none">Port<input class="pnq-w4-ctrl" id="pnq-w4-port" type="number" min="1" max="65535" value="80" /></label>' +
        '<label class="pnq-w4-field">Count<input class="pnq-w4-ctrl" id="pnq-w4-cnt" type="number" min="1" max="5" value="2" /></label>' +
        '<label class="pnq-w4-field">Size (B)<input class="pnq-w4-ctrl" id="pnq-w4-size" type="number" min="0" max="9188" placeholder="default" /></label>' +
        '<label class="pnq-w4-field">ACL node<select class="pnq-w4-ctrl" id="pnq-w4-acl-node"></select></label>' +
      '</div>' +
      '<datalist id="pnq-w4-ips"></datalist>' +
      '<div class="pnq-w4-row">' +
        '<label class="pnq-w4-chk"><input type="checkbox" id="pnq-w4-df" /> DF</label>' +
        '<label class="pnq-w4-chk"><input type="checkbox" id="pnq-w4-auto" checked /> Verify ACL hit delta automatically</label>' +
        '<button type="button" class="pnq-np-btn pnq-np-btn--on" id="pnq-w4-send" style="margin-left:auto">Send Probe</button>' +
      '</div>' +
      '<div class="pnq-w4-res-slot"></div>';
    document.body.appendChild(wrap);
    if (window.__pnqEnhBus && typeof window.__pnqEnhBus.bindFocusRaise === 'function') {
      window.__pnqEnhBus.bindFocusRaise(wrap);
    }
    makeDraggable(wrap, '.pnq-ps-probe-head', 'button, input, select');

    var srcSel = wrap.querySelector('#pnq-w4-src');
    var aclSel = wrap.querySelector('#pnq-w4-acl-node');
    var dstInp = wrap.querySelector('#pnq-w4-dst');
    var prSel = wrap.querySelector('#pnq-w4-proto');
    var portInp = wrap.querySelector('#pnq-w4-port');
    var cntInp = wrap.querySelector('#pnq-w4-cnt');
    var sizeInp = wrap.querySelector('#pnq-w4-size');
    var dfChk = wrap.querySelector('#pnq-w4-df');
    var autoChk = wrap.querySelector('#pnq-w4-auto');
    var sendBtn = wrap.querySelector('#pnq-w4-send');
    var closeBtn = wrap.querySelector('.pnq-ps-probe-close');

    srcSel.onchange = function () { w4State.srcId = srcSel.value; };
    aclSel.onchange = function () { w4State.aclNodeId = aclSel.value; };
    dstInp.oninput = function () { w4State.dst = dstInp.value; };
    prSel.onchange = function () { w4State.proto = prSel.value; w4SyncControls(wrap); };
    portInp.oninput = function () { w4State.port = portInp.value; };
    cntInp.oninput = function () { w4State.count = cntInp.value; };
    sizeInp.oninput = function () { w4State.size = sizeInp.value; };
    dfChk.onchange = function () { w4State.df = !!dfChk.checked; };
    autoChk.onchange = function () { w4State.autoVerify = !!autoChk.checked; };
    sendBtn.onclick = function () { w4SendProbe(wrap); };
    closeBtn.onclick = function () {
      w4State.open = false;
      wrap.hidden = true;
      var pb = document.getElementById('pnq-ps-probe-btn');
      if (pb) pb.classList.remove('pnq-np-btn--on');
    };
    w4RenderResult(wrap);
    return wrap;
  }

  function positionProbeDrawer(drawer) {
    if (!drawer || drawer.dataset.pnqDragged === '1') return;
    var bar = document.querySelector('.pnq-sim-bar');
    if (bar) {
      var br = bar.getBoundingClientRect();
      if (br.height > 0 && br.top > 180) {
        drawer.style.bottom = Math.max(12, Math.round(window.innerHeight - br.top + 10)) + 'px';
        drawer.style.top = 'auto';
        return;
      }
    }
    drawer.style.bottom = '156px';
    drawer.style.top = 'auto';
  }

  function enhancePktsimBar(bar) {
    if (!bar) return;
    // Ensure .pnq-sim-bar clears two-row #pnq-sysmon (Master + Satellite) without clipping
    var sysmon = document.getElementById('pnq-sysmon');
    if (sysmon && !bar.dataset.pnqSysClear) {
      var sr = sysmon.getBoundingClientRect();
      if (sr.height > 0) {
        var wantBottom = Math.round(window.innerHeight - sr.top + 8);
        if (wantBottom > 48 && wantBottom < 120) {
          bar.style.bottom = wantBottom + 'px';
          bar.dataset.pnqSysClear = '1';
          document.documentElement.style.setProperty('--pnq-ps-sys-shift', (wantBottom - 48) + 'px');
        }
      }
    }
    var right = bar.querySelector('.controls .right');
    if (!right || right.querySelector('#pnq-ps-probe-btn')) return;
    var btn = makeEl('button', 'pnq-np-btn pnq-ps-probebtn', 'Own packet');
    btn.type = 'button';
    btn.id = 'pnq-ps-probe-btn';
    btn.title = 'Send active ICMP/TCP/UDP/DNS/HTTP/Trace probe & verify ACL hit delta';
    btn.classList.toggle('pnq-np-btn--on', !!w4State.open);
    btn.addEventListener('click', function () {
      var drawer = ensurePktsimProbeDrawer();
      w4State.open = !w4State.open;
      drawer.hidden = !w4State.open;
      btn.classList.toggle('pnq-np-btn--on', w4State.open);
      if (w4State.open) {
        positionProbeDrawer(drawer);
        if (!w4State.targets.length) w4LoadTargets(drawer);
      }
    });
    var saveBtn = right.querySelector('button[aria-label="Save recording"]');
    if (saveBtn) right.insertBefore(btn, saveBtn);
    else right.appendChild(btn);
  }

  function enhancePktsimEvents(evPanel) {
    if (!evPanel || evPanel.querySelector('.pnq-ps-evsearch')) return;
    var chips = evPanel.querySelector('.chips');
    var tbody = evPanel.querySelector('.tbody');
    if (!chips || !tbody) return;
    var inp = makeEl('input', 'pnq-np-input pnq-ps-evsearch');
    inp.type = 'search';
    inp.placeholder = 'Search events...';
    inp.setAttribute('aria-label', 'Search simulation events');
    var applySearch = function () {
      var q = inp.value.trim().toLowerCase();
      tbody.querySelectorAll('.row').forEach(function (row) {
        if (!q) { row.style.display = ''; return; }
        var txt = (row.textContent || '').toLowerCase();
        row.style.display = txt.indexOf(q) >= 0 ? '' : 'none';
      });
    };
    inp.addEventListener('input', applySearch);
    inp.addEventListener('keydown', function (ev) {
      if (ev.key === 'Escape' && inp.value) {
        inp.value = '';
        applySearch();
        ev.preventDefault();
        ev.stopPropagation();
      }
    });
    chips.appendChild(inp);
    var moTimer = 0;
    new MutationObserver(function () {
      if (!inp.value || moTimer) return;
      moTimer = setTimeout(function () { moTimer = 0; applySearch(); }, 40);
    }).observe(tbody, { childList: true });
  }

  function collectPktsimPacket(pktPanel) {
    var title = ((pktPanel.querySelector('.head .title') || {}).textContent || 'Packet').trim();
    var sub = ((pktPanel.querySelector('.head .subtitle') || {}).textContent || '').trim();
    var tabEl = pktPanel.querySelector('.tab.active');
    var tab = tabEl ? (tabEl.textContent || '').trim() : '';
    var hop = ((pktPanel.querySelector('.foot .hopcount') || {}).textContent || '').trim();
    var layers = [];
    pktPanel.querySelectorAll('.layer-card').forEach(function (card) {
      var hdrEl = card.querySelector('summary, .layer-head, h4, header');
      var lname = hdrEl ? (hdrEl.textContent || '').trim() : 'Layer';
      var fields = [];
      card.querySelectorAll('.fields tr, table tr').forEach(function (tr) {
        var tds = tr.querySelectorAll('td, th');
        if (tds.length >= 2) {
          fields.push({
            key: (tds[0].textContent || '').trim(),
            value: (tds[1].textContent || '').trim(),
            changed: tr.classList.contains('changed')
          });
        }
      });
      layers.push({ layer: lname, fields: fields });
    });
    var lines = [];
    if (!layers.length) {
      var body = pktPanel.querySelector('[role="tabpanel"]');
      if (body) lines = (body.innerText || body.textContent || '').split('\n').map(function (s) { return s.trim(); }).filter(Boolean);
    }
    return { title: title, subtitle: sub, tab: tab, hop: hop, layers: layers, lines: lines };
  }

  function pktsimPacketToMD(d) {
    var out = ['# ' + d.title];
    if (d.subtitle) out.push(d.subtitle);
    if (d.tab || d.hop) out.push('**Tab:** ' + (d.tab || '-') + (d.hop ? ' · **Hop:** ' + d.hop : ''));
    out.push('');
    if (d.layers.length) {
      d.layers.forEach(function (ly) {
        out.push('## ' + ly.layer);
        ly.fields.forEach(function (f) {
          out.push('- **' + f.key + ':** `' + f.value + '`' + (f.changed ? ' *(changed)*' : ''));
        });
        out.push('');
      });
    } else if (d.lines.length) {
      d.lines.forEach(function (ln) { out.push('- ' + ln); });
    }
    return out.join('\n').trim() + '\n';
  }

  function enhancePktsimPacket(pktPanel) {
    if (!pktPanel || pktPanel.querySelector('.pnq-ps-pktbtn')) return;
    var head = pktPanel.querySelector('.head');
    if (!head) return;
    var mdBtn = makeEl('button', 'pnq-np-btn pnq-ps-pktbtn', 'Copy MD');
    mdBtn.type = 'button';
    mdBtn.title = 'Copy decoded packet view as Markdown';
    var jsBtn = makeEl('button', 'pnq-np-btn pnq-ps-pktbtn', 'Export JSON');
    jsBtn.type = 'button';
    jsBtn.title = 'Download decoded packet view as JSON';
    mdBtn.addEventListener('click', function () {
      copyText(pktsimPacketToMD(collectPktsimPacket(pktPanel)), mdBtn);
    });
    jsBtn.addEventListener('click', function () {
      downloadFile('packet-detail-' + Date.now() + '.json', 'application/json', JSON.stringify(collectPktsimPacket(pktPanel), null, 2));
    });
    // Place in header empty space so .foot stays a single crisp row
    var anchor = head.querySelector('.size, .close');
    if (anchor) { head.insertBefore(mdBtn, anchor); head.insertBefore(jsBtn, anchor); }
    else head.append(mdBtn, jsBtn);
  }

  function ensureWave4LabTasks(panel) {
    if (!panel || panel.querySelector('.pnq-w4-bar')) {
      if (panel) w4ApplyChallengeMasks(panel);
      return;
    }
    var bar = makeEl('div', 'pnq-w4-bar');
    var chalBtn = makeEl('button', 'pnq-np-btn', 'Challenge');
    chalBtn.type = 'button';
    chalBtn.id = 'pnq-w4-chal-toggle';
    var sumBtn = makeEl('button', 'pnq-np-btn', 'Export Score MD');
    sumBtn.type = 'button';
    sumBtn.title = 'Export Challenge / Validation summary Markdown';
    var score = makeEl('span', 'pnq-w4-score', 'Passed 0 / 0 · Attempts: 0');
    bar.append(chalBtn, sumBtn, score);

    var bodyEl = panel.querySelector('.pnq-lt-body');
    if (bodyEl && bodyEl.parentNode) bodyEl.parentNode.insertBefore(bar, bodyEl);
    else panel.appendChild(bar);

    chalBtn.onclick = function () {
      w4State.challenge = !w4State.challenge;
      chalBtn.classList.toggle('pnq-np-btn--on', w4State.challenge);
      w4ApplyChallengeMasks(panel);
    };
    sumBtn.onclick = function () {
      var arts = panel.querySelectorAll('.pnq-vw-content article');
      var passed = 0;
      var lines = ['# Lab Challenge Summary', 'Generated: ' + new Date().toISOString(), '- Attempts: ' + w4State.attempts, ''];
      arts.forEach(function (a, i) {
        var title = ((a.querySelector('h3') || {}).textContent || 'Check').trim();
        var st = ((a.querySelector('.pnq-vw-check-state') || {}).textContent || 'pending').trim();
        if (st.toLowerCase().indexOf('pass') >= 0) passed++;
        lines.push((i + 1) + '. **' + title + '** — `' + st + '`');
      });
      lines.splice(3, 0, '- Score: **' + passed + ' / ' + arts.length + '**');
      downloadFile('challenge-summary.md', 'text/markdown', lines.join('\n') + '\n');
    };
    w4ApplyChallengeMasks(panel);
  }

  function enhanceLabTasksPanel(panel) {
    if (!panel) return;
    attachTopClampObserver(panel);
    ensureWave4LabTasks(panel);
    var actions = panel.querySelector('.pnq-vw-actions');
    if (actions && actions.dataset.npEnh !== '1') {
      actions.dataset.npEnh = '1';
      var collect = function () {
        var items = [];
        panel.querySelectorAll('.pnq-vw-content article').forEach(function (art) {
          var title = ((art.querySelector('h3') || {}).textContent || '').trim();
          var ctype = ((art.querySelector('.pnq-vw-check-type') || {}).textContent || '').trim();
          var state = ((art.querySelector('.pnq-vw-check-state') || {}).textContent || '').trim();
          var details = {};
          art.querySelectorAll('dl > div').forEach(function (d) {
            var dt = ((d.querySelector('dt') || {}).textContent || '').trim();
            var dd = ((d.querySelector('dd') || {}).textContent || '').trim();
            if (dt) details[dt] = dd;
          });
          items.push({ title: title, type: ctype, state: state, details: details });
        });
        return items;
      };
      var btnCopy = makeEl('button', 'pnq-np-btn', 'Copy Report');
      btnCopy.type = 'button';
      var btnMd = makeEl('button', 'pnq-np-btn', 'Export MD');
      btnMd.type = 'button';
      var btnJson = makeEl('button', 'pnq-np-btn', 'JSON');
      btnJson.type = 'button';

      var toMarkdown = function (items) {
        var out = ['# PNetLab Validation Report', 'Generated: ' + new Date().toISOString(), ''];
        items.forEach(function (it, i) {
          out.push((i + 1) + '. **' + (it.title || 'Check') + '** (' + (it.type || '-') + ') — `' + (it.state || 'pending') + '`');
          Object.keys(it.details).forEach(function (k) {
            out.push('   - ' + k + ': ' + it.details[k]);
          });
        });
        return out.join('\n') + '\n';
      };

      btnCopy.addEventListener('click', function () { copyText(toMarkdown(collect()), btnCopy); });
      btnMd.addEventListener('click', function () { downloadFile('validation-report.md', 'text/markdown', toMarkdown(collect())); });
      btnJson.addEventListener('click', function () { downloadFile('validation-report.json', 'application/json', JSON.stringify(collect(), null, 2)); });
      actions.append(btnCopy, btnMd, btnJson);
    }
  }

  function enhanceNetemPanel(panel) {
    if (!panel || panel.dataset.npEnh === '1') return;
    panel.dataset.npEnh = '1';
    makeDraggable(panel, '.hdr', 'button, input, select');

    var presets = [
      { label: 'WAN 30ms', vals: { delay: '30', jitter: '4', loss: '0', reorder: '', bandwidth: '100000' } },
      { label: 'Long 80ms', vals: { delay: '80', jitter: '10', loss: '0.1', reorder: '', bandwidth: '50000' } },
      { label: 'Loss 2%', vals: { delay: '20', jitter: '5', loss: '2', reorder: '', bandwidth: '' } },
      { label: 'VoIP Jitter', vals: { delay: '45', jitter: '25', loss: '0.5', reorder: '', dist: 'normal' } },
      { label: 'Sat 600ms', vals: { delay: '600', jitter: '30', loss: '0.2', reorder: '', bandwidth: '10000' } }
    ];

    var row = makeEl('div', 'pnq-np-presets');
    var warnEl = makeEl('div', 'pnq-np-warn', '');
    warnEl.style.display = 'none';

    function findInputs() {
      var labels = panel.querySelectorAll('label');
      var map = {};
      labels.forEach(function (lb) {
        var txt = (lb.textContent || '').toLowerCase();
        var ctrl = lb.querySelector('input, select');
        if (!ctrl) return;
        if (txt.indexOf('bandwidth') !== -1) map.bandwidth = ctrl;
        else if (txt.indexOf('delay correlation') !== -1) map.delay_corr = ctrl;
        else if (txt.indexOf('jitter distribution') !== -1) map.dist = ctrl;
        else if (txt.indexOf('jitter') !== -1) map.jitter = ctrl;
        else if (txt.indexOf('reorder') !== -1) map.reorder = ctrl;
        else if (txt.indexOf('delay') !== -1) map.delay = ctrl;
        else if (txt.indexOf('loss correlation') !== -1) map.loss_corr = ctrl;
        else if (txt.indexOf('loss model') !== -1) map.loss_mode = ctrl;
        else if (txt.indexOf('loss') !== -1) map.loss = ctrl;
      });
      return map;
    }

    function checkReorderWarn() {
      var m = findInputs();
      var rVal = m.reorder ? parseFloat(m.reorder.value || '0') : 0;
      var dVal = m.delay ? parseFloat(m.delay.value || '0') : 0;
      if (rVal > 0 && (!Number.isFinite(dVal) || dVal <= 0)) {
        warnEl.textContent = 'Heads up: Reorder (%) requires Delay (ms) > 0 on Linux tc/netem.';
        warnEl.style.display = '';
      } else {
        warnEl.style.display = 'none';
      }
    }

    presets.forEach(function (p) {
      var b = makeEl('button', 'pnq-np-btn', p.label);
      b.type = 'button';
      b.addEventListener('click', function () {
        var m = findInputs();
        Object.keys(p.vals).forEach(function (k) {
          if (m[k]) {
            m[k].value = p.vals[k];
            m[k].dispatchEvent(new Event('input', { bubbles: true }));
            m[k].dispatchEvent(new Event('change', { bubbles: true }));
          }
        });
        checkReorderWarn();
      });
      row.appendChild(b);
    });

    var hdr = panel.querySelector('.hdr');
    if (hdr && hdr.parentNode) {
      hdr.parentNode.insertBefore(row, hdr.nextSibling);
      row.parentNode.insertBefore(warnEl, row.nextSibling);
    }
    panel.addEventListener('input', checkReorderWarn);
    panel.addEventListener('change', checkReorderWarn);
    var clrBtn = panel.querySelector('button.clear');
    if (clrBtn) {
      clrBtn.addEventListener('click', function () {
        setTimeout(checkReorderWarn, 25);
        setTimeout(checkReorderWarn, 120);
      });
    }
  }

  function enhanceRoceModal(modal) {
    if (!modal || modal.dataset.npEnh === '1') return;
    modal.dataset.npEnh = '1';

    var activeQuery = '';
    var summary = modal.querySelector('#pnq-roce-summary');
    var body = modal.querySelector('#pnq-roce-body');
    var applyInvFilter = function () {
      var q = activeQuery.trim().toLowerCase();
      modal.querySelectorAll('#pnq-roce-inventory tbody tr').forEach(function (tr) {
        tr.style.display = (!q || tr.textContent.toLowerCase().indexOf(q) !== -1) ? '' : 'none';
      });
    };

    /* NP-V2-BUG-01: Insert persistent sibling toolbar AFTER #pnq-roce-summary so 15s polling j() never wipes it out */
    if (summary && summary.parentNode && !modal.querySelector('.pnq-roce-toolbar')) {
      var bar = makeEl('div', 'pnq-np-bar pnq-roce-toolbar');
      var inp = makeEl('input', 'pnq-np-input');
      inp.type = 'search';
      inp.placeholder = 'Filter RoCE endpoints...';
      inp.style.maxWidth = '220px';
      inp.addEventListener('input', function () {
        activeQuery = inp.value || '';
        applyInvFilter();
      });

      var copyInvBtn = makeEl('button', 'pnq-np-btn', 'Copy Inventory');
      copyInvBtn.type = 'button';
      copyInvBtn.addEventListener('click', function () {
        var rows = [];
        modal.querySelectorAll('#pnq-roce-inventory tbody tr').forEach(function (tr) {
          if (tr.style.display === 'none') return;
          var cells = Array.prototype.map.call(tr.querySelectorAll('td'), function (td) {
            return td.innerText.replace(/\s+/g, ' ').trim();
          });
          if (cells.length) rows.push(cells.join(' | '));
        });
        copyText(rows.join('\n'), copyInvBtn);
      });

      var copyEvBtn = makeEl('button', 'pnq-np-btn', 'Copy Evidence');
      copyEvBtn.type = 'button';
      copyEvBtn.addEventListener('click', function () {
        var runPanel = modal.querySelector('#pnq-roce-run');
        var evText = runPanel ? runPanel.innerText.trim() : '';
        copyText(evText || modal.innerText.slice(0, 4000), copyEvBtn);
      });

      bar.append(inp, copyInvBtn, copyEvBtn);
      summary.parentNode.insertBefore(bar, body || summary.nextSibling);

      var invEl = modal.querySelector('#pnq-roce-inventory');
      if (invEl) {
        var invTimer = 0;
        new MutationObserver(function () {
          if (invTimer) return;
          invTimer = setTimeout(function () { invTimer = 0; applyInvFilter(); }, 80);
        }).observe(invEl, { childList: true, subtree: true });
      }
    }
  }

  function enhanceAll() {
    var ns = document.querySelector('.pnq-ns-panel');
    if (ns) enhanceNodeResourceGraph(ns);

    var ai = document.getElementById('pnq-ai-panel');
    if (ai) enhanceAiBuilder(ai);

    var lt = document.querySelector('.pnq-lt-panel');
    if (lt) enhanceLabTasksPanel(lt);

    var psBar = document.querySelector('.pnq-sim-bar');
    if (psBar) enhancePktsimBar(psBar);

    var psEv = document.querySelector('.pnq-sim-events');
    if (psEv) enhancePktsimEvents(psEv);

    var psPkt = document.querySelector('.pnq-sim-packet');
    if (psPkt) enhancePktsimPacket(psPkt);

    var sa = document.querySelector('.pnq-sa-panel');
    if (sa) attachTopClampObserver(sa);

    var ne = document.getElementById('pnq-netem-panel');
    if (ne) enhanceNetemPanel(ne);

    var rc = document.getElementById('pnq-roce-modal');
    if (rc) enhanceRoceModal(rc);
  }

  // Capture-phase Escape handler so #pnq-ps-probe-drawer closes BEFORE pktsim intercepts Escape
  window.addEventListener('keydown', function (e) {
    if (e.key !== 'Escape') return;
    var psDrawer = document.getElementById('pnq-ps-probe-drawer');
    if (psDrawer && !psDrawer.hidden) {
      w4State.open = false;
      psDrawer.hidden = true;
      var pb = document.getElementById('pnq-ps-probe-btn');
      if (pb) pb.classList.remove('pnq-np-btn--on');
      e.preventDefault();
      e.stopPropagation();
    }
  }, true);

  // Global Escape-to-close handler for open native panels
  document.addEventListener('keydown', function (e) {
    if (e.key !== 'Escape' || e.defaultPrevented) return;
    var active = document.activeElement;
    if (active && /^(INPUT|TEXTAREA|SELECT)$/.test(active.tagName) && !active.classList.contains('pnq-np-input')) {
      return;
    }
    var candidates = [
      { sel: '#pnq-roce-modal:not([hidden])', btn: '.pnq-roce-minimize' },
      { sel: '#pnq-nh-panel', isVisible: function (el) { return el.style.display !== 'none'; }, btn: '.pnq-nh-iconbtn[aria-label="Close"]' },
      { sel: '.pnq-lt-panel', btn: '.pnq-lt-icon-btn[aria-label="Close"]' },
      { sel: '#pnq-netem-panel', btn: 'button.close' },
      { sel: '#pnq-ai-panel', isVisible: function (el) { return el.style.display !== 'none'; }, btn: 'header .x' },
      { sel: '.pnq-sa-panel', btn: '.pnq-sa-x' },
      { sel: '.pnq-ns-panel', btn: '.pnq-ns-x' }
    ];
    for (var i = 0; i < candidates.length; i++) {
      var c = candidates[i];
      var el = document.querySelector(c.sel);
      if (!el) continue;
      if (c.isVisible && !c.isVisible(el)) continue;
      var closeBtn = el.querySelector(c.btn);
      if (closeBtn) {
        closeBtn.click();
        e.preventDefault();
        return;
      }
    }
  });

  if (window.__pnqEnhBus && typeof window.__pnqEnhBus.subscribe === 'function') {
    window.__pnqEnhBus.subscribe(enhanceAll);
    enhanceAll();
  }

  window.__pnqNativePanels = {
    version: '1.2.0',
    enhanceAll: enhanceAll,
    topMin: TOP_MIN,
    getWave4State: function () { return w4State; },
    openOwnPackets: function () {
      var drawer = ensurePktsimProbeDrawer();
      w4State.open = true;
      drawer.hidden = false;
      positionProbeDrawer(drawer);
      var b = document.getElementById('pnq-ps-probe-btn');
      if (b) b.classList.add('pnq-np-btn--on');
      return w4LoadTargets(drawer);
    },
    sendProbe: function () {
      var drawer = document.getElementById('pnq-ps-probe-drawer');
      return drawer ? w4SendProbe(drawer) : Promise.resolve(null);
    },
    toggleChallenge: function (on) {
      var lt = document.querySelector('.pnq-lt-panel');
      if (!lt) return false;
      w4State.challenge = (on != null) ? !!on : !w4State.challenge;
      var b = lt.querySelector('#pnq-w4-chal-toggle');
      if (b) b.classList.toggle('pnq-np-btn--on', w4State.challenge);
      w4ApplyChallengeMasks(lt);
      return w4State.challenge;
    }
  };
})();
