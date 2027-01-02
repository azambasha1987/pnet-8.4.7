// GAP-10: IDE-Style Resizable Split Console Workspace
// Features: 1x1, 1x2, 2x1, 1+2, 2x2 layouts, draggable resize gutters (62% | 38%),
// OS color-coded tab chips, zero-drop DOM reparenting, per-pane Maximize (Esc to restore),
// capture docking, and live Theme Sync.
import { applyEpTheme, cycleEpThemeMode, fetchUserPrefs, saveUserPrefs } from '/ext/loader.js?v=evepnet201';

const RATIO_STORAGE_KEY = 'ep_split_ratios_v1';
const VALID_MODES = ['single', '1x2', '2x1', '1p2', '2x2'];

let splitInitialized = false;
let currentMode = 'single';
let maxCellIdx = null;
let keyBound = false;

export function classifyConsoleOS(label = '') {
  const s = String(label || '').toLowerCase();
  if (!s) return 'os-linux';
  if (s.includes('capture') || s.includes('pcap') || s.includes('wireshark')) return 'os-cap';
  if (/(junos|vsrx|vmx|vjunos|vjrouter|leaf)/.test(s)) return 'os-junos';
  if (/(asav|ftd|palo|panos|forti|checkpoint|fw)/.test(s)) return 'os-fw';
  if (/(vnc|rdp|win|windows|desktop|gui)/.test(s)) return 'os-vnc';
  if (/(eos|arista|ios|nxos|csr|xrv|cat|spine|cisco|switch)/.test(s)) return 'os-eos';
  return 'os-linux';
}

function loadRatios() {
  const fallback = {
    '1x2': { col: 50, row: 50 },
    '2x1': { col: 50, row: 50 },
    '1p2': { col: 62, row: 50 },
    '2x2': { col: 50, row: 50 },
  };
  try {
    const raw = JSON.parse(localStorage.getItem(RATIO_STORAGE_KEY) || '{}');
    for (const k of Object.keys(fallback)) {
      if (raw[k] && typeof raw[k].col === 'number') fallback[k].col = clampPct(raw[k].col);
      if (raw[k] && typeof raw[k].row === 'number') fallback[k].row = clampPct(raw[k].row);
    }
  } catch (_) {}
  return fallback;
}

function saveRatio(mode, axis, pct) {
  try {
    const ratios = loadRatios();
    ratios[mode] = ratios[mode] || { col: 50, row: 50 };
    ratios[mode][axis] = clampPct(pct);
    localStorage.setItem(RATIO_STORAGE_KEY, JSON.stringify(ratios));
    saveUserPrefs({ split_ratios: ratios });
  } catch (_) {}
}

function clampPct(v) {
  return Math.max(20, Math.min(80, Math.round(Number(v) || 50)));
}

function themeButtonLabel() {
  let mode = 'auto';
  try { mode = localStorage.getItem('ep_theme_mode') || 'auto'; } catch (_) {}
  const resolved = applyEpTheme();
  return mode === 'auto' ? `Theme: Auto (${resolved})` : `Theme: ${mode}`;
}

function cleanTabText(el) {
  if (!el) return '';
  const clone = el.cloneNode(true);
  clone.querySelectorAll('.ep-os-dot, .ctab-close, .close').forEach((n) => n.remove());
  return (clone.textContent || '').replace(/\s*×\s*$/, '').trim();
}

export function decorateConsoleTabs() {
  document.querySelectorAll('.ctab').forEach((tab, idx) => {
    if (!tab.querySelector('.ep-os-dot')) {
      const dot = document.createElement('span');
      dot.className = `ep-os-dot ${classifyConsoleOS(cleanTabText(tab))}`;
      dot.style.marginRight = '5px';
      tab.insertBefore(dot, tab.firstChild);
    }
    const k = tab.dataset.tabid || tab.dataset.epTabKey || (tab.dataset.epTabKey = `tab_${idx}_${cleanTabText(tab)}`);
    if (tab.getAttribute('draggable') !== 'true') tab.setAttribute('draggable', 'true');
    if (!tab.dataset.epDragBound) {
      tab.dataset.epDragBound = '1';
      tab.addEventListener('dragstart', (ev) => {
        if (ev.dataTransfer) {
          ev.dataTransfer.setData('text/plain', k);
          ev.dataTransfer.effectAllowed = 'move';
        }
      });
    }
  });
}

