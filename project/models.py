# File: models.py
# Author: Leigh Brown (ljbrown4@bu.edu), 4/15/2026
# Description: create models and their attributes

from django.db import models
import uuid
from django.urls import reverse
from django.db.models import Q
from django.contrib.auth.models import User #for authentication
from django.core.validators import URLValidator, FileExtensionValidator, MinValueValidator, MaxValueValidator #googled this
# Create your models here.

class Profile(models.Model):
    ''' Class that encapsulates data for user profiles'''

    booking_reminders = models.BooleanField(default=False)
    reminder_days = models.PositiveSmallIntegerField(default=3, choices=[(1, '1 day before'), (3, '3 days before'), (7, '7 days before')])
    travel_preferences = models.TextField(blank=True)

    recovery_email = models.EmailField(null=True, blank=True, unique=True)
    pending_email = models.EmailField(blank=True)
    email_token = models.UUIDField(default=uuid.uuid4, editable=False)
    email_sent_at = models.DateTimeField(null=True, blank=True)
    reset_email_sent_at = models.DateTimeField(null=True, blank=True)
    display_name = models.TextField(blank=True)
    bio_text = models.TextField(blank=True)
    join_date = models.DateTimeField(auto_now_add=True)
    profile_image = models.ImageField(blank=True)
    cover_image = models.ImageField(blank=True)
    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name='travel_profile') #looked up how to limit # of users to prevent issue i had with mini insta

    def __str__(self):
        '''return string rep of this adventure'''
        return f'{self.user.username} created profile on {self.join_date}'

    def get_absolute_url(self):
        return reverse('profile')

    #class methods
    def get_adventures(self):
        '''return all adventures created by this profile'''
        adventures = Adventure.objects.filter(profile=self).order_by('date_created')
        return adventures

    def get_accessible_adventures(self):
        '''get adventures owned by or shared with this profile'''
        return Adventure.objects.filter(Q(profile=self) | Q(members__profile=self, members__role__in=['editor', 'viewer'])).distinct().order_by('-date_created')

    def get_travel_stats(self, adventures):
        '''count completed trips and distinct places using the supplied visible trips'''
        trips = adventures.filter(isCompleted=True)
        destinations = Destination.objects.filter(adventure__in=trips)
        cities = set()
        countries = set()

        for destination in destinations:
            if destination.country:
                countries.add(destination.country)
            if destination.city.strip():
                cities.add((destination.city.strip().casefold(), destination.region.strip().casefold(), destination.country))

        return {'trips': trips.count(), 'cities': len(cities), 'countries': len(countries), 'entries': JournalEntry.objects.filter(destination__adventure__in=trips).count()}

    def get_friends(self):
        '''profiles with an accepted friend request in either direction'''
        requests = FriendRequest.objects.filter(status='accepted')
        sent = requests.filter(from_profile=self).values('to_profile_id')
        received = requests.filter(to_profile=self).values('from_profile_id')
        return Profile.objects.filter(Q(pk__in=sent) | Q(pk__in=received)).exclude(pk=self.pk).select_related('user').distinct().order_by('display_name', 'user__username')


