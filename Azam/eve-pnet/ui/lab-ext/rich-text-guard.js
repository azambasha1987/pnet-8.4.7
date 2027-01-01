// Universal Lossless Rich-Text & Card Inline WYSIWYG Editor + Modal Save Guard (rtg5)
// Handles ALL non-SVG <textobject type="text"> cards, headings, device labels, link labels,
// legends, objective boxes, AND plain text labels — zero dependency on minified lab-shell.<hash>.js.
// Zero innerHTML writes: strict safe DOM parsing/cloning + textContent only.

import { apiJSON } from '/ext/loader.js?v=evepnet201';

const SAFE_TAGS = new Set([
  'p', 'br', 'span', 'div', 'strong', 'b', 'em', 'i', 'u', 's', 'strike',
  'del', 'ins', 'sub', 'sup', 'small', 'big', 'mark', 'font', 'code', 'pre',
  'blockquote', 'hr', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'ul', 'ol', 'li',
  'table', 'thead', 'tbody', 'tfoot', 'tr', 'td', 'th', 'caption', 'colgroup',
  'col', 'a', 'img',
]);

const DROP_SUBTREE_TAGS = new Set([
  'script', 'style', 'template', 'iframe', 'frame', 'frameset', 'object',
  'embed', 'applet', 'svg', 'math', 'noscript', 'noembed', 'noframes',
  'textarea', 'select', 'option', 'button', 'input', 'form', 'link', 'meta',
  'base', 'title', 'head', 'video', 'audio', 'source', 'track', 'canvas',
  'picture', 'xmp', 'plaintext', 'dialog', 'slot', 'portal',
]);

const SAFE_CSS_PROPS = new Set([
  'color', 'background-color', 'background', 'background-image',
  'font', 'font-size', 'font-family', 'font-weight', 'font-style', 'font-variant',
  'text-decoration', 'text-decoration-line', 'text-decoration-color',
  'text-decoration-style', 'text-align', 'text-indent', 'text-transform',
  'text-shadow', 'line-height', 'letter-spacing', 'word-spacing',
  'white-space', 'vertical-align', 'direction', 'overflow', 'overflow-wrap',
  'word-break', 'visibility', 'margin', 'margin-top', 'margin-right',
  'margin-bottom', 'margin-left', 'padding', 'padding-top', 'padding-right',
  'padding-bottom', 'padding-left', 'border', 'border-top', 'border-right',
  'border-bottom', 'border-left', 'border-color', 'border-style', 'border-width',
  'border-top-color', 'border-right-color', 'border-bottom-color', 'border-left-color',
  'border-top-style', 'border-right-style', 'border-bottom-style', 'border-left-style',
  'border-top-width', 'border-right-width', 'border-bottom-width', 'border-left-width',
  'border-collapse', 'border-radius', 'border-top-left-radius',
  'border-top-right-radius', 'border-bottom-left-radius', 'border-bottom-right-radius',
  'box-shadow', 'box-sizing', 'outline', 'width', 'height', 'min-width',
  'min-height', 'max-width', 'max-height', 'display', 'flex-direction',
  'flex-wrap', 'justify-content', 'align-items', 'align-self', 'gap',
  'list-style-type', 'opacity', 'transform', 'transform-origin',
]);

