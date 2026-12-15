'''Send opt-in email digests for approaching booking deadlines.'''
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from project.email_reminders import send_booking_reminders, reminder_url


class Command(BaseCommand):
    help = 'Send booking reminders to opted-in profiles with verified email addresses.'

    def add_arguments(self, parser):
        parser.add_argument('--dry-run', action='store_true', help='Count eligible reminders without sending or recording anything.')

    def handle(self, *args, **options):
        if not options['dry_run']:
            if any(name in settings.EMAIL_BACKEND for name in ['console.EmailBackend','dummy.EmailBackend','filebased.EmailBackend']):
                raise CommandError('Configure a real email backend before sending reminders; use --dry-run to preview.')
            try:
                reminder_url('/')
            except Exception as error:
                raise CommandError(str(error)) from error
        result = send_booking_reminders(dry_run=options['dry_run'])
        verb = 'Would send' if options['dry_run'] else 'Sent'
        self.stdout.write(f"{verb} {result['emails']} email digest(s), covering {result['deadlines']} deadline(s). Failures: {result['failed']}.")
        if result['failed']:
            raise CommandError('Some reminders failed. Check SMTP configuration; they will be retried on the next run.')
