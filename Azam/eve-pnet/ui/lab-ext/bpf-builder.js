// GAP-05: Kernel cBPF Traffic Filters (PPS rate telemetry, per-filter Stop, satellite-aware UI)
import { apiJSON, createModal } from '/ext/loader.js?v=evepnet201';

const BPF_BADGE_CLASS = 'ep-bpf-canvas-badge';
let canvasOverlayTimer = 0;
let canvasPollInFlight = false;
let modalOpenCount = 0;
let lastBPFItems = [];
let lastTapLinkMap = new Map();
let badgeReflowRaf = 0;
let badgeListenersBound = false;

function scheduleBadgeReflow() {
  if (!lastBPFItems.length || badgeReflowRaf) return;
  badgeReflowRaf = requestAnimationFrame(() => {
    badgeReflowRaf = 0;
    if (lastBPFItems.length) applyBPFCanvasOverlays(lastBPFItems, lastTapLinkMap);
  });
}

function setBadgeReflowListeners(on) {
  if (on && !badgeListenersBound) {
    badgeListenersBound = true;
    window.addEventListener('resize', scheduleBadgeReflow, { passive: true });
    window.addEventListener('wheel', scheduleBadgeReflow, { passive: true, capture: true });
    window.addEventListener('pointerup', scheduleBadgeReflow, { passive: true, capture: true });
  } else if (!on && badgeListenersBound) {
    badgeListenersBound = false;
    window.removeEventListener('resize', scheduleBadgeReflow);
    window.removeEventListener('wheel', scheduleBadgeReflow, true);
    window.removeEventListener('pointerup', scheduleBadgeReflow, true);
    if (badgeReflowRaf) { cancelAnimationFrame(badgeReflowRaf); badgeReflowRaf = 0; }
  }
}

function stopBPFCanvasWatcher() {
  if (canvasOverlayTimer) { clearInterval(canvasOverlayTimer); canvasOverlayTimer = 0; }
  setBadgeReflowListeners(false);
}

function clearBPFCanvasOverlays() {
  document.querySelectorAll('.svelte-flow__edge.ep-bpf-active').forEach((ed) => {
    ed.classList.remove('ep-bpf-active');
    ed.style.removeProperty('--ep-bpf-col');
  });
  document.querySelectorAll('.' + BPF_BADGE_CLASS).forEach((el) => el.remove());
}

export function applyBPFCanvasOverlays(items, tapMap = lastTapLinkMap) {
  clearBPFCanvasOverlays();
  if (!Array.isArray(items) || !items.length) {
    lastBPFItems = [];
    stopBPFCanvasWatcher();
    return;
  }
  lastBPFItems = items;
  setBadgeReflowListeners(true);
  const byEdge = new Map();
  for (const f of items) {
    const tap = String(f.interface || f.link_key || '').trim();
    const meta = tapMap.get(tap);
    if (!meta || !meta.edgeId) continue;
    const prev = byEdge.get(meta.edgeId);
    const col = /^#[0-9a-fA-F]{6}$/.test(f.color || '') ? f.color : '#38bdf8';
    const pkts = Number(f.packets || 0);
    if (!prev || pkts >= prev.pkts) {
      byEdge.set(meta.edgeId, { col, pkts, expr: String(f.expression || '').slice(0, 18) });
    }
  }
  for (const [edgeId, info] of byEdge.entries()) {
    const ed = document.querySelector(`.svelte-flow__edge[data-id="${CSS.escape(edgeId)}"]`);
    if (!ed) continue;
    ed.classList.add('ep-bpf-active');
    ed.style.setProperty('--ep-bpf-col', info.col);
    const p = ed.querySelector('path.svelte-flow__edge-path') || ed.querySelector('path');
    if (p && p.getTotalLength && p.getPointAtLength && p.getScreenCTM) {
      const len = p.getTotalLength();
      const ctm = p.getScreenCTM();
      if (len > 4 && ctm) {
        const mid = p.getPointAtLength(len / 2);
        const mx = mid.x * ctm.a + mid.y * ctm.c + ctm.e;
        const my = mid.x * ctm.b + mid.y * ctm.d + ctm.f;
        const badge = document.createElement('div');
        badge.className = BPF_BADGE_CLASS;
        badge.style.setProperty('--ep-bpf-col', info.col);
        badge.style.left = `${Math.round(mx)}px`;
        badge.style.top = `${Math.round(my)}px`;
        badge.textContent = `${info.expr || 'BPF'} · ${info.pkts}`;
        document.body.appendChild(badge);
      }
    }
  }
}