class Adventure (models.Model):
    ''' a class that encapsulates data for a user's trip'''
    notes = models.TextField(blank=True)
    title = models.CharField(max_length=100)
    date_created = models.DateTimeField(auto_now_add=True)
    start_date = models.DateField()
    end_date = models.DateField()
    isCompleted = models.BooleanField(default=False)
    budget = models.FloatField()
    cover_image = models.ImageField(blank=True) #users can add a cover image to display with the adventure on the main dashboard
    profile = models.ForeignKey(Profile, on_delete=models.CASCADE) #fk to the profile that created this adventure
    last_edited_by = models.ForeignKey(Profile, on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    last_edited_at = models.DateTimeField(null=True, blank=True)

    def save(self, *args, **kwargs):
        '''Completing an adventure also completes its destinations.'''
        super().save(*args, **kwargs)
        fields = kwargs.get('update_fields')
        if self.isCompleted and (fields is None or 'isCompleted' in fields):
            changes = {'isCompleted': True}
            if self.last_edited_by_id:
                from django.utils import timezone
                changes.update(last_edited_by_id=self.last_edited_by_id, last_edited_at=timezone.now())
            Destination.objects.filter(adventure=self, isCompleted=False).update(**changes)

    def __str__(self):
        '''return string rep of this adventure'''
        return f'{self.title} created on {self.date_created}'

    def get_absolute_url(self):
        return reverse('adventure', args=[self.pk])

    #class methods
    def get_destinations(self):
        '''get all destinations associated with this adventure'''
        destinations = Destination.objects.filter(adventure=self).order_by('timestamp')
        return destinations[:3]

    def get_all_destinations(self):
        '''get all destinations associated with this adventure'''
        destinations = Destination.objects.filter(adventure=self).order_by('timestamp')
        return destinations

    def get_all_itinerary_items(self):
        '''get all itinerary items for this adventure'''
        items = []

        for destination in self.get_all_destinations():
            items.extend(destination.get_itinerary_items())

        return sorted(items, key=lambda x: x.start_datetime)

    def get_packing_list(self):
        '''get 5 packing list items'''
        packing_list = PackingItem.objects.filter(adventure=self).order_by('-timestamp')
        return packing_list[:5]

    def get_all_packing_list(self):
        '''get all packing list items'''
        packing_list = PackingItem.objects.filter(adventure=self).order_by('-timestamp')
        return packing_list

    def get_role(self, profile):
        '''owners are kept in adventure.profile, not duplicated as members'''
        if self.profile_id == profile.pk:
            return 'owner'
        return self.members.filter(profile=profile, role__in=['editor', 'viewer']).values_list('role', flat=True).first()

    def can_view(self, profile):
        return self.get_role(profile) in ['owner', 'editor', 'viewer']

    def can_edit(self, profile):
        return self.get_role(profile) in ['owner', 'editor']

    def can_manage_members(self, profile):
        return self.profile_id == profile.pk


class AdventureMember(models.Model):
    '''a profile with access to someone else's adventure'''
    ROLE_CHOICES = [('viewer', 'Viewer'), ('editor', 'Editor')]
    adventure = models.ForeignKey(Adventure, on_delete=models.CASCADE, related_name='members')
    profile = models.ForeignKey(Profile, on_delete=models.CASCADE, related_name='adventure_memberships')
    role = models.CharField(max_length=10, choices=ROLE_CHOICES, default='viewer')
    added_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['adventure', 'profile'], name='unique_adventure_member')]

    def __str__(self):
        return f'{self.profile.user.username} - {self.adventure.title} ({self.role})'


