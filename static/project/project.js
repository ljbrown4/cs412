// Shared in-app confirmation for delete, remove and cancel actions.
window.confirmAction = (message, title = 'Confirm action', label = 'Continue') => new Promise(resolve => {
    const trigger = document.activeElement;
    const dialog = document.createElement('dialog');
    dialog.className = 'confirm-dialog';
    dialog.setAttribute('aria-labelledby', 'confirm-action-title');
    const heading = document.createElement('h2');
    heading.id = 'confirm-action-title';
    heading.textContent = title;
    const text = document.createElement('p');
    text.textContent = message;
    const actions = document.createElement('div');
    actions.className = 'aa-actions';
    const cancel = document.createElement('button');
    cancel.type = 'button';
    cancel.className = 'aa-button';
    cancel.textContent = 'Cancel';
    const confirm = document.createElement('button');
    confirm.type = 'button';
    confirm.className = 'aa-button aa-danger';
    confirm.textContent = label;
    actions.append(cancel, confirm);
    dialog.append(heading, text, actions);
    document.body.append(dialog);
    const finish = accepted => {
        dialog.close();
        dialog.remove();
        trigger?.focus();
        resolve(accepted);
    };
    cancel.addEventListener('click', () => finish(false));
    confirm.addEventListener('click', () => finish(true));
    dialog.addEventListener('cancel', event => {
        event.preventDefault();
        finish(false);
    });
    dialog.showModal();
    cancel.focus();
});

(() => {
    const approved = new WeakSet();
    const pending = new WeakSet();
    document.addEventListener('submit', async event => {
        const form = event.target;
        if (!(form instanceof HTMLFormElement)) return;
        if (approved.has(form)) {
            approved.delete(form);
            return;
        }
        const button = event.submitter;
        const message = button?.dataset.confirm || form.dataset.confirm;
        if (!message) return;
        event.preventDefault();
        event.stopImmediatePropagation();
        if (pending.has(form)) return;
        pending.add(form);
        const label = /delete/i.test(message) ? 'Delete' : /remove/i.test(message) ? 'Remove' : /leave/i.test(message) ? 'Leave adventure' : 'Confirm';
        const accepted = await window.confirmAction(message, 'Confirm ' + label.toLowerCase(), label);
        pending.delete(form);
        if (accepted && form.isConnected) {
            approved.add(form);
            form.requestSubmit(button || undefined);
        }
    }, true);
})();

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
        if (dateLink?.hasAttribute('data-date-all')) return;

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
            /^(create|update|delete)(_|$)/.test(part) || ['login', 'logout'].includes(part)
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

    const approvedSaves = new WeakSet();
    const awaitingSaves = new WeakSet();
    const changed = form => invalidForms.has(form) || snapshot(form) !== forms.get(form);
    const dirtyForms = () => Array.from(forms.keys()).filter(form => form.isConnected && !form.hasAttribute('data-ignore-unsaved') && changed(form));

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
        forms.forEach((value, form) => {
            if (!form.isConnected) forms.delete(form);
        });
        updateWarning();
    };

    document.addEventListener('click', async event => {
        const link = event.target.closest('a[href]');
        if (!link || event.defaultPrevented || event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey || link.target === '_blank' || link.hasAttribute('download') || link.matches('[hx-get], [data-local-form], [data-quick-form]')) return;
        const target = new URL(link.href, location.href);
        if (!['http:', 'https:'].includes(target.protocol) || target.pathname === location.pathname && target.search === location.search || submitting || !dirtyForms().length) return;
        event.preventDefault();
        event.stopImmediatePropagation();
        if (await window.confirmAction('Leave this page without saving your changes?', 'Unsaved changes', 'Leave without saving')) {
            submitting = true;
            location.assign(target.href);
        }
    }, true);
    document.addEventListener('budget:saved', () => { submitting = true; });
    document.addEventListener('input', updateWarning);
    document.addEventListener('change', updateWarning);
    document.addEventListener('reset', () => setTimeout(updateWarning, 0));

    document.addEventListener('submit', async event => {
        const form = event.target;
        if (!(form instanceof HTMLFormElement)) return;
        if (form.hasAttribute('data-budget-draft')) return;
        const otherChanges = dirtyForms().filter(item => item !== form);
        if (otherChanges.length && !form.dataset.confirm && !approvedSaves.has(form)) {
            event.preventDefault();
            event.stopImmediatePropagation();
            if (awaitingSaves.has(form)) return;
            awaitingSaves.add(form);
            const button = event.submitter;
            const accepted = await window.confirmAction('Other rows or forms have unsaved changes. Save all changes to keep them, or continue saving only this form?', 'Unsaved changes', 'Save this form only');
            awaitingSaves.delete(form);
            if (accepted && form.isConnected) {
                approvedSaves.add(form);
                form.requestSubmit(button || undefined);
            }
            return;
        }
        approvedSaves.delete(form);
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

    new MutationObserver(registerForms).observe(document.body, {
        childList: true,
        subtree: true
    });
    registerForms();
})();

