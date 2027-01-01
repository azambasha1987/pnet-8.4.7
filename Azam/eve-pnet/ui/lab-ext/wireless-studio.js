// Wireless Studio 2.0 overlay modal (walls, heatmap, antennas, width/6GHz/DFS, .rftrace, truth divergence)
import { apiJSON, createModal } from '/ext/loader.js?v=evepnet201';

const WALL_PRESETS = {
  glass: 2,
  drywall: 3,
  wood: 4,
  brick: 8,
  concrete: 12,
  metal: 20,
};

function el(tag, cls, text) {
  const n = document.createElement(tag);
  if (cls) n.className = cls;
  if (text !== undefined) n.textContent = text;
  return n;
}

function noiseFloorPreview(refDbm, widthMHz) {
  const w = Number(widthMHz) || 20;
  return (Number(refDbm || -95) + 10 * Math.log10(w / 20)).toFixed(2);
}

async function detectSessionID() {
  try {
    const r = await apiJSON('/api/labs/session/info');
    if (r && r.data && (r.data.session || r.data.id)) {
      return String(r.data.session || r.data.id);
    }
  } catch (_) {}
  const q = new URLSearchParams(location.search);
  return q.get('session_id') || '1';
}

function rssiColor(rssi) {
  if (rssi >= -55) return 'rgba(34,197,94,0.58)';
  if (rssi >= -67) return 'rgba(132,204,22,0.52)';
  if (rssi >= -75) return 'rgba(234,179,8,0.48)';
  if (rssi >= -85) return 'rgba(249,115,22,0.44)';
  return 'rgba(239,68,68,0.34)';
}

function deauthCutoffDbm(model) {
  if (model && typeof model.deauth_threshold_dbm === 'number' && Number.isFinite(model.deauth_threshold_dbm)) {
    return model.deauth_threshold_dbm;
  }
  return Number(model?.rx_sensitivity_dbm ?? -85) - 5;
}

