// Forms catalogue on the search page (US6): all forms grouped by category.
// The text search itself is the smart search above (search.js, US15).
(function () {
  var $ = function (id) { return document.getElementById(id); };
  var all = [], cats = [], category = null;

  function el(tag, cls, txt) {
    var e = document.createElement(tag);
    if (cls) e.className = cls;
    if (txt != null) e.textContent = txt;
    return e;
  }

  async function api(url) {
    var res = await fetch(url, { headers: { 'Accept': 'application/json' } });
    if (res.status === 401) { window.location.href = '/login'; throw new Error('Not authenticated'); }
    var data = await res.json().catch(function () { return {}; });
    return { ok: res.ok, status: res.status, data: data };
  }

  function link(cls, text, href) {
    var a = el('a', cls, text);
    a.href = href;
    return a;
  }

  function card(f) {
    var c = el('div', 'form-card');
    c.appendChild(el('h4', null, f.title));
    c.appendChild(el('p', null, f.description));
    var m = el('div', 'meta');
    m.appendChild(el('span', null, f.category_label));
    if (f.department) m.appendChild(el('span', null, f.department));
    c.appendChild(m);
    if (f.how_to_submit) c.appendChild(el('p', 'form-note', f.how_to_submit));
    if (f.deadline) c.appendChild(el('p', 'form-note', t('When: %(deadline)s', { deadline: f.deadline })));
    if (f.window) c.appendChild(el('p', 'form-note window ' + f.window.state + (f.window.closing_soon ? ' soon' : ''), f.window.text));
    if (f.processing_days && f.submit_url) c.appendChild(el('p', 'form-note muted', tn('Answer within %(num)d working day.', 'Answer within %(num)d working days.', f.processing_days)));
    var a = el('div', 'acts');
    if (f.file_url) {
      var d = link('btn sm', t('Download template'), f.file_url);
      d.setAttribute('download', f.file_name || '');
      a.appendChild(d);
    }
    if (f.submit_url) a.appendChild(link('btn sec sm', t('Submit online'), f.submit_url));
    if (f.url) {
      var l = link('btn sec sm', t('Open link ↗'), f.url);
      l.target = '_blank'; l.rel = 'noopener';
      a.appendChild(l);
    }
    c.appendChild(a);
    return c;
  }

  function render() {
    var box = $('cats');
    box.innerHTML = '';
    var allBtn = el('button', 'chip' + (category ? '' : ' on'), t('All (%(count)s)', { count: all.length }));
    allBtn.type = 'button';
    allBtn.onclick = function () { category = null; render(); };
    box.appendChild(allBtn);
    cats.forEach(function (c) {
      var b = el('button', 'chip' + (category === c.code ? ' on' : ''), c.label + ' (' + c.count + ')');
      b.type = 'button';
      b.onclick = function () { category = c.code; render(); };
      box.appendChild(b);
    });
    var list = $('results');
    list.innerHTML = '';
    var forms = all.filter(function (f) { return !category || f.category === category; });
    if (!forms.length) { list.appendChild(el('div', 'empty', t('The forms catalogue is empty. Run `flask seed`.'))); return; }
    forms.forEach(function (f) { list.appendChild(card(f)); });
  }

  (async function init() {
    var r = await api('/api/forms');
    if (!r.ok) { $('results').innerHTML = ''; $('results').appendChild(el('div', 'empty', t('Could not load the forms.'))); return; }
    all = r.data.forms;
    cats = r.data.categories;
    render();
  })();
})();