// Flight data is requested manually and displayed without changing the saved itinerary.
(() => {
    const node = (tag, cls, text) => {
        const el = document.createElement(tag);
        if (cls) el.className = cls;
        if (text !== undefined) el.textContent = text;
        return el;
    };
    const time = (value, zone, full = false) => {
        if (!value) return 'Not available';
        const date = new Date(value);
        if (!Number.isFinite(date.getTime())) return 'Not available';
        const options = {
            hour: 'numeric',
            minute: '2-digit',
            timeZoneName: 'short'
        };
        if (full) {
            options.month = 'short';
            options.day = 'numeric';
        }
        if (zone) options.timeZone = zone;
        try {
            return new Intl.DateTimeFormat(undefined, options).format(date);
        } catch {
            delete options.timeZone;
            return new Intl.DateTimeFormat(undefined, options).format(date);
        }
    };
    document.querySelectorAll('[data-flight-panel]').forEach(panel => {
        panel.querySelector('[data-flight-refresh]').addEventListener('click', async event => {
            const button = event.currentTarget,
                result = panel.querySelector('[data-flight-result]'),
                message = panel.querySelector('[data-flight-message]');
            button.disabled = true;
            message.textContent = 'Checking flight status…';
            message.classList.remove('is-error');
            try {
                const response = await fetch(panel.dataset.url, {
                    headers: {
                        Accept: 'application/json'
                    },
                    signal: AbortSignal.timeout(15000)
                });
                if (!response.ok) throw Error();
                const data = await response.json();
                if (data.error) {
                    message.textContent = data.error;
                    message.classList.add('is-error');
                    return;
                }
                const status = String(data.status || 'unknown').toLowerCase(),
                    statuses = {
                        scheduled: 'Scheduled',
                        active: 'In the air',
                        landed: 'Landed',
                        cancelled: 'Cancelled',
                        incident: 'Contact airline',
                        diverted: 'Diverted',
                        unknown: 'Status unavailable'
                    };
                const top = node('div', 'flight-status-row'),
                    pill = node('span', 'flight-status-pill', statuses[status] || 'Flight update');
                pill.classList.add('flight-status-' + (Object.hasOwn(statuses, status) ? status : 'unknown'));
                top.append(pill, node('span', 'aa-muted', `${data.source} · Checked ${new Date(data.checked).toLocaleString()}`));
                const route = node('div', 'flight-board-route');
                for (const side of ['departure', 'arrival']) {
                    if (side === 'arrival') {
                        const connector = node('span', 'flight-route-connector');
                        connector.innerHTML = '<svg class="aa-icon" aria-hidden="true"><use href="#aa-plane"></use></svg> →';
                        route.append(connector);
                    }
                    const info = data[side] || {},
                        section = node('section', 'flight-board-endpoint'),
                        best = info.actual || info.estimated || info.scheduled,
                        label = info.actual ? 'Actual' : info.estimated ? 'Estimated' : 'Scheduled';
                    section.append(node('h3', '', side === 'departure' ? 'Departure' : 'Arrival'), node('strong', 'flight-airport-code', info.iata || '—'), node('p', 'flight-airport-name', info.airport || 'Airport unavailable'), node('small', 'flight-time-label', label), node('strong', 'flight-main-time', time(best, info.timezone)), node('p', 'aa-muted', info.timezone || 'Times shown in your browser’s timezone'));
                    const details = node('dl', 'flight-time-facts');
                    for (const key of ['scheduled', 'estimated', 'actual']) {
                        const row = node('div', '');
                        row.append(node('dt', '', key[0].toUpperCase() + key.slice(1)), node('dd', '', time(info[key], info.timezone, true)));
                        details.append(row);
                    }
                    section.append(details);
                    const chips = node('div', 'flight-info-chips');
                    for (const [key, label] of [
                            ['terminal', 'Terminal'],
                            ['gate', 'Gate']
                        ]) chips.append(node('span', 'flight-info-chip', label + ' ' + (info[key] ?? 'not available')));
                    if (Number(info.delay) > 0) chips.append(node('span', 'flight-delay-chip', `${info.delay} min delay`));
                    section.append(chips);
                    route.append(section);
                }
                result.replaceChildren(top, route);
                message.textContent = 'Provider updates shown below. Confirm changes with the airline; your saved itinerary is unchanged.';
            } catch {
                message.textContent = 'Could not refresh flight status. Your saved flight remains below; try the tracking link.';
                message.classList.add('is-error');
            } finally {
                button.disabled = false;
            }
        });
    });
})();

