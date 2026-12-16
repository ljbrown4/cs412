'''Create an explicit sample trip for an existing user's account.'''
from datetime import datetime, time, timedelta
from io import BytesIO
from django.core.management.base import BaseCommand, CommandError
from django.core.files.base import ContentFile
from django.utils import timezone
from project.models import Profile, Adventure, Destination, Transportation, Lodging, Activity, AdventureTask, DestinationTask, PackingItem, JournalEntry, Media, BudgetExpense, BudgetTarget


class Command(BaseCommand):
    help='Add a demo adventure to an existing account. Does not send emails or change other trips.'
    def add_arguments(self, parser):
        parser.add_argument('--username', required=True)
        parser.add_argument('--upcoming', action='store_true', help='Use future dates instead of a completed past trip.')
        parser.add_argument('--another', action='store_true', help='Create another copy if the default demo already exists.')

    def handle(self, *args, **options):
        try:
            profile=Profile.objects.get(user__username=options['username'])
        except Profile.DoesNotExist:
            raise CommandError('No profile exists for that username. Create an account first.')
        existing=Adventure.objects.filter(profile=profile,title__startswith='Demo: Amsterdam & Haarlem').first()
        if existing and not options['another']:
            self.stdout.write(f'Demo already exists: adventure {existing.pk}. Use --another for an additional copy.')
            return
        start=timezone.localdate()+timedelta(days=30 if options['upcoming'] else -45)
        def at(day,hour=10,minute=0):return timezone.make_aware(datetime.combine(start+timedelta(days=day),time(hour,minute)))
        trip=Adventure.objects.create(profile=profile,title='Demo: Amsterdam & Haarlem',start_date=start,end_date=start+timedelta(days=5),budget=1500,isCompleted=not options['upcoming'],notes='Sample adventure for testing the app.\nCompare booked-and-paid items, pay-later reservations, and ideas that are not booked yet.\nAll names, prices, and bookings here are demo data.')
        amsterdam=Destination.objects.create(adventure=trip,location='Amsterdam',city='Amsterdam',country='NL',arrival_date=start,departure_date=start+timedelta(days=3),notes='Use public transport. Keep the first afternoon flexible.')
        haarlem=Destination.objects.create(adventure=trip,location='Haarlem',city='Haarlem',country='NL',arrival_date=start+timedelta(days=3),departure_date=trip.end_date,notes='No detailed plans yet; this destination shows some empty sections.')
        Transportation.objects.create(destination=amsterdam,location='London St Pancras',final_location='Amsterdam Centraal',travel_type='train',provider='Eurostar (demo)',service_number='DEMO123',departure_address='St Pancras International, Euston Road, London, United Kingdom',arrival_address='Amsterdam Centraal, Stationsplein, Amsterdam, Netherlands',start_datetime=at(0,8),end_datetime=at(0,12),price=140,booking_status='confirmed',seat='Coach 4 · Seat 24',travel_class='Standard',notes='Example train booking; not a real ticket.',website='https://www.eurostar.com/')
        Transportation.objects.create(destination=haarlem,location='Amsterdam Centraal',final_location='Haarlem Station',travel_type='train',provider='NS (demo)',departure_address='Amsterdam Centraal, Amsterdam, Netherlands',arrival_address='Haarlem Station, Haarlem, Netherlands',start_datetime=at(3,10),end_datetime=at(3,10,20),price=12,booking_status='planned')
        Transportation.objects.create(destination=haarlem,location='Amsterdam Schiphol',final_location='London Heathrow',travel_type='flight',provider='British Airways (demo)',service_number='BA431',departure_airport='AMS',arrival_airport='LHR',departure_address='Schiphol Airport, Netherlands',arrival_address='Heathrow Airport, United Kingdom',start_datetime=at(5,12),end_datetime=at(5,14),price=180,booking_status='confirmed',baggage='1 cabin bag',seat='12A',departure_terminal='Check with airline',notes='Example flight number only. This is not a real reservation; live updates may be unavailable for the demo date.')
        Lodging.objects.create(destination=amsterdam,location='Amsterdam city hotel (demo)',address='Dam 9, Amsterdam, Netherlands',start_datetime=at(0,15),end_datetime=at(3,11),price=480,amount_paid=100,booking_status='reserved',room_type='Double room',contact_phone='+31 20 000 0000',contact_email='demo@example.com',late_checkout=True,late_checkout_time=time(14),late_checkout_instructions='Confirm the extended check-out time with reception and return your room key before leaving.',amenities=['wifi','luggage_storage','elevator'],notes='Example hotel details. Remaining balance should appear under Reserved / pay later.')
        Activity.objects.create(destination=amsterdam,location='Rijksmuseum visit (demo)',address='Museumstraat 1, Amsterdam, Netherlands',start_datetime=at(1,10),end_datetime=at(1,12),price=25,booking_status='confirmed',website='https://www.rijksmuseum.nl/',notes='Tickets booked. Enter the price only once; the budget counts this as paid.')
        Activity.objects.create(destination=amsterdam,location='Canal walk (no booking needed)',address='Prinsengracht, Amsterdam, Netherlands',start_datetime=at(2,14),end_datetime=at(2,15),price=0,booking_status='not_needed')
        Activity.objects.create(destination=haarlem,location='Choose a dinner spot',start_datetime=at(4,18),end_datetime=at(4,19),price=35,booking_status='planned',notes='Intentionally no address or website, to show the missing-address state.')
        for text,done,priority in [('Check passport validity',True,True),('Buy travel insurance',False,True),('Download offline tickets',False,False)]:
            AdventureTask.objects.create(adventure=trip,task=text,isCompleted=done,isHighPriority=priority)
        DestinationTask.objects.create(destination=amsterdam,task='Check hotel late check-out rules',isCompleted=True)
        DestinationTask.objects.create(destination=haarlem,task='Choose somewhere for dinner',isHighPriority=True)
        for text,kind,packed in [('Passport','miscellaneous',True),('Phone charger','electronics',False),('Light jacket','clothing',False),('Medication','miscellaneous',True),('Toothbrush','toiletries',False)]:
            PackingItem.objects.create(adventure=trip,item=text,item_type=kind,isPacked=packed,notes='Demo packing item')
        entry=JournalEntry.objects.create(destination=amsterdam,title='First afternoon in Amsterdam',text='A sample journal entry.\n\nWe arrived around noon, dropped our bags at the hotel, and took a walk by the canals. This text is included in the full-trip print packet and exports.')
        JournalEntry.objects.create(destination=haarlem,title='A quieter day',text='This second entry has no media, so you can see the empty gallery state.')
        from PIL import Image, ImageDraw
        image=Image.new('RGB',(900,450),'#e8dff1')
        draw=ImageDraw.Draw(image)
        draw.rectangle((0,290,900,450),fill='#a7cfce')
        draw.text((45,50),'DEMO PHOTO - Amsterdam adventure',fill='#493956')
        draw.text((45,82),'Sample image for journal and print previews',fill='#493956')
        output=BytesIO()
        image.save(output,format='PNG')
        photo=Media.objects.create(entry=entry,caption='Demo image for testing the gallery and print packet.')
        photo.media.save('demo-amsterdam.png',ContentFile(output.getvalue()))
        BudgetExpense.objects.create(adventure=trip,title='Meals allowance',category='food',planned_cost=150,amount_paid=40,notes='Extra expense only; this does not create itinerary activities.')
        BudgetExpense.objects.create(adventure=trip,title='Souvenirs',category='shopping',planned_cost=40,amount_paid=0)
        for category,amount in [('transportation',400),('lodging',600),('activity',150),('food',200),('shopping',100),('other',50)]:
            BudgetTarget.objects.create(adventure=trip,category=category,amount=amount)
        self.stdout.write(self.style.SUCCESS(f'Demo created for {profile.user.username}: adventure {trip.pk}. Open it from your home page.'))
