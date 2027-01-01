/* Counts page opens and where visitors came from. Plain daily totals: no cookies, nothing that identifies anyone.
   Opening any page with ?notme marks this device as the owner's, so it's never counted again (?notme=0 undoes it). That mark is the only thing stored. */
(function () {
  var API = 'https://wheres-my-energy-relay.wheresmyenergy.workers.dev';
  var home = location.hostname.replace(/^www\./, '');
  if (home !== 'wheresmyenergyfrom.co.uk' || navigator.webdriver) return;
  try {
    var q = new URLSearchParams(location.search).get('notme');
    if (q === '0') localStorage.removeItem('wme-notme'); else if (q !== null) localStorage.setItem('wme-notme', '1');
    if (localStorage.getItem('wme-notme') === '1') return;
  } catch (e) {}
  var nav = performance.getEntriesByType ? performance.getEntriesByType('navigation')[0] : null;
  if (nav && nav.type === 'reload') return;
  var host = '';
  try { host = new URL(document.referrer).hostname.replace(/^www\./, ''); } catch (e) {}
  var ua = navigator.userAgent, from = '', utm = '', ref = '';
  try {
    // the address as it was opened: the home page tidies its own address bar before this runs
    var opened = new URLSearchParams(nav && nav.name ? new URL(nav.name).search : location.search);
    utm = (opened.get('utm_source') || '').toLowerCase();
    // our own links say where they were put (?ref=share); the home screen icon opens ?from=home
    ref = opened.get('from') === 'home' || matchMedia('(display-mode: standalone)').matches ? 'app' : (opened.get('ref') || '').toLowerCase();
  } catch (e) {}
  if (host !== home && !(nav && nav.type === 'back_forward')) {
    // AI assistants first: gemini.google.com would otherwise count as Google. ChatGPT often sends no referrer, only utm_source.
    from = /(^|\.)(chatgpt\.com|openai\.com|perplexity\.ai|claude\.ai|gemini\.google\.com|copilot\.microsoft\.com|^copilot\.|you\.com|phind\.com|meta\.ai|deepseek\.com|grok\.com)$/.test(host) || /chatgpt|openai|perplexity|claude|gemini|copilot/.test(utm) ? 'ai'
      : /Instagram/.test(ua) || /instagram\.com$/.test(host) ? 'instagram'
      : /FBAN|FBAV/.test(ua) || /(facebook\.com|fb\.me)$/.test(host) ? 'facebook'
      : /(^|\.)google\./.test(host) ? 'google'
      : /(^|\.)bing\.com$/.test(host) ? 'bing'
      : /(duckduckgo|yahoo|ecosia|brave|yandex|qwant|startpage)\./.test(host) ? 'search'
      : /(^t\.co|twitter\.com|^x\.com)$/.test(host) ? 'x'
      : /whatsapp/.test(host) ? 'whatsapp'
      : /(^t\.me|telegram)/.test(host) ? 'telegram'
      : /reddit\.com$/.test(host) ? 'reddit'
      : /tiktok\.com$/.test(host) ? 'tiktok'
      : /linkedin\.com$|^lnkd\.in$/.test(host) ? 'linkedin'
      : host ? 'other'
      : /^(share|whatsapp|email|calendar|app)$/.test(ref) ? ref : 'direct';
  }
  // the kind of page this is, and the kind of page on our site they came from, so daily totals show where people go next
  function pageKind(path) { var m = /^\/(area|station|future|data-centres|water)\/([^/]+\/)?/.exec(path); return m ? m[1] + (m[2] ? '' : '-list') : /^\/(index\.html)?$/.test(path) ? 'home' : /^\/(method|privacy|credits)/.test(path) ? 'about' : 'other'; }
  var at = pageKind(location.pathname), prev = '';
  try { if (host === home && (!nav || nav.type === 'navigate')) prev = pageKind(new URL(document.referrer).pathname); } catch (e) {}
  fetch(API + '/hit', { method: 'POST', keepalive: true, body: JSON.stringify({ e: 'view', d: document.currentScript ? document.currentScript.dataset.page : 'home', s: from, at: at, p: prev, pg: location.pathname, dp: 1 }) }).catch(function () {});
  // how far down the page people get, in quarters. Each quarter is counted once a visit; the home page counts its slides instead
  if (at !== 'home' && typeof addEventListener === 'function' && document.documentElement) {
    var deepest = 0, waiting = null;
    var measure = function () {
      waiting = null;
      var seen = (window.scrollY + window.innerHeight) / document.documentElement.scrollHeight, now = seen >= 0.97 ? 4 : Math.floor(seen * 4);
      if (!(now > deepest)) return;
      fetch(API + '/hit', { method: 'POST', keepalive: true, body: JSON.stringify({ e: 'depth', d: at, a: deepest, b: now }) }).catch(function () {});
      deepest = now;
    };
    var soon = function () { if (!waiting) waiting = setTimeout(measure, 700); };
    addEventListener('scroll', soon, { passive: true });
    if (document.readyState === 'complete') soon(); else addEventListener('load', soon);
  }
  // whether a person is there: the first touch, key or mouse move of a visit. Programs that open page after page rarely make one
  if (from && typeof addEventListener === 'function') {
    var signs = ['pointerdown', 'pointermove', 'touchstart', 'wheel', 'keydown'];
    var touched = function (e) {
      if (!e.isTrusted) return;
      signs.forEach(function (s) { removeEventListener(s, touched, true); });
      fetch(API + '/hit', { method: 'POST', keepalive: true, body: JSON.stringify({ e: 'touch', d: from }) }).catch(function () {});
    };
    signs.forEach(function (s) { addEventListener(s, touched, { capture: true, passive: true }); });
  }
  // links that leave the site: only the kind of page and the kind of place, never the address
  document.addEventListener('click', function (e) {
    var a = e.target.closest && e.target.closest('a[href]');
    if (!a || !/^https?:$/.test(a.protocol) || a.hostname.replace(/^www\./, '') === home) return;
    var to = /(^|\.)ko-fi\.com$/.test(a.hostname) ? 'coffee' : /(^|\.)instagram\.com$/.test(a.hostname) ? 'instagram' : 'elsewhere';
    fetch(API + '/hit', { method: 'POST', keepalive: true, body: JSON.stringify({ e: 'out', d: at + '>' + to }) }).catch(function () {});
  }, true);
})();