// One price; Booked & paid is automatic, deposits remain optional for pay-later items.
(() => {
    document.querySelectorAll('form.item-form').forEach(form => {
        const status = form.querySelector('[name=booking_status]'),
            deposits = form.querySelector('[data-deposit-fields]');
        if (!status || !deposits) return;
        const update = () => {
            deposits.hidden = status.value === 'confirmed';
        };
        status.addEventListener('change', update);
        update();
    });
    document.querySelectorAll('[data-budget-chart]').forEach(root => {
        const colors = ['#816199', '#448a85', '#c37f76', '#ba985c', '#7190b3', '#a69aae'];
        const data = JSON.parse(document.getElementById('budget-chart-data')?.textContent || '[]');
        const rows = data.filter(row => Number(row.total) > 0);
        const total = rows.reduce((sum, row) => sum + Number(row.total), 0);
        let angle = 0;
        const stops = [],
            legend = root.querySelector('[data-chart-legend]');
        rows.forEach((row, index) => {
            const next = angle + Number(row.total) / total * 360,
                color = colors[index % colors.length];
            stops.push(`${color} ${angle}deg ${next}deg`);
            angle = next;
            const li = document.createElement('li'),
                dot = document.createElement('span');
            dot.style.backgroundColor = color;
            dot.className = 'chart-key-dot';
            li.append(dot);
            li.append(document.createTextNode(`${row.label}: $${Number(row.total).toLocaleString('en-US', {minimumFractionDigits: 2, maximumFractionDigits: 2})}`));
            legend.append(li);
        });
        const donut = root.querySelector('.budget-donut');
        donut.style.background = stops.length ? `conic-gradient(${stops.join(',')})` : '#e9e3ef';
        donut.setAttribute('aria-label', rows.length ? rows.map(row => `${row.label}: ${Number(row.total).toLocaleString('en-US', {minimumFractionDigits: 2, maximumFractionDigits: 2})} dollars`).join('; ') : 'No costs entered');
        root.querySelectorAll('[data-chart-mode]').forEach(button => button.addEventListener('click', () => {
            const showDonut = button.dataset.chartMode === 'donut';
            root.querySelector('[data-bars-panel]').hidden = showDonut;
            root.querySelector('[data-donut-panel]').hidden = !showDonut;
            root.querySelectorAll('[data-chart-mode]').forEach(b => {
                b.classList.toggle('is-active', b === button);
                b.setAttribute('aria-pressed', String(b === button));
            });
        }));
    });
})();