function ensureStageWrapper(panesHost) {
  let stage = document.getElementById('ep-console-stage');
  let main = document.getElementById('ep-console-main');
  if (!stage) {
    stage = document.createElement('div');
    stage.id = 'ep-console-stage';
    stage.className = 'ep-console-stage';
    main = document.createElement('div');
    main.id = 'ep-console-main';
    main.className = 'ep-console-main';
    panesHost.parentNode.insertBefore(stage, panesHost);
    main.appendChild(panesHost);
    stage.appendChild(main);
  }
  return { stage, main };
}

let splitMountTries = 0;

export function initSplitWorkspace() {
  if (splitInitialized) return;
  splitInitialized = true;

  const root = document.querySelector('.ctabs') || document.body;
  const panesHost = document.querySelector('.ctabs-panes');
  if (!panesHost) {
    if (++splitMountTries < 30) {
      setTimeout(() => { splitInitialized = false; initSplitWorkspace(); }, 400);
    }
    return;
  }

  ensureStageWrapper(panesHost);
  decorateConsoleTabs();
  // Keep newly opened tabs decorated with OS dots & drag handles.
  const tabBarHost = document.querySelector('.ctabs-bar') || root;
  if (tabBarHost && typeof MutationObserver === 'function' && !tabBarHost.dataset.epTabsObserved) {
    tabBarHost.dataset.epTabsObserved = '1';
    let decRaf = 0;
    new MutationObserver(() => {
      if (decRaf) return;
      decRaf = requestAnimationFrame(() => {
        decRaf = 0;
        decorateConsoleTabs();
      });
    }).observe(tabBarHost, { childList: true, subtree: true });
  }

  const toolbar = document.createElement('div');
  toolbar.id = 'ep-split-toolbar';
  toolbar.className = 'ep-split-toolbar';

  const lbl = document.createElement('strong');
  lbl.textContent = 'Layout:';
  toolbar.appendChild(lbl);

  const labels = { single: '1x1', '1x2': '1x2', '2x1': '2x1', '1p2': '1+2', '2x2': '2x2' };
  for (const mode of VALID_MODES) {
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'ep-btn';
    btn.dataset.splitMode = mode;
    btn.textContent = labels[mode];
    btn.onclick = () => applySplitLayout(mode, panesHost);
    toolbar.appendChild(btn);
  }

  const dockCapBtn = document.createElement('button');
  dockCapBtn.type = 'button';
  dockCapBtn.className = 'ep-btn ep-btn-primary';
  dockCapBtn.textContent = '+ Dock Capture';
  dockCapBtn.onclick = () => dockCaptureFrame(panesHost);
  toolbar.appendChild(dockCapBtn);

  const themeBtn = document.createElement('button');
  themeBtn.type = 'button';
  themeBtn.id = 'ep-theme-sync-btn';
  themeBtn.className = 'ep-btn';
  themeBtn.textContent = themeButtonLabel();
  themeBtn.title = 'Cycle theme mode: Auto (follow host) -> Dark -> Light -> Solarized Light';
  themeBtn.onclick = () => {
    cycleEpThemeMode();
    themeBtn.textContent = themeButtonLabel();
  };
  const syncThemeLabel = () => {
    if (themeBtn.isConnected) themeBtn.textContent = themeButtonLabel();
  };
  window.addEventListener('storage', syncThemeLabel);
  window.addEventListener('pnq:theme-change', syncThemeLabel);
  window.addEventListener('pnq:theme-changed', syncThemeLabel);
  window.addEventListener('azam:skin-change', syncThemeLabel);
  window.addEventListener('ep:theme-applied', syncThemeLabel);
  window.addEventListener('ep:ui-prefs-loaded', syncThemeLabel);
  toolbar.appendChild(themeBtn);

  root.insertBefore(toolbar, root.firstChild);
  syncToolbarActive(currentMode);

  if (!keyBound) {
    keyBound = true;
    document.addEventListener('keydown', (ev) => {
      if (ev.key === 'Escape' && !ev.defaultPrevented && maxCellIdx !== null) {
        ev.preventDefault();
        setMaximizedCell(null);
      }
    });
  }

  const qp = new URLSearchParams(location.search);
  const hydrateRatios = fetchUserPrefs().then((prefs) => {
    if (prefs && prefs.split_ratios && typeof prefs.split_ratios === 'object') {
      try { localStorage.setItem(RATIO_STORAGE_KEY, JSON.stringify(prefs.split_ratios)); } catch (_) {}
    }
    return prefs || {};
  }).catch(() => ({}));

  const reqNodes = (qp.get('nodes') || '').split(',').map((s) => s.trim()).filter(Boolean);
  if (reqNodes.length > 0) {
    const waitAndOpen = (tries) => {
      const list = document.getElementById('node-list');
      const ready = list && reqNodes.some((id) => list.querySelector(`[data-nid="${CSS.escape(id)}"]`));
      if (ready) {
        reqNodes.forEach((id) => {
          const btn = list.querySelector(`[data-nid="${CSS.escape(id)}"] button, button[data-nid="${CSS.escape(id)}"], [data-nid="${CSS.escape(id)}"]`);
          if (btn) btn.click();
        });
        decorateConsoleTabs();
        const urlMode = qp.get('split');
        const startMode = (urlMode && VALID_MODES.includes(urlMode)) ? urlMode : '2x2';
        setTimeout(() => hydrateRatios.then(() => applySplitLayout(startMode, panesHost)), 650);
      } else if (tries > 0) {
        setTimeout(() => waitAndOpen(tries - 1), 250);
      }
    };
    waitAndOpen(20);
    return;
  }

  const urlMode = qp.get('split');
  let localSavedMode = 'single';
  try { localSavedMode = localStorage.getItem('ep_console_split_mode') || 'single'; } catch (_) {}
  if (urlMode && VALID_MODES.includes(urlMode)) {
    if (urlMode !== 'single') {
      setTimeout(() => hydrateRatios.then(() => applySplitLayout(urlMode, panesHost, { skipServer: true })), 500);
    }
    return;
  }
  hydrateRatios.then((prefs) => {
    const serverMode = (prefs && typeof prefs.split_mode === 'string' && VALID_MODES.includes(prefs.split_mode)) ? prefs.split_mode : '';
    const startMode = serverMode || localSavedMode;
    if (serverMode) {
      try { localStorage.setItem('ep_console_split_mode', serverMode); } catch (_) {}
    }
    if (startMode !== 'single' && currentMode === 'single') {
      applySplitLayout(startMode, panesHost, { skipServer: true });
    }
  }).catch(() => {
    if (localSavedMode !== 'single') {
      setTimeout(() => applySplitLayout(localSavedMode, panesHost, { skipServer: true }), 500);
    }
  });
}

