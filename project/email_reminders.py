'''Opt-in booking digests, run by a scheduled management command.'''
from datetime import timedelta
from decimal import Decimal
from urllib.parse import urlsplit
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.core.mail import send_mail
from django.db.models import Q
from django.urls import reverse
from django.utils import timezone
from .models import Profile, Transportation, Activity, Lodging, BookingReminderDelivery


def reminder_url(path):
    origin = getattr(settings, 'ARCHIVE_PUBLIC_ORIGIN', '').rstrip('/')
    parts = urlsplit(origin)
    if parts.scheme not in ['http','https'] or not parts.netloc or parts.path or parts.username or parts.query or parts.fragment:
        raise ImproperlyConfigured('Set ARCHIVE_PUBLIC_ORIGIN to your public origin, for example https://cs-webapps.bu.edu.')
    prefix = getattr(settings, 'BOOKING_REMINDER_URL_PREFIX', '').strip('/')
    if prefix and not (path == '/'+prefix or path.startswith('/'+prefix+'/')):
        path = '/'+prefix+'/'+path.lstrip('/')
    return origin + path


def eligible_deadlines(profile, today):
    trips = profile.get_accessible_adventures().filter(isCompleted=False)
    for model in [Transportation, Activity, Lodging]:
        items = model.objects.filter(destination__adventure__in=trips).exclude(booking_status='cancelled').select_related('destination__adventure')
        for item in items:
            for kind, label in [('payment_due','Payment due'), ('cancel_by','Free cancellation ends')]:
                due = getattr(item, kind)
                if not due or due < today or due > today+timedelta(days=profile.reminder_days):
                    continue
                if kind == 'payment_due' and (item.booking_status != 'reserved' or Decimal(str(item.amount_paid or 0)) >= Decimal(str(item.actual_cost if item.actual_cost is not None else item.price))):
                    continue
                yield {'item':item, 'date':due, 'kind':kind, 'label':label, 'stage':'due' if due == today else 'upcoming'}


def send_booking_reminders(*, dry_run=False, today=None):
    '''Send one digest per opted-in profile; track each deadline/stage separately.'''
    today = today or timezone.localdate()
    profiles = Profile.objects.filter(booking_reminders=True, user__is_active=True).exclude(recovery_email__isnull=True).exclude(recovery_email='').select_related('user')
    summary = {'emails':0, 'deadlines':0, 'failed':0}
    for profile in profiles:
        if profile.user.email.casefold() != profile.recovery_email.casefold():
            continue
        notices = sorted(eligible_deadlines(profile,today),key=lambda entry:(entry['date'],entry['item'].pk))
        claimed = []
        now = timezone.now()
        for notice in notices:
            item = notice['item']
            identity = {'profile':profile, 'object_type':item._meta.model_name, 'object_id':item.pk, 'deadline_type':notice['kind'], 'deadline_date':notice['date'], 'stage':notice['stage']}
            if dry_run:
                if not BookingReminderDelivery.objects.filter(**identity,sent_at__isnull=False).exists():
                    claimed.append((None,notice))
                continue
            record, _ = BookingReminderDelivery.objects.get_or_create(**identity, defaults={'adventure':item.destination.adventure})
            # A conditional database update claims a reminder across concurrent workers.
            acquired = BookingReminderDelivery.objects.filter(pk=record.pk,sent_at__isnull=True).filter(Q(locked_until__isnull=True)|Q(locked_until__lte=now)).update(locked_until=now+timedelta(minutes=15))
            if acquired:
                claimed.append((record.pk,notice))
        if not claimed:
            continue
        if dry_run:
            summary['emails'] += 1
            summary['deadlines'] += len(claimed)
            continue
        ids = [pk for pk,_ in claimed]
        try:
            body = [f'Hi {profile.display_name or profile.user.username},', '', 'These booking deadlines are coming up:', '']
            for _,notice in claimed:
                item = notice['item']
                body += [f"{notice['label']}: {notice['date']:%B %d, %Y}", f'{item.location} · {item.destination.adventure.title}', reminder_url(item.get_absolute_url()), '']
            body += ['Review the booking provider’s terms before paying or cancelling.', '', 'Change or turn off these emails in Travel preferences:', reminder_url(reverse('travel_preferences'))]
            sent = send_mail('Adventure Archive: booking deadlines', '\n'.join(body), settings.DEFAULT_FROM_EMAIL, [profile.recovery_email], fail_silently=False)
            if sent != 1:
                raise RuntimeError('Email backend did not accept the reminder.')
        except Exception as error:
            import logging
            logging.getLogger(__name__).warning('Booking reminder failed: %s', type(error).__name__)
            BookingReminderDelivery.objects.filter(pk__in=ids,sent_at__isnull=True).update(locked_until=None)
            summary['failed'] += 1
        else:
            BookingReminderDelivery.objects.filter(pk__in=ids).update(sent_at=timezone.now(),locked_until=None)
            summary['emails'] += 1
            summary['deadlines'] += len(claimed)
    return summary