// Print only the selected trip sections; the print preview uses the same layout.
(() => {
    const sync = () => document.querySelectorAll('[data-print-toggle]').forEach(input => {
        document.querySelectorAll('[data-print-section]').forEach(section => {
            if (section.dataset.printSection === input.dataset.printToggle) section.hidden = !input.checked;
        });
    });
    document.querySelectorAll('[data-print-toggle]').forEach(input => input.addEventListener('change', sync));
    window.addEventListener('pageshow', sync);
    window.addEventListener('beforeprint', sync);
    sync();
})();

// Preview the automatically paid amount when a paid booking's price changes.
(() => {
    document.querySelectorAll('.budget-edit-table tr').forEach(row => {
        const input = row.querySelector('[data-row-price]'),
            paid = row.querySelector('[data-auto-paid]');
        if (input && paid) input.addEventListener('input', () => {
            const value = Number(input.value);
            if (Number.isFinite(value) && value >= 0) paid.textContent = '$' + value.toLocaleString('en-US', {minimumFractionDigits: 2, maximumFractionDigits: 2});
        });
    });
})();

// Journal gallery: select to browse; double-click or use the explicit link to open a media page.
(() => {
    document.querySelectorAll('[data-journal-viewer]').forEach(root => {
        const gallery = root.querySelector('.journal-gallery'),
            viewer = root.querySelector('.journal-carousel'),
            links = [...gallery.querySelectorAll('.journal-media-preview')];
        let index = 0;
        const show = i => {
            index = (i + links.length) % links.length;
            const link = links[index],
                media = link.querySelector('img,video'),
                stage = root.querySelector('[data-gallery-stage]');
            stage.replaceChildren();
            if (media) {
                const copy = media.cloneNode(true);
                if (copy.tagName === 'VIDEO') {
                    copy.controls = true;
                    copy.removeAttribute('aria-hidden');
                }
                stage.append(copy);
            }
            root.querySelector('[data-gallery-open]').href = link.href;
            root.querySelector('[data-gallery-caption]').textContent = link.closest('figure').querySelector('figcaption')?.textContent || '';
            root.querySelector('[data-gallery-count]').textContent = `${index+1} / ${links.length}`;
            gallery.hidden = true;
            viewer.hidden = false;
        };
        links.forEach((link, i) => {
            let timer;
            link.addEventListener('click', e => {
                if (e.ctrlKey || e.metaKey || e.shiftKey) return;
                e.preventDefault();
                clearTimeout(timer);
                timer = setTimeout(() => {
                    show(i);
                    root.querySelector('[data-gallery-back]').focus();
                }, 240);
            });
            link.addEventListener('dblclick', e => {
                e.preventDefault();
                clearTimeout(timer);
                location.assign(link.href);
            });
        });
        root.querySelector('[data-gallery-stage]').addEventListener('dblclick', () => location.assign(links[index].href));
        root.querySelector('[data-gallery-back]').addEventListener('click', () => {
            viewer.hidden = true;
            gallery.hidden = false;
            links[index]?.focus();
        });
        root.querySelector('[data-gallery-prev]').addEventListener('click', () => show(index - 1));
        root.querySelector('[data-gallery-next]').addEventListener('click', () => show(index + 1));
        viewer.addEventListener('keydown', e => {
            if (e.target.matches('input,textarea,video')) return;
            if (e.key === 'ArrowLeft') show(index - 1);
            if (e.key === 'ArrowRight') show(index + 1);
        });
    });
})();

