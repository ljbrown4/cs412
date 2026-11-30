(() => {
  let modalTrigger = null;
  const root = () => document.getElementById('modal-root');
  const feedback = message => { document.getElementById('aa-feedback').textContent = message; };
  const closeLogout = () => {
    document.getElementById('logout-popover').replaceChildren();
    document.querySelector('[data-logout-trigger]')?.setAttribute('aria-expanded', 'false');
  };
  const closeModal = () => { root().replaceChildren(); modalTrigger?.focus(); modalTrigger = null; };
  document.addEventListener('click', event => {
    if (event.target.closest('[data-close-modal]') || event.target.matches('[data-modal-backdrop]')) closeModal();
    if (event.target.closest('[data-close-logout]')) { closeLogout(); document.querySelector('[data-logout-trigger]')?.focus(); }
    if (!event.target.closest('.aa-logout-anchor')) closeLogout();
    const dateLink = event.target.closest('.aa-date-rail a');
    if (dateLink) {
      dateLink.closest('nav').querySelectorAll('a').forEach(a => a.classList.remove('is-active'));
      dateLink.classList.add('is-active');
    }
  });
  document.body.addEventListener('htmx:beforeRequest', event => {
    if (event.detail.target.id === 'modal-root') { modalTrigger = event.detail.elt; feedback(''); }
  });
  document.body.addEventListener('htmx:afterSwap', event => {
    if (event.detail.target.id === 'modal-root') {
      const modal = root().querySelector('[role="dialog"]');
      (modal?.querySelector('[data-close-modal]') || modal)?.focus();
    }
    if (event.detail.target.id === 'logout-popover') {
      document.querySelector('[data-logout-trigger]')?.setAttribute('aria-expanded', 'true');
      document.querySelector('[data-close-logout]')?.focus();
    }
  });
  for (const name of ['htmx:responseError', 'htmx:sendError']) {
    document.body.addEventListener(name, () => feedback('Could not load the confirmation. Please try again.'));
  }
  document.addEventListener('keydown', event => {
    const modal = root().querySelector('[role="dialog"]');
    const popover = document.querySelector('.aa-popover');
    if (event.key === 'Escape') { if (modal) closeModal(); else if (popover) { closeLogout(); document.querySelector('[data-logout-trigger]')?.focus(); } }
    if (event.key === 'Tab' && modal) {
      const buttons = [...modal.querySelectorAll('button, a[href], input:not([type="hidden"]), select, textarea')];
      const first = buttons[0], last = buttons[buttons.length - 1];
      if (event.shiftKey && document.activeElement === first) { event.preventDefault(); last.focus(); }
      else if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first.focus(); }
    }
  });
  document.querySelectorAll('.aa-date-rail a:first-child').forEach(a => a.classList.add('is-active'));
})();


// Use the previous app page when available; the link stays as a fallback.
(() => {
  document.querySelectorAll('[data-app-back]').forEach(link => {
    link.addEventListener('click', event => {
      if (event.button !== 0 || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
      if (!document.referrer || history.length < 2) return;
      const previous = new URL(document.referrer);
      const appPath = new URL(document.querySelector('.aa-brand').href).pathname.replace(/\/home\/?$/, '/');
      if (previous.origin === location.origin && previous.pathname.startsWith(appPath) && previous.href !== location.href) {
        event.preventDefault();
        history.back();
      }
    });
  });
  const picker = document.getElementById('itinerary-picker');
  document.querySelectorAll('[data-open-itinerary]').forEach(button => {
    button.addEventListener('click', () => picker.showModal());
  });
})();
