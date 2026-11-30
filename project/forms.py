# File: forms.py
# Author: Leigh Brown (ljbrown4@bu.edu), 4/15/2026
# Description: create forms and their fields 

from django import forms
from .models import *
from django.core.exceptions import ValidationError #looked up online how to raise errors for incorrect date input

#adventure forms
class CreateAdventureForm(forms.ModelForm):
    '''a form to add an adventure to the database'''

    trip_type = forms.ChoiceField(label='Trip setup', choices=[('multi_stop', 'Multiple destinations — add my first stop next'), ('one_stop', 'One stop — use the adventure name and dates')], initial='multi_stop')

    class Meta:
        '''assoc thsi form with adventure model from the database'''
        model = Adventure
        fields = ['title', 'start_date', 'end_date', 'budget', 'cover_image', 'isCompleted']
        widgets = { #looked up online how to get the calendar for this
            'start_date': forms.DateInput(format='%Y-%m-%d', attrs={'type': 'date'}),
            'end_date': forms.DateInput(format='%Y-%m-%d', attrs={'type': 'date'}),
        }
        labels = {
            'isCompleted': 'Adventure Completed',
        }

    def clean(self):
        cleaned_data = super().clean()

        start = cleaned_data.get('start_date')
        end = cleaned_data.get('end_date')

        if start and end and end < start:
            raise ValidationError("End date cannot be before start date.")

        return cleaned_data

class UpdateAdventureForm(forms.ModelForm):
    '''a form to add an adventure to the database'''

    class Meta:
        '''assoc thsi form with adventure model from the database'''
        model = Adventure
        fields = ['title', 'start_date', 'end_date', 'budget', 'cover_image', 'isCompleted']
        widgets = {
            'start_date': forms.DateInput(format='%Y-%m-%d', attrs={'type': 'date'}),
            'end_date': forms.DateInput(format='%Y-%m-%d', attrs={'type': 'date'}),
        }
        labels = {
            'isCompleted': 'Adventure Completed',
        }

    def clean(self):
            cleaned_data = super().clean()

            start = cleaned_data.get('start_date')
            end = cleaned_data.get('end_date')

            if start and end and end < start:
                raise ValidationError("End date cannot be before start date.")

            return cleaned_data


#profile forms
class UpdateProfileForm(forms.ModelForm):
    '''form to update fields in an already created profile'''

    class Meta:
        '''assoc this form with profile model from database'''
        model = Profile
        fields = ['display_name', 'cover_image', 'profile_image', 'bio_text']

class CreateProfileForm(forms.ModelForm):
    '''form to handle profile creation'''

    class Meta:
        model = Profile
        fields = ['display_name', 'bio_text', 'profile_image', 'cover_image']
        widgets = {'display_name': forms.TextInput(), 'bio_text': forms.Textarea(attrs={'rows': 3})}


#destination forms


class CreateDestinationForm(forms.ModelForm):
    '''a form to add a destination to the database'''

    class Meta:
        '''assoc thsi form with destination model from the database'''
        model = Destination
        fields = ['location', 'arrival_date', 'departure_date', 'cover_image']
        widgets = {
            'location': forms.TextInput(),
            'arrival_date': forms.DateInput(format='%Y-%m-%d', attrs={'type': 'date'}),
            'departure_date': forms.DateInput(format='%Y-%m-%d', attrs={'type': 'date'}),
        }

    def clean(self):
        cleaned_data = super().clean()

        arrival = cleaned_data.get('arrival_date')
        departure = cleaned_data.get('departure_date')

        if arrival and departure and departure < arrival:
            self.add_error('departure_date', "Departure date cannot be before arrival date.")

        return cleaned_data

class UpdateDestinationForm(forms.ModelForm):
    '''a form to update an existing destination in the database'''

    class Meta:
        '''assoc thsi form with destination model from the database'''
        model = Destination
        fields = ['location', 'arrival_date', 'departure_date', 'cover_image', 'isCompleted']
        widgets = {
            'location': forms.TextInput(),
            'arrival_date': forms.DateInput(format='%Y-%m-%d', attrs={'type': 'date'}),
            'departure_date': forms.DateInput(format='%Y-%m-%d', attrs={'type': 'date'}),
        }

    def clean(self):
        cleaned_data = super().clean()

        arrival = cleaned_data.get('arrival_date')
        departure = cleaned_data.get('departure_date')

        if arrival and departure and departure < arrival:
            self.add_error('departure_date', "Departure date cannot be before arrival date.")

        return cleaned_data

#journal entry forms
class CreateJournalForm(forms.ModelForm):
    '''a form to add an entry to the database'''

    class Meta:
        '''assoc thsi form with journalentry model from the database'''
        model = JournalEntry
        fields = ['title', 'text']