// Short forms use a dialog; their existing pages remain the non-JavaScript fallback.
(() => {
    const open = (content, title, trigger) => {
        const dialog = document.createElement('dialog');
        dialog.className = 'archive-quick-dialog';
        const close = document.createElement('button');
        close.type = 'button';
        close.className = 'aa-button quick-dialog-close';
        close.textContent = 'Close';
        close.setAttribute('aria-label', 'Close ' + title);
        dialog.setAttribute('aria-label', title);
        dialog.append(close, content);
        document.body.append(dialog);
        const formState = f => JSON.stringify([...new FormData(f)].map(([key, value]) => [key, value instanceof File ? (value.name ? [value.name, value.size, value.lastModified] : null) : value]));
        const forms = [...content.querySelectorAll('form')],
            originals = new Map(forms.map(f => [f, formState(f)]));
        const dismiss = async e => {
            if (forms.some(f => formState(f) !== originals.get(f)) && !await window.confirmAction('Discard your unsaved changes?', 'Unsaved changes', 'Discard')) {
                e?.preventDefault();
                return;
            }
            dialog.close();
        };
        close.addEventListener('click', dismiss);
        dialog.addEventListener('cancel', e => {
            e.preventDefault();
            dismiss(e);
        });
        dialog.addEventListener('close', () => {
            dialog.remove();
            trigger.focus();
        });
        content.querySelectorAll('.af-actions a,.af-back').forEach(a => a.addEventListener('click', e => {
            e.preventDefault();
            dismiss(e);
        }));
        dialog.showModal();
        let previewURL;
        content.querySelector('input[type=file]')?.addEventListener('change', event => {
            const preview = content.querySelector('[data-image-preview]'),
                file = event.target.files[0];
            if (previewURL) URL.revokeObjectURL(previewURL);
            if (!preview) return;
            preview.replaceChildren();
            if (!file) return;
            previewURL = URL.createObjectURL(file);
            const media = document.createElement(file.type.startsWith('video/') ? 'video' : 'img');
            media.src = previewURL;
            media.alt = 'Selected media preview';
            if (media.tagName === 'VIDEO') media.controls = true;
            media.style.maxWidth = '100%';
            media.style.maxHeight = '200px';
            preview.append(media);
        });
        dialog.addEventListener('close', () => {
            if (previewURL) URL.revokeObjectURL(previewURL);
        });
    };
    document.querySelectorAll('[data-quick-form]').forEach(link => link.addEventListener('click', async e => {
        if (e.ctrlKey || e.metaKey || e.shiftKey) return;
        e.preventDefault();
        try {
            const response = await fetch(link.href);
            if (!response.ok) throw Error();
            const doc = new DOMParser().parseFromString(await response.text(), 'text/html'),
                main = doc.querySelector('main');
            if (!main) throw Error();
            main.querySelectorAll('script').forEach(n => n.remove());
            open(main, link.dataset.quickTitle || 'Add packing item', link);
        } catch {
            location.assign(link.href);
        }
    }));
    document.querySelectorAll('form.plan-add,form[data-modal-form]').forEach(form => {
        const trigger = document.createElement('button');
        trigger.type = 'button';
        trigger.className = 'aa-button';
        trigger.textContent = form.dataset.modalForm || '+ Add task';
        form.before(trigger);
        form.hidden = true;
        form.setAttribute('data-ignore-unsaved', '');
        trigger.addEventListener('click', () => {
            const content = document.createElement('section'),
                heading = document.createElement('h2');
            heading.textContent = trigger.textContent;
            const copy = form.cloneNode(true);
            copy.hidden = false;
            copy.removeAttribute('data-ignore-unsaved');
            copy.querySelectorAll('[id]').forEach(n => {
                const old = n.id;
                n.id = 'quick-' + old;
                copy.querySelectorAll('label').forEach(l => {
                    if (l.htmlFor === old) l.htmlFor = n.id;
                });
            });
            content.append(heading, copy);
            open(content, heading.textContent, trigger);
        });
    });
    document.querySelectorAll('[data-local-form]').forEach(link => {
        const source = document.getElementById(link.dataset.localForm);
        if (source) {
            source.classList.add('has-modal-trigger');
            source.open = false;
            source.querySelectorAll('form').forEach(form => form.setAttribute('data-ignore-unsaved', ''));
        }
        link.addEventListener('click', e => {
            const original = document.getElementById(link.dataset.localForm);
            if (!original) return;
            e.preventDefault();
            const content = document.createElement('section'),
                heading = document.createElement('h2');
            heading.textContent = link.dataset.quickTitle || original.querySelector('summary')?.textContent || 'Add extra expense';
            content.append(heading, ...[...original.children].filter(n => n.tagName !== 'SUMMARY').map(n => n.cloneNode(true)));
            content.querySelectorAll('form').forEach(form => form.removeAttribute('data-ignore-unsaved'));
            content.querySelectorAll('[id]').forEach(n => {
                const old = n.id;
                n.id = 'modal-' + old;
                content.querySelectorAll('label').forEach(l => {
                    if (l.htmlFor === old) l.htmlFor = n.id;
                });
            });
            open(content, heading.textContent, link);
        });
        if (source?.querySelector('.errorlist')) link.click();
    });
})();

