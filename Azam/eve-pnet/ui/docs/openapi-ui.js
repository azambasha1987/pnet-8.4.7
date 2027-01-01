// Zero-CDN offline OpenAPI 3.1 Interactive Explorer for PNetLab /api/v2/*
import { applyEpTheme, cycleEpThemeMode } from '/ext/loader.js?v=evepnet201';

const $ = (id) => document.getElementById(id);

function el(tag, cls, text) {
  const n = document.createElement(tag);
  if (cls) n.className = cls;
  if (text !== undefined) n.textContent = text;
  return n;
}

function buildSnippets(op, resolvedPath, token, bodyText) {
  const url = `${location.origin}${resolvedPath}`;
  const tok = token || '<YOUR_PAT_V2>';
  const hasBody = op.method === 'POST' || op.method === 'PUT' || op.method === 'PATCH';
  const curlLines = [
    `curl -sk -X ${op.method} "${url}" \\`,
    `  -H "Authorization: Bearer ${tok}"`,
  ];
  if (hasBody) {
    curlLines[curlLines.length - 1] += ' \\';
    curlLines.push(`  -H "Content-Type: application/json" \\`);
    curlLines.push(`  -d '${(bodyText || '{}').replace(/'/g, "'\\''")}'`);
  }
  const py = [
    `import httpx`,
    `r = httpx.request(`,
    `    "${op.method}",`,
    `    "${url}",`,
    `    headers={"Authorization": "Bearer ${tok}"},`,
    hasBody ? `    json=${bodyText || '{}'},` : `    # no body`,
    `    verify=False,`,
    `)`,
    `print(r.status_code, r.json())`,
  ].join('\n');
  const tf = [
    `# Terraform / OpenTofu provider`,
    `provider "pnetlab" {`,
    `  address = "${location.origin}"`,
    `  token   = "${tok}"`,
    `}`,
    `# Operation: ${op.operationId} (${op.scope || 'public'})`,
  ].join('\n');
  const go = [
    `req, _ := http.NewRequest("${op.method}", "${url}", ${hasBody ? `strings.NewReader(\`${bodyText || '{}'}\`)` : 'nil'})`,
    `req.Header.Set("Authorization", "Bearer ${tok}")`,
    hasBody ? `req.Header.Set("Content-Type", "application/json")` : `// no body`,
    `resp, err := http.DefaultClient.Do(req)`,
  ].join('\n');
  return { curl: curlLines.join('\n'), python: py, terraform: tf, go };
}