function drawHeatmap(canvas, cells, obstacles, overrides, model) {
  const ctx = canvas.getContext('2d');
  const W = canvas.width;
  const H = canvas.height;
  ctx.clearRect(0, 0, W, H);
  ctx.fillStyle = '#0b1120';
  ctx.fillRect(0, 0, W, H);

  const sx = W / 1000;
  const sy = H / 600;
  const deauthThr = deauthCutoffDbm(model);

  if (Array.isArray(cells) && cells.length > 0) {
    const cw = Math.max(8, 40 * sx);
    const ch = Math.max(8, 40 * sy);
    for (const c of cells) {
      ctx.fillStyle = rssiColor(c.rssi_dbm ?? c.rssi ?? -120);
      ctx.fillRect(c.x * sx - cw / 2, c.y * sy - ch / 2, cw, ch);
    }
    // Draw subtle dashed free-space disconnect-radius ring around each AP peak cell (RangeDeauth cutoff).
    const apPeaks = new Map();
    for (const c of cells) {
      if (!c.best_ap) continue;
      const rssi = c.rssi_dbm ?? c.rssi ?? -120;
      const cur = apPeaks.get(c.best_ap);
      if (!cur || rssi > cur.rssi) apPeaks.set(c.best_ap, { x: c.x, y: c.y, rssi });
    }
    const txDefault = Number(model?.tx_dbm_ap ?? 20);
    const pl0 = Number(model?.pl0_db ?? 40);
    const nExp = Number(model?.path_loss_exp_n ?? 2.8) || 2.8;
    const mPerPx = Number(model?.m_per_px ?? 0.07) || 0.07;
    ctx.save();
    ctx.setLineDash([6, 4]);
    ctx.strokeStyle = 'rgba(248, 113, 113, 0.85)';
    ctx.lineWidth = 1.5;
    let offCanvasPx = 0;
    for (const [apId, pk] of apPeaks.entries()) {
      const ov = (overrides && overrides[apId]) || {};
      const tx = Number(ov.tx_dbm || txDefault) + Number(ov.antenna_gain_dbi || 0);
      const distM = Math.pow(10, (tx - pl0 - deauthThr) / (10 * nExp));
      const rPx = distM / mPerPx;
      if (pk.x - rPx < 0 || pk.x + rPx > 1000 || pk.y - rPx < 0 || pk.y + rPx > 600) {
        if (rPx > offCanvasPx) offCanvasPx = rPx;
      }
      ctx.beginPath();
      ctx.ellipse(pk.x * sx, pk.y * sy, Math.max(4, rPx * sx), Math.max(4, rPx * sy), 0, 0, Math.PI * 2);
      ctx.stroke();
      // Draw directional sector antenna arrow when beamwidth < 360 deg.
      const _wsAccent = (getComputedStyle(document.documentElement).getPropertyValue('--pnq-accent') || '').trim() || '#38bdf8';
      if (ov.beamwidth_deg > 0 && ov.beamwidth_deg < 360) {
        const rad = (Number(ov.azimuth_deg || 0) * Math.PI) / 180;
        const ax = pk.x * sx + Math.cos(rad) * 28;
        const ay = pk.y * sy + Math.sin(rad) * 28;
        ctx.save();
        ctx.setLineDash([]);
        ctx.strokeStyle = _wsAccent;
        ctx.lineWidth = 2.5;
        ctx.beginPath();
        ctx.moveTo(pk.x * sx, pk.y * sy);
        ctx.lineTo(ax, ay);
        ctx.stroke();
        ctx.fillStyle = _wsAccent;
        ctx.beginPath();
        ctx.arc(ax, ay, 3.5, 0, Math.PI * 2);
        ctx.fill();
        ctx.restore();
      }
    }
    ctx.restore();
    drawHeatmap._offCanvasPx = offCanvasPx;
  } else {
    drawHeatmap._offCanvasPx = 0;
    ctx.fillStyle = '#94a3b8';
    ctx.font = '12px sans-serif';
    ctx.fillText('Move an AP node or click Refresh Heatmap once AP positions exist.', 18, H / 2);
  }

  // Draw walls/obstacles
  const _wsWallAccent = (getComputedStyle(document.documentElement).getPropertyValue('--pnq-accent') || '').trim() || '#38bdf8';
  for (const o of (obstacles || [])) {
    ctx.strokeStyle = o.kind === 'metal' ? '#e2e8f0' : o.kind === 'concrete' ? '#94a3b8' : _wsWallAccent;
    ctx.lineWidth = Math.max(2, Math.min(6, (o.loss_db || 3) / 3));
    ctx.beginPath();
    ctx.moveTo(o.x1 * sx, o.y1 * sy);
    ctx.lineTo(o.x2 * sx, o.y2 * sy);
    ctx.stroke();
    ctx.fillStyle = '#f8fafc';
    ctx.font = '10px monospace';
    ctx.fillText(`${o.kind} (-${o.loss_db}dB)`, ((o.x1 + o.x2) / 2) * sx + 4, ((o.y1 + o.y2) / 2) * sy - 4);
  }

  // Legend note for directional antenna overrides & disconnect-radius ring
  const dirCount = Object.values(overrides || {}).filter((ov) => ov.beamwidth_deg > 0 && ov.beamwidth_deg < 360).length;
  const offHint = drawHeatmap._offCanvasPx > 0 ? ` (off-canvas ~${Math.round(drawHeatmap._offCanvasPx)} px)` : '';
  const legendText = `Walls: ${(obstacles || []).length} | Directional APs: ${dirCount} | Dashed = Deauth ≤ ${deauthThr} dBm${offHint}`;
  ctx.font = '11px monospace';
  const tw = Math.min(W - 16, ctx.measureText(legendText).width + 14);
  ctx.fillStyle = 'rgba(15,23,42,0.82)';
  ctx.fillRect(8, 8, tw, 22);
  ctx.fillStyle = '#e2e8f0';
  ctx.fillText(legendText, 14, 23);
}