// Marking a booking paid submits only its own row, including its current price.
(() => {
    document.querySelectorAll('.budget-edit-table button[name=booked_paid]').forEach(button => {
        button.addEventListener('click', () => {
            const form = button.form,
                price = document.querySelector(`[form="${form.id}"][data-row-price]`),
                paid = document.querySelector(`[form="${form.id}"][name=amount_paid]`);
            if (price && paid) paid.value = price.value;
        });
    });
})();

// Profile sharing.
(() => {
    const section = document.querySelector('[data-share-url]');
    if (!section) return;

    const url = section.dataset.shareUrl;
    const input = document.getElementById('profile-share-link');
    const status = section.querySelector('[data-share-status]');

    section.querySelector('[data-copy-profile]').addEventListener('click', async () => {
        try {
            if (!navigator.clipboard) throw new Error('Clipboard unavailable');

            await navigator.clipboard.writeText(url);
            status.textContent = 'Link copied.';
        } catch {
            input.focus();
            input.select();
            status.textContent = 'Link selected. Press Ctrl+C or Cmd+C to copy it.';
        }
    });

    const share = section.querySelector('[data-share-profile]');

    if (navigator.share) {
        share.hidden = false;

        share.addEventListener('click', async () => {
            try {
                await navigator.share({
                    title: 'Adventure Archive',
                    text: 'Connect with me on Adventure Archive',
                    url
                });
            } catch (error) {
                if (error.name !== 'AbortError') {
                    status.textContent = 'Use Copy link, Email link, or Text link instead.';
                }
            }
        });
    }
})();

// Keep currency inputs machine-readable and consistently show cents.
(() => {
    const names = new Set(['price', 'budget', 'amount', 'amount_paid', 'actual_cost', 'planned_cost']);
    const format = input => {
        if (input instanceof HTMLInputElement && input.type === 'number' && names.has(input.name) && input.value !== '' && Number.isFinite(Number(input.value))) input.value = Number(input.value).toFixed(2);
    };
    document.querySelectorAll('input[type=number]').forEach(format);
    document.addEventListener('focusout', event => format(event.target));
})();