function syncToolbarActive(mode) {
  document.querySelectorAll('#ep-split-toolbar [data-split-mode]').forEach((b) => {
    b.classList.toggle('is-active', b.dataset.splitMode === mode);
  });
}

function setMaximizedCell(cellIdx) {
  const grid = document.getElementById('ep-split-grid');
  if (!grid) return;
  maxCellIdx = cellIdx;
  grid.classList.toggle('has-max', cellIdx !== null);
  grid.querySelectorAll('.ep-split-cell').forEach((c) => {
    const match = cellIdx !== null && c.dataset.cellIdx === String(cellIdx);
    c.classList.toggle('is-maximized', match);
    const btn = c.querySelector('.ep-pane-max-btn');
    if (btn) {
      btn.classList.toggle('is-max', match);
      btn.textContent = match ? '⤡' : '⤢';
      btn.title = match ? 'Restore split panes (Esc)' : 'Maximize pane';
    }
  });
  window.dispatchEvent(new Event('resize'));
}

function activateCell(cell) {
  document.querySelectorAll('.ep-split-cell.is-active').forEach((c) => c.classList.remove('is-active'));
  if (!cell) return;
  cell.classList.add('is-active');
  const name = (cell.dataset.paneLabel || '').trim();
  if (name) {
    try { localStorage.setItem('ep_console_active_node', name); } catch (_) {}
  }
}

