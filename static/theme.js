// Apply the saved theme before CSS paints, on every page (including sign-in).
(function () {
  'use strict';
  var key = 'uniflow-theme';
  var root = document.documentElement;
  var system = window.matchMedia ? window.matchMedia('(prefers-color-scheme: dark)') : null;
  var preference = null;
  var button;

  function valid(value) {
    return value === 'light' || value === 'dark';
  }

  try {
    var saved = window.localStorage.getItem(key);
    if (valid(saved)) preference = saved;
  } catch (error) {
    // The switch still works when browser storage is unavailable.
  }

  function apply() {
    var theme = preference || (system && system.matches ? 'dark' : 'light');
    root.setAttribute('data-theme', theme);
    if (button) {
      var label = button.getAttribute(theme === 'dark' ? 'data-light-label' : 'data-dark-label');
      button.setAttribute('aria-label', label);
      button.setAttribute('title', label);
      button.querySelector('.theme-toggle-label').textContent = label;
    }
    var meta = document.querySelector('meta[name="theme-color"]');
    if (meta) meta.setAttribute('content', theme === 'dark' ? '#15121F' : '#F8F7FC');
  }

  apply();

  function init() {
    button = document.getElementById('theme-toggle');
    if (!button) return;
    apply();
    button.hidden = false;
    button.addEventListener('click', function () {
      preference = root.getAttribute('data-theme') === 'dark' ? 'light' : 'dark';
      try { window.localStorage.setItem(key, preference); } catch (error) {}
      apply();
    });
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init, { once: true });
  } else {
    init();
  }

  // Follow the system until the user explicitly selects a theme.
  if (system) {
    var systemChanged = function () { if (!preference) apply(); };
    if (system.addEventListener) system.addEventListener('change', systemChanged);
    else if (system.addListener) system.addListener(systemChanged);
  }

  window.addEventListener('storage', function (event) {
    if (event.key !== key && event.key !== null) return;
    preference = valid(event.newValue) ? event.newValue : null;
    apply();
  });
})();