function ensureBPFCanvasWatcher() {
  if (canvasOverlayTimer) return;
  canvasOverlayTimer = setInterval(async () => {
    // Modal has its own poll loop while open; skip background poll (and hidden tabs).
    if (document.hidden || modalOpenCount > 0 || canvasPollInFlight) return;
    canvasPollInFlight = true;
    try {
      const resp = await apiJSON('/api/ext/bpf/poll');
      applyBPFCanvasOverlays((resp && resp.data) || [], lastTapLinkMap);
    } catch (_) {
      stopBPFCanvasWatcher();
    } finally {
      canvasPollInFlight = false;
    }
  }, 1500);
}

export async function openBPFFiltersModal(opts = {}) {
  const { backdrop, body, close } = createModal('Kernel cBPF Wire Counters & Color Filters');
  modalOpenCount++;
  let modalClosed = false;
  const markClosed = () => {
    if (modalClosed) return;
    modalClosed = true;
    modalOpenCount = Math.max(0, modalOpenCount - 1);
  };
  const card = document.createElement('div');
  card.className = 'ep-card';
  card.innerHTML = `
    <div class="ep-grid ep-grid-2">
      <div><label>Target Interface / Link</label><select id="ep-bpf-if" class="ep-select"></select></div>
      <div><label>BPF Filter Expression</label><input id="ep-bpf-expr" class="ep-input" placeholder="e.g. tcp port 179 or icmp"></div>
      <div><label>Highlight Color</label><input id="ep-bpf-color" type="color" value="#38bdf8" style="height:30px;width:72px"></div>
      <div><label>Auto-Expire Timeout (ms)</label><input id="ep-bpf-to" class="ep-input" type="number" min="1000" max="300000" value="60000"></div>
    </div>
    <div class="ep-row" style="margin-top:8px">
      <button class="ep-btn ep-preset" data-expr="icmp">ICMP</button>
      <button class="ep-btn ep-preset" data-expr="tcp port 179">BGP (179)</button>
      <button class="ep-btn ep-preset" data-expr="proto 89">OSPF (89)</button>
      <button class="ep-btn ep-preset" data-expr="udp port 500 or udp port 4500">IPsec</button>
      <button class="ep-btn ep-preset" data-expr="arp">ARP</button>
      <button class="ep-btn ep-preset" data-expr="vlan">802.1Q VLAN</button>
    </div>
    <div class="ep-row" style="margin-top:10px">
      <button id="ep-bpf-start" class="ep-btn ep-btn-primary">Attach Kernel BPF Filter</button>
      <button id="ep-bpf-stopall" class="ep-btn ep-btn-danger">Stop All Filters</button>
      <button id="ep-bpf-proto" class="ep-btn">Open Protocol Inspector</button>
    </div>
    <div id="ep-bpf-msg" class="ep-status-note"></div>
    <div id="ep-bpf-list" style="margin-top:10px"></div>
  `;
  body.appendChild(card);

  const msgEl = card.querySelector('#ep-bpf-msg');
  const listEl = card.querySelector('#ep-bpf-list');
  const prevSamples = new Map();

  const populateIfaces = async () => {
    const sel = card.querySelector('#ep-bpf-if');
    sel.innerHTML = '';
    const seen = new Set();
    const addOpt = (val, label, disabled = false) => {
      if (!val || seen.has(val)) return;
      seen.add(val);
      const o = document.createElement('option');
      o.value = val;
      o.textContent = label;
      if (disabled) o.disabled = true;
      sel.appendChild(o);
    };

    const initIface = opts.iface || opts.prefillIface || '';
    if (initIface) {
      addOpt(initIface, opts.label || initIface);
    }
    try {
      const top = await apiJSON('/api/labs/session/topology').catch(() => null);
      const nodes = (top && top.data && top.data.nodes) || {};
      const links = (top && top.data && top.data.links) || {};
      const tapMap = new Map();
      const edgeByNodeIf = new Map();
      const nodesByNetId = new Map();
      for (const [edgeId, lk] of Object.entries(links)) {
        if (!lk) continue;
        const sId = String(lk.source ?? '');
        const dId = String(lk.target ?? '');
        const netId = String(lk.network_id ?? lk.netId ?? lk.net_id ?? edgeId.replace(/^net/, '') ?? '');
        if (sId && lk.srcIfId != null) edgeByNodeIf.set(`${sId}:${lk.srcIfId}`, { edgeId, src: sId, dst: dId, netid: netId });
        if (dId && lk.dstIfId != null) edgeByNodeIf.set(`${dId}:${lk.dstIfId}`, { edgeId, src: sId, dst: dId, netid: netId });
      }
      // Build net_id -> [nodeId...] index from node interfaces so peer resolution works even when top.data.links is empty.
      for (const [nid, n] of Object.entries(nodes)) {
        const eths = (n.ethernets || n.interfaces || {});
        for (const ifObj of Object.values(eths)) {
          const netId = ifObj && ifObj.network_id != null ? String(ifObj.network_id) : '';
          if (!netId || netId === '0') continue;
          if (!nodesByNetId.has(netId)) nodesByNetId.set(netId, []);
          const arr = nodesByNetId.get(netId);
          if (!arr.includes(String(nid))) arr.push(String(nid));
        }
      }
      for (const [nid, n] of Object.entries(nodes)) {
        const satHost = Number(n.cluster_host || 0);
        const nodeSess = Number(n.session || 0);
        const eths = (n.ethernets || n.interfaces || {});
        for (const [ifKey, ifObj] of Object.entries(eths)) {
          const rawId = (ifObj && ifObj.id != null) ? ifObj.id : String(ifKey).replace(/[^0-9]/g, '');
          const idx = String(rawId !== '' ? rawId : '0');
          const tap = nodeSess > 0 ? `vunl${nodeSess}_${idx}` : `unstarted_${nid}_${idx}`;
          const edgeMeta = edgeByNodeIf.get(`${nid}:${idx}`) || null;
          if (edgeMeta) {
            tapMap.set(tap, edgeMeta);
          } else if (ifObj && ifObj.network_id) {
            const netIdStr = String(ifObj.network_id);
            const peers = nodesByNetId.get(netIdStr) || [];
            // Only infer a peer automatically on point-to-point links; multi-node bridges are ambiguous.
            const dstPeer = peers.length === 2 ? (peers.find((p) => p !== String(nid)) || '') : '';
            const nidEdge = Object.entries(links).find(([, lk]) => lk && String(lk.network_id ?? lk.netId ?? '') === netIdStr);
            if (nidEdge) {
              tapMap.set(tap, { edgeId: nidEdge[0], src: String(nidEdge[1].source ?? nid), dst: String(nidEdge[1].target ?? dstPeer), netid: netIdStr });
            } else {
              tapMap.set(tap, { edgeId: `net${netIdStr}`, src: String(nid), dst: dstPeer, netid: netIdStr });
            }
          }
          const ifaceName = (ifObj && ifObj.name) || ('eth' + idx);
          if (satHost !== 0) {
            addOpt(tap, `${n.name || ('R' + nid)} ${ifaceName} (Satellite host #${satHost} — use Link HUD Cap)`, true);
          } else if (nodeSess <= 0 || Number(n.status || 0) === 0) {
            addOpt(tap, `${n.name || ('R' + nid)} ${ifaceName} (Stopped — start node first)`, true);
          } else {
            addOpt(tap, `${n.name || ('R' + nid)} ${ifaceName} (${tap})`);
          }
        }
      }
      lastTapLinkMap = tapMap;
    } catch (_) {}
    if (!sel.options.length) {
      const ph = document.createElement('option');
      ph.value = '';
      ph.textContent = 'No interfaces found — start a node first';
      ph.disabled = true;
      ph.selected = true;
      sel.appendChild(ph);
    } else if (!initIface && ![...sel.options].some((o) => !o.disabled)) {
      const ph = document.createElement('option');
      ph.value = '';
      ph.textContent = 'No running local links — start a node first';
      ph.disabled = true;
      ph.selected = true;
      sel.insertBefore(ph, sel.firstChild);
    }
    if (initIface) sel.value = initIface;
  };
  await populateIfaces();

  card.querySelectorAll('.ep-preset').forEach((b) => {
    b.onclick = () => { card.querySelector('#ep-bpf-expr').value = b.dataset.expr; };
  });

  const renderFilters = (items) => {
    listEl.innerHTML = '';
    const now = Date.now();
    if (!Array.isArray(items) || !items.length) {
      const empty = document.createElement('div');
      empty.className = 'ep-status-note';
      empty.textContent = 'No active kernel BPF filters on this lab.';
      listEl.appendChild(empty);
      return;
    }

    for (const f of items) {
      const prev = prevSamples.get(f.id);
      let ppsText = '0 pps';
      if (prev && now > prev.ts && f.packets >= prev.packets) {
        const pps = ((f.packets - prev.packets) * 1000) / (now - prev.ts);
        ppsText = `${pps >= 10 ? pps.toFixed(0) : pps.toFixed(1)} pps`;
      }
      prevSamples.set(f.id, { packets: f.packets || 0, ts: now });

      const row = document.createElement('div');
      row.className = 'ep-bpf-row';
      const swatch = document.createElement('span');
      swatch.className = 'ep-bpf-swatch';
      swatch.style.background = /^#[0-9a-fA-F]{6}$/.test(f.color || '') ? f.color : '#38bdf8';

      const info = document.createElement('div');
      info.className = 'ep-bpf-meta';
      const topLine = document.createElement('strong');
      topLine.textContent = `${f.interface || f.link_key || '-'}  ·  ${f.expression || ''}`;
      const subLine = document.createElement('div');
      subLine.className = 'ep-status-note';
      const ttl = f.expires_at ? Math.max(0, Math.round((new Date(f.expires_at).getTime() - now) / 1000)) : 0;
      const drops = Number(f.drops || 0);
      if (drops > 0) ppsText += ` · ⚠ ${drops} drops`;
      subLine.textContent = `${f.packets || 0} pkts · ${ppsText} · expires in ${ttl}s`;
      info.append(topLine, subLine);

      const stopBtn = document.createElement('button');
      stopBtn.type = 'button';
      stopBtn.className = 'ep-btn ep-btn-danger';
      stopBtn.textContent = 'Stop';
      stopBtn.onclick = async () => {
        try {
          await apiJSON('/api/ext/bpf/stop', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ id: f.id }),
          });
          prevSamples.delete(f.id);
          await poll();
        } catch (e) {
          subLine.textContent = 'Stop error: ' + (e.message || e);
        }
      };

      row.append(swatch, info, stopBtn);
      listEl.appendChild(row);
    }
  };

  let pollInFlight = false;
  const poll = async () => {
    if (pollInFlight) return;
    pollInFlight = true;
    try {
      const resp = await apiJSON('/api/ext/bpf/poll');
      const items = (resp && resp.data) || [];
      renderFilters(items);
      applyBPFCanvasOverlays(items, lastTapLinkMap);
      if (items.length > 0) ensureBPFCanvasWatcher();
    } catch (e) {
      msgEl.textContent = 'Poll error: ' + e.message;
    } finally {
      pollInFlight = false;
    }
  };

  card.querySelector('#ep-bpf-start').onclick = async () => {
    msgEl.textContent = '';
    try {
      const sel = card.querySelector('#ep-bpf-if');
      const selOpt = sel.selectedOptions[0];
      if (!sel.value.trim() || (selOpt && selOpt.disabled)) {
        const lbl = (selOpt && selOpt.textContent) || '';
        msgEl.textContent = /Satellite/i.test(lbl)
          ? 'Satellite links must be captured via Link Hover HUD [Cap] or Wireshark.'
          : 'Start a local node first before attaching a kernel BPF filter.';
        return;
      }
      const expr = card.querySelector('#ep-bpf-expr').value.trim();
      if (!expr) {
        msgEl.textContent = 'Enter a BPF filter expression or click a preset above (e.g. ICMP, BGP, OSPF).';
        return;
      }
      await apiJSON('/api/ext/bpf/start', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          interface: sel.value.trim(),
          link_key: sel.value.trim(),
          expression: expr,
          color: card.querySelector('#ep-bpf-color').value,
          timeout_ms: Number(card.querySelector('#ep-bpf-to').value) || 60000,
        }),
      });
      await poll();
    } catch (e) {
      msgEl.textContent = 'Error: ' + e.message;
    }
  };

  card.querySelector('#ep-bpf-stopall').onclick = async () => {
    try {
      await apiJSON('/api/ext/bpf/stop', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}' });
      prevSamples.clear();
      await poll();
    } catch (e) {
      msgEl.textContent = 'Error: ' + e.message;
    }
  };

  card.querySelector('#ep-bpf-proto').onclick = () => {
    const sel = card.querySelector('#ep-bpf-if');
    const tap = sel ? sel.value.trim() : '';
    const meta = lastTapLinkMap.get(tap);
    if (meta && meta.src && meta.dst) {
      const a = document.createElement('a');
      a.className = 'action-protoinspect';
      a.href = 'javascript:void(0)';
      a.setAttribute('data-src', meta.src);
      a.setAttribute('data-dst', meta.dst);
      if (meta.netid) a.setAttribute('data-netid', meta.netid);
      a.style.display = 'none';
      document.body.appendChild(a);
      a.dispatchEvent(new MouseEvent('click', { bubbles: true, cancelable: true }));
      setTimeout(() => { if (a.parentNode) a.remove(); }, 2000);
      if (typeof close === 'function') close();
      markClosed();
      return;
    }
    msgEl.textContent = 'Select a connected node-to-node link above, or right-click any link cable and choose "Protocol Inspector".';
  };

  await poll();
  const timer = setInterval(() => {
    if (!document.body.contains(backdrop)) { clearInterval(timer); markClosed(); return; }
    if (document.hidden) return;
    poll();
  }, 1500);
}