function createGutter(axis, mode, grid) {
  const g = document.createElement('div');
  g.className = `ep-split-gutter ep-split-gutter-${axis}`;
  g.dataset.axis = axis;
  g.title = 'Drag to resize · Double-click to reset 50%';

  g.addEventListener('dblclick', () => {
    const prop = axis === 'v' ? '--ep-col-ratio' : '--ep-row-ratio';
    grid.style.setProperty(prop, '50%');
    saveRatio(mode, axis === 'v' ? 'col' : 'row', 50);
    window.dispatchEvent(new Event('resize'));
  });

  g.addEventListener('pointerdown', (startEv) => {
    startEv.preventDefault();
    g.classList.add('is-dragging');
    const rect = grid.getBoundingClientRect();
    let pill = document.getElementById('ep-split-ratio-pill');
    if (!pill) {
      pill = document.createElement('div');
      pill.id = 'ep-split-ratio-pill';
      pill.className = 'ep-split-ratio-pill';
      document.body.appendChild(pill);
    }

    let raf = 0;
    let lastPct = 50;
    const applyPos = (ev) => {
      const rawPct = axis === 'v'
        ? ((ev.clientX - rect.left) / Math.max(1, rect.width)) * 100
        : ((ev.clientY - rect.top) / Math.max(1, rect.height)) * 100;
      lastPct = clampPct(rawPct);
      const prop = axis === 'v' ? '--ep-col-ratio' : '--ep-row-ratio';
      grid.style.setProperty(prop, `${lastPct}%`);
      pill.textContent = `${lastPct}% | ${100 - lastPct}%`;
      pill.style.left = `${Math.min(window.innerWidth - 96, Math.max(12, ev.clientX + 12))}px`;
      pill.style.top = `${Math.min(window.innerHeight - 34, Math.max(12, ev.clientY - 14))}px`;
      if (!raf) {
        raf = requestAnimationFrame(() => {
          raf = 0;
          window.dispatchEvent(new Event('resize'));
        });
      }
    };

    applyPos(startEv);
    const onMove = (ev) => applyPos(ev);
    const onUp = () => {
      g.classList.remove('is-dragging');
      if (pill) pill.remove();
      saveRatio(mode, axis === 'v' ? 'col' : 'row', lastPct);
      window.removeEventListener('pointermove', onMove);
      window.removeEventListener('pointerup', onUp);
      window.removeEventListener('pointercancel', onUp);
      window.removeEventListener('blur', onUp);
      window.dispatchEvent(new Event('resize'));
    };
    window.addEventListener('pointermove', onMove);
    window.addEventListener('pointerup', onUp);
    window.addEventListener('pointercancel', onUp);
    window.addEventListener('blur', onUp);
  });

  return g;
}

function updateCellHeaderMeta(cell, paneName) {
  const titleEl = cell.querySelector('.ep-pane-title');
  const dotEl = cell.querySelector('.ep-os-dot');
  const clean = String(paneName || '').replace(/\s*×\s*$/, '').trim();
  cell.dataset.paneLabel = clean;
  if (titleEl) {
    titleEl.textContent = clean || `Pane ${Number(cell.dataset.cellIdx || 0) + 1}`;
  }
  if (dotEl) {
    dotEl.className = `ep-os-dot ${classifyConsoleOS(clean)}`;
  }
}

