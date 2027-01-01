// Non-invasive PATs v2 overlay for PNetLab #/tokens view (zero edits to native tokens.js)
import { apiJSON, createModal } from '/ext/loader.js?v=evepnet201';

const ALL_SCOPES = [
  'labs:read', 'labs:write', 'sessions:read', 'sessions:exec',
  'cli:read', 'cli:exec', 'pcap:read', 'pcap:write',
  'wireless:read', 'wireless:write', 'validation:read', 'validation:exec',
  'tokens:exchange', 'events:read', 'webhooks:write', 'yaml:export',
  'admin:read', 'admin:write',
];

const PRESETS = {
  'ci-runner': ['labs:read', 'sessions:read', 'sessions:exec', 'cli:read', 'cli:exec', 'pcap:read', 'validation:read', 'validation:exec', 'events:read', 'yaml:export'],
  'read-only': ['labs:read', 'sessions:read', 'cli:read', 'pcap:read', 'wireless:read', 'validation:read', 'events:read', 'yaml:export'],
  'netdevops': ['labs:read', 'labs:write', 'sessions:read', 'sessions:exec', 'cli:read', 'cli:exec', 'pcap:read', 'pcap:write', 'yaml:export', 'events:read', 'webhooks:write'],
  'wireless-lab': ['labs:read', 'sessions:read', 'sessions:exec', 'wireless:read', 'wireless:write', 'pcap:read', 'pcap:write', 'events:read'],
  'mcp-agent': ['labs:read', 'labs:write', 'sessions:read', 'sessions:exec', 'cli:read', 'cli:exec', 'pcap:read', 'wireless:read', 'wireless:write', 'validation:read', 'validation:exec', 'yaml:export'],
};

function fmtTs(ts) {
  return ts ? new Date(ts * 1000).toLocaleString() : '—';
}

function el(tag, cls, text) {
  const n = document.createElement(tag);
  if (cls) n.className = cls;
  if (text !== undefined) n.textContent = text;
  return n;
}

function showTokenOnce(token, name) {
  const { body, close } = createModal(`Scoped PAT v2 Created: ${name}`);
  body.appendChild(el('p', '', 'Copy this token now — it is never shown again. Use it as Authorization: Bearer <token>.'));
  const inp = el('input', 'ep-input');
  inp.type = 'text';
  inp.readOnly = true;
  inp.value = token;
  inp.style.width = '100%';
  inp.style.fontFamily = 'monospace';
  body.appendChild(inp);

  const snippets = el('pre', 'ep-code');
  snippets.style.fontSize = '11px';
  snippets.style.overflowX = 'auto';
  snippets.textContent = [
    `# curl`,
    `curl -sk -H "Authorization: Bearer ${token}" "${location.origin}/api/v2/openapi.json" | head`,
    ``,
    `# Python (pnetlab-py)`,
    `from pnetlab_py import PNetLabClient`,
    `client = PNetLabClient("${location.origin}", token="${token}")`,
    ``,
    `# Terraform`,
    `provider "pnetlab" {`,
    `  address = "${location.origin}"`,
    `  token   = "${token}"`,
    `}`,
  ].join('\n');
  body.appendChild(snippets);

  const row = el('div', 'ep-row');
  const copyBtn = el('button', 'ep-btn ep-btn-primary', 'Copy Token');
  copyBtn.onclick = () => navigator.clipboard?.writeText(token).then(() => { copyBtn.textContent = 'Copied!'; });
  const doneBtn = el('button', 'ep-btn', 'Done');
  doneBtn.onclick = () => { inp.value = ''; close(); };
  row.append(copyBtn, doneBtn);
  body.appendChild(row);
}

async function openAuditDrawer(tok) {
  const { body } = createModal(`PAT Audit Log: ${tok.name} (${tok.prefix})`);
  const res = await apiJSON(`/api/v2/tokens/${encodeURIComponent(tok.id)}/audit?limit=100`);
  const items = (res && res.data) || [];
  if (!items.length) {
    body.appendChild(el('p', '', 'No requests recorded for this token yet.'));
    return;
  }
  const tbl = el('table', 'ep-table');
  const hr = el('tr');
  ['Time', 'IP', 'Method', 'Path', 'Scope', 'Status', 'ms'].forEach((h) => hr.appendChild(el('th', '', h)));
  const thead = el('thead'); thead.appendChild(hr); tbl.appendChild(thead);
  const tb = el('tbody');
  items.forEach((a) => {
    const tr = el('tr');
    [fmtTs(a.ts), a.ip, a.method, a.path, a.scope || '—', String(a.status), String(a.latency_ms)].forEach((v) => tr.appendChild(el('td', '', v)));
    tb.appendChild(tr);
  });
  tbl.appendChild(tb);
  body.appendChild(tbl);
}

