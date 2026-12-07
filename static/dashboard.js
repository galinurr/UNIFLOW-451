// Dashboard: figures from GET /api/profile (documents + requests) and GET /api/notifications.
// Nothing here is hard-coded: every number comes from the user's own records.
(function () {
  var $ = function (id) { return document.getElementById(id); };
  var OPEN = ['submitted', 'in_review', 'needs_info'];
  var REQ_TAG = { submitted: 'info', in_review: 'warn', needs_info: 'warn', approved: 'ok', rejected: 'bad', withdrawn: '' };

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
    return { ok: res.ok, data: data };
  }

  function ago(iso) {
    if (!iso) return '';
    var d = new Date(iso), s = (Date.now() - d.getTime()) / 1000;
    if (s < 60) return t('just now');
    if (s < 3600) return t('%(num)s min ago', { num: Math.floor(s / 60) });
    if (s < 86400) return t('%(num)s h ago', { num: Math.floor(s / 3600) });
    if (s < 86400 * 7) return tn('%(num)d day ago', '%(num)d days ago', Math.floor(s / 86400));
    return d.toLocaleDateString(window.UF_LOCALE, { day: 'numeric', month: 'short' });
  }

  function emptyRow(box, text, linkText, href) {
    var e = el('div', 'empty', text + ' ');
    if (linkText) { var a = el('a', null, linkText); a.href = href; e.appendChild(a); }
    box.appendChild(e);
  }

  function docStatus(d) {
    if (d.status === 'failed') return ['bad', t('Unreadable')];
    if (d.reviewed) return ['ok', t('Reviewed')];
    return ['warn', t('Needs review')];
  }

  function renderDocs(list) {
    var box = $('recent-docs');
    box.innerHTML = '';
    if (!list.length) { emptyRow(box, t('No documents yet.'), t('Upload your first one'), '/app#upload'); return; }
    list.forEach(function (d) {
      var a = el('a', 'row-link');
      a.href = '/app?doc=' + encodeURIComponent(d.id);
      a.appendChild(el('span', 'file-ico', (d.file_type || '').slice(0, 4)));
      var main = el('span', 'row-main');
      main.appendChild(el('b', null, d.filename));
      main.appendChild(el('small', null, d.doc_type_label || t('Type not recognised')));
      a.appendChild(main);
      var st = docStatus(d);
      a.appendChild(el('span', 'tag ' + st[0], st[1]));
      a.appendChild(el('span', 'row-when', ago(d.uploaded_at)));
      box.appendChild(a);
    });
  }

  function renderRequests(req) {
    var box = $('recent-reqs');
    box.innerHTML = '';
    if (!req.total) { emptyRow(box, t('You haven’t sent any requests yet.'), t('Submit a request'), '/requests/new'); return; }
    req.recent.forEach(function (q) {
      var a = el('a', 'row-link');
      a.href = '/requests?open=' + encodeURIComponent(q.id);
      var ico = el('span', 'file-ico req');
      ico.innerHTML = '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M20.5 3.5 10 14M20.5 3.5 14 20.5l-4-6.5-6.5-4z"/></svg>';
      a.appendChild(ico);
      var main = el('span', 'row-main');
      main.appendChild(el('b', null, q.form_title));
      main.appendChild(el('small', null, q.number + (q.department ? ' — ' + q.department : '')));
      a.appendChild(main);
      a.appendChild(el('span', 'tag ' + (REQ_TAG[q.status] || ''), q.status_label));
      a.appendChild(el('span', 'row-when', ago(q.submitted_at)));
      box.appendChild(a);
    });
  }

  function renderGlance(stats, req) {
    var by = req.by_status || {};
    var open = OPEN.reduce(function (s, k) { return s + (by[k] || 0); }, 0);
    $('g-docs').textContent = stats.total;
    $('g-open').textContent = open;
    $('g-approved').textContent = by.approved || 0;
    $('g-rejected').textContent = by.rejected || 0;

    var dn = $('g-docs-note');
    if (stats.needs_review) { dn.textContent = tn('%(num)d needs review', '%(num)d need review', stats.needs_review); dn.hidden = false; }
    else if (stats.failed) { dn.textContent = tn('%(num)d is unreadable', '%(num)d are unreadable', stats.failed); dn.hidden = false; }

    var on = $('g-open-note');
    if (by.needs_info) {
      on.textContent = tn('%(num)d needs your answer', '%(num)d need your answer', by.needs_info);
      var first = (req.recent || []).filter(function (q) { return q.status === 'needs_info'; })[0];
      if (first) on.href = '/requests?open=' + encodeURIComponent(first.id);
      on.hidden = false;
    }
  }

  function renderMeter(user) {
    // [[label (translated), value, field key], ...]; use the live profile (it may have changed in another tab)
    var fields = JSON.parse($('me').dataset.fields || '[]');
    var p = user.profile || {};
    var live = { full_name: user.full_name, student_id: p.student_id, faculty: p.faculty, program: p.program,
                 year_of_study: p.year_of_study, phone: p.phone };
    var missing = fields.filter(function (f) { return !live[f[2]]; }).map(function (f) { return f[0]; });
    var done = fields.length - missing.length;
    $('meter-count').textContent = t('%(done)s of %(total)s', { done: done, total: fields.length });
    $('meter-fill').style.width = Math.round(done / fields.length * 100) + '%';
    $('meter').classList.toggle('done', !missing.length);
    var note = $('meter-note');
    note.innerHTML = '';
    if (missing.length) {
      note.appendChild(document.createTextNode(t('Missing: %(fields)s. Add them so forms come pre-filled.',
        { fields: missing.slice(0, 2).join(', ') + (missing.length > 2 ? ', …' : '') }) + ' '));
      var a = el('a', null, t('Complete profile'));
      a.href = '/profile';
      note.appendChild(a);
    } else {
      note.textContent = t('Complete — your forms are pre-filled with these details.');
    }
  }

  function renderUpdates(list) {
    var box = $('updates');
    box.innerHTML = '';
    if (!list || !list.length) {
      var e = el('li', 'empty', t('No updates yet. Office replies to your requests will appear here.'));
      e.style.display = 'block';
      box.appendChild(e);
      return;
    }
    list.slice(0, 4).forEach(function (n) {
      var li = el('li', (n.read ? '' : 'unread') + (n.action_required ? ' action' : ''));
      li.appendChild(el('i'));
      var body = el('div');
      var a = el('a', null, n.title);
      a.href = n.url || '/notifications';
      body.appendChild(a);
      var when = el('time', null, ago(n.created_at) + (n.action_required ? ' — ' + t('action required') : ''));
      if (n.created_at) when.dateTime = n.created_at;
      body.appendChild(when);
      li.appendChild(body);
      box.appendChild(li);
    });
  }

  $('today').textContent = new Date().toLocaleDateString(window.UF_LOCALE, { weekday: 'long', day: 'numeric', month: 'long' });

  api('/api/profile').then(function (r) {
    if (!r.ok) {
      $('recent-docs').innerHTML = '';
      emptyRow($('recent-docs'), t('Your documents could not be loaded. Refresh the page to try again.'));
      return;
    }
    renderGlance(r.data.stats, r.data.requests);
    renderDocs(r.data.recent_documents);
    renderRequests(r.data.requests);
    renderMeter(r.data.user);
  }).catch(function () {});

  api('/api/notifications').then(function (r) {
    renderUpdates(r.ok ? r.data.notifications : []);
  }).catch(function () {});
})();