async function init() {
  applyEpTheme();
  $('ep-docs-theme').onclick = () => cycleEpThemeMode();

  const metaEl = $('ep-docs-meta');
  const listEl = $('ep-docs-list');
  const tagsEl = $('ep-docs-tags');
  const detailEl = $('ep-docs-detail');
  const searchEl = $('ep-docs-search');
  const tokenEl = $('ep-docs-token');

  let spec;
  try {
    const res = await fetch('/api/v2/openapi.json', { credentials: 'same-origin' });
    const raw = await res.json();
    spec = raw.data || raw;
  } catch (e) {
    metaEl.textContent = `Failed to load /api/v2/openapi.json: ${e.message}`;
    return;
  }

  const ops = [];
  const tagSet = new Set();
  for (const [path, methods] of Object.entries(spec.paths || {})) {
    for (const [method, info] of Object.entries(methods || {})) {
      const tag = (info.tags && info.tags[0]) || 'general';
      tagSet.add(tag);
      ops.push({
        method: method.toUpperCase(),
        path,
        tag,
        operationId: info.operationId || `${method}_${path}`,
        summary: info.summary || '',
        scope: info['x-required-scope'] || '',
      });
    }
  }
  ops.sort((a, b) => a.tag.localeCompare(b.tag) || a.path.localeCompare(b.path));
  metaEl.textContent = `OpenAPI ${spec.openapi} · Version ${(spec.info && spec.info.version) || '2.1.4-8.4.7'} · ${ops.length} endpoints · Zero-CDN offline mode`;

  let activeTag = '';
  let activeOp = ops[0] || null;

  const renderTags = () => {
    tagsEl.innerHTML = '';
    const mk = (lbl, val) => {
      const b = el('button', `ep-tag-chip${activeTag === val ? ' active' : ''}`, lbl);
      b.type = 'button';
      b.onclick = () => { activeTag = val; renderTags(); renderList(); };
      return b;
    };
    tagsEl.appendChild(mk('all', ''));
    Array.from(tagSet).sort().forEach((t) => tagsEl.appendChild(mk(t, t)));
  };

  const renderDetail = (op) => {
    detailEl.innerHTML = '';
    if (!op) {
      detailEl.appendChild(el('p', 'ep-docs-muted', 'No matching endpoints.'));
      return;
    }
    const card = el('div', 'ep-docs-card');
    const h2 = el('h2');
    h2.append(el('span', `ep-method ep-m-${op.method.toLowerCase()}`, op.method), el('code', '', op.path));
    card.appendChild(h2);
    card.appendChild(el('p', '', op.summary));
    const meta = el('p', 'ep-docs-muted', `operationId: ${op.operationId} · tag: ${op.tag} · required scope: ${op.scope || 'public (none)'}`);
    card.appendChild(meta);

    // Path & body inputs
    const tryCard = el('div', 'ep-docs-card');
    tryCard.appendChild(el('h3', '', 'Try It Live'));
    const pathInp = el('input', 'ep-input');
    pathInp.style.width = '100%';
    pathInp.style.boxSizing = 'border-box';
    pathInp.style.fontFamily = 'monospace';
    pathInp.style.marginBottom = '8px';
    pathInp.value = op.path;
    tryCard.appendChild(pathInp);

    const bodyInp = el('textarea', 'ep-docs-textarea');
    bodyInp.value = (op.method === 'POST' || op.method === 'PUT' || op.method === 'PATCH') ? '{}' : '';
    if (bodyInp.value) tryCard.appendChild(bodyInp);

    const runBtn = el('button', 'ep-btn ep-btn-primary', `Send ${op.method}`);
    runBtn.type = 'button';
    runBtn.style.marginTop = '8px';
    const respPre = el('pre', 'ep-docs-pre', 'Click Send to invoke live endpoint.');
    runBtn.onclick = async () => {
      const headers = {};
      const tok = tokenEl.value.trim();
      if (tok) headers['Authorization'] = `Bearer ${tok}`;
      const opts = { method: op.method, credentials: 'same-origin', headers };
      if (op.method === 'POST' || op.method === 'PUT' || op.method === 'PATCH') {
        headers['Content-Type'] = 'application/json';
        opts.body = bodyInp.value || '{}';
      }
      respPre.textContent = 'Sending…';
      try {
        const r = await fetch(pathInp.value, opts);
        const txt = await r.text();
        respPre.textContent = `HTTP ${r.status} ${r.statusText}\nX-Request-ID: ${r.headers.get('X-Request-ID') || '—'}\nETag: ${r.headers.get('ETag') || '—'}\n\n${txt}`;
      } catch (err) {
        respPre.textContent = `Error: ${err.message}`;
      }
    };
    tryCard.append(runBtn, respPre);

    // Code snippets
    const snipCard = el('div', 'ep-docs-card');
    snipCard.appendChild(el('h3', '', 'Code Snippets'));
    const tabs = el('div', 'ep-docs-tabs');
    const pre = el('pre', 'ep-docs-pre');
    let curLang = 'curl';
    const updateSnip = () => {
      const s = buildSnippets(op, pathInp.value, tokenEl.value.trim(), bodyInp.value);
      pre.textContent = s[curLang];
    };
    ['curl', 'python', 'terraform', 'go'].forEach((lang) => {
      const b = el('button', 'ep-btn', lang);
      b.type = 'button';
      b.onclick = () => { curLang = lang; updateSnip(); };
      tabs.appendChild(b);
    });
    const copyBtn = el('button', 'ep-btn ep-btn-primary', 'Copy');
    copyBtn.type = 'button';
    copyBtn.onclick = () => navigator.clipboard?.writeText(pre.textContent).then(() => { copyBtn.textContent = 'Copied!'; setTimeout(() => { copyBtn.textContent = 'Copy'; }, 1200); });
    tabs.appendChild(copyBtn);
    pathInp.oninput = updateSnip;
    bodyInp.oninput = updateSnip;
    tokenEl.oninput = updateSnip;
    updateSnip();
    snipCard.append(tabs, pre);

    detailEl.append(card, tryCard, snipCard);
  };

  const renderList = () => {
    const q = searchEl.value.trim().toLowerCase();
    listEl.innerHTML = '';
    const filtered = ops.filter((op) => {
      if (activeTag && op.tag !== activeTag) return false;
      if (!q) return true;
      return op.path.toLowerCase().includes(q) || op.summary.toLowerCase().includes(q) || op.operationId.toLowerCase().includes(q) || op.scope.toLowerCase().includes(q);
    });
    filtered.forEach((op) => {
      const b = el('button', `ep-op-row${activeOp === op ? ' active' : ''}`);
      b.type = 'button';
      b.append(el('span', `ep-method ep-m-${op.method.toLowerCase()}`, op.method), el('span', '', op.path));
      b.onclick = () => { activeOp = op; renderList(); renderDetail(op); };
      listEl.appendChild(b);
    });
  };

  searchEl.oninput = renderList;
  renderTags();
  renderList();
  renderDetail(activeOp);
}

init();
