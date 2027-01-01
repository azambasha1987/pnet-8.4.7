// GAP-02: Admin Forced Console Policy panel inside Users/Roles SPA view
import { apiJSON, createModal } from '/ext/loader.js?v=evepnet201';

let mountedBtn = false;

export function mountUsersConsolePolicy() {
  if (mountedBtn) return;
  mountedBtn = true;
  const bar = document.getElementById('eve-pnet-main-pill') || createMainBar();
  const btn = document.createElement('button');
  btn.className = 'ep-btn ep-btn-primary';
  btn.dataset.epRoute = 'users';
  btn.textContent = 'Console Policy (GAP-02)';
  btn.onclick = openPolicyModal;
  bar.appendChild(btn);
}

function createMainBar() {
  const bar = document.createElement('div');
  bar.id = 'eve-pnet-main-pill';
  bar.className = 'ep-pillbar';
  document.body.appendChild(bar);
  return bar;
}

async function openPolicyModal() {
  const { body } = createModal('Forced Console Mode Policy (User / Role / Protocol)');
  const card = document.createElement('div');
  card.className = 'ep-card';
  card.innerHTML = `
    <div class="ep-grid ep-grid-2">
      <div><label>Scope</label><select id="ep-pol-scope" class="ep-select"><option value="user">User</option><option value="role">Role</option></select></div>
      <div>
        <label id="ep-pol-target-lbl">Target Username</label>
        <input id="ep-pol-target" list="ep-pol-roles" class="ep-input" placeholder="e.g. admin or alice">
        <datalist id="ep-pol-roles"></datalist>
      </div>
      <div><label>Default Console Mode</label><select id="ep-pol-def" class="ep-select"><option value="any">any (Unlocked)</option><option value="native">native (Forced Native)</option><option value="html5">html5 (Forced HTML5)</option></select></div>
      <div><label>Telnet Override</label><select id="ep-pol-telnet" class="ep-select"><option value="any">inherit</option><option value="native">native</option><option value="html5">html5</option></select></div>
      <div><label>SSH Override</label><select id="ep-pol-ssh" class="ep-select"><option value="any">inherit</option><option value="native">native</option><option value="html5">html5</option></select></div>
      <div><label>VNC Override</label><select id="ep-pol-vnc" class="ep-select"><option value="any">inherit</option><option value="native">native</option><option value="html5">html5</option></select></div>
      <div><label>RDP Override</label><select id="ep-pol-rdp" class="ep-select"><option value="any">inherit</option><option value="native">native</option><option value="html5">html5</option></select></div>
      <div><label>SPICE Override</label><select id="ep-pol-spice" class="ep-select"><option value="any">inherit</option><option value="native">native</option><option value="html5">html5</option></select></div>
      <div><label>HTML5 Desktop Override</label><select id="ep-pol-h5d" class="ep-select"><option value="any">inherit</option><option value="native">native</option><option value="html5">html5</option></select></div>
    </div>
    <div class="ep-row" style="margin-top:10px">
      <button id="ep-pol-save" class="ep-btn ep-btn-primary">Save Console Policy</button>
      <button id="ep-pol-clear" class="ep-btn ep-btn-danger">Clear / Reset Override</button>
      <span id="ep-pol-msg" class="ep-status-note"></span>
    </div>
  `;
  const listCard = document.createElement('pre');
  listCard.className = 'ep-card';
  listCard.style.fontSize = '11px';
  body.append(card, listCard);

  const scopeSel = card.querySelector('#ep-pol-scope');
  const targetLbl = card.querySelector('#ep-pol-target-lbl');
  const targetIn = card.querySelector('#ep-pol-target');
  const rolesList = card.querySelector('#ep-pol-roles');
  const ROLE_PRESETS = [
    ['0', 'Admin (role ID 0)'],
    ['1', 'User (role ID 1)'],
    ['editor', 'Editor'],
    ['viewer', 'Viewer'],
  ];
  const syncScopeUI = () => {
    const isRole = scopeSel.value === 'role';
    targetLbl.innerHTML = isRole ? 'Target Role ID / Name (8.4.6 Admin = <code>0</code>)' : 'Target Username';
    targetIn.placeholder = isRole ? 'Select or type role (e.g. 0, 1, editor)' : 'e.g. admin or alice';
    rolesList.innerHTML = '';
    if (isRole) {
      for (const [val, label] of ROLE_PRESETS) {
        const opt = document.createElement('option');
        opt.value = val;
        opt.label = label;
        rolesList.appendChild(opt);
      }
    }
  };
  scopeSel.onchange = syncScopeUI;
  syncScopeUI();

  const refresh = async () => {
    try {
      const resp = await apiJSON('/api/ext/users/console-policy?all=1');
      listCard.textContent = JSON.stringify(resp.data, null, 2);
    } catch (e) {
      listCard.textContent = String(e.message || e);
    }
  };
  await refresh();

  card.querySelector('#ep-pol-save').onclick = async () => {
    const msg = card.querySelector('#ep-pol-msg');
    try {
      await apiJSON('/api/ext/users/console-policy', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          scope: card.querySelector('#ep-pol-scope').value,
          target: card.querySelector('#ep-pol-target').value.trim(),
          default: card.querySelector('#ep-pol-def').value,
          protocols: {
            telnet: card.querySelector('#ep-pol-telnet').value,
            ssh: card.querySelector('#ep-pol-ssh').value,
            vnc: card.querySelector('#ep-pol-vnc').value,
            rdp: card.querySelector('#ep-pol-rdp').value,
            spice: card.querySelector('#ep-pol-spice').value,
            'html5-desktop': card.querySelector('#ep-pol-h5d').value,
          },
        }),
      });
      msg.textContent = 'Saved cleanly.';
      await refresh();
    } catch (e) {
      msg.textContent = e.message;
    }
  };

  card.querySelector('#ep-pol-clear').onclick = async () => {
    const msg = card.querySelector('#ep-pol-msg');
    const target = card.querySelector('#ep-pol-target').value.trim();
    if (!target) {
      msg.textContent = 'Enter a username or role target to clear.';
      return;
    }
    try {
      await apiJSON('/api/ext/users/console-policy', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          scope: card.querySelector('#ep-pol-scope').value,
          target,
          default: 'any',
          protocols: {},
        }),
      });
      card.querySelector('#ep-pol-def').value = 'any';
      card.querySelector('#ep-pol-telnet').value = 'any';
      card.querySelector('#ep-pol-ssh').value = 'any';
      card.querySelector('#ep-pol-vnc').value = 'any';
      card.querySelector('#ep-pol-rdp').value = 'any';
      card.querySelector('#ep-pol-spice').value = 'any';
      card.querySelector('#ep-pol-h5d').value = 'any';
      msg.textContent = 'Override reset to any (unlocked).';
      await refresh();
    } catch (e) {
      msg.textContent = e.message;
    }
  };
}
