// Password visibility and image previews for the account and trip forms.
(() => {
    document.querySelectorAll('[data-password-toggle]').forEach((button) => {
        const input = document.getElementById(button.getAttribute('aria-controls'));
        if (!input) return;
        button.addEventListener('click', () => {
            const show = input.type === 'password';
            input.type = show ? 'text' : 'password';
            button.textContent = show ? 'Hide' : 'Show';
            button.setAttribute('aria-pressed', String(show));
        });
    });
    document.querySelectorAll('[data-upload]').forEach((upload) => {
        const input = upload.querySelector('input[type="file"]');
        const preview = upload.querySelector('[data-image-preview]');
        const clear = upload.querySelector('input[type="checkbox"]');
        if (!input || !preview) return;
        const initial = preview.cloneNode(true);
        let previewUrl;
        const reset = () => {
            if (previewUrl) URL.revokeObjectURL(previewUrl);
            previewUrl = undefined;
            preview.replaceChildren(...Array.from(initial.childNodes, (node) => node.cloneNode(true)));
        };
        input.addEventListener('change', () => {
            reset();
            const file = input.files[0];
            if (!file) return;
            if (clear) clear.checked = false;
            if (!file.type.startsWith('image/')) return;
            const image = document.createElement('img');
            image.alt = 'Selected image preview';
            previewUrl = URL.createObjectURL(file);
            image.src = previewUrl;
            preview.replaceChildren(image);
        });
        if (clear) clear.addEventListener('change', () => {
            reset();
            if (clear.checked) {
                input.value = '';
                const label = document.createElement('span');
                label.textContent = 'Image will be removed when saved';
                preview.replaceChildren(label);
            }
        });
        window.addEventListener('pagehide', () => {
            if (previewUrl) URL.revokeObjectURL(previewUrl);
        });
    });
})();

// Match transportation labels and examples to the selected travel type.
(() => {
    const type = document.getElementById('id_travel_type');
    const labels = {
        flight: {
            provider: ['Airline', 'e.g. JetBlue'],
            service_number: ['Flight number', 'e.g. B6123'],
            location: ['Departure airport', 'e.g. Boston Logan (BOS)'],
            final_location: ['Arrival airport', 'e.g. Amsterdam Schiphol (AMS)'],
            seat: ['Seat', 'e.g. 12A'],
            travel_class: ['Cabin', 'e.g. Economy']
        },
        train: {
            provider: ['Train company', 'e.g. Eurostar'],
            service_number: ['Train number', 'e.g. 9310'],
            location: ['Departure station', 'e.g. Amsterdam Centraal'],
            final_location: ['Arrival station', 'e.g. Bruxelles-Midi'],
            seat: ['Carriage / seat', 'e.g. Car 4 · Seat 32'],
            travel_class: ['Class', 'e.g. Standard']
        },
        bus: {
            provider: ['Bus company', 'e.g. FlixBus'],
            service_number: ['Route / trip number', 'e.g. Route 66 / Trip 123'],
            location: ['Departure stop', 'e.g. South Station Bus Terminal'],
            final_location: ['Arrival stop', 'e.g. Port Authority Bus Terminal'],
            seat: ['Seat', 'e.g. 8B'],
            travel_class: ['Class', 'e.g. Standard']
        },
        ferry: {
            provider: ['Ferry company', 'e.g. Blue Star Ferries'],
            service_number: ['Sailing number', 'e.g. Sailing 102'],
            location: ['Departure port', 'e.g. Piraeus'],
            final_location: ['Arrival port', 'e.g. Heraklion'],
            seat: ['Seat / cabin', 'e.g. Cabin 204'],
            travel_class: ['Class', 'e.g. Deck / private cabin']
        },
        car: {
            provider: ['Company / provider', 'e.g. Hertz, or own car'],
            location: ['Pickup / starting point', 'e.g. Rental office'],
            final_location: ['Drop-off / destination', 'e.g. Hotel parking']
        },
        taxi: {
            provider: ['Taxi company', 'e.g. Local taxi service'],
            location: ['Pickup location', 'e.g. Hotel entrance'],
            final_location: ['Drop-off location', 'e.g. Airport']
        },
        uber: {
            provider: ['Rideshare service', 'e.g. Uber'],
            location: ['Pickup location', 'e.g. Hotel entrance'],
            final_location: ['Drop-off location', 'e.g. Airport']
        },
    };
    const defaults = {
        provider: ['Company', 'e.g. Transportation provider'],
        service_number: ['Trip number', 'e.g. Route or reservation service number'],
        location: ['Departure location', 'e.g. Station, airport, or meeting point'],
        final_location: ['Arrival location', 'e.g. Station, hotel, or address'],
        departure_address: ['Departure address', 'Street address, city'],
        arrival_address: ['Arrival address', 'Street address, city'],
        seat: ['Seat / carriage', 'e.g. Car 4 · Seat 32'],
        travel_class: ['Class', 'e.g. Standard']
    };
    const updateTravel = () => {
        document.querySelectorAll('[data-travel-types]').forEach((section) => {
            section.hidden = !section.dataset.travelTypes.split(' ').includes(type.value);
        });
        const fields = {
            ...defaults,
            ...(labels[type.value] || {})
        };
        Object.entries(fields).forEach(([name, [label, example]]) => {
            const node = document.querySelector('[data-transport-label="' + name + '"]');
            const input = document.getElementById('id_' + name);
            if (node) node.textContent = label;
            if (input) input.placeholder = example;
        });
    };
    if (type) {
        updateTravel();
        type.addEventListener('change', updateTravel);
    }
    const late = document.getElementById('id_late_checkout');
    const section = document.querySelector('[data-late-checkout]');
    if (late && section) {
        const updateLate = () => {
            section.hidden = !late.checked;
        };
        updateLate();
        late.addEventListener('change', updateLate);
    }
})();

// Stored edit times are UTC instants; display them in the viewer's timezone.
(() => {
    const formatTimes = () => document.querySelectorAll('time[data-local-time]').forEach((element) => {
        const date = new Date(element.dateTime);
        if (Number.isNaN(date.getTime())) return;
        const formatter = new Intl.DateTimeFormat(undefined, {
            month: 'short',
            day: 'numeric',
            year: 'numeric',
            hour: 'numeric',
            minute: '2-digit',
            timeZoneName: 'short'
        });
        element.textContent = formatter.format(date);
        element.title = 'Shown in ' + Intl.DateTimeFormat().resolvedOptions().timeZone;
    });
    formatTimes();
    document.addEventListener('htmx:afterSwap', formatTimes);
})();