COUNTRY_CHOICES = [
    ('AF', 'Afghanistan'), ('AL', 'Albania'), ('DZ', 'Algeria'), ('AS', 'American Samoa'), ('AD', 'Andorra'), ('AO', 'Angola'),
    ('AI', 'Anguilla'), ('AQ', 'Antarctica'), ('AG', 'Antigua and Barbuda'), ('AR', 'Argentina'), ('AM', 'Armenia'), ('AW', 'Aruba'),
    ('AU', 'Australia'), ('AT', 'Austria'), ('AZ', 'Azerbaijan'), ('BS', 'Bahamas'), ('BH', 'Bahrain'), ('BD', 'Bangladesh'),
    ('BB', 'Barbados'), ('BY', 'Belarus'), ('BE', 'Belgium'), ('BZ', 'Belize'), ('BJ', 'Benin'), ('BM', 'Bermuda'),
    ('BT', 'Bhutan'), ('BO', 'Bolivia, Plurinational State of'), ('BQ', 'Bonaire, Sint Eustatius and Saba'), ('BA', 'Bosnia and Herzegovina'),
    ('BW', 'Botswana'), ('BV', 'Bouvet Island'), ('BR', 'Brazil'), ('IO', 'British Indian Ocean Territory'), ('BN', 'Brunei Darussalam'), ('BG', 'Bulgaria'),
    ('BF', 'Burkina Faso'), ('BI', 'Burundi'), ('CV', 'Cabo Verde'), ('KH', 'Cambodia'), ('CM', 'Cameroon'), ('CA', 'Canada'),
    ('KY', 'Cayman Islands'), ('CF', 'Central African Republic'), ('TD', 'Chad'), ('CL', 'Chile'), ('CN', 'China'), ('CX', 'Christmas Island'),
    ('CC', 'Cocos (Keeling) Islands'), ('CO', 'Colombia'), ('KM', 'Comoros'), ('CG', 'Congo'), ('CD', 'Congo, The Democratic Republic of the'), ('CK', 'Cook Islands'),
    ('CR', 'Costa Rica'), ('HR', 'Croatia'), ('CU', 'Cuba'), ('CW', 'Curaçao'), ('CY', 'Cyprus'), ('CZ', 'Czechia'),
    ('CI', "Côte d'Ivoire"), ('DK', 'Denmark'), ('DJ', 'Djibouti'), ('DM', 'Dominica'), ('DO', 'Dominican Republic'), ('EC', 'Ecuador'),
    ('EG', 'Egypt'), ('SV', 'El Salvador'), ('GQ', 'Equatorial Guinea'), ('ER', 'Eritrea'), ('EE', 'Estonia'), ('SZ', 'Eswatini'),
    ('ET', 'Ethiopia'), ('FK', 'Falkland Islands (Malvinas)'), ('FO', 'Faroe Islands'), ('FJ', 'Fiji'), ('FI', 'Finland'), ('FR', 'France'),
    ('GF', 'French Guiana'), ('PF', 'French Polynesia'), ('TF', 'French Southern Territories'), ('GA', 'Gabon'), ('GM', 'Gambia'), ('GE', 'Georgia'),
    ('DE', 'Germany'), ('GH', 'Ghana'), ('GI', 'Gibraltar'), ('GR', 'Greece'), ('GL', 'Greenland'), ('GD', 'Grenada'),
    ('GP', 'Guadeloupe'), ('GU', 'Guam'), ('GT', 'Guatemala'), ('GG', 'Guernsey'), ('GN', 'Guinea'), ('GW', 'Guinea-Bissau'),
    ('GY', 'Guyana'), ('HT', 'Haiti'), ('HM', 'Heard Island and McDonald Islands'), ('VA', 'Holy See (Vatican City State)'), ('HN', 'Honduras'), ('HK', 'Hong Kong'),
    ('HU', 'Hungary'), ('IS', 'Iceland'), ('IN', 'India'), ('ID', 'Indonesia'), ('IR', 'Iran, Islamic Republic of'), ('IQ', 'Iraq'),
    ('IE', 'Ireland'), ('IM', 'Isle of Man'), ('IL', 'Israel'), ('IT', 'Italy'), ('JM', 'Jamaica'), ('JP', 'Japan'),
    ('JE', 'Jersey'), ('JO', 'Jordan'), ('KZ', 'Kazakhstan'), ('KE', 'Kenya'), ('KI', 'Kiribati'), ('KP', "Korea, Democratic People's Republic of"),
    ('KR', 'Korea, Republic of'), ('KW', 'Kuwait'), ('KG', 'Kyrgyzstan'), ('LA', "Lao People's Democratic Republic"), ('LV', 'Latvia'), ('LB', 'Lebanon'),
    ('LS', 'Lesotho'), ('LR', 'Liberia'), ('LY', 'Libya'), ('LI', 'Liechtenstein'), ('LT', 'Lithuania'), ('LU', 'Luxembourg'),
    ('MO', 'Macao'), ('MG', 'Madagascar'), ('MW', 'Malawi'), ('MY', 'Malaysia'), ('MV', 'Maldives'), ('ML', 'Mali'),
    ('MT', 'Malta'), ('MH', 'Marshall Islands'), ('MQ', 'Martinique'), ('MR', 'Mauritania'), ('MU', 'Mauritius'), ('YT', 'Mayotte'),
    ('MX', 'Mexico'), ('FM', 'Micronesia, Federated States of'), ('MD', 'Moldova, Republic of'), ('MC', 'Monaco'), ('MN', 'Mongolia'), ('ME', 'Montenegro'),
    ('MS', 'Montserrat'), ('MA', 'Morocco'), ('MZ', 'Mozambique'), ('MM', 'Myanmar'), ('NA', 'Namibia'), ('NR', 'Nauru'),
    ('NP', 'Nepal'), ('NL', 'Netherlands'), ('NC', 'New Caledonia'), ('NZ', 'New Zealand'), ('NI', 'Nicaragua'), ('NE', 'Niger'),
    ('NG', 'Nigeria'), ('NU', 'Niue'), ('NF', 'Norfolk Island'), ('MK', 'North Macedonia'), ('MP', 'Northern Mariana Islands'), ('NO', 'Norway'),
    ('OM', 'Oman'), ('PK', 'Pakistan'), ('PW', 'Palau'), ('PS', 'Palestine, State of'), ('PA', 'Panama'), ('PG', 'Papua New Guinea'),
    ('PY', 'Paraguay'), ('PE', 'Peru'), ('PH', 'Philippines'), ('PN', 'Pitcairn'), ('PL', 'Poland'), ('PT', 'Portugal'),
    ('PR', 'Puerto Rico'), ('QA', 'Qatar'), ('RO', 'Romania'), ('RU', 'Russian Federation'), ('RW', 'Rwanda'), ('RE', 'Réunion'),
    ('BL', 'Saint Barthélemy'), ('SH', 'Saint Helena, Ascension and Tristan da Cunha'), ('KN', 'Saint Kitts and Nevis'), ('LC', 'Saint Lucia'),
    ('MF', 'Saint Martin (French part)'), ('PM', 'Saint Pierre and Miquelon'), ('VC', 'Saint Vincent and the Grenadines'), ('WS', 'Samoa'),
    ('SM', 'San Marino'), ('ST', 'Sao Tome and Principe'), ('SA', 'Saudi Arabia'), ('SN', 'Senegal'), ('RS', 'Serbia'), ('SC', 'Seychelles'),
    ('SL', 'Sierra Leone'), ('SG', 'Singapore'), ('SX', 'Sint Maarten (Dutch part)'), ('SK', 'Slovakia'), ('SI', 'Slovenia'), ('SB', 'Solomon Islands'),
    ('SO', 'Somalia'), ('ZA', 'South Africa'), ('GS', 'South Georgia and the South Sandwich Islands'), ('SS', 'South Sudan'), ('ES', 'Spain'), ('LK', 'Sri Lanka'),
    ('SD', 'Sudan'), ('SR', 'Suriname'), ('SJ', 'Svalbard and Jan Mayen'), ('SE', 'Sweden'), ('CH', 'Switzerland'), ('SY', 'Syrian Arab Republic'),
    ('TW', 'Taiwan, Province of China'), ('TJ', 'Tajikistan'), ('TZ', 'Tanzania, United Republic of'), ('TH', 'Thailand'), ('TL', 'Timor-Leste'), ('TG', 'Togo'),
    ('TK', 'Tokelau'), ('TO', 'Tonga'), ('TT', 'Trinidad and Tobago'), ('TN', 'Tunisia'), ('TM', 'Turkmenistan'), ('TC', 'Turks and Caicos Islands'),
    ('TV', 'Tuvalu'), ('TR', 'Türkiye'), ('UG', 'Uganda'), ('UA', 'Ukraine'), ('AE', 'United Arab Emirates'), ('GB', 'United Kingdom'),
    ('US', 'United States'), ('UM', 'United States Minor Outlying Islands'), ('UY', 'Uruguay'), ('UZ', 'Uzbekistan'),
    ('VU', 'Vanuatu'), ('VE', 'Venezuela, Bolivarian Republic of'), ('VN', 'Viet Nam'), ('VG', 'Virgin Islands, British'),
    ('VI', 'Virgin Islands, U.S.'), ('WF', 'Wallis and Futuna'), ('EH', 'Western Sahara'), ('YE', 'Yemen'), ('ZM', 'Zambia'), ('ZW', 'Zimbabwe'),
    ('AX', 'Åland Islands'),
]

