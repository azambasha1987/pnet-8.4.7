/* ============================================================================
   Azam/Customization — Default Themes /login/ UX Enhancer
   Runs ONLY on /login/ when NO Azam Studio Skin (data-azam-skin) is active.
   Adds: static circular portrait badge, password eye toggle, segmented
   Default | HTML5 console control synced to #console-pref.
   Zero animations, zero aurora mesh, zero double-wrapping.
   ============================================================================ */
(function (root) {
  'use strict';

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
          if (data[(y * sample + x) * 4 + 3] > 16) {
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
      var boxCx = offX + rW * (((minX + maxX + 1) / 2) / sample);
      var boxTop = offY + rH * (minY / sample);
      var boxBot = offY + rH * ((maxY + 1) / sample);
      var txPct = Math.max(-14, Math.min(14, (0.5 - boxCx) * 100));
      var tyPct = 0;
      if (boxTop < 0.08 && boxBot < 0.96) tyPct = Math.min(8, (0.09 - boxTop) * 100);
      else if (boxTop > 0.16 && boxBot > 0.90) tyPct = Math.max(-6, (0.14 - boxTop) * 100);
      img.style.transform = 'translate(' + txPct.toFixed(2) + '%, ' + tyPct.toFixed(2) + '%)';
    } catch (e) {}
  }

  function enhanceDefaultLogin() {
    var docEl = document.documentElement;
    if (!docEl || docEl.hasAttribute('data-azam-skin')) return;
    var form = document.getElementById('login-form');
    if (!form) return;
    var body = document.body;
    if (!body || body.classList.contains('azam-login-active') || body.classList.contains('azam-default-login')) return;
    body.classList.add('azam-default-login');

    // Static circular framed portrait badge (never wraps if .azam-brand-halo already present)
    var logo = document.getElementById('brand-logo');
    if (logo && logo.parentElement && !logo.closest('.azam-brand-halo, .azam-default-brand-frame')) {
      var frame = document.createElement('div');
      frame.className = 'azam-default-brand-frame';
      logo.parentElement.insertBefore(frame, logo);
      frame.appendChild(logo);
      if (logo.complete && logo.naturalWidth > 0) centerLogoBounds(logo);
      logo.addEventListener('load', function () { centerLogoBounds(logo); });
    }

    // Accessible password show/hide eye toggle (skip when 8.4.7 ships native #password-toggle / .pw-wrap)
    var pass = document.getElementById('password');
    var hasNativePwToggle = !!(document.getElementById('password-toggle') || (pass && pass.closest && pass.closest('.pw-wrap')));
    if (pass && !hasNativePwToggle && pass.parentElement && !pass.parentElement.classList.contains('azam-pw-wrap')) {
      var pwWrap = document.createElement('div');
      pwWrap.className = 'azam-pw-wrap';
      pass.parentElement.insertBefore(pwWrap, pass);
      pwWrap.appendChild(pass);

      var eyeBtn = document.createElement('button');
      eyeBtn.type = 'button';
      eyeBtn.className = 'azam-pw-toggle';
      eyeBtn.setAttribute('aria-label', 'Show password');
      eyeBtn.setAttribute('aria-pressed', 'false');
      var EYE_OPEN =
        '<svg viewBox="0 0 24 24" aria-hidden="true">' +
          '<path d="M2 12s3.8-6.5 10-6.5S22 12 22 12s-3.8 6.5-10 6.5S2 12 2 12z"/>' +
          '<circle cx="12" cy="12" r="3"/>' +
        '</svg>';
      var EYE_OFF =
        '<svg viewBox="0 0 24 24" aria-hidden="true">' +
          '<path d="M17.94 17.94A10.4 10.4 0 0 1 12 19.5c-6.2 0-10-7.5-10-7.5a18.5 18.5 0 0 1 5.06-5.94"/>' +
          '<path d="M9.9 4.24A9.1 9.1 0 0 1 12 4.5c6.2 0 10 7.5 10 7.5a18.5 18.5 0 0 1-2.16 3.19"/>' +
          '<path d="M14.12 14.12a3 3 0 1 1-4.24-4.24"/>' +
          '<line x1="2" y1="2" x2="22" y2="22"/>' +
        '</svg>';
      eyeBtn.innerHTML = EYE_OPEN;
      eyeBtn.addEventListener('click', function () {
        var show = pass.type === 'password';
        pass.type = show ? 'text' : 'password';
        eyeBtn.innerHTML = show ? EYE_OFF : EYE_OPEN;
        eyeBtn.setAttribute('aria-pressed', show ? 'true' : 'false');
        eyeBtn.setAttribute('aria-label', show ? 'Hide password' : 'Show password');
      });
      pwWrap.appendChild(eyeBtn);
    }

    // Segmented pill (Default | HTML5) synced to hidden <select id="console-pref">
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
      var buttons = [];
      var syncActive = function () {
        var cur = sel.value || 'native';
        for (var i = 0; i < buttons.length; i++) {
          var on = buttons[i].dataset.val === cur;
          buttons[i].classList.toggle('is-active', on);
          buttons[i].setAttribute('aria-pressed', on ? 'true' : 'false');
        }
      };
      opts.forEach(function (opt) {
        var b = document.createElement('button');
        b.type = 'button';
        b.className = 'azam-seg-btn';
        b.dataset.val = opt.val;
        b.textContent = opt.label;
        b.addEventListener('click', function () {
          sel.value = opt.val;
          sel.dispatchEvent(new Event('change', { bubbles: true }));
          syncActive();
        });
        buttons.push(b);
        seg.appendChild(b);
      });
      sel.addEventListener('change', syncActive);
      sel.parentElement.appendChild(seg);
      syncActive();
    }
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', enhanceDefaultLogin);
  } else {
    enhanceDefaultLogin();
  }

  // If another tab switches Stock -> Studio while /login/ is open, reload so the Studio
  // login enhancer mounts cleanly instead of leaving default-login controls unstyled.
  var reloadIfStudioActive = function () {
    if (document.body && document.body.classList.contains('azam-default-login') &&
        document.documentElement && document.documentElement.hasAttribute('data-azam-skin')) {
      root.location.reload();
    }
  };
  root.addEventListener('storage', function (ev) {
    if (ev.key === 'pnq.azam.skin' || ev.key === null) {
      setTimeout(reloadIfStudioActive, 0);
    }
  });
  root.addEventListener('azam:skin-change', function (ev) {
    if (ev && ev.detail && ev.detail.skin) reloadIfStudioActive();
  });
})(window);
