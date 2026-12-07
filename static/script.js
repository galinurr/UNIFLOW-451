(function () {
  var docs = [];        // brief list from GET /api/documents
  var sel = null;       // selected document id
  var current = null;   // full detail of the selected document
  var searchTimer = null;
  var statusFilter = '';  // '', 'needs', 'reviewed', 'failed'
  var typeFilter = '';    // doc_type_label

  var $ = function (id) { return document.getElementById(id); };

  var STATE_LABELS = { ok: t('Read'), missing: t('Missing'), unclear: t('Unclear'), corrected: t('Corrected') };
  var STATE_TAGS = { ok: 'ok', missing: 'bad', unclear: 'warn', corrected: 'info' };

  function msg(text, c) {
    var m = $('msg');
    m.textContent = text;
    m.className = 'msg show ' + c;
  }

  function fmt(n) {
    return n < 1024 ? t('%(size)s B', { size: n }) : n < 1048576 ? t('%(size)s KB', { size: (n / 1024).toFixed(1) })
      : t('%(size)s MB', { size: (n / 1048576).toFixed(1) });
  }

  function human(name) {
    var s = name.replace(/_/g, ' ');
    return s.charAt(0).toUpperCase() + s.slice(1);
  }

  function date(iso) {
    return iso ? new Date(iso).toLocaleString(window.UF_LOCALE) : '';
  }

  function el(tag, cls, txt) {
    var e = document.createElement(tag);
    if (cls) e.className = cls;
    if (txt != null) e.textContent = txt;
    return e;
  }

  function button(label, cls, onClick) {
    var b = el('button', cls, label);
    b.type = 'button';
    b.onclick = onClick;
    return b;
  }

  async function api(url, options) {
    options = options || {};
    options.headers = Object.assign({ 'Accept': 'application/json' }, options.headers || {});
    var res = await fetch(url, options);
    if (res.status === 401) { window.location.href = '/login'; throw new Error('Not authenticated'); }
    var data = await res.json().catch(function () { return {}; });
    if (res.status === 413 && !data.error) {
      // rejected by the hosting proxy before the app saw it (Vercel: 4.5 MB per request)
      data = { error: t('File exceeds the maximum size of %(mb)s MB.', { mb: window.UF_MAX_FILE_MB || 4 }) };
    }
    return { ok: res.ok, status: res.status, data: data };
  }

  // ---------------------------------------------------------------- list
  async function fetchDocs() {
    var q = $('q').value.trim();
    var r = await api('/api/documents' + (q ? '?q=' + encodeURIComponent(q) : ''));
    docs = r.ok ? r.data : [];
    renderList(q);
  }

  function statusTag(d) {
    if (d.status === 'failed') return ['bad', t('Unreadable')];
    if (d.reviewed) return ['ok', t('Reviewed')];
    return ['warn', t('Needs review')];
  }

  function statusKey(d) {
    if (d.status === 'failed') return 'failed';
    return d.reviewed ? 'reviewed' : 'needs';
  }

  // Category (document type) options come from the user's own documents.
  function fillTypes() {
    var box = $('type-filter');
    var labels = [];
    docs.forEach(function (d) { var l = d.doc_type_label || t('Not recognised'); if (labels.indexOf(l) < 0) labels.push(l); });
    labels.sort();
    if (typeFilter && labels.indexOf(typeFilter) < 0) labels.unshift(typeFilter);
    box.innerHTML = '';
    box.appendChild(new Option(t('All document types'), ''));
    labels.forEach(function (l) { box.appendChild(new Option(l, l)); });
    box.value = typeFilter;
  }

  function renderList(q) {
    fillTypes();
    var shown = docs.filter(function (d) {
      return (!statusFilter || statusKey(d) === statusFilter) &&
             (!typeFilter || (d.doc_type_label || t('Not recognised')) === typeFilter);
    });
    $('cnt').textContent = shown.length === docs.length ? String(docs.length)
      : t('%(shown)s of %(total)s', { shown: shown.length, total: docs.length });
    var table = $('tbl');
    table.innerHTML = '';
    var h = el('div', 'tr h');
    [t('Document'), t('Type'), t('Size'), t('Status')].forEach(function (x) { h.appendChild(el('span', null, x)); });
    table.appendChild(h);

    if (!docs.length) {
      table.appendChild(el('div', 'empty', q ? t('Nothing matches “%(q)s”. Try another word from the file name or text.', { q: q })
        : t('No documents yet. Upload a PDF, DOCX or a photo to get started.')));
    } else if (!shown.length) {
      table.appendChild(el('div', 'empty', t('No documents match these filters.')));
    }

    shown.forEach(function (d) {
      var row = el('button', 'tr' + (d.id === sel ? ' sel' : ''));
      row.type = 'button';
      var name = el('span', 'n', d.filename);
      name.title = d.filename;
      if (d.uploaded_at) name.appendChild(el('small', null, t('Uploaded %(date)s', { date: new Date(d.uploaded_at).toLocaleDateString(window.UF_LOCALE, { day: 'numeric', month: 'short', year: 'numeric' }) })));
      row.appendChild(name);
      row.appendChild(el('span', null, d.doc_type_label || '—'));
      row.appendChild(el('span', null, fmt(d.size)));
      var s = statusTag(d);
      row.appendChild(el('span', 'tag ' + s[0], s[1]));
      row.onclick = function () { select(d.id); };
      table.appendChild(row);
    });
  }

  async function select(id) {
    sel = id;
    renderList($('q').value.trim());
    var r = await api('/api/documents/' + id);
    current = r.ok ? r.data : null;
    renderDetail();
  }

  async function refresh() {
    await fetchDocs();
    if (sel) await select(sel);
  }

  // ---------------------------------------------------------------- upload
  async function handle(file) {
    if (!file) return;
    var ext = (file.name.split('.').pop() || '').toLowerCase();
    if (['pdf', 'docx', 'jpg', 'jpeg', 'png'].indexOf(ext) < 0) { msg(t('Unsupported file format. Please upload a PDF, DOCX, JPG or PNG file.'), 'err'); return; }
    if (file.size === 0) { msg(t('The file is empty.'), 'err'); return; }
    var maxMb = window.UF_MAX_FILE_MB || 20;
    if (file.size > maxMb * 1048576) { msg(t('“%(name)s” exceeds the maximum size of %(mb)s MB.', { name: file.name, mb: maxMb }), 'err'); return; }

    msg(t('Uploading and reading “%(name)s”…', { name: file.name }), 'info');
    var fd = new FormData();
    fd.append('file', file);
    try {
      var r = await api('/api/documents', { method: 'POST', body: fd });
      if (!r.ok) { msg(r.data.error || t('Upload failed.'), 'err'); return; }
      msg(r.data.message, r.data.status === 'failed' ? 'err' : 'ok');
      sel = r.data.id;
      await fetchDocs();
      current = r.data;
      renderDetail();
    } catch (err) {
      if (err.message !== 'Not authenticated') msg(t('Could not reach the server. Try again.'), 'err');
    }
  }

  // ---------------------------------------------------------------- detail
  function renderDetail() {
    var d = $('detail');
    d.innerHTML = '';
    var r = current;
    var layout = $('docs-layout');
    if (!r) { d.className = 'detail'; if (layout) layout.classList.remove('has-detail'); return; }
    d.className = 'detail show';
    if (layout) layout.classList.add('has-detail');

    var close = button('', 'icon-btn detail-close', function () {
      sel = null; current = null;
      renderDetail();
      renderList($('q').value.trim());
    });
    close.setAttribute('aria-label', t('Close document details'));
    close.innerHTML = '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" aria-hidden="true"><path d="m6 6 12 12M18 6 6 18"/></svg>';
    d.appendChild(close);

    d.appendChild(el('h3', null, r.filename));
    var m = el('div', 'meta');
    [r.file_type, fmt(r.size), r.text ? tn('%(num)d word', '%(num)d words', r.text.split(/\s+/).length) : null,
     r.text_source === 'vision' ? t('Read by Gemini Vision') : null, date(r.uploaded_at)]
      .forEach(function (x) { if (x) m.appendChild(el('span', null, x)); });
    d.appendChild(m);
    var top = actions(r);
    top.classList.add('top');
    d.appendChild(top);

    d.appendChild(classificationBlock(r));
    if (r.status === 'failed') {
      d.appendChild(el('div', 'msg show err', r.error || t('The document could not be read.')));
    } else {
      d.appendChild(fieldsBlock(r));
      d.appendChild(summaryBlock(r));
      var det = el('details', 'raw');
      det.appendChild(el('summary', null, t('Extracted text')));
      det.appendChild(el('pre', null, r.text));
      d.appendChild(det);
    }
  }

  function classificationBlock(r) {
    var box = el('section', 'card-sec');
    box.appendChild(el('div', 'eyebrow', t('Document type')));
    var c = r.classification;
    var line = el('div', 'cls');
    if (c) {
      line.appendChild(el('strong', 'cls-type', c.label));
      if (c.type !== 'other') {
        line.appendChild(el('span', 'conf', t('%(percent)s%% confidence', { percent: Math.round(c.confidence * 100) })));
      }
      line.appendChild(el('span', 'method', c.method === 'llm' ? t('AI model') : t('Rule-based')));
    } else {
      line.appendChild(el('span', null, t('Not classified')));
    }
    box.appendChild(line);
    if (c && c.message) box.appendChild(el('p', 'hint', c.message));
    return box;
  }

  function fieldsBlock(r) {
    var box = el('section', 'card-sec');
    box.appendChild(el('div', 'eyebrow', t('Extracted information')));
    if (!r.fields.length) {
      box.appendChild(el('p', 'hint', t('No fields are extracted for this document type.')));
      return box;
    }
    var problems = r.fields.filter(function (f) { return f.state === 'missing' || f.state === 'unclear'; }).length;
    box.appendChild(el('p', 'hint', problems
      ? tn('%(num)d field needs your attention. Missing fields are left empty — we never fill them in for you.',
           '%(num)d fields need your attention. Missing fields are left empty — we never fill them in for you.', problems)
      : t('Check that everything was read correctly.')));

    var grid = el('div', 'fgrid');
    var inputs = {};
    r.fields.forEach(function (f) {
      var row = el('label', 'fld ' + f.state);
      var top = el('span', 'fld-top');
      top.appendChild(el('span', 'fld-name', f.label || human(f.name)));
      top.appendChild(el('span', 'tag ' + STATE_TAGS[f.state], STATE_LABELS[f.state]));
      row.appendChild(top);
      var inp = el('input', 'f');
      inp.value = f.value || '';
      inp.placeholder = f.state === 'missing' ? t('Not found in the document') : '';
      inp.dataset.orig = f.value || '';
      inputs[f.name] = inp;
      row.appendChild(inp);
      grid.appendChild(row);
    });
    box.appendChild(grid);

    var save = button(t('Save corrections'), 'btn sm', async function () {
      var changed = {};
      Object.keys(inputs).forEach(function (k) {
        if (inputs[k].value.trim() !== inputs[k].dataset.orig) changed[k] = inputs[k].value.trim();
      });
      if (!Object.keys(changed).length) { msg(t('No changes to save.'), 'info'); return; }
      var res = await api('/api/documents/' + r.id + '/fields', {
        method: 'PATCH', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ fields: changed })
      });
      if (!res.ok) { msg(res.data.error || t('Could not save.'), 'err'); return; }
      msg(t('Corrections saved.'), 'ok');
      current = res.data;
      renderDetail();
    });
    var bar = el('div', 'acts');
    bar.appendChild(save);
    box.appendChild(bar);
    return box;
  }

  function summaryBlock(r) {
    var box = el('section', 'card-sec');
    box.appendChild(el('div', 'eyebrow', t('Summary')));
    if (r.summary && r.summary.bullets.length) {
      var ul = el('ul', 'sum');
      r.summary.bullets.forEach(function (b) { ul.appendChild(el('li', null, b)); });
      box.appendChild(ul);
      box.appendChild(el('p', 'hint', r.summary.method === 'llm' ? t('Based only on this document’s text (AI model).')
        : t('Based only on this document’s text (key sentences).')));
    } else {
      box.appendChild(el('p', 'hint', t('Get the key requirements, deadlines and required documents in a few bullet points.')));
    }
    // US5: a failed attempt is shown right here; an older summary stays visible
    var err = el('div', 'msg err', '');
    box.appendChild(err);
    var bar = el('div', 'acts');
    var label = r.summary ? t('Summarize again') : t('Summarize');
    bar.appendChild(button(label, 'btn sec sm', async function (e) {
      var b = e.target;
      b.disabled = true;
      b.textContent = t('Summarizing…');
      err.className = 'msg err';
      var res;
      try {
        res = await api('/api/documents/' + r.id + '/summary', { method: 'POST' });
      } catch (ex) {
        if (ex.message === 'Not authenticated') return;
        res = { ok: false, data: { error: t('Summary generation failed. Could not reach the server.') } };
      }
      b.disabled = false;
      b.textContent = label;
      if (!res.ok) {
        err.textContent = res.data.error || t('Summary generation failed.');
        err.className = 'msg show err';
        return;
      }
      current.summary = res.data;
      renderDetail();
    }));
    box.appendChild(bar);
    return box;
  }

  function actions(r) {
    var a = el('div', 'acts');
    var open = el('a', 'btn sec sm', t('Open original'));
    open.href = r.file_url;
    open.target = '_blank';
    open.rel = 'noopener';
    a.appendChild(open);

    if (r.status !== 'failed') {
      if (r.reviewed) {
        a.appendChild(el('span', 'tag ok', t('Reviewed %(date)s', { date: date(r.reviewed_at) })));
      } else {
        a.appendChild(button(t('Mark as reviewed'), 'btn sm', async function () {
          var res = await api('/api/documents/' + r.id + '/review', { method: 'POST' });
          if (!res.ok) { msg(res.data.error || t('Could not update.'), 'err'); return; }
          msg(t('Marked as reviewed.'), 'ok');
          await refresh();
        }));
      }
    }

    a.appendChild(button(t('Delete'), 'btn sec sm danger', async function () {
      if (!window.confirm(t('Delete “%(name)s”? This cannot be undone.', { name: r.filename }))) return;
      var res = await api('/api/documents/' + r.id, { method: 'DELETE' });
      if (!res.ok) { msg(res.data.error || t('Could not delete.'), 'err'); return; }
      msg(t('Deleted “%(name)s”.', { name: r.filename }), 'ok');
      sel = null; current = null;
      renderDetail();
      await fetchDocs();
    }));
    return a;
  }

  // ---------------------------------------------------------------- wiring
  $('pick').onclick = function () { $('file').click(); };
  $('file').onchange = function (e) { handle(e.target.files[0]); e.target.value = ''; };
  Array.prototype.forEach.call(document.querySelectorAll('#status-filter button'), function (b) {
    b.addEventListener('click', function () {
      statusFilter = b.dataset.status;
      Array.prototype.forEach.call(document.querySelectorAll('#status-filter button'), function (x) {
        x.classList.toggle('on', x === b);
        x.setAttribute('aria-pressed', x === b ? 'true' : 'false');
      });
      renderList($('q').value.trim());
    });
  });
  $('type-filter').onchange = function () { typeFilter = this.value; renderList($('q').value.trim()); };
  $('q').oninput = function () {
    clearTimeout(searchTimer);
    searchTimer = setTimeout(fetchDocs, 250);
  };

  var dz = $('drop');
  ['dragenter', 'dragover'].forEach(function (n) {
    dz.addEventListener(n, function (e) { e.preventDefault(); dz.classList.add('over'); });
  });
  ['dragleave', 'drop'].forEach(function (n) {
    dz.addEventListener(n, function (e) { e.preventDefault(); dz.classList.remove('over'); });
  });
  dz.addEventListener('drop', function (e) { handle(e.dataTransfer.files[0]); });

  // The dashboard's "Upload document" links here with #upload
  if (window.location.hash === '#upload') {
    dz.scrollIntoView({ block: 'center' });
    dz.classList.add('flash');
    setTimeout(function () { $('pick').focus({ preventScroll: true }); }, 50);
  }

  fetchDocs().then(function () {
    // US15: the search page links here with ?doc=<id> to open one of the user's documents
    var wanted = new URLSearchParams(window.location.search).get('doc');
    if (wanted) select(wanted);
  });
})();
