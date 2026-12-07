// Login, registration and email confirmation. The server validates everything
// again — these checks only give faster feedback.
var EMAIL_RE = /^[A-Za-z0-9._%+\-]+@[A-Za-z0-9\-]+(\.[A-Za-z0-9\-]+)*\.[A-Za-z]{2,}$/;

function makeMsg(el) {
  return function (text, kind) {
    el.textContent = text;
    el.className = 'msg show ' + kind;
  };
}

async function postJSON(url, payload) {
  var res = await fetch(url, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', 'Accept': 'application/json' },
    body: JSON.stringify(payload)
  });
  var data = await res.json().catch(function () { return {}; });
  return { ok: res.ok, status: res.status, data: data };
}

function goVerify(email) {
  window.location.href = '/verify?email=' + encodeURIComponent(email);
}

function initAuthForm(formId, endpoint, opts) {
  opts = opts || {};
  var form = document.getElementById(formId);
  var showMsg = makeMsg(document.getElementById('msg'));

  function val(id) {
    var el = document.getElementById(id);
    return el ? el.value : '';
  }

  function currentRole() {
    var r = form.querySelector('input[name="role"]:checked');
    return r ? r.value : '';
  }

  form.addEventListener('submit', async function (e) {
    e.preventDefault();
    var payload = { email: val('email').trim(), password: val('password') };

    if (opts.register) {
      payload.full_name = val('full_name').trim();
      payload.role = currentRole();

      var empty = [];
      if (!payload.full_name) empty.push(t('full name'));
      if (!payload.email) empty.push(t('email'));
      if (!payload.password) empty.push(t('password'));
      if (!payload.role) empty.push(t('role'));
      if (empty.length) { showMsg(t('Required fields cannot be empty: %(fields)s.', { fields: empty.join(', ') }), 'err'); return; }
      if (!EMAIL_RE.test(payload.email)) { showMsg(t('Please enter a valid email address.'), 'err'); return; }
      if (payload.password.length < 8) { showMsg(t('Password must be at least %(num)s characters long.', { num: 8 }), 'err'); return; }
      if (payload.password !== val('confirm')) { showMsg(t('Passwords do not match.'), 'err'); return; }
    }

    var submitBtn = form.querySelector('button[type="submit"]');
    submitBtn.disabled = true;
    try {
      var r = await postJSON(endpoint, payload);
      if (r.ok && opts.register) { goVerify(r.data.email || payload.email); return; }
      if (r.ok) { window.location.href = '/dashboard'; return; }   // staff are sent on to their inbox
      if (r.data.verification_required) { goVerify(r.data.email || payload.email); return; }
      showMsg(r.data.error || t('Something went wrong. Try again.'), 'err');
      submitBtn.disabled = false;
    } catch (err) {
      showMsg(t('Could not reach the server. Check your connection and try again.'), 'err');
      submitBtn.disabled = false;
    }
  });
}

function initVerifyForm() {
  var form = document.getElementById('verify-form');
  var showMsg = makeMsg(document.getElementById('msg'));
  var codeInput = document.getElementById('code');
  var emailInput = document.getElementById('email');
  var resendBtn = document.getElementById('resend-btn');
  var timer = null;

  function countdown(seconds) {
    clearInterval(timer);
    var left = seconds;
    resendBtn.disabled = true;
    var tick = function () {
      if (left <= 0) {
        clearInterval(timer);
        resendBtn.disabled = false;
        resendBtn.textContent = t('Send a new code');
        return;
      }
      resendBtn.textContent = t('Send a new code (%(seconds)s s)', { seconds: left });
      left -= 1;
    };
    tick();
    timer = setInterval(tick, 1000);
  }

  codeInput.addEventListener('input', function () {
    codeInput.value = codeInput.value.replace(/\D/g, '').slice(0, 6);
    if (codeInput.value.length === 6) form.requestSubmit();
  });

  form.addEventListener('submit', async function (e) {
    e.preventDefault();
    var email = emailInput.value.trim();
    var code = codeInput.value.trim();
    if (!email) { showMsg(t('Enter your email.'), 'err'); return; }
    if (!/^\d{6}$/.test(code)) { showMsg(t('Enter the 6-digit code from the email.'), 'err'); return; }

    var btn = form.querySelector('button[type="submit"]');
    btn.disabled = true;
    try {
      var r = await postJSON('/api/verify-email', { email: email, code: code });
      if (r.ok) {
        showMsg(r.data.message || t('Email confirmed.'), 'ok');
        window.location.href = r.data.next || '/welcome';
        return;
      }
      if (r.status === 409) { window.location.href = '/login'; return; }
      showMsg(r.data.error || t('Could not confirm the code.'), 'err');
      codeInput.value = '';
      codeInput.focus();
    } catch (err) {
      showMsg(t('Could not reach the server. Try again.'), 'err');
    }
    btn.disabled = false;
  });

  resendBtn.addEventListener('click', async function () {
    var email = emailInput.value.trim();
    if (!email) { showMsg(t('Enter your email first.'), 'err'); return; }
    resendBtn.disabled = true;
    try {
      var r = await postJSON('/api/resend-code', { email: email });
      if (r.ok) showMsg(t('A new code has been sent. Check your inbox.'), 'info');
      else showMsg(r.data.error || t('Could not send a new code.'), 'err');
      countdown(r.data.retry_after || 0);
    } catch (err) {
      showMsg(t('Could not reach the server. Try again.'), 'err');
      resendBtn.disabled = false;
    }
  });

  // The cooldown is calculated by the server; it is zero if sending failed
  // or if no code has been issued for this email.
  var initialWait = parseInt(form.dataset.resend, 10) || 0;
  if (initialWait > 0) countdown(initialWait);
  codeInput.focus();
}