// Stage several expenses and save costs/category limits in one request.
(() => {
    const root = document.querySelector('.budget-workspace');
    if (!root) return;
    const bulk = root.querySelector('#budget-save-all');
    if (!bulk) return;
    const save = root.querySelector('[data-budget-save-all]');
    const status = root.querySelector('[data-budget-save-status]');
    let counter = 0;
    root.querySelector('[data-budget-add-row]').addEventListener('click', () => {
        const template = document.createElement('template');
        template.innerHTML = root.querySelector('#budget-draft-row').innerHTML.replaceAll('__row__', String(++counter));
        const row = template.content.firstElementChild;
        root.querySelector('[data-budget-rows]').append(row);
        root.querySelector('[data-budget-rows] tr:not([data-budget-row])')?.remove();
        row.querySelector('[name=title]').focus();
    });
    root.addEventListener('click', async event => {
        const button = event.target.closest('[data-budget-remove-row]');
        if (!button) return;
        if (await window.confirmAction('Remove this unsaved expense row?', 'Remove expense row', 'Remove row')) button.closest('tr').remove();
    });
    root.addEventListener('submit', event => {
        if (!event.target.matches('[data-budget-draft]')) return;
        event.preventDefault();
        save.click();
    });
    save.addEventListener('click', async () => {
        if (save.disabled) return;
        const rows = [], targets = [];
        for (const row of root.querySelectorAll('tr[data-budget-row]')) {
            const form = document.getElementById(row.dataset.budgetRow);
            if (!form.reportValidity()) return;
            rows.push(Object.fromEntries(new FormData(form)));
        }
        for (const form of root.querySelectorAll('form[id^=target-]')) {
            const values = Object.fromEntries(new FormData(form));
            if (values.amount === '') continue;
            if (!form.reportValidity()) return;
            targets.push({category:values.category, amount:values.amount});
        }
        const data = new FormData(bulk);
        data.set('rows', JSON.stringify(rows));
        data.set('targets', JSON.stringify(targets));
        save.disabled = true;
        status.textContent = 'Saving changes…';
        try {
            const response = await fetch(bulk.getAttribute('action'), {method:'POST', body:data, headers:{'X-Requested-With':'XMLHttpRequest'}});
            const result = await response.json();
            if (!response.ok) {
                status.textContent = (result.errors || ['Changes could not be saved.']).join(' ');
                status.setAttribute('role', 'alert');
                return;
            }
            document.dispatchEvent(new Event('budget:saved'));
            location.assign(result.url);
        } catch {
            status.textContent = 'The save could not be confirmed. Keep this page open and check your connection before retrying.';
            status.setAttribute('role', 'alert');
        } finally { save.disabled = false; }
    });
})();

// Compact site navigation and page actions on phones.
(() => {
    const toggle = document.querySelector('[data-mobile-menu]');
    const menu = document.getElementById('aa-header-menu');
    const media = matchMedia('(max-width: 900px)');
    const closeMenu = () => {
        menu?.classList.remove('is-open');
        toggle?.setAttribute('aria-expanded', 'false');
        if (toggle) toggle.querySelector('span').textContent = 'Menu';
    };
    toggle?.addEventListener('click', () => {
        const open = !menu.classList.contains('is-open');
        menu.classList.toggle('is-open', open);
        toggle.setAttribute('aria-expanded', String(open));
        toggle.querySelector('span').textContent = open ? 'Close' : 'Menu';
    });
    const actions = [];
    document.querySelectorAll('.aa-page-heading > .aa-actions, .item-page-heading > .aa-actions, .aa-detail-heading > .aa-actions, .journal-header > .journal-actions, .account-profile-heading > .aa-actions').forEach(group => {
        const details = document.createElement('details');
        details.className = 'page-action-menu';
        const summary = document.createElement('summary');
        summary.innerHTML = 'Actions <svg class="aa-arrow-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" aria-hidden="true"><path d="m6 9 6 6 6-6"/></svg>';
        group.classList.add('aa-actions');
        group.replaceWith(details);
        details.append(summary, group);
        details.open = !media.matches;
        actions.push(details);
    });
    const reset = () => { closeMenu(); actions.forEach(details => { details.open = !media.matches; }); };
    media.addEventListener('change', reset);
    document.addEventListener('click', event => {
        if (!media.matches) return;
        if (!event.target.closest('.aa-header')) closeMenu();
        actions.forEach(details => { if (!details.contains(event.target)) details.open = false; });
    });
    document.addEventListener('keydown', event => {
        if (event.key !== 'Escape' || !media.matches) return;
        closeMenu();
        actions.forEach(details => { details.open = false; });
    });
})();

// Apply chart widths without mixing Django syntax into inline CSS.
document.querySelectorAll('[data-bar-width]').forEach(bar => {
    const width = Number(bar.dataset.barWidth);
    bar.style.width = `${Number.isFinite(width) ? Math.max(0, Math.min(100, width)) : 0}%`;
});
document.querySelector('[data-save-limits]')?.addEventListener('click', () => {
    document.querySelector('[data-budget-save-all]')?.click();
});