class UpdateJournalForm(forms.ModelForm):
    '''a form to update an existing entry in the database'''

    class Meta:
        '''assoc thsi form with journalentry model from the database'''
        model = JournalEntry
        fields = ['title', 'text']

#media forms
class CreateMediaForm(forms.ModelForm):
    '''form to handle media creation'''

    class Meta:
        model = Media
        fields = ['media', 'caption']

#transportation forms
class CreateTransportationForm(forms.ModelForm):
    '''a form to add a transportation to the database'''

    class Meta:
        '''assoc thsi form with transportation model from the database'''
        model = Transportation
        fields = ['location', 'final_location', 'price', 'notes', 'start_datetime', 'end_datetime', 'travel_type', 'website']
        labels = {
            'location': 'Departure location',
            'final_location': 'Arrival location',
            'start_datetime': 'Departure time',
            'end_datetime': 'Arrival time',
        }
        widgets = {
            'start_datetime': forms.DateTimeInput(attrs={'type': 'datetime-local'}),
            'end_datetime': forms.DateTimeInput(attrs={'type': 'datetime-local'}),
        }

    def clean(self):
        cleaned_data = super().clean()

        start = cleaned_data.get('start_datetime')
        end = cleaned_data.get('start_datetime')

        if start and end and end < start:
            raise ValidationError("Departrure date cannot be before arrival date.")

        return cleaned_data

class UpdateTransportationForm(forms.ModelForm):
    '''a form to update an existing transportation in the database'''

    class Meta:
        '''assoc thsi form with transportation model from the database'''
        model = Transportation
        fields = ['location', 'price', 'notes', 'start_datetime', 'end_datetime', 'travel_type', 'final_location', 'website']
        labels = {
            'location': 'Departure location',
            'final_location': 'Arrival location',
            'start_datetime': 'Departure time',
            'end_datetime': 'Arrival time',
        }
        widgets = {
            'start_datetime': forms.DateTimeInput(attrs={'type': 'datetime-local'}),
            'end_datetime': forms.DateTimeInput(attrs={'type': 'datetime-local'}),
        }

    def clean(self):
        cleaned_data = super().clean()

        start = cleaned_data.get('start_datetime')
        end = cleaned_data.get('start_datetime')

        if start and end and end < start:
            raise ValidationError("Departrure date cannot be before arrival date.")

        return cleaned_data

    
class CreateLodgingForm(forms.ModelForm):
    '''a form to add a lodging to the database'''

    class Meta:
        '''assoc this form with lodging model from the database'''
        model = Lodging
        fields = ['location', 'price', 'notes', 'start_datetime', 'end_datetime', 'website']
        labels = {
            'start_datetime': 'Start date',
            'end_datetime': 'End date',
        }
        widgets = {
            'start_datetime': forms.DateTimeInput(attrs={'type': 'datetime-local'}),
            'end_datetime': forms.DateTimeInput(attrs={'type': 'datetime-local'}),
        }

    def clean(self):
            cleaned_data = super().clean()

            start = cleaned_data.get('start_datetime')
            end = cleaned_data.get('start_datetime')

            if start and end and end < start:
                raise ValidationError("Departrure date cannot be before arrival date.")

            return cleaned_data

class UpdateLodgingForm(forms.ModelForm):
    '''a form to update an existing lodging in the database'''

    class Meta:
        '''assoc thsi form with lodging model from the database'''
        model = Lodging
        fields = ['location', 'price', 'notes', 'start_datetime', 'end_datetime', 'website']
        labels = {
            'start_datetime': 'Start date',
            'end_datetime': 'End date',
        }
        widgets = {
            'start_datetime': forms.DateTimeInput(attrs={'type': 'datetime-local'}),
            'end_datetime': forms.DateTimeInput(attrs={'type': 'datetime-local'}),
        }

    def clean(self):
            cleaned_data = super().clean()

            start = cleaned_data.get('start_datetime')
            end = cleaned_data.get('start_datetime')

            if start and end and end < start:
                raise ValidationError("Departrure date cannot be before arrival date.")

            return cleaned_data


class CreateActivityForm(forms.ModelForm):
    '''a form to add a transportation to the database'''

    class Meta:
        '''assoc thsi form with Activity model from the database'''
        model = Activity
        fields = ['location', 'price', 'notes', 'start_datetime', 'end_datetime', 'website']
        labels = {
            'start_datetime': 'Start date/time',
            'end_datetime': 'End date/time',
            'location': 'activity',
        }
        widgets = {
            'start_datetime': forms.DateTimeInput(attrs={'type': 'datetime-local'}),
            'end_datetime': forms.DateTimeInput(attrs={'type': 'datetime-local'}),
        }

    def clean(self):
            cleaned_data = super().clean()

            start = cleaned_data.get('start_datetime')
            end = cleaned_data.get('start_datetime')

            if start and end and end < start:
                raise ValidationError("Departrure date cannot be before arrival date.")

            return cleaned_data