class Destination (models.Model):
    latitude = models.FloatField(null=True, blank=True, validators=[MinValueValidator(-90), MaxValueValidator(90)])
    longitude = models.FloatField(null=True, blank=True, validators=[MinValueValidator(-180), MaxValueValidator(180)])

    '''class that encapsulates data for the destinations a user goes to during their trip'''
    notes = models.TextField(blank=True)
    location = models.TextField()
    city = models.CharField(max_length=100, blank=True)
    region = models.CharField('State / region', max_length=100, blank=True)
    country = models.CharField(max_length=2, choices=COUNTRY_CHOICES, blank=True)
    timestamp = models.DateTimeField(auto_now_add=True)
    arrival_date = models.DateField()
    departure_date = models.DateField()
    isCompleted = models.BooleanField(default=False)
    cover_image = models.ImageField(blank=True) #users can add a cover image to display with the destination on the adventure dashboard
    adventure = models.ForeignKey(Adventure, on_delete=models.CASCADE) #fk to adventure it is during
    last_edited_by = models.ForeignKey(Profile, on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    last_edited_at = models.DateTimeField(null=True, blank=True)


    def save(self, *args, **kwargs):
        '''A destination in a completed adventure is completed too.'''
        if self.adventure_id and Adventure.objects.filter(pk=self.adventure_id, isCompleted=True).exists():
            self.isCompleted = True
            if kwargs.get('update_fields') is not None:
                kwargs['update_fields'] = set(kwargs['update_fields']) | {'isCompleted'}
        super().save(*args, **kwargs)

    def __str__(self):
        '''return string rep of this destination'''
        return f'{self.location} for adventure {self.adventure.title}'

    def get_absolute_url(self):
        return reverse('destination', args=[self.pk])

    #cut offs
    def get_transportation(self):
        '''get all activities for this destination'''
        return Transportation.objects.filter(destination=self).order_by('start_datetime')[:4]

    def get_activities(self):
        '''get all activities for this destination'''
        return Activity.objects.filter(destination=self).order_by('start_datetime')[:4]

    def get_lodging(self):
        '''get all lodging for this destination'''
        return Lodging.objects.filter(destination=self).order_by('start_datetime')[:4]

    #all
    def get_all_activities(self):
        '''get all activities for this destination'''
        return Activity.objects.filter(destination=self).order_by('start_datetime')

    def get_all_lodging(self):
        '''get all lodging for this destination'''
        return Lodging.objects.filter(destination=self).order_by('start_datetime')

    def get_all_transportation(self):
        '''get all activities for this destination'''
        return Transportation.objects.filter(destination=self).order_by('start_datetime')

    def get_entries(self):
        '''get all journal entries associated with this destination'''
        entries = JournalEntry.objects.filter(destination=self).order_by('timestamp')[:4]
        return list(entries)

    def get_itinerary_items(self):
        '''get all items for this destination's itinerary'''
        items = []

        items.extend(self.get_all_transportation())
        items.extend(self.get_all_activities())
        items.extend(self.get_all_lodging())

        return sorted(items, key=lambda x: x.start_datetime)

    def get_all_itinerary_items(self):
        '''Return the full destination itinerary, without preview limits.'''
        return self.get_itinerary_items()

class JournalEntry (models.Model):
    '''class that encapsulates data for a journal entry associated with a destination'''

    last_edited_by = models.ForeignKey(Profile, on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    last_edited_at = models.DateTimeField(auto_now=True, null=True, blank=True)
    title = models.CharField(max_length=100)
    timestamp = models.DateField(auto_now_add=True)
    text = models.TextField()
    destination = models.ForeignKey(Destination, on_delete=models.CASCADE)

    def __str__(self):
        '''return string rep of this entry'''
        return f'journal entry: {self.title} for destination {self.destination.location}'

    def get_absolute_url(self):
        return reverse('journal', args=[self.pk])

    #class methods
    def get_all_media(self):
        '''get all photos for a post'''
        media = Media.objects.filter(entry=self)
        return media

class Media (models.Model):
    ''' class for media uploads associated with a journal entry'''

    last_edited_by = models.ForeignKey(Profile, on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    last_edited_at = models.DateTimeField(auto_now=True, null=True, blank=True)
    media = models.FileField(
        upload_to='project/media/', #have it in a sep folder for organization
        validators=[FileExtensionValidator(allowed_extensions=['mp4', 'avi', 'mov', 'jpg', 'png', 'jpeg'])]
    )
    caption = models.TextField(blank=True)
    entry = models.ForeignKey(JournalEntry, on_delete=models.CASCADE)
    timestamp = models.DateField(auto_now_add=True)

    def __str__(self):
        '''return string rep of this destination'''
        return f'{self.media} for entry {self.entry.title}'

    #class methods
    def get_media_type(self):
        '''return whether this file is an image or video'''
        name = str(self.media).lower()

        if name.endswith(('.jpg', '.jpeg', '.png')):
            return 'image'
        elif name.endswith(('.mp4', '.avi', '.mov')):
            return 'video'
        return 'other'

class ItineraryItem (models.Model):
    ''' super class for types of itinerary items'''

    last_edited_by = models.ForeignKey(Profile, on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    last_edited_at = models.DateTimeField(auto_now=True, null=True, blank=True)

    latitude = models.FloatField(null=True, blank=True, validators=[MinValueValidator(-90), MaxValueValidator(90)])
    longitude = models.FloatField(null=True, blank=True, validators=[MinValueValidator(-180), MaxValueValidator(180)])
    actual_cost = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True, validators=[MinValueValidator(0)])
    amount_paid = models.DecimalField(max_digits=12, decimal_places=2, default=0, validators=[MinValueValidator(0)])

    payment_due = models.DateField(null=True, blank=True)
    cancel_by = models.DateField(null=True, blank=True)

    BOOKING_CHOICES = [('not_set', 'Not set'), ('planned', 'Planned'), ('reserved', 'Reserved, pay later'), ('confirmed', 'Booked & paid'), ('not_needed', 'No booking needed'), ('cancelled', 'Cancelled')]
    booking_status = models.CharField(max_length=15, choices=BOOKING_CHOICES, default='not_set')

    #type = models.CharField(max_length=14) #types are transportation, activity, lodging
    location = models.TextField()
    price = models.FloatField()
    notes = models.TextField(blank=True)
    website = models.URLField('Website / booking link', max_length=1000, blank=True, validators=[URLValidator(schemes=['http', 'https'])])
    destination = models.ForeignKey(Destination, on_delete=models.CASCADE)
    start_datetime = models.DateTimeField()
    end_datetime = models.DateTimeField()
    timestamp = models.DateField(auto_now_add=True)

    class Meta: #for more simplicity
        abstract = True


class Transportation(ItineraryItem):
    '''class that encapsulates data for all transportation for a destination'''
    TRAVEL_CHOICES = [('bus', 'Bus'),
        ('taxi', 'Taxi'), ('uber', 'Uber'),
        ('car', 'Car'), ('flight', 'Flight'),
        ('train', 'Train'), ('ferry', 'Ferry'),
        ('other', 'Other'), ]

    departure_airport = models.CharField('Departure airport code', max_length=3, blank=True)
    arrival_airport = models.CharField('Arrival airport code', max_length=3, blank=True)
    provider = models.CharField('Airline / operator', max_length=150, blank=True)
    service_number = models.CharField('Flight / service number', max_length=50, blank=True)
    departure_address = models.CharField(max_length=300, blank=True)
    arrival_address = models.CharField(max_length=300, blank=True)
    seat = models.CharField('Seat / carriage', max_length=50, blank=True)
    travel_class = models.CharField('Cabin / class', max_length=50, blank=True)
    departure_terminal = models.CharField(max_length=50, blank=True)
    arrival_terminal = models.CharField(max_length=50, blank=True)
    baggage = models.CharField('Baggage allowance', max_length=200, blank=True)
    lounge_notes = models.TextField(blank=True)
    boarding_instructions = models.TextField(blank=True)
    travel_type = models.CharField(max_length=20, choices=TRAVEL_CHOICES)
    final_location = models.TextField()

    def __str__(self):
        '''return string rep of this destination'''
        return f'{self.travel_type} for destination {self.destination.location} at {self.start_datetime}'

    def get_absolute_url(self):
        return reverse('transportation', args=[self.pk])

class Activity(ItineraryItem):
    '''class that encapsulates data for activities for a destination'''

    address = models.CharField(max_length=300, blank=True)

    def __str__(self):
        '''return string rep of this destination'''
        return f'activity for destination {self.destination.location} at {self.location}'

    def get_absolute_url(self):
        return reverse('activity', args=[self.pk])

class Lodging(ItineraryItem):
    '''class that encapsulates data for accommodations for a destination'''

    TYPE_CHOICES = [('hotel', 'Hotel'), ('airbnb', 'Airbnb'), ('apartment', 'Apartment'), ('hostel', 'Hostel'), ('guesthouse', 'Guesthouse'), ('resort', 'Resort'), ('camping', 'Camping'), ('other', 'Other')]
    accommodation_type = models.CharField(max_length=20, choices=TYPE_CHOICES, blank=True)

    AMENITY_CHOICES = [('wifi', 'Wi-Fi'), ('parking', 'Parking'), ('air_conditioning', 'Air conditioning'), ('kitchen', 'Kitchen'), ('laundry', 'Laundry'), ('pool', 'Pool'), ('gym', 'Gym'), ('elevator', 'Elevator'), ('luggage_storage', 'Luggage storage')]
    address = models.CharField(max_length=300, blank=True)
    late_checkout = models.BooleanField('Late check-out', default=False)
    late_checkout_time = models.TimeField('Late check-out time', null=True, blank=True)
    late_checkout_instructions = models.TextField('Late check-out instructions', blank=True)
    room_type = models.CharField(max_length=100, blank=True)
    contact_phone = models.CharField('Property phone', max_length=50, blank=True)
    contact_email = models.EmailField('Property email', blank=True)
    amenities = models.JSONField(default=list, blank=True)
    other_amenities = models.CharField('Other amenities', max_length=300, blank=True)

    def get_amenities_display(self):
        '''return the labels for the selected amenities'''
        labels = dict(self.AMENITY_CHOICES)
        return [labels.get(value, value) for value in self.amenities]


    def __str__(self):
        '''return string rep of this destination'''
        return f'accommodation for destination {self.destination.location} at {self.location}'

    def get_absolute_url(self):
        return reverse('lodging', args=[self.pk])


class PackingItem(models.Model):
    '''class that encapsulates items user wants to bring with them on the adventure'''

    TYPE_CHOICES = [('clothing', 'Clothing'),
        ('toiletries', 'Toiletries'), ('miscellaneous', 'Miscellaneous'),
        ('electronics', 'Electronics'), ('beauty', 'Beauty'),
        ('health + self care', 'Health + Self Care'), ('trip specific', 'Trip Specific'),
        ('other', 'Other'), ]

    item_type= models.CharField(max_length=20, choices=TYPE_CHOICES)
    item = models.TextField()
    isPacked = models.BooleanField(default=False)
    timestamp = models.DateTimeField(auto_now_add=True)
    notes = models.TextField(blank=True)
    adventure = models.ForeignKey(Adventure, on_delete=models.CASCADE)

    def __str__(self):
        '''return string rep of this destination'''
        return f'{self.item} for {self.adventure.title}'


class ProfileShareLink(models.Model):
    '''one permanent random sharing token per profile'''
    profile = models.OneToOneField(Profile, on_delete=models.CASCADE, related_name='share_link')
    token = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)


class FriendRequest(models.Model):
    '''one request/friendship record per pair of profiles'''
    STATUS_CHOICES = [('pending', 'Pending'), ('accepted', 'Accepted'), ('declined', 'Declined'), ('cancelled', 'Cancelled')]
    from_profile = models.ForeignKey(Profile, on_delete=models.CASCADE, related_name='sent_friend_requests')
    to_profile = models.ForeignKey(Profile, on_delete=models.CASCADE, related_name='received_friend_requests')
    pair_key = models.CharField(max_length=64, unique=True, editable=False)
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default='pending')
    updated_at = models.DateTimeField(auto_now=True)

    @staticmethod
    def get_pair_key(first, second):
        return f'{min(first.pk, second.pk)}:{max(first.pk, second.pk)}'

    def save(self, *args, **kwargs):
        if self.from_profile_id == self.to_profile_id:
            raise ValueError('You cannot send yourself a friend request.')
        self.pair_key = f'{min(self.from_profile_id, self.to_profile_id)}:{max(self.from_profile_id, self.to_profile_id)}'
        super().save(*args, **kwargs)


class AdventureInvitation(models.Model):
    '''accepting a pending invitation creates an adventure membership'''
    STATUS_CHOICES = FriendRequest.STATUS_CHOICES
    adventure = models.ForeignKey(Adventure, on_delete=models.CASCADE, related_name='invitations')
    to_profile = models.ForeignKey(Profile, on_delete=models.CASCADE, related_name='adventure_invitations')
    invited_by = models.ForeignKey(Profile, on_delete=models.SET_NULL, null=True, related_name='sent_adventure_invitations')
    role = models.CharField(max_length=10, choices=AdventureMember.ROLE_CHOICES, default='viewer')
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default='pending')
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['adventure', 'to_profile'], name='unique_adventure_invitation')]

