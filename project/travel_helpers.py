'''Map data, budget totals, and optional flight lookups.'''
from decimal import Decimal
from urllib.parse import urlencode
from urllib.request import Request, urlopen
import json
import re
import os
from django.conf import settings
from django.core.cache import cache
from .models import Destination, Transportation, Activity, Lodging, BUDGET_CATEGORIES


def money(value):
    return Decimal(str(value or 0)).quantize(Decimal('0.01'))


def place_query(item):
    '''Reuse an existing address, with destination context for disambiguation.'''
    if isinstance(item, Destination):
        return ', '.join(filter(None, [item.city.strip() or item.location.strip(), item.region.strip(), item.get_country_display()]))
    address = item.departure_address if isinstance(item, Transportation) else item.address
    address = address.strip()
    if not address:
        return ''
    # A departure can be in a different country from its destination.
    if isinstance(item, Transportation) or ',' in address:
        return address
    return ', '.join(dict.fromkeys(filter(None, [address, item.destination.city.strip(), item.destination.region.strip(), item.destination.get_country_display()])))


def itinerary_map(items):
    points, missing = [], 0
    activity_counts = {}
    ordered = sorted(items, key=lambda item: (item.start_datetime, item._meta.model_name, item.pk))
    for number, item in enumerate(ordered, 1):
        query = place_query(item)
        day = item.start_datetime.date().isoformat()
        activity_number = None
        if isinstance(item, Activity):
            activity_counts[day] = activity_counts.get(day, 0) + 1
            activity_number = activity_counts[day]
        if not query and (item.latitude is None or item.longitude is None):
            missing += 1
        points.append({'number': number, 'route_query': (item.departure_address or item.location) if isinstance(item, Transportation) else ', '.join(filter(None, [item.address or item.location, item.destination.city, item.destination.get_country_display()])), 'arrival_query': (item.arrival_address or item.final_location) if isinstance(item, Transportation) else '', 'status': item.booking_status, 'activity_number': activity_number, 'lat': item.latitude, 'lng': item.longitude, 'query': query, 'title': item.location + (' → ' + item.final_location if isinstance(item, Transportation) else ''), 'kind': item._meta.model_name, 'travel_type': getattr(item, 'travel_type', ''), 'url': item.get_absolute_url(), 'start': item.start_datetime.date().isoformat(), 'end': item.end_datetime.date().isoformat(), 'datetime': item.start_datetime.isoformat(), 'price': str(money(item.actual_cost if item.actual_cost is not None else item.price)), 'booking': item.get_booking_status_display()})
    return {'points': points, 'missing': missing}


def profile_map(adventures):
    places, seen = [], set()
    for item in Destination.objects.filter(adventure__in=adventures.filter(isCompleted=True)).select_related('adventure'):
        key = (item.city.strip().casefold(), item.region.strip().casefold(), item.country)
        if not item.city.strip() or key in seen:
            continue
        seen.add(key)
        places.append({'lat': item.latitude, 'lng': item.longitude, 'query': place_query(item), 'title': ', '.join(filter(None, [item.city, item.region, item.get_country_display()])), 'country': item.get_country_display(), 'kind': 'city', 'url': item.get_absolute_url()})
    return {'points': places, 'missing': 0}