const OUTER_CSS_PROPS = new Set(['position', 'top', 'left', 'right', 'bottom', 'z-index', 'cursor']);
const SAFE_POS_RE = /^(absolute|relative|static)$/i;
const SAFE_LEN_RE = /^-?\d+(?:\.\d+)?(?:px|%|em|rem|auto)$/i;
const SAFE_CURSOR_RE = /^(move|pointer|auto|default|text|grab|grabbing)$/i;
const SAFE_VISIBILITY_RE = /^(visible|hidden)$/i;
const BAD_CSS_VAL_RE = /url\s*\(|image\s*\(|image-set|element\s*\(|expression|javascript:|vbscript:|[<>\\{}@;]|\/\*/i;
const SAFE_DISPLAY_RE = /^(block|inline|inline-block|flex|inline-flex|grid|inline-grid|list-item|table|table-row|table-cell)$/i;
const SAFE_COLOR_OR_GRAD_RE = /^(#[0-9a-f]{3,8}|[a-z]+|(?:rgb|rgba|hsl|hsla)\([0-9.,%\s/]+\)|(?:repeating-)?(?:linear|radial|conic)-gradient\([^;{}<>\\]+\))$/i;
const SAFE_URL_RE = /^(https?:\/\/|mailto:|\/(?![\/\\])|#)/i;
const SAFE_IMG_SRC_RE = /^\/api\/labs\/session\/picturedata\?id=\d+$/;

const BLOCK_TAG_RE = /^(p|div|li|h[1-6]|td|th|blockquote|pre)$/i;
const INLINE_TAG_RE = /^(span|strong|b|em|i|u|s|strike|del|ins|sub|sup|small|big|mark|font|code|a)$/i;
const INHERITABLE_TEXT_PROPS = new Set([
  'font-size', 'font-family', 'font-weight', 'font-style', 'font-variant',
  'color', 'text-decoration', 'text-decoration-line', 'text-decoration-color',
  'text-decoration-style', 'letter-spacing', 'word-spacing', 'text-transform',
  'line-height',
]);
const MAX_CSS_VAL_LEN = 300;
const MAX_UNDO_STEPS = 50;

const FONT_CHOICES = [
  ['', 'Font'],
  ["'Segoe UI', Roboto, Arial, sans-serif", 'Segoe UI'],
  ['Consolas, ui-monospace, monospace', 'Consolas'],
  ['Georgia, Times New Roman, serif', 'Georgia'],
  ['Arial, Helvetica, sans-serif', 'Arial'],
  ['Inter, system-ui, sans-serif', 'Inter'],
];

const DARK_SWATCHES = [
  '#38bdf8', '#00e5ff', '#22c55e', '#f59e0b', '#f97316',
  '#a855f7', '#ff5252', '#cbd5e1', '#e2e8f0', '#0f172a',
];

const PADDING_PRESETS = [
  ['Compact', '4px 7px'],
  ['Normal', '8px 14px'],
  ['Spacious', '12px 22px'],
];

const SHADOW_PRESETS = [
  ['None', 'none'],
  ['Soft', '0 2px 6px rgba(0, 0, 0, 0.45)'],
  ['Glow', '0 0 12px rgba(56, 189, 248, 0.45)'],
  ['Elevated', '0 6px 18px -3px rgba(0, 0, 0, 0.75)'],
];

const COPY_STYLE_PROPS = [
  'background', 'background-color', 'background-image', 'color',
  'border', 'border-top', 'border-right', 'border-bottom', 'border-left',
  'border-width', 'border-style', 'border-color', 'border-top-color',
  'border-right-color', 'border-bottom-color', 'border-left-color',
  'border-radius', 'padding', 'box-shadow', 'font-family', 'font-size',
  'line-height', 'letter-spacing',
];

let initialized = false;
let canEditLab = true;
let fetchPatched = false;
let bypassFetchGuard = false;
let fetchSeq = 0;
let refreshTimer = 0;
let activeEditor = null;
let copiedCardStyle = null;

// deco numeric id string -> { id, name, enc, outerStyleMap, dataAttrs, innerHtml, rawHtml, isRich }
const textMeta = new Map();
const metaListeners = new Set();

export function subscribeTextMeta(cb) {
  if (typeof cb === 'function') {
    metaListeners.add(cb);
    if (textMeta.size > 0) cb(textMeta);
  }
  return () => metaListeners.delete(cb);
}

export function getTextMetaEntries() {
  return Array.from(textMeta.entries());
}

function notifyMetaListeners() {
  for (const cb of metaListeners) {
    try { cb(textMeta); } catch (_) {}
  }
}

function showToast(msg, ms = 2600) {
  const existing = document.getElementById('ep-rt-toast');
  if (existing) existing.remove();
  const t = document.createElement('div');
  t.id = 'ep-rt-toast';
  t.className = 'ep-pillbar';
  t.style.bottom = '54px';
  t.style.left = '50%';
  t.style.right = 'auto';
  t.style.transform = 'translateX(-50%)';
  t.style.zIndex = '2147483645';
  t.textContent = msg;
  document.body.appendChild(t);
  setTimeout(() => { if (document.body.contains(t)) t.remove(); }, ms);
}

function escAttr(s) {
  return String(s ?? '')
    .replace(/&/g, '&amp;')
    .replace(/"/g, '&quot;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;');
}

function decodeTextData(raw) {
  const s = String(raw ?? '').trim();
  if (!s) return { enc: 'raw', html: '' };
  if (/style/i.test(s) || /^<div\b/i.test(s)) {
    if (/^(?:&lt;|&#0*60;|&#x0*3c;)/i.test(s)) {
      const doc = new DOMParser().parseFromString(`<body>${s}</body>`, 'text/html');
      return { enc: 'entity', html: doc.body.textContent || '' };
    }
    return { enc: 'raw', html: s };
  }
  try {
    const pad = s + '='.repeat((4 - (s.length % 4)) % 4);
    const bin = atob(pad);
    const bytes = new Uint8Array(bin.length);
    for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
    let dec = new TextDecoder('utf-8', { fatal: false }).decode(bytes);
    if (!dec.includes('<') && /%3c/i.test(dec)) {
      try { dec = decodeURIComponent(dec); return { enc: 'b64+url', html: dec }; } catch (_) {}
    }
    return { enc: 'b64', html: dec };
  } catch (_) {
    return { enc: 'raw', html: s };
  }
}

function encodeTextData(html, enc) {
  // Emit ASCII numeric entities for non-ASCII chars so upstream lab-shell atob() never mojibakes UTF-8.
  const asciiHtml = String(html ?? '').replace(/[^\x00-\x7f]/g, (ch) => `&#${ch.codePointAt(0)};`);
  if (enc === 'b64' || enc === 'b64+url') {
    return btoa(asciiHtml);
  }
  return asciiHtml;
}

function parseStyleString(styleStr) {
  const map = new Map();
  if (!styleStr) return map;
  for (const part of String(styleStr).split(';')) {
    const idx = part.indexOf(':');
    if (idx < 0) continue;
    const k = part.slice(0, idx).trim().toLowerCase();
    const v = part.slice(idx + 1).trim();
    if (k && v) map.set(k, v);
  }
  return map;
}

function sanitizeStyleValue(prop, val, isOuter = false, isPaste = false) {
  const p = String(prop || '').trim().toLowerCase();
  let v = String(val || '').trim();
  if (!p || !v || v.length > MAX_CSS_VAL_LEN) return null;
  if (BAD_CSS_VAL_RE.test(v)) return null;
  if (isOuter && OUTER_CSS_PROPS.has(p)) {
    if (p === 'position') return SAFE_POS_RE.test(v) ? v : null;
    if (p === 'z-index') return /^-?\d{1,6}$/.test(v) ? v : null;
    if (p === 'cursor') return SAFE_CURSOR_RE.test(v) ? v : null;
    return SAFE_LEN_RE.test(v) ? v : null;
  }
  if (!SAFE_CSS_PROPS.has(p)) return null;
  if (isPaste && (p === 'position' || p === 'z-index' || p === 'top' || p === 'left' || p === 'right' || p === 'bottom' || p === 'background' || p === 'background-color' || p === 'background-image')) {
    return null; // Never let pasted HTML drop white background boxes or fixed overlays onto canvas cards
  }
  if (p === 'display' && !SAFE_DISPLAY_RE.test(v)) return null;
  if (p === 'visibility' && !SAFE_VISIBILITY_RE.test(v)) return null;
  if ((p === 'background' || p === 'background-image') && !SAFE_COLOR_OR_GRAD_RE.test(v)) return null;
  if (p === 'font-family' && v.includes('"') && v.includes("'")) {
    v = v.replace(/"/g, "'");
  }
  return v;
}

function serializeStyleMap(map, isOuter = false) {
  const out = [];
  for (const [k, v] of map.entries()) {
    const sv = sanitizeStyleValue(k, v, isOuter, false);
    if (sv) out.push(`${k}:${sv}`);
  }
  return out.length ? out.join('; ') + ';' : '';
}

function sanitizeElementInto(src, doc, dst, depth = 0, isPaste = false) {
  if (depth >= 64) {
    if (src.textContent) dst.appendChild(doc.createTextNode(src.textContent));
    return;
  }
  for (const ch of Array.from(src.childNodes)) {
    if (ch.nodeType === 3) {
      dst.appendChild(doc.createTextNode(ch.nodeValue || ''));
      continue;
    }
    if (ch.nodeType !== 1) continue;
    const tag = String(ch.localName || ch.tagName || '').toLowerCase();
    if (DROP_SUBTREE_TAGS.has(tag)) continue;
    if (!SAFE_TAGS.has(tag)) {
      sanitizeElementInto(ch, doc, dst, depth + 1, isPaste);
      continue;
    }
    if (tag === 'img' && !SAFE_IMG_SRC_RE.test(ch.getAttribute('src') || '')) continue;
    const el = doc.createElement(tag);
    const stMap = parseStyleString(ch.getAttribute('style') || '');
    const stOut = [];
    for (const [k, v] of stMap.entries()) {
      const sv = sanitizeStyleValue(k, v, false, isPaste);
      if (sv) stOut.push(`${k}:${sv}`);
    }
    if (stOut.length) el.setAttribute('style', stOut.join('; ') + ';');
    const align = ch.getAttribute('align');
    if (align && /^(left|right|center|justify)$/i.test(align)) el.setAttribute('align', align.toLowerCase());
    const dir = ch.getAttribute('dir');
    if (dir === 'ltr' || dir === 'rtl') el.setAttribute('dir', dir);
    if (!isPaste) {
      for (const attr of Array.from(ch.attributes)) {
        const an = attr.name.toLowerCase();
        if (an.startsWith('data-pnq-') && /^data-pnq-[a-z0-9-]+$/.test(an)) {
          el.setAttribute(an, String(attr.value || '').slice(0, 64));
        }
      }
    }
    if (tag === 'a') {
      const href = (ch.getAttribute('href') || '').trim();
      if (href && SAFE_URL_RE.test(href)) {
        el.setAttribute('href', href);
        el.setAttribute('target', '_blank');
        el.setAttribute('rel', 'noopener noreferrer');
      }
    } else if (tag === 'img') {
      el.setAttribute('src', ch.getAttribute('src') || '');
      el.setAttribute('alt', ch.getAttribute('alt') || '');
      el.setAttribute('draggable', 'false');
    } else if (tag === 'td' || tag === 'th') {
      for (const ca of ['colspan', 'rowspan']) {
        const cv = ch.getAttribute(ca);
        if (cv && /^\d{1,3}$/.test(cv)) el.setAttribute(ca, cv);
      }
    }
    sanitizeElementInto(ch, doc, el, depth + 1, isPaste);
    dst.appendChild(el);
  }
}

function isStyledPillSpan(el) {
  if (!el || el.nodeType !== 1 || el.tagName.toLowerCase() !== 'span') return false;
  const st = parseStyleString(el.getAttribute('style') || '');
  const bg = st.get('background-color') || st.get('background') || '';
  const hasBg = Boolean(bg && !/^(none|transparent|rgba\(\s*\d+\s*,\s*\d+\s*,\s*\d+\s*,\s*0(?:\.0+)?\s*\))$/i.test(bg));
  const hasBdr = Boolean((st.get('border') && !/^none$/i.test(st.get('border'))) || st.get('border-width') || st.get('border-top') || st.get('border-left'));
  const hasPad = Boolean(st.get('padding') && !/^0(?:px)?(?:\s+0(?:px)?)*$/i.test(st.get('padding')));
  return hasBg || hasBdr || hasPad;
}

function hasBlockDescendant(el) {
  if (!el || el.nodeType !== 1) return false;
  for (const ch of el.querySelectorAll('*')) {
    if (BLOCK_TAG_RE.test(ch.tagName)) return true;
  }
  return false;
}

function normalizeCardDom(root) {
  let changed = true;
  let guard = 0;
  while (changed && guard++ < 12) {
    changed = false;
    // 1. Unwrap any illegal <span> wrapping block elements (<div>, <p>, <h1>-<h6>, <li>, etc.)
    for (const sp of Array.from(root.querySelectorAll('span'))) {
      if (!sp.parentNode) continue;
      if (!isStyledPillSpan(sp) && hasBlockDescendant(sp)) {
        const spMap = parseStyleString(sp.getAttribute('style') || '');
        for (const ch of Array.from(sp.childNodes)) {
          if (ch.nodeType === 1) {
            const cMap = parseStyleString(ch.getAttribute('style') || '');
            for (const [k, v] of spMap.entries()) {
              if (INHERITABLE_TEXT_PROPS.has(k) && !cMap.has(k)) {
                ch.style.setProperty(k, v);
              }
            }
          }
          sp.parentNode.insertBefore(ch, sp);
        }
        sp.remove();
        changed = true;
      }
    }
    // 2. Remove truly empty spans (including orphaned empty colored badge pills)
    for (const sp of Array.from(root.querySelectorAll('span'))) {
      if (!sp.parentNode) continue;
      const hasMedia = Boolean(sp.querySelector('br, img, hr'));
      const txt = (sp.textContent || '').replace(/\u200b/g, '').trim();
      if (!hasMedia && !txt) {
        sp.remove();
        changed = true;
        continue;
      }
      const hasAttrs = Array.from(sp.attributes).some((a) => a.name !== 'style' || (a.value || '').trim() !== '');
      if (!hasAttrs) {
        while (sp.firstChild) sp.parentNode.insertBefore(sp.firstChild, sp);
        sp.remove();
        changed = true;
        continue;
      }
      // 3. Collapse identical single-child nested non-pill style spans: <span style="a"><span style="b">x</span></span>
      if (!isStyledPillSpan(sp) && sp.children.length === 1 && sp.childNodes.length === 1 && sp.firstElementChild.tagName.toLowerCase() === 'span') {
        const inner = sp.firstElementChild;
        if (!isStyledPillSpan(inner)) {
          const outerMap = parseStyleString(sp.getAttribute('style') || '');
          const innerMap = parseStyleString(inner.getAttribute('style') || '');
          const innerOnly = Array.from(inner.attributes).every((a) => a.name === 'style');
          const outerOnly = Array.from(sp.attributes).every((a) => a.name === 'style');
          if (innerOnly && outerOnly) {
            for (const [k, v] of innerMap.entries()) outerMap.set(k, v);
            const merged = serializeStyleMap(outerMap, false);
            if (merged) sp.setAttribute('style', merged);
            while (inner.firstChild) sp.appendChild(inner.firstChild);
            inner.remove();
            changed = true;
          }
        }
      }
    }
    // 4. Flatten single-child non-pill <span style="font-size:18px"> inside <p style="font-size:24px"> so CSS never fights itself
    for (const blk of Array.from(root.querySelectorAll('p, h1, h2, h3, h4, h5, h6'))) {
      if (!blk.parentNode) continue;
      const nonEmptyNodes = Array.from(blk.childNodes).filter((n) => !(n.nodeType === 3 && (n.nodeValue || '').replace(/\u200b/g, '').trim() === ''));
      if (nonEmptyNodes.length === 1 && nonEmptyNodes[0].nodeType === 1 && nonEmptyNodes[0].tagName.toLowerCase() === 'span') {
        const sp = nonEmptyNodes[0];
        if (!isStyledPillSpan(sp) && Array.from(sp.attributes).every((a) => a.name === 'style')) {
          const bMap = parseStyleString(blk.getAttribute('style') || '');
          const sMap = parseStyleString(sp.getAttribute('style') || '');
          let moved = false;
          for (const [k, v] of sMap.entries()) {
            if (INHERITABLE_TEXT_PROPS.has(k)) {
              bMap.set(k, v);
              moved = true;
            }
          }
          if (moved && Array.from(sMap.keys()).every((k) => INHERITABLE_TEXT_PROPS.has(k))) {
            const merged = serializeStyleMap(bMap, false);
            if (merged) blk.setAttribute('style', merged);
            while (sp.firstChild) blk.insertBefore(sp.firstChild, sp);
            sp.remove();
            changed = true;
          }
        }
      }
    }
    // 5. Remove completely empty orphaned blocks (<div>/<span> already emptied, trailing empty <p></p>)
    for (const el of Array.from(root.querySelectorAll('p, div'))) {
      if (!el.parentNode || el === root.firstElementChild) continue;
      if (el.querySelector('br, img, hr, table, ul, ol')) continue;
      if ((el.textContent || '').replace(/\u200b/g, '').trim() !== '') continue;
      // Keep decorative container boxes that explicitly have background/border/height
      const st = parseStyleString(el.getAttribute('style') || '');
      const isDecoBox = (st.has('background') || st.has('background-color') || st.has('border') || st.has('border-width')) && el.tagName.toLowerCase() === 'div';
      if (!isDecoBox) {
        el.remove();
        changed = true;
      }
    }
  }
}

function serializeSanitizedInnerHtml(containerEl) {
  const doc = document.implementation.createHTMLDocument('');
  const wrap = doc.createElement('div');
  sanitizeElementInto(containerEl, doc, wrap, 0, false);
  wrap.querySelectorAll('[contenteditable], [data-ep-hdr-fallback]').forEach((el) => {
    el.removeAttribute('contenteditable');
    el.removeAttribute('data-ep-hdr-fallback');
  });
  normalizeCardDom(wrap);
  return wrap.innerHTML;
}

export function isRichHtml(html, outerStyleMap = null) {
  const s = String(html || '');
  if (!s.trim()) return false;
  if (/<svg\b/i.test(s)) return false;
  if (/data-pnq-sop-hdr|pnq-executive-card|pnq-header-wrapper/i.test(s)) return true;
  const doc = new DOMParser().parseFromString(`<body>${s}</body>`, 'text/html');
  const outer = doc.body.firstElementChild;
  if (!outer) return false;
  const inner = outer.innerHTML || '';
  if (/<(div|span|table|thead|tbody|tr|td|th|ul|ol|li|strong|b|em|i|u|code|pre|blockquote|h[1-6]|hr)\b/i.test(inner)) {
    return true;
  }
  if (/<p\b[^>]*\bstyle\s*=/i.test(inner)) return true;
  if (outer.querySelectorAll('p').length >= 2) return true;
  const sm = outerStyleMap || parseStyleString(outer.getAttribute('style') || '');
  for (const key of ['border', 'border-top', 'border-left', 'border-right', 'border-bottom', 'box-shadow', 'background-color', 'background', 'border-radius']) {
    const v = sm.get(key);
    if (v && v !== 'none' && v !== 'transparent') return true;
  }
  return false;
}

function isPlainFlattenedHtml(html) {
  const doc = new DOMParser().parseFromString(`<body>${String(html || '')}</body>`, 'text/html');
  const outer = doc.body.firstElementChild;
  if (!outer) return true;
  const inner = outer.innerHTML || '';
  if (/<(div|span|table|ul|ol|li|strong|b|em|i|u|code|pre|blockquote|h[1-6]|hr)\b/i.test(inner)) return false;
  if (/<p\b[^>]*\bstyle\s*=/i.test(inner)) return false;
  return true;
}

function parseMeta(id, obj) {
  const rawData = String(obj?.data ?? '');
  if (!rawData) return null;
  const { enc, html } = decodeTextData(rawData);
  if (!html || /<svg\b/i.test(html)) return null;
  const doc = new DOMParser().parseFromString(`<body>${html}</body>`, 'text/html');
  const outer = doc.body.querySelector('div');
  if (!outer) return null;
  // Skip pure image-only decorations
  if (outer.querySelector('img') && !(outer.textContent || '').trim()) return null;
  const outerStyleMap = parseStyleString(outer.getAttribute('style') || '');
  const dataAttrs = {};
  for (const attr of Array.from(outer.attributes)) {
    const an = attr.name.toLowerCase();
    if (an.startsWith('data-pnq-') && /^data-pnq-[a-z0-9-]+$/.test(an)) {
      dataAttrs[an] = attr.value;
    }
  }
  const innerHtml = outer.innerHTML || '';
  return {
    id: String(id),
    name: String(obj?.name ?? outer.getAttribute('name') ?? ''),
    enc,
    outerStyleMap,
    dataAttrs,
    innerHtml,
    rawHtml: html,
    isRich: isRichHtml(html, outerStyleMap),
  };
}

function buildOuterHtml(meta, innerHtml, overrideStyleMap = null, overrideDataAttrs = null) {
  const sm = new Map(overrideStyleMap || meta.outerStyleMap);
  if (!sm.has('position')) sm.set('position', 'absolute');
  if (!sm.has('display')) sm.set('display', 'inline-block');
  if (!sm.has('cursor')) sm.set('cursor', 'move');
  if (!sm.has('z-index')) sm.set('z-index', '1002');
  const styleStr = serializeStyleMap(sm, true);
  const styleQuote = styleStr.includes('"') ? "'" : '"';
  const idEsc = escAttr(meta.id);
  const nameEsc = escAttr(meta.name || '');
  const dAttrs = overrideDataAttrs || meta.dataAttrs || {};
  let extraData = '';
  for (const [k, v] of Object.entries(dAttrs)) {
    if (/^data-pnq-[a-z0-9-]+$/.test(k)) {
      extraData += ` ${k}="${escAttr(v)}"`;
    }
  }
  return `<div id="customText${idEsc}" class="customShape customText context-menu ck-content" data-path="${idEsc}"${extraData} name="${nameEsc}" style=${styleQuote}${styleStr}${styleQuote}>${innerHtml}</div>`;
}

function parsePx(val) {
  const m = /(-?\d+(?:\.\d+)?)\s*px/i.exec(String(val || ''));
  return m ? parseFloat(m[1]) : null;
}

function normHex(raw, fallback = '#38bdf8') {
  if (!raw) return fallback;
  const s = String(raw).trim();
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

function parseAlpha(raw, fallback = 1) {
  const m = /rgba?\(\s*\d+\s*,\s*\d+\s*,\s*\d+\s*,\s*([0-9.]+)\s*\)/i.exec(String(raw || ''));
  if (!m) return /transparent/i.test(String(raw || '')) ? 0 : fallback;
  const a = parseFloat(m[1]);
  return Number.isFinite(a) ? Math.max(0, Math.min(1, a)) : fallback;
}

function hexAlphaToCss(hex, alphaPct) {
  const h = normHex(hex, '#0f172a').slice(1);
  const r = parseInt(h.slice(0, 2), 16);
  const g = parseInt(h.slice(2, 4), 16);
  const b = parseInt(h.slice(4, 6), 16);
  const a = Math.max(0, Math.min(100, Number(alphaPct))) / 100;
  if (a >= 0.995) return `#${h}`;
  return `rgba(${r}, ${g}, ${b}, ${Number(a.toFixed(2))})`;
}

function hexWithExactAlpha(hex, alpha) {
  const h = normHex(hex, '#38bdf8').slice(1);
  const r = parseInt(h.slice(0, 2), 16);
  const g = parseInt(h.slice(2, 4), 16);
  const b = parseInt(h.slice(4, 6), 16);
  const a = Math.max(0, Math.min(1, Number(alpha)));
  if (a >= 0.995) return `#${h}`;
  return `rgba(${r}, ${g}, ${b}, ${Number(a.toFixed(2))})`;
}

function liveNodeCoords(id, meta) {
  const el = document.querySelector(`.svelte-flow__node[data-id="deco_${CSS.escape(String(id))}"]`);
  if (el) {
    const m = /translate\(\s*(-?\d+(?:\.\d+)?)px\s*,\s*(-?\d+(?:\.\d+)?)px\s*\)/i.exec(el.style.transform || '');
    if (m) return { left: Math.round(parseFloat(m[1])), top: Math.round(parseFloat(m[2])) };
  }
  return {
    left: Math.round(parsePx(meta.outerStyleMap.get('left')) ?? 0),
    top: Math.round(parsePx(meta.outerStyleMap.get('top')) ?? 0),
  };
}

function liveNodeSize(id, meta) {
  const txtEl = document.querySelector(`.svelte-flow__node[data-id="deco_${CSS.escape(String(id))}"] .pnq-text`);
  if (txtEl) {
    const s = txtEl.getAttribute('style') || '';
    const w = /width\s*:\s*max-content/i.test(s) ? null : parsePx(parseStyleString(s).get('width'));
    const h = /height\s*:\s*auto/i.test(s) ? null : parsePx(parseStyleString(s).get('height'));
    return { width: w != null ? Math.round(w) : null, height: h != null ? Math.round(h) : null };
  }
  const mw = parsePx(meta.outerStyleMap.get('width'));
  const mh = parsePx(meta.outerStyleMap.get('height'));
  return { width: mw != null ? Math.round(mw) : null, height: mh != null ? Math.round(mh) : null };
}

function ensureRichStylesCSS() {
  if (document.getElementById('ep-rich-text-css')) return;
  const st = document.createElement('style');
  st.id = 'ep-rich-text-css';
  st.textContent = [
    '.pnq-text[data-ep-rich-card="1"] .pnq-text-body > div {',
    '  box-sizing: border-box !important;',
    '  max-width: none !important;',
    '}',
    '.pnq-text[data-ep-rich-card="1"][style*="width:"]:not([style*="width:max-content"]):not([style*="width: max-content"]) .pnq-text-body > div {',
    '  width: 100% !important;',
    '}',
    '.pnq-text[data-ep-rich-card="1"][style*="height:"]:not([style*="height:auto"]):not([style*="height: auto"]) .pnq-text-body > div {',
    '  min-height: 100% !important;',
    '  height: auto !important;',
    '}',
    '.pnq-text[data-ep-rich-card="1"][data-ep-card-center="1"][style*="height:"]:not([style*="height:auto"]):not([style*="height: auto"]) .pnq-text-body > div {',
    '  display: flex !important;',
    '  flex-direction: column !important;',
    '  justify-content: center !important;',
    '  align-items: center !important;',
    '}',
    '.ep-rt-editing { display: block !important; outline: 2px solid rgba(56, 189, 248, 0.92) !important; outline-offset: 2px; cursor: text !important; user-select: text !important; -webkit-user-select: text !important; pointer-events: auto !important; min-width: 24px; min-height: 16px; }',
    '.ep-rt-editing * { cursor: text !important; user-select: text !important; -webkit-user-select: text !important; }',
    '#ep-rt-toolbar {',
    '  position: fixed; z-index: 2147483640; display: flex; align-items: center; gap: 5px; flex-wrap: wrap; justify-content: center;',
    '  width: max-content; max-width: calc(100vw - 16px); box-sizing: border-box;',
    '  padding: 6px 9px; border-radius: 8px; background: rgba(15, 23, 42, 0.97); color: #e2e8f0;',
    '  border: 1px solid rgba(56, 189, 248, 0.55); box-shadow: 0 10px 28px rgba(0, 0, 0, 0.65);',
    '  font-family: "Segoe UI", Roboto, Arial, sans-serif; font-size: 12px; transform: translateX(-50%);',
    '}',
    '#ep-rt-toolbar select, #ep-rt-toolbar input[type="number"] {',
    '  background: rgba(30, 41, 59, 0.95); color: #f1f5f9; border: 1px solid rgba(148, 163, 184, 0.4);',
    '  border-radius: 4px; padding: 2px 4px; font-size: 11px; height: 24px;',
    '}',
    '#ep-rt-toolbar input[type="color"] { width: 22px; height: 22px; padding: 0; border: 1px solid rgba(255,255,255,0.35); border-radius: 4px; background: transparent; cursor: pointer; }',
    '#ep-rt-toolbar input[type="range"] { width: 44px; accent-color: #38bdf8; }',
    '#ep-rt-toolbar button {',
    '  background: rgba(30, 41, 59, 0.95); color: #e2e8f0; border: 1px solid rgba(148, 163, 184, 0.35);',
    '  border-radius: 4px; min-width: 24px; height: 24px; padding: 0 6px; cursor: pointer; font-size: 12px;',
    '}',
    '#ep-rt-toolbar button:hover { background: rgba(56, 189, 248, 0.25); border-color: #38bdf8; }',
    '#ep-rt-toolbar button.ep-rt-active { background: rgba(56, 189, 248, 0.35); border-color: #38bdf8; color: #fff; }',
    '#ep-rt-toolbar button.ep-rt-done { background: #0284c7; border-color: #38bdf8; color: #fff; font-weight: 700; }',
    '#ep-rt-toolbar button:disabled { opacity: 0.4; cursor: default; }',
    '#ep-rt-toolbar .ep-rt-sep { width: 1px; height: 18px; background: rgba(148, 163, 184, 0.3); }',
    '#ep-rt-toolbar .ep-rt-lbl { color: #94a3b8; font-size: 10px; user-select: none; }',
    '#ep-rt-card-popover {',
    '  position: fixed; z-index: 2147483641; display: flex; flex-direction: column; gap: 7px; width: 292px;',
    '  max-width: calc(100vw - 16px); padding: 10px 12px; border-radius: 8px; box-sizing: border-box;',
    '  background: rgba(15, 23, 42, 0.98); color: #e2e8f0; border: 1px solid rgba(56, 189, 248, 0.55);',
    '  box-shadow: 0 14px 36px rgba(0, 0, 0, 0.72); font-family: "Segoe UI", Roboto, Arial, sans-serif; font-size: 11px;',
    '}',
    '#ep-rt-card-popover .ep-pop-row { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; }',
    '#ep-rt-card-popover .ep-pop-lbl { color: #94a3b8; min-width: 52px; font-size: 10px; }',
    '#ep-rt-card-popover button, #ep-rt-card-popover select, #ep-rt-card-popover input[type="number"] {',
    '  background: rgba(30, 41, 59, 0.95); color: #f1f5f9; border: 1px solid rgba(148, 163, 184, 0.35);',
    '  border-radius: 4px; padding: 2px 6px; font-size: 11px; height: 23px; cursor: pointer;',
    '}',
    '#ep-rt-card-popover button:hover { background: rgba(56, 189, 248, 0.25); border-color: #38bdf8; }',
    '#ep-rt-card-popover .ep-swatch { width: 18px; height: 18px; min-width: 18px; padding: 0; border-radius: 4px; border: 1px solid rgba(255,255,255,0.35); }',
  ].join('\n');
  document.head.appendChild(st);
}

function tagRichCardsOnCanvas() {
  for (const [id, meta] of textMeta.entries()) {
    if (!meta.isRich) continue;
    const nd = document.querySelector(`.svelte-flow__node[data-id="deco_${CSS.escape(id)}"]`);
    if (!nd) continue;
    const pnqText = nd.querySelector('.pnq-text');
    const body = nd.querySelector('.pnq-text-body');
    if (!pnqText || !body) continue;
    const card = body.firstElementChild;
    if (!card || card.tagName.toLowerCase() !== 'div') continue;
    const st = parseStyleString(card.getAttribute('style') || '');
    const isCard = st.has('background') || st.has('background-color') || st.has('border') || st.has('border-top') || st.has('box-shadow');
    if (isCard) {
      pnqText.dataset.epRichCard = '1';
      if ((st.get('text-align') || '').toLowerCase() === 'center') {
        pnqText.dataset.epCardCenter = '1';
      } else {
        delete pnqText.dataset.epCardCenter;
      }
    }
  }
}

function findPrimaryCardEl(bodyEl, outerPnqText) {
  const first = bodyEl.firstElementChild;
  if (first && first.tagName.toLowerCase() === 'div') {
    const st = parseStyleString(first.getAttribute('style') || '');
    if (st.has('background') || st.has('background-color') || st.has('border') || st.has('border-top') || st.has('border-width') || st.has('box-shadow')) {
      return first;
    }
  }
  return outerPnqText;
}

function findActiveTargetEl(bodyEl, fallbackEl, blockOnly = false) {
  const sel = window.getSelection();
  if (!blockOnly && sel && sel.rangeCount > 0 && !sel.isCollapsed) {
    const r = sel.getRangeAt(0);
    if (bodyEl.contains(r.commonAncestorContainer)) {
      return { kind: 'range', range: r };
    }
  }
  if (sel && sel.anchorNode && bodyEl.contains(sel.anchorNode)) {
    let cur = sel.anchorNode.nodeType === 1 ? sel.anchorNode : sel.anchorNode.parentElement;
    const re = blockOnly ? BLOCK_TAG_RE : /^(p|div|span|li|h[1-6]|td|th|code|strong|b|em|i|u|blockquote|pre)$/i;
    while (cur && cur !== bodyEl && !re.test(cur.tagName)) {
      cur = cur.parentElement;
    }
    if (cur && cur !== bodyEl) return { kind: 'el', el: cur };
  }
  return { kind: 'el', el: fallbackEl };
}

function getDeepestTextParent(node, bodyEl, fallbackEl) {
  if (!node || !bodyEl.contains(node)) return fallbackEl;
  if (node.nodeType === 3) {
    return (node.parentElement && bodyEl.contains(node.parentElement)) ? node.parentElement : fallbackEl;
  }
  const walker = document.createTreeWalker(node, NodeFilter.SHOW_TEXT, {
    acceptNode: (n) => ((n.nodeValue || '').replace(/\u200b/g, '').trim() ? NodeFilter.FILTER_ACCEPT : NodeFilter.FILTER_REJECT),
  });
  const firstTxt = walker.nextNode();
  if (firstTxt && firstTxt.parentElement && bodyEl.contains(firstTxt.parentElement)) {
    return firstTxt.parentElement;
  }
  return (node !== bodyEl) ? node : fallbackEl;
}

function getEffectiveStyleEl(bodyEl, cardEl, savedRange) {
  if (savedRange && bodyEl.contains(savedRange.commonAncestorContainer)) {
    if (!savedRange.collapsed) {
      const startEl = getDeepestTextParent(savedRange.startContainer, bodyEl, cardEl);
      if (startEl && startEl !== bodyEl) {
        if (savedRange.startContainer.nodeType === 3 && savedRange.startOffset >= (savedRange.startContainer.nodeValue || '').length) {
          const tns = collectTextNodesInRange(savedRange, bodyEl);
          if (tns.length && tns[0].parentElement) return tns[0].parentElement;
        }
        return startEl;
      }
    }
    return getDeepestTextParent(savedRange.startContainer, bodyEl, cardEl);
  }
  const sel = window.getSelection();
  if (sel && sel.rangeCount > 0 && bodyEl.contains(sel.getRangeAt(0).commonAncestorContainer)) {
    const r = sel.getRangeAt(0);
    return getDeepestTextParent(r.startContainer, bodyEl, cardEl);
  }
  return cardEl;
}

function collectTextNodesInRange(range, bodyEl) {
  if (!range || !bodyEl) return [];
  const root = range.commonAncestorContainer.nodeType === 1
    ? range.commonAncestorContainer
    : range.commonAncestorContainer.parentElement;
  if (!root || !bodyEl.contains(root)) return [];
  const out = [];
  const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
  let node;
  while ((node = walker.nextNode())) {
    if (!(node.nodeValue || '').length) continue;
    try {
      if (!range.intersectsNode(node)) continue;
      // Exclude zero-length boundary intersections (startOffset at end or endOffset at 0)
      if (node === range.startContainer && range.startOffset >= node.nodeValue.length) continue;
      if (node === range.endContainer && range.endOffset <= 0) continue;
      out.push(node);
    } catch (_) {}
  }
  return out;
}

function clearDescendantStyleProp(el, prop) {
  if (!el || el.nodeType !== 1) return;
  for (const ch of el.querySelectorAll('*')) {
    ch.style.removeProperty(prop);
    if (prop === 'font-weight' && /^(STRONG|B)$/i.test(ch.tagName)) {
      ch.style.setProperty('font-weight', 'inherit');
    } else if (prop === 'font-style' && /^(EM|I)$/i.test(ch.tagName)) {
      ch.style.setProperty('font-style', 'inherit');
    }
  }
}

function findPrimaryTextLine(cardEl) {
  // For SOP headings & multi-line cards, prefer the primary headline <p> (largest font-size) over outer <div>
  const ps = Array.from(cardEl.querySelectorAll('p, h1, h2, h3, h4, h5, h6'))
    .filter((el) => (el.textContent || '').replace(/\u200b/g, '').trim() !== '');
  if (!ps.length) return cardEl;
  let best = ps[0];
  let bestSize = parseFloat(getComputedStyle(best).fontSize) || 0;
  for (const p of ps.slice(1)) {
    const sz = parseFloat(getComputedStyle(p).fontSize) || 0;
    if (sz > bestSize) { best = p; bestSize = sz; }
  }
  return best;
}

function applyStyleToSelectionOrBlock(bodyEl, cardEl, prop, value, savedRange = null, blockOnly = false) {
  // Block-level properties (e.g., text-align) always walk up to nearest block element
  if (blockOnly) {
    let targetEl = cardEl;
    if (savedRange && bodyEl.contains(savedRange.commonAncestorContainer)) {
      let cur = savedRange.startContainer.nodeType === 1 ? savedRange.startContainer : savedRange.startContainer.parentElement;
      while (cur && cur !== bodyEl && !BLOCK_TAG_RE.test(cur.tagName)) cur = cur.parentElement;
      if (cur && cur !== bodyEl) targetEl = cur;
    } else {
      const t = findActiveTargetEl(bodyEl, cardEl, true);
      if (t.kind === 'el') targetEl = t.el;
    }
    targetEl.style.setProperty(prop, value);
    if (prop === 'text-align' && targetEl === cardEl) {
      const pnq = bodyEl.closest('.pnq-text');
      if (pnq && pnq.dataset.epRichCard === '1') {
        if (value === 'center') pnq.dataset.epCardCenter = '1';
        else delete pnq.dataset.epCardCenter;
      }
    }
    return savedRange;
  }

  // Inline / text properties: NEVER wrap block elements (<div>, <p>, etc.) inside a <span>!
  let activeRange = null;
  if (savedRange && !savedRange.collapsed && bodyEl.contains(savedRange.commonAncestorContainer)) {
    activeRange = savedRange;
  } else {
    const sel = window.getSelection();
    if (sel && sel.rangeCount > 0 && !sel.isCollapsed && bodyEl.contains(sel.getRangeAt(0).commonAncestorContainer)) {
      activeRange = sel.getRangeAt(0).cloneRange();
    }
  }

  if (activeRange) {
    // Operate strictly on leaf text nodes inside the range — split ONLY boundary text nodes!
    let tNodes = collectTextNodesInRange(activeRange, bodyEl);
    if (!tNodes.length) {
      const fallbackEl = getDeepestTextParent(activeRange.startContainer, bodyEl, cardEl);
      fallbackEl.style.setProperty(prop, value);
      clearDescendantStyleProp(fallbackEl, prop);
      return activeRange;
    }
    let startOffset = activeRange.startContainer === tNodes[0] ? activeRange.startOffset : 0;
    let endOffset = activeRange.endContainer === tNodes[tNodes.length - 1] ? activeRange.endOffset : tNodes[tNodes.length - 1].nodeValue.length;

    const styledNodes = [];
    for (let i = 0; i < tNodes.length; i++) {
      let tn = tNodes[i];
      const len = (tn.nodeValue || '').length;
      if (len === 0) continue;
      let s = (i === 0) ? Math.max(0, Math.min(len, startOffset)) : 0;
      let e = (i === tNodes.length - 1) ? Math.max(0, Math.min(len, endOffset)) : len;
      if (s >= e) continue;
      if (!(tn.nodeValue.slice(s, e)).replace(/\u200b/g, '').trim()) continue;

      const fullNode = (s === 0 && e === len);
      const par = tn.parentElement;

      if (fullNode && par && par !== bodyEl && par !== cardEl) {
        // Check if parent is ONLY this text node (or a pure styled pill / heading line holding just this text)
        const nonEmptyKids = Array.from(par.childNodes).filter((n) => !(n.nodeType === 3 && (n.nodeValue || '') === ''));
        if (nonEmptyKids.length === 1 && (par.tagName.toLowerCase() === 'span' || BLOCK_TAG_RE.test(par.tagName) || INLINE_TAG_RE.test(par.tagName))) {
          par.style.setProperty(prop, value);
          clearDescendantStyleProp(par, prop);
          styledNodes.push(tn);
          continue;
        }
      }
      // Split partial text node without touching surrounding DOM structure or badge pills
      if (e < len) tn.splitText(e);
      if (s > 0) tn = tn.splitText(s);
      const p2 = tn.parentElement;
      if (p2 && p2 !== bodyEl && p2 !== cardEl && p2.tagName.toLowerCase() === 'span' && !isStyledPillSpan(p2) && p2.childNodes.length === 1) {
        p2.style.setProperty(prop, value);
      } else {
        const sp = document.createElement('span');
        sp.style.setProperty(prop, value);
        tn.parentNode.insertBefore(sp, tn);
        sp.appendChild(tn);
      }
      styledNodes.push(tn);
    }

    if (styledNodes.length > 0) {
      const nr = document.createRange();
      const first = styledNodes[0];
      const last = styledNodes[styledNodes.length - 1];
      nr.setStart(first, 0);
      nr.setEnd(last, (last.nodeValue || '').length);
      // NEVER call sel.addRange() on contenteditable while focus is inside a toolbar/popover control —
      // Chrome steals focus back to bodyEl, causing the next keystroke or Enter to wipe the selection!
      const ae = document.activeElement;
      const inToolbar = Boolean(ae && ae.closest && ae.closest('#ep-rt-toolbar, #ep-rt-card-popover'));
      if (!inToolbar) {
        try {
          const sel = window.getSelection();
          if (sel) { sel.removeAllRanges(); sel.addRange(nr); }
        } catch (_) {}
      }
      return nr.cloneRange();
    }
    return activeRange;
  }

  // Collapsed cursor: target the exact line/pill/element at the caret AND clear conflicting descendant overrides!
  let targetEl = cardEl;
  const srcRange = (savedRange && bodyEl.contains(savedRange.commonAncestorContainer)) ? savedRange : null;
  if (srcRange) {
    targetEl = getDeepestTextParent(srcRange.startContainer, bodyEl, cardEl);
  } else {
    const t = findActiveTargetEl(bodyEl, cardEl, false);
    if (t.kind === 'el') targetEl = t.el;
  }
  // Never stomp badge+title+subtitle hierarchy if cursor was somehow left on the outer card shell — target the headline line!
  if (targetEl === cardEl && cardEl !== bodyEl) {
    const hasMixedBlocks = cardEl.querySelectorAll('p, div, h1, h2, h3, h4, h5, h6').length >= 2;
    if (hasMixedBlocks) {
      targetEl = findPrimaryTextLine(cardEl);
    }
  }
  // If parent is a single-child <p> wrapping a non-pill <span>, update <p> and clear inner <span> override
  if (targetEl.tagName.toLowerCase() === 'span' && !isStyledPillSpan(targetEl) && targetEl.parentElement && BLOCK_TAG_RE.test(targetEl.parentElement.tagName) && targetEl.parentElement !== bodyEl && targetEl.parentElement !== cardEl) {
    const nonEmpty = Array.from(targetEl.parentElement.childNodes).filter((n) => !(n.nodeType === 3 && !(n.nodeValue || '').replace(/\u200b/g, '').trim()));
    if (nonEmpty.length === 1) {
      targetEl.style.removeProperty(prop);
      targetEl = targetEl.parentElement;
    }
  }
  targetEl.style.setProperty(prop, value);
  clearDescendantStyleProp(targetEl, prop);
  return savedRange;
}

function toggleInlineStyle(bodyEl, cardEl, prop, onVal, offVal, savedRange = null) {
  const refEl = getEffectiveStyleEl(bodyEl, cardEl, savedRange) || cardEl;
  const cs = getComputedStyle(refEl);
  let isOn = false;
  if (prop === 'font-weight') isOn = cs.fontWeight === 'bold' || parseInt(cs.fontWeight, 10) >= 600;
  else if (prop === 'font-style') isOn = cs.fontStyle === 'italic';
  else if (prop === 'text-decoration') isOn = (cs.textDecorationLine || cs.textDecoration || '').includes('underline');

  // B9: If turning off bold/italic/underline directly inside <strong>/<b>/<em>/<i>/<u>, unwrap cleanly
  if (isOn) {
    const tagMatch = prop === 'font-weight' ? /^(strong|b)$/i : prop === 'font-style' ? /^(em|i)$/i : /^u$/i;
    let cur = refEl;
    while (cur && cur !== bodyEl && cur !== cardEl) {
      if (tagMatch.test(cur.tagName)) {
        const p = cur.parentNode;
        const txt = cur.textContent;
        const first = cur.firstChild;
        const last = cur.lastChild;
        while (cur.firstChild) p.insertBefore(cur.firstChild, cur);
        cur.remove();
        if (first && last && txt) {
          try {
            const nr = document.createRange();
            nr.setStartBefore(first);
            nr.setEndAfter(last);
            const sel = window.getSelection();
            sel.removeAllRanges();
            sel.addRange(nr);
            return nr.cloneRange();
          } catch (_) {}
        }
        return null;
      }
      cur = cur.parentElement;
    }
  }
  return applyStyleToSelectionOrBlock(bodyEl, cardEl, prop, isOn ? offVal : onVal, savedRange, false);
}

// B6: Update accent border color while preserving translucent side-border alpha on SOP-style headers
function applyAccentBorderColor(cardEl, newHex) {
  const cs = getComputedStyle(cardEl);
  const wTop = parseFloat(cs.borderTopWidth) || 0;
  const wRight = parseFloat(cs.borderRightWidth) || 0;
  const wBottom = parseFloat(cs.borderBottomWidth) || 0;
  const wLeft = parseFloat(cs.borderLeftWidth) || 0;
  if (wTop === 0 && wRight === 0 && wBottom === 0 && wLeft === 0) {
    cardEl.style.setProperty('border', `1px solid ${newHex}`);
    return;
  }
  const hasTopAccent = wTop >= 2 && wTop > wRight && wRight > 0;
  if (hasTopAccent) {
    const sideAlpha = parseAlpha(cs.borderRightColor, 0.48);
    const sideCss = hexWithExactAlpha(newHex, sideAlpha);
    cardEl.style.setProperty('border-top-color', hexWithExactAlpha(newHex, parseAlpha(cs.borderTopColor, 1)));
    cardEl.style.setProperty('border-right-color', sideCss);
    cardEl.style.setProperty('border-bottom-color', sideCss);
    cardEl.style.setProperty('border-left-color', sideCss);
  } else {
    const curAlpha = parseAlpha(cs.borderTopColor, 1);
    cardEl.style.setProperty('border-color', hexWithExactAlpha(newHex, curAlpha));
  }
}

function positionToolbar(tb, nodeEl, popEl = null) {
  const rect = nodeEl.getBoundingClientRect();
  const tbW = Math.min(tb.offsetWidth || 720, window.innerWidth - 16);
  const tbH = tb.offsetHeight || 38;
  const cx = Math.max(tbW / 2 + 8, Math.min(window.innerWidth - tbW / 2 - 8, rect.left + rect.width / 2));
  tb.style.left = `${Math.round(cx)}px`;
  let tbTop;
  if (rect.top - tbH - 12 < 56) {
    tbTop = Math.round(Math.min(window.innerHeight - tbH - 48, Math.max(10, rect.bottom + 10)));
  } else {
    tbTop = Math.round(rect.top - tbH - 10);
  }
  tb.style.top = `${tbTop}px`;
  if (popEl && popEl.style.display !== 'none') {
    const pW = popEl.offsetWidth || 292;
    const pH = popEl.offsetHeight || 220;
    let px = Math.max(8, Math.min(window.innerWidth - pW - 8, cx - pW / 2));
    let py = (tbTop + tbH + 8 + pH <= window.innerHeight - 10) ? tbTop + tbH + 8 : Math.max(8, tbTop - pH - 8);
    // Avoid covering the live card preview when there is horizontal room beside the card
    if (rect.right + 12 + pW <= window.innerWidth - 8) {
      px = Math.round(rect.right + 12);
      py = Math.max(8, Math.min(window.innerHeight - pH - 10, Math.round(rect.top)));
    } else if (rect.left - 12 - pW >= 8) {
      px = Math.round(rect.left - 12 - pW);
      py = Math.max(8, Math.min(window.innerHeight - pH - 10, Math.round(rect.top)));
    }
    popEl.style.left = `${Math.round(px)}px`;
    popEl.style.top = `${Math.round(py)}px`;
  }
}

function isLockedOrReadonly() {
  return Boolean(Number(window.LOCK || 0) !== 0 || !canEditLab);
}

function closeActiveEditor(restore = false) {
  if (!activeEditor) return;
  const ed = activeEditor;
  activeEditor = null;
  clearTimeout(ed.undoTimer);
  if (ed.sizeUndoTimer) clearTimeout(ed.sizeUndoTimer);
  document.removeEventListener('pointerdown', ed.onOutsidePointer, true);
  document.removeEventListener('keydown', ed.onKeyDown, true);
  document.removeEventListener('selectionchange', ed.onSelChange);
  window.removeEventListener('resize', ed.onReposition);
  if (ed.rafId) cancelAnimationFrame(ed.rafId);
  ed.bodyEl.removeEventListener('input', ed.onInnerInput, true);
  ed.bodyEl.removeEventListener('paste', ed.onPaste, true);
  ed.bodyEl.removeEventListener('mousedown', ed.onInnerStop, true);
  ed.bodyEl.removeEventListener('pointerdown', ed.onInnerStop, true);
  ed.bodyEl.removeAttribute('contenteditable');
  ed.bodyEl.classList.remove('ep-rt-editing');
  ed.bodyEl.style.display = ed.origDisplay || '';
  ed.nodeEl.classList.remove('nodrag', 'nopan');
  if (ed.popoverEl) ed.popoverEl.remove();
  ed.toolbarEl.remove();
  if (restore && ed.savedNodes) {
    while (ed.bodyEl.firstChild) ed.bodyEl.removeChild(ed.bodyEl.firstChild);
    for (const n of ed.savedNodes) ed.bodyEl.appendChild(n);
    ed.pnqText.setAttribute('style', ed.savedOuterStyle);
  }
}

function buildNextOuterStyleMap(ed) {
  const { id, meta, pnqText, cardEl, savedOuterStyleMap, rotVal } = ed;
  const coords = liveNodeCoords(id, meta);
  const sz = liveNodeSize(id, meta);
  const nextStyle = new Map(meta.outerStyleMap);
  nextStyle.set('top', `${coords.top}px`);
  nextStyle.set('left', `${coords.left}px`);
  if (sz.width != null) nextStyle.set('width', `${sz.width}px`);
  if (sz.height != null) {
    // Auto-expand fixed height if font-size edits made content taller so text is never clipped!
    const contentH = (cardEl && cardEl !== pnqText) ? Math.ceil(cardEl.scrollHeight || 0) : 0;
    nextStyle.set('height', `${Math.max(sz.height, contentH)}px`);
  }
  // B7: Copy ALL changed/added/removed SAFE_CSS_PROPS when cardEl === pnqText
  if (cardEl === pnqText) {
    const liveOuter = parseStyleString(pnqText.getAttribute('style') || '');
    for (const p of SAFE_CSS_PROPS) {
      if (p === 'width' || p === 'height' || p === 'transform' || p === 'transform-origin') continue;
      const before = savedOuterStyleMap.get(p) || '';
      const now = liveOuter.get(p) || '';
      if (now !== before) {
        if (now) nextStyle.set(p, now);
        else nextStyle.delete(p);
      }
    }
  }
  const rInt = Math.round(Number(rotVal) || 0);
  if (rInt !== 0) {
    nextStyle.set('transform', `rotate(${rInt}deg)`);
    nextStyle.set('transform-origin', 'center center');
  } else if (nextStyle.has('transform') && /rotate\(/i.test(nextStyle.get('transform') || '')) {
    nextStyle.delete('transform');
    nextStyle.delete('transform-origin');
  }
  return nextStyle;
}

async function commitActiveEditor() {
  if (!activeEditor) return;
  const ed = activeEditor;
  // B15: Re-check lock state at save time
  if (isLockedOrReadonly()) {
    closeActiveEditor(true);
    showToast('Lab is locked or read-only — edit discarded.');
    return;
  }
  if (typeof ed.flushSize === 'function') ed.flushSize();
  const { id, meta, bodyEl, pnqText, savedOuterStyle, baseline } = ed;
  const sanitizedInner = serializeSanitizedInnerHtml(bodyEl);
  const nextStyle = buildNextOuterStyleMap(ed);
  const nextStyleSig = serializeStyleMap(nextStyle, true);

  // B2: Skip network POST & sanitizer churn when nothing actually changed
  if (sanitizedInner === baseline.inner && nextStyleSig === baseline.outerStyleSig && ed.rotVal === baseline.rotVal) {
    closeActiveEditor(false);
    return;
  }

  // B12: Clone dataAttrs so failed POST never mutates cached meta
  const nextDataAttrs = Object.assign({}, meta.dataAttrs || {});
  const nmLow = String(meta.name || '').trim().toLowerCase();
  if (nmLow === 'lab_header' || nmLow === 'title banner' || /pnq-executive-card|pnq-header-wrapper/i.test(meta.rawHtml || '')) {
    nextDataAttrs['data-pnq-sop-hdr'] = '1';
  }
  const fullHtml = buildOuterHtml(meta, sanitizedInner, nextStyle, nextDataAttrs);
  const encoded = encodeTextData(fullHtml, meta.enc);

  closeActiveEditor(false);
  try {
    bypassFetchGuard = true;
    await apiJSON('/api/labs/session/textobjects/edit', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ id: String(id), name: meta.name, data: encoded }),
    });
    const updated = parseMeta(id, { name: meta.name, data: encoded });
    if (updated) textMeta.set(String(id), updated);
    tagRichCardsOnCanvas();
    notifyMetaListeners();
    document.dispatchEvent(new CustomEvent('pnq:decoration-changed'));
    scheduleRefresh(220);
    showToast('Card saved.', 1400);
  } catch (err) {
    pnqText.setAttribute('style', savedOuterStyle);
    showToast(`Save failed: ${err?.message || 'error'}`, 3500);
  } finally {
    bypassFetchGuard = false;
  }
}

function captureSnapshot(ed) {
  return {
    nodes: Array.from(ed.bodyEl.childNodes).map((n) => n.cloneNode(true)),
    html: ed.bodyEl.innerHTML,
    outerStyle: ed.pnqText.getAttribute('style') || '',
    rotVal: ed.rotVal,
  };
}

function pushUndoSnapshot(ed) {
  if (!ed || ed.restoring) return;
  const snap = captureSnapshot(ed);
  const cur = ed.undoIdx >= 0 ? ed.undoStack[ed.undoIdx] : null;
  if (cur && cur.html === snap.html && cur.outerStyle === snap.outerStyle && cur.rotVal === snap.rotVal) {
    return; // Never push duplicate consecutive snapshots (e.g. Enter + blur firing back-to-back)
  }
  if (ed.undoIdx < ed.undoStack.length - 1) {
    ed.undoStack.splice(ed.undoIdx + 1);
  }
  ed.undoStack.push(snap);
  if (ed.undoStack.length > MAX_UNDO_STEPS) {
    ed.undoStack.shift();
  }
  ed.undoIdx = ed.undoStack.length - 1;
  if (ed.updateUndoBtns) ed.updateUndoBtns();
}

function restoreUndoSnapshot(ed, idx) {
  if (!ed || idx < 0 || idx >= ed.undoStack.length) return;
  clearTimeout(ed.undoTimer);
  const snap = ed.undoStack[idx];
  ed.restoring = true;
  try {
    while (ed.bodyEl.firstChild) ed.bodyEl.removeChild(ed.bodyEl.firstChild);
    for (const n of snap.nodes) ed.bodyEl.appendChild(n.cloneNode(true));
    ed.pnqText.setAttribute('style', snap.outerStyle);
    ed.rotVal = snap.rotVal;
    ed.cardEl = findPrimaryCardEl(ed.bodyEl, ed.pnqText);
    ed.undoIdx = idx;
    if (document.activeElement !== ed.bodyEl) {
      try { ed.bodyEl.focus({ preventScroll: true }); } catch (_) {}
    }
    if (ed.syncToolbarState) ed.syncToolbarState();
    if (ed.updateUndoBtns) ed.updateUndoBtns();
  } finally {
    ed.restoring = false;
  }
}

function rangeCoversAllCardContent(range, cardEl) {
  if (!range || !cardEl) return false;
  const totalTxt = (cardEl.textContent || '').replace(/\u200b/g, '').trim();
  if (!totalTxt) return true;
  const selTxt = range.toString().replace(/\u200b/g, '').trim();
  if (selTxt && selTxt.length >= totalTxt.length) return true;
  try {
    const cr = document.createRange();
    cr.selectNodeContents(cardEl);
    return range.compareBoundaryPoints(Range.START_TO_START, cr) <= 0
      && range.compareBoundaryPoints(Range.END_TO_END, cr) >= 0;
  } catch (_) {
    return false;
  }
}

function ensureCardShellAlive(ed) {
  if (ed.cardEl === ed.pnqText || ed.bodyEl.contains(ed.cardEl)) return;
  const shell = ed.savedCardShell ? ed.savedCardShell.cloneNode(false) : document.createElement('div');
  const txt = (ed.bodyEl.textContent || '').replace(/\u200b/g, '') || '\u200b';
  while (ed.bodyEl.firstChild) ed.bodyEl.removeChild(ed.bodyEl.firstChild);
  shell.textContent = txt;
  ed.bodyEl.appendChild(shell);
  ed.cardEl = shell;
  try {
    const r = document.createRange();
    r.selectNodeContents(shell);
    r.collapse(false);
    const sel = window.getSelection();
    sel.removeAllRanges();
    sel.addRange(r);
  } catch (_) {}
}

function openRichInlineEditor(id) {
  if (isLockedOrReadonly()) return false;
  const meta = textMeta.get(String(id));
  if (!meta) return false; // #8: Handles BOTH rich cards AND plain textobjects!
  const nodeEl = document.querySelector(`.svelte-flow__node[data-id="deco_${CSS.escape(String(id))}"]`);
  if (!nodeEl) return false;
  const pnqText = nodeEl.querySelector('.pnq-text');
  const bodyEl = nodeEl.querySelector('.pnq-text-body');
  if (!pnqText || !bodyEl) return false;

  if (activeEditor) {
    if (activeEditor.id === String(id)) return true;
    closeActiveEditor(false);
  }

  const savedNodes = Array.from(bodyEl.childNodes).map((n) => n.cloneNode(true));
  const savedOuterStyle = pnqText.getAttribute('style') || '';
  const savedOuterStyleMap = parseStyleString(savedOuterStyle);
  const preNormInner = bodyEl.innerHTML;
  // Self-heal any legacy span-wrapping-block or empty ghost pills immediately upon opening
  normalizeCardDom(bodyEl);
  const didSelfHeal = bodyEl.innerHTML !== preNormInner;
  const cardEl = findPrimaryCardEl(bodyEl, pnqText);
  const savedCardShell = cardEl !== pnqText ? cardEl.cloneNode(false) : null;

  if (cardEl !== pnqText) {
    cardEl.style.minHeight = cardEl.style.minHeight || '16px';
  }
  const origDisplay = bodyEl.style.display;
  bodyEl.style.display = 'block';
  nodeEl.classList.add('nodrag', 'nopan');
  bodyEl.classList.add('ep-rt-editing');
  bodyEl.setAttribute('contenteditable', 'true');

  let savedRange = null;
  let rotVal = 0;
  const mr = /rotate\(\s*(-?\d+(?:\.\d+)?)deg\s*\)/i.exec(meta.outerStyleMap.get('transform') || '');
  if (mr) rotVal = Math.round(parseFloat(mr[1]));

  const baseline = {
    inner: didSelfHeal ? preNormInner : serializeSanitizedInnerHtml(bodyEl),
    rotVal,
    outerStyleSig: '',
  };

  // Build floating WYSIWYG toolbar (zero innerHTML)
  const tb = document.createElement('div');
  tb.id = 'ep-rt-toolbar';
  tb.setAttribute('role', 'toolbar');
  tb.setAttribute('aria-label', 'Card text formatting');

  const pop = document.createElement('div');
  pop.id = 'ep-rt-card-popover';
  pop.style.display = 'none';

  const captureSel = () => {
    const sel = window.getSelection();
    if (sel && sel.rangeCount > 0 && bodyEl.contains(sel.getRangeAt(0).commonAncestorContainer)) {
      savedRange = sel.getRangeAt(0).cloneRange();
    }
  };
  const keepFocus = (el) => {
    el.addEventListener('pointerdown', captureSel, true);
    el.addEventListener('mousedown', (ev) => {
      captureSel();
      if (el.tagName !== 'SELECT' && el.tagName !== 'INPUT') ev.preventDefault();
    });
    if (el.tagName === 'SELECT' || el.tagName === 'INPUT') {
      el.addEventListener('focus', captureSel, true);
    }
  };
  const sep = () => {
    const s = document.createElement('span');
    s.className = 'ep-rt-sep';
    return s;
  };
  const lbl = (t) => {
    const s = document.createElement('span');
    s.className = 'ep-rt-lbl';
    s.textContent = t;
    return s;
  };
  const mkBtn = (txt, title, onClick, cls = '') => {
    const b = document.createElement('button');
    b.type = 'button';
    b.textContent = txt;
    b.title = title;
    if (cls) b.className = cls;
    keepFocus(b);
    b.onclick = onClick;
    return b;
  };
  const getLiveCard = () => (activeEditor ? activeEditor.cardEl : cardEl);
  const recordChange = () => { if (activeEditor) { pushUndoSnapshot(activeEditor); syncToolbarState(); } };

  const bUndo = mkBtn('↶', 'Undo (Ctrl+Z)', () => { if (activeEditor) restoreUndoSnapshot(activeEditor, activeEditor.undoIdx - 1); });
  const bRedo = mkBtn('↷', 'Redo (Ctrl+Y)', () => { if (activeEditor) restoreUndoSnapshot(activeEditor, activeEditor.undoIdx + 1); });

  const fontSel = document.createElement('select');
  fontSel.title = 'Font family';
  keepFocus(fontSel);
  for (const [val, label] of FONT_CHOICES) {
    const op = document.createElement('option');
    op.value = val;
    op.textContent = label;
    fontSel.appendChild(op);
  }
  fontSel.addEventListener('change', () => {
    if (fontSel.value) {
      savedRange = applyStyleToSelectionOrBlock(bodyEl, getLiveCard(), 'font-family', fontSel.value, savedRange) || savedRange;
      recordChange();
    }
    if (savedRange && bodyEl.contains(savedRange.commonAncestorContainer)) {
      try {
        const sel = window.getSelection();
        sel.removeAllRanges();
        sel.addRange(savedRange);
      } catch (_) {}
    }
    bodyEl.focus({ preventScroll: true });
  });

  const csCard = getComputedStyle(findPrimaryTextLine(cardEl));
  const sizeInp = document.createElement('input');
  sizeInp.type = 'number';
  sizeInp.min = '6';
  sizeInp.max = '96';
  sizeInp.step = '1';
  sizeInp.style.width = '46px';
  sizeInp.title = 'Font size (px)';
  sizeInp.value = String(Math.round(parseFloat(csCard.fontSize) || 12));
  keepFocus(sizeInp);
  let sizeUndoTimer = 0;
  let lastAppliedSize = Math.round(parseFloat(csCard.fontSize) || 12);
  const applySizeValue = (commitClamp) => {
    if (!activeEditor) return;
    const raw = String(sizeInp.value || '').trim();
    if (!raw) return;
    const parsed = Number(raw);
    if (!Number.isFinite(parsed)) return;
    // While typing a 2-digit number (e.g. "3" on the way to "32"), do NOT clamp to 6px mid-keystroke!
    if (!commitClamp && (parsed < 6 || parsed > 96)) return;
    const n = Math.max(6, Math.min(96, Math.round(parsed)));
    if (commitClamp) sizeInp.value = String(n);
    if (n === lastAppliedSize && !commitClamp) return;
    lastAppliedSize = n;
    savedRange = applyStyleToSelectionOrBlock(bodyEl, getLiveCard(), 'font-size', `${n}px`, savedRange) || savedRange;
    clearTimeout(sizeUndoTimer);
    if (commitClamp) {
      recordChange();
    } else {
      sizeUndoTimer = setTimeout(() => { if (activeEditor) { pushUndoSnapshot(activeEditor); syncToolbarState(); } }, 220);
    }
  };
  const flushSize = () => applySizeValue(true);
  sizeInp.addEventListener('input', () => applySizeValue(false));
  sizeInp.addEventListener('change', () => applySizeValue(true));
  sizeInp.addEventListener('blur', () => applySizeValue(true));
  sizeInp.addEventListener('keydown', (ev) => {
    if (ev.key === 'Enter') {
      ev.preventDefault();
      ev.stopPropagation();
      applySizeValue(true);
      bodyEl.focus({ preventScroll: true });
      if (savedRange && bodyEl.contains(savedRange.commonAncestorContainer)) {
        try {
          const sel = window.getSelection();
          sel.removeAllRanges();
          sel.addRange(savedRange);
        } catch (_) {}
      }
    }
  });

  const bBold = mkBtn('B', 'Bold (Ctrl+B)', () => {
    savedRange = toggleInlineStyle(bodyEl, getLiveCard(), 'font-weight', '700', 'normal', savedRange) || savedRange;
    recordChange();
  });
  bBold.style.fontWeight = '700';
  const bItal = mkBtn('I', 'Italic (Ctrl+I)', () => {
    savedRange = toggleInlineStyle(bodyEl, getLiveCard(), 'font-style', 'italic', 'normal', savedRange) || savedRange;
    recordChange();
  });
  bItal.style.fontStyle = 'italic';
  const bUnd = mkBtn('U', 'Underline (Ctrl+U)', () => {
    savedRange = toggleInlineStyle(bodyEl, getLiveCard(), 'text-decoration', 'underline', 'none', savedRange) || savedRange;
    recordChange();
  });
  bUnd.style.textDecoration = 'underline';

  const txtClr = document.createElement('input');
  txtClr.type = 'color';
  txtClr.title = 'Text color';
  txtClr.value = normHex(csCard.color, '#e2e8f0');
  keepFocus(txtClr);
  txtClr.addEventListener('input', () => {
    savedRange = applyStyleToSelectionOrBlock(bodyEl, getLiveCard(), 'color', txtClr.value, savedRange) || savedRange;
  });
  txtClr.addEventListener('change', recordChange);

  const bgRaw = cardEl.style.backgroundColor || cardEl.style.background || csCard.backgroundColor;
  const bgClr = document.createElement('input');
  bgClr.type = 'color';
  bgClr.title = 'Card fill color';
  bgClr.value = normHex(bgRaw, '#0f172a');
  const bgOp = document.createElement('input');
  bgOp.type = 'range';
  bgOp.min = '0';
  bgOp.max = '100';
  bgOp.title = 'Card fill opacity %';
  bgOp.value = String(Math.round(parseAlpha(bgRaw, 0.9) * 100));
  const applyBg = () => {
    const c = getLiveCard();
    c.style.removeProperty('background');
    c.style.setProperty('background-color', hexAlphaToCss(bgClr.value, bgOp.value));
  };
  bgClr.addEventListener('input', applyBg);
  bgClr.addEventListener('change', recordChange);
  bgOp.addEventListener('input', applyBg);
  bgOp.addEventListener('change', recordChange);

  const bdrRaw = cardEl.style.borderTopColor || cardEl.style.borderColor || cardEl.style.border || csCard.borderTopColor || '#38bdf8';
  const bdrClr = document.createElement('input');
  bdrClr.type = 'color';
  bdrClr.title = 'Card border / accent color (preserves side-border alpha)';
  bdrClr.value = normHex(bdrRaw, '#38bdf8');
  bdrClr.addEventListener('input', () => applyAccentBorderColor(getLiveCard(), bdrClr.value));
  bdrClr.addEventListener('change', recordChange);

  // B3: Alignment always walks up to nearest block element (blockOnly=true)
  const aLeft = mkBtn('L', 'Align left', () => {
    applyStyleToSelectionOrBlock(bodyEl, getLiveCard(), 'text-align', 'left', savedRange, true);
    recordChange();
  });
  const aCtr = mkBtn('C', 'Align center', () => {
    applyStyleToSelectionOrBlock(bodyEl, getLiveCard(), 'text-align', 'center', savedRange, true);
    recordChange();
  });
  const aRight = mkBtn('R', 'Align right', () => {
    applyStyleToSelectionOrBlock(bodyEl, getLiveCard(), 'text-align', 'right', savedRange, true);
    recordChange();
  });

  const rotInp = document.createElement('input');
  rotInp.type = 'number';
  rotInp.min = '-180';
  rotInp.max = '180';
  rotInp.step = '5';
  rotInp.style.width = '46px';
  rotInp.title = 'Rotation degrees';
  rotInp.value = String(rotVal);
  rotInp.addEventListener('input', () => {
    rotVal = Math.max(-180, Math.min(180, Math.round(Number(rotInp.value) || 0)));
    if (activeEditor) activeEditor.rotVal = rotVal;
    pnqText.style.transform = rotVal ? `rotate(${rotVal}deg)` : '';
    pnqText.style.transformOrigin = rotVal ? 'center center' : '';
  });
  rotInp.addEventListener('change', recordChange);

  // #5 Expandable Card Style Popover + #6 Format Painter + #7 Swatches
  const bCard = mkBtn('Card ▾', 'Border width/style, radius, padding, shadow, swatches & style painter', () => {
    const show = pop.style.display === 'none';
    pop.style.display = show ? 'flex' : 'none';
    bCard.classList.toggle('ep-rt-active', show);
    if (show) {
      syncPopoverState();
      positionToolbar(tb, nodeEl, pop);
    }
  });

  const bDone = mkBtn('✓', 'Save (Ctrl+Enter)', () => commitActiveEditor(), 'ep-rt-done');
  const bCancel = mkBtn('✕', 'Cancel (Esc)', () => closeActiveEditor(true));

  tb.append(
    bUndo, bRedo, sep(),
    fontSel, sizeInp, bBold, bItal, bUnd,
    sep(), lbl('A'), txtClr,
    sep(), lbl('Fill'), bgClr, bgOp,
    sep(), lbl('Bdr'), bdrClr,
    sep(), aLeft, aCtr, aRight,
    sep(), lbl('°'), rotInp,
    sep(), bCard,
    sep(), bDone, bCancel,
  );

  // Populate #5 / #6 / #7 Card Popover
  const mkPopRow = (labelText, ...els) => {
    const row = document.createElement('div');
    row.className = 'ep-pop-row';
    const l = document.createElement('span');
    l.className = 'ep-pop-lbl';
    l.textContent = labelText;
    row.append(l, ...els);
    return row;
  };

  const bdrW = document.createElement('input');
  bdrW.type = 'number';
  bdrW.min = '0';
  bdrW.max = '6';
  bdrW.step = '1';
  bdrW.style.width = '46px';
  const bdrSty = document.createElement('select');
  for (const s of ['solid', 'dashed', 'dotted', 'none']) {
    const op = document.createElement('option');
    op.value = s;
    op.textContent = s;
    bdrSty.appendChild(op);
  }
  const applyBdrWS = () => {
    const c = getLiveCard();
    const w = Math.max(0, Math.min(6, Math.round(Number(bdrW.value) || 0)));
    if (w === 0 || bdrSty.value === 'none') {
      c.style.setProperty('border', 'none');
    } else {
      c.style.setProperty('border-width', `${w}px`);
      c.style.setProperty('border-style', bdrSty.value);
      if (!parseFloat(getComputedStyle(c).borderTopWidth)) {
        c.style.setProperty('border-color', bdrClr.value);
      }
    }
    recordChange();
  };
  bdrW.addEventListener('change', applyBdrWS);
  bdrSty.addEventListener('change', applyBdrWS);

  const radInp = document.createElement('input');
  radInp.type = 'number';
  radInp.min = '0';
  radInp.max = '24';
  radInp.step = '1';
  radInp.style.width = '46px';
  radInp.addEventListener('change', () => {
    const r = Math.max(0, Math.min(24, Math.round(Number(radInp.value) || 0)));
    getLiveCard().style.setProperty('border-radius', `${r}px`);
    recordChange();
  });

  const padBtns = PADDING_PRESETS.map(([name, val]) => mkBtn(name, `Padding: ${val}`, () => {
    getLiveCard().style.setProperty('padding', val);
    recordChange();
  }));
  const shdBtns = SHADOW_PRESETS.map(([name, val]) => mkBtn(name, `Shadow: ${val}`, () => {
    getLiveCard().style.setProperty('box-shadow', val);
    recordChange();
  }));

  const swTarget = document.createElement('select');
  for (const [v, t] of [['text', 'Text'], ['fill', 'Fill'], ['border', 'Border']]) {
    const op = document.createElement('option');
    op.value = v;
    op.textContent = t;
    swTarget.appendChild(op);
  }
  const swWrap = document.createElement('div');
  swWrap.style.display = 'flex';
  swWrap.style.gap = '4px';
  swWrap.style.flexWrap = 'wrap';
  for (const hex of DARK_SWATCHES) {
    const sw = document.createElement('button');
    sw.type = 'button';
    sw.className = 'ep-swatch';
    sw.style.background = hex;
    sw.title = hex;
    keepFocus(sw);
    sw.onclick = () => {
      const mode = swTarget.value;
      if (mode === 'text') {
        txtClr.value = hex;
        savedRange = applyStyleToSelectionOrBlock(bodyEl, getLiveCard(), 'color', hex, savedRange) || savedRange;
      } else if (mode === 'fill') {
        bgClr.value = hex;
        applyBg();
      } else {
        bdrClr.value = hex;
        applyAccentBorderColor(getLiveCard(), hex);
      }
      recordChange();
    };
    swWrap.appendChild(sw);
  }

  const bCopyStyle = mkBtn('Copy Style', 'Copy card visual style', () => {
    const c = getLiveCard();
    const cs = getComputedStyle(c);
    const snap = {};
    for (const prop of COPY_STYLE_PROPS) {
      const inlineVal = c.style.getPropertyValue(prop);
      const val = inlineVal || cs.getPropertyValue(prop);
      if (val && sanitizeStyleValue(prop, val, false, false)) snap[prop] = val;
    }
    copiedCardStyle = snap;
    window.__epCopiedCardStyle = snap;
    bPasteStyle.disabled = false;
    showToast('Card style copied.', 1500);
  });
  const bPasteStyle = mkBtn('Paste Style', 'Paste copied visual style onto this card', () => {
    const src = copiedCardStyle || window.__epCopiedCardStyle;
    if (!src) return;
    const c = getLiveCard();
    for (const [prop, val] of Object.entries(src)) {
      if (prop === 'background-color') c.style.removeProperty('background');
      const sv = sanitizeStyleValue(prop, val, false, false);
      if (sv) c.style.setProperty(prop, sv);
    }
    recordChange();
    showToast('Card style pasted.', 1500);
  });
  bPasteStyle.disabled = !(copiedCardStyle || window.__epCopiedCardStyle);

  const bResetCard = mkBtn('Reset Card', 'Revert card to state before editing', () => {
    if (activeEditor) {
      restoreUndoSnapshot(activeEditor, 0);
      showToast('Reverted to original card.', 1400);
    }
  });

  pop.append(
    mkPopRow('Border', bdrW, lbl('px'), bdrSty),
    mkPopRow('Radius', radInp, lbl('px')),
    mkPopRow('Padding', ...padBtns),
    mkPopRow('Shadow', ...shdBtns),
    mkPopRow('Swatches', swTarget),
    mkPopRow('', swWrap),
    mkPopRow('Tools', bCopyStyle, bPasteStyle, bResetCard),
  );

  const syncPopoverState = () => {
    const cs = getComputedStyle(getLiveCard());
    bdrW.value = String(Math.round(parseFloat(cs.borderTopWidth) || 0));
    bdrSty.value = ['solid', 'dashed', 'dotted', 'none'].includes(cs.borderTopStyle) ? cs.borderTopStyle : 'solid';
    radInp.value = String(Math.round(parseFloat(cs.borderRadius) || 0));
    bPasteStyle.disabled = !(copiedCardStyle || window.__epCopiedCardStyle);
  };

  // #2 Live toolbar active-state sync (reads deepest actual text node parent — never lied to by outer wrapper)
  const syncToolbarState = () => {
    const el = getEffectiveStyleEl(bodyEl, getLiveCard(), savedRange) || findPrimaryTextLine(getLiveCard());
    const bt = findActiveTargetEl(bodyEl, getLiveCard(), true);
    const csEl = getComputedStyle(el || getLiveCard());
    const csBlk = getComputedStyle(bt.el || getLiveCard());
    if (document.activeElement !== sizeInp) {
      const szNow = Math.round(parseFloat(csEl.fontSize) || 12);
      sizeInp.value = String(szNow);
      lastAppliedSize = szNow;
    }
    if (document.activeElement !== rotInp && activeEditor) rotInp.value = String(activeEditor.rotVal);
    const ff = (csEl.fontFamily || '').toLowerCase();
    let matchedFont = '';
    for (const [val] of FONT_CHOICES) {
      if (!val) continue;
      const first = val.split(',')[0].replace(/['"]/g, '').trim().toLowerCase();
      if (ff.includes(first)) { matchedFont = val; break; }
    }
    if (document.activeElement !== fontSel) fontSel.value = matchedFont;
    bBold.classList.toggle('ep-rt-active', csEl.fontWeight === 'bold' || parseInt(csEl.fontWeight, 10) >= 600);
    bItal.classList.toggle('ep-rt-active', csEl.fontStyle === 'italic');
    bUnd.classList.toggle('ep-rt-active', (csEl.textDecorationLine || csEl.textDecoration || '').includes('underline'));
    if (document.activeElement !== txtClr) txtClr.value = normHex(csEl.color, '#e2e8f0');
    const align = (csBlk.textAlign || '').toLowerCase();
    aLeft.classList.toggle('ep-rt-active', align === 'left' || align === 'start');
    aCtr.classList.toggle('ep-rt-active', align === 'center');
    aRight.classList.toggle('ep-rt-active', align === 'right' || align === 'end');
    const cCs = getComputedStyle(getLiveCard());
    const cBg = getLiveCard().style.backgroundColor || cCs.backgroundColor;
    if (document.activeElement !== bgClr) bgClr.value = normHex(cBg, '#0f172a');
    if (document.activeElement !== bgOp) bgOp.value = String(Math.round(parseAlpha(cBg, 0.9) * 100));
    if (document.activeElement !== bdrClr) bdrClr.value = normHex(cCs.borderTopColor, '#38bdf8');
  };

  const updateUndoBtns = () => {
    if (!activeEditor) return;
    bUndo.disabled = activeEditor.undoIdx <= 0;
    bRedo.disabled = activeEditor.undoIdx >= activeEditor.undoStack.length - 1;
  };

  document.body.append(tb, pop);
  tb.addEventListener('pointerdown', (ev) => ev.stopPropagation(), true);
  pop.addEventListener('pointerdown', (ev) => ev.stopPropagation(), true);

  const onReposition = () => positionToolbar(tb, nodeEl, pop);
  const onSelChange = () => {
    // Never overwrite savedRange while user is actively interacting with a toolbar or popover input!
    if (document.activeElement && (tb.contains(document.activeElement) || pop.contains(document.activeElement))) return;
    captureSel();
    syncToolbarState();
  };
  const onInnerStop = (ev) => ev.stopPropagation();

  // B4: Capture-phase sanitized paste handler (plain text on Shift+Ctrl+V)
  const onPaste = (ev) => {
    ev.preventDefault();
    ev.stopPropagation();
    const dt = ev.clipboardData;
    if (!dt) return;
    const htmlData = ev.shiftKey ? '' : (dt.getData('text/html') || '');
    const plainData = dt.getData('text/plain') || '';
    const sel = window.getSelection();
    if (!sel || sel.rangeCount === 0) return;
    const range = sel.getRangeAt(0);
    if (!bodyEl.contains(range.commonAncestorContainer)) return;
    range.deleteContents();
    if (htmlData) {
      const parsed = new DOMParser().parseFromString(`<body>${htmlData}</body>`, 'text/html');
      const frag = document.createDocumentFragment();
      sanitizeElementInto(parsed.body, document, frag, 0, true);
      if (frag.childNodes.length) {
        const last = frag.lastChild;
        range.insertNode(frag);
        range.setStartAfter(last);
        range.collapse(true);
        sel.removeAllRanges();
        sel.addRange(range);
      }
    } else if (plainData) {
      const lines = plainData.split(/\r?\n/);
      const frag = document.createDocumentFragment();
      lines.forEach((line, idx) => {
        if (idx > 0) frag.appendChild(document.createElement('br'));
        if (line) frag.appendChild(document.createTextNode(line));
      });
      const last = frag.lastChild;
      range.insertNode(frag);
      if (last) {
        range.setStartAfter(last);
        range.collapse(true);
        sel.removeAllRanges();
        sel.addRange(range);
      }
    }
    if (activeEditor) {
      ensureCardShellAlive(activeEditor);
      pushUndoSnapshot(activeEditor);
      syncToolbarState();
    }
  };

  const onInnerInput = () => {
    if (!activeEditor || activeEditor.restoring) return;
    ensureCardShellAlive(activeEditor);
    clearTimeout(activeEditor.undoTimer);
    activeEditor.undoTimer = setTimeout(() => {
      if (activeEditor) pushUndoSnapshot(activeEditor);
    }, 250);
  };

  // B1 + #3: Guard Ctrl+A+Backspace/Delete from wiping cardEl + standard shortcuts
  const onInnerKey = (ev) => {
    if (ev.key === 'Escape') {
      ev.preventDefault();
      ev.stopPropagation();
      closeActiveEditor(true);
      return;
    }
    if ((ev.ctrlKey || ev.metaKey) && ev.key === 'Enter') {
      ev.preventDefault();
      ev.stopPropagation();
      commitActiveEditor();
      return;
    }
    if ((ev.ctrlKey || ev.metaKey) && !ev.altKey) {
      const kl = ev.key.toLowerCase();
      if (kl === 'z') {
        ev.preventDefault();
        ev.stopPropagation();
        if (activeEditor) {
          restoreUndoSnapshot(activeEditor, ev.shiftKey ? activeEditor.undoIdx + 1 : activeEditor.undoIdx - 1);
        }
        return;
      }
      if (kl === 'y') {
        ev.preventDefault();
        ev.stopPropagation();
        if (activeEditor) restoreUndoSnapshot(activeEditor, activeEditor.undoIdx + 1);
        return;
      }
      if (kl === 'b') { ev.preventDefault(); ev.stopPropagation(); bBold.click(); return; }
      if (kl === 'i') { ev.preventDefault(); ev.stopPropagation(); bItal.click(); return; }
      if (kl === 'u') { ev.preventDefault(); ev.stopPropagation(); bUnd.click(); return; }
    }
    // B1: Never let Backspace/Delete destroy the inner styled card wrapper
    if ((ev.key === 'Backspace' || ev.key === 'Delete') && activeEditor && activeEditor.cardEl !== pnqText) {
      const sel = window.getSelection();
      if (sel && sel.rangeCount > 0 && !sel.isCollapsed && bodyEl.contains(sel.anchorNode)) {
        const range = sel.getRangeAt(0);
        if (rangeCoversAllCardContent(range, activeEditor.cardEl)) {
          ev.preventDefault();
          ev.stopPropagation();
          while (activeEditor.cardEl.firstChild) activeEditor.cardEl.removeChild(activeEditor.cardEl.firstChild);
          const tn = document.createTextNode('\u200b');
          activeEditor.cardEl.appendChild(tn);
          const nr = document.createRange();
          nr.setStart(tn, 1);
          nr.collapse(true);
          sel.removeAllRanges();
          sel.addRange(nr);
          pushUndoSnapshot(activeEditor);
          return;
        }
      }
    }
    ev.stopPropagation();
  };

  const onKeyDown = (ev) => {
    if (!activeEditor) return;
    if (bodyEl.contains(ev.target)) {
      // Run editor key handler directly BEFORE stopping propagation so shortcuts & B1 guard always execute
      onInnerKey(ev);
      return;
    }
    const isFormField = ev.target && /^(INPUT|SELECT|TEXTAREA)$/.test(ev.target.tagName || '');
    if ((ev.ctrlKey || ev.metaKey) && !ev.altKey && !isFormField) {
      const kl = ev.key.toLowerCase();
      if (kl === 'z') { ev.preventDefault(); ev.stopPropagation(); restoreUndoSnapshot(activeEditor, ev.shiftKey ? activeEditor.undoIdx + 1 : activeEditor.undoIdx - 1); return; }
      if (kl === 'y') { ev.preventDefault(); ev.stopPropagation(); restoreUndoSnapshot(activeEditor, activeEditor.undoIdx + 1); return; }
    }
    if (tb.contains(ev.target) || pop.contains(ev.target)) {
      if (ev.key === 'Escape') {
        ev.preventDefault();
        closeActiveEditor(true);
      } else if (ev.key === 'Enter' && (ev.ctrlKey || ev.metaKey)) {
        ev.preventDefault();
        commitActiveEditor();
      }
    }
  };

  const onOutsidePointer = (ev) => {
    if (!activeEditor) return;
    if (tb.contains(ev.target) || pop.contains(ev.target) || nodeEl.contains(ev.target)) return;
    commitActiveEditor();
  };

  activeEditor = {
    id: String(id),
    meta,
    nodeEl,
    pnqText,
    bodyEl,
    cardEl,
    savedCardShell,
    toolbarEl: tb,
    popoverEl: pop,
    savedNodes,
    savedOuterStyle,
    savedOuterStyleMap,
    origDisplay,
    rotVal,
    baseline,
    undoStack: [],
    undoIdx: -1,
    undoTimer: 0,
    get sizeUndoTimer() { return sizeUndoTimer; },
    restoring: false,
    flushSize,
    syncToolbarState,
    updateUndoBtns,
    onOutsidePointer,
    onKeyDown,
    onInnerKey,
    onInnerInput,
    onPaste,
    onInnerStop,
    onSelChange,
    onReposition,
    rafId: 0,
  };
  baseline.outerStyleSig = serializeStyleMap(buildNextOuterStyleMap(activeEditor), true);
  activeEditor.undoStack.push(captureSnapshot(activeEditor));
  activeEditor.undoIdx = 0;
  updateUndoBtns();
  syncToolbarState();

  // Keyboard events inside bodyEl are dispatched straight through onKeyDown (capture on document)
  bodyEl.addEventListener('input', onInnerInput, true);
  bodyEl.addEventListener('paste', onPaste, true);
  bodyEl.addEventListener('mousedown', onInnerStop, true);
  bodyEl.addEventListener('pointerdown', onInnerStop, true);
  document.addEventListener('selectionchange', onSelChange);
  document.addEventListener('pointerdown', onOutsidePointer, true);
  document.addEventListener('keydown', onKeyDown, true);
  window.addEventListener('resize', onReposition);

  const track = () => {
    if (!activeEditor) return;
    positionToolbar(tb, nodeEl, pop);
    activeEditor.rafId = requestAnimationFrame(track);
  };
  track();
  bodyEl.focus({ preventScroll: true });
  // Place initial caret cleanly inside primary headline/text line so immediate toolbar clicks target visible text (never the outer div shell!)
  try {
    const prim = findPrimaryTextLine(cardEl);
    const w = document.createTreeWalker(prim, NodeFilter.SHOW_TEXT, {
      acceptNode: (n) => ((n.nodeValue || '').replace(/\u200b/g, '').trim() ? NodeFilter.FILTER_ACCEPT : NodeFilter.FILTER_REJECT),
    });
    const tn = w.nextNode();
    if (tn) {
      const ir = document.createRange();
      ir.setStart(tn, 0);
      ir.collapse(true);
      const sel = window.getSelection();
      sel.removeAllRanges();
      sel.addRange(ir);
      savedRange = ir.cloneRange();
      syncToolbarState();
    }
  } catch (_) {}
  return true;
}

function mergeOuterChangesOntoRichHtml(cached, incomingHtml) {
  const doc = new DOMParser().parseFromString(`<body>${incomingHtml}</body>`, 'text/html');
  const incOuter = doc.body.querySelector('div');
  if (!incOuter) return null;
  const incStyle = parseStyleString(incOuter.getAttribute('style') || '');
  const mergedStyle = new Map(cached.outerStyleMap);
  for (const key of ['top', 'left', 'width', 'height', 'z-index', 'transform', 'transform-origin']) {
    if (incStyle.has(key)) mergedStyle.set(key, incStyle.get(key));
  }
  // B11: Only clear rotate() when incoming style explicitly specifies rotate(0deg), not when omitted
  if (incStyle.has('transform') && /rotate\(\s*0(?:deg)?\s*\)/i.test(incStyle.get('transform') || '')) {
    mergedStyle.delete('transform');
    mergedStyle.delete('transform-origin');
  }
  const incHasOuterBg = incStyle.has('background-color');
  if (incHasOuterBg && !cached.outerStyleMap.has('background-color')) {
    mergedStyle.set('background-color', incStyle.get('background-color'));
  }
  const incText = (incOuter.textContent || '').replace(/\s+/g, ' ').trim();
  const cachedText = (new DOMParser().parseFromString(`<body>${cached.innerHtml}</body>`, 'text/html').body.textContent || '').replace(/\s+/g, ' ').trim();
  return {
    html: buildOuterHtml(cached, cached.innerHtml, mergedStyle),
    textChanged: Boolean(incText && cachedText && incText !== cachedText),
  };
}

function installFetchModalGuard() {
  if (fetchPatched || typeof window.fetch !== 'function') return;
  fetchPatched = true;
  const origFetch = window.fetch.bind(window);
  window.fetch = async function (input, init) {
    try {
      const url = typeof input === 'string' ? input : (input && input.url) || '';
      const method = String((init && init.method) || (input && input.method) || 'GET').toUpperCase();
      if (!bypassFetchGuard && method === 'POST' && /\/api\/labs\/session\/textobjects\/edit\b/.test(url) && init && typeof init.body === 'string') {
        const body = JSON.parse(init.body);
        const id = String(body?.id ?? '');
        const cached = textMeta.get(id);
        if (cached && cached.isRich && typeof body?.data === 'string') {
          const { enc, html } = decodeTextData(body.data);
          if (html && isPlainFlattenedHtml(html)) {
            const merged = mergeOuterChangesOntoRichHtml(cached, html);
            if (merged && merged.html) {
              body.data = encodeTextData(merged.html, cached.enc || enc);
              const nextInit = Object.assign({}, init, { body: JSON.stringify(body) });
              const resp = await origFetch(input, nextInit);
              if (merged.textChanged) {
                showToast('Rich card design preserved — double-click to edit text.', 3200);
              }
              scheduleRefresh(150);
              return resp;
            }
          }
        }
      }
      const resp = await origFetch(input, init);
      // B5: Guard passive GET response against out-of-order overwrite using fetchSeq
      if (method === 'GET' && /\/api\/labs\/session\/textobjects(?:\?|$)/.test(url) && resp.ok) {
        const mySeq = ++fetchSeq;
        resp.clone().json().then((j) => {
          if (mySeq !== fetchSeq) return;
          if (j && j.data) {
            for (const [k, v] of Object.entries(j.data)) {
              if (activeEditor && activeEditor.id === String(k)) continue;
              const m = parseMeta(k, v);
              if (m) textMeta.set(String(k), m);
            }
            tagRichCardsOnCanvas();
            notifyMetaListeners();
          }
        }).catch(() => {});
      }
      return resp;
    } catch (_) {
      return origFetch(input, init);
    }
  };
}

async function refreshTextMeta() {
  const seq = ++fetchSeq;
  try {
    const resp = await apiJSON('/api/labs/session/textobjects');
    if (seq !== fetchSeq) return;
    const data = resp?.data || {};
    textMeta.clear();
    for (const [k, v] of Object.entries(data)) {
      const m = parseMeta(k, v);
      if (m) textMeta.set(String(k), m);
    }
    tagRichCardsOnCanvas();
    notifyMetaListeners();
  } catch (_) {}
}

function scheduleRefresh(ms = 180) {
  clearTimeout(refreshTimer);
  refreshTimer = setTimeout(refreshTextMeta, ms);
}

function extractDecoId(target) {
  const nd = target?.closest?.('.svelte-flow__node[data-id^="deco_"]');
  if (!nd) return '';
  return String(nd.getAttribute('data-id') || '').slice(5);
}

export function initRichTextGuard() {
  if (initialized) return;
  initialized = true;
  ensureRichStylesCSS();
  installFetchModalGuard();

  apiJSON('/api/labs/session/permissions').then((r) => {
    if (r?.data && typeof r.data.edit_lab === 'boolean') canEditLab = r.data.edit_lab;
  }).catch(() => {});

  // #8: Unified inline WYSIWYG editing for ALL non-SVG textobjects (rich cards, headings, AND plain labels)
  document.addEventListener('dblclick', (e) => {
    const id = extractDecoId(e.target);
    if (!id) return;
    const meta = textMeta.get(id);
    if (!meta) return;
    e.preventDefault();
    e.stopImmediatePropagation();
    openRichInlineEditor(id);
  }, true);

  document.addEventListener('pnq:deco-inline-edit', (e) => {
    const rawId = String(e?.detail?.nodeId ?? '');
    const id = rawId.startsWith('deco_') ? rawId.slice(5) : rawId;
    if (!id) return;
    const meta = textMeta.get(id);
    if (!meta) return;
    e.preventDefault();
    e.stopImmediatePropagation();
    openRichInlineEditor(id);
  }, true);

  document.addEventListener('pnq:decoration-changed', () => scheduleRefresh(220));
  let mutGuard = false;
  const obs = new MutationObserver(() => {
    if (mutGuard || textMeta.size === 0 || activeEditor) return;
    mutGuard = true;
    try {
      tagRichCardsOnCanvas();
      notifyMetaListeners();
    } finally {
      mutGuard = false;
    }
  });
  obs.observe(document.body, { childList: true, subtree: true });

  refreshTextMeta();
  setTimeout(() => { tagRichCardsOnCanvas(); notifyMetaListeners(); }, 1000);
  setTimeout(() => { tagRichCardsOnCanvas(); notifyMetaListeners(); }, 2500);
}