async function openCreateForm(onDone) {
  const { body, close } = createModal('Create Scoped PAT v2 (pnl_pat_*)');
  const form = el('div', 'ep-form');

  const nameInp = el('input', 'ep-input'); nameInp.placeholder = 'ci-nightly-bgp';
  const daysInp = el('input', 'ep-input'); daysInp.type = 'number'; daysInp.min = '1'; daysInp.max = '365'; daysInp.value = '90';
  const rpmInp = el('input', 'ep-input'); rpmInp.type = 'number'; rpmInp.min = '1'; rpmInp.max = '10000'; rpmInp.value = '120';
  const labsInp = el('input', 'ep-input'); labsInp.placeholder = '/CI/*, uuid:... (optional)';
  const cidrInp = el('input', 'ep-input'); cidrInp.placeholder = '10.10.0.0/16, 192.168.1.50 (optional)';

  const presetRow = el('div', 'ep-row');
  const scopeChecks = new Map();
  Object.entries(PRESETS).forEach(([k, list]) => {
    const b = el('button', 'ep-btn', k);
    b.type = 'button';
    b.onclick = () => {
      const s = new Set(list);
      scopeChecks.forEach((cb, name) => { cb.checked = s.has(name); });
    };
    presetRow.appendChild(b);
  });

  const scopeGrid = el('div');
  scopeGrid.style.cssText = 'display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:4px 10px;margin:8px 0;';
  ALL_SCOPES.forEach((sc) => {
    const lbl = el('label'); lbl.style.fontSize = '12px';
    const cb = el('input'); cb.type = 'checkbox'; cb.checked = PRESETS['read-only'].includes(sc);
    scopeChecks.set(sc, cb);
    lbl.append(cb, document.createTextNode(' ' + sc));
    scopeGrid.appendChild(lbl);
  });

  const msg = el('div', 'ep-muted');
  const submit = el('button', 'ep-btn ep-btn-primary', 'Mint Token');
  submit.onclick = async () => {
    const scopes = [];
    scopeChecks.forEach((cb, sc) => { if (cb.checked) scopes.push(sc); });
    try {
      const res = await apiJSON('/api/v2/tokens', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          name: nameInp.value.trim(),
          scopes,
          lab_allowlist: labsInp.value.split(',').map((s) => s.trim()).filter(Boolean),
          allowed_cidrs: cidrInp.value.split(',').map((s) => s.trim()).filter(Boolean),
          expires_days: parseInt(daysInp.value, 10) || 90,
          rpm_limit: parseInt(rpmInp.value, 10) || 120,
        }),
      });
      close();
      showTokenOnce(res.data.token, res.data.item.name);
      if (onDone) onDone();
    } catch (e) {
      msg.textContent = e.message;
    }
  };

  form.append(
    el('label', '', 'Name'), nameInp,
    el('label', '', 'Quick Presets'), presetRow,
    el('label', '', 'Scopes'), scopeGrid,
    el('label', '', 'Expires (days, 1–365)'), daysInp,
    el('label', '', 'Rate limit (req/min)'), rpmInp,
    el('label', '', 'Lab Allowlist (globs / uuid:...)'), labsInp,
    el('label', '', 'Allowed CIDRs'), cidrInp,
    msg, submit,
  );
  body.appendChild(form);
}

async function openManager() {
  const { body } = createModal('Scoped PATs v2 Manager (pnl_pat_*)');
  const status = el('div', 'ep-muted');
  const listWrap = el('div');

  const refresh = async () => {
    listWrap.textContent = '';
    try {
      const res = await apiJSON('/api/v2/tokens?all=1');
      const items = (res && res.data) || [];
      if (!items.length) {
        listWrap.appendChild(el('p', '', 'No scoped PAT v2 tokens yet.'));
        return;
      }
      const tbl = el('table', 'ep-table');
      const hr = el('tr');
      ['Name', 'Prefix', 'Scopes', 'Status', 'Expires', 'Uses', 'Actions'].forEach((h) => hr.appendChild(el('th', '', h)));
      const thead = el('thead'); thead.appendChild(hr); tbl.appendChild(thead);
      const tb = el('tbody');
      items.forEach((it) => {
        const tr = el('tr');
        const stLabel = it.expiring_soon ? `${it.status} (expiring)` : it.status;
        tr.append(
          el('td', '', it.name),
          el('td', '', it.prefix),
          el('td', '', (it.scopes || []).join(', ')),
          el('td', '', stLabel),
          el('td', '', fmtTs(it.expires_at)),
          el('td', '', String(it.use_count || 0)),
        );
        const ac = el('td', '');
        if (it.status === 'active') {
          const rot = el('button', 'ep-btn', 'Rotate');
          rot.onclick = async () => {
            const rr = await apiJSON(`/api/v2/tokens/${encodeURIComponent(it.id)}/rotate`, {
              method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ grace_hours: 24 }),
            });
            showTokenOnce(rr.data.token, rr.data.item.name + ' (rotated)');
            refresh();
          };
          const rev = el('button', 'ep-btn', 'Revoke');
          rev.onclick = async () => {
            await apiJSON(`/api/v2/tokens/${encodeURIComponent(it.id)}`, { method: 'DELETE' });
            refresh();
          };
          ac.append(rot, rev);
        }
        const aud = el('button', 'ep-btn', 'Audit');
        aud.onclick = () => openAuditDrawer(it);
        ac.appendChild(aud);
        tr.appendChild(ac);
        tb.appendChild(tr);
      });
      tbl.appendChild(tb);
      listWrap.appendChild(tbl);
    } catch (e) {
      status.textContent = e.message;
    }
  };

  const bar = el('div', 'ep-row');
  const addBtn = el('button', 'ep-btn ep-btn-primary', '+ New Scoped PAT v2');
  addBtn.onclick = () => openCreateForm(refresh);
  const gitleaks = el('a', 'ep-btn', 'Gitleaks Rule');
  gitleaks.href = '/ext/sdk/gitleaks-pnetlab.toml';
  gitleaks.download = 'gitleaks-pnetlab.toml';
  bar.append(addBtn, gitleaks);
  body.append(bar, status, listWrap);
  refresh();
}

export function mountTokensV2() {
  let bar = document.getElementById('eve-pnet-main-pill');
  if (!bar) {
    bar = el('div');
    bar.id = 'eve-pnet-main-pill';
    bar.className = 'ep-pillbar';
    document.body.appendChild(bar);
  }
  if (!bar.querySelector('button[data-ep-action="tokens-v2"]')) {
    const btn = el('button', 'ep-btn', 'PATs v2');
    btn.dataset.epRoute = 'tokens';
    btn.dataset.epAction = 'tokens-v2';
    btn.onclick = openManager;
    bar.appendChild(btn);
  }
}
