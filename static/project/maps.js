// Saved map pins, day filters, and optional location selection.
(() => {
    const markerSymbol = p => {
        if (p.kind === 'activity') return String(p.display_number ?? p.activity_number);
        const icons = {
            flight: 'plane',
            train: 'train',
            bus: 'bus',
            car: 'car',
            taxi: 'car',
            uber: 'car',
            ferry: 'ferry'
        };
        const id = p.kind === 'lodging' ? 'bed' : icons[p.travel_type] || 'route';
        return `<svg class="aa-icon" aria-hidden="true"><use href="#aa-${id}"></use></svg>`;
    };
    const colors = {
        transportation: '#65518a',
        lodging: '#327c76',
        activity: '#bd6651',
        city: '#65518a'
    };
    const readData = (id) => {
        try {
            return JSON.parse(document.getElementById(id)?.textContent || '{}');
        } catch {
            return {};
        }
    };
    let googleLoader;
    const loadGoogle = key => {
        if (window.google?.maps?.importLibrary) return Promise.resolve();
        if (googleLoader) return googleLoader;
        googleLoader = new Promise((resolve, reject) => {
            const script = document.createElement('script');
            const timer = setTimeout(() => reject(new Error('Google Maps timed out')), 15000);
            window.archiveGoogleReady = () => { clearTimeout(timer); resolve(); };
            script.async = true;
            script.src = 'https://maps.googleapis.com/maps/api/js?' + new URLSearchParams({key, loading: 'async', callback: 'archiveGoogleReady', v: 'weekly'});
            script.onerror = () => { clearTimeout(timer); reject(new Error('Google Maps could not load')); };
            document.head.append(script);
        });
        return googleLoader;
    };
    const create = async (canvas) => {
        const config = readData('archive-map-config');
        if (config.google_key) {
            try {
                await loadGoogle(config.google_key);
                const [{Map: GoogleMap, InfoWindow}, {AdvancedMarkerElement, PinElement}] = await Promise.all([
                    google.maps.importLibrary('maps'), google.maps.importLibrary('marker')
                ]);
                const map = new GoogleMap(canvas, {center: {lat: 20, lng: 0}, zoom: 2,
                    mapId: config.google_map_id || 'DEMO_MAP_ID', mapTypeControl: false,
                    streetViewControl: false, gestureHandling: 'cooperative'});
                return {google: true, map, InfoWindow, AdvancedMarkerElement, PinElement, markers: [], _archiveMarkers: new Map(),
                    panTo: position => map.panTo(position)};
            } catch {
                const message = document.createElement('p');
                message.className = 'map-tile-error';
                message.textContent = 'Google Maps could not load. Showing the fallback map.';
                canvas.before(message);
            }
        }
        if (!window.L) {
            canvas.textContent = 'The map could not load. Your list is still available.';
            return null;
        }
        const map = L.map(canvas, {
            scrollWheelZoom: false
        }).setView([22, 0], 2);
        const tileUrl = config.carto_key ? 'https://basemaps.cartocdn.com/rastertiles/voyager/{z}/{x}/{y}.png?key=' + encodeURIComponent(config.carto_key) : 'https://tile.openstreetmap.org/{z}/{x}/{y}.png';
        const attribution = '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors' + (config.carto_key ? ' &copy; <a href="https://carto.com/attributions">CARTO</a>' : '');
        const tiles = L.tileLayer(tileUrl, {
            maxZoom: 19,
            referrerPolicy: 'strict-origin-when-cross-origin',
            attribution
        }).addTo(map);
        tiles.on('tileerror', () => {
            if (!map.hasLayer(tiles)) return;
            map.removeLayer(tiles);
            const message = document.createElement('p');
            message.className = 'map-tile-error';
            message.setAttribute('role', 'status');
            message.textContent = 'The map background could not load. Your locations and itinerary list are still available. Check your network or browser privacy settings.';
            canvas.before(message);
        });
        return map;
    };
    const plotGoogle = (state, points, options) => {
        state.markers.forEach(marker => { marker.map = null; });
        state.markers = [];
        state._archiveMarkers.clear();
        state.info?.close();
        state.info = new state.InfoWindow();
        const bounds = new google.maps.LatLngBounds();
        const groups = new Map();
        points.forEach(point => {
            const key = point.lat.toFixed(5) + ',' + point.lng.toFixed(5);
            if (!groups.has(key)) groups.set(key, []);
            groups.get(key).push(point);
        });
        for (const group of groups.values()) group.forEach((point, index) => {
            const color = colors[point.kind] || colors.city;
            const position = {lat: point.lat, lng: point.lng};
            // Spread identical saved coordinates slightly so every pin remains selectable.
            if (group.length > 1) {
                const angle = 2 * Math.PI * index / group.length;
                position.lat += Math.sin(angle) * 0.00015;
                position.lng += Math.cos(angle) * 0.00015;
            }
            const pin = new state.PinElement({background: color, borderColor: '#ffffff', glyphColor: '#ffffff',
                glyphText: point.kind === 'activity' ? String(point.display_number) : '', scale: 1.1});
            const marker = new state.AdvancedMarkerElement({map: state.map, position, title: point.title, gmpClickable: true});
            marker.append(pin);
            if (point.kind !== 'activity' && point.kind !== 'city') {
                const glyph = document.createElement('span');
                glyph.className = 'google-pin-glyph';
                glyph.innerHTML = markerSymbol(point);
                marker.style.position = 'relative';
                marker.append(glyph);
            }
            const popup = document.createElement('div'), link = document.createElement('a');
            link.href = point.url;
            link.textContent = point.title;
            popup.append(link);
            if (point.match) {
                const address = document.createElement('p');
                address.textContent = point.match;
                popup.append(address);
            }
            const open = () => { state.info.setContent(popup); state.info.open({map: state.map, anchor: marker}); };
            marker.addListener('click', open);
            state.markers.push(marker);
            state._archiveMarkers.set(point.number, {getLatLng: () => position, openPopup: open});
            bounds.extend(position);
        });
        if (options.world || !points.length) { state.map.setCenter({lat: 20, lng: 0}); state.map.setZoom(2); }
        else if (points.length === 1) { state.map.setCenter(bounds.getCenter()); state.map.setZoom(14); }
        else {
            state.map.fitBounds(bounds, 45);
            google.maps.event.addListenerOnce(state.map, 'idle', () => {
                if (state.map.getZoom() > 14) state.map.setZoom(14);
            });
        }
    };
    const plot = (map, points, layer, status, options = {}) => {
        if (map.google) {
            plotGoogle(map, points, options);
            status.textContent = options.numbered ? points.length + ' locations mapped. Activities are numbered; stays and transportation use icons.' : points.length + ' visited locations. Select a country to zoom in.';
            return;
        }
        layer.clearLayers();
        if (map._archiveReposition) map.off('zoomend', map._archiveReposition);
        if (options.world) map.setView([20, 0], 2);
        else if (points.length) map.fitBounds(points.map(p => [p.lat, p.lng]), {
            padding: [45, 45],
            maxZoom: 14
        });
        else map.setView([20, 0], 2);
        map.invalidateSize();
        const groups = new Map(),
            positions = [];
        map._archiveMarkers = new Map();
        points.forEach(point => {
            const key = point.lat.toFixed(5) + ',' + point.lng.toFixed(5);
            if (!groups.has(key)) groups.set(key, []);
            groups.get(key).push(point);
        });
        for (const group of groups.values()) group.forEach((point, index) => {
            const color = colors[point.kind] || colors.city;
            const popup = document.createElement('div'),
                link = document.createElement('a');
            link.textContent = point.title;
            link.href = point.url;
            popup.append(link);
            if (point.match) {
                const note = document.createElement('p');
                note.textContent = 'Address match: ' + point.match;
                popup.append(note);
            }
            let marker;
            if (options.numbered) {
                const symbol = markerSymbol(point);
                const icon = L.divIcon({
                    className: 'itinerary-number-marker itinerary-pin',
                    html: `<span style="background:${color}"><b>${symbol}</b></span>`,
                    iconSize: [32, 42],
                    iconAnchor: [16, 40]
                });
                marker = L.marker([point.lat, point.lng], {
                    icon,
                    title: point.number + '. ' + point.title
                }).bindPopup(popup).addTo(layer);
            } else marker = L.circleMarker([point.lat, point.lng], {
                radius: 7,
                weight: 2,
                color: '#fff',
                fillColor: color,
                fillOpacity: 1,
                opacity: 1
            }).bindPopup(popup).addTo(layer);
            map._archiveMarkers.set(point.number, marker);
            let line = null;
            if (group.length > 1 && options.numbered) line = L.polyline([
                [point.lat, point.lng],
                [point.lat, point.lng]
            ], {
                color,
                weight: 1,
                dashArray: '3,3'
            }).addTo(layer);
            positions.push({
                point,
                marker,
                line,
                index,
                count: group.length
            });
        });
        const reposition = () => positions.forEach(({
            point,
            marker,
            line,
            index,
            count
        }) => {
            if (!options.numbered || count < 2) return;
            const anchor = map.latLngToLayerPoint([point.lat, point.lng]),
                angle = 2 * Math.PI * index / count;
            const target = map.layerPointToLatLng([anchor.x + Math.cos(angle) * 24, anchor.y + Math.sin(angle) * 24]);
            marker.setLatLng(target);
            line?.setLatLngs([
                [point.lat, point.lng], target
            ]);
        });
        reposition();
        map._archiveReposition = reposition;
        map.on('zoomend', reposition);
        const counts = {};
        points.forEach(p => counts[p.kind] = (counts[p.kind] || 0) + 1);
        status.textContent = options.numbered ? `${points.length} mapped: ${counts.transportation||0} transportation, ${counts.lodging||0} accommodation, ${counts.activity||0} activity. Activities are numbered in the selected view; stays and transportation use icons.` : `${points.length} visited location${points.length===1?'':'s'}. Select a country to zoom in.`;
    };
    const sideList = (root, points, map) => {
        const list = root.querySelector('[data-map-itinerary]');
        list.replaceChildren();
        root.querySelector('[data-map-count]').textContent = points.length + ' items';
        const labels = {
            transportation: 'Transportation',
            lodging: 'Accommodation',
            activity: 'Activity'
        };
        let previous;
        points.forEach(point => {
            const currentDay = root.querySelector('[data-map-day]').value;
            if (previous && (currentDay || previous.start === point.start) && point.status !== 'cancelled') {
                const origin = previous.arrival_query || previous.route_query, destination = point.route_query;
                if (origin && destination && origin.toLowerCase() !== destination.toLowerCase()) {
                    const route = document.createElement('a');
                    route.className = 'itinerary-route-link';
                    route.textContent = 'Directions to next stop';
                    route.href = 'https://www.google.com/maps/dir/?' + new URLSearchParams({api: '1', origin, destination});
                    route.target = '_blank';
                    route.rel = 'noopener noreferrer';
                    route.setAttribute('aria-label', 'Directions from ' + previous.title + ' to ' + point.title);
                    list.append(route);
                }
            }
            if (point.status !== 'cancelled') previous = point;
            const row = document.createElement('article');
            row.className = 'map-side-item';
            const number = document.createElement('button');
            number.type = 'button';
            number.className = 'map-side-number';
            number.style.backgroundColor = colors[point.kind];
            number.innerHTML = markerSymbol(point);
            number.setAttribute('aria-label', 'Show ' + point.title + ' on map');
            number.disabled = !Number.isFinite(point.lat) || !map;
            number.addEventListener('click', () => {
                const marker = map?._archiveMarkers.get(point.number);
                if (marker) {
                    map.panTo(marker.getLatLng());
                    marker.openPopup();
                }
            });
            const content = document.createElement('div'),
                title = document.createElement('a');
            title.href = point.url;
            title.textContent = point.title;
            content.append(title);
            const meta = document.createElement('p');
            meta.className = 'map-side-meta';
            meta.textContent = labels[point.kind] + ' · ' + new Date(point.datetime).toLocaleString(undefined, {
                month: 'short',
                day: 'numeric',
                hour: 'numeric',
                minute: '2-digit'
            });
            content.append(meta);
            const price = document.createElement('p');
            price.textContent = '$' + Number(point.price).toLocaleString('en-US', {minimumFractionDigits: 2, maximumFractionDigits: 2}) + ' · ' + point.booking;
            content.append(price);
            if (!Number.isFinite(point.lat)) {
                const note = document.createElement('small');
                note.textContent = point.query ? 'Address could not be located' : 'No address added';
                content.append(note);
            }
            row.append(number, content);
            list.append(row);
        });
    };
    const resolvePoints = async (root, data) => {
        if (data.resolved) return;
        if (data.resolving) return data.resolving;
        data.resolving = (async () => {
            const matches = new Map();
            let failed = 0;
            const status = root.querySelector('[data-map-status]');
            status.textContent = 'Finding locations from your addresses…';
            for (const point of data.points || []) {
                if (!point.query) continue;
                let match = matches.get(point.query);
                if (match === undefined) {
                    try {
                        const response = await fetch(root.dataset.geocodeUrl + '?' + new URLSearchParams({
                            q: point.query
                        }), {
                            signal: AbortSignal.timeout(10000)
                        });
                        const result = response.ok ? await response.json() : {};
                        match = result.results?.[0] || null;
                    } catch {
                        match = null;
                    }
                    matches.set(point.query, match);
                }
                if (match) {
                    point.lat = match.lat;
                    point.lng = match.lng;
                    point.match = match.label;
                } else {
                    point.lat = null;
                    point.lng = null;
                    failed++;
                }
            }
            data.failed = failed;
            data.resolved = true;
        })();
        return data.resolving;
    };
    const valid = points => points.filter(p => Number.isFinite(p.lat) && Number.isFinite(p.lng));
    document.querySelectorAll('[data-itinerary-map]').forEach(root => {
        const data = readData('itinerary-map-data');
        let map, layer, creating, isMap = false;
        const day = root.querySelector('[data-map-day]');
        const dates = Array.from(day.options, option => option.value);
        const firstDay = dates[0] || '';
        const storageKey = 'itinerary-day:' + location.pathname;
        let listDay = '';
        try { listDay = sessionStorage.getItem(storageKey) || ''; } catch {}
        if (!dates.includes(listDay)) listDay = '';
        const remember = () => { try { sessionStorage.setItem(storageKey, listDay); } catch {} };
        const updateList = () => {
            root.querySelectorAll('.aa-date-rail a').forEach(link => {
                const selected = listDay ? link.getAttribute('href') === '#day-' + listDay : link.hasAttribute('data-date-all');
                link.classList.toggle('is-active', selected);
                if (selected) link.setAttribute('aria-current', 'date');
                else link.removeAttribute('aria-current');
            });
            root.querySelectorAll('.aa-day').forEach(section => {
                section.hidden = Boolean(listDay) && section.id !== 'day-' + listDay;
            });
        };
        const updateMap = () => {
            if (!map || !isMap) return;
            const points = (data.points || []).filter(point => day.value && point.start <= day.value && point.end >= day.value);
            let activityNumber = 0;
            points.forEach(point => { point.display_number = point.kind === 'activity' ? ++activityNumber : null; });
            const mapped = valid(points);
            plot(map, mapped, layer, root.querySelector('[data-map-status]'), {numbered: true});
            sideList(root, points, map);
            const missing = points.length - mapped.length;
            root.querySelector('[data-map-status]').textContent = `${mapped.length} location${mapped.length === 1 ? '' : 's'} mapped. ${missing} unmapped location${missing === 1 ? '' : 's'}.`;
        };
        root.querySelectorAll('[data-map-mode]').forEach(button => button.addEventListener('click', async () => {
            isMap = button.dataset.mapMode === 'map';
            root.querySelector('[data-map-panel]').hidden = !isMap;
            root.querySelector('[data-list-panel]').hidden = isMap;
            root.classList.toggle('is-map-mode', isMap);
            root.querySelectorAll('[data-map-mode]').forEach(control => {
                control.classList.toggle('is-active', control === button);
                control.setAttribute('aria-pressed', String(control === button));
            });
            if (isMap) {
                day.value = listDay || firstDay;
                if (!map) {
                    creating ||= create(root.querySelector('[data-map-canvas]'));
                    map = await creating;
                    if (map && !map.google && !layer) layer = L.layerGroup().addTo(map);
                }
                await resolvePoints(root, data);
                updateMap();
            } else updateList();
        }));
        day.addEventListener('change', () => {
            listDay = day.value;
            remember();
            updateList();
            updateMap();
        });
        root.querySelector('[data-date-all]')?.addEventListener('click', event => {
            event.preventDefault();
            listDay = '';
            remember();
            updateList();
        });
        root.querySelectorAll('.aa-date-rail a[href^="#day-"]').forEach(link => link.addEventListener('click', event => {
            event.preventDefault();
            listDay = link.getAttribute('href').slice(5);
            day.value = listDay;
            remember();
            updateList();
        }));
        updateList();
        if (new URLSearchParams(location.search).get('layout') === 'map') root.querySelector('[data-map-mode=map]')?.click();
    });
    document.querySelectorAll('[data-profile-map]').forEach(root => {
        const data = readData('profile-map-data');
        let map, layer, creating;
        const select = root.querySelector('[data-country-filter]');
        [...new Set((data.points || []).map(p => p.country).filter(Boolean))].sort().forEach(country => {
            const option = document.createElement('option');
            option.value = country;
            option.textContent = country;
            select.append(option);
        });
        const update = () => {
            const selected = (data.points || []).filter(p => !select.value || p.country === select.value);
            const points = valid(selected);
            if (map) {
                plot(map, points, layer, root.querySelector('[data-map-status]'), {
                    world: !select.value
                });
                const missing = selected.length - points.length;
                root.querySelector('[data-map-status]').textContent = `${points.length} location${points.length === 1 ? '' : 's'} mapped. ${missing} unmapped location${missing === 1 ? '' : 's'}.`;
            }
            const list = root.querySelector('[data-place-list]');
            list.replaceChildren();
            points.forEach(p => {
                const a = document.createElement('a');
                a.href = p.url;
                a.textContent = p.title;
                list.append(a);
            });
        };
        root.querySelector('[data-show-travel-map]').addEventListener('click', async event => {
            const panel = root.querySelector('[data-travel-map-panel]');
            panel.hidden = !panel.hidden;
            event.currentTarget.setAttribute('aria-expanded', String(!panel.hidden));
            event.currentTarget.textContent = panel.hidden ? 'Show world map' : 'Hide world map';
            if (!panel.hidden && !map) {
                creating ||= create(root.querySelector('[data-map-canvas]'));
                map = await creating;
                if (map && !map.google) layer = L.layerGroup().addTo(map);
            }
            if (!panel.hidden) await resolvePoints(root, data);
            update();
        });
        select.addEventListener('change', update);
    });
})();