class UpdateActivityForm(forms.ModelForm):
    '''a form to update an existing transportation in the database'''

    class Meta:
        '''assoc thsi form with Activity model from the database'''
        model = Activity
        fields = ['location', 'price', 'notes', 'start_datetime', 'end_datetime', 'website']
        labels = {
            'start_datetime': 'Start date/time',
            'end_datetime': 'End date/time',
            'location': 'activity',
        }
        widgets = {
            'start_datetime': forms.DateTimeInput(attrs={'type': 'datetime-local'}),
            'end_datetime': forms.DateTimeInput(attrs={'type': 'datetime-local'}),
        }
        
    def clean(self):
            cleaned_data = super().clean()

            start = cleaned_data.get('start_datetime')
            end = cleaned_data.get('start_datetime')

            if start and end and end < start:
                raise ValidationError("Departrure date cannot be before arrival date.")

            return cleaned_data

#packing forms
class CreatePackingForm(forms.ModelForm):
    '''a form to add an entry to the database'''

    class Meta:
        '''assoc thsi form with journalentry model from the database'''
        model = PackingItem
        fields = ['item_type', 'item', 'notes']

class UpdatePackingForm(forms.ModelForm):
    '''a form to update an existing entry in the database'''

    class Meta:
        '''assoc thsi form with journalentry model from the database'''
        model = PackingItem
        fields = ['item_type', 'item', 'notes', 'isPacked']


class AdventureInvitationForm(forms.Form):
    """only accepted friends can receive an adventure invitation"""
    friend = forms.ModelChoiceField(queryset=Profile.objects.none())
    role = forms.ChoiceField(choices=AdventureMember.ROLE_CHOICES, initial='viewer')

    def __init__(self, profile, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['friend'].queryset = profile.get_friends()
        self.fields['friend'].label_from_instance = lambda item: f'{item.display_name or item.user.username} (@{item.user.username})'




class PlanningNotesForm(forms.Form):
    notes = forms.CharField(required=False, widget=forms.Textarea(attrs={'rows': 5}), label='Planning notes')


class PlanningTaskForm(forms.Form):
    task = forms.CharField(max_length=200, label='New task', widget=forms.TextInput(attrs={'placeholder': 'Find a hotel, compare flights, book tickets…'}))



# Signup and account recovery
from django.contrib.auth.forms import UserCreationForm, PasswordResetForm
from django.utils import timezone
from datetime import timedelta


class CreateLoginForm(UserCreationForm):
    email = forms.EmailField(label='Recovery email', max_length=254, help_text='We’ll send a link to verify this address. You’ll still log in with your username.')

    class Meta(UserCreationForm.Meta):
        fields = ['username', 'email']

    def clean_email(self):
        email = self.cleaned_data['email'].strip().lower()
        if Profile.objects.filter(recovery_email__iexact=email).exists():
            raise ValidationError('This email is already being used for account recovery. Try the forgot-password link instead.')
        return email

    def save(self, commit=True):
        user = super().save(commit=False)
        # Only copy the email onto User after the address is verified.
        user.email = ''
        if commit: user.save()
        return user


class RecoveryEmailForm(forms.Form):
    email = forms.EmailField(label='Recovery email', max_length=254)
    current_password = forms.CharField(label='Current password', widget=forms.PasswordInput(attrs={'autocomplete': 'current-password'}))

    def __init__(self, *args, profile, **kwargs):
        self.profile = profile
        super().__init__(*args, **kwargs)

    def clean_email(self):
        email = self.cleaned_data['email'].strip().lower()
        if Profile.objects.filter(recovery_email__iexact=email).exclude(pk=self.profile.pk).exists():
            raise ValidationError('This email is already being used by another account.')
        return email

    def clean_current_password(self):
        password = self.cleaned_data['current_password']
        if not self.profile.user.check_password(password): raise ValidationError('Your current password is incorrect.')
        return password


class RecoveryPasswordResetForm(PasswordResetForm):
    def get_users(self, email):
        # Only verified Adventure Archive addresses can recover these accounts.
        profiles = Profile.objects.filter(recovery_email__iexact=email.strip()).select_related('user')
        now = timezone.now()
        for profile in profiles:
            user = profile.user
            if not user.is_active or not user.has_usable_password(): continue
            if user.email.lower() != profile.recovery_email.lower(): continue
            # Persist the cooldown so repeated requests do not send repeated emails.
            sent = Profile.objects.filter(pk=profile.pk).filter(Q(reset_email_sent_at__isnull=True) | Q(reset_email_sent_at__lt=now - timedelta(seconds=60))).update(reset_email_sent_at=now)
            if sent: yield user