def geocode_address(query):
    '''Cache address searches; do not contact the provider for every page load.'''
    import hashlib
    key = 'archive-geocode:' + hashlib.sha256(query.casefold().encode()).hexdigest()
    cached = cache.get(key)
    if cached is not None:
        return cached
    if not cache.add(key + ':busy', True, 20):
        return {'results': [], 'error': 'Location lookup is busy. Try again shortly.'}
    try:
        request = Request('https://photon.komoot.io/api/?' + urlencode({'q': query, 'limit': 2}), headers={'User-Agent': 'AdventureArchive/2.1'})
        with urlopen(request, timeout=7) as response:
            data = json.loads(response.read(300000))
        results = []
        import math
        for feature in data.get('features', []):
            lng, lat = feature.get('geometry', {}).get('coordinates', [])[:2]
            if not all(isinstance(value, (int, float)) and math.isfinite(value) for value in [lat, lng]) or not (-90 <= lat <= 90 and -180 <= lng <= 180):
                continue
            props = feature.get('properties', {})
            results.append({'lat': lat, 'lng': lng, 'label': ', '.join(dict.fromkeys(str(props[key]) for key in ['name','street','city','state','country'] if props.get(key)))})
        result = {'results': results}
        cache.set(key, result, 86400 if results else 600)
        return result
    except (OSError, ValueError, TypeError, AttributeError):
        result = {'results': [], 'error': 'Address lookup is unavailable. Try again later.'}
        cache.set(key, result, 60)
        return result


def budget_data(adventure):
    '''Read each price once; group commitments and pay-later bookings.'''
    rows = []
    categories = {key: {'key': key, 'label': label, 'total': Decimal(0), 'committed': Decimal(0), 'paid': Decimal(0)} for key, label in BUDGET_CATEGORIES}
    for model, kind in [(Transportation, 'transportation'), (Lodging, 'lodging'), (Activity, 'activity')]:
        for item in model.objects.filter(destination__adventure=adventure).exclude(booking_status='not_needed').order_by('start_datetime'):
            cost = money(item.actual_cost if item.actual_cost is not None else item.price)
            total = money(item.actual_cost) if item.booking_status == 'cancelled' else cost
            paid = cost if item.booking_status == 'confirmed' else money(item.amount_paid)
            rows.append({'id': item.pk, 'kind': kind, 'title': item.location, 'url': item.get_absolute_url(), 'category': kind, 'cost': cost, 'total': total, 'paid': paid, 'status': item.booking_status, 'status_label': item.get_booking_status_display(), 'committed': total if item.booking_status in ['confirmed', 'reserved'] else Decimal(0)})
    for item in adventure.extra_expenses.all().order_by('pk'):
        cost = item.actual_cost if item.actual_cost is not None else item.planned_cost
        rows.append({'id': item.pk, 'kind': 'extra', 'title': item.title, 'category': item.category, 'cost': cost, 'total': cost, 'paid': item.amount_paid, 'status': 'extra', 'status_label': 'Extra expense', 'committed': cost, 'notes': item.notes})
    for row in rows:
        row['due'] = max(Decimal(0), row['total'] - row['paid'])
        for field in ['total', 'committed', 'paid']:
            categories[row['category']][field] += row[field]
    targets = dict(adventure.budget_targets.values_list('category', 'amount'))
    totals = {field: sum((row[field] for row in rows), Decimal(0)) for field in ['total', 'committed', 'paid', 'due']}
    totals['remaining'] = money(adventure.budget) - totals['total']
    totals['percent'] = min(100, max(0, int(totals['total'] / money(adventure.budget) * 100))) if adventure.budget > 0 else 0
    for key, row in categories.items():
        row['target'] = targets.get(key)
        row['remaining'] = row['target'] - row['total'] if row['target'] is not None else None
        row['percent'] = round(float(row['total'] / totals['total'] * 100), 1) if totals['total'] else 0
    reserved = [row for row in rows if row['status'] == 'reserved']
    return {'rows': rows, 'categories': list(categories.values()), 'totals': totals, 'reserved': reserved, 'reserved_due': sum((row['due'] for row in reserved), Decimal(0)), 'allocated': sum(targets.values(), Decimal(0)), 'unallocated': money(adventure.budget) - sum(targets.values(), Decimal(0))}


