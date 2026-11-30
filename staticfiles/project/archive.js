(() => {
    let modalTrigger = null;

    const root = () => document.getElementById('modal-root');

    const feedback = message => {
        document.getElementById('aa-feedback').textContent = message;
    };

    const closeLogout = () => {
        document.getElementById('logout-popover')?.replaceChildren();
        document.querySelector('[data-logout-trigger]')?.setAttribute('aria-expanded', 'false');
    };

    const closeModal = () => {
        root().replaceChildren();
        modalTrigger?.focus();
        modalTrigger = null;
    };

    document.addEventListener('click', event => {
        if (
            event.target.closest('[data-close-modal]') ||
            event.target.matches('[data-modal-backdrop]')
        ) closeModal();

        if (event.target.closest('[data-close-logout]')) {
            closeLogout();
            document.querySelector('[data-logout-trigger]')?.focus();
        }

        if (!event.target.closest('.aa-logout-anchor')) closeLogout();

        const dateLink = event.target.closest('.aa-date-rail a');

        if (dateLink) {
            dateLink.closest('nav').querySelectorAll('a').forEach(a => {
                a.classList.remove('is-active');
            });

            dateLink.classList.add('is-active');
        }
    });

    document.body.addEventListener('htmx:beforeRequest', event => {
        if (event.detail.target.id === 'modal-root') {
            modalTrigger = event.detail.elt;
            feedback('');
        }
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
        document.body.addEventListener(name, () => {
            feedback('Could not load the confirmation. Please try again.');
        });
    }

    document.addEventListener('keydown', event => {
        const modal = root().querySelector('[role="dialog"]');
        const popover = document.querySelector('.aa-popover');

        if (event.key === 'Escape') {
            if (modal) {
                closeModal();
            } else if (popover) {
                closeLogout();
                document.querySelector('[data-logout-trigger]')?.focus();
            }
        }

        if (event.key === 'Tab' && modal) {
            const buttons = [
                ...modal.querySelectorAll(
                    'button, a[href], input:not([type="hidden"]), select, textarea'
                )
            ];

            const first = buttons[0];
            const last = buttons[buttons.length - 1];

            if (event.shiftKey && document.activeElement === first) {
                event.preventDefault();
                last.focus();
            } else if (!event.shiftKey && document.activeElement === last) {
                event.preventDefault();
                first.focus();
            }
        }
    });

    document.querySelectorAll('.aa-date-rail a:first-child').forEach(a => {
        a.classList.add('is-active');
    });

    // Back arrow: skip create, edit, delete, and login/logout pages.
    document.querySelectorAll('[data-app-back]').forEach(link => {
        if (!document.referrer) return;

        const previous = new URL(document.referrer);
        const brand = document.querySelector('.aa-brand');
        if (!brand) return;

        const appPath = new URL(brand.href).pathname.replace(/\/home\/?$/, '/');

        const wasForm = previous.pathname.split('/').some(part =>
            /^(create|update|delete)(_|$)/.test(part) ||
            ['login', 'logout'].includes(part)
        );

        if (
            previous.origin !== location.origin ||
            !previous.pathname.startsWith(appPath) ||
            previous.href === location.href ||
            wasForm
        ) return;

        // Otherwise, open the previous app page.
        // The existing back_url remains the fallback.
        link.href = previous.href;
    });

    // Open the itinerary item picker.
    const picker = document.getElementById('itinerary-picker');

    document.querySelectorAll('[data-open-itinerary]').forEach(button => {
        button.addEventListener('click', () => picker?.showModal());
    });
})();
// Warn before leaving a page with unsaved form changes.
(() => {
    const forms = new Map();
    const invalidForms = new WeakSet();
    let submitting = false;
    let listening = false;

    const fields = form => Array.from(form.elements).filter(field => {
        if (!field.name || field.disabled) return false;
        if (field instanceof HTMLTextAreaElement || field instanceof HTMLSelectElement) return true;
        return field instanceof HTMLInputElement && !['hidden', 'submit', 'button', 'reset', 'image'].includes(field.type);
    });

    const snapshot = form => JSON.stringify(fields(form).map(field => {
        if (field.type === 'file') return [field.name, Array.from(field.files).map(file => [file.name, file.size, file.lastModified])];
        if (['checkbox', 'radio'].includes(field.type)) return [field.name, field.value, field.checked];
        if (field instanceof HTMLSelectElement) return [field.name, Array.from(field.selectedOptions, option => option.value)];
        return [field.name, field.value];
    }));

    const changed = form => invalidForms.has(form) || snapshot(form) !== forms.get(form);
    const dirtyForms = () => Array.from(forms.keys()).filter(form => form.isConnected && changed(form));

    const beforeLeave = event => {
        if (submitting || !dirtyForms().length) return;
        event.preventDefault();
        event.returnValue = true;
    };

    const updateWarning = () => {
        const needed = dirtyForms().length > 0;
        if (needed === listening) return;
        window[needed ? 'addEventListener' : 'removeEventListener']('beforeunload', beforeLeave);
        listening = needed;
    };

    const registerForms = () => {
        document.querySelectorAll('form').forEach(form => {
            if (forms.has(form) || form.hasAttribute('data-ignore-unsaved')) return;
            if (form.method.toLowerCase() !== 'post' || !fields(form).length) return;
            forms.set(form, snapshot(form));
            if (form.querySelector('.errorlist, [aria-invalid="true"]')) invalidForms.add(form);
        });
        forms.forEach((value, form) => { if (!form.isConnected) forms.delete(form); });
        updateWarning();
    };

    document.addEventListener('input', updateWarning);
    document.addEventListener('change', updateWarning);
    document.addEventListener('reset', () => setTimeout(updateWarning, 0));

    document.addEventListener('submit', event => {
        const form = event.target;
        if (!(form instanceof HTMLFormElement)) return;
        const otherChanges = dirtyForms().filter(item => item !== form);
        if (otherChanges.length && !window.confirm('You have unsaved changes in another form on this page. Continue without saving them?')) {
            event.preventDefault();
            event.stopImmediatePropagation();
            return;
        }
        // Saving this form should not show a leave-page warning.
        submitting = true;
        queueMicrotask(() => {
            // HTMX or another handler may prevent normal page navigation.
            if (event.defaultPrevented) submitting = false;
            else if (forms.has(form)) {
                forms.set(form, snapshot(form));
                invalidForms.delete(form);
            }
            updateWarning();
        });
    }, true);

    document.body.addEventListener('htmx:afterRequest', event => {
        submitting = false;
        const form = event.detail.elt?.closest('form');
        if (form && forms.has(form) && event.detail.successful) {
            forms.set(form, snapshot(form));
            invalidForms.delete(form);
        }
        updateWarning();
    });

    window.addEventListener('pageshow', () => {
        submitting = false;
        registerForms();
    });

    new MutationObserver(registerForms).observe(document.body, {childList: true, subtree: true});
    registerForms();
})();
