// Lab Heading Resize CSS & SVG Blank-Heading Fallback (slimmed — B14)
// Reuses rich-text-guard.js metadata subscription (zero duplicate fetches, zero dead modal code).
// Zero innerHTML writes.

import { subscribeTextMeta } from '/ext/lab-ext/rich-text-guard.js?v=evepnet201';

const SOP_FONT = "'Segoe UI', Roboto, Arial, sans-serif";
const SOP_BRIGHT = new Set([
  '#00e5ff', '#ff5252', '#00e676', '#20c997', '#ffab00', '#ffe066',
  '#38bdf8', '#f59e0b', '#f97316', '#22c55e',
]);
const SOP_DARK = new Set(['#a855f7', '#d946ef', '#334155', '#0f172a']);

let initialized = false;
const headingMeta = new Map();

function normHex(raw, fallback = '#38bdf8') {
  if (!raw) return fallback;
  let s = String(raw).trim();
  const mv = /var\([^,]+,\s*([^)]+)\)/i.exec(s);
  if (mv) s = mv[1].trim();
  const m6 = /#([0-9a-f]{6})\b/i.exec(s);
  if (m6) return '#' + m6[1].toLowerCase();
  const m3 = /#([0-9a-f]{3})\b/i.exec(s);
  if (m3) return '#' + m3[1].toLowerCase().split('').map((c) => c + c).join('');
  const mrgb = /rgba?\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)/i.exec(s);
  if (mrgb) {
    return '#' + [1, 2, 3].map((i) => Math.max(0, Math.min(255, Number(mrgb[i]))).toString(16).padStart(2, '0')).join('');
  }
  return fallback;
}

function hexToRgb(hex) {
  const h = normHex(hex).slice(1);
  return [parseInt(h.slice(0, 2), 16), parseInt(h.slice(2, 4), 16), parseInt(h.slice(4, 6), 16)];
}

function badgeFgForBg(hex) {
  const hx = normHex(hex);
  if (SOP_BRIGHT.has(hx)) return '#000000';
  if (SOP_DARK.has(hx)) return '#ffffff';
  const [r, g, b] = hexToRgb(hx);
  const lin = (c) => {
    const v = c / 255;
    return v <= 0.03928 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4);
  };
  const lum = 0.2126 * lin(r) + 0.7152 * lin(g) + 0.0722 * lin(b);
  return (lum + 0.05) / 0.05 >= 1.05 / (lum + 0.05) ? '#000000' : '#ffffff';
}

function parseStylePx(html, prop) {
  const re = new RegExp(`(?<![a-z-])${prop}\\s*:\\s*(-?\\d+(?:\\.\\d+)?)\\s*px`, 'i');
  const m = re.exec(html || '');
  return m ? parseFloat(m[1]) : null;
}

function clampPx(v, min, max, fallback) {
  const n = Number(v);
  if (!Number.isFinite(n)) return fallback;
  return Math.max(min, Math.min(max, Math.round(n)));
}

function parseHeadingFromMeta(id, meta) {
  const html = String(meta?.rawHtml || '');
  const hl = html.toLowerCase();
  const name = String(meta?.name || '').trim();
  const isHeading = name.toLowerCase() === 'lab_header'
    || name.toLowerCase() === 'title banner'
    || hl.includes('pnq-executive-card')
    || hl.includes('pnq-header-wrapper')
    || hl.includes('data-pnq-sop-hdr');
  if (!isHeading) return null;

  let accent = '#38bdf8';
  for (const pat of [
    /border-top\s*:\s*[^;]*(var\([^)]+\)|#[0-9a-f]{3,8}|rgba?\([^)]+\))/i,
    /border(?:-color)?\s*:\s*[^;]*(var\([^)]+\)|#[0-9a-f]{3,8}|rgba?\([^)]+\))/i,
  ]) {
    const ma = pat.exec(html);
    if (ma) {
      const hx = normHex(ma[1], '');
      if (hx) { accent = hx; break; }
    }
  }
  const doc = new DOMParser().parseFromString(`<body>${html}</body>`, 'text/html');
  const innerDiv = doc.querySelector('div > div');
  const scope = innerDiv || doc.querySelector('div') || doc.body;
  const span = scope.querySelector('span');
  const pEls = Array.from(scope.querySelectorAll('p')).filter((el) => (el.textContent || '').replace(/\s+/g, ' ').trim());
  const badge = span ? (span.textContent || '').replace(/\s+/g, ' ').trim() : '';
  const title = pEls.length >= 1 ? (pEls[0].textContent || '').replace(/\s+/g, ' ').trim() : (scope.textContent || '').replace(/\s+/g, ' ').trim().slice(0, 120);
  const subtitle = pEls.length >= 2 ? pEls.slice(1).map((el) => (el.textContent || '').replace(/\s+/g, ' ').trim()).join(' | ') : '';
  return {
    id: String(id),
    badge,
    title,
    subtitle,
    badgeSize: clampPx(parseStylePx(span?.getAttribute('style') || '', 'font-size'), 7, 24, 9),
    titleSize: clampPx(parseStylePx(pEls[0]?.getAttribute('style') || '', 'font-size'), 12, 72, 24),
    subtitleSize: clampPx(parseStylePx(pEls[1]?.getAttribute('style') || '', 'font-size'), 8, 36, 11),
    accent,
  };
}

