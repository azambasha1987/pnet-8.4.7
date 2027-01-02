/* ============================================================================
   Azam/Customization — Unified Studio Skin Engine (pnetlab-azam-skins.js)
   Option B: Animated Login Halo + Static High-Speed Workspace
   CSP-safe: plain vanilla JS, zero eval/inline handlers, zero polling timers.
   ============================================================================ */
(function (root) {
  'use strict';

  var STORAGE_KEY = 'pnq.azam.skin';
  var SERVER_SYNC_KEY = 'pnq.azam.skin.server';
  var LAYOUT_KEY = 'pnq.azam.loginLayout';
  var LAYOUT_SERVER_KEY = 'pnq.azam.loginLayout.server';
  var HALO_KEY = 'pnq.azam.loginHalo';
  var HALO_SERVER_KEY = 'pnq.azam.loginHalo.server';
  var DEFAULT_EVENT = 'azam:skin-change';
  var DEFAULT_LOGIN_LAYOUT = 'wide-centered';
  var DEFAULT_LOGIN_HALO = 'static';

  var LOGIN_LAYOUTS = [
    {
      id: 'wide-centered',
      label: 'Wide Centered',
      desc: '464px centered card · 116px portrait · roomy 48px inputs'
    },
    {
      id: 'split-hero',
      label: 'Split Hero Deck',
      desc: '928px 2-column command deck · 176px portrait · collapses on mobile'
    },
    {
      id: 'classic',
      label: 'Classic Compact',
      desc: '400px pre-Wave-2 proportions · fixed width (no shrink-wrap)'
    }
  ];

  var SKINS = [
    {
      id: 'obsidian-linear',
      label: 'Obsidian Linear',
      bgDeep: '#0c0c0f',
      chips: ['#0c0c0f', '#202028', '#38bdf8', '#818cf8', '#34d399'],
      description: 'Neutral matte graphite with electric cyan accents and 0px blur. Best contrast for every topology color.'
    },
    {
      id: 'cobalt-synth',
      label: 'Royal Cobalt Blue',
      bgDeep: '#061533',
      chips: ['#061533', '#153370', '#2563eb', '#60a5fa', '#f59e0b'],
      description: 'Unmistakable deep sapphire-blue NOC console with electric cobalt buttons and warm amber highlights.'
    },
    {
      id: 'oled-steel',
      label: 'OLED Steel',
      bgDeep: '#000000',
      chips: ['#000000', '#14161a', '#f3f4f6', '#9ca3af', '#10b981'],
      description: 'True #000000 OLED monochrome black with brushed steel controls and emerald health.'
    },
    {
      id: 'violet-cyber',
      label: 'Violet Cyber Horizon',
      bgDeep: '#070514',
      chips: ['#070514', '#1f183d', '#7e22ce', '#c084fc', '#22d3ee'],
      description: 'Cosmic midnight purple with royal iris buttons and crisp cyan telemetry accents.'
    },
    {
      id: 'crimson-ops',
      label: 'Crimson Telemetry',
      bgDeep: '#0a0608',
      chips: ['#0a0608', '#23141c', '#be123c', '#fb7185', '#f59e0b'],
      description: 'Deep obsidian-rose studio with ruby AA/AAA buttons, coral highlights, and warm amber sparks.'
    },
    {
      id: 'amber-forge',
      label: 'Sunset Amber Forge',
      bgDeep: '#0d0a07',
      chips: ['#0d0a07', '#281e14', '#f59e0b', '#fbbf24', '#38bdf8'],
      description: 'Warm espresso gold for late-night sessions with molten amber buttons and obsidian ink.'
    },
    {
      id: 'acid-matrix',
      label: 'Tactical Lime NOC',
      bgDeep: '#070c04',
      chips: ['#070c04', '#1b2c11', '#a3e635', '#bef264', '#facc15'],
      description: 'Olive-obsidian night-vision radar NOC cockpit with vivid lime and warm yellow accents.'
    }
  ];

  var SKIN_MAP = {};
  for (var i = 0; i < SKINS.length; i++) {
    SKIN_MAP[SKINS[i].id] = SKINS[i];
  }

  function isValidSkin(id) {
    return typeof id === 'string' && Object.prototype.hasOwnProperty.call(SKIN_MAP, id);
  }

  function isValidLoginLayout(id) {
    return id === 'wide-centered' || id === 'split-hero' || id === 'classic';
  }

  function isValidLoginHalo(id) {
    return id === 'static' || id === 'spin';
  }

  function readMetaVal(name) {
    try {
      var m = document.querySelector('meta[name="' + name + '"]');
      return m ? (m.getAttribute('content') || '').trim() : '';
    } catch (e) {
      return '';
    }
  }

  function readMetaDefault() {
    var v = readMetaVal('azam-default-skin');
    return isValidSkin(v) ? v : '';
  }

  function getLoginPref(metaName, storageKey, serverKey, validator, fallback) {
    var rawMeta = readMetaVal(metaName);
    var serverVal = validator(rawMeta) ? rawMeta : '';
    var stored = null;
    var lastServer = null;
    try {
      stored = root.localStorage.getItem(storageKey);
      lastServer = root.localStorage.getItem(serverKey);
    } catch (e) {}
    if (serverVal && lastServer !== serverVal) {
      try {
        root.localStorage.setItem(serverKey, serverVal);
        root.localStorage.setItem(storageKey, serverVal);
      } catch (e2) {}
      return serverVal;
    }
    if (stored && validator(stored)) return stored;
    if (serverVal) return serverVal;
    return fallback;
  }

  function getLoginLayout() {
    return getLoginPref('azam-login-layout', LAYOUT_KEY, LAYOUT_SERVER_KEY, isValidLoginLayout, DEFAULT_LOGIN_LAYOUT);
  }

  function getLoginHalo() {
    return getLoginPref('azam-login-halo', HALO_KEY, HALO_SERVER_KEY, isValidLoginHalo, DEFAULT_LOGIN_HALO);
  }

  function applyLoginAttrs(layout, halo) {
    var docEl = document.documentElement;
    if (!docEl) return;
    var l = isValidLoginLayout(layout) ? layout : getLoginLayout();
    var h = isValidLoginHalo(halo) ? halo : getLoginHalo();
    docEl.setAttribute('data-azam-login-layout', l);
    docEl.setAttribute('data-azam-login-halo', h);
  }

  function setMetaTag(name, content) {
    try {
      var metaEl = document.querySelector('meta[name="' + name + '"]');
      if (content) {
        if (!metaEl && document.head) {
          metaEl = document.createElement('meta');
          metaEl.setAttribute('name', name);
          document.head.appendChild(metaEl);
        }
        if (metaEl) metaEl.setAttribute('content', content);
      } else if (metaEl) {
        metaEl.remove();
      }
    } catch (e) {}
  }

  function getActiveSkin() {
    var serverDefault = readMetaDefault();
    var stored = null;
    var lastServer = null;
    try {
      stored = root.localStorage.getItem(STORAGE_KEY);
      lastServer = root.localStorage.getItem(SERVER_SYNC_KEY);
    } catch (e) {
      stored = null;
      lastServer = null;
    }
    // If the server-authoritative default changed (or is set for a fresh browser), adopt it.
    // On first visit after upgrading with no server skin set (""), preserve any existing local pick.
    if (lastServer !== serverDefault) {
      try {
        root.localStorage.setItem(SERVER_SYNC_KEY, serverDefault);
        if (stored !== null && (lastServer !== null || serverDefault !== '')) {
          root.localStorage.removeItem(STORAGE_KEY);
          stored = null;
        }
      } catch (e) {}
      if (lastServer !== null || serverDefault !== '') {
        return serverDefault;
      }
    }
    if (stored === 'none' || stored === '') return '';
    if (isValidSkin(stored)) return stored;
    return serverDefault;
  }

  function applySkinToRoot(skinId) {
    var docEl = document.documentElement;
    if (!docEl) return '';
    if (isValidSkin(skinId)) {
      docEl.setAttribute('data-azam-skin', skinId);
      docEl.style.background = SKIN_MAP[skinId].bgDeep;
      docEl.style.setProperty('--pnq-boot-bg', SKIN_MAP[skinId].bgDeep);
      var flow = document.querySelector('.pnq-canvas-flow');
      if (flow) flow.setAttribute('data-azam-skin', skinId);
      return skinId;
    }
    docEl.removeAttribute('data-azam-skin');
    docEl.style.removeProperty('background');
    docEl.style.removeProperty('--pnq-boot-bg');
    var flowEl = document.querySelector('.pnq-canvas-flow');
    if (flowEl) flowEl.removeAttribute('data-azam-skin');
    // Let PNetLab restore its own theme background cleanly
    if (root.PnqBootBg && root.PnqBootBg.profile && root.PnqBootBg.page) {
      try {
        var prof = root.PnqBootBg.profile();
        var isCanvas = !!document.querySelector('.pnq-canvas-flow, #loading-lab');
        var bg = isCanvas && root.PnqBootBg.canvas
          ? root.PnqBootBg.canvas(prof, root.PnqBootBg.mode ? root.PnqBootBg.mode() : 'dark')
          : root.PnqBootBg.page(prof);
        docEl.style.background = bg;
        docEl.style.setProperty('--pnq-boot-bg', bg);
      } catch (e) {}
    }
    return '';
  }

  var persistSeqByKey = { skin: 0, login_layout: 0, login_halo: 0 };
  function persistServerPrefs(payload, onSuccess, onError) {
    if (typeof root.fetch !== 'function') return Promise.resolve(false);
    var payloadKeys = ['skin', 'login_layout', 'login_halo'].filter(function (k) {
      return Object.prototype.hasOwnProperty.call(payload, k);
    });
    var mySeqs = {};
    for (var i = 0; i < payloadKeys.length; i++) {
      var pk = payloadKeys[i];
      persistSeqByKey[pk] = (persistSeqByKey[pk] || 0) + 1;
      mySeqs[pk] = persistSeqByKey[pk];
    }
    function isKeyLatest(k) {
      return Object.prototype.hasOwnProperty.call(mySeqs, k) && mySeqs[k] === persistSeqByKey[k];
    }
    function anyLatest() {
      if (!payloadKeys.length) return true;
      for (var j = 0; j < payloadKeys.length; j++) {
        if (isKeyLatest(payloadKeys[j])) return true;
      }
      return false;
    }
    return root.fetch('/api/ext/studio-skin', {
      method: 'POST',
      credentials: 'same-origin',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload)
    }).then(function (resp) {
      if (!resp.ok) throw new Error('HTTP ' + resp.status);
      if (!anyLatest()) return false;
      if (isKeyLatest('skin')) {
        var nextSkin = payload.skin === 'none' ? '' : (payload.skin || '');
        try { root.localStorage.setItem(SERVER_SYNC_KEY, nextSkin); } catch (e) {}
        setMetaTag('azam-default-skin', nextSkin);
      }
      if (isKeyLatest('login_layout')) {
        var nextLay = payload.login_layout;
        try {
          root.localStorage.setItem(LAYOUT_SERVER_KEY, nextLay);
          root.localStorage.setItem(LAYOUT_KEY, nextLay);
        } catch (e2) {}
        setMetaTag('azam-login-layout', nextLay);
      }
      if (isKeyLatest('login_halo')) {
        var nextHalo = payload.login_halo;
        try {
          root.localStorage.setItem(HALO_SERVER_KEY, nextHalo);
          root.localStorage.setItem(HALO_KEY, nextHalo);
        } catch (e3) {}
        setMetaTag('azam-login-halo', nextHalo);
      }
      if (typeof onSuccess === 'function') onSuccess();
      return true;
    }).catch(function (err) {
      if (!anyLatest()) return false;
      if (typeof onError === 'function') onError(err);
      return false;
    });
  }

  function persistServerSkin(next, onSuccess, onError) {
    return persistServerPrefs({ skin: next || 'none' }, onSuccess, onError);
  }

  function setLoginLayout(layoutId, opts) {
    var next = isValidLoginLayout(layoutId) ? layoutId : DEFAULT_LOGIN_LAYOUT;
    try { root.localStorage.setItem(LAYOUT_KEY, next); } catch (e) {}
    applyLoginAttrs(next, getLoginHalo());
    if (opts && opts.persistServer) {
      persistServerPrefs({ login_layout: next }, opts.onSuccess, opts.onError);
    }
    return next;
  }

  function setLoginHalo(haloMode, opts) {
    var next = isValidLoginHalo(haloMode) ? haloMode : DEFAULT_LOGIN_HALO;
    try { root.localStorage.setItem(HALO_KEY, next); } catch (e) {}
    applyLoginAttrs(getLoginLayout(), next);
    if (opts && opts.persistServer) {
      persistServerPrefs({ login_halo: next }, opts.onSuccess, opts.onError);
    }
    return next;
  }

  function setSkin(skinId, opts) {
    var next = isValidSkin(skinId) ? skinId : '';
    try {
      root.localStorage.setItem(STORAGE_KEY, next || 'none');
    } catch (e) {}
    applySkinToRoot(next);
    if (opts && opts.persistServer) {
      persistServerSkin(next, opts.onSuccess, opts.onError);
    }
    try {
      root.dispatchEvent(new CustomEvent(DEFAULT_EVENT, { detail: { skin: next } }));
    } catch (e2) {}
    return next;
  }

  // Run immediately in <head> before first paint to prevent FOUC
  var initialSkin = getActiveSkin();
  applySkinToRoot(initialSkin);
  applyLoginAttrs(getLoginLayout(), getLoginHalo());

  // Re-assert Studio boot color if stock pnq-theme finishes async config load
  root.addEventListener('pnq:theme-change', function () {
    var active = getActiveSkin();
    if (active) applySkinToRoot(active);
    setTimeout(syncThemeCards, 0);
  });
  document.addEventListener('pnq:theme-applied', function () {
    setTimeout(syncThemeCards, 0);
  });

  // Sync across tabs without polling
  root.addEventListener('storage', function (e) {
    if (e.key === STORAGE_KEY || e.key === null) {
      var activeAfter = getActiveSkin();
      applySkinToRoot(activeAfter);
      syncThemeCards();
      if (document.body && document.body.classList.contains('azam-login-active') && !activeAfter) {
        root.location.reload();
        return;
      }
    }
    if (e.key === LAYOUT_KEY || e.key === HALO_KEY || e.key === null) {
      var prevLay = document.documentElement ? document.documentElement.getAttribute('data-azam-login-layout') : '';
      var nextLay = getLoginLayout();
      applyLoginAttrs(nextLay, getLoginHalo());
      syncLoginLayoutPicker();
      if (document.getElementById('login-form') && (e.key === LAYOUT_KEY || e.key === null) && prevLay !== nextLay) {
        root.location.reload();
      }
    }
  });

  // --------------------------------------------------------------------------
  // Login Page Enhancement (/login/) — L2 Aurora Mesh + Circular Portrait Halo
  // Runs ONLY when an Azam Studio skin is selected. Stock login stays 100% untouched.
  // --------------------------------------------------------------------------
  function centerLogoBounds(img) {
    if (!img || !img.complete || !img.naturalWidth || !img.naturalHeight) return;
    try {
      var canvas = document.createElement('canvas');
      var sample = 64;
      canvas.width = sample;
      canvas.height = sample;
      var ctx = canvas.getContext('2d', { willReadFrequently: true });
      if (!ctx) return;
      ctx.clearRect(0, 0, sample, sample);
      ctx.drawImage(img, 0, 0, sample, sample);
      var data = ctx.getImageData(0, 0, sample, sample).data;
      var minX = sample, minY = sample, maxX = -1, maxY = -1;
      for (var y = 0; y < sample; y++) {
        for (var x = 0; x < sample; x++) {
          var alpha = data[(y * sample + x) * 4 + 3];
          if (alpha > 16) {
            if (x < minX) minX = x;
            if (x > maxX) maxX = x;
            if (y < minY) minY = y;
            if (y > maxY) maxY = y;
          }
        }
      }
      if (maxX < minX || maxY < minY) return;

      var aspect = img.naturalWidth / img.naturalHeight;
      var rW = aspect >= 1 ? 1 : aspect;
      var rH = aspect >= 1 ? (1 / aspect) : 1;
      var offX = (1 - rW) / 2;
      var offY = (1 - rH) / 2;

      var cxNorm = ((minX + maxX + 1) / 2) / sample;
      var topNorm = minY / sample;
      var botNorm = (maxY + 1) / sample;

      var boxCx = offX + rW * cxNorm;
      var boxTop = offY + rH * topNorm;
      var boxBot = offY + rH * botNorm;

      var txPct = Math.max(-14, Math.min(14, (0.5 - boxCx) * 100));
      var tyPct = 0;
      if (boxTop < 0.08 && boxBot < 0.96) {
        tyPct = Math.min(8, (0.09 - boxTop) * 100);
      } else if (boxTop > 0.16 && boxBot > 0.90) {
        tyPct = Math.max(-6, (0.14 - boxTop) * 100);
      }

      // Apply only optical translation; never zoom-crop the subject
      img.style.transform = 'translate(' + txPct.toFixed(2) + '%, ' + tyPct.toFixed(2) + '%)';
    } catch (e) {
      // Cross-origin or tainted fallback keeps default contain center
    }
  }

  function mountLoginLayout() {
    var form = document.getElementById('login-form');
    if (!form) return;
    var wrap = form.closest('.login-wrap');
    if (!wrap) return;
    var layout = getLoginLayout();
    applyLoginAttrs(layout, getLoginHalo());
    if (document.querySelector('.azam-login-frame')) return;

    var frame = document.createElement('div');
    frame.className = 'azam-login-frame';

    if (layout === 'split-hero') {
      var deck = document.createElement('div');
      deck.className = 'azam-login-deck';

      var hero = document.createElement('section');
      hero.className = 'azam-login-hero';
      hero.setAttribute('aria-label', 'Platform identity');

      var heroTop = document.createElement('div');
      heroTop.className = 'azam-lh-top';
      var kicker = document.createElement('span');
      kicker.className = 'azam-lh-kicker';
      kicker.textContent = '● Lab Platform';
      var verPill = document.createElement('span');
      verPill.className = 'azam-lh-ver';
      verPill.id = 'azam-lh-ver';
      verPill.textContent = 'v…';
      heroTop.appendChild(kicker);
      heroTop.appendChild(verPill);

      var heroCenter = document.createElement('div');
      heroCenter.className = 'azam-lh-center';
      var brand = wrap.querySelector('.brand');
      var hdr = document.getElementById('login-header');
      var verLine = document.getElementById('version-line');
      if (brand) heroCenter.appendChild(brand);
      if (hdr) heroCenter.appendChild(hdr);
      if (verLine) {
        verLine.classList.add('azam-lh-ver-src');
        heroCenter.appendChild(verLine);
      }

      var specs = document.createElement('div');
      specs.className = 'azam-lh-specs';
      var specItems = [
        ['Engine', 'PNetLab Go'],
        ['Render', '0px Blur'],
        ['Idle Load', '0% CPU']
      ];
      for (var si = 0; si < specItems.length; si++) {
        var sp = document.createElement('div');
        sp.className = 'azam-lh-spec';
        var sk = document.createElement('span');
        sk.textContent = specItems[si][0];
        var sv = document.createElement('strong');
        sv.textContent = specItems[si][1];
        sp.appendChild(sk);
        sp.appendChild(sv);
        specs.appendChild(sp);
      }

      hero.appendChild(heroTop);
      hero.appendChild(heroCenter);
      hero.appendChild(specs);

      var pane = document.createElement('section');
      pane.className = 'azam-login-pane';
      var paneH = document.createElement('h1');
      paneH.className = 'azam-lp-title';
      paneH.textContent = 'Sign in to Workspace';
      pane.appendChild(paneH);
      var card = form.closest('.login-card');
      var defAcc = document.getElementById('default-account');
      if (defAcc && (!card || !card.contains(defAcc))) pane.appendChild(defAcc);
      if (card) pane.appendChild(card);
      else pane.appendChild(form);

      deck.appendChild(hero);
      deck.appendChild(pane);
      frame.appendChild(deck);

      var firstFoot = wrap.querySelector('.footnote');
      if (firstFoot) wrap.insertBefore(frame, firstFoot);
      else wrap.appendChild(frame);

      // Mirror live #version-value from stock login.js -> disconnect observer once resolved
      var verVal = document.getElementById('version-value');
      if (verVal) {
        var syncVer = function () {
          var t = (verVal.textContent || '').trim();
          if (t && t !== '…' && t !== '...') {
            verPill.textContent = t === '—' ? 'v—' : ('v' + t.replace(/^v/i, ''));
            return true;
          }
          return false;
        };
        if (!syncVer() && typeof MutationObserver === 'function') {
          var vObs = new MutationObserver(function () {
            if (syncVer()) vObs.disconnect();
          });
          vObs.observe(verVal, { childList: true, characterData: true, subtree: true });
          setTimeout(function () { vObs.disconnect(); }, 10000);
        }
      }
      return;
    }

    // wide-centered / classic: keep vertical stack, wrap .login-card in explicit-width L-bracket frame
    var card = form.closest('.login-card');
    if (card && card.parentElement) {
      card.parentElement.insertBefore(frame, card);
      frame.appendChild(card);
    }
  }

  function enhanceLogin() {
    if (!getActiveSkin()) return;
    var form = document.getElementById('login-form');
    if (!form) return;
    var body = document.body;
    if (!body || body.classList.contains('azam-login-active')) return;
    body.classList.add('azam-login-active');

    mountLoginLayout();

    // Static L2 dot-matrix mesh + subtle SVG network arcs behind login card
    var mesh = document.createElement('div');
    mesh.className = 'azam-login-mesh';
    mesh.setAttribute('aria-hidden', 'true');
    body.insertBefore(mesh, body.firstChild);

    var svgNS = 'http://www.w3.org/2000/svg';
    var svg = document.createElementNS(svgNS, 'svg');
    svg.setAttribute('class', 'azam-login-svg');
    svg.setAttribute('viewBox', '0 0 1200 800');
    svg.setAttribute('preserveAspectRatio', 'xMidYMid slice');
    svg.setAttribute('aria-hidden', 'true');
    svg.innerHTML =
      '<defs>' +
        '<linearGradient id="azam-lg-1" x1="0%" y1="0%" x2="100%" y2="100%">' +
          '<stop offset="0%" stop-color="var(--azam-accent)" stop-opacity="0.28"/>' +
          '<stop offset="100%" stop-color="var(--azam-accent-2)" stop-opacity="0.06"/>' +
        '</linearGradient>' +
      '</defs>' +
      '<path d="M-40 620 C 260 470, 420 690, 660 460 S 1020 260, 1260 190" fill="none" stroke="url(#azam-lg-1)" stroke-width="1.5"/>' +
      '<path d="M-20 220 C 240 310, 420 120, 740 280 S 1040 580, 1240 640" fill="none" stroke="url(#azam-lg-1)" stroke-width="1.2" stroke-dasharray="5 6"/>' +
      '<circle cx="215" cy="542" r="4" fill="var(--azam-accent)" fill-opacity="0.45"/>' +
      '<circle cx="660" cy="460" r="4.5" fill="var(--azam-accent-2)" fill-opacity="0.42"/>' +
      '<circle cx="965" cy="305" r="3.5" fill="var(--azam-accent)" fill-opacity="0.38"/>' +
      '<circle cx="310" cy="242" r="3.5" fill="var(--azam-accent-2)" fill-opacity="0.35"/>';
    body.insertBefore(svg, mesh.nextSibling);

    // Wrap #brand-logo cleanly in circular studio halo without zooming/cropping
    var logo = document.getElementById('brand-logo');
    if (logo && logo.parentElement && !logo.closest('.azam-brand-halo')) {
      var halo = document.createElement('div');
      halo.className = 'azam-brand-halo';
      var aura = document.createElement('span');
      aura.className = 'azam-brand-halo-aura';
      aura.setAttribute('aria-hidden', 'true');
      var ring = document.createElement('span');
      ring.className = 'azam-brand-halo-ring';
      ring.setAttribute('aria-hidden', 'true');
      var inner = document.createElement('span');
      inner.className = 'azam-brand-halo-inner';

      logo.parentElement.insertBefore(halo, logo);
      halo.appendChild(aura);
      halo.appendChild(ring);
      halo.appendChild(inner);
      inner.appendChild(logo);

      if (logo.complete && logo.naturalWidth > 0) {
        centerLogoBounds(logo);
      }
      logo.addEventListener('load', function () {
        centerLogoBounds(logo);
      });
    }

    // Native 8.4.7 login ships #password-toggle / .pw-wrap (legacy .azam-pw-* fallback removed for 8.4.7+)
    // Segmented pill (Default | HTML5) synced to #console-pref
    var sel = document.getElementById('console-pref');
    if (sel && sel.parentElement && !sel.parentElement.querySelector('.azam-seg')) {
      sel.hidden = true;
      var seg = document.createElement('div');
      seg.className = 'azam-seg';
      seg.setAttribute('role', 'group');
      seg.setAttribute('aria-label', 'Console preference');

      var opts = [
        { val: 'native', label: 'Default Console' },
        { val: 'html5', label: 'HTML5 Console' }
      ];
      var btns = [];
      function syncSeg() {
        for (var j = 0; j < btns.length; j++) {
          var active = btns[j].dataset.val === (sel.value || 'native');
          btns[j].classList.toggle('is-active', active);
          btns[j].setAttribute('aria-pressed', active ? 'true' : 'false');
        }
      }
      for (var k = 0; k < opts.length; k++) {
        (function (opt) {
          var b = document.createElement('button');
          b.type = 'button';
          b.className = 'azam-seg-btn';
          b.dataset.val = opt.val;
          b.textContent = opt.label;
          b.addEventListener('click', function () {
            sel.value = opt.val;
            sel.dispatchEvent(new Event('change', { bubbles: true }));
            syncSeg();
          });
          btns.push(b);
          seg.appendChild(b);
        })(opts[k]);
      }
      sel.addEventListener('change', syncSeg);
      syncSeg();
      sel.parentElement.appendChild(seg);
    }
  }

  // --------------------------------------------------------------------------
  // System -> Themes Integration (/main/#/system)
  // Appends the 7 Studio skin cards into .theme-options; selecting stock clears Studio skin.
  // --------------------------------------------------------------------------
  function syncThemeCards() {
    var container = document.querySelector('.theme-card .theme-options');
    if (!container) return;
    var activeSkin = getActiveSkin();
    var stockBtns = container.querySelectorAll('[data-theme-profile]');
    for (var a = 0; a < stockBtns.length; a++) {
      if (activeSkin) {
        stockBtns[a].classList.remove('is-selected');
        stockBtns[a].setAttribute('aria-checked', 'false');
      } else {
        var currentStock = (root.PnqTheme && root.PnqTheme.read) ? root.PnqTheme.read() : document.documentElement.dataset.themeProfile;
        var match = stockBtns[a].getAttribute('data-theme-profile') === currentStock;
        stockBtns[a].classList.toggle('is-selected', match);
        stockBtns[a].setAttribute('aria-checked', match ? 'true' : 'false');
      }
    }
    var studioBtns = container.querySelectorAll('[data-azam-skin-option]');
    for (var b = 0; b < studioBtns.length; b++) {
      var isSel = studioBtns[b].getAttribute('data-azam-skin-option') === activeSkin;
      studioBtns[b].classList.toggle('is-selected', isSel);
      studioBtns[b].setAttribute('aria-checked', isSel ? 'true' : 'false');
    }
    var badge = container.querySelector('.azam-studio-badge');
    if (badge) {
      var isAdm = Boolean(root.PnqApp && root.PnqApp.isAdmin === true);
      badge.textContent = isAdm ? 'Server-Synced (All Browsers)' : 'Per-Browser Local Skin';
    }
  }

  function syncLoginLayoutPicker() {
    var picker = document.getElementById('azam-login-picker');
    if (!picker) return;
    var curLayout = getLoginLayout();
    var curHalo = getLoginHalo();
    var btns = picker.querySelectorAll('[data-azam-login-layout-btn]');
    for (var i = 0; i < btns.length; i++) {
      var id = btns[i].getAttribute('data-azam-login-layout-btn');
      var on = id === curLayout;
      btns[i].classList.toggle('is-active', on);
      btns[i].setAttribute('aria-pressed', on ? 'true' : 'false');
      var tag = btns[i].querySelector('.azam-lp-tag');
      if (tag) tag.hidden = !on;
    }
    var chk = picker.querySelector('#azam-login-halo-static');
    if (chk) chk.checked = curHalo !== 'spin';
  }

  function buildLoginWireframe(id) {
    var thumb = document.createElement('span');
    thumb.className = 'azam-lp-thumb';
    thumb.setAttribute('aria-hidden', 'true');
    if (id === 'split-hero') {
      thumb.innerHTML =
        '<span class="azam-wf-split">' +
          '<span class="azam-wf-l"><i class="azam-wf-dot"></i><i class="azam-wf-line"></i></span>' +
          '<span class="azam-wf-r"><i class="azam-wf-inp"></i><i class="azam-wf-inp"></i><i class="azam-wf-btn"></i></span>' +
        '</span>';
    } else if (id === 'wide-centered') {
      thumb.innerHTML =
        '<span class="azam-wf-cent">' +
          '<i class="azam-wf-dot azam-wf-dot--m"></i>' +
          '<span class="azam-wf-card azam-wf-card--w"><i class="azam-wf-inp"></i><i class="azam-wf-inp"></i><i class="azam-wf-btn"></i></span>' +
        '</span>';
    } else {
      thumb.innerHTML =
        '<span class="azam-wf-cent">' +
          '<i class="azam-wf-dot azam-wf-dot--s"></i>' +
          '<span class="azam-wf-card azam-wf-card--c"><i class="azam-wf-inp"></i><i class="azam-wf-inp"></i><i class="azam-wf-btn"></i></span>' +
        '</span>';
    }
    return thumb;
  }

  function mountLoginLayoutPicker(themeCard) {
    if (!themeCard || !themeCard.parentElement) return;
    var isAdm = Boolean(root.PnqApp && root.PnqApp.isAdmin === true);
    var existing = document.getElementById('azam-login-picker');
    if (!isAdm) {
      if (existing) existing.remove();
      return;
    }
    if (existing) {
      syncLoginLayoutPicker();
      return;
    }

    var box = document.createElement('section');
    box.id = 'azam-login-picker';
    box.className = 'azam-login-picker card';
    box.setAttribute('aria-label', 'Login Screen Layout');

    var head = document.createElement('div');
    head.className = 'azam-lp-head';
    var headLeft = document.createElement('div');
    var hTitle = document.createElement('h2');
    hTitle.className = 'azam-lp-heading';
    hTitle.textContent = 'Login Screen Layout';
    var hSub = document.createElement('p');
    hSub.className = 'azam-lp-sub';
    hSub.textContent = 'Server-wide default for /login/ (saved in studio-skin.json · zero flash on incognito browsers)';
    headLeft.appendChild(hTitle);
    headLeft.appendChild(hSub);

    var headRight = document.createElement('div');
    headRight.className = 'azam-lp-head-right';
    var pill = document.createElement('span');
    pill.className = 'azam-lp-pill';
    pill.textContent = '0% CPU · 0px BLUR';
    var prev = document.createElement('a');
    prev.className = 'azam-lp-preview';
    prev.href = '/login/';
    prev.target = '_blank';
    prev.rel = 'noopener noreferrer';
    prev.textContent = 'Preview /login/ ↗';
    headRight.appendChild(pill);
    headRight.appendChild(prev);

    head.appendChild(headLeft);
    head.appendChild(headRight);
    box.appendChild(head);

    var grid = document.createElement('div');
    grid.className = 'azam-lp-grid';

    var statusNote = document.createElement('span');
    statusNote.className = 'azam-lp-status';
    statusNote.textContent = 'Admin-only · applies to fresh & incognito browsers';

    LOGIN_LAYOUTS.forEach(function (item) {
      var btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'azam-lp-opt';
      btn.setAttribute('data-azam-login-layout-btn', item.id);
      btn.setAttribute('aria-pressed', 'false');

      var meta = document.createElement('span');
      meta.className = 'azam-lp-meta';
      var mRow = document.createElement('span');
      mRow.className = 'azam-lp-mrow';
      var mName = document.createElement('span');
      mName.className = 'azam-lp-name';
      mName.textContent = item.label;
      var mTag = document.createElement('span');
      mTag.className = 'azam-lp-tag';
      mTag.textContent = 'ACTIVE';
      mTag.hidden = true;
      mRow.appendChild(mName);
      mRow.appendChild(mTag);

      var mDesc = document.createElement('span');
      mDesc.className = 'azam-lp-desc';
      mDesc.textContent = item.desc;
      meta.appendChild(mRow);
      meta.appendChild(mDesc);

      btn.appendChild(buildLoginWireframe(item.id));
      btn.appendChild(meta);

      btn.addEventListener('click', function () {
        setLoginLayout(item.id, {
          persistServer: true,
          onSuccess: function () {
            statusNote.textContent = item.label + ' saved server-side for /login/.';
            if (root.PnqApp && root.PnqApp.toast) {
              root.PnqApp.toast('Login layout saved: ' + item.label, 'ok');
            }
          },
          onError: function (err) {
            statusNote.textContent = 'Failed to save login layout (' + (err && err.message || err) + ').';
            if (root.PnqApp && root.PnqApp.toast) {
              root.PnqApp.toast('Could not save login layout: ' + (err && err.message || err), 'warn');
            }
          }
        });
        syncLoginLayoutPicker();
      });

      grid.appendChild(btn);
    });
    box.appendChild(grid);

    var foot = document.createElement('div');
    foot.className = 'azam-lp-foot';
    var chkLbl = document.createElement('label');
    chkLbl.className = 'azam-lp-chk';
    var chk = document.createElement('input');
    chk.type = 'checkbox';
    chk.id = 'azam-login-halo-static';
    chk.addEventListener('change', function () {
      var mode = chk.checked ? 'static' : 'spin';
      setLoginHalo(mode, {
        persistServer: true,
        onSuccess: function () {
          statusNote.textContent = mode === 'static'
            ? 'Static zero-CPU halo saved.'
            : 'Slow /login/-only halo spin enabled.';
          if (root.PnqApp && root.PnqApp.toast) {
            root.PnqApp.toast(mode === 'static' ? 'Static zero-CPU halo enabled.' : 'Login halo spin enabled.', 'ok');
          }
        },
        onError: function (err) {
          statusNote.textContent = 'Failed to save halo setting (' + (err && err.message || err) + ').';
        }
      });
    });
    var chkTxt = document.createElement('span');
    chkTxt.textContent = 'Static zero-CPU portrait halo (recommended — turn off to re-enable slow /login/-only halo spin)';
    chkLbl.appendChild(chk);
    chkLbl.appendChild(chkTxt);
    foot.appendChild(chkLbl);
    foot.appendChild(statusNote);
    box.appendChild(foot);

    themeCard.parentElement.insertBefore(box, themeCard.nextSibling);
    syncLoginLayoutPicker();

    if (typeof root.fetch === 'function') {
      var seqLayoutAtMount = persistSeqByKey.login_layout;
      var seqHaloAtMount = persistSeqByKey.login_halo;
      root.fetch('/api/ext/studio-skin', { credentials: 'same-origin' })
        .then(function (resp) {
          if (!resp.ok) return null;
          return resp.json();
        })
        .then(function (json) {
          if (!json || typeof json !== 'object') return;
          var d = (json.data && typeof json.data === 'object') ? json.data : json;
          var srvLayout = typeof d.login_layout === 'string' && isValidLoginLayout(d.login_layout) ? d.login_layout : '';
          var srvHalo = typeof d.login_halo === 'string' && isValidLoginHalo(d.login_halo) ? d.login_halo : '';
          if (srvLayout && persistSeqByKey.login_layout === seqLayoutAtMount) {
            try {
              root.localStorage.setItem(LAYOUT_SERVER_KEY, srvLayout);
              root.localStorage.setItem(LAYOUT_KEY, srvLayout);
            } catch (e) {}
            setMetaTag('azam-login-layout', srvLayout);
          }
          if (srvHalo && persistSeqByKey.login_halo === seqHaloAtMount) {
            try {
              root.localStorage.setItem(HALO_SERVER_KEY, srvHalo);
              root.localStorage.setItem(HALO_KEY, srvHalo);
            } catch (e2) {}
            setMetaTag('azam-login-halo', srvHalo);
          }
          if (srvLayout || srvHalo) {
            applyLoginAttrs(getLoginLayout(), getLoginHalo());
            syncLoginLayoutPicker();
          }
        })
        .catch(function () {});
    }
  }

  function mountSystemThemes() {
    var card = document.querySelector('.theme-card');
    if (!card) return;
    mountLoginLayoutPicker(card);
    var options = card.querySelector('.theme-options');
    if (!options) return;
    // Remove duplicate Catppuccin Frappe (mint-teal) card from DOM (overlaps Nord/ocean-teal)
    var dupMt = options.querySelector('.theme-option[data-theme-profile="mint-teal"]');
    if (dupMt) dupMt.remove();
    if (options.querySelector('[data-azam-skin-option]')) {
      syncThemeCards();
      return;
    }

    var canPersistAdmin = function () {
      return Boolean(root.PnqApp && root.PnqApp.isAdmin === true);
    };
    var statusEl = card.querySelector('.theme-status');

    // Clear Studio skin (and server default for admins) whenever any built-in stock theme card button is clicked
    if (!options.dataset.azamStockHooked) {
      options.dataset.azamStockHooked = '1';
      options.addEventListener('click', function (ev) {
        var btn = ev.target && ev.target.closest ? ev.target.closest('.theme-option[data-theme-profile]') : null;
        if (!btn || !options.contains(btn) || btn.hasAttribute('data-azam-skin-option')) return;
        setSkin('', {
          persistServer: canPersistAdmin(),
          onError: function (err) {
            if (root.PnqApp && root.PnqApp.toast) {
              root.PnqApp.toast('Theme saved locally, but failed to clear server default skin: ' + (err && err.message || err), 'warn');
            }
          }
        });
        syncThemeCards();
      });
    }

    var head = document.createElement('div');
    head.className = 'azam-studio-section-head';
    var titleSpan = document.createElement('span');
    titleSpan.textContent = 'Azam Studio Skins';
    var badgeSpan = document.createElement('span');
    badgeSpan.className = 'azam-studio-badge';
    badgeSpan.textContent = canPersistAdmin() ? 'Server-Synced (All Browsers)' : 'Per-Browser Local Skin';
    head.appendChild(titleSpan);
    head.appendChild(badgeSpan);
    options.appendChild(head);

    SKINS.forEach(function (skin) {
      var button = document.createElement('button');
      button.type = 'button';
      button.className = 'theme-option';
      button.setAttribute('role', 'radio');
      button.setAttribute('data-azam-skin-option', skin.id);
      button.setAttribute('aria-label', skin.label + ' studio theme');
      // Admins persist server-side for all browsers/devices; non-admins toggle locally in localStorage.

      var swatch = document.createElement('span');
      swatch.className = 'theme-swatch';
      swatch.setAttribute('aria-hidden', 'true');
      var name = document.createElement('span');
      name.className = 'theme-option-name';
      name.textContent = skin.label;
      var desc = document.createElement('span');
      desc.className = 'theme-option-desc';
      desc.textContent = skin.description;

      button.appendChild(swatch);
      button.appendChild(name);
      button.appendChild(desc);

      if (skin.chips && skin.chips.length) {
        var strip = document.createElement('span');
        strip.className = 'azam-chip-strip';
        strip.setAttribute('aria-hidden', 'true');
        for (var c = 0; c < skin.chips.length; c++) {
          var chip = document.createElement('i');
          chip.style.background = skin.chips[c];
          strip.appendChild(chip);
        }
        button.appendChild(strip);
      }

      button.addEventListener('click', function () {
        var willPersist = canPersistAdmin();
        setSkin(skin.id, {
          persistServer: willPersist,
          onSuccess: function () {
            if (statusEl) {
              statusEl.className = 'theme-status';
              statusEl.textContent = skin.label + ' Studio saved server-side for all browsers and devices.';
            }
            if (root.PnqApp && root.PnqApp.toast) {
              root.PnqApp.toast(skin.label + ' Studio saved server-side.', 'ok');
            }
          },
          onError: function (err) {
            if (statusEl) {
              statusEl.textContent = skin.label + ' Studio applied locally; server save failed (' + (err && err.message || err) + ').';
            }
            if (root.PnqApp && root.PnqApp.toast) {
              root.PnqApp.toast('Could not persist Studio skin server-side: ' + (err && err.message || err), 'warn');
            }
          }
        });
        // Ensure dark palette preference on stock underlying tokens for coherence (admin only for global state)
        if (willPersist && root.PnqTheme && root.PnqTheme.apply && document.documentElement.dataset.theme === 'light') {
          try {
            root.PnqTheme.apply('macos-26-dark', false);
          } catch (e) {}
        }
        syncThemeCards();
        if (statusEl) {
          statusEl.className = 'theme-status';
          statusEl.textContent = skin.label + (willPersist
            ? ' Studio active — saving server default...'
            : ' Studio is active in this browser.');
        }
        if (!willPersist && root.PnqApp && root.PnqApp.toast) {
          root.PnqApp.toast(skin.label + ' Studio activated.', 'ok');
        }
      });

      options.appendChild(button);
    });

    syncThemeCards();
  }

  // --------------------------------------------------------------------------
  // Phase 4: Zero-Polling Quick Preview Card (/main/#/labs empty inspector)
  // --------------------------------------------------------------------------
  var RECENT_KEY = 'pnq.azam.recentLabs';
  var PIN_KEY = 'pnq.azam.pinnedLabs';
  var MAX_PINS = 3;
  function readLabList(key, cap) {
    try {
      var raw = root.localStorage.getItem(key);
      var arr = raw ? JSON.parse(raw) : [];
      return Array.isArray(arr) ? arr.slice(0, cap) : [];
    } catch (e) {
      return [];
    }
  }
  function readRecentLabs() { return readLabList(RECENT_KEY, 5); }
  function readPinnedLabs() { return readLabList(PIN_KEY, MAX_PINS); }
  function isPinnedPath(path) {
    return readPinnedLabs().some(function (x) { return x && x.path === path; });
  }
  function togglePinLab(name, path) {
    if (!path) return;
    try {
      var pins = readPinnedLabs();
      var exists = pins.some(function (x) { return x && x.path === path; });
      var next = exists
        ? pins.filter(function (x) { return x && x.path !== path; })
        : [{ name: String(name || path).slice(0, 80), path: String(path).slice(0, 220), ts: Date.now() }].concat(pins).slice(0, MAX_PINS);
      root.localStorage.setItem(PIN_KEY, JSON.stringify(next));
    } catch (e) {}
  }
  function recordRecentLab(name, path) {
    if (!name || !path) return;
    try {
      var list = readRecentLabs().filter(function (x) { return x && x.path !== path; });
      list.unshift({ name: String(name).slice(0, 80), path: String(path).slice(0, 220), ts: Date.now() });
      root.localStorage.setItem(RECENT_KEY, JSON.stringify(list.slice(0, 5)));
    } catch (e) {}
  }

  function buildQpRow(item, pinned) {
    var wrap = document.createElement('div');
    wrap.className = 'azam-qp-row-wrap';
    var pinBtn = document.createElement('button');
    pinBtn.type = 'button';
    pinBtn.className = 'azam-qp-pin' + (pinned ? ' is-pinned' : '');
    pinBtn.textContent = pinned ? '★' : '☆';
    pinBtn.title = pinned ? 'Unpin favorite' : 'Pin favorite (max ' + MAX_PINS + ')';
    pinBtn.setAttribute('aria-label', pinBtn.title + ': ' + item.name);
    pinBtn.addEventListener('click', function (ev) {
      ev.stopPropagation();
      togglePinLab(item.name, item.path);
      mountQuickPreview();
    });

    var row = document.createElement('button');
    row.type = 'button';
    row.className = 'azam-qp-item';
    row.title = 'Open ' + item.path;
    var main = document.createElement('div');
    main.className = 'azam-qp-item-main';
    var nm = document.createElement('div');
    nm.textContent = item.name;
    var dir = document.createElement('small');
    dir.textContent = (item.path.split('/').slice(0, -1).pop() || 'Workspace') + (pinned ? ' · Pinned' : '');
    main.appendChild(nm);
    main.appendChild(dir);
    var go = document.createElement('span');
    go.className = 'azam-qp-launch';
    go.textContent = 'Launch →';
    row.appendChild(main);
    row.appendChild(go);
    row.addEventListener('click', function () {
      var selBtn = null;
      try {
        if (root.CSS && root.CSS.escape) {
          selBtn = document.querySelector('[data-lab-select="' + root.CSS.escape(item.path) + '"]');
        }
      } catch (e) {}
      if (selBtn) {
        selBtn.click();
        return;
      }
      if (typeof root.fetch === 'function') {
        go.textContent = 'Opening...';
        root.fetch('/api/labs/session/factory/create', {
          method: 'POST',
          credentials: 'same-origin',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ path: item.path })
        }).then(function (r) {
          if (!r.ok) throw new Error('HTTP ' + r.status);
          root.location.href = '/lab/topology';
        }).catch(function (err) {
          go.textContent = 'Launch →';
          if (root.PnqApp && root.PnqApp.toast) {
            root.PnqApp.toast('Could not open lab: ' + (err && err.message || err), 'warn');
          }
        });
      }
    });
    wrap.appendChild(pinBtn);
    wrap.appendChild(row);
    return wrap;
  }

  function mountQuickPreview() {
    var insp = document.querySelector('.pnq-labs__inspector');
    if (!insp) return;
    var emptyCtx = insp.querySelector('.pnq-labs__folder-context');
    var existing = insp.querySelector('#azam-quick-preview');
    if (!emptyCtx) {
      if (existing) existing.remove();
      return;
    }
    var meta = insp.querySelector('.pnq-labs__folder-meta');
    var dds = meta ? meta.querySelectorAll('dd') : [];
    var labsCount = dds[0] ? dds[0].textContent.trim() : '0';
    var subsCount = dds[1] ? dds[1].textContent.trim() : '0';
    var pins = readPinnedLabs();
    var rec = readRecentLabs();
    var sig = labsCount + '|' + subsCount + '|' + rec.map(function (x) { return x.path; }).join(',') + '|' + pins.map(function (x) { return x.path; }).join(',') + '|' + (getActiveSkin() || 'stock');
    if (existing && existing.dataset.sig === sig) return;
    if (existing) existing.remove();

    var card = document.createElement('div');
    card.id = 'azam-quick-preview';
    card.className = 'azam-qp';
    card.dataset.sig = sig;

    var kpis = document.createElement('div');
    kpis.className = 'azam-qp-kpis';
    [
      { val: labsCount, lbl: 'Labs', cls: '' },
      { val: subsCount, lbl: 'Subfolders', cls: 'is-accent' },
      { val: '0px', lbl: 'Blur Cost', cls: 'is-ok' }
    ].forEach(function (k) {
      var b = document.createElement('div');
      b.className = 'azam-qp-kpi';
      var v = document.createElement('div');
      v.className = 'azam-qp-kv ' + k.cls;
      v.textContent = k.val;
      var l = document.createElement('div');
      l.className = 'azam-qp-kl';
      l.textContent = k.lbl;
      b.appendChild(v);
      b.appendChild(l);
      kpis.appendChild(b);
    });
    card.appendChild(kpis);

    var box = document.createElement('div');
    box.className = 'azam-qp-box';
    var hdr = document.createElement('div');
    hdr.className = 'azam-qp-hdr';
    var hL = document.createElement('span');
    hL.textContent = 'Quick Jump Labs';
    var hR = document.createElement('span');
    hR.textContent = 'Tab/Enter · 0 Polling';
    hdr.appendChild(hL);
    hdr.appendChild(hR);
    box.appendChild(hdr);

    if (pins.length) {
      var ph = document.createElement('div');
      ph.className = 'azam-qp-subhdr';
      ph.innerHTML = '<span>★ Pinned Favorites</span><span>' + pins.length + '/' + MAX_PINS + '</span>';
      box.appendChild(ph);
      pins.forEach(function (item) { box.appendChild(buildQpRow(item, true)); });
    }

    var unpinned = rec.filter(function (x) { return x && !isPinnedPath(x.path); });
    if (pins.length && unpinned.length) {
      var rh = document.createElement('div');
      rh.className = 'azam-qp-subhdr';
      rh.innerHTML = '<span>Recent</span><span>Auto-tracked</span>';
      box.appendChild(rh);
    }

    if (!pins.length && !unpinned.length) {
      var em = document.createElement('div');
      em.className = 'azam-qp-empty';
      em.textContent = 'Click any lab to inspect it here and pin it to this quick-jump list.';
      box.appendChild(em);
    } else {
      unpinned.forEach(function (item) { box.appendChild(buildQpRow(item, false)); });
    }
    card.appendChild(box);

    var foot = document.createElement('div');
    foot.className = 'azam-qp-foot';
    var fL = document.createElement('div');
    var dot = document.createElement('span');
    dot.className = 'azam-qp-dot';
    fL.appendChild(dot);
    var skinObj = SKIN_MAP[getActiveSkin()];
    fL.appendChild(document.createTextNode((skinObj ? skinObj.label : 'Stock') + ' · Static UI'));
    var fR = document.createElement('span');
    fR.textContent = 'No bg timers';
    foot.appendChild(fL);
    foot.appendChild(fR);
    card.appendChild(foot);

    insp.appendChild(card);
  }

  function watchMainView() {
    var viewEl = document.getElementById('view');
    if (!viewEl) return;
    mountSystemThemes();
    mountQuickPreview();
    if (!viewEl.dataset.azamClickHooked) {
      viewEl.dataset.azamClickHooked = '1';
      viewEl.addEventListener('click', function (ev) {
        if (!ev.target || !ev.target.closest) return;
        if (ev.target.closest('#azam-quick-preview')) return;
        var el = ev.target.closest('tr[data-labpath], [data-lab-select]');
        if (!el) return;
        var p = el.getAttribute('data-labpath') || el.getAttribute('data-lab-select') || '';
        if (!p) return;
        var nmEl = el.querySelector('.pnq-labs__card-title, strong');
        var nm = (nmEl ? nmEl.textContent.trim() : '') || (p.split('/').pop() || p).replace(/\.unl$/i, '');
        recordRecentLab(nm, p);
        setTimeout(mountQuickPreview, 60);
      });
    }
    if (typeof MutationObserver === 'function' && !viewEl.dataset.azamObserved) {
      viewEl.dataset.azamObserved = '1';
      var deb = null;
      var obs = new MutationObserver(function () {
        if (deb) return;
        deb = setTimeout(function () {
          deb = null;
          if (document.querySelector('.theme-card')) {
            mountSystemThemes();
          }
          if (document.querySelector('.pnq-labs__inspector')) {
            mountQuickPreview();
          }
        }, 100);
      });
      obs.observe(viewEl, { childList: true, subtree: true });
    }
  }

  // --------------------------------------------------------------------------
  // Lab Topology Helpers (Canvas mount mirror + passive Switch icon fallback)
  // --------------------------------------------------------------------------
  function initLabHelpers() {
    var isLabPage = !!document.querySelector('#loading-lab, .pnq-canvas-flow') ||
      location.pathname.indexOf('/themes/') === 0 ||
      location.pathname.indexOf('/lab') === 0;
    if (!isLabPage) return;

    // Passive broken-icon healer (single capture listener, 0 polling)
    document.addEventListener('error', function (ev) {
      var img = ev.target;
      if (!img || img.tagName !== 'IMG') return;
      if (img.dataset && img.dataset.azamIconHealed) return;
      var src = img.getAttribute('src') || '';
      if (src.indexOf('Switch%20L2.png') !== -1 || src.indexOf('Switch L2.png') !== -1) {
        img.dataset.azamIconHealed = '1';
        img.src = '/images/icons/Switch.png';
      }
    }, true);

    var skin = getActiveSkin();
    if (skin) applySkinToRoot(skin);
    var body = document.body;
    if (body && typeof MutationObserver === 'function' && !body.dataset.azamFlowWatched) {
      body.dataset.azamFlowWatched = '1';
      var labObs = new MutationObserver(function () {
        var flow = document.querySelector('.pnq-canvas-flow');
        if (flow) {
          var s = getActiveSkin();
          if (s) flow.setAttribute('data-azam-skin', s);
          labObs.disconnect();
        }
      });
      labObs.observe(body, { childList: true, subtree: true });
      setTimeout(function () { labObs.disconnect(); }, 15000);
    }
  }

  function onReady() {
    applySkinToRoot(getActiveSkin());
    enhanceLogin();
    watchMainView();
    initLabHelpers();
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', onReady);
  } else {
    onReady();
  }

  root.addEventListener('hashchange', function () {
    setTimeout(function () {
      mountSystemThemes();
      mountQuickPreview();
    }, 60);
  });

  root.AzamSkins = {
    skins: SKINS,
    loginLayouts: LOGIN_LAYOUTS,
    get: getActiveSkin,
    set: setSkin,
    apply: applySkinToRoot,
    getLoginLayout: getLoginLayout,
    setLoginLayout: setLoginLayout,
    getLoginHalo: getLoginHalo,
    setLoginHalo: setLoginHalo,
    mountLoginLayout: mountLoginLayout
  };
})(window);
