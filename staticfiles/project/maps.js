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
    const create = (canvas) => {
        if (!window.L) {
            canvas.textContent = 'The map could not load. Your list is still available.';
            return null;
        }
        const map = L.map(canvas, {
            scrollWheelZoom: false
        }).setView([22, 0], 2);
        const config = readData('archive-map-config');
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
    const plot = (map, points, layer, status, options = {}) => {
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
        points.forEach(point => {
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
            price.textContent = '$' + Number(point.price).toFixed(2) + ' · ' + point.booking;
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
        let map, layer;
        const day = root.querySelector('[data-map-day]');
        const update = () => {
            root.querySelectorAll('.aa-date-rail a').forEach(a => a.classList.toggle('is-active', day.value ? a.getAttribute('href') === '#day-' + day.value : a.hasAttribute('data-date-all')));
            root.querySelectorAll('.aa-day').forEach(section => {
                section.hidden = Boolean(day.value) && section.id !== `day-${day.value}`;
            });
            if (!map) return;
            const points = (data.points || []).filter(p => !day.value || p.start <= day.value && p.end >= day.value);
            let activityNumber = 0;
            points.forEach(p => {
                p.display_number = p.kind === 'activity' ? ++activityNumber : null;
            });
            plot(map, valid(points), layer, root.querySelector('[data-map-status]'), {
                numbered: true
            });
            sideList(root, points, map);
            const unavailable = points.length - valid(points).length;
            if (unavailable) root.querySelector('[data-map-status]').textContent += ` ${unavailable} item(s) without a matched address are listed alongside the map.`;
        };
        root.querySelectorAll('[data-map-mode]').forEach(button => button.addEventListener('click', async () => {
            const showMap = button.dataset.mapMode === 'map';
            root.querySelector('[data-map-panel]').hidden = !showMap;
            root.querySelector('[data-list-panel]').hidden = showMap;
            root.classList.toggle('is-map-mode', showMap);
            root.querySelectorAll('[data-map-mode]').forEach(b => {
                b.classList.toggle('is-active', b === button);
                b.setAttribute('aria-pressed', String(b === button));
            });
            if (showMap && !map) {
                map = create(root.querySelector('[data-map-canvas]'));
                if (map) layer = L.layerGroup().addTo(map);
            }
            if (showMap) await resolvePoints(root, data);
            update();
        }));
        day.addEventListener('change', update);
        if (new URLSearchParams(location.search).get('layout') === 'map') root.querySelector('[data-map-mode=map]')?.click();
        root.querySelector('[data-date-all]')?.addEventListener('click', event => {
            event.preventDefault();
            day.value = '';
            update();
            root.querySelectorAll('.aa-date-rail a').forEach(a => a.classList.toggle('is-active', a === event.currentTarget));
        });
        root.querySelectorAll('.aa-date-rail a[href^="#day-"]').forEach(link => link.addEventListener('click', event => {
            event.preventDefault();
            day.value = link.getAttribute('href').slice(5);
            update();
            root.querySelectorAll('.aa-date-rail a').forEach(a => a.classList.toggle('is-active', a === link));
        }));
    });
    document.querySelectorAll('[data-profile-map]').forEach(root => {
        const data = readData('profile-map-data');
        let map, layer;
        const select = root.querySelector('[data-country-filter]');
        [...new Set((data.points || []).map(p => p.country).filter(Boolean))].sort().forEach(country => {
            const option = document.createElement('option');
            option.value = country;
            option.textContent = country;
            select.append(option);
        });
        const update = () => {
            const points = valid(data.points || []).filter(p => !select.value || p.country === select.value);
            if (map) {
                plot(map, points, layer, root.querySelector('[data-map-status]'), {
                    world: !select.value
                });
                if (data.failed) root.querySelector('[data-map-status]').textContent += ` ${data.failed} city location(s) could not be found.`;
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
                map = create(root.querySelector('[data-map-canvas]'));
                if (map) layer = L.layerGroup().addTo(map);
            }
            if (!panel.hidden) await resolvePoints(root, data);
            update();
        });
        select.addEventListener('change', update);
    });
})();