class AdventureChange(models.Model):
    '''record edits so members can see what changed'''

    adventure = models.ForeignKey(Adventure, on_delete=models.CASCADE, related_name='changes')
    edited_by = models.ForeignKey(Profile, on_delete=models.SET_NULL, null=True, related_name='+')
    editor_name = models.CharField(max_length=150)
    timestamp = models.DateTimeField(auto_now_add=True)

    object_type = models.CharField(max_length=30)
    object_id = models.PositiveBigIntegerField()
    object_name = models.TextField()
    action = models.CharField(max_length=10, default='edited')

    before = models.JSONField(default=dict)
    after = models.JSONField(default=dict)

    class Meta:
        ordering = ['-timestamp', '-pk']

class PlanningTask(models.Model):
    '''a task to finish before or during a trip'''
    task = models.CharField(max_length=200)
    isCompleted = models.BooleanField(default=False)
    timestamp = models.DateTimeField(auto_now_add=True)
    isHighPriority = models.BooleanField(default=False)

    class Meta:
        abstract = True
        ordering = ['isCompleted', 'timestamp', 'pk']

    def __str__(self):
        return self.task

class AdventureTask(PlanningTask):
    adventure = models.ForeignKey(Adventure, on_delete=models.CASCADE, related_name='tasks')

