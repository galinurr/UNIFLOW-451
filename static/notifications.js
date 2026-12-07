(function () {
  var list = document.getElementById('notif-list');

  function el(tag, cls, txt) {
    var e = document.createElement(tag);
    if (cls) e.className = cls;
    if (txt != null) e.textContent = txt;
    return e;
  }

  async function api(url, method) {
    var res = await fetch(url, { method: method || 'GET', headers: { 'Accept': 'application/json' } });
    if (res.status === 401) { window.location.href = '/login'; throw new Error('Not authenticated'); }
    return res.json().catch(function () { return {}; });
  }

  function when(iso) {
    return iso ? new Date(iso).toLocaleString(window.UF_LOCALE, { dateStyle: 'medium', timeStyle: 'short' }) : '';
  }

  async function markRead(n, card) {
    if (n.read) return;
    await api('/api/notifications/' + n.id + '/read', 'POST');
    n.read = true;
    card.classList.remove('unread');
    if (window.uniflowRefreshBadge) window.uniflowRefreshBadge();
  }

  async function load() {
    var data = await api('/api/notifications');
    list.innerHTML = '';
    if (!data.notifications || !data.notifications.length) {
      list.appendChild(el('div', 'empty', t('No notifications yet. You will see updates about your requests here.')));
      return;
    }
    data.notifications.forEach(function (n) {
      var card = el('div', 'notif' + (n.read ? '' : ' unread') + (n.action_required ? ' action' : ''));
      var head = el('div', 'notif-head');
      head.appendChild(el('b', null, n.title));
      if (n.action_required) head.appendChild(el('span', 'tag warn', t('Action required')));
      card.appendChild(head);
      n.body.split('\n').forEach(function (line) { card.appendChild(el('p', null, line)); });
      var foot = el('div', 'notif-foot');
      foot.appendChild(el('span', 'muted', when(n.created_at)));
      if (n.request_id) {
        var a = el('a', 'linkbtn', t('Open request →'));
        a.href = n.url || ('/requests?open=' + n.request_id);
        a.onclick = function () { markRead(n, card); };
        foot.appendChild(a);
      }
      if (!n.read) {
        var b = el('button', 'linkbtn', t('Mark as read'));
        b.type = 'button';
        b.onclick = function () { markRead(n, card); b.remove(); };
        foot.appendChild(b);
      }
      card.appendChild(foot);
      list.appendChild(card);
    });
  }

  document.getElementById('read-all').onclick = async function () {
    await api('/api/notifications/read-all', 'POST');
    if (window.uniflowRefreshBadge) window.uniflowRefreshBadge();
    load();
  };
  load();
})();
