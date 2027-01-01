// Non-invasive Dashboard pill linking offline OpenAPI 3.1 Docs & SDK Downloads (zero edits to native SPA)

export function mountApiDocsNav() {
  if (location.pathname.startsWith('/ext/docs') || location.pathname.startsWith('/ext/sdk')) return;
  if (document.getElementById('ep-api-docs-pill')) return;
  const bar = document.createElement('div');
  bar.id = 'ep-api-docs-pill';

  const makeLink = (label, href, title) => {
    const a = document.createElement('a');
    a.href = href;
    a.target = '_blank';
    a.rel = 'noopener noreferrer';
    a.className = 'ep-btn';
    a.style.textDecoration = 'none';
    a.textContent = label;
    a.title = title;
    return a;
  };

  bar.append(
    makeLink('API v2 Docs', '/ext/docs/', 'Offline interactive OpenAPI 3.1 Explorer'),
    makeLink('SDK & CI', '/ext/sdk/', 'Offline pnetctl, Python SDK, CI templates & gitleaks rules'),
    makeLink('Tokens v2', '#/tokens', 'Scoped PATs v2 manager'),
  );
  // Keep Tokens v2 in same tab
  bar.lastChild.target = '';

  const dockInSidebar = (sb) => {
    bar.className = 'ep-sidebar-docs';
    bar.style.left = '';
    bar.style.right = '';
    sb.appendChild(bar);
  };
  const sidebar = document.querySelector('.sidebar');
  if (sidebar) {
    dockInSidebar(sidebar);
  } else {
    bar.className = 'ep-pillbar';
    bar.style.left = '14px';
    bar.style.right = 'auto';
    document.body.appendChild(bar);
    if (typeof MutationObserver === 'function') {
      const obs = new MutationObserver(() => {
        const sb = document.querySelector('.sidebar');
        if (sb) {
          dockInSidebar(sb);
          obs.disconnect();
        }
      });
      obs.observe(document.body, { childList: true, subtree: true });
      setTimeout(() => obs.disconnect(), 5000);
    }
  }
}