export function applySplitLayout(mode, panesHost, opts = {}) {
  currentMode = mode;
  maxCellIdx = null;
  syncToolbarActive(mode);
  try { localStorage.setItem('ep_console_split_mode', mode); } catch (_) {}
  if (!opts.skipServer) {
    saveUserPrefs({ split_mode: mode });
  }

  const { main } = ensureStageWrapper(panesHost);
  decorateConsoleTabs();
  let grid = document.getElementById('ep-split-grid');
  const panes = Array.from(panesHost.querySelectorAll('.ctab-pane'));

  if (mode === 'single') {
    if (grid) {
      grid.querySelectorAll('.ctab-pane').forEach((p) => {
        if (p.dataset.epCapture) {
          // Match PNetLab 8.4.7 captures-init.js: visibility:hidden keeps iframe non-zero sized so viewers stay alive.
          p.style.display = 'block';
          p.style.position = 'absolute';
          p.style.inset = '0';
          p.style.visibility = 'hidden';
          p.style.pointerEvents = 'none';
          p.style.zIndex = '-1';
        } else {
          p.style.display = 'none';
        }
        panesHost.appendChild(p);
      });
      grid.remove();
    }
    const hostPanes = Array.from(panesHost.querySelectorAll('.ctab-pane')).filter((p) => !p.dataset.epCapture);
    hostPanes.forEach((p) => { p.style.display = 'none'; });
    const tabs = Array.from(document.querySelectorAll('.ctab'));
    let activeLabel = '';
    try { activeLabel = localStorage.getItem('ep_console_active_node') || ''; } catch (_) {}
    let activeTab = tabs.find((b) => b.classList.contains('active'));
    if (!activeTab && activeLabel) {
      activeTab = tabs.find((b) => cleanTabText(b) === activeLabel);
    }
    if (!activeTab && tabs.length > 0) {
      activeTab = tabs[0];
    }
    let activePane = null;
    if (activeTab) {
      const wantId = activeTab.dataset.tabid || '';
      const wantKey = activeTab.dataset.epTabKey || '';
      const wantLbl = cleanTabText(activeTab);
      const tabIdx = tabs.indexOf(activeTab);
      activePane = hostPanes.find((p) =>
        (wantId && (p.dataset.tabid === wantId || p.id === wantId))
        || (wantKey && p.dataset.epTabKey === wantKey)
        || (wantLbl && p.dataset.epLabel === wantLbl)
      ) || hostPanes[tabIdx] || hostPanes[0] || null;
      if (typeof activeTab.click === 'function') {
        activeTab.click();
      }
    } else if (hostPanes.length > 0) {
      activePane = (activeLabel && hostPanes.find((p) => p.dataset.epLabel === activeLabel)) || hostPanes[0];
    }
    hostPanes.forEach((p) => {
      if (p === activePane) {
        if (p.style.display === 'none') p.style.display = '';
      } else {
        p.style.display = 'none';
      }
    });
    panesHost.style.display = '';
    window.dispatchEvent(new Event('resize'));
    return;
  }

  const cellCount = mode === '2x2' ? 4 : mode === '1p2' ? 3 : 2;
  if (!grid) {
    grid = document.createElement('div');
    grid.id = 'ep-split-grid';
    main.appendChild(grid);
  }
  grid.className = `ep-split-grid mode-${mode}`;
  const ratios = loadRatios()[mode] || { col: 50, row: 50 };
  grid.style.setProperty('--ep-col-ratio', `${ratios.col}%`);
  grid.style.setProperty('--ep-row-ratio', `${ratios.row}%`);
  panesHost.style.display = 'none';

  const tabBtns = Array.from(document.querySelectorAll('.ctab'));
  // Stamp pane keys from panesHost order on first sight so drag/drop survives DOM moves.
  const hostPanesAll = Array.from(panesHost.querySelectorAll('.ctab-pane')).filter((p) => !p.dataset.epCapture);
  hostPanesAll.forEach((p, idx) => {
    const tb = tabBtns[idx];
    if (!p.dataset.epTabKey && tb && tb.dataset.epTabKey) p.dataset.epTabKey = tb.dataset.epTabKey;
    if (!p.dataset.epLabel && tb) p.dataset.epLabel = cleanTabText(tb);
  });

  // Reuse existing cells in-place so docked iframes (captures.html) never reload on layout switches.
  grid.querySelectorAll('.ep-split-gutter').forEach((g) => g.remove());
  const cells = Array.from(grid.querySelectorAll('.ep-split-cell'));
  while (cells.length > cellCount) {
    const extra = cells.pop();
    extra.querySelectorAll('.ctab-pane').forEach((p) => {
      p.style.display = 'none';
      panesHost.appendChild(p);
    });
    extra.remove();
  }

  const buildCell = (i) => {
    const cell = document.createElement('div');
    cell.className = 'ep-split-cell';
    cell.dataset.cellIdx = String(i);

    const head = document.createElement('div');
    head.className = 'ep-split-cell-head';

    const titleWrap = document.createElement('span');
    titleWrap.className = 'ep-pane-title-wrap';
    const dot = document.createElement('span');
    dot.className = 'ep-os-dot';
    const title = document.createElement('span');
    title.className = 'ep-pane-title';
    title.textContent = `Pane ${i + 1}`;
    titleWrap.append(dot, title);

    const acts = document.createElement('span');
    acts.className = 'ep-pane-acts';

    const fltBtn = document.createElement('button');
    fltBtn.type = 'button';
    fltBtn.className = 'ep-pane-btn';
    fltBtn.textContent = '⌕';
    fltBtn.title = 'Filter output of this pane';
    fltBtn.onclick = (ev) => {
      ev.stopPropagation();
      activateCell(cell);
      const paneEl = body.querySelector('.ctab-pane');
      document.dispatchEvent(new CustomEvent('ep-open-filter', { detail: { pane: paneEl } }));
    };

    const maxBtn = document.createElement('button');
    maxBtn.type = 'button';
    maxBtn.className = 'ep-pane-btn ep-pane-max-btn';
    maxBtn.textContent = '⤢';
    maxBtn.title = 'Maximize pane (Esc to restore)';
    maxBtn.onclick = (ev) => {
      ev.stopPropagation();
      activateCell(cell);
      setMaximizedCell(maxCellIdx === i ? null : i);
    };

    acts.append(fltBtn, maxBtn);
    head.append(titleWrap, acts);

    const body = document.createElement('div');
    body.className = 'ep-split-cell-body';
    cell.append(head, body);
    cell.addEventListener('pointerdown', () => activateCell(cell));

    // Zero-drop drag-and-drop between panes
    cell.addEventListener('dragover', (ev) => {
      ev.preventDefault();
      cell.classList.add('drag-over');
    });
    cell.addEventListener('dragleave', () => cell.classList.remove('drag-over'));
    cell.addEventListener('drop', (ev) => {
      ev.preventDefault();
      cell.classList.remove('drag-over');
      const tabId = ev.dataTransfer && ev.dataTransfer.getData('text/plain');
      if (!tabId) return;
      const btns = Array.from(document.querySelectorAll('.ctab'));
      const idx = btns.findIndex((b) => b.dataset.tabid === tabId || b.dataset.epTabKey === tabId);
      if (idx < 0) return;
      const btn = btns[idx];
      const paneList = [...new Set([...Array.from(grid.querySelectorAll('.ctab-pane')), ...Array.from(panesHost.querySelectorAll('.ctab-pane'))])].filter((p) => !p.dataset.epCapture);
      const wantId = btn.dataset.tabid || '';
      const wantLbl = cleanTabText(btn);
      let targetPane = paneList.find((p) =>
        (wantId && (p.dataset.tabid === wantId || p.id === wantId))
        || (p.dataset.epTabKey && p.dataset.epTabKey === tabId)
        || (wantLbl && p.dataset.epLabel === wantLbl)
      );
      if (!targetPane) targetPane = paneList[idx];
      if (targetPane && !body.contains(targetPane)) {
        Array.from(body.querySelectorAll('.ctab-pane')).forEach((oldPane) => {
          if (oldPane !== targetPane && !oldPane.dataset.epCapture) {
            oldPane.style.display = 'none';
            panesHost.appendChild(oldPane);
          } else if (oldPane !== targetPane) {
            oldPane.remove();
          }
        });
        const staleUndock = acts.querySelector('.ep-undock-cap');
        if (staleUndock) staleUndock.remove();
        targetPane.style.display = '';
        body.appendChild(targetPane);
        updateCellHeaderMeta(cell, wantLbl || tabId);
        activateCell(cell);
        window.dispatchEvent(new Event('resize'));
      }
    });
    grid.appendChild(cell);
    return cell;
  };

  for (let i = cells.length; i < cellCount; i++) {
    cells.push(buildCell(i));
  }

  // Fill empty cells from unassigned panes in panesHost without touching already-mounted panes/iframes.
  const waitingPanes = Array.from(panesHost.querySelectorAll('.ctab-pane'));
  for (let i = 0; i < cells.length; i++) {
    const cell = cells[i];
    cell.dataset.cellIdx = String(i);
    cell.classList.remove('is-maximized');
    const maxB = cell.querySelector('.ep-pane-max-btn');
    if (maxB) { maxB.classList.remove('is-max'); maxB.textContent = '⤢'; }
    const body = cell.querySelector('.ep-split-cell-body');
    const acts = cell.querySelector('.ep-pane-acts');
    let curPane = body.querySelector('.ctab-pane');
    if (!curPane && waitingPanes.length > 0) {
      curPane = waitingPanes.shift();
      curPane.style.display = '';
      body.appendChild(curPane);
    }
    if (curPane && curPane.dataset.epCapture && acts && !acts.querySelector('.ep-undock-cap')) {
      const ubtn = document.createElement('button');
      ubtn.className = 'ep-pane-btn ep-undock-cap';
      ubtn.textContent = '×';
      ubtn.title = 'Undock capture pane';
      ubtn.onclick = (ev) => {
        ev.stopPropagation();
        body.querySelectorAll('.ctab-pane').forEach((p) => {
          if (p.dataset.epCapture) p.remove();
          else { p.style.display = 'none'; panesHost.appendChild(p); }
        });
        ubtn.remove();
        updateCellHeaderMeta(cell, `Pane ${Number(cell.dataset.cellIdx || 0) + 1}`);
      };
      acts.appendChild(ubtn);
    }
    if (curPane) {
      const paneTitle = curPane.dataset.epLabel
        || (curPane.dataset.epCapture ? 'Captures' : '')
        || (tabBtns[i] && cleanTabText(tabBtns[i]))
        || `Pane ${i + 1}`;
      updateCellHeaderMeta(cell, paneTitle);
    }
  }

  // Place cells + resizable CSS grid gutters cleanly (no detach of existing cell elements!)
  if (mode === '1x2') {
    cells[0].style.cssText = 'grid-column:1;grid-row:1;';
    const gv = createGutter('v', mode, grid);
    gv.style.cssText = 'grid-column:2;grid-row:1;';
    cells[1].style.cssText = 'grid-column:3;grid-row:1;';
    grid.appendChild(gv);
  } else if (mode === '2x1') {
    cells[0].style.cssText = 'grid-column:1;grid-row:1;';
    const gh = createGutter('h', mode, grid);
    gh.style.cssText = 'grid-column:1;grid-row:2;';
    cells[1].style.cssText = 'grid-column:1;grid-row:3;';
    grid.appendChild(gh);
  } else if (mode === '1p2') {
    cells[0].style.cssText = 'grid-column:1;grid-row:1 / span 3;';
    cells[1].style.cssText = 'grid-column:3;grid-row:1;';
    cells[2].style.cssText = 'grid-column:3;grid-row:3;';
    const gv = createGutter('v', mode, grid);
    gv.style.cssText = 'grid-column:2;grid-row:1 / span 3;';
    const gh = createGutter('h', mode, grid);
    gh.style.cssText = 'grid-column:3;grid-row:2;';
    grid.append(gv, gh);
  } else {
    cells[0].style.cssText = 'grid-column:1;grid-row:1;';
    cells[1].style.cssText = 'grid-column:3;grid-row:1;';
    cells[2].style.cssText = 'grid-column:1;grid-row:3;';
    cells[3].style.cssText = 'grid-column:3;grid-row:3;';
    const gv = createGutter('v', mode, grid);
    gv.style.cssText = 'grid-column:2;grid-row:1 / span 3;';
    const gh = createGutter('h', mode, grid);
    gh.style.cssText = 'grid-column:1 / span 3;grid-row:2;';
    grid.append(gv, gh);
  }
  grid.classList.remove('has-max');

  let savedActive = '';
  try { savedActive = localStorage.getItem('ep_console_active_node') || ''; } catch (_) {}
  const activeMatch = (savedActive && cells.find((c) => c.dataset.paneLabel === savedActive)) || cells[0];
  if (activeMatch) activateCell(activeMatch);

  window.dispatchEvent(new Event('resize'));
}

