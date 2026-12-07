// Personal document checklist: pick a goal, see what is ready, what has problems and what is missing.
(function () {
  var $ = function (id) { return document.getElementById(id); };
  var goal = null;        // key of the open goal
  var uploadFor = null;   // item key the next upload belongs to

  function el(tag, cls, text) {
    var e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text != null) e.textContent = text;
    return e;
  }

  function readyText(p) {
    return tn('%(done)s of %(num)d document ready', '%(done)s of %(num)d documents ready', p.total, { done: p.done });
  }

  function msg(box, text, kind) {
    box.textContent = text || '';
    box.className = 'msg' + (text ? ' show ' + kind : '');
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

  // ------------------------------------------------------------------ goals
  async function loadGoals(openKey) {
    var r = await api('/api/checklist');
    var box = $('goals');
    box.innerHTML = '';
    if (!r.ok || !r.data.goals.length) { box.appendChild(el('div', 'empty', t('No goals available yet.'))); return; }
    if (!r.data.profile_complete) {
      msg($('profile-warn'), t('Fill in your profile (student ID, faculty, phone) — UniFlow uses it to fill your forms and to check the name on your documents.'), 'info');
    }
    r.data.goals.forEach(function (g, i) {
      var b = el('button', 'goal');
      b.type = 'button';
      b.dataset.key = g.key;
      if (i === 0) b.appendChild(el('span', 'rec', t('Recommended for you')));
      b.appendChild(goalIcon(g.key, 26));
      b.appendChild(el('b', null, g.title));
      b.appendChild(el('small', null, readyText(g.progress)));
      var mini = el('span', 'mini');
      var fill = el('i');
      fill.style.width = g.progress.percent + '%';
      mini.appendChild(fill);
      b.appendChild(mini);
      b.addEventListener('click', function () { open(g.key); });
      box.appendChild(b);
    });
    var wanted = openKey || new URLSearchParams(location.search).get('goal') || r.data.current;
    if (wanted && r.data.goals.some(function (g) { return g.key === wanted; })) open(wanted);
  }

  function markGoal(key, progress) {
    Array.prototype.forEach.call(document.querySelectorAll('.goal'), function (b) {
      b.classList.toggle('on', b.dataset.key === key);
      if (b.dataset.key === key && progress) {
        b.querySelector('small').textContent = readyText(progress);
        b.querySelector('.mini i').style.width = progress.percent + '%';
      }
    });
  }


  // Lucide icons (https://lucide.dev, ISC licence) as inline SVG — the app has no React/build step,
  // so lucide-react can't be used; these are the same icon shapes. Keyed by goal key.
  var LUCIDE = {
    'graduation-cap': '<path d="M21.42 10.922a1 1 0 0 0-.019-1.838L12.83 5.18a2 2 0 0 0-1.66 0L2.6 9.08a1 1 0 0 0 0 1.832l8.57 3.908a2 2 0 0 0 1.66 0z"/><path d="M22 10v6"/><path d="M6 12.5V16a6 3 0 0 0 12 0v-3.5"/>',
    'calendar-days': '<path d="M8 2v4"/><path d="M16 2v4"/><rect width="18" height="18" x="3" y="4" rx="2"/><path d="M3 10h18"/><path d="M8 14h.01"/><path d="M12 14h.01"/><path d="M16 14h.01"/><path d="M8 18h.01"/><path d="M12 18h.01"/><path d="M16 18h.01"/>',
    'building-2': '<path d="M6 22V4a2 2 0 0 1 2-2h8a2 2 0 0 1 2 2v18Z"/><path d="M6 12H4a2 2 0 0 0-2 2v6a2 2 0 0 0 2 2h2"/><path d="M18 9h2a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2h-2"/><path d="M10 6h4"/><path d="M10 10h4"/><path d="M10 14h4"/><path d="M10 18h4"/>',
    'arrow-left-right': '<path d="M8 3 4 7l4 4"/><path d="M4 7h16"/><path d="m16 21 4-4-4-4"/><path d="M20 17H4"/>',
    'award': '<path d="m15.477 12.89 1.515 8.526a.5.5 0 0 1-.81.47l-3.58-2.687a1 1 0 0 0-1.197 0l-3.586 2.686a.5.5 0 0 1-.81-.469l1.514-8.526"/><circle cx="12" cy="8" r="6"/>',
    'badge-percent': '<path d="M3.85 8.62a4 4 0 0 1 4.78-4.77 4 4 0 0 1 6.74 0 4 4 0 0 1 4.78 4.78 4 4 0 0 1 0 6.74 4 4 0 0 1-4.77 4.78 4 4 0 0 1-6.75 0 4 4 0 0 1-4.78-4.77 4 4 0 0 1 0-6.76Z"/><path d="m15 9-6 6"/><path d="M9 9h.01"/><path d="M15 15h.01"/>',
    'file-text': '<path d="M15 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V7Z"/><path d="M14 2v4a2 2 0 0 0 2 2h4"/><path d="M10 9H8"/><path d="M16 13H8"/><path d="M16 17H8"/>'
  };
  var GOAL_ICON = {
    admission: 'graduation-cap',      // "Recommended for you" for applicants
    academic_leave: 'calendar-days',
    dormitory: 'building-2',
    transfer: 'arrow-left-right',
    military: 'award',
    discount: 'badge-percent'
  };
  function goalIcon(key, size) {
    var span = el('span', 'ic');
    span.setAttribute('aria-hidden', 'true');
    span.innerHTML = '<svg xmlns="http://www.w3.org/2000/svg" width="' + size + '" height="' + size +
      '" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">' +
      LUCIDE[GOAL_ICON[key] || 'file-text'] + '</svg>';
    return span;
  }

  // -------------------------------------------------------------- checklist
  async function open(key) {
    goal = key;
    history.replaceState(null, '', '/checklist?goal=' + key);
    var r = await api('/api/checklist/' + encodeURIComponent(key));
    if (!r.ok) { msg($('cl-msg'), r.data.error || t('Could not load the checklist.'), 'err'); return; }
    render(r.data);
  }

  function render(d) {
    $('cl').hidden = false;
    markGoal(d.goal.key, d.progress);
    $('cl-form').textContent = d.goal.form_title;
    var title = $('cl-title');
    title.textContent = '';
    title.appendChild(goalIcon(d.goal.key, 24));
    title.appendChild(document.createTextNode(d.goal.title));
    $('cl-desc').textContent = d.goal.description;
    $('cl-percent').textContent = d.progress.percent + '%';
    $('cl-count').textContent = t('%(done)s of %(total)s ready', { done: d.progress.done, total: d.progress.total });
    $('cl-ring').classList.toggle('done', d.ready);
    $('cl-ring').setAttribute('aria-label', readyText(d.progress));
    $('cl-bar').style.width = d.progress.percent + '%';

    var list = $('cl-items');
    list.innerHTML = '';
    d.items.forEach(function (it) { list.appendChild(item(it)); });

    var submit = $('cl-submit');
    submit.href = d.submit_url;
    submit.classList.toggle('off', !d.ready);
    submit.setAttribute('aria-disabled', d.ready ? 'false' : 'true');
    var left = d.progress.total - d.progress.done;
    $('cl-foot-note').textContent = d.ready
      ? t('All documents are in place — they will be attached to the request automatically.')
      : tn('%(num)d document needs your attention.', '%(num)d documents need your attention.', left);
  }

  var ICON = { ok: '✓', problem: '!', missing: '✕' };
  var TAG = { ok: ['ok', t('Ready')], problem: ['warn', t('Check it')], missing: ['bad', t('Missing')] };

  function item(it) {
    var li = el('li', 'cl-item ' + it.status);
    li.appendChild(el('span', 'st', ICON[it.status]));

    var body = el('div');
    var head = el('div');
    head.appendChild(el('b', null, it.label + ' '));
    head.appendChild(el('span', 'tag ' + TAG[it.status][0], TAG[it.status][1]));
    body.appendChild(head);
    if (it.document) {
      var d = it.document;
      body.appendChild(el('div', 'doc', d.filename + (d.doc_type_label ? ' · ' + d.doc_type_label : '') +
        (d.text_source === 'vision' ? ' · ' + t('read by Gemini Vision') : '')));
    } else if (it.hint) {
      body.appendChild(el('p', null, it.hint));
    }
    [['probs', it.problems], ['notes', it.notes]].forEach(function (p) {
      if (!p[1] || !p[1].length) return;
      var ul = el('ul', p[0]);
      p[1].forEach(function (line) { ul.appendChild(el('li', null, line)); });
      body.appendChild(ul);
    });
    li.appendChild(body);

    var acts = el('div', 'acts');
    if (it.template_url && it.status !== 'ok') {
      var tpl = el('a', 'btn sec sm', t('Download template'));
      tpl.href = it.template_url;
      acts.appendChild(tpl);
    }
    var up = el('button', it.status === 'ok' ? 'btn sec sm' : 'btn sm', it.status === 'missing' ? t('Upload') : t('Replace'));
    up.type = 'button';
    up.addEventListener('click', function () { uploadFor = it.key; $('cl-file').click(); });
    acts.appendChild(up);
    if (it.candidates.length > 1 || it.picked) {
      var sel = el('select');
      sel.setAttribute('aria-label', t('Choose the document for %(item)s', { item: it.label }));
      sel.appendChild(new Option(t('Pick automatically'), ''));
      it.candidates.forEach(function (c) { sel.appendChild(new Option(c.filename, c.id)); });
      sel.value = it.picked || '';
      sel.addEventListener('change', function () { pick(it.key, sel.value || null); });
      acts.appendChild(sel);
    }
    li.appendChild(acts);
    return li;
  }

  async function pick(itemKey, docId, keepMsg) {
    var r = await api('/api/checklist/' + goal + '/items/' + itemKey, {
      method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ document_id: docId })
    });
    if (!r.ok) { msg($('cl-msg'), r.data.error || t('Could not save the choice.'), 'err'); return; }
    if (!keepMsg) msg($('cl-msg'), '', '');
    render(r.data);
  }

  // upload straight from the checklist (US2 + classification + Gemini Vision), then pin it to the item
  $('cl-file').addEventListener('change', async function () {
    var file = this.files[0];
    this.value = '';
    if (!file) return;
    var maxMb = window.UF_MAX_FILE_MB || 20;
    if (file.size > maxMb * 1048576) { msg($('cl-msg'), t('“%(name)s” exceeds the maximum size of %(mb)s MB.', { name: file.name, mb: maxMb }), 'err'); return; }
    msg($('cl-msg'), t('Uploading and reading “%(name)s”…', { name: file.name }), 'info');
    var fd = new FormData();
    fd.append('file', file);
    var r = await api('/api/documents', { method: 'POST', body: fd });
    if (!r.ok) { msg($('cl-msg'), r.data.error || t('Upload failed.'), 'err'); return; }
    msg($('cl-msg'), r.data.message || t('Uploaded.'), r.data.status === 'failed' ? 'err' : 'ok');
    await pick(uploadFor, r.data.id, true);
    loadGoals(goal);
  });

  loadGoals();
})();
