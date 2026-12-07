// Profile settings: view / edit personal and academic details (PATCH /api/profile),
// change password (POST /api/profile/password), completion indicator.
(function () {
  var $ = function (id) { return document.getElementById(id); };
  var FIELDS = ['full_name', 'phone', 'student_id', 'faculty', 'program', 'year_of_study'];
  var saved = {};   // last saved values, restored by Cancel

  function show(el, text, kind) {
    el.textContent = text;
    el.className = 'msg show ' + kind;
  }
  function hide(el) { el.textContent = ''; el.className = 'msg'; }

  async function api(url, options) {
    options = options || {};
    options.headers = Object.assign({ 'Accept': 'application/json' }, options.headers || {});
    var res = await fetch(url, options);
    if (res.status === 401) { window.location.href = '/login'; throw new Error('Not authenticated'); }  // not shown
    var data = await res.json().catch(function () { return {}; });
    return { ok: res.ok, status: res.status, data: data };
  }

  function json(method, body) {
    return { method: method, headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) };
  }

  // ------------------------------------------------------------ completion
  function meter() {
    // [[label (translated), value, field id], ...]: look the field up by its id, show the label
    var fields = JSON.parse($('me').dataset.fields || '[]');
    var missing = fields.filter(function (f) { return !$(f[2]).value.trim(); }).map(function (f) { return f[0]; });
    var done = fields.length - missing.length;
    $('meter-count').textContent = Math.round(done / fields.length * 100) + '%';
    $('meter-fill').style.width = Math.round(done / fields.length * 100) + '%';
    $('meter').classList.toggle('done', !missing.length);
    var list = $('missing-list');
    list.innerHTML = '';
    missing.forEach(function (m) {
      var li = document.createElement('li');
      li.textContent = t('%(field)s is missing', { field: m });
      list.appendChild(li);
    });
  }

  // ------------------------------------------------------------ edit mode
  var form = $('name-form');
  function remember() { FIELDS.forEach(function (f) { saved[f] = $(f).value; }); }
  function setEditing(on) {
    form.classList.toggle('editing', on);
    FIELDS.forEach(function (f) {
      var input = $(f);
      input.disabled = !on;
      // read-only view: an empty field says "Not set" instead of showing its example placeholder
      if (input.dataset.ph === undefined) input.dataset.ph = input.placeholder || '';
      input.placeholder = on ? input.dataset.ph : t('Not set');
      if (input.tagName === 'SELECT' && input.options[0]) input.options[0].text = on ? (input.dataset.choose || t('Choose')) : t('Not set');
    });
    $('edit-foot').hidden = !on;
    $('edit-btn').hidden = on;
    if (on) { hide($('name-msg')); $('full_name').focus(); }
  }

  $('edit-btn').addEventListener('click', function () { remember(); setEditing(true); });
  $('cancel-btn').addEventListener('click', function () {
    FIELDS.forEach(function (f) { $(f).value = saved[f]; });
    setEditing(false);
    meter();
  });
  form.addEventListener('input', meter);

  form.addEventListener('submit', async function (e) {
    e.preventDefault();
    if (!form.classList.contains('editing')) return;
    var body = { full_name: $('full_name').value.trim() };
    ['student_id', 'faculty', 'program', 'year_of_study', 'phone'].forEach(function (f) {
      body[f] = $(f).value.trim() || null;
    });
    $('save-btn').disabled = true;
    var r;
    try { r = await api('/api/profile', json('PATCH', body)); }
    finally { $('save-btn').disabled = false; }
    if (!r.ok) { show($('name-msg'), r.data.error || t('Could not save your details. Try again.'), 'err'); return; }
    var u = r.data.user;
    setEditing(false);
    show($('profile-state'), u.profile_complete ? t('Changes saved. Your profile is complete — your forms are pre-filled.')
      : t('Changes saved. Complete your profile so forms come pre-filled.'), u.profile_complete ? 'ok' : 'warn');
    $('p-name').textContent = u.full_name;
    var initial = u.full_name.charAt(0).toUpperCase();
    $('p-avatar').textContent = initial;
    document.querySelectorAll('.topbar .who-name').forEach(function (n) { n.textContent = u.full_name; });
    document.querySelectorAll('.topbar .avatar').forEach(function (n) { n.textContent = initial; });
    meter();
  });

  // ------------------------------------------------------------ password
  $('pw-form').addEventListener('submit', async function (e) {
    e.preventDefault();
    var cur = $('current_password').value, nw = $('new_password').value;
    if (!cur) { show($('pw-msg'), t('Enter your current password.'), 'err'); return; }
    if (nw.length < 8) { show($('pw-msg'), t('Password must be at least %(num)s characters long.', { num: 8 }), 'err'); return; }
    if (nw !== $('new_password2').value) { show($('pw-msg'), t('New passwords do not match.'), 'err'); return; }
    var r = await api('/api/profile/password', json('POST', { current_password: cur, new_password: nw }));
    if (!r.ok) { show($('pw-msg'), r.data.error || t('Could not change the password.'), 'err'); return; }
    show($('pw-msg'), t('Password changed.'), 'ok');
    e.target.reset();
  });

  // ------------------------------------------------------------ data
  setEditing(false);

  api('/api/profile').then(function (r) {
    if (!r.ok) return;
    $('s-total').textContent = r.data.stats.total;
    $('s-req').textContent = r.data.requests ? r.data.requests.total : 0;
  });

  meter();
})();