function dockCaptureFrame(panesHost) {
  // Reuse an already-mounted Captures pane before altering the active split layout.
  const existingCap = Array.from(document.querySelectorAll('.ctab-pane[data-ep-capture="1"]'))[0] || null;
  if (existingCap && existingCap.parentElement && existingCap.parentElement.classList.contains('ep-split-cell-body')) {
    const existingCell = existingCap.closest('.ep-split-cell');
    if (existingCell) activateCell(existingCell);
    return;
  }

  if (currentMode === 'single') {
    applySplitLayout('1x2', panesHost);
  } else if (currentMode === '1x2') {
    const emptyExists = Array.from(document.querySelectorAll('.ep-split-cell-body')).some((b) => !b.querySelector('.ctab-pane'));
    if (!emptyExists) applySplitLayout('1p2', panesHost);
  }

  let bodies = Array.from(document.querySelectorAll('.ep-split-cell-body'));
  let target = bodies.find((b) => !b.querySelector('.ctab-pane'));
  if (!target && currentMode !== '2x2') {
    applySplitLayout('2x2', panesHost);
    bodies = Array.from(document.querySelectorAll('.ep-split-cell-body'));
    target = bodies.find((b) => !b.querySelector('.ctab-pane'));
  }
  if (!target) {
    target = bodies[bodies.length - 1];
  }
  if (!target) return;

  const cell = target.closest('.ep-split-cell');
  const acts = cell && cell.querySelector('.ep-pane-acts');
  if (acts && !acts.querySelector('.ep-undock-cap')) {
    const ubtn = document.createElement('button');
    ubtn.className = 'ep-pane-btn ep-undock-cap';
    ubtn.textContent = '×';
    ubtn.title = 'Undock capture pane';
    ubtn.onclick = (ev) => {
      ev.stopPropagation();
      target.querySelectorAll('.ctab-pane').forEach((p) => {
        if (p.dataset.epCapture) p.remove();
        else { p.style.display = 'none'; panesHost.appendChild(p); }
      });
      ubtn.remove();
      updateCellHeaderMeta(cell, `Pane ${Number(cell.dataset.cellIdx || 0) + 1}`);
    };
    acts.appendChild(ubtn);
  }

  let wrap = existingCap;
  if (wrap) {
    wrap.style.display = 'block';
    wrap.style.position = '';
    wrap.style.inset = '';
    wrap.style.visibility = '';
    wrap.style.pointerEvents = '';
    wrap.style.zIndex = '';
  } else {
    wrap = document.createElement('div');
    wrap.className = 'ctab-pane';
    wrap.dataset.epCapture = '1';
    wrap.dataset.epLabel = 'Captures';
    wrap.style.cssText = 'width:100%;height:100%;display:block;';
    const ifr = document.createElement('iframe');
    ifr.src = '/console/captures.html';
    ifr.style.cssText = 'width:100%;height:100%;border:0;background:transparent;';
    wrap.appendChild(ifr);
  }
  Array.from(target.querySelectorAll('.ctab-pane')).forEach((oldPane) => {
    if (oldPane === wrap) return;
    if (!oldPane.dataset.epCapture) {
      oldPane.style.display = 'none';
      panesHost.appendChild(oldPane);
    } else {
      oldPane.remove();
    }
  });
  target.appendChild(wrap);
  updateCellHeaderMeta(cell, 'Captures');
}