def flight_information(item):
    '''Read matching provider data without overwriting the user's itinerary.'''
    number = re.sub(r'\s+', '', item.service_number).upper()
    if not re.fullmatch(r'[A-Z0-9]{2,3}\d{1,4}[A-Z]?', number):
        return {'error': 'Enter an airline flight number, such as B6123, on Edit transportation.'}
    key = getattr(settings, 'AVIATIONSTACK_API_KEY', '') or os.environ.get('AVIATIONSTACK_API_KEY', '')
    if not key:
        return {'error': 'Live updates are not configured for this site. Use the tracking link.'}
    day = item.start_datetime.date().isoformat()
    cache_key = f'archive-flight:{number}:{day}:{item.departure_airport}'
    cached = cache.get(cache_key)
    if cached:
        return cached
    # Shared rate limit avoids repeated provider requests on refresh or errors.
    if not cache.add(cache_key + ':busy', True, 60):
        return {'error': 'Please wait a minute before trying again.'}
    from django.utils import timezone
    if abs((item.start_datetime.date() - timezone.now().date()).days) > 1:
        return {'error': 'The free live-flight lookup is for flights near today. Use the tracking link for a future or historical trip.'}
    params = {'access_key': key, 'flight_iata': number, 'limit': 10}
    if item.departure_airport:
        params['dep_iata'] = item.departure_airport
    try:
        request = Request('https://api.aviationstack.com/v1/flights?' + urlencode(params), headers={'User-Agent': 'AdventureArchive/2.0'})
        with urlopen(request, timeout=10) as response:
            result = json.loads(response.read(1000000))
        if result.get('error'):
            return {'error': 'The flight provider could not supply this lookup. Its allowance or date coverage may be limited; use the tracking link.'}
        candidates = [row for row in result.get('data', []) if row.get('flight_date') == day and (row.get('flight', {}).get('iata') or '').upper() == number and (not item.departure_airport or row.get('departure', {}).get('iata') == item.departure_airport)]
        if not candidates:
            return {'error': 'No matching flight was returned for that date. Check the number/date or use the tracking link.'}
        if len(candidates) != 1:
            return {'error': 'More than one flight matched. Add the departure airport code to narrow the lookup.'}
        row = candidates[0]
        from django.utils import timezone
        safe = {'status': row.get('flight_status', 'unknown'), 'checked': timezone.now().isoformat(), 'source': 'Aviationstack'}
        for side in ['departure', 'arrival']:
            data = row.get(side) or {}
            safe[side] = {name: data.get(name) for name in ['airport', 'iata', 'terminal', 'gate', 'scheduled', 'estimated', 'actual', 'delay', 'timezone']}
        cache.set(cache_key, safe, 1800)
        return safe
    except (OSError, ValueError, TypeError, AttributeError):
        return {'error': 'Flight updates are unavailable right now. Your saved trip information has not changed.'}


def trip_alerts(adventure):
    '''Non-blocking warnings: lodging stays do not conflict with daytime plans.'''
    from django.utils import timezone
    scheduled = sorted([*Transportation.objects.filter(destination__adventure=adventure), *Activity.objects.filter(destination__adventure=adventure)], key=lambda item:item.start_datetime)
    scheduled = [item for item in scheduled if item.booking_status != 'cancelled']
    conflicts = []
    for index, first in enumerate(scheduled):
        for second in scheduled[index+1:]:
            if second.start_datetime >= first.end_datetime:
                break
            if first.start_datetime < second.end_datetime:
                conflicts.append({'first':first, 'second':second})
    today = timezone.localdate()
    deadlines = []
    for item in [*scheduled, *Lodging.objects.filter(destination__adventure=adventure).exclude(booking_status='cancelled')]:
        # Completed trips retain dates on item pages without stale reminder warnings.
        if adventure.isCompleted:
            continue
        for field, label in [('payment_due','Payment due'), ('cancel_by','Free cancellation ends')]:
            value = getattr(item, field)
            if not value:
                continue
            if field == 'payment_due' and (item.booking_status != 'reserved' or money(item.amount_paid) >= money(item.price)):
                continue
            deadlines.append({'item':item, 'label':label, 'date':value, 'state':'overdue' if value < today else 'today' if value == today else 'upcoming'})
    return {'conflicts':conflicts, 'deadlines':sorted(deadlines,key=lambda notice:notice['date'])}