class DestinationTask(PlanningTask):
    destination = models.ForeignKey(Destination, on_delete=models.CASCADE, related_name='tasks')


BUDGET_CATEGORIES = [('transportation', 'Transportation'), ('lodging', 'Accommodations'), ('activity', 'Activities'), ('food', 'Food & drinks'), ('shopping', 'Shopping'), ('other', 'Other')]

class BudgetExpense(models.Model):
    '''extra costs that are not already represented by an itinerary item'''
    adventure = models.ForeignKey(Adventure, on_delete=models.CASCADE, related_name='extra_expenses')
    title = models.CharField(max_length=150)
    category = models.CharField(max_length=20, choices=BUDGET_CATEGORIES, default='other')
    planned_cost = models.DecimalField(max_digits=12, decimal_places=2, validators=[MinValueValidator(0)])
    actual_cost = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True, validators=[MinValueValidator(0)])
    amount_paid = models.DecimalField(max_digits=12, decimal_places=2, default=0, validators=[MinValueValidator(0)])
    notes = models.TextField(blank=True)

class BudgetTarget(models.Model):
    '''a category allowance within the adventure budget'''
    adventure = models.ForeignKey(Adventure, on_delete=models.CASCADE, related_name='budget_targets')
    category = models.CharField(max_length=20, choices=BUDGET_CATEGORIES)
    amount = models.DecimalField(max_digits=12, decimal_places=2, validators=[MinValueValidator(0)])
    class Meta:
        constraints = [models.UniqueConstraint(fields=['adventure', 'category'], name='unique_adventure_budget_category')]


