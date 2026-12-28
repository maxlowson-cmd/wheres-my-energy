/* Place suggestions as you type a town's name, like other sites' searches: "Melb" lists Melbourne (Derbyshire), Melbourne
   (East Riding of Yorkshire) and so on, each with its county, and a tap searches that one. Any input with data-suggest gets it.
   Only letters typed into a name are sent, to postcodes.io; anything with a digit (a postcode) is never sent. The pick is kept
   on the input as data-label and data-outcode, so the page's own search uses that exact place. */
(function () {
  var RANK = { City: 0, Town: 1, 'Suburban Area': 3, Village: 3, Hamlet: 4, 'Other Settlement': 5 };
  var norm = function (x) { return (x || '').toLowerCase().replace(/[^a-z]/g, ''); };
  var css = document.createElement('style');
  css.textContent = '.sugg{position:absolute;z-index:50;box-shadow:0 8px 24px rgba(0,0,0,.18);list-style:none;margin:0;padding:0;border:1px solid var(--line,#c9d3cf);border-radius:14px;overflow:hidden;background:var(--card,#fff);}'
    + '.sugg[hidden]{display:none}.sugg li{margin:0;padding:0}.sugg li+li{border-top:1px solid var(--line,#e1e7e4)}'
    + 'ul.sugg li>button{all:unset;box-sizing:border-box;display:block;width:100%;padding:.7rem 1rem;cursor:pointer;font:inherit;color:inherit;text-align:left}'
    + 'ul.sugg li>button:hover,ul.sugg li>button:focus-visible,ul.sugg li>button.on{background:rgba(46,125,82,.12)}ul.sugg small{font-weight:400;opacity:.7;margin-left:.4rem}';
  document.head.appendChild(css);

  function setup(input) {
    if (input.dataset.suggestOn) return; input.dataset.suggestOn = '1';
    var form = input.form, list = document.createElement('ul'), timer = 0, turn = 0, items = [], at = -1;
    list.className = 'sugg'; list.hidden = true; list.setAttribute('role', 'listbox'); list.id = input.id + '-sugg';
    input.setAttribute('aria-controls', list.id); input.setAttribute('aria-autocomplete', 'list'); input.setAttribute('autocomplete', 'off');
    /* a drop-down just under the box, over the page, like other location searches */
    input.insertAdjacentElement('afterend', list);
    if (getComputedStyle(input.parentNode).position === 'static') input.parentNode.style.position = 'relative';
    function place() { list.style.top = (input.offsetTop + input.offsetHeight + 4) + 'px'; list.style.left = input.offsetLeft + 'px'; list.style.width = Math.max(input.offsetWidth, input.parentNode.clientWidth - 2 * input.offsetLeft) + 'px'; }
    function hide() { list.hidden = true; at = -1; }
    function pick(p) {
      input.value = p.label; input.dataset.label = p.label; input.dataset.outcode = p.outcode; hide();
      if (form.requestSubmit) form.requestSubmit(); else form.submit();
    }
    function show(found) {
      items = found; at = -1; list.innerHTML = '';
      found.forEach(function (p) {
        var li = document.createElement('li'), b = document.createElement('button'), s = document.createElement('small');
        b.type = 'button'; b.setAttribute('role', 'option'); b.textContent = p.name; s.textContent = p.county; b.appendChild(s);
        b.addEventListener('mousedown', function (e) { e.preventDefault(); });  /* keep focus, so blur doesn't hide the list first */
        b.addEventListener('click', function () { pick(p); });
        li.appendChild(b); list.appendChild(li);
      });
      place(); list.hidden = !found.length;
    }
    input.addEventListener('input', function () {
      clearTimeout(timer); delete input.dataset.label; delete input.dataset.outcode;
      var q = input.value.split(',')[0].trim(), me = ++turn;
      if (/\d/.test(input.value) || norm(q).length < 3) return hide();
      timer = setTimeout(function () {
        fetch('https://api.postcodes.io/places?q=' + encodeURIComponent(q) + '&limit=40').then(function (r) { return r.ok ? r.json() : {}; }).then(function (j) {
          if (me !== turn) return;
          var t = norm(q), seen = {};
          var all = (j.result || []).filter(function (p) { return p.outcode && p.country !== 'Northern Ireland'; }).map(function (p) {
            var name = norm(p.name_2).indexOf(t) === 0 && norm(p.name_1).indexOf(t) !== 0 ? p.name_2 : p.name_1;
            var county = [p.county_unitary, p.district_borough, p.region].filter(function (w) { return w && norm(w).indexOf(norm(name)) < 0; })[0] || '';
            return { name: name, county: county, label: county ? name + ', ' + county : name, outcode: p.outcode.toUpperCase(),
                     score: (norm(name) === t ? 0 : norm(name).indexOf(t) === 0 ? 10 : 20) + (RANK[p.local_type] == null ? 9 : RANK[p.local_type]) };
          }).filter(function (p) { var k = norm(p.label); return seen[k] ? false : (seen[k] = true); });
          all.sort(function (a, b) { return a.score - b.score || a.name.length - b.name.length; });
          show(all.slice(0, 6));
        }).catch(hide);
      }, 250);
    });
    input.addEventListener('keydown', function (e) {
      if (list.hidden) return;
      if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
        e.preventDefault(); at = (at + (e.key === 'ArrowDown' ? 1 : items.length - 1)) % items.length;
        [].forEach.call(list.querySelectorAll('button'), function (b, i) { b.classList.toggle('on', i === at); });
      } else if (e.key === 'Enter' && at >= 0) { e.preventDefault(); pick(items[at]); }
      else if (e.key === 'Escape') hide();
    });
    input.addEventListener('blur', function () { setTimeout(hide, 150); });
    form.addEventListener('submit', hide);
  }
  [].forEach.call(document.querySelectorAll('input[data-suggest]'), setup);
})();
