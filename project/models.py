# File: models.py
# Author: Leigh Brown (ljbrown4@bu.edu), 4/15/2026
# Description: create models and their attributes 

from django.db import models
import uuid
from django.urls import reverse
from django.db.models import Q 
from django.contrib.auth.models import User #for authentication
from django.core.validators import URLValidator, FileExtensionValidator #googled this
# Create your models here.

class Profile(models.Model): 
    ''' Class that encapsulates data for user profiles'''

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
        """get adventures owned by or shared with this profile"""
        return Adventure.objects.filter(Q(profile=self) | Q(members__profile=self, members__role__in=['editor', 'viewer'])).distinct().order_by('-date_created')

    def get_friends(self):
        """profiles with an accepted friend request in either direction"""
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
        """owners are kept in adventure.profile, not duplicated as members"""
        if self.profile_id == profile.pk: return 'owner'
        return self.members.filter(profile=profile, role__in=['editor', 'viewer']).values_list('role', flat=True).first()

    def can_view(self, profile):
        return self.get_role(profile) in ['owner', 'editor', 'viewer']

    def can_edit(self, profile):
        return self.get_role(profile) in ['owner', 'editor']

    def can_manage_members(self, profile):
        return self.profile_id == profile.pk


class AdventureMember(models.Model):
    """a profile with access to someone else's adventure"""
    ROLE_CHOICES = [('viewer', 'Viewer'), ('editor', 'Editor')]
    adventure = models.ForeignKey(Adventure, on_delete=models.CASCADE, related_name='members')
    profile = models.ForeignKey(Profile, on_delete=models.CASCADE, related_name='adventure_memberships')
    role = models.CharField(max_length=10, choices=ROLE_CHOICES, default='viewer')
    added_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['adventure', 'profile'], name='unique_adventure_member')]

    def __str__(self):
        return f'{self.profile.user.username} - {self.adventure.title} ({self.role})'


class Destination (models.Model):
    '''class that encapsulates data for the destinations a user goes to during their trip'''
    notes = models.TextField(blank=True)
    location = models.TextField()
    timestamp = models.DateTimeField(auto_now_add=True)
    arrival_date = models.DateField()
    departure_date = models.DateField()
    isCompleted = models.BooleanField(default=False)
    cover_image = models.ImageField(blank=True) #users can add a cover image to display with the destination on the adventure dashboard
    adventure = models.ForeignKey(Adventure, on_delete=models.CASCADE) #fk to adventure it is during
    last_edited_by = models.ForeignKey(Profile, on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    last_edited_at = models.DateTimeField(null=True, blank=True)
    
    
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
        """Return the full destination itinerary, without preview limits."""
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

    travel_type = models.CharField(max_length=20, choices=TRAVEL_CHOICES)
    final_location = models.TextField()

    def __str__(self):
        '''return string rep of this destination'''
        return f'{self.travel_type} for destination {self.destination.location} at {self.start_datetime}'
    
    def get_absolute_url(self):
        return reverse('transportation', args=[self.pk])
    
class Activity(ItineraryItem):
    '''class that encapsulates data for activities for a destination'''

    def __str__(self):
        '''return string rep of this destination'''
        return f'activity for destination {self.destination.location} at {self.location}'
    
    def get_absolute_url(self):
        return reverse('activity', args=[self.pk])

class Lodging(ItineraryItem):
    '''class that encapsulates data for activities for a destination'''

    def __str__(self):
        '''return string rep of this destination'''
        return f'lodging for destination {self.destination.location} at {self.location}'
    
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
    """one permanent random sharing token per profile"""
    profile = models.OneToOneField(Profile, on_delete=models.CASCADE, related_name='share_link')
    token = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)


class FriendRequest(models.Model):
    """one request/friendship record per pair of profiles"""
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
        if self.from_profile_id == self.to_profile_id: raise ValueError('You cannot send yourself a friend request.')
        self.pair_key = f'{min(self.from_profile_id, self.to_profile_id)}:{max(self.from_profile_id, self.to_profile_id)}'
        super().save(*args, **kwargs)


class AdventureInvitation(models.Model):
    """accepting a pending invitation creates an adventure membership"""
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
    """record edits so members can see what changed"""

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
    """a task to finish before or during a trip"""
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
