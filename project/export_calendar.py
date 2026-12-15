'''Portable iCalendar snapshots of permitted itinerary items.'''
from datetime import timezone as utc_timezone
from hashlib import sha256
from django.urls import reverse
from django.utils import timezone
from .models import Transportation, Lodging


def calendar_text(value):
    return str(value or '').replace('\\', '\\\\').replace('\r\n', '\n').replace('\r', '\n').replace('\n', '\\n').replace(';', '\\;').replace(',', '\\,')


def folded_line(value):
    '''Fold at 75 UTF-8 octets without splitting a multibyte character.'''
    lines, current = [], ''
    for character in value:
        if len((current + character).encode('utf-8')) > 75:
            lines.append(current)
            current = ' '
        current += character
    lines.append(current)
    return '\r\n'.join(lines)


def utc_stamp(value):
    if timezone.is_naive(value):
        value = timezone.make_aware(value)
    return value.astimezone(utc_timezone.utc).strftime('%Y%m%dT%H%M%SZ')


def trip_calendar(adventure, items=None, origin=''):
    items = adventure.get_all_itinerary_items() if items is None else items
    lines = ['BEGIN:VCALENDAR','VERSION:2.0','PRODID:-//Adventure Archive//Trip Calendar//EN','CALSCALE:GREGORIAN', 'X-WR-CALNAME:'+calendar_text(adventure.title)]
    stamp = utc_stamp(timezone.now())
    for item in sorted(items, key=lambda item:(item.start_datetime, item._meta.model_name, item.pk)):
        url = origin.rstrip('/') + item.get_absolute_url()
        identity = origin.rstrip('/') + reverse('adventure',args=[adventure.pk]) + '/' + item._meta.model_name + '/' + str(item.pk)
        uid = sha256(identity.encode()).hexdigest() + '@adventurearchive'
        title = item.location + (' → ' + item.final_location if isinstance(item, Transportation) else '')
        location = item.departure_address or item.location if isinstance(item, Transportation) else item.address or item.location
        description = f'{adventure.title}\nDestination: {item.destination.location}\nBooking: {item.get_booking_status_display()}\n{item.notes}'
        if item.website:
            description += '\nBooking website: ' + item.website
        if item.payment_due:
            description += '\nPayment due: ' + item.payment_due.isoformat()
        if item.cancel_by:
            description += '\nFree cancellation ends: ' + item.cancel_by.isoformat()
        status = 'CANCELLED' if item.booking_status == 'cancelled' else 'TENTATIVE' if item.booking_status in ['planned','not_set'] else 'CONFIRMED'
        lines += ['BEGIN:VEVENT','UID:'+uid,'DTSTAMP:'+stamp,'DTSTART:'+utc_stamp(item.start_datetime)]
        if item.end_datetime > item.start_datetime:
            lines.append('DTEND:'+utc_stamp(item.end_datetime))
        lines += ['SUMMARY:'+calendar_text(title),'LOCATION:'+calendar_text(location),'DESCRIPTION:'+calendar_text(description),'STATUS:'+status,'TRANSP:'+('TRANSPARENT' if isinstance(item,Lodging) else 'OPAQUE')]
        if origin:
            lines.append('URL:'+url.replace('\r','').replace('\n',''))
        if item.last_edited_at:
            lines.append('LAST-MODIFIED:'+utc_stamp(item.last_edited_at))
        lines.append('END:VEVENT')
    lines.append('END:VCALENDAR')
    return '\r\n'.join(folded_line(line) for line in lines) + '\r\n'
