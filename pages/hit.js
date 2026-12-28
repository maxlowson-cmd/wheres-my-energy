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
  fetch(API + '/hit', { method: 'POST', keepalive: true, body: JSON.stringify({ e: 'view', d: document.currentScript ? document.currentScript.dataset.page : 'home', s: from, at: at, p: prev }) }).catch(function () {});
  // links that leave the site: only the kind of page and the kind of place, never the address
  document.addEventListener('click', function (e) {
    var a = e.target.closest && e.target.closest('a[href]');
    if (!a || !/^https?:$/.test(a.protocol) || a.hostname.replace(/^www\./, '') === home) return;
    var to = /(^|\.)ko-fi\.com$/.test(a.hostname) ? 'coffee' : /(^|\.)instagram\.com$/.test(a.hostname) ? 'instagram' : 'elsewhere';
    fetch(API + '/hit', { method: 'POST', keepalive: true, body: JSON.stringify({ e: 'out', d: at + '>' + to }) }).catch(function () {});
  }, true);
})();