export async function openWirelessStudioModal() {
  const sid = await detectSessionID();
  const { modal, body } = createModal(`Wireless Studio 2.0 — Session ${sid}`);
  modal.style.maxWidth = '960px';
  modal.style.width = '94vw';

  const status = el('div', '', 'Loading RF model…');
  status.style.fontSize = '12px';
  status.style.marginBottom = '8px';
  body.appendChild(status);

  let model;
  try {
    const res = await apiJSON(`/api/v2/wireless/path-loss-model/${encodeURIComponent(sid)}`);
    model = (res && res.data) || {};
  } catch (e) {
    status.textContent = `Could not load RF model: ${e.message}`;
    return;
  }
  model.obstacles = model.obstacles || [];
  model.per_node_overrides = model.per_node_overrides || {};

  // --- Controls Grid ---
  const ctrl = el('div', '');
  ctrl.style.display = 'grid';
  ctrl.style.gridTemplateColumns = 'repeat(auto-fit, minmax(150px, 1fr))';
  ctrl.style.gap = '8px';
  ctrl.style.marginBottom = '10px';

  const mkField = (label, node) => {
    const wrap = el('label', '');
    wrap.style.display = 'flex';
    wrap.style.flexDirection = 'column';
    wrap.style.fontSize = '11px';
    wrap.style.gap = '3px';
    wrap.append(el('span', '', label), node);
    return wrap;
  };

  const bandSel = el('select', 'ep-input');
  ['2.4', '5', '6'].forEach((b) => {
    const o = el('option', '', `${b} GHz`);
    o.value = b;
    if (String(model.band) === b) o.selected = true;
    bandSel.appendChild(o);
  });

  const widthSel = el('select', 'ep-input');
  [20, 40, 80, 160].forEach((w) => {
    const o = el('option', '', `${w} MHz`);
    o.value = String(w);
    if (Number(model.channel_width_mhz) === w) o.selected = true;
    widthSel.appendChild(o);
  });

  const nInp = el('input', 'ep-input');
  nInp.type = 'number'; nInp.step = '0.1'; nInp.value = String(model.path_loss_exp_n ?? 2.8);

  const txInp = el('input', 'ep-input');
  txInp.type = 'number'; txInp.step = '0.5'; txInp.value = String(model.tx_dbm_ap ?? 20);

  const pscChk = el('input', '');
  pscChk.type = 'checkbox'; pscChk.checked = Boolean(model.psc_only);
  const dfsChk = el('input', '');
  dfsChk.type = 'checkbox'; dfsChk.checked = model.dfs_enabled !== false;

  const noiseLbl = el('div', 'ep-input', `${noiseFloorPreview(model.thermal_noise_ref_20mhz_dbm, widthSel.value)} dBm`);
  noiseLbl.style.fontFamily = 'monospace';
  widthSel.onchange = () => {
    noiseLbl.textContent = `${noiseFloorPreview(model.thermal_noise_ref_20mhz_dbm, widthSel.value)} dBm`;
  };

  const mkCheck = (label, node) => {
    const wrap = el('label', '');
    wrap.style.display = 'flex';
    wrap.style.flexDirection = 'row';
    wrap.style.alignItems = 'center';
    wrap.style.fontSize = '11px';
    wrap.style.gap = '6px';
    wrap.style.paddingTop = '16px';
    wrap.style.cursor = 'pointer';
    node.style.margin = '0';
    wrap.append(node, el('span', '', label));
    return wrap;
  };

  ctrl.append(
    mkField('Band', bandSel),
    mkField('Channel Width', widthSel),
    mkField('Effective Noise Floor (+3dB/2×)', noiseLbl),
    mkField('Path Loss Exp (n)', nInp),
    mkField('AP TX Power (dBm)', txInp),
    mkCheck('6 GHz PSC Only', pscChk),
    mkCheck('5 GHz DFS Allowed', dfsChk),
  );
  body.appendChild(ctrl);

  // --- Heatmap Canvas ---
  const canvas = el('canvas', '');
  canvas.width = 760;
  canvas.height = 300;
  canvas.style.width = '100%';
  canvas.style.borderRadius = '8px';
  canvas.style.border = '1px solid var(--ep-border)';
  canvas.style.marginBottom = '10px';
  body.appendChild(canvas);

  // --- Wall Preset Quick Bar ---
  const wallRow = el('div', 'ep-row');
  wallRow.style.flexWrap = 'wrap';
  wallRow.style.gap = '6px';
  wallRow.style.marginBottom = '10px';
  const kindSel = el('select', 'ep-input');
  kindSel.style.width = 'auto';
  kindSel.style.minWidth = '150px';
  Object.entries(WALL_PRESETS).forEach(([k, db]) => {
    const o = el('option', '', `${k} (-${db} dB)`);
    o.value = k;
    kindSel.appendChild(o);
  });
  const addWallBtn = el('button', 'ep-btn', 'Add Wall');
  const clearWallsBtn = el('button', 'ep-btn', 'Clear Walls');
  const saveModelBtn = el('button', 'ep-btn ep-btn-primary', 'Save & Hot-Reload RF Model');
  const refreshBtn = el('button', 'ep-btn', 'Refresh Heatmap & Links');
  const jobsBtn = el('button', 'ep-btn', 'CLI Jobs');
  wallRow.append(kindSel, addWallBtn, clearWallsBtn, saveModelBtn, refreshBtn, jobsBtn);
  body.appendChild(wallRow);

  // --- Deterministic .rftrace Record/Replay + Instant Move ---
  const traceRow = el('div', 'ep-row');
  traceRow.style.flexWrap = 'wrap';
  traceRow.style.gap = '6px';
  traceRow.style.marginBottom = '10px';
  const moveNodeInp = el('input', 'ep-input'); moveNodeInp.placeholder = 'node_id (e.g. sta1)'; moveNodeInp.style.width = '120px';
  const moveXInp = el('input', 'ep-input'); moveXInp.type = 'number'; moveXInp.placeholder = 'x'; moveXInp.value = '250'; moveXInp.style.width = '70px';
  const moveYInp = el('input', 'ep-input'); moveYInp.type = 'number'; moveYInp.placeholder = 'y'; moveYInp.value = '180'; moveYInp.style.width = '70px';
  const moveBtn = el('button', 'ep-btn', 'Move Node');
  const recBtn = el('button', 'ep-btn', 'Record .rftrace');
  const stopBtn = el('button', 'ep-btn', 'Stop .rftrace');
  const replayBtn = el('button', 'ep-btn', 'Replay Last');
  const truthBtn = el('button', 'ep-btn', 'Poll Truth');
  const autoLbl = el('label', '');
  autoLbl.style.display = 'inline-flex';
  autoLbl.style.alignItems = 'center';
  autoLbl.style.gap = '4px';
  autoLbl.style.fontSize = '11px';
  autoLbl.style.cursor = 'pointer';
  const autoChk = el('input', '');
  autoChk.type = 'checkbox';
  autoChk.style.margin = '0';
  const autoSec = el('input', 'ep-input');
  autoSec.type = 'number';
  autoSec.min = '5';
  autoSec.max = '300';
  autoSec.value = '30';
  autoSec.title = 'Auto-poll interval (5–300s)';
  autoSec.style.width = '58px';
  autoLbl.append(autoChk, el('span', '', 'Auto-Poll (s)'), autoSec);
  traceRow.append(moveNodeInp, moveXInp, moveYInp, moveBtn, recBtn, stopBtn, replayBtn, truthBtn, autoLbl);
  body.appendChild(traceRow);

  // --- Links + Divergence Table, Roam Events & Persisted CLI Jobs ---
  const linksWrap = el('div', '');
  const eventsWrap = el('pre', 'ep-code', 'No roam events yet.');
  eventsWrap.style.maxHeight = '140px';
  eventsWrap.style.overflow = 'auto';
  eventsWrap.style.fontSize = '11px';
  const jobsWrap = el('div', '');
  jobsWrap.style.marginTop = '6px';
  body.append(el('h4', '', 'Live AP↔STA Links & Truth Divergence'), linksWrap, el('h4', '', 'Roam / Auth Events Timeline'), eventsWrap, el('h4', '', 'Persisted Async CLI Jobs'), jobsWrap);

  let lastScenarioID = '';

  const refreshJobs = async () => {
    jobsWrap.innerHTML = '';
    try {
      const jr = await apiJSON(`/api/v2/jobs?session_id=${encodeURIComponent(sid)}&limit=15`);
      const jobs = (jr && jr.data) || [];
      if (!jobs.length) {
        jobsWrap.appendChild(el('p', '', 'No persisted CLI jobs for this session.'));
        return;
      }
      const tbl = el('table', 'ep-table');
      tbl.style.width = '100%';
      tbl.style.borderCollapse = 'collapse';
      tbl.style.fontSize = '11px';
      const hr = el('tr');
      ['Job ID', 'Node', 'Driver', 'Status', 'Results', 'Error'].forEach((h) => {
        const th = el('th', '', h);
        th.style.textAlign = 'left';
        th.style.padding = '4px 8px';
        th.style.borderBottom = '1px solid var(--ep-border)';
        hr.appendChild(th);
      });
      tbl.appendChild(hr);
      jobs.forEach((jb) => {
        const tr = el('tr');
        const stCol = jb.status === 'completed' ? '#4ade80' : jb.status === 'interrupted' ? '#fbbf24' : jb.status === 'failed' ? '#f87171' : '#38bdf8';
        [jb.id, jb.node_id, jb.driver, jb.status, String((jb.results || []).length), jb.error || '—'].forEach((v, idx) => {
          const td = el('td', '', String(v));
          td.style.padding = '4px 8px';
          td.style.borderBottom = '1px solid var(--ep-border-subtle)';
          if (idx === 3) { td.style.color = stCol; td.style.fontWeight = '600'; }
          tr.appendChild(td);
        });
        tbl.appendChild(tr);
      });
      jobsWrap.appendChild(tbl);
    } catch (e) {
      jobsWrap.appendChild(el('p', '', `Could not load CLI jobs: ${e.message}`));
    }
  };

  const refresh = async () => {
    const [hmRes, lkRes, evRes, scRes, plRes] = await Promise.all([
      apiJSON(`/api/v2/wireless/heatmap/${encodeURIComponent(sid)}?width=1000&height=600&step=40`).catch(() => ({ data: [] })),
      apiJSON(`/api/v2/wireless/links/${encodeURIComponent(sid)}`).catch(() => ({ data: [] })),
      apiJSON(`/api/v2/wireless/events/${encodeURIComponent(sid)}`).catch(() => ({ data: [] })),
      apiJSON(`/api/v2/wireless/scenarios/${encodeURIComponent(sid)}`).catch(() => ({ data: [] })),
      apiJSON(`/api/v2/wireless/truth/${encodeURIComponent(sid)}/poller`).catch(() => ({ data: [] })),
    ]);
    const targets = (plRes && plRes.data) || [];
    const curNid = moveNodeInp.value.trim() || '2';
    const matchTgt = targets.find((t) => String(t.node_id) === curNid) || targets[0];
    if (matchTgt) {
      autoChk.checked = Boolean(matchTgt.enabled);
      if (matchTgt.interval_s) autoSec.value = String(matchTgt.interval_s);
    } else {
      autoChk.checked = false;
    }
    refreshJobs();
    drawHeatmap(canvas, hmRes.data || [], model.obstacles, model.per_node_overrides, model);

    linksWrap.innerHTML = '';
    const links = lkRes.data || [];
    if (!links.length) {
      linksWrap.appendChild(el('p', '', 'No active AP↔STA associations detected yet.'));
    } else {
      const tbl = el('table', 'ep-table');
      tbl.style.width = '100%';
      tbl.style.borderCollapse = 'collapse';
      tbl.style.fontSize = '12px';
      tbl.style.marginBottom = '10px';
      const hr = el('tr');
      ['AP', 'STA', 'Band/Width', 'RSSI DL', 'SNR', 'State', 'Truth'].forEach((h) => {
        const th = el('th', '', h);
        th.style.textAlign = 'left';
        th.style.padding = '6px 10px';
        th.style.borderBottom = '1px solid var(--ep-border)';
        th.style.color = 'var(--ep-text-muted)';
        hr.appendChild(th);
      });
      tbl.appendChild(hr);
      for (const lk of links) {
        const tr = el('tr');
        const truthText = lk.divergence_flag ? '⚠ DIVERGENT' : lk.truth_verified ? '✓ Verified' : 'Model only';
        [lk.ap_id, lk.sta_id, `${lk.band || model.band}G / ${lk.channel_width_mhz || lk.width_mhz || model.channel_width_mhz}M`, `${(lk.rssi_dl_dbm ?? 0).toFixed(1)} dBm`, `${(lk.snr_db ?? 0).toFixed(1)} dB`, lk.auth_state || '—', truthText]
          .forEach((v) => {
            const td = el('td', '', String(v));
            td.style.padding = '6px 10px';
            td.style.borderBottom = '1px solid var(--ep-border-subtle)';
            td.style.whiteSpace = 'nowrap';
            tr.appendChild(td);
          });
        tbl.appendChild(tr);
      }
      linksWrap.appendChild(tbl);
    }

    const evs = (evRes.data || []).slice(-30).reverse();
    eventsWrap.textContent = evs.length
      ? evs.map((e) => `[${new Date((e.ts || 0) * 1000).toLocaleTimeString()}] ${e.type} node=${e.node_id || '-'} ${e.from_ap || ''}→${e.to_ap || ''} rssi=${e.rssi_dbm ?? ''}`).join('\n')
      : 'No roam events yet.';

    const scs = scRes.data || [];
    if (scs.length > 0 && !lastScenarioID) {
      lastScenarioID = scs[scs.length - 1].id || '';
    }
    status.textContent = `Model v${model.version || 1} · Band ${model.band} GHz · ${model.channel_width_mhz} MHz · Noise ${model.noise_floor_dbm ?? noiseFloorPreview(model.thermal_noise_ref_20mhz_dbm, model.channel_width_mhz)} dBm · Deauth ≤ ${deauthCutoffDbm(model)} dBm · Scenarios: ${scs.length}`;
  };

  addWallBtn.onclick = () => {
    const kind = kindSel.value;
    const offset = model.obstacles.length * 90;
    model.obstacles.push({
      id: `w_${Date.now()}`,
      kind,
      loss_db: WALL_PRESETS[kind] || 3,
      x1: 220 + offset,
      y1: 80,
      x2: 220 + offset,
      y2: 520,
    });
    drawHeatmap(canvas, [], model.obstacles, model.per_node_overrides, model);
    status.textContent = `Added ${kind} wall (click Save & Hot-Reload to apply).`;
  };
  clearWallsBtn.onclick = () => {
    model.obstacles = [];
    drawHeatmap(canvas, [], model.obstacles, model.per_node_overrides, model);
  };
  saveModelBtn.onclick = async () => {
    model.band = bandSel.value;
    model.channel_width_mhz = Number(widthSel.value);
    model.path_loss_exp_n = Number(nInp.value);
    model.tx_dbm_ap = Number(txInp.value);
    model.psc_only = pscChk.checked;
    model.dfs_enabled = dfsChk.checked;
    try {
      const r = await apiJSON(`/api/v2/wireless/path-loss-model/${encodeURIComponent(sid)}`, {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(model),
      });
      model = (r && r.data) || model;
      status.style.color = '';
      status.textContent = `Saved & hot-reloaded RF model v${model.version} (noise floor: ${model.noise_floor_dbm} dBm).`;
      refresh();
    } catch (e) {
      status.style.color = '#f87171';
      status.textContent = `Validation / save failed: ${e.message}`;
    }
  };
  autoChk.onchange = async () => {
    const nid = moveNodeInp.value.trim() || '2';
    const interval = Math.max(5, Math.min(300, Number(autoSec.value) || 30));
    autoSec.value = String(interval);
    try {
      await apiJSON(`/api/v2/wireless/truth/${encodeURIComponent(sid)}/poller`, {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ node_id: nid, role: 'sta', ifc: 'wlan0', interval_s: interval, enabled: autoChk.checked }),
      });
      status.style.color = '';
      status.textContent = autoChk.checked
        ? `Auto-Poll enabled for node ${nid} every ${interval}s.`
        : `Auto-Poll disabled for node ${nid}.`;
      refresh();
    } catch (e) {
      autoChk.checked = !autoChk.checked;
      status.style.color = '#f87171';
      status.textContent = `Auto-Poll update failed: ${e.message}`;
    }
  };
  autoSec.onchange = () => { if (autoChk.checked) autoChk.onchange(); };
  jobsBtn.onclick = refreshJobs;
  truthBtn.onclick = async () => {
    const nid = moveNodeInp.value.trim() || '2';
    try {
      const r = await apiJSON(`/api/v2/wireless/truth/${encodeURIComponent(sid)}`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ node_id: nid, role: 'sta', poll: true }),
      });
      const snap = (r && r.data && r.data.snapshot && r.data.snapshot[0]) || {};
      status.style.color = snap.error ? '#fbbf24' : '';
      status.textContent = snap.error
        ? `Truth poll (node ${nid}): ${snap.error}`
        : `Truth poll (node ${nid}): state=${snap.wpa_state || '—'} authorized=${snap.authorized}`;
      refresh();
    } catch (e) {
      status.style.color = '#f87171';
      status.textContent = `Truth poll failed: ${e.message}`;
    }
  };
  moveBtn.onclick = async () => {
    const nid = moveNodeInp.value.trim();
    if (!nid) { status.textContent = 'Enter a node_id to move.'; return; }
    await apiJSON(`/api/v2/wireless/nodes/${encodeURIComponent(sid)}/${encodeURIComponent(nid)}/position`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ left: Number(moveXInp.value), top: Number(moveYInp.value) }),
    });
    status.textContent = `Moved ${nid} -> (${moveXInp.value}, ${moveYInp.value}).`;
    refresh();
  };
  recBtn.onclick = async () => {
    const r = await apiJSON(`/api/v2/wireless/scenarios/${encodeURIComponent(sid)}/record`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ name: `studio-${new Date().toISOString().slice(11, 19)}` }),
    });
    lastScenarioID = (r && r.data && r.data.id) || lastScenarioID;
    status.textContent = `Recording .rftrace scenario ${lastScenarioID}…`;
  };
  stopBtn.onclick = async () => {
    try {
      const r = await apiJSON(`/api/v2/wireless/scenarios/${encodeURIComponent(sid)}/stop`, { method: 'POST' });
      lastScenarioID = (r && r.data && r.data.id) || lastScenarioID;
      status.textContent = `Saved .rftrace scenario ${lastScenarioID}.`;
      refresh();
    } catch (e) {
      status.textContent = `Stop failed: ${e.message}`;
    }
  };
  replayBtn.onclick = async () => {
    if (!lastScenarioID) { status.textContent = 'No saved .rftrace scenario yet.'; return; }
    await apiJSON(`/api/v2/wireless/scenarios/${encodeURIComponent(sid)}/replay`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ scenario_id: lastScenarioID, speed: 1 }),
    });
    status.textContent = `Replayed .rftrace scenario ${lastScenarioID}.`;
    refresh();
  };
  refreshBtn.onclick = refresh;

  await refresh();
}
