(function () {
  var $ = function (id) { return document.getElementById(id); };
  var root = $('req-root');
  var ACCEPT = ['pdf', 'docx', 'jpg', 'jpeg', 'png'];
  var maxMb = 20, maxRequestBytes = 0, maxRequestMb = 0;

  function el(tag, cls, txt) {
    var e = document.createElement(tag);
    if (cls) e.className = cls;
    if (txt != null) e.textContent = txt;
    return e;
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

  function when(iso) {
    if (!iso) return '';
    return new Date(iso).toLocaleString(window.UF_LOCALE, { dateStyle: 'medium', timeStyle: 'short' });
  }

  function statusTag(r) {
    var kind = { submitted: 'info', in_review: 'warn', needs_info: 'warn', approved: 'ok', rejected: 'bad', withdrawn: '' }[r.status] || '';
    var labels = { submitted: t('Waiting for review'), in_review: t('Under review'),
      needs_info: t('Action needed'), approved: t('Approved'), rejected: t('Rejected'), withdrawn: t('Withdrawn') };
    var label = labels[r.status] || r.status_label;
    var tag = el('span', 'tag status-tag ' + kind, label);
    tag.setAttribute('aria-label', t('Request status: %(status)s', { status: label }));
    return tag;
  }

  function statusCard(r) {
    var info = {
      submitted: [t('Waiting for review'), t('Your request has been submitted and is waiting for the responsible office.')],
      in_review: [t('Under review'), t('A staff member is currently processing your request.')],
      needs_info: [t('Action needed'), t('The office needs more information. Read the message in the status history and follow the office instructions.')],
      approved: [t('Request approved'), t('The office approved your request. Check the status history for any additional message.')],
      rejected: [t('Request rejected'), t('The office rejected your request. The reason is in the status history.')],
      withdrawn: [t('Request withdrawn'), t('You took this request back. The office will not process it.')]
    }[r.status] || [r.status_label, t('See the status history for updates.')];
    var card = el('section', 'request-status-card status-' + r.status);
    card.setAttribute('aria-live', 'polite');
    card.appendChild(el('div', 'request-status-heading', info[0]));
    card.appendChild(el('p', null, info[1]));
    var due = dueLine(r);
    if (due) card.appendChild(due);
    return card;
  }

  // Deadlines: when the office answers, or when you must answer the office
  function dueLine(r) {
    var d = r.reply_by || r.due;
    if (!d) return null;
    var left = d.days_left === 0 ? t('today') : tn('%(num)d working day left', '%(num)d working days left', d.days_left);
    var text = d.overdue ? (r.reply_by ? t('The date to answer has passed (%(date)s). Answer as soon as possible.', { date: d.date_text })
                                      : t('The office is late: it had to answer by %(date)s.', { date: d.date_text }))
                         : (r.reply_by ? t('Answer the office by %(date)s', { date: d.date_text })
                                       : t('The office answers by %(date)s', { date: d.date_text })) + ' · ' + left;
    return el('p', 'due-line' + (d.overdue ? ' over' : d.soon ? ' soon' : ''), text);
  }

  // Take an open request back (two clicks: no browser dialog)
  function withdrawBox(d, row) {
    var box = el('div', 'withdraw-box');
    var open = el('button', 'linkbtn danger', t('Withdraw this request'));
    open.type = 'button';
    var form = el('form', 'withdraw-form');
    form.hidden = true;
    form.appendChild(el('p', 'muted', t('The office will stop working on it. This cannot be undone; you can submit a new request later.')));
    var reason = el('textarea', 'f area');
    reason.rows = 2; reason.maxLength = 1000; reason.placeholder = t('Why? (optional, the office will see it)');
    form.appendChild(reason);
    var go = el('button', 'btn sm danger', t('Withdraw request'));
    var cancel = el('button', 'btn sec sm', t('Keep it'));
    cancel.type = 'button';
    var acts = el('div', 'acts'); acts.appendChild(go); acts.appendChild(cancel);
    form.appendChild(acts);
    var note = el('p', 'msg');
    form.appendChild(note);
    open.onclick = function () { form.hidden = false; open.hidden = true; reason.focus(); };
    cancel.onclick = function () { form.hidden = true; open.hidden = false; };
    form.onsubmit = async function (e) {
      e.preventDefault();
      go.disabled = true;
      var r = await api('/api/requests/' + d.id + '/withdraw', {
        method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ reason: reason.value })
      });
      go.disabled = false;
      if (!r.ok) { note.className = 'msg show err'; note.textContent = r.data.error || t('Could not withdraw the request.'); return; }
      if (row) { var cell = row.children[3]; cell.innerHTML = ''; cell.appendChild(statusTag(r.data.request)); }
      showDetail(d.id, row);
    };
    box.appendChild(open);
    box.appendChild(form);
    return box;
  }

  function size(n) { return n > 1048576 ? t('%(size)s MB', { size: (n / 1048576).toFixed(1) }) : t('%(size)s KB', { size: Math.max(1, Math.round(n / 1024)) }); }

  // -------------------------------------------------------------------------
  // My requests
  // -------------------------------------------------------------------------
  async function showDetail(id, row) {
    Array.prototype.forEach.call(document.querySelectorAll('#req-table .tr.sel'), function (x) { x.classList.remove('sel'); });
    if (row) row.classList.add('sel');
    var box = $('req-detail');
    var r = await api('/api/requests/' + id);
    box.innerHTML = '';
    if (!r.ok) { box.appendChild(el('div', 'empty', r.data.error || t('Could not load the request.'))); box.classList.add('show'); return; }
    var d = r.data;
    box.appendChild(el('h3', null, d.number + ' · ' + d.form_title));
    box.appendChild(statusCard(d));
    if (d.can_reply) box.appendChild(replyBox(d, row));
    if (d.can_withdraw) box.appendChild(withdrawBox(d, row));
    var meta = el('div', 'meta');
    meta.appendChild(statusTag(d));
    if (d.department) meta.appendChild(el('span', null, d.department));
    meta.appendChild(el('span', null, t('Submitted %(date)s', { date: when(d.submitted_at) })));
    box.appendChild(meta);
    if (d.routing && d.routing.department) {
      box.appendChild(el('b', null, t('Sent to')));
      box.appendChild(el('p', null, d.routing.department + (d.routing.reason ? ' — ' + d.routing.reason : '')));
    }
    if (d.history && d.history.length) {
      box.appendChild(el('b', null, t('Status history')));
      var tl = el('ul', 'timeline');
      d.history.forEach(function (h) {
        var li = el('li');
        li.appendChild(el('span', null, h.status_label + ' · ' + when(h.at)));
        if (h.note) li.appendChild(el('div', 'muted', h.note));
        tl.appendChild(li);
      });
      box.appendChild(tl);
    }
    if (d.comment) { box.appendChild(el('b', null, t('Your comment'))); box.appendChild(el('p', null, d.comment)); }
    box.appendChild(el('b', null, t('Attached files')));
    var list = el('div', 'att-list');
    d.files.forEach(function (f) {
      var a = el('a', 'att');
      a.href = f.download_url;
      a.setAttribute('download', f.filename);
      a.appendChild(el('span', 'att-label', f.label));
      a.appendChild(el('span', null, f.filename));
      a.appendChild(el('span', 'muted', f.file_type + ' · ' + size(f.size) + (f.from_my_documents ? ' · ' + t('from My documents') : '')));
      list.appendChild(a);
    });
    box.appendChild(list);
    box.classList.add('show');
  }

  // The office returned the request ("needs information"): answer it here.
  function replyBox(d, row) {
    var form = el('form', 'reply-box');
    form.noValidate = true;
    form.appendChild(el('b', null, t('The office asks')));
    form.appendChild(el('p', 'office-ask', d.office_request || t('More information is needed.')));

    var lab = el('label', 'req-lab', t('Your answer'));
    var text = el('textarea', 'f area');
    text.id = 'reply-text'; text.maxLength = 1000; text.rows = 3;
    text.placeholder = t('Explain what you changed or answer the question');
    lab.htmlFor = text.id;
    form.appendChild(lab); form.appendChild(text);

    var fLab = el('label', 'req-lab', t('Corrected form (optional)'));
    var fInput = el('input');
    fInput.type = 'file'; fInput.id = 'reply-form'; fInput.accept = '.pdf,.docx,.jpg,.jpeg,.png';
    fLab.htmlFor = fInput.id;
    form.appendChild(fLab); form.appendChild(fInput);

    var xLab = el('label', 'req-lab', t('Missing documents (optional)'));
    var xInput = el('input');
    xInput.type = 'file'; xInput.id = 'reply-extra'; xInput.multiple = true; xInput.accept = '.pdf,.docx,.jpg,.jpeg,.png';
    xLab.htmlFor = xInput.id;
    form.appendChild(xLab); form.appendChild(xInput);

    var out = el('div', 'msg');
    out.setAttribute('role', 'status');
    var btn = el('button', 'btn', t('Send answer'));
    btn.type = 'submit';
    form.appendChild(el('div', 'acts')).appendChild(btn);
    form.appendChild(out);

    form.onsubmit = async function (e) {
      e.preventDefault();
      var fd = new FormData();
      if (text.value.trim()) fd.append('message', text.value.trim());
      if (fInput.files.length) fd.append('file:form', fInput.files[0]);
      Array.prototype.forEach.call(xInput.files, function (f) { fd.append('file:extra', f); });
      if (!text.value.trim() && !fInput.files.length && !xInput.files.length) {
        out.className = 'msg show err'; out.textContent = t('Write your answer or attach at least one file.'); return;
      }
      btn.disabled = true;
      var r = await api('/api/requests/' + d.id + '/reply', { method: 'POST', body: fd });
      btn.disabled = false;
      if (!r.ok) {
        out.className = 'msg show err';
        out.textContent = r.data.error || t('Could not send the answer.');
        (r.data.issues || []).forEach(function (i) { out.appendChild(el('div', null, '• ' + i.message)); });
        return;
      }
      await initList();
      var sel = document.querySelector('#req-table .tr[data-id="' + d.id + '"]');
      await showDetail(d.id, sel || row);
      var m = el('div', 'msg show ok', r.data.message);
      $('req-detail').insertBefore(m, $('req-detail').children[1] || null);
    };
    return form;
  }

  async function initList() {
    var r = await api('/api/requests');
    var box = $('req-table');
    box.innerHTML = '';
    if (!r.ok) { box.appendChild(el('div', 'empty', t('Could not load your requests.'))); return; }
    if (!r.data.requests.length) {
      var e = el('div', 'empty');
      e.appendChild(document.createTextNode(t('No requests yet.') + ' '));
      var a = el('a', 'linkbtn', t('Submit your first request →'));
      a.href = '/requests/new';
      e.appendChild(a);
      box.appendChild(e);
      return;
    }
    var h = el('div', 'tr req h');
    [t('Request'), t('Form'), t('Office'), t('Status'), t('Submitted'), t('Deadline')].forEach(function (x) { h.appendChild(el('div', null, x)); });
    box.appendChild(h);
    r.data.requests.forEach(function (q) {
      var row = el('button', 'tr req');
      row.type = 'button';
      row.dataset.id = q.id;
      row.appendChild(el('div', 'n', q.number));
      row.appendChild(el('div', null, q.form_title));
      row.appendChild(el('div', 'muted', q.department || '—'));
      var st = el('div'); st.appendChild(statusTag(q)); row.appendChild(st);
      row.appendChild(el('div', 'muted', when(q.submitted_at)));
      var dl = q.reply_by || q.due;
      row.appendChild(el('div', 'due-cell' + (dl && dl.overdue ? ' over' : dl && dl.soon ? ' soon' : ''),
        dl ? (q.reply_by ? t('You: %(date)s', { date: dl.date_text }) : t('Office: %(date)s', { date: dl.date_text })) : '—'));
      row.onclick = function () { showDetail(q.id, row); };
      box.appendChild(row);
    });
    var wanted = new URLSearchParams(window.location.search).get('open');
    if (wanted) {
      var idx = r.data.requests.findIndex(function (q) { return q.id === wanted; });
      if (idx >= 0) showDetail(wanted, box.querySelectorAll('.tr.req:not(.h)')[idx]);
    }
  }

  // -------------------------------------------------------------------------
  // New request
  // -------------------------------------------------------------------------
  var myDocs = [];
  var current = null;   // requirements of the chosen form

  function msg(text, kind) {
    var m = $('rmsg');
    if (!text) { m.className = 'msg'; m.textContent = ''; return; }
    m.textContent = text;
    m.className = 'msg show ' + kind;
  }

  function ext(name) { return (name.split('.').pop() || '').toLowerCase(); }

  function slotBox(slot) {
    var s = el('div', 'slot');
    s.dataset.key = slot.key;
    var head = el('div', 'slot-head');
    head.appendChild(el('b', null, slot.label));
    head.appendChild(el('span', 'tag warn', t('required')));
    s.appendChild(head);

    var row = el('div', 'slot-row');
    var file = el('input');
    file.type = 'file';
    file.accept = '.pdf,.docx,.jpg,.jpeg,.png';
    file.setAttribute('aria-label', t('%(item)s — file', { item: slot.label }));
    row.appendChild(file);
    if (myDocs.length) {
      row.appendChild(el('span', 'muted', t('or')));
      var sel = el('select', 'f');
      sel.setAttribute('aria-label', t('%(item)s — from My documents', { item: slot.label }));
      sel.appendChild(new Option(t('Choose from My documents…'), ''));
      myDocs.forEach(function (d) { sel.appendChild(new Option(d.filename + ' (' + d.file_type + ')', d.id)); });
      sel.onchange = function () { if (sel.value) file.value = ''; s.classList.remove('bad'); };
      file.onchange = function () { if (file.files.length) sel.value = ''; s.classList.remove('bad'); };
      row.appendChild(sel);
    } else {
      file.onchange = function () { s.classList.remove('bad'); };
    }
    s.appendChild(row);
    return s;
  }

  async function chooseForm(code) {
    msg('', '');
    $('done').hidden = true;
    var formEl = $('req-form');
    if (!code) { formEl.hidden = true; $('form-desc').textContent = ''; return; }
    var r = await api('/api/requests/requirements?form=' + encodeURIComponent(code));
    if (!r.ok) { formEl.hidden = true; msg(r.data.error || t('Unknown form.'), 'err'); return; }
    current = r.data;
    maxMb = r.data.max_file_mb;
    maxRequestBytes = r.data.max_request_bytes || 0;
    maxRequestMb = r.data.max_request_mb || 0;
    $('form-desc').textContent = r.data.form.description + (r.data.form.department ? ' → ' + r.data.form.department : '') + ' ' +
      tn('The office answers within %(num)d working day.', 'The office answers within %(num)d working days.', r.data.form.processing_days);
    var w = r.data.form.window;
    if (w && w.closing_soon) msg(t('Closing soon: %(text)s', { text: w.text }), 'warn');
    else if (w) msg(w.text, 'info');
    $('check-box').hidden = true;
    var box = $('slots');
    box.innerHTML = '';
    r.data.slots.forEach(function (s) { box.appendChild(slotBox(s)); });
    // documents chosen in the checklist: ?docs=slot:documentId,slot:documentId
    (new URLSearchParams(window.location.search).get('docs') || '').split(',').forEach(function (pair) {
      var p = pair.split(':');
      var sel = document.querySelector('#slots .slot[data-key="' + p[0] + '"] select');
      if (sel && p[1]) { sel.value = p[1]; if (sel.value !== p[1]) sel.value = ''; }
    });
    $('limits').textContent = t('PDF, DOCX, JPG or PNG · up to %(mb)s MB per file · at most %(files)s files.', { mb: r.data.max_file_mb, files: r.data.max_files }) +
      ' ' + t('Don’t have the form yet?') + ' ';
    if (r.data.form.file_url) {
      var dl = el('a', 'linkbtn', t('Download the template'));
      dl.href = r.data.form.file_url;
      dl.setAttribute('download', r.data.form.file_name || '');
      $('limits').appendChild(dl);
    }
    formEl.hidden = false;
  }

  function validate(allowMissing) {
    var missing = [], bad = [];
    Array.prototype.forEach.call(document.querySelectorAll('#slots .slot'), function (s) {
      var file = s.querySelector('input[type=file]');
      var sel = s.querySelector('select');
      var f = file.files[0];
      if (!f && !(sel && sel.value)) { missing.push(s.querySelector('b').textContent); s.classList.add('bad'); return; }
      if (f && ACCEPT.indexOf(ext(f.name)) < 0) { bad.push(f.name); s.classList.add('bad'); }
      if (f && f.size > maxMb * 1048576) { bad.push(t('%(name)s (over %(mb)s MB)', { name: f.name, mb: maxMb })); s.classList.add('bad'); }
    });
    Array.prototype.forEach.call($('extra').files, function (f) {
      if (ACCEPT.indexOf(ext(f.name)) < 0 || f.size > maxMb * 1048576) bad.push(f.name);
    });
    var total = 0;
    Array.prototype.forEach.call(document.querySelectorAll('#slots .slot input[type=file]'), function (i) { if (i.files[0]) total += i.files[0].size; });
    Array.prototype.forEach.call($('extra').files, function (f) { total += f.size; });
    if (maxRequestBytes && total > maxRequestBytes - 65536) return t('The request is too large: all files together must be under %(mb)s MB.', { mb: maxRequestMb });
    if (missing.length && !allowMissing) return t('Attach all required documents before submitting. Missing: %(items)s.', { items: missing.join(', ') });
    if (bad.length) return t('These files cannot be attached (use PDF, DOCX, JPG or PNG up to %(mb)s MB): %(files)s.', { mb: maxMb, files: bad.join(', ') });
    return null;
  }

  function showCheck(result) {
    var box = $('check-box');
    box.innerHTML = '';
    var issues = result.issues || [];
    box.className = 'check-box ' + (issues.length ? 'bad' : 'ok');
    box.appendChild(el('b', null, issues.length
      ? tn('Correct %(num)d problem before submitting:', 'Correct %(num)d problems before submitting:', issues.length)
      : '✓ ' + t('Everything required is in place.')));
    if (issues.length) {
      var ul = el('ul');
      issues.forEach(function (i) {
        ul.appendChild(el('li', null, i.message));
        var s = document.querySelector('#slots .slot[data-key="' + (i.slot || 'form') + '"]');
        if (s) s.classList.add('bad');
      });
      box.appendChild(ul);
    }
    if (result.warnings && result.warnings.length) {
      var w = el('ul', 'warn-list');
      result.warnings.forEach(function (line) { w.appendChild(el('li', null, '⚠ ' + line)); });
      box.appendChild(w);
    }
    if (result.route && result.route.department) {
      box.appendChild(el('p', 'muted', t('Will be sent to: %(office)s (%(reason)s)', { office: result.route.department, reason: result.route.reason })));
    }
    box.hidden = false;
  }

  async function check() {
    var problem = validate(true);
    if (problem) { msg(problem, 'err'); return; }
    msg(t('Checking…'), 'info');
    var r = await api('/api/requests/check', { method: 'POST', body: buildData() });
    if (!r.ok) { msg(r.data.error || t('The check failed.'), 'err'); return; }
    msg('', '');
    showCheck(r.data);
  }

  function buildData() {
    var fd = new FormData();
    fd.append('form_code', current.form.code);
    fd.append('comment', $('comment').value);
    Array.prototype.forEach.call(document.querySelectorAll('#slots .slot'), function (s) {
      var file = s.querySelector('input[type=file]');
      var sel = s.querySelector('select');
      if (file.files[0]) fd.append('file:' + s.dataset.key, file.files[0]);
      else if (sel && sel.value) fd.append('doc:' + s.dataset.key, sel.value);
    });
    Array.prototype.forEach.call($('extra').files, function (f) { fd.append('file:extra', f); });
    return fd;
  }

  async function submit(e) {
    e.preventDefault();
    var problem = validate();
    if (problem) { msg(problem, 'err'); return; }
    var fd = buildData();
    $('check-box').hidden = true;

    $('submit-btn').disabled = true;
    msg(t('Submitting…'), 'info');
    try {
      var r = await api('/api/requests', { method: 'POST', body: fd });
      if (!r.ok) {
        msg(r.data.error || t('The request could not be submitted.'), 'err');
        if (r.data.issues) showCheck({ issues: r.data.issues, warnings: r.data.warnings });
        (r.data.missing || []).forEach(function (m) {
          var s = document.querySelector('#slots .slot[data-key="' + m.key + '"]');
          if (s) s.classList.add('bad');
        });
        return;
      }
      msg('', '');
      $('req-form').hidden = true;
      var done = $('done');
      done.innerHTML = '';
      done.appendChild(el('div', 'done-ico', '✓'));
      done.appendChild(el('h3', null, t('Request %(number)s submitted', { number: r.data.request.number })));
      done.appendChild(el('p', null, r.data.message));
      var acts = el('div', 'acts');
      var view = el('a', 'btn sm', t('View request'));
      view.href = '/requests?open=' + r.data.request.id;
      var again = el('a', 'btn sec sm', t('Submit another'));
      again.href = '/requests/new';
      acts.appendChild(view); acts.appendChild(again);
      done.appendChild(acts);
      done.hidden = false;
    } catch (err) {
      if (err.message !== 'Not authenticated') msg(t('Could not reach the server. Try again.'), 'err');
    } finally {
      $('submit-btn').disabled = false;
    }
  }

  async function initNew() {
    var forms = await api('/api/forms');
    var docs = await api('/api/documents');
    myDocs = docs.ok ? docs.data.filter(function (d) { return d.status !== 'failed'; }) : [];
    var pick = $('form-pick');
    pick.innerHTML = '';
    pick.appendChild(new Option(t('Choose a form…'), ''));
    (forms.ok ? forms.data.forms : []).filter(function (f) { return f.submit_url; }).forEach(function (f) {
      pick.appendChild(new Option(f.title + ' — ' + f.category_label, f.code));
    });
    pick.onchange = function () {
      history.replaceState(null, '', pick.value ? '/requests/new?form=' + pick.value : '/requests/new');
      chooseForm(pick.value);
    };
    $('req-form').addEventListener('submit', submit);
    $('check-btn').addEventListener('click', check);
    var code = root.dataset.form;
    if (code) {
      pick.value = code;
      if (pick.value !== code) { chooseForm(code); return; }   // the server explains why (unknown, or submitted elsewhere)
      chooseForm(code);
    }
  }

  if (root.dataset.mode === 'new') initNew(); else initList();
})();