/* Taps feel instant (Max, 28 Dec: pages "feel broken" while the next one loads): a link to another page of ours starts loading
   as soon as a finger touches it, and a thin green bar runs along the top until the new page arrives. Maps say "Loading map..."
   until their tiles come in, instead of sitting grey. */
(function () {
  if (typeof document.createElement !== 'function' || !document.head || typeof addEventListener !== 'function') return;  /* only in a real page */
  var css = document.createElement('style');
  css.textContent = '#wmeGo{position:fixed;top:0;left:0;height:3px;width:0;background:#2e7d52;z-index:9999;pointer-events:none;transition:width 6s cubic-bezier(.1,.8,.2,1)}#wmeGo.on{width:92%}'
    + '.leaflet-container{background-color:#e3eae6!important;background-repeat:no-repeat!important;background-position:center!important;background-image:url("data:image/svg+xml,%3Csvg xmlns=%27http://www.w3.org/2000/svg%27 width=%27160%27 height=%2730%27%3E%3Ctext x=%2780%27 y=%2720%27 text-anchor=%27middle%27 font-family=%27sans-serif%27 font-size=%2715%27 fill=%27%235b6b64%27%3ELoading map%E2%80%A6%3C/text%3E%3C/svg%3E")!important}';
  document.head.appendChild(css);
  var bar = null, warmed = {};
  function ours(e) {
    var a = e.target && e.target.closest ? e.target.closest('a[href]') : null;
    return a && a.origin === location.origin && !a.target && !a.hasAttribute('download') && a.pathname !== location.pathname ? a : null;
  }
  function warm(e) {
    var a = ours(e); if (!a || warmed[a.href]) return; warmed[a.href] = 1;
    var l = document.createElement('link'); l.rel = 'prefetch'; l.href = a.href; document.head.appendChild(l);
  }
  document.addEventListener('touchstart', warm, { passive: true });
  document.addEventListener('mouseover', warm);
  document.addEventListener('click', function (e) {
    var a = ours(e); if (!a || e.button || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
    setTimeout(function () {
      if (e.defaultPrevented) return;  /* the page handled the tap itself */
      if (!bar) { bar = document.createElement('div'); bar.id = 'wmeGo'; document.body.appendChild(bar); }
      bar.className = ''; void bar.offsetWidth; bar.className = 'on';
    }, 0);
  });
  addEventListener('pageshow', function () { if (bar) bar.className = ''; });  /* coming back with the back button */
})();
