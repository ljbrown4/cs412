# File: forms.py
# Author: Leigh Brown (ljbrown4@bu.edu), 4/15/2026
# Description: create forms and their fields

from decimal import Decimal
from django import forms
from .models import *
from django.core.exceptions import ValidationError #looked up online how to raise errors for incorrect date input

from django.contrib.auth.forms import AuthenticationForm, UserCreationForm, PasswordResetForm
from django.utils import timezone
from datetime import timedelta

#adventure forms
class MapMoneyValidationMixin:
    '''validate optional map pins and payment values on trip forms'''
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if 'amount_paid' in self.fields:
            self.fields['amount_paid'].required = False
        for name, label in [('payment_due', 'Pay-later deadline'), ('cancel_by', 'Free cancellation deadline')]:
            if name in self.fields:
                self.fields[name].label = label
                self.fields[name].widget = forms.DateInput(format='%Y-%m-%d', attrs={'type':'date'})
        if not self.is_bound and 'price' in self.fields and getattr(self.instance, 'actual_cost', None) is not None:
            self.initial['price'] = self.instance.actual_cost
        if not self.is_bound and 'amount_paid' in self.fields and getattr(self.instance, 'booking_status', '') == 'confirmed':
            self.initial['amount_paid'] = 0
        for name in ['latitude', 'longitude']:
            if name in self.fields:
                self.fields[name].widget = forms.HiddenInput()

    def clean(self):
        cleaned = super().clean()
        lat, lng = cleaned.get('latitude'), cleaned.get('longitude')
        if (lat is None) != (lng is None):
            self.add_error('latitude', 'Choose a complete map location, or clear the pin.')
        if 'amount_paid' in self.fields and cleaned.get('amount_paid') is None:
            cleaned['amount_paid'] = Decimal(str(getattr(self.instance, 'amount_paid', 0) or 0)).quantize(Decimal('0.01'))
        price = cleaned.get('price')
        if price is not None and hasattr(self.instance, 'actual_cost'):
            self.instance.actual_cost = None
        if cleaned.get('booking_status') == 'confirmed' and cleaned.get('price') is not None:
            cleaned['amount_paid'] = Decimal(str(cleaned['price'])).quantize(Decimal('0.01'))
        paid = cleaned.get('amount_paid')
        if price is not None and price < 0:
            self.add_error('price', 'Price cannot be negative.')
        if paid is not None and price is not None and paid > price:
            self.add_error('amount_paid', 'Paid cannot exceed the price.')
        for name in ['departure_airport', 'arrival_airport']:
            if name in cleaned:
                value = cleaned[name].strip().upper()
                if value and (len(value) != 3 or not value.isascii() or not value.isalpha()):
                    self.add_error(name, 'Use a 3-letter airport code, such as BOS.')
                cleaned[name] = value
        return cleaned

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
            self.add_error('end_date', 'End date cannot be before start date.')
            return cleaned_data

        budget = cleaned_data.get('budget')
        if budget is not None and self.instance.pk:
            total = sum(self.instance.budget_targets.values_list('amount', flat=True), Decimal(0))
            if total > budget:
                self.add_error('budget', 'Category limits exceed this budget. Reduce the limits first.')

        # Existing destinations must still fit within the new adventure dates.
        if self.instance.pk:
            destinations = Destination.objects.filter(adventure=self.instance)
            if start and destinations.filter(arrival_date__lt=start).exists():
                self.add_error('start_date', 'An existing destination starts before this date. Update its dates first.')
            if end and destinations.filter(departure_date__gt=end).exists():
                self.add_error('end_date', 'An existing destination ends after this date. Update its dates first.')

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
class CreateDestinationForm(MapMoneyValidationMixin, forms.ModelForm):
    '''a form to add a destination to the database'''

    class Meta:
        '''assoc thsi form with destination model from the database'''
        model = Destination
        fields = ['location', 'city', 'region', 'country', 'arrival_date', 'departure_date', 'cover_image', 'latitude', 'longitude']
        labels = {'location': 'Destination name'}
        help_texts = {'city': 'Optional. Used to count cities visited on your profile.', 'region': 'Use the state or region to distinguish cities with the same name.', 'country': 'Optional. Used to count countries visited on your profile.'}
        widgets = {
            'location': forms.TextInput(),
            'city': forms.TextInput(attrs={'placeholder': 'Boston'}),
            'region': forms.TextInput(attrs={'placeholder': 'Massachusetts'}),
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

class UpdateDestinationForm(MapMoneyValidationMixin, forms.ModelForm):
    '''a form to update an existing destination in the database'''

    class Meta:
        '''assoc thsi form with destination model from the database'''
        model = Destination
        fields = ['location', 'city', 'region', 'country', 'arrival_date', 'departure_date', 'cover_image', 'isCompleted', 'latitude', 'longitude']
        labels = {'location': 'Destination name'}
        help_texts = {'city': 'Optional. Used to count cities visited on your profile.', 'region': 'Use the state or region to distinguish cities with the same name.', 'country': 'Optional. Used to count countries visited on your profile.'}
        widgets = {
            'location': forms.TextInput(),
            'city': forms.TextInput(attrs={'placeholder': 'Boston'}),
            'region': forms.TextInput(attrs={'placeholder': 'Massachusetts'}),
            'arrival_date': forms.DateInput(format='%Y-%m-%d', attrs={'type': 'date'}),
            'departure_date': forms.DateInput(format='%Y-%m-%d', attrs={'type': 'date'}),
        }

    def clean(self):
        cleaned_data = super().clean()
        arrival = cleaned_data.get('arrival_date')
        departure = cleaned_data.get('departure_date')

        if arrival and departure and departure < arrival:
            self.add_error('departure_date', 'Departure date cannot be before arrival date.')
            return cleaned_data

        # Check all existing transportation, accommodations, and activities.
        if self.instance.pk:
            items = self.instance.get_itinerary_items()
            if arrival and any(item.start_datetime.date() < arrival for item in items):
                self.add_error('arrival_date', 'An existing itinerary item starts before this date. Update its dates first.')
            if departure and any(item.end_datetime.date() > departure for item in items):
                self.add_error('departure_date', 'An existing itinerary item ends after this date. Update its dates first.')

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
class CreateTransportationForm(MapMoneyValidationMixin, forms.ModelForm):
    '''a form to add a transportation to the database'''

    class Meta:
        '''assoc thsi form with transportation model from the database'''
        model = Transportation
        fields = ['location', 'final_location', 'price', 'notes', 'start_datetime', 'end_datetime', 'travel_type', 'website', 'booking_status', 'payment_due', 'cancel_by', 'provider', 'service_number', 'departure_address', 'arrival_address', 'seat', 'travel_class', 'departure_terminal', 'arrival_terminal', 'baggage', 'lounge_notes', 'boarding_instructions', 'latitude', 'longitude' , 'amount_paid' , 'departure_airport', 'arrival_airport']
        labels = {
            'location': 'Departure location',
            'final_location': 'Arrival location',
            'start_datetime': 'Departure time',
            'end_datetime': 'Arrival time',
        }
        widgets = {
            'notes': forms.Textarea(attrs={'rows': 3, 'placeholder': 'Anything useful to remember…'}),
            'website': forms.URLInput(attrs={'placeholder': 'https://…'}),
            'provider': forms.TextInput(attrs={'placeholder': 'e.g. Eurostar'}),
            'service_number': forms.TextInput(attrs={'placeholder': 'e.g. 9310'}),
            'location': forms.TextInput(attrs={'placeholder': 'e.g. Amsterdam Centraal'}),
            'final_location': forms.TextInput(attrs={'placeholder': 'e.g. Bruxelles-Midi'}),
            'departure_address': forms.TextInput(attrs={'placeholder': 'Street address or airport address'}),
            'arrival_address': forms.TextInput(attrs={'placeholder': 'Street address or airport address'}),
            'seat': forms.TextInput(attrs={'placeholder': 'e.g. Car 4 · Seat 32'}),
            'travel_class': forms.TextInput(attrs={'placeholder': 'e.g. Standard'}),
            'baggage': forms.TextInput(attrs={'placeholder': 'e.g. 1 suitcase + 1 small bag'}),
            'departure_terminal': forms.TextInput(attrs={'placeholder': 'e.g. Terminal 2'}),
            'arrival_terminal': forms.TextInput(attrs={'placeholder': 'e.g. Terminal 1'}),
            'boarding_instructions': forms.Textarea(attrs={'rows': 2}),
            'lounge_notes': forms.Textarea(attrs={'rows': 2}),
            'start_datetime': forms.DateTimeInput(attrs={'type': 'datetime-local'}),
            'end_datetime': forms.DateTimeInput(attrs={'type': 'datetime-local'}),
        }

    def clean(self):
        cleaned_data = super().clean()

        start = cleaned_data.get('start_datetime')
        end = cleaned_data.get('end_datetime')

        if start and end and end < start:
            raise ValidationError("End date and time cannot be before start date and time.")

        if cleaned_data.get('travel_type') != 'flight':
            for field in ['departure_terminal', 'arrival_terminal', 'lounge_notes']:
                cleaned_data[field] = ''
        if cleaned_data.get('travel_type') not in ['flight', 'train', 'bus', 'ferry']:
            cleaned_data['seat'] = ''
            cleaned_data['travel_class'] = ''

        return cleaned_data

class UpdateTransportationForm(MapMoneyValidationMixin, forms.ModelForm):
    '''a form to update an existing transportation in the database'''

    class Meta:
        '''assoc thsi form with transportation model from the database'''
        model = Transportation
        fields = ['location', 'price', 'notes', 'start_datetime', 'end_datetime', 'travel_type', 'final_location', 'website', 'booking_status', 'payment_due', 'cancel_by', 'provider', 'service_number', 'departure_address', 'arrival_address', 'seat', 'travel_class', 'departure_terminal', 'arrival_terminal', 'baggage', 'lounge_notes', 'boarding_instructions', 'latitude', 'longitude' , 'amount_paid' , 'departure_airport', 'arrival_airport']
        labels = {
            'location': 'Departure location',
            'final_location': 'Arrival location',
            'start_datetime': 'Departure time',
            'end_datetime': 'Arrival time',
        }
        widgets = {
            'notes': forms.Textarea(attrs={'rows': 3, 'placeholder': 'Anything useful to remember…'}),
            'website': forms.URLInput(attrs={'placeholder': 'https://…'}),
            'provider': forms.TextInput(attrs={'placeholder': 'e.g. Eurostar'}),
            'service_number': forms.TextInput(attrs={'placeholder': 'e.g. 9310'}),
            'location': forms.TextInput(attrs={'placeholder': 'e.g. Amsterdam Centraal'}),
            'final_location': forms.TextInput(attrs={'placeholder': 'e.g. Bruxelles-Midi'}),
            'departure_address': forms.TextInput(attrs={'placeholder': 'Street address or airport address'}),
            'arrival_address': forms.TextInput(attrs={'placeholder': 'Street address or airport address'}),
            'seat': forms.TextInput(attrs={'placeholder': 'e.g. Car 4 · Seat 32'}),
            'travel_class': forms.TextInput(attrs={'placeholder': 'e.g. Standard'}),
            'baggage': forms.TextInput(attrs={'placeholder': 'e.g. 1 suitcase + 1 small bag'}),
            'departure_terminal': forms.TextInput(attrs={'placeholder': 'e.g. Terminal 2'}),
            'arrival_terminal': forms.TextInput(attrs={'placeholder': 'e.g. Terminal 1'}),
            'boarding_instructions': forms.Textarea(attrs={'rows': 2}),
            'lounge_notes': forms.Textarea(attrs={'rows': 2}),
            'start_datetime': forms.DateTimeInput(attrs={'type': 'datetime-local'}),
            'end_datetime': forms.DateTimeInput(attrs={'type': 'datetime-local'}),
        }

    def clean(self):
        cleaned_data = super().clean()

        start = cleaned_data.get('start_datetime')
        end = cleaned_data.get('end_datetime')

        if start and end and end < start:
            raise ValidationError("End date and time cannot be before start date and time.")

        if cleaned_data.get('travel_type') != 'flight':
            for field in ['departure_terminal', 'arrival_terminal', 'lounge_notes']:
                cleaned_data[field] = ''
        if cleaned_data.get('travel_type') not in ['flight', 'train', 'bus', 'ferry']:
            cleaned_data['seat'] = ''
            cleaned_data['travel_class'] = ''

        return cleaned_data


class CreateLodgingForm(MapMoneyValidationMixin, forms.ModelForm):
    '''a form to add a lodging to the database'''

    amenities = forms.MultipleChoiceField(choices=Lodging.AMENITY_CHOICES, required=False, widget=forms.CheckboxSelectMultiple)

    class Meta:
        '''assoc this form with lodging model from the database'''
        model = Lodging
        fields = ['location', 'price', 'notes', 'start_datetime', 'end_datetime', 'website', 'booking_status', 'payment_due', 'cancel_by', 'address', 'accommodation_type', 'late_checkout', 'late_checkout_time', 'late_checkout_instructions', 'room_type', 'contact_phone', 'contact_email', 'amenities', 'other_amenities', 'latitude', 'longitude' , 'amount_paid']
        labels = {
            'start_datetime': 'Check-in',
            'end_datetime': 'Check-out',
        }
        widgets = {
            'notes': forms.Textarea(attrs={'rows': 3, 'placeholder': 'Anything useful to remember…'}),
            'website': forms.URLInput(attrs={'placeholder': 'https://…'}),
            'location': forms.TextInput(attrs={'placeholder': 'e.g. Canal House Hotel'}),
            'address': forms.TextInput(attrs={'placeholder': 'Street address, city'}),
            'other_amenities': forms.TextInput(attrs={'placeholder': 'e.g. Rooftop terrace, bike rental'}),
            'late_checkout_time': forms.TimeInput(format='%H:%M', attrs={'type': 'time'}),
            'late_checkout_instructions': forms.Textarea(attrs={'rows': 2}),
            'start_datetime': forms.DateTimeInput(attrs={'type': 'datetime-local'}),
            'end_datetime': forms.DateTimeInput(attrs={'type': 'datetime-local'}),
        }

    def clean(self):
            cleaned_data = super().clean()

            start = cleaned_data.get('start_datetime')
            end = cleaned_data.get('end_datetime')

            if start and end and end < start:
                raise ValidationError("End date and time cannot be before start date and time.")

            if not cleaned_data.get('late_checkout'):
                cleaned_data['late_checkout_time'] = None
                cleaned_data['late_checkout_instructions'] = ''

            return cleaned_data

class UpdateLodgingForm(MapMoneyValidationMixin, forms.ModelForm):
    '''a form to update an existing lodging in the database'''

    amenities = forms.MultipleChoiceField(choices=Lodging.AMENITY_CHOICES, required=False, widget=forms.CheckboxSelectMultiple)

    class Meta:
        '''assoc thsi form with lodging model from the database'''
        model = Lodging
        fields = ['location', 'price', 'notes', 'start_datetime', 'end_datetime', 'website', 'booking_status', 'payment_due', 'cancel_by', 'address', 'accommodation_type', 'late_checkout', 'late_checkout_time', 'late_checkout_instructions', 'room_type', 'contact_phone', 'contact_email', 'amenities', 'other_amenities', 'latitude', 'longitude' , 'amount_paid']
        labels = {
            'start_datetime': 'Check-in',
            'end_datetime': 'Check-out',
        }
        widgets = {
            'notes': forms.Textarea(attrs={'rows': 3, 'placeholder': 'Anything useful to remember…'}),
            'website': forms.URLInput(attrs={'placeholder': 'https://…'}),
            'location': forms.TextInput(attrs={'placeholder': 'e.g. Canal House Hotel'}),
            'address': forms.TextInput(attrs={'placeholder': 'Street address, city'}),
            'other_amenities': forms.TextInput(attrs={'placeholder': 'e.g. Rooftop terrace, bike rental'}),
            'late_checkout_time': forms.TimeInput(format='%H:%M', attrs={'type': 'time'}),
            'late_checkout_instructions': forms.Textarea(attrs={'rows': 2}),
            'start_datetime': forms.DateTimeInput(attrs={'type': 'datetime-local'}),
            'end_datetime': forms.DateTimeInput(attrs={'type': 'datetime-local'}),
        }

    def clean(self):
            cleaned_data = super().clean()

            start = cleaned_data.get('start_datetime')
            end = cleaned_data.get('end_datetime')

            if start and end and end < start:
                raise ValidationError("End date and time cannot be before start date and time.")

            if not cleaned_data.get('late_checkout'):
                cleaned_data['late_checkout_time'] = None
                cleaned_data['late_checkout_instructions'] = ''

            return cleaned_data


class CreateActivityForm(MapMoneyValidationMixin, forms.ModelForm):
    '''a form to add a transportation to the database'''

    class Meta:
        '''assoc thsi form with Activity model from the database'''
        model = Activity
        fields = ['location', 'price', 'notes', 'start_datetime', 'end_datetime', 'website', 'booking_status', 'payment_due', 'cancel_by', 'address', 'latitude', 'longitude' , 'amount_paid']
        labels = {
            'start_datetime': 'Start date/time',
            'end_datetime': 'End date/time',
            'location': 'activity',
        }
        widgets = {
            'notes': forms.Textarea(attrs={'rows': 3, 'placeholder': 'Anything useful to remember…'}),
            'website': forms.URLInput(attrs={'placeholder': 'https://…'}),
            'location': forms.TextInput(attrs={'placeholder': 'e.g. Rijksmuseum'}),
            'address': forms.TextInput(attrs={'placeholder': 'Street address, city'}),
            'start_datetime': forms.DateTimeInput(attrs={'type': 'datetime-local'}),
            'end_datetime': forms.DateTimeInput(attrs={'type': 'datetime-local'}),
        }

    def clean(self):
            cleaned_data = super().clean()

            start = cleaned_data.get('start_datetime')
            end = cleaned_data.get('end_datetime')

            if start and end and end < start:
                raise ValidationError("End date and time cannot be before start date and time.")

            return cleaned_data

class UpdateActivityForm(MapMoneyValidationMixin, forms.ModelForm):
    '''a form to update an existing transportation in the database'''

    class Meta:
        '''assoc thsi form with Activity model from the database'''
        model = Activity
        fields = ['location', 'price', 'notes', 'start_datetime', 'end_datetime', 'website', 'booking_status', 'payment_due', 'cancel_by', 'address', 'latitude', 'longitude' , 'amount_paid']
        labels = {
            'start_datetime': 'Start date/time',
            'end_datetime': 'End date/time',
            'location': 'activity',
        }
        widgets = {
            'notes': forms.Textarea(attrs={'rows': 3, 'placeholder': 'Anything useful to remember…'}),
            'website': forms.URLInput(attrs={'placeholder': 'https://…'}),
            'location': forms.TextInput(attrs={'placeholder': 'e.g. Rijksmuseum'}),
            'address': forms.TextInput(attrs={'placeholder': 'Street address, city'}),
            'start_datetime': forms.DateTimeInput(attrs={'type': 'datetime-local'}),
            'end_datetime': forms.DateTimeInput(attrs={'type': 'datetime-local'}),
        }

    def clean(self):
            cleaned_data = super().clean()

            start = cleaned_data.get('start_datetime')
            end = cleaned_data.get('end_datetime')

            if start and end and end < start:
                raise ValidationError("End date and time cannot be before start date and time.")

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
    '''only accepted friends can receive an adventure invitation'''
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
        if commit:
            user.save()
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
        if not self.profile.user.check_password(password):
            raise ValidationError('Your current password is incorrect.')
        return password


class RecoveryPasswordResetForm(PasswordResetForm):
    def get_users(self, email):
        # Only verified Adventure Archive addresses can recover these accounts.
        profiles = Profile.objects.filter(recovery_email__iexact=email.strip()).select_related('user')
        now = timezone.now()
        for profile in profiles:
            user = profile.user
            if not user.is_active or not user.has_usable_password():
                continue
            if user.email.lower() != profile.recovery_email.lower():
                continue
            # Persist the cooldown so repeated requests do not send repeated emails.
            sent = Profile.objects.filter(pk=profile.pk).filter(Q(reset_email_sent_at__isnull=True) | Q(reset_email_sent_at__lt=now - timedelta(seconds=60))).update(reset_email_sent_at=now)
            if sent:
                yield user


class BudgetExpenseForm(forms.ModelForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if not self.is_bound and self.instance.actual_cost is not None:
            self.initial['planned_cost'] = self.instance.actual_cost

    class Meta:
        model = BudgetExpense
        fields = ['title', 'category', 'planned_cost', 'amount_paid', 'notes']
        labels = {'planned_cost': 'Cost', 'amount_paid': 'Amount paid'}
    def clean(self):
        values = super().clean()
        total = values.get('planned_cost')
        if total is not None:
            self.instance.actual_cost = None
        if total is not None and values.get('amount_paid', 0) > total:
            self.add_error('amount_paid', 'Paid cannot exceed the total cost.')
        return values

class BudgetPaymentForm(forms.Form):
    price = forms.DecimalField(max_digits=12, decimal_places=2, min_value=0)
    amount_paid = forms.DecimalField(max_digits=12, decimal_places=2, min_value=0)

class BudgetTargetForm(forms.ModelForm):
    class Meta:
        model = BudgetTarget
        fields = ['category', 'amount']


class TravelProgramForm(forms.ModelForm):
    class Meta:
        model = TravelProgram
        fields = ['kind', 'name', 'member_number', 'status', 'benefits', 'expires']
        labels = {'kind':'Program type', 'name':'Airline / program name', 'member_number':'Membership number', 'status':'Tier / status', 'benefits':'Lounge access / benefits', 'expires':'Expires (optional)'}
        widgets = {'benefits':forms.Textarea(attrs={'rows':3}), 'expires':forms.DateInput(format='%Y-%m-%d', attrs={'type':'date'})}


class TravelPreferencesForm(forms.ModelForm):
    class Meta:
        model = Profile
        fields = ['travel_preferences', 'booking_reminders', 'reminder_days']
        labels = {'travel_preferences':'Travel preferences', 'booking_reminders':'Email me booking deadline reminders', 'reminder_days':'First reminder'}
        widgets = {'travel_preferences':forms.Textarea(attrs={'rows':3, 'placeholder':'Aisle seat, dietary requirements, assistance needs…'})}

    def clean_booking_reminders(self):
        enabled = self.cleaned_data['booking_reminders']
        profile = self.instance
        if enabled and (not profile.recovery_email or profile.user.email.casefold() != profile.recovery_email.casefold()):
            raise ValidationError('Verify a recovery email before enabling reminders.')
        return enabled


class ArchiveLoginForm(AuthenticationForm):
    '''allow users to choose a persistent login'''
    remember_me = forms.BooleanField(required=False, label='Keep me signed in for 30 days')