function buildSafeCardElement(meta) {
  const accent = normHex(meta.accent, '#38bdf8');
  const [r, g, b] = hexToRgb(accent);
  const badgeFg = badgeFgForBg(accent);
  const card = document.createElement('div');
  card.style.display = 'inline-block';
  card.style.maxWidth = '1280px';
  card.style.textAlign = 'center';
  card.style.padding = '8px 22px';
  card.style.borderRadius = '8px';
  card.style.border = `1px solid rgba(${r}, ${g}, ${b}, 0.48)`;
  card.style.borderTop = `3px solid ${accent}`;
  card.style.backgroundColor = 'rgba(15, 23, 42, 0.96)';
  card.style.boxShadow = '0 6px 18px -3px rgba(0, 0, 0, 0.75)';
  card.style.boxSizing = 'border-box';

  if (meta.badge && meta.badge.trim()) {
    const bRow = document.createElement('div');
    bRow.style.margin = '0 0 3px 0';
    bRow.style.textAlign = 'center';
    const pill = document.createElement('span');
    pill.style.display = 'inline-block';
    pill.style.padding = '2px 9px';
    pill.style.borderRadius = '4px';
    pill.style.backgroundColor = accent;
    pill.style.color = badgeFg;
    pill.style.fontFamily = SOP_FONT;
    pill.style.fontSize = `${meta.badgeSize}px`;
    pill.style.fontWeight = '700';
    pill.style.letterSpacing = '1px';
    pill.style.lineHeight = '1.2';
    pill.textContent = meta.badge.trim();
    bRow.appendChild(pill);
    card.appendChild(bRow);
  }
  const titleEl = document.createElement('p');
  titleEl.style.textAlign = 'center';
  titleEl.style.fontFamily = SOP_FONT;
  titleEl.style.fontSize = `${meta.titleSize}px`;
  titleEl.style.fontWeight = 'bold';
  titleEl.style.color = '#38bdf8';
  titleEl.style.letterSpacing = '2px';
  titleEl.style.margin = '0';
  titleEl.style.lineHeight = '1.25';
  titleEl.textContent = (meta.title || 'LAB TOPOLOGY').trim();
  card.appendChild(titleEl);
  if (meta.subtitle && meta.subtitle.trim()) {
    const subEl = document.createElement('p');
    subEl.style.textAlign = 'center';
    subEl.style.fontFamily = SOP_FONT;
    subEl.style.fontSize = `${meta.subtitleSize}px`;
    subEl.style.fontWeight = '600';
    subEl.style.color = '#cbd5e1';
    subEl.style.letterSpacing = '0.4px';
    subEl.style.margin = '3px 0 0 0';
    subEl.style.lineHeight = '1.3';
    subEl.textContent = meta.subtitle.trim();
    card.appendChild(subEl);
  }
  return card;
}

function ensureHeadingResizeCSS() {
  if (document.getElementById('ep-hdr-resize-css')) return;
  const st = document.createElement('style');
  st.id = 'ep-hdr-resize-css';
  st.textContent = [
    '.pnq-text[data-ep-sop-card="1"] .pnq-text-body > div {',
    '  box-sizing: border-box !important;',
    '  max-width: none !important;',
    '}',
    '.pnq-text[data-ep-sop-card="1"][style*="width:"]:not([style*="width:max-content"]):not([style*="width: max-content"]) .pnq-text-body > div {',
    '  width: 100% !important;',
    '}',
    '.pnq-text[data-ep-sop-card="1"][style*="height:"]:not([style*="height:auto"]):not([style*="height: auto"]) .pnq-text-body > div {',
    '  min-height: 100% !important;',
    '  height: auto !important;',
    '  display: flex !important;',
    '  flex-direction: column !important;',
    '  justify-content: center !important;',
    '  align-items: center !important;',
    '}',
  ].join('\n');
  document.head.appendChild(st);
}

function applyBlankHeadingFallbacks() {
  for (const [id, meta] of headingMeta.entries()) {
    const nd = document.querySelector(`.svelte-flow__node[data-id="deco_${CSS.escape(id)}"]`);
    if (!nd) continue;
    const pnqText = nd.querySelector('.pnq-text');
    if (pnqText && pnqText.dataset.epSopCard !== '1') {
      pnqText.dataset.epSopCard = '1';
    }
    const wrap = nd.querySelector('.pnq-text-body');
    if (!wrap || wrap.querySelector('img')) continue;
    if ((wrap.textContent || '').trim() !== '') continue;
    if (!meta.title && !meta.badge && !meta.subtitle) continue;
    while (wrap.firstChild) wrap.removeChild(wrap.firstChild);
    wrap.appendChild(buildSafeCardElement(meta));
    wrap.dataset.epHdrFallback = '1';
  }
}

export function initHeaderGuard() {
  if (initialized) return;
  initialized = true;
  ensureHeadingResizeCSS();

  subscribeTextMeta((metaMap) => {
    headingMeta.clear();
    for (const [k, v] of metaMap.entries()) {
      const hm = parseHeadingFromMeta(k, v);
      if (hm) headingMeta.set(String(k), hm);
    }
    applyBlankHeadingFallbacks();
  });
}