class PackingTemplate(models.Model):
    '''A personal reusable checklist; packed states are never copied.'''
    profile = models.ForeignKey(Profile, on_delete=models.CASCADE, related_name='packing_templates')
    name = models.CharField(max_length=100)
    items = models.JSONField(default=list)

    class Meta:
        ordering = ['name', 'pk']


class TravelProgram(models.Model):
    '''Private frequent-traveler or lounge details belonging to one profile.'''
    PROGRAM_TYPES = [('airline', 'Airline / frequent flyer'), ('rail', 'Rail membership'), ('lounge', 'Lounge access')]
    profile = models.ForeignKey(Profile, on_delete=models.CASCADE, related_name='travel_programs')
    kind = models.CharField(max_length=10, choices=PROGRAM_TYPES, default='airline')
    name = models.CharField(max_length=100)
    member_number = models.CharField(max_length=100, blank=True)
    status = models.CharField(max_length=100, blank=True)
    benefits = models.TextField(blank=True)
    expires = models.DateField(null=True, blank=True)

    class Meta:
        ordering = ['kind', 'name', 'pk']


class BookingReminderDelivery(models.Model):
    '''Track delivered deadline reminders and short-lived send claims.'''
    profile = models.ForeignKey(Profile, on_delete=models.CASCADE, related_name='booking_reminder_deliveries')
    adventure = models.ForeignKey(Adventure, on_delete=models.CASCADE)
    object_type = models.CharField(max_length=20)
    object_id = models.PositiveBigIntegerField()
    deadline_type = models.CharField(max_length=20)
    deadline_date = models.DateField()
    stage = models.CharField(max_length=10)
    sent_at = models.DateTimeField(null=True, blank=True)
    locked_until = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['profile','object_type','object_id','deadline_type','deadline_date','stage'], name='unique_booking_deadline_reminder')]
