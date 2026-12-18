from .travel_helpers import itinerary_map, profile_map, budget_data, flight_information, trip_alerts, geocode_address
#File: views.py
# Author: Leigh Brown (ljbrown4@bu.edu), 2/12/2026 + 2/19/2026
# Description: create the functions necessary to connect to html templates

from django.views.generic import ListView, DetailView, CreateView, UpdateView, DeleteView, TemplateView
from .models import *
from django.urls import reverse
from django.shortcuts import render, redirect, get_object_or_404
from django.utils import timezone
from django.http import Http404, HttpResponseBadRequest, JsonResponse
from io import BytesIO
from django.db import transaction
from django.db.models import OuterRef, Subquery, Q, Exists
from .forms import *
from django.contrib.auth.mixins import LoginRequiredMixin
from django.contrib.auth import login
from django.http import HttpResponse
from django.views import View
from datetime import date
from decimal import Decimal

from collections import OrderedDict #looked this up
from datetime import timedelta #so that the days in between can also be populated

#email recovery
from django.conf import settings
from django.contrib import messages
from django.contrib.auth import views as auth_views
from django.contrib.auth.tokens import PasswordResetTokenGenerator
from django.core import signing
from django.core.mail import send_mail
from django.core.exceptions import ImproperlyConfigured, ValidationError, FieldDoesNotExist
from django.db import IntegrityError
from django.template.loader import render_to_string
from django.utils.decorators import method_decorator
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.cache import never_cache
from urllib.parse import urlsplit, urlencode
import logging
import uuid

import json
from django.core.serializers.json import DjangoJSONEncoder
from django.db import models
from django.core.paginator import Paginator
from django.utils.formats import localize
from pathlib import PurePosixPath
from .export_trip import trip_snapshot, csv_records, safe_csv_cell, trip_spreadsheets
from .export_calendar import trip_calendar
from django.core.cache import cache
from django.utils.text import slugify
import csv
import io

def collection_view(request):
    '''Remember list/gallery separately for each collection page.'''
    key = 'collection-view:' + request.path
    selected = request.GET.get('view')
    if selected in ['gallery', 'list']:
        request.session[key] = selected
    return request.session.get(key, 'gallery')


# Create your views here.
def edit_values(item):
    '''get the fields that can appear in the edit log'''
    values = {}

    for field in item._meta.concrete_fields:
        if field.primary_key or field.is_relation:
            continue
        if isinstance(field, models.FileField):
            values[field.name] = getattr(item, field.name).name or ''
            continue
        if field.name in ['timestamp', 'date_created', 'last_edited_at']:
            continue

        values[field.name] = getattr(item, field.name)

    return json.loads(json.dumps(values, cls=DjangoJSONEncoder))


def log_edit(item, profile, before, action='edited'):
    '''save only the fields that actually changed'''
    after = {} if action == 'deleted' else edit_values(item)
    changed = [field for field in before.keys() | after.keys() if before.get(field) != after.get(field)]

    if not changed:
        return

    if isinstance(item, Adventure):
        adventure = item
    elif isinstance(item, (Destination, PackingItem, AdventureTask)):
        adventure = item.adventure
    elif isinstance(item, Media):
        adventure = item.entry.destination.adventure
    else:
        adventure = item.destination.adventure

    name = getattr(item, 'title', '') or getattr(item, 'location', '') or getattr(item, 'item', '') or getattr(item, 'task', '') or getattr(item, 'caption', '') or str(item)

    AdventureChange.objects.create(
        adventure=adventure, edited_by=profile, editor_name=profile.display_name or profile.user.username,
        object_type=item._meta.model_name, object_id=item.pk, object_name=name, action=action,
        before={field: before.get(field) for field in sorted(changed)}, after={field: after.get(field) for field in sorted(changed)})

def route_location(item, arrival=False):
    '''use the saved address, falling back to the named location'''
    if isinstance(item, Transportation):
        return (item.arrival_address or item.final_location) if arrival else (item.departure_address or item.location)
    return ', '.join(filter(None, [item.address or item.location, item.destination.city, item.destination.get_country_display()]))


def make_days(start, end, items):
    '''group events and link consecutive stops within each day'''
    grouped = OrderedDict()
    day = start
    while day <= end:
        grouped[day] = []
        day += timedelta(days=1)
    for item in sorted(items, key=lambda item: (item.start_datetime, item._meta.model_name, item.pk)):
        kind = 'Transportation' if isinstance(item, Transportation) else 'Activity' if isinstance(item, Activity) else 'Accommodation'
        for day in grouped:
            if item.start_datetime.date() <= day <= item.end_datetime.date():
                grouped[day].append({'item': item, 'item_type': kind})
    for day, events in grouped.items():
        previous = None
        for event in events:
            item = event['item']
            if item.booking_status == 'cancelled':
                continue
            if previous:
                origin, destination = route_location(previous, arrival=True), route_location(item)
                if origin and destination and origin.casefold() != destination.casefold():
                    event['route_url'] = 'https://www.google.com/maps/dir/?' + urlencode({'api': 1, 'origin': origin, 'destination': destination})
                    event['route_from'] = previous.final_location if isinstance(previous, Transportation) else previous.location
                    event['route_to'] = item.location
            previous = item
    return [{'date': day, 'events': events} for day, events in grouped.items()]


class ArchiveLoginView(auth_views.LoginView):
    '''keep an optional login for thirty days'''
    template_name = 'project/login.html'
    authentication_form = ArchiveLoginForm

    def form_valid(self, form):
        response = super().form_valid(form)
        self.request.session.set_expiry(60 * 60 * 24 * 30 if form.cleaned_data['remember_me'] else 0)
        return response


class ConfirmationMixin:
    '''display delete confirmation as a modal or regular page'''

    def get_template_names(self):
        # htmx requests only need the modal
        if self.request.headers.get('HX-Request') == 'true':
            return ['project/delete_modal.html']

        return ['project/delete_page.html']

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        item = self.object

        # get the type of object being deleted
        if isinstance(item, Adventure):
            item_type = 'adventure'
        elif isinstance(item, Destination):
            item_type = 'destination'
        elif isinstance(item, Transportation):
            item_type = 'transportation'
        elif isinstance(item, Lodging):
            item_type = 'lodging'
        elif isinstance(item, Activity):
            item_type = 'activity'
        elif isinstance(item, JournalEntry):
            item_type = 'journal'
        elif isinstance(item, Media):
            item_type = 'media'
        elif isinstance(item, PackingItem):
            item_type = 'item'
        else:
            raise TypeError('No delete confirmation for this object.')

        context['delete_kind'] = item_type
        context['delete_label'] = item_type
        context['delete_object'] = item
        context['delete_url'] = self.request.path

        # use accommodation as the displayed name for lodging
        if item_type == 'lodging':
            context['delete_label'] = 'accommodation'

        return context

class ProfileRequiredMixin(LoginRequiredMixin):#loginreqmixin sub class
    '''Custom mixin that requires auth and returns user profile as need '''

    def get_profile(self):
        ''' get profile of current user'''
        return get_object_or_404(Profile, user=self.request.user)

    def get_login_url(self):
        return reverse('project_login')


class AdventureAccessMixin(ProfileRequiredMixin):
    '''check the adventure before displaying or changing its contents'''
    permission_model = Adventure
    required_role = 'view'

    def dispatch(self, request, *args, **kwargs):
        if not request.user.is_authenticated:
            return self.handle_no_permission()
        profile = self.get_profile()
        item = get_object_or_404(self.permission_model, pk=kwargs['pk'])

        if isinstance(item, Adventure):
            adventure = item
        elif isinstance(item, Destination):
            adventure = item.adventure
        elif isinstance(item, PackingItem):
            adventure = item.adventure
        elif isinstance(item, Media):
            adventure = item.entry.destination.adventure
        else:
            adventure = item.destination.adventure

        role = adventure.get_role(profile)
        if role is None:
            raise Http404('Adventure not found.')
        if self.required_role == 'edit' and role not in ['owner', 'editor']:
            raise Http404('Adventure not found.')
        if self.required_role == 'owner' and role != 'owner':
            raise Http404('Adventure not found.')

        self.access_adventure = adventure
        self.access_role = role
        return super().dispatch(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['adventure_role'] = self.access_role
        context['can_edit'] = self.access_role in ['owner', 'editor']
        context['can_manage_members'] = self.access_role == 'owner'
        context['can_delete_adventure'] = self.access_role == 'owner'
        context['can_delete'] = self.access_role == 'owner'
        context['membership_adventure'] = self.access_adventure
        context['trip_alerts'] = trip_alerts(self.access_adventure)
        return context

class EditLogMixin:
    '''record edits made through an update form'''

    def form_valid(self, form):
        old = type(form.instance).objects.get(pk=form.instance.pk)
        before = edit_values(old)
        profile = self.get_profile()

        if before != edit_values(form.instance) and hasattr(form.instance, 'last_edited_by'):
            form.instance.last_edited_by = profile
            form.instance.last_edited_at = timezone.now()

        response = super().form_valid(form)
        log_edit(self.object, profile, before)

        return response

class InformationView(ProfileRequiredMixin, TemplateView):
    template_name = 'project/information.html'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)

        profile = self.get_profile()
        #nav
        context['profile'] = profile
        context['pfp'] = profile.profile_image
        context['back_url'] = reverse('home')
        context['search_icon'] = reverse('search')

        return context

class LogoutConfirmView(LoginRequiredMixin, TemplateView):
    template_name = 'project/logout_modal.html'

    def get_login_url(self):
        return reverse('project_login')

#profile views
class ProfileDetailView(ProfileRequiredMixin, DetailView):
    '''get profile of current user'''
    model = Profile
    template_name = 'project/profile.html'
    context_object_name = 'profile'

    def get_object(self):
        return self.get_profile()

    def get_context_data(self, **kwargs):
        '''return the dict of context variables for use in the template'''

        context = super().get_context_data(**kwargs)

        # add to ctxt data, used to display page specific nav icons
        profile = self.get_profile()

        context['profile'] = profile
        context['pfp'] = profile.profile_image
        context['back_url'] = reverse('home')
        context['search_icon'] = reverse('search')
        #add ons for other profile viewing and showcasing completed adventures
        context['viewed_profile'] = profile
        context['is_own_profile'] = True
        context['travel_map'] = profile_map(profile.get_accessible_adventures())
        context['travel_stats'] = profile.get_travel_stats(profile.get_accessible_adventures())
        context['previous_adventures'] = profile.get_adventures().filter(isCompleted=True).order_by('-end_date')
        context['accessible_adventure_ids'] = list(profile.get_accessible_adventures().values_list('pk', flat=True))

        return context

class OtherProfileDetailView (ProfileRequiredMixin, DetailView):
    model = Profile
    template_name = 'project/profile.html'
    context_object_name = 'viewed_profile'

    def get_queryset(self):
        return self.get_profile().get_friends()

    def get_context_data(self, **kwargs):
            '''return the dict of context variables for use in the template'''

            context = super().get_context_data(**kwargs)

            # add to ctxt data, used to display page specific nav icons
            profile = self.get_profile()

            context['profile'] = profile
            context['pfp'] = profile.profile_image
            context['back_url'] = reverse('home')
            context['search_icon'] = reverse('search')
            context['is_owner'] = False

            viewed_profile = self.object
            adventures = viewed_profile.get_adventures().filter(isCompleted=True).order_by('-end_date')

            context['travel_map'] = profile_map(adventures.filter(pk__in=profile.get_accessible_adventures().values('pk')))
            context['travel_stats'] = viewed_profile.get_travel_stats(adventures.filter(pk__in=profile.get_accessible_adventures().values('pk')))
            context['previous_adventures'] = adventures
            context['accessible_adventure_ids'] = list(profile.get_accessible_adventures().values_list('pk', flat=True))

            return context


class UpdateProfileView(ProfileRequiredMixin, UpdateView):
    '''allow users to update profile information'''
    model = Profile
    form_class= UpdateProfileForm
    template_name = "project/update_profile.html"

    def get_object(self):
        return self.get_profile()

    def get_context_data(self, **kwargs):
        '''return the dict of context variables for use in the template'''

        context = super().get_context_data(**kwargs)

        # add to ctxt data, used to display page specific nav icons
        context['back_url'] = reverse('profile')
        profile = self.get_profile()
        context['search_icon'] = reverse('search')
        context['profile'] = profile
        context['pfp'] = profile.profile_image

        return context

class CreateProfileView(CreateView):
    '''view to handle profile creation + user signup'''

    model = Profile
    form_class = CreateProfileForm
    template_name = "project/create_profile.html"

    @transaction.atomic
    def form_valid(self, form):
        user_form = CreateLoginForm(self.request.POST)

        if not user_form.is_valid():
            context = self.get_context_data(form=form)
            context['user_form'] = user_form
            return self.render_to_response(context)

        # create Django auth user
        new_user = user_form.save()

        # attach profile to auth user
        form.instance.user = new_user
        form.instance.pending_email = user_form.cleaned_data['email']

        response = super().form_valid(form)

        queue_verification_email(self.request, self.object)

        # log them in immediately after both user + profile are saved
        login(
            self.request,
            new_user,
            backend='django.contrib.auth.backends.ModelBackend'
        )

        return response

    def get_context_data(self, **kwargs):
        '''add user creation form to template'''
        context = super().get_context_data(**kwargs)

        if 'user_form' not in context:
            context['user_form'] = CreateLoginForm(self.request.POST or None)

        context['back_url'] = reverse('project_login')
        return context

    def get_success_url(self):
        '''send new users to the info page for an introduction to adventureArchive'''
        return reverse('information')


#adventure views
class AdventureListView(ProfileRequiredMixin, ListView):
    '''show owned adventures separately from adventures shared with this profile'''

    model = Adventure
    template_name = 'project/home.html'
    context_object_name = 'adventures'

    def get_queryset(self):
        profile = self.get_profile()
        adventures = profile.get_accessible_adventures()
        self.current_scope = self.request.GET.get('scope', 'owned')
        if self.current_scope not in ['owned', 'shared']:
            self.current_scope = 'owned'

        if self.current_scope == 'shared':
            adventures = adventures.exclude(profile=profile)
        else:
            adventures = adventures.filter(profile=profile)

        self.current_sort = self.request.GET.get('sort', 'created')
        if self.current_sort not in ['created', 'start', 'start_d']:
            self.current_sort = 'created'
        self.current_filter = self.request.GET.get('filter', 'all')
        if self.current_filter not in ['all', 'completed', 'started', 'upcoming']:
            self.current_filter = 'all'

        today = date.today()
        if self.current_filter == 'completed':
            adventures = adventures.filter(isCompleted=True)
        elif self.current_filter == 'started':
            adventures = adventures.filter(start_date__lte=today)
        elif self.current_filter == 'upcoming':
            adventures = adventures.filter(start_date__gt=today)

        if self.current_sort == 'start':
            adventures = adventures.order_by('start_date')
        elif self.current_sort == 'start_d':
            adventures = adventures.order_by('-start_date')
        else:
            adventures = adventures.order_by('-date_created')

        role = AdventureMember.objects.filter(adventure_id=OuterRef('pk'), profile=profile).values('role')[:1]
        members = AdventureMember.objects.filter(adventure_id=OuterRef('pk'))

        return adventures.select_related('profile__user').annotate(
            member_role=Subquery(role),
            has_members=Exists(members)
        )

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        profile = self.get_profile()
        adventures = profile.get_accessible_adventures()

        context['profile'] = profile
        context['pfp'] = profile.profile_image
        context['cover'] = profile.cover_image
        context['search_icon'] = reverse('search')
        context['owned_count'] = adventures.filter(profile=profile).count()
        context['shared_count'] = adventures.exclude(profile=profile).count()
        context['adventure_count'] = context['owned_count']
        context['current_scope'] = self.current_scope
        context['current_sort'] = self.current_sort
        context['current_filter'] = self.current_filter
        view = collection_view(self.request)
        context['current_view'] = view if view in ['gallery', 'list'] else 'gallery'
        return context

class AdventureDetailView(AdventureAccessMixin, DetailView):
    permission_model = Adventure
    required_role = 'view'

    '''show details of a specific adventure'''

    model = Adventure
    template_name = 'project/adventure.html'
    context_object_name = 'adventure'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)

        pk = self.kwargs['pk']
        adventure = Adventure.objects.get(pk=pk)
        destinations = adventure.get_all_destinations().order_by('departure_date', 'arrival_date', 'pk') #views on adventure and destination page from trunchated methods for space reasons
        itinerary = adventure.get_all_itinerary_items()
        packing = adventure.get_all_packing_list()
        profile = self.get_profile()

        budget_summary = budget_data(adventure)
        expenses = budget_summary['totals']['total']

        #looked this up online so that i could group the itinerary by day
        grouped_itinerary = OrderedDict()

        expense_rows = []

        for item in itinerary:
            if isinstance(item, Transportation):
                item_type = 'Transportation'
            elif isinstance(item, Activity):
                item_type = 'Activity'
            else:
                item_type = 'Accommodation'

            expense_rows.append({'item': item, 'label': item_type})

        for item in itinerary:
            start_day = item.start_datetime.date()
            end_day = item.end_datetime.date()

            # figure out item type [get which sub model of itineraryItem it is]
            if isinstance(item, Transportation):
                item_type = 'Transportation'
            elif isinstance(item, Activity):
                item_type = 'Activity'
            else:
                item_type = 'Accommodation'

            curr_day = start_day #go through each day this activity, lodging, or transportation spans and add this event to it as well
            while curr_day <= end_day:
                if curr_day not in grouped_itinerary:
                    grouped_itinerary[curr_day] = []

                grouped_itinerary[curr_day].append({
                    'item': item,
                    'item_type': item_type,
                })

                curr_day += timedelta(days=1)

        context['back_url'] = reverse('home')
        context['adventure'] = adventure
        context['profile'] = profile
        context['pfp'] = profile.profile_image
        context['cover'] = adventure.cover_image
        context['itinerary'] = grouped_itinerary.items()
        context['destinations'] = destinations
        context['expenses'] = expenses
        context['packing'] = packing
        packing_items = list(packing.order_by('isPacked', 'item_type', 'item'))
        context['packing_groups'] = [{'value': value, 'label': label, 'items': [item for item in packing_items if item.item_type == value]} for value, label in PackingItem.TYPE_CHOICES]
        context['packing_total'] = len(packing_items)
        context['packing_done'] = sum(item.isPacked for item in packing_items)
        context['packing_percent'] = round(100 * context['packing_done'] / len(packing_items)) if packing_items else 0
        context['packing_preview'] = packing_items[:6]
        context['packing_templates'] = PackingTemplate.objects.filter(profile=profile)
        context['trip_alerts'] = trip_alerts(adventure)
        context['packing_action'] = reverse('adventure', args=[adventure.pk]) + '?tab=packing'

        context['search_icon'] = reverse('search')

        context['expense_items'] = itinerary
        context['expense_rows'] = expense_rows
        context['days'] = make_days(adventure.start_date, adventure.end_date, itinerary)

        context['tabs'] = [
            ('overview', 'Overview'), ('planning', 'Planning'),
            ('itinerary', 'Itinerary'),
            ('destinations', 'Destinations'),
            ('expenses', 'Expenses'),
            ('packing', 'Packing'),
            ('journal', 'Journal'),
        ]

        tab = self.request.GET.get('tab', 'overview')
        if tab not in ['planning', 'overview', 'itinerary', 'destinations', 'expenses', 'packing', 'journal']:
            tab = 'overview'

        context['planning_notes_form'] = kwargs.get('planning_notes_form', PlanningNotesForm(initial={'notes': adventure.notes}))
        context['planning_task_form'] = kwargs.get('planning_task_form', PlanningTaskForm())

        tasks = list(adventure.tasks.order_by('isCompleted', '-isHighPriority', 'timestamp', 'pk'))

        high_tasks = [task for task in tasks if task.isHighPriority and not task.isCompleted]
        other_tasks = [task for task in tasks if not task.isHighPriority and not task.isCompleted]
        completed_tasks = [task for task in tasks if task.isCompleted]

        context['planning_tasks'] = tasks
        context['planning_groups'] = [
            {'label': 'High priority', 'tasks': high_tasks, 'open': True},
            {'label': 'Other tasks', 'tasks': other_tasks, 'open': True},
            {'label': 'Completed', 'tasks': completed_tasks, 'open': False},
        ]

        context['planning_preview'] = (high_tasks + other_tasks)[:3]
        context['planning_count'] = len(tasks)
        context['planning_completed'] = len(completed_tasks)
        context['planning_notes'] = adventure.notes
        context['planning_url'] = reverse('adventure', args=[adventure.pk])

        context['can_leave'] = self.access_role in ['editor', 'viewer']
        context['active_tab'] = tab
        if tab == 'journal':
            entries = JournalEntry.objects.filter(destination__adventure=adventure).order_by('-timestamp', '-pk')
            entries_by_destination = {}
            for entry in entries:
                entries_by_destination.setdefault(entry.destination_id, []).append(entry)
            context['journal_groups'] = [{'destination': destination, 'entries': entries_by_destination.get(destination.pk, [])} for destination in destinations]

        context['itinerary_map'] = itinerary_map(itinerary)
        context['budget_data'] = budget_summary
        context.update({'budget': context['budget_data'], 'expense_form': BudgetExpenseForm(), 'target_form': BudgetTargetForm(), 'payment_errors': {}, 'editing_expense': None, 'budget_action': reverse('adventure_budget', args=[adventure.pk])})
        return context

    @transaction.atomic
    def post(self, request, *args, **kwargs):
        self.object = self.get_object()
        adventure = Adventure.objects.select_for_update().get(pk=self.access_adventure.pk)
        profile = self.get_profile()
        role = adventure.get_role(profile)
        action = request.POST.get('action')

        if action == 'leave':
            if role not in ['editor', 'viewer']:
                raise Http404('Membership not found.')

            AdventureMember.objects.filter(adventure=adventure, profile=profile).delete()
            AdventureInvitation.objects.filter(
                adventure=adventure, to_profile=profile, status__in=['pending', 'accepted']
            ).update(status='cancelled', updated_at=timezone.now())

            return redirect('home')

        if role not in ['owner', 'editor']:
            raise Http404('Adventure not found.')

        context = {}

        if action == 'set_packed':
            item_id = request.POST.get('item_id', '')
            packed = request.POST.get('packed')
            if not item_id.isdecimal() or packed not in ['yes', 'no']:
                return HttpResponseBadRequest('Choose an item and packing status.')
            item = get_object_or_404(PackingItem, pk=item_id, adventure=self.object)
            before = edit_values(item)
            item.isPacked = packed == 'yes'
            item.save(update_fields=['isPacked'])
            log_edit(item, profile, before)
            return redirect(reverse('adventure', args=[self.object.pk]) + ('?tab=overview' if request.POST.get('return_tab') == 'overview' else '?tab=packing'))

        if action == 'save_notes':
            form = PlanningNotesForm(request.POST)

            if form.is_valid():
                self.object.notes = form.cleaned_data['notes']
                before = edit_values(type(self.object).objects.get(pk=self.object.pk))
                self.object.save(update_fields=['notes'])
                self.object.last_edited_by = self.get_profile()
                self.object.last_edited_at = timezone.now()
                self.object.save(update_fields=['last_edited_by', 'last_edited_at'])
                log_edit(self.object, self.get_profile(), before)
            else:
                context['planning_notes_form'] = form

        elif action == 'add_task':
            form = PlanningTaskForm(request.POST)

            if form.is_valid():
                task = AdventureTask.objects.create(adventure=self.object, task=form.cleaned_data['task'])
                log_edit(task, profile, {}, action='created')
            else:
                context['planning_task_form'] = form

        elif action in ['set_task', 'set_priority', 'delete_task']:
            task_id = request.POST.get('task_id', '')
            if not task_id.isdecimal():
                raise Http404('Task not found.')

            task = get_object_or_404(AdventureTask, pk=task_id, adventure=self.object)

            before = edit_values(task)

            if action == 'delete_task':
                if role != 'owner':
                    raise Http404('Task not found.')
                log_edit(task, profile, before, action='deleted')
                task.delete()

            elif action == 'set_priority':
                priority = request.POST.get('priority')
                if priority not in ['yes', 'no']:
                    return HttpResponseBadRequest('Choose a task priority.')

                task.isHighPriority = priority == 'yes'
                task.save(update_fields=['isHighPriority'])
                log_edit(task, profile, before)

            elif action == 'set_task':
                completed = request.POST.get('completed')
                if completed not in ['yes', 'no']:
                    return HttpResponseBadRequest('Choose a task status.')

                task.isCompleted = completed == 'yes'
                task.save(update_fields=['isCompleted'])
                log_edit(task, profile, before)

        else:
            return HttpResponseBadRequest('Choose a valid action.')

        if context:
            context = self.get_context_data(**context)
            context['active_tab'] = 'planning'
            return self.render_to_response(context, status=400)

        tab = 'overview' if request.POST.get('return_tab') == 'overview' else 'planning'
        return redirect(reverse('adventure', args=[self.object.pk]) + '?tab=' + tab)

class UpdateAdventureView(AdventureAccessMixin, EditLogMixin, UpdateView):
    permission_model = Adventure
    required_role = 'edit'

    ''' view to handle adventure updates '''
    model = Adventure
    form_class= UpdateAdventureForm
    template_name = "project/update_adventure.html"

    def get_context_data(self, **kwargs):
        #call super
        context = super().get_context_data(**kwargs)

        #get pk
        pk = self.kwargs['pk']
        #find comm obj
        adventure = Adventure.objects.get(pk=pk)

        #add to context data
        profile = self.get_profile()

        context['profile'] = profile
        context['pfp'] = profile.profile_image
        context['back_url'] = reverse('adventure', args=[adventure.pk])
        context['adventure'] = adventure
        context['search_icon'] = reverse('search')

        return context

    def get_success_url(self):
        ''' return to profile page upon successful deletion '''
        #find pk
        #find comm obj
        adventure = self.object
        return reverse('adventure', kwargs={'pk':adventure.pk})


class CreateAdventureView(ProfileRequiredMixin, CreateView):
    '''view to handle adventure creation'''

    form_class = CreateAdventureForm
    template_name = 'project/create_adventure.html'

    def form_valid(self, form):
        profile = self.get_profile()
        form.instance.profile = profile
        with transaction.atomic():
            self.object = form.save()
            if form.cleaned_data['trip_type'] == 'one_stop':
                destination = Destination.objects.create(adventure=self.object, location=self.object.title, arrival_date=self.object.start_date, departure_date=self.object.end_date, isCompleted=self.object.isCompleted, cover_image=self.object.cover_image.name)
                return redirect('destination', pk=destination.pk)
        return redirect('create_destination', pk=self.object.pk)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        profile = self.get_profile()

        context['back_url'] = reverse('home')
        context['profile'] = profile
        context['pfp'] = profile.profile_image
        context['search_icon'] = reverse('search')

        return context

    def get_success_url(self):
        return reverse('adventure', kwargs={'pk': self.object.pk})


class DeleteAdventureView(ConfirmationMixin, AdventureAccessMixin, DeleteView):
    permission_model = Adventure
    required_role = 'owner'

    ''' view to handle adventure deletion '''
    model = Adventure
    def get_context_data(self, **kwargs):
        #call super
        context = super().get_context_data(**kwargs)

        #get pk
        pk = self.kwargs['pk']
        profile = self.get_profile()

        #find comm obj
        adventure = Adventure.objects.get(pk=pk)
        destinations = Destination.objects.filter(adventure__pk=pk)
        transportations = Transportation.objects.filter(destination__adventure__pk=pk)
        activities = Activity.objects.filter(destination__adventure__pk=pk)
        lodgings = Lodging.objects.filter(destination__adventure__pk=pk)
        entries = JournalEntry.objects.filter(destination__adventure__pk=pk)

        #add to context data
        context['adventure'] = adventure
        context['destinations'] = destinations
        context['transportations'] = transportations
        context['activities'] = activities
        context['lodgings'] = lodgings
        context['entries'] = entries
        context['back_url'] = reverse('adventure', args=[adventure.pk])
        context['profile'] = profile
        context['pfp'] = profile.profile_image
        context['search_icon'] = reverse('search')

        return context

    def get_success_url(self):
        ''' return to home page upon successful deletion'''
        return reverse('home')

#destination views

def warn_destination_overlap(request, destination):
    '''warn about overlapping destinations within the same adventure'''
    overlaps = Destination.objects.filter(
        adventure=destination.adventure,
        arrival_date__lt=destination.departure_date,
        departure_date__gt=destination.arrival_date,
    ).exclude(pk=destination.pk).order_by('arrival_date', 'pk')

    names = ', '.join(overlaps.values_list('location', flat=True))
    if names:
        messages.warning(request, f'Destination saved. Its dates overlap with {names}. Check that this is intentional.')

#for specific adventure
class AdventureDestinationListView(AdventureAccessMixin, ListView):
    permission_model = Adventure
    required_role = 'view'

    '''show all destinations associated with an adventure'''

    model = Destination
    template_name = 'project/destinations.html'
    context_object_name = 'destinations'

    def get_queryset(self):
        pk = self.kwargs['pk']
        adventure = Adventure.objects.get(pk=pk)
        destinations = adventure.get_all_destinations()

        #get query params
        sort_by = self.request.GET.get('sort', 'created')
        filter_by = self.request.GET.get('filter', 'all')

        today = date.today()

        # filter by progress
        if filter_by == 'completed':
            destinations = destinations.filter(isCompleted=True)
        elif filter_by == 'started':
            destinations = destinations.filter(arrival_date__lte=today)
        elif filter_by == 'upcoming':
            destinations = destinations.filter(arrival_date__gt=today)

        # sorting
        if sort_by == 'start':
            destinations = destinations.order_by('arrival_date')
        elif sort_by == 'created':
            destinations = destinations.order_by('-timestamp')
        else:
            destinations = destinations.order_by('-arrival_date')

        return destinations

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)

        pk = self.kwargs['pk']
        adventure = Adventure.objects.get(pk=pk)
        profile = self.get_profile()

        context['pfp'] = profile.profile_image
        context['profile'] = profile
        context['adventure'] = adventure
        context['back_url'] = reverse('adventure', args=[adventure.pk]) #back to the adventure page
        context['current_view'] = collection_view(self.request)
        context['current_filter'] = self.request.GET.get('filter', 'all')
        context['current_sort'] = self.request.GET.get('sort', 'created')
        context['search_icon'] = reverse('search')

        return context

#all adventures
class DestinationListView(ProfileRequiredMixin, ListView):
    '''show destinations in owned or shared adventures'''

    model = Destination
    template_name = 'project/destinations.html'
    context_object_name = 'destinations'

    def get_queryset(self):
        profile = self.get_profile()

        self.current_scope = self.request.GET.get('scope', 'owned')
        if self.current_scope not in ['owned', 'shared']:
            self.current_scope = 'owned'

        # start with adventures this profile can access
        self.adventures = profile.get_accessible_adventures()

        if self.current_scope == 'shared':
            self.adventures = self.adventures.exclude(profile=profile)
        else:
            self.adventures = self.adventures.filter(profile=profile)

        destinations = Destination.objects.filter(adventure__in=self.adventures)

        # filter destinations within the selected ownership tab
        self.current_filter = self.request.GET.get('filter', 'all')

        if self.current_filter not in ['all', 'completed', 'started', 'upcoming'] and not self.current_filter.isdecimal():
            self.current_filter = 'all'

        today = date.today()

        if self.current_filter == 'completed':
            destinations = destinations.filter(isCompleted=True)
        elif self.current_filter == 'started':
            destinations = destinations.filter(arrival_date__lte=today)
        elif self.current_filter == 'upcoming':
            destinations = destinations.filter(arrival_date__gt=today)
        elif self.current_filter.isdecimal():
            destinations = destinations.filter(adventure_id=self.current_filter)

        # sorting
        self.current_sort = self.request.GET.get('sort', 'created')

        if self.current_sort not in ['created', 'start', 'start_d']:
            self.current_sort = 'created'

        if self.current_sort == 'start':
            destinations = destinations.order_by('arrival_date', 'pk')
        elif self.current_sort == 'start_d':
            destinations = destinations.order_by('-arrival_date', '-pk')
        else:
            destinations = destinations.order_by('-timestamp', '-pk')

        # add the current member's role to each destination
        role = AdventureMember.objects.filter(
            adventure_id=OuterRef('adventure_id'),
            profile=profile
        ).values('role')[:1]

        return destinations.select_related('adventure__profile__user').annotate(member_role=Subquery(role))

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)

        profile = self.get_profile()
        accessible = Destination.objects.filter(adventure__in=profile.get_accessible_adventures())
        view = collection_view(self.request)

        context['profile'] = profile
        context['pfp'] = profile.profile_image
        context['back_url'] = reverse('home')
        context['search_icon'] = reverse('search')

        context['show_ownership_tabs'] = True
        context['current_scope'] = self.current_scope
        context['current_view'] = view if view in ['gallery', 'list'] else 'gallery'
        context['current_sort'] = self.current_sort
        context['current_filter'] = self.current_filter

        context['owned_count'] = accessible.filter(adventure__profile=profile).count()
        context['shared_count'] = accessible.exclude(adventure__profile=profile).count()

        # dropdown only includes adventures from the selected tab
        context['adventures'] = self.adventures.order_by('title')

        return context

class DestinationDetailView(AdventureAccessMixin, DetailView):
    permission_model = Destination
    required_role = 'view'

    '''show details of a specific destination'''

    model = Destination
    template_name = 'project/destination.html'
    context_object_name = 'destination'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)

        pk = self.kwargs['pk']
        destination = Destination.objects.get(pk=pk)
        profile = self.get_profile()

        #get all model records for models that have a fk to destination
        transportations = destination.get_all_transportation()
        activities = destination.get_all_activities()
        lodgings = destination.get_all_lodging()
        itinerary = destination.get_all_itinerary_items()
        entries = list(JournalEntry.objects.filter(destination=destination).order_by('-timestamp', '-pk'))
        profile = self.get_profile()

        media = []

        for entry in entries:
            media.extend(entry.get_all_media())

        #looked this up online so that i could group the itinerary by day for displaying it in the itinerary portion
        grouped_itinerary = OrderedDict()

        for item in itinerary:
            day = item.start_datetime.date()

            if day not in grouped_itinerary:
                grouped_itinerary[day] = []

            # figure out item type
            if isinstance(item, Transportation):
                item_type = 'Transportation'
            elif isinstance(item, Activity):
                item_type = 'Activity'
            else:
                item_type = 'Accommodation'

            grouped_itinerary[day].append({
                'item': item,
                'item_type': item_type,
            })

        context['profile'] = profile
        context['cover'] = destination.cover_image
        context['transportations'] = transportations
        context['back_url'] = reverse('adventure', args=[destination.adventure.pk])
        context['pfp'] = profile.profile_image
        context['destination'] = destination
        context['itinerary'] = grouped_itinerary.items()
        context['lodgings'] = lodgings
        context['entries'] = entries
        context['activities'] = activities
        context['search_icon'] = reverse('search')

        context['destination_media'] = media
        context['adventure'] = destination.adventure
        context['days'] = make_days(destination.arrival_date, destination.departure_date, itinerary)

        context['tabs'] = [
            ('overview', 'Overview'), ('planning', 'Planning'), ('itinerary', 'Itinerary'), ('transportation', 'Transportation'),
            ('accommodations', 'Accommodations'), ('activities', 'Activities'), ('journal', 'Journal'),
            ('photos', 'Photos'),
        ]

        tab = self.request.GET.get('tab', 'overview')
        if tab not in ['planning', 'overview', 'itinerary', 'transportation', 'accommodations', 'activities', 'journal', 'photos']:
            tab = 'overview'

        context['planning_notes_form'] = kwargs.get('planning_notes_form', PlanningNotesForm(initial={'notes': destination.notes}))
        context['planning_task_form'] = kwargs.get('planning_task_form', PlanningTaskForm())
        tasks = list(destination.tasks.order_by('isCompleted', '-isHighPriority', 'timestamp', 'pk'))

        high_tasks = [task for task in tasks if task.isHighPriority and not task.isCompleted]
        other_tasks = [task for task in tasks if not task.isHighPriority and not task.isCompleted]
        completed_tasks = [task for task in tasks if task.isCompleted]

        context['planning_tasks'] = tasks
        context['planning_groups'] = [
            {'label': 'High priority', 'tasks': high_tasks, 'open': True},
            {'label': 'Other tasks', 'tasks': other_tasks, 'open': True},
            {'label': 'Completed', 'tasks': completed_tasks, 'open': False},
        ]

        context['planning_preview'] = (high_tasks + other_tasks)[:3]
        context['planning_count'] = len(tasks)
        context['planning_completed'] = len(completed_tasks)
        context['planning_notes'] = destination.notes
        context['planning_url'] = reverse('destination', args=[destination.pk])
        context['active_tab'] = tab

        context['itinerary_map'] = itinerary_map(itinerary)
        return context

    @transaction.atomic
    def post(self, request, *args, **kwargs):
        self.object = self.get_object()
        adventure = Adventure.objects.select_for_update().get(pk=self.access_adventure.pk)
        profile = self.get_profile()
        role = adventure.get_role(profile)
        action = request.POST.get('action')

        if role not in ['owner', 'editor']:
            raise Http404('Adventure not found.')

        context = {}

        if action == 'save_notes':
            form = PlanningNotesForm(request.POST)

            if form.is_valid():
                self.object.notes = form.cleaned_data['notes']
                before = edit_values(type(self.object).objects.get(pk=self.object.pk))
                self.object.save(update_fields=['notes'])
                self.object.last_edited_by = self.get_profile()
                self.object.last_edited_at = timezone.now()
                self.object.save(update_fields=['last_edited_by', 'last_edited_at'])
                log_edit(self.object, self.get_profile(), before)
            else:
                context['planning_notes_form'] = form

        elif action == 'add_task':
            form = PlanningTaskForm(request.POST)

            if form.is_valid():
                task = DestinationTask.objects.create(destination=self.object, task=form.cleaned_data['task'])
                log_edit(task, profile, {}, action='created')
            else:
                context['planning_task_form'] = form

        elif action in ['set_task', 'set_priority', 'delete_task']:
            task_id = request.POST.get('task_id', '')
            if not task_id.isdecimal():
                raise Http404('Task not found.')

            task = get_object_or_404(DestinationTask, pk=task_id, destination=self.object)

            before = edit_values(task)

            if action == 'delete_task':
                if role != 'owner':
                    raise Http404('Task not found.')
                log_edit(task, profile, before, action='deleted')
                task.delete()

            elif action == 'set_priority':
                priority = request.POST.get('priority')
                if priority not in ['yes', 'no']:
                    return HttpResponseBadRequest('Choose a task priority.')

                task.isHighPriority = priority == 'yes'
                task.save(update_fields=['isHighPriority'])
                log_edit(task, profile, before)

            elif action == 'set_task':
                completed = request.POST.get('completed')
                if completed not in ['yes', 'no']:
                    return HttpResponseBadRequest('Choose a task status.')

                task.isCompleted = completed == 'yes'
                task.save(update_fields=['isCompleted'])
                log_edit(task, profile, before)

        else:
            return HttpResponseBadRequest('Choose a valid action.')

        if context:
            context = self.get_context_data(**context)
            context['active_tab'] = 'planning'
            return self.render_to_response(context, status=400)

        tab = 'overview' if request.POST.get('return_tab') == 'overview' else 'planning'
        return redirect(reverse('destination', args=[self.object.pk]) + '?tab=' + tab)


class UpdateDestinationView(AdventureAccessMixin, EditLogMixin, UpdateView):
    permission_model = Destination
    required_role = 'edit'

    ''' view to handle post updates '''
    model = Destination
    form_class= UpdateDestinationForm
    template_name = "project/update_destination.html"

    def form_valid(self, form):
        pk = self.kwargs['pk']
        destination = Destination.objects.get(pk=pk)
        adventure = destination.adventure

        arrival = form.cleaned_data.get('arrival_date')
        departure = form.cleaned_data.get('departure_date')

        #ensure that date of destination is within the dates of its associated adbenture
        if arrival and arrival < adventure.start_date:
            form.add_error('arrival_date', "Arrival date cannot be before the adventure start date.")
            return self.form_invalid(form)

        if departure and departure > adventure.end_date:
            form.add_error('departure_date', "Departure date cannot be after the adventure end date.")
            return self.form_invalid(form)

        form.instance.adventure = adventure
        response = super().form_valid(form)
        warn_destination_overlap(self.request, self.object)
        return response

    def get_context_data(self, **kwargs):
        #call super
        context = super().get_context_data(**kwargs)

        #get pk
        profile = self.get_profile()
        pk = self.kwargs['pk']

        #find comm obj
        destination = Destination.objects.get(pk=pk)
        adventure = destination.adventure

        #add to context data
        context['back_url'] = reverse('destination', args=[destination.pk])
        context['pfp'] = profile.profile_image
        context['profile'] = profile
        context['destination'] = destination
        context['adventure'] = adventure
        context['search_icon'] = reverse('search')

        return context

    def get_success_url(self):
        ''' return to profile page upon successful deletion '''
        #find pk
        #find comm obj
        destination = self.object
        return reverse('destination', kwargs={'pk':destination.pk})


class CreateDestinationView(AdventureAccessMixin, CreateView):
    permission_model = Adventure
    required_role = 'edit'

    '''view to handle destination creation'''

    form_class = CreateDestinationForm
    template_name = 'project/create_destination.html'

    def form_valid(self, form):
        pk = self.kwargs['pk']
        adventure = Adventure.objects.get(pk=pk)

        arrival = form.cleaned_data.get('arrival_date')
        departure = form.cleaned_data.get('departure_date')

        #ensure that date of destination is within the dates of its associated adventure
        if arrival and arrival < adventure.start_date:
            form.add_error('arrival_date', "Arrival date cannot be before the adventure start date.")
            return self.form_invalid(form)

        if departure and departure > adventure.end_date:
            form.add_error('departure_date', "Departure date cannot be after the adventure end date.")
            return self.form_invalid(form)

        form.instance.adventure = adventure
        response = super().form_valid(form)
        warn_destination_overlap(self.request, self.object)
        return response

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)

        pk = self.kwargs['pk']
        adventure = Adventure.objects.get(pk=pk)
        profile = self.get_profile()

        context['pfp'] = profile.profile_image
        context['profile'] = profile
        context['back_url'] = reverse('adventure', args=[adventure.pk])
        context['adventure'] = adventure
        context['search_icon'] = reverse('search')

        return context

    def get_success_url(self):
        return reverse('destination', args=[self.object.pk])

class DeleteDestinationView(ConfirmationMixin, AdventureAccessMixin, DeleteView):
    permission_model = Destination
    required_role = 'owner'

    ''' view to handle destination deletion '''
    model = Destination
    def get_context_data(self, **kwargs):
        #call super
        context = super().get_context_data(**kwargs)

        #get pk
        pk = self.kwargs['pk']

        #find comm obj
        destination = Destination.objects.get(pk=pk)
        transportations = Transportation.objects.filter(destination__pk=pk)
        activities = Activity.objects.filter(destination__pk=pk)
        lodgings = Lodging.objects.filter(destination__pk=pk)
        entries = JournalEntry.objects.filter(destination__pk=pk)

        #add to context data
        profile = self.get_profile()

        context['pfp'] = profile.profile_image
        context['profile'] = profile
        context['destination'] = destination
        context['transportations'] = transportations
        context['activities'] = activities
        context['lodgings'] = lodgings
        context['entries'] = entries
        context['back_url'] = reverse('destination', args=[destination.pk])
        context['search_icon'] = reverse('search')

        return context

    def get_success_url(self):
        ''' return to home page upon successful deletion'''
        destination = self.object
        return reverse('adventure', args=[destination.adventure.pk])

#journal views
#PER DESTINATION
class DestinationJournalListView(AdventureAccessMixin, ListView):
    permission_model = Destination
    required_role = 'view'

    '''show all journals associated with an destination'''

    model = JournalEntry
    template_name = 'project/journals.html'
    context_object_name = 'journals'

    def get_queryset(self):
        pk = self.kwargs['pk']
        destination = Destination.objects.get(pk=pk)
        journals = destination.get_entries()

        return journals

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)

        pk = self.kwargs['pk']

        profile = self.get_profile()
        destination = Destination.objects.get(pk=pk)


        context['pfp'] = profile.profile_image
        context['profile'] = profile
        context['destination'] = destination
        context['back_url'] = reverse('destination', args=[destination.pk]) #back to the destination page
        context['current_view'] = collection_view(self.request)
        context['search_icon'] = reverse('search')
        return context

#ALL ENTRIES
class JournalListView(ProfileRequiredMixin, ListView):
    '''group journals by adventure ownership'''

    model = JournalEntry
    template_name = 'project/journals.html'
    context_object_name = 'journals'

    def get_queryset(self):
        profile = self.get_profile()

        self.current_scope = self.request.GET.get('scope', 'owned')
        if self.current_scope not in ['owned', 'shared']:
            self.current_scope = 'owned'

        adventures = profile.get_accessible_adventures()

        if self.current_scope == 'shared':
            adventures = adventures.exclude(profile=profile)
        else:
            adventures = adventures.filter(profile=profile)

        self.destinations = Destination.objects.filter(adventure__in=adventures)
        journals = JournalEntry.objects.filter(destination__in=self.destinations)

        # filter within the selected ownership tab
        self.current_filter = self.request.GET.get('filter', 'all')

        if self.current_filter != 'all' and not self.current_filter.isdecimal():
            self.current_filter = 'all'

        if self.current_filter.isdecimal():
            journals = journals.filter(destination_id=self.current_filter)

        # add the current member's role to each journal entry
        role = AdventureMember.objects.filter(
            adventure_id=OuterRef('destination__adventure_id'),
            profile=profile
        ).values('role')[:1]

        return journals.select_related('destination__adventure__profile__user').annotate(member_role=Subquery(role)).order_by('-timestamp', '-pk')

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)

        profile = self.get_profile()
        accessible = JournalEntry.objects.filter(destination__adventure__in=profile.get_accessible_adventures())
        view = collection_view(self.request)

        context['profile'] = profile
        context['pfp'] = profile.profile_image
        context['back_url'] = reverse('home')
        context['search_icon'] = reverse('search')

        context['show_ownership_tabs'] = True
        context['current_scope'] = self.current_scope
        context['current_view'] = view if view in ['gallery', 'list'] else 'gallery'
        context['current_filter'] = self.current_filter

        context['owned_count'] = accessible.filter(destination__adventure__profile=profile).count()
        context['shared_count'] = accessible.exclude(destination__adventure__profile=profile).count()

        # dropdown only includes destinations from the selected tab
        context['destinations'] = self.destinations.select_related('adventure').order_by('location')

        return context

class JournalDetailView(AdventureAccessMixin, DetailView):
    permission_model = JournalEntry
    required_role = 'view'

    '''show details of a specific journal'''

    model = JournalEntry
    template_name = 'project/journal.html'
    context_object_name = 'journal'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)

        profile = self.get_profile()
        pk = self.kwargs['pk']
        journal = JournalEntry.objects.get(pk=pk)

        context['profile'] = profile
        context['pfp'] = profile.profile_image
        context['journal'] = journal
        context['back_url'] = reverse('destination', args=[journal.destination.pk])
        context['pfp'] = profile.profile_image
        context['search_icon'] = reverse('search')

        adventure = journal.destination.adventure
        context['adventure'] = adventure
        context['more_adventures'] = profile.get_accessible_adventures().exclude(pk=adventure.pk)[:3]

        return context

class UpdateJournalView(AdventureAccessMixin, EditLogMixin, UpdateView):
    permission_model = JournalEntry
    required_role = 'edit'

    ''' view to handle journal updates '''
    model = JournalEntry
    form_class= UpdateJournalForm
    template_name = "project/update_journal.html"

    def form_valid(self, form):
        '''record the profile saving this entry'''
        form.instance.last_edited_by = self.get_profile()
        return super().form_valid(form)

    def get_context_data(self, **kwargs):
        #call super
        context = super().get_context_data(**kwargs)

        #get pk
        pk = self.kwargs['pk']

        #find comm obj
        journal = JournalEntry.objects.get(pk=pk)

        #add to context data
        profile = self.get_profile()

        context['pfp'] = profile.profile_image
        context['profile'] = profile
        context['back_url'] = reverse('journal', args=[journal.pk])
        context['journal'] = journal
        context['search_icon'] = reverse('search')

        return context

    def get_success_url(self):
        ''' return to profile page upon successful deletion '''
        #find pk
        #find comm obj
        journal = self.object
        return reverse('journal', kwargs={'pk':journal.pk})


class CreateJournalView(AdventureAccessMixin, CreateView):
    permission_model = Destination
    required_role = 'edit'

    '''view to handle journal creation'''

    form_class = CreateJournalForm
    template_name = 'project/create_journal.html'

    def form_valid(self, form):
        pk = self.kwargs['pk']
        destination = Destination.objects.get(pk=pk)

        form.instance.destination = destination

        form.instance.last_edited_by = self.get_profile()
        response = super().form_valid(form)

        for file in self.request.FILES.getlist('media'):
            Media.objects.create(
                entry=self.object,
                media=file
            )
        return response

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)

        pk = self.kwargs['pk']
        destination = Destination.objects.get(pk=pk)
        profile = self.get_profile()

        context['pfp'] = profile.profile_image
        context['profile'] = profile
        context['destination'] = destination
        context['back_url'] = reverse('destination', args=[destination.pk])
        context['search_icon'] = reverse('search')

        return context

    def get_success_url(self):
        return reverse('journal', kwargs={'pk': self.object.pk})


class DeleteJournalView(ConfirmationMixin, AdventureAccessMixin, DeleteView):
    permission_model = JournalEntry
    required_role = 'owner'

    ''' view to handle journal deletion '''
    model = JournalEntry
    def get_context_data(self, **kwargs):
        #call super
        context = super().get_context_data(**kwargs)

        #get pk
        pk = self.kwargs['pk']

        #find comm obj
        journal = JournalEntry.objects.get(pk=pk)

        #add to context data
        profile = self.get_profile()

        context['pfp'] = profile.profile_image
        context['profile'] = profile
        context['journal'] = journal
        context['back_url'] = reverse('destination', args=[journal.destination.pk])
        context['search_icon'] = reverse('search')

        return context

    def get_success_url(self):
        ''' return to destination page upon successful deletion'''
        journal = self.object
        return reverse('destination', args=[journal.destination.pk])

#media views
class MediaDetailView(AdventureAccessMixin, DetailView):
    permission_model = Media
    required_role = 'view'

    '''show details of a specific media item'''

    model = Media
    template_name = 'project/media.html'
    context_object_name = 'media'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)

        profile = self.get_profile()
        pk = self.kwargs['pk']
        media = Media.objects.get(pk=pk)

        context['profile'] = profile
        context['media'] = media
        context['back_url'] = reverse('journal', args=[media.entry.pk])
        context['pfp'] = profile.profile_image
        context['search_icon'] = reverse('search')

        return context

class CreateMediaView(AdventureAccessMixin, CreateView):
    permission_model = JournalEntry
    required_role = 'edit'

    '''view to handle media creation'''

    form_class = CreateMediaForm
    template_name = 'project/create_media.html'

    def form_valid(self, form):
        pk = self.kwargs['pk']
        journal = JournalEntry.objects.get(pk=pk)

        form.instance.entry = journal
        form.instance.last_edited_by = self.get_profile()
        return super().form_valid(form)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)

        pk = self.kwargs['pk']
        journal = JournalEntry.objects.get(pk=pk)
        profile = self.get_profile()

        context['pfp'] = profile.profile_image
        context['profile'] = profile
        context['journal'] = journal
        context['back_url'] = reverse('journal', args=[journal.pk])
        context['search_icon'] = reverse('search')

        return context

    def get_success_url(self):
        pk = self.kwargs['pk']
        journal = JournalEntry.objects.get(pk=pk)
        return reverse('journal', args=[journal.pk])


class DeleteMediaView(ConfirmationMixin, AdventureAccessMixin, DeleteView):
    permission_model = Media
    required_role = 'owner'

    ''' view to handle media deletion '''
    model = Media
    def get_context_data(self, **kwargs):
        #call super
        context = super().get_context_data(**kwargs)

        #get pk
        pk = self.kwargs['pk']

        #find comm obj
        media = Media.objects.get(pk=pk)
        journal = media.entry

        #add to context data
        profile = self.get_profile()

        context['pfp'] = profile.profile_image
        context['profile'] = profile
        context['media'] = media
        context['back_url'] = reverse('journal', args=[journal.pk])
        context['search_icon'] = reverse('search')

        return context

    def get_success_url(self):
        ''' return to journal page upon successful deletion'''
        media = self.object
        journal = media.entry
        return reverse('journal', args=[journal.pk])

#transportation views
class TransportationListView(AdventureAccessMixin, ListView):
    permission_model = Destination
    required_role = 'view'

    '''show all transportation associated with a destination'''

    model = Transportation
    template_name = 'project/transportations.html'
    context_object_name = 'transportations'

    def get_queryset(self):
        pk = self.kwargs['pk']
        destination = Destination.objects.get(pk=pk)
        return destination.get_all_transportation()

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)

        pk = self.kwargs['pk']
        profile = self.get_profile()
        destination = Destination.objects.get(pk=pk)
        transportations = destination.get_all_transportation()

        filter_by = self.request.GET.get('filter', 'all')

        today = date.today()

        # filters
        #filter by departure date
        if filter_by == 'passed':
            transportations = transportations.filter(start_datetime__date__lte=today)
        if filter_by == 'upcoming':
            transportations = transportations.filter(start_datetime__date__gt=today)

        # filter by travel type
        if filter_by == 'bus':
            transportations = transportations.filter(travel_type='bus')
        elif filter_by == 'taxi':
            transportations = transportations.filter(travel_type='taxi')
        elif filter_by == 'uber':
            transportations = transportations.filter(travel_type='uber')
        elif filter_by == 'car':
            transportations = transportations.filter(travel_type='car')
        elif filter_by == 'flight':
            transportations = transportations.filter(travel_type='flight')
        elif filter_by == 'train':
            transportations = transportations.filter(travel_type='train')
        elif filter_by == 'ferry':
            transportations = transportations.filter(travel_type='ferry')
        elif filter_by == 'other':
            transportations = transportations.filter(travel_type='other')

        sort_by = self.request.GET.get('sort', 'created')
        #sorting
        if sort_by == 'start':
            transportations = transportations.order_by('start_datetime')
        elif sort_by == 'created':
            transportations = transportations.order_by('-timestamp')
        else:
            transportations = transportations.order_by('-start_datetime')

        context['current_sort'] = self.request.GET.get('sort', 'created')
        context['current_filter'] = self.request.GET.get('filter', 'all')
        context['pfp'] = profile.profile_image
        context['profile'] = profile
        context['destination'] = destination
        context['transportations'] = transportations
        context['back_url'] = reverse('destination', args=[destination.pk])
        context['current_view'] = collection_view(self.request)
        context['current_filter'] = self.request.GET.get('filter', 'all')
        context['search_icon'] = reverse('search')

        return context

class TransportationDetailView(AdventureAccessMixin, DetailView):
    permission_model = Transportation
    required_role = 'view'

    '''show details of a specific transportation item'''

    model = Transportation
    template_name = 'project/transportation.html'
    context_object_name = 'transportation'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)

        pk = self.kwargs['pk']
        transportation = Transportation.objects.get(pk=pk)
        profile = self.get_profile()

        context['profile'] = profile
        context['transportation'] = transportation
        context['back_url'] = reverse('destination', args=[transportation.destination.pk])
        context['pfp'] = profile.profile_image
        context['search_icon'] = reverse('search')

        adventure = transportation.destination.adventure
        context['adventure'] = adventure
        context['more_adventures'] = profile.get_accessible_adventures().exclude(pk=adventure.pk)[:3]

        return context

class CreateTransportationView(AdventureAccessMixin, CreateView):
    permission_model = Destination
    required_role = 'edit'

    '''view to handle transportation creation'''

    form_class = CreateTransportationForm
    template_name = 'project/create_transportation.html'

    def form_valid(self, form):
        pk = self.kwargs['pk']
        destination = Destination.objects.get(pk=pk)

        start = form.cleaned_data.get('start_datetime')
        end = form.cleaned_data.get('end_datetime')

        #ensure that date of transp is within the dates of its associated destination
        if start and start.date() < destination.arrival_date:
            form.add_error('start_datetime', "Start date cannot be before the destination arrival date.")
            return self.form_invalid(form)

        if end and end.date() > destination.departure_date:
            form.add_error('end_datetime', "End date cannot be after the destination departure date.")
            return self.form_invalid(form)

        form.instance.destination = destination
        form.instance.last_edited_by = self.get_profile()
        return super().form_valid(form)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)

        pk = self.kwargs['pk']
        destination = Destination.objects.get(pk=pk)
        profile = self.get_profile()

        context['pfp'] = profile.profile_image
        context['profile'] = profile
        context['destination'] = destination
        context['back_url'] = reverse('destination', args=[destination.pk])
        context['search_icon'] = reverse('search')

        return context

    def get_success_url(self):
        pk = self.kwargs['pk']
        destination = Destination.objects.get(pk=pk)
        return reverse('destination', args=[destination.pk])

class UpdateTransportationView(AdventureAccessMixin, EditLogMixin, UpdateView):
    permission_model = Transportation
    required_role = 'edit'

    '''view to handle transportation updates'''

    model = Transportation
    form_class = UpdateTransportationForm
    template_name = 'project/update_transportation.html'

    def form_valid(self, form):
        transportation = self.get_object()
        destination = transportation.destination

        start = form.cleaned_data.get('start_datetime')
        end = form.cleaned_data.get('end_datetime')

        #ensure that date of transp is within the dates of its associated destination
        if start and start.date() < destination.arrival_date:
            form.add_error('start_datetime', "Start date cannot be before the destination arrival date.")
            return self.form_invalid(form)

        if end and end.date() > destination.departure_date:
            form.add_error('end_datetime', "End date cannot be after the destination departure date.")
            return self.form_invalid(form)

        form.instance.destination = destination
        form.instance.last_edited_by = self.get_profile()
        return super().form_valid(form)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)

        pk = self.kwargs['pk']
        transportation = Transportation.objects.get(pk=pk)
        profile = self.get_profile()

        context['pfp'] = profile.profile_image
        context['profile'] = profile
        context['back_url'] = reverse('transportation', args=[transportation.pk])
        context['transportation'] = transportation
        context['search_icon'] = reverse('search')

        return context

    def get_success_url(self):
        transportation = self.object
        return reverse('transportation', kwargs={'pk': transportation.pk})

class DeleteTransportationView(ConfirmationMixin, AdventureAccessMixin, DeleteView):
    permission_model = Transportation
    required_role = 'owner'

    '''view to handle transportation deletion'''

    model = Transportation
    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)

        pk = self.kwargs['pk']
        transportation = Transportation.objects.get(pk=pk)
        profile = self.get_profile()

        context['pfp'] = profile.profile_image
        context['profile'] = profile
        context['transportation'] = transportation
        context['back_url'] = reverse('destination', args=[transportation.destination.pk])
        context['search_icon'] = reverse('search')

        return context

    def get_success_url(self):
        transportation = self.object
        return reverse('destination', args=[transportation.destination.pk])

#lodging views
class LodgingListView(AdventureAccessMixin, ListView):
    permission_model = Destination
    required_role = 'view'

    '''show all lodging associated with a destination'''

    model = Lodging
    template_name = 'project/lodgings.html'
    context_object_name = 'lodgings'

    def get_queryset(self):
        pk = self.kwargs['pk']
        destination = Destination.objects.get(pk=pk)
        return destination.get_all_lodging()

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)

        pk = self.kwargs['pk']
        profile = self.get_profile()
        destination = Destination.objects.get(pk=pk)
        lodgings = destination.get_all_lodging()

        filter_by = self.request.GET.get('filter', 'all')

        today = date.today()

        # filters
        #filter by departure date
        if filter_by == 'passed':
            lodgings = lodgings.filter(start_datetime__date__lte=today)
        if filter_by == 'upcoming':
            lodgings = lodgings.filter(start_datetime__date__gt=today)

        sort_by = self.request.GET.get('sort', 'created')
        #sorting
        if sort_by == 'start':
            lodgings = lodgings.order_by('start_datetime')
        elif sort_by == 'created':
            lodgings = lodgings.order_by('-timestamp')
        else:
            lodgings = lodgings.order_by('-start_datetime')


        context['current_sort'] = self.request.GET.get('sort', 'created')
        context['current_filter'] = self.request.GET.get('filter', 'all')
        context['profile'] = profile
        context['pfp'] = profile.profile_image
        context['destination'] = destination
        context['lodgings'] = lodgings
        context['back_url'] = reverse('destination', args=[destination.pk])
        context['current_view'] = collection_view(self.request)
        context['search_icon'] = reverse('search')

        return context

class LodgingDetailView(AdventureAccessMixin, DetailView):
    permission_model = Lodging
    required_role = 'view'

    '''show details of a specific lodging item'''

    model = Lodging
    template_name = 'project/lodging.html'
    context_object_name = 'lodging'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)

        pk = self.kwargs['pk']
        lodging = Lodging.objects.get(pk=pk)
        profile = self.get_profile()

        context['profile'] = profile
        context['lodging'] = lodging
        context['back_url'] = reverse('destination', args=[lodging.destination.pk])
        context['pfp'] = profile.profile_image
        context['search_icon'] = reverse('search')

        adventure = lodging.destination.adventure
        context['adventure'] = adventure
        context['more_adventures'] = profile.get_accessible_adventures().exclude(pk=adventure.pk)[:3]

        return context

class CreateLodgingView(AdventureAccessMixin, CreateView):
    permission_model = Destination
    required_role = 'edit'

    '''view to handle lodging creation'''

    form_class = CreateLodgingForm
    template_name = 'project/create_lodging.html'

    def form_valid(self, form):
        pk = self.kwargs['pk']
        destination = Destination.objects.get(pk=pk)

        start = form.cleaned_data.get('start_datetime')
        end = form.cleaned_data.get('end_datetime')

        #ensure that date of lodging is within the dates of its associated destination
        if start and start.date() < destination.arrival_date:
            form.add_error('start_datetime', "Start date cannot be before the destination arrival date.")
            return self.form_invalid(form)

        if end and end.date() > destination.departure_date:
            form.add_error('end_datetime', "End date cannot be after the destination departure date.")
            return self.form_invalid(form)

        form.instance.destination = destination
        form.instance.last_edited_by = self.get_profile()
        return super().form_valid(form)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)

        pk = self.kwargs['pk']
        destination = Destination.objects.get(pk=pk)
        profile = self.get_profile()

        context['pfp'] = profile.profile_image
        context['profile'] = profile
        context['destination'] = destination
        context['back_url'] = reverse('destination', args=[destination.pk])
        context['search_icon'] = reverse('search')

        return context

    def get_success_url(self):
        pk = self.kwargs['pk']
        destination = Destination.objects.get(pk=pk)
        return reverse('destination', args=[destination.pk])

class UpdateLodgingView(AdventureAccessMixin, EditLogMixin, UpdateView):
    permission_model = Lodging
    required_role = 'edit'

    '''view to handle lodging updates'''

    model = Lodging
    form_class = UpdateLodgingForm
    template_name = 'project/update_lodging.html'

    def form_valid(self, form):
        lodging = self.get_object()
        destination = lodging.destination

        start = form.cleaned_data.get('start_datetime')
        end = form.cleaned_data.get('end_datetime')

        #ensure that date of lodging is within the dates of its associated destination
        if start and start.date() < destination.arrival_date:
            form.add_error('start_datetime', "Start date cannot be before the destination arrival date.")
            return self.form_invalid(form)

        if end and end.date() > destination.departure_date:
            form.add_error('end_datetime', "End date cannot be after the destination departure date.")
            return self.form_invalid(form)

        form.instance.destination = destination
        form.instance.last_edited_by = self.get_profile()
        return super().form_valid(form)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)

        pk = self.kwargs['pk']
        lodging = Lodging.objects.get(pk=pk)
        profile = self.get_profile()

        context['pfp'] = profile.profile_image
        context['profile'] = profile
        context['back_url'] = reverse('lodging', args=[lodging.pk])
        context['lodging'] = lodging
        context['search_icon'] = reverse('search')

        return context

    def get_success_url(self):
        lodging = self.object
        return reverse('lodging', kwargs={'pk': lodging.pk})

class DeleteLodgingView(ConfirmationMixin, AdventureAccessMixin, DeleteView):
    permission_model = Lodging
    required_role = 'owner'

    '''view to handle lodging deletion'''

    model = Lodging
    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)

        pk = self.kwargs['pk']
        lodging = Lodging.objects.get(pk=pk)
        profile = self.get_profile()

        context['pfp'] = profile.profile_image
        context['profile'] = profile
        context['lodging'] = lodging
        context['back_url'] = reverse('destination', args=[lodging.destination.pk])
        context['search_icon'] = reverse('search')

        return context

    def get_success_url(self):
        lodging = self.object
        return reverse('destination', args=[lodging.destination.pk])

#activity views
class ActivityListView(AdventureAccessMixin, ListView):
    permission_model = Destination
    required_role = 'view'

    '''show all activity associated with a destination'''

    model = Activity
    template_name = 'project/activities.html'
    context_object_name = 'activities'

    def get_queryset(self):
        pk = self.kwargs['pk']
        destination = Destination.objects.get(pk=pk)
        return destination.get_all_activities()

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)

        pk = self.kwargs['pk']
        profile = self.get_profile()
        destination = Destination.objects.get(pk=pk)
        activities = destination.get_all_activities()


        filter_by = self.request.GET.get('filter', 'all')


        today = date.today()

        # filters
        #filter by departure date
        if filter_by == 'passed':
            activities = activities.filter(start_datetime__date__lte=today)
        if filter_by == 'upcoming':
            activities = activities.filter(start_datetime__date__gt=today)


        sort_by = self.request.GET.get('sort', 'created')
        #sorting
        if sort_by == 'start':
            activities = activities.order_by('start_datetime')
        elif sort_by == 'created':
            activities = activities.order_by('-timestamp')
        else:
            activities = activities.order_by('-start_datetime')


        context['current_sort'] = self.request.GET.get('sort', 'created')
        context['current_filter'] = self.request.GET.get('filter', 'all')
        context['profile'] = profile
        context['pfp'] = profile.profile_image
        context['destination'] = destination
        context['activities'] = activities
        context['back_url'] = reverse('destination', args=[destination.pk])
        context['current_view'] = collection_view(self.request)
        context['search_icon'] = reverse('search')

        return context

class ActivityDetailView(AdventureAccessMixin, DetailView):
    permission_model = Activity
    required_role = 'view'

    '''show details of a specific activity item'''

    model = Activity
    template_name = 'project/activity.html'
    context_object_name = 'activity'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)

        pk = self.kwargs['pk']
        activity = Activity.objects.get(pk=pk)
        profile = self.get_profile()

        context['profile'] = profile
        context['activity'] = activity
        context['back_url'] = reverse('destination', args=[activity.destination.pk])
        context['pfp'] = profile.profile_image
        context['search_icon'] = reverse('search')
        adventure = activity.destination.adventure
        context['adventure'] = adventure
        context['more_adventures'] = profile.get_accessible_adventures().exclude(pk=adventure.pk)[:3]

        return context

class CreateActivityView(AdventureAccessMixin, CreateView):
    permission_model = Destination
    required_role = 'edit'

    '''view to handle activity creation'''

    form_class = CreateActivityForm
    template_name = 'project/create_activity.html'

    def form_valid(self, form):
        pk = self.kwargs['pk']
        destination = Destination.objects.get(pk=pk)

        start = form.cleaned_data.get('start_datetime')
        end = form.cleaned_data.get('end_datetime')

        #ensure that date of activity is within the dates of its associated destination
        if start and start.date() < destination.arrival_date:
            form.add_error('start_datetime', "Start date cannot be before the destination arrival date.")
            return self.form_invalid(form)

        if end and end.date() > destination.departure_date:
            form.add_error('end_datetime', "End date cannot be after the destination departure date.")
            return self.form_invalid(form)

        form.instance.destination = destination
        form.instance.last_edited_by = self.get_profile()
        return super().form_valid(form)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)

        pk = self.kwargs['pk']
        destination = Destination.objects.get(pk=pk)
        profile = self.get_profile()

        context['pfp'] = profile.profile_image
        context['profile'] = profile
        context['destination'] = destination
        context['back_url'] = reverse('destination', args=[destination.pk])
        context['search_icon'] = reverse('search')

        return context

    def get_success_url(self):
        pk = self.kwargs['pk']
        destination = Destination.objects.get(pk=pk)
        return reverse('destination', args=[destination.pk])

class UpdateActivityView(AdventureAccessMixin, EditLogMixin, UpdateView):
    permission_model = Activity
    required_role = 'edit'

    '''view to handle activity updates'''

    model = Activity
    form_class = UpdateActivityForm
    template_name = 'project/update_activity.html'

    def form_valid(self, form):
        activity = self.get_object()
        destination = activity.destination

        #ensure that date of activity is within the dates of its associated destination
        start = form.cleaned_data.get('start_datetime')
        end = form.cleaned_data.get('end_datetime')

        if start and start.date() < destination.arrival_date:
            form.add_error('start_datetime', "Start date cannot be before the destination arrival date.")
            return self.form_invalid(form)

        if end and end.date() > destination.departure_date:
            form.add_error('end_datetime', "End date cannot be after the destination departure date.")
            return self.form_invalid(form)

        form.instance.destination = destination
        form.instance.last_edited_by = self.get_profile()
        return super().form_valid(form)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)

        pk = self.kwargs['pk']
        activity = Activity.objects.get(pk=pk)
        profile = self.get_profile()

        context['pfp'] = profile.profile_image
        context['profile'] = profile
        context['back_url'] = reverse('activity', args=[activity.pk])
        context['activity'] = activity
        context['search_icon'] = reverse('search')

        return context

    def get_success_url(self):
        activity = self.object
        return reverse('activity', kwargs={'pk': activity.pk})

class DeleteActivityView(ConfirmationMixin, AdventureAccessMixin, DeleteView):
    permission_model = Activity
    required_role = 'owner'

    '''view to handle activity deletion'''

    model = Activity
    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)

        pk = self.kwargs['pk']
        activity = Activity.objects.get(pk=pk)
        profile = self.get_profile()

        context['pfp'] = profile.profile_image
        context['profile'] = profile
        context['activity'] = activity
        context['back_url'] = reverse('destination', args=[activity.destination.pk])
        context['search_icon'] = reverse('search')

        return context

    def get_success_url(self):
        activity = self.object
        return reverse('destination', args=[activity.destination.pk])

#packing views
class PackingListView(AdventureAccessMixin, ListView):
    permission_model = Adventure
    required_role = 'view'

    '''show all packing items associated with an adventure'''

    model = PackingItem
    template_name = 'project/packing_list.html'
    context_object_name = 'packing'

    def get_queryset(self):
        '''filter the packing checklist by status, category, or item name'''
        packing = self.access_adventure.get_all_packing_list()
        value = self.request.GET.get('filter', 'all')
        category = self.request.GET.get('category', 'all')
        query = self.request.GET.get('q', '').strip()[:100]
        if value == 'packed':
            packing = packing.filter(isPacked=True)
        elif value == 'unpacked':
            packing = packing.filter(isPacked=False)
        elif value in dict(PackingItem.TYPE_CHOICES):
            packing = packing.filter(item_type=value)
        if category in dict(PackingItem.TYPE_CHOICES):
            packing = packing.filter(item_type=category)
        if query:
            packing = packing.filter(item__icontains=query)
        return packing.order_by('isPacked', 'item_type', 'item')

    def post(self, request, *args, **kwargs):
        '''editors can mark one item packed without opening its edit page'''
        profile = self.get_profile()
        adventure = self.access_adventure
        if not adventure.can_edit(profile):
            raise Http404('Adventure not found.')
        item_id = request.POST.get('item_id', '')
        packed = request.POST.get('packed')
        if not item_id.isdecimal() or packed not in ['yes', 'no']:
            return HttpResponseBadRequest('Choose an item and packing status.')
        item = get_object_or_404(PackingItem, pk=item_id, adventure=adventure)
        before = edit_values(item)
        item.isPacked = packed == 'yes'
        item.save(update_fields=['isPacked'])
        log_edit(item, profile, before)
        return redirect(request.get_full_path())

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)

        pk = self.kwargs['pk']
        adventure = Adventure.objects.get(pk=pk)
        profile = self.get_profile()

        context['profile'] = profile
        context['pfp'] = profile.profile_image
        context['adventure'] = adventure
        context['back_url'] = reverse('adventure', args=[adventure.pk]) #back to the adventure page
        context['current_view'] = collection_view(self.request)
        context['current_filter'] = self.request.GET.get('filter', 'all')
        context['search_icon'] = reverse('search')

        all_items = list(adventure.get_all_packing_list())
        visible = list(context['packing'])
        context['packing_groups'] = [{'value': value, 'label': label, 'items': [item for item in visible if item.item_type == value]} for value, label in PackingItem.TYPE_CHOICES]
        context['packing_total'] = len(all_items)
        context['packing_done'] = sum(item.isPacked for item in all_items)
        context['packing_percent'] = round(100 * context['packing_done'] / len(all_items)) if all_items else 0
        context['packing_templates'] = PackingTemplate.objects.filter(profile=profile)
        context['packing_action'] = self.request.get_full_path()
        context['category_choices'] = PackingItem.TYPE_CHOICES
        context['current_category'] = self.request.GET.get('category', 'all')
        context['packing_query'] = self.request.GET.get('q', '')[:100]
        return context

class PackingDetailView(AdventureAccessMixin, DetailView):
    permission_model = PackingItem
    required_role = 'view'

    '''show details of a specific packing item'''

    model = PackingItem
    template_name = 'project/packing_item.html'
    context_object_name = 'item'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)

        pk = self.kwargs['pk']
        packing = PackingItem.objects.get(pk=pk)
        profile = self.get_profile()

        context['profile'] = profile
        context['transportation'] = packing
        context['back_url'] = reverse('adventure', args=[packing.adventure.pk])
        context['pfp'] = profile.profile_image
        context['search_icon'] = reverse('search')

        return context

class UpdatePackingView(AdventureAccessMixin, EditLogMixin, UpdateView):
    permission_model = PackingItem
    required_role = 'edit'

    ''' view to handle packing updates '''
    model = PackingItem
    form_class= UpdatePackingForm
    template_name = "project/update_item.html"

    def get_context_data(self, **kwargs):
        #call super
        context = super().get_context_data(**kwargs)

        #get pk
        pk = self.kwargs['pk']

        #find comm obj
        item = PackingItem.objects.get(pk=pk)
        adventure = item.adventure

        #add to context data
        profile = self.get_profile()

        context['pfp'] = profile.profile_image
        context['profile'] = profile
        context['back_url'] = reverse('packing_item', args=[item.pk])
        context['adventure'] = adventure
        context['search_icon'] = reverse('search')
        context['item'] = item

        return context

    def get_success_url(self):
        ''' return to packing page upon successful deletion '''
        #find pk
        #find comm obj
        item = self.object
        return reverse('packing_item', kwargs={'pk':item.pk})


class CreatePackingView(AdventureAccessMixin, CreateView):
    permission_model = Adventure
    required_role = 'edit'

    '''view to handle packing creation'''

    form_class = CreatePackingForm
    template_name = 'project/create_item.html'

    def get_initial(self):
        initial = super().get_initial()
        category = self.request.GET.get('category', '')
        if category in dict(PackingItem.TYPE_CHOICES):
            initial['item_type'] = category
        return initial

    def form_valid(self,form):
        pk = self.kwargs['pk']
        adventure = Adventure.objects.get(pk=pk)

        form.instance.adventure = adventure
        return super().form_valid(form)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)

        pk = self.kwargs['pk']
        adventure = Adventure.objects.get(pk=pk)
        profile = self.get_profile()

        context['pfp'] = profile.profile_image
        context['profile'] = profile
        context['back_url'] = reverse('adventure', args=[adventure.pk]) + '?tab=packing'
        context['search_icon'] = reverse('search')
        context['adventure'] = adventure

        return context

    def get_success_url(self):
        pk = self.kwargs['pk']
        adventure = Adventure.objects.get(pk=pk)
        return reverse('adventure', args=[adventure.pk]) + '?tab=packing'

class DeletePackingView(ConfirmationMixin, AdventureAccessMixin, DeleteView):
    permission_model = PackingItem
    required_role = 'owner'

    ''' view to handle packing deletion '''
    model = PackingItem
    def get_context_data(self, **kwargs):
        #call super
        context = super().get_context_data(**kwargs)

        #get pk
        pk = self.kwargs['pk']

        #find comm obj
        item = PackingItem.objects.get(pk=pk)

        #add to context data
        profile = self.get_profile()

        context['pfp'] = profile.profile_image
        context['profile'] = profile
        context['item'] = item
        context['search_icon'] = reverse('search')
        context['back_url'] = reverse('adventure', args=[item.adventure.pk])

        return context

    def get_success_url(self):
        ''' return to adventure page upon successful deletion'''
        packing = self.object
        return reverse('adventure', args=[packing.adventure.pk])


#search view
class SearchView(ProfileRequiredMixin, ListView):
    '''search owned/shared content this profile is allowed to access'''

    template_name = 'project/search_results.html'
    context_object_name = 'destinations'

    def dispatch(self, request, *args, **kwargs):
        if not request.user.is_authenticated:
            return self.handle_no_permission()
        self.profile = self.get_profile()
        self.results = request.GET.get('results', '').strip()
        self.current_scope = request.GET.get('scope', 'all')
        if self.current_scope not in ['all', 'owned', 'shared']:
            self.current_scope = 'all'

        self.adventures = self.profile.get_accessible_adventures()
        if self.current_scope == 'owned':
            self.adventures = self.adventures.filter(profile=self.profile)
        elif self.current_scope == 'shared':
            self.adventures = self.adventures.exclude(profile=self.profile)

        if not self.results:
            context = {'profile': self.profile, 'pfp': self.profile.profile_image, 'back_url': reverse('home'), 'search_icon': reverse('search'), 'current_scope': self.current_scope, 'results': self.results}
            return render(request, 'project/search.html', context)
        return super().dispatch(request, *args, **kwargs)

    def get_queryset(self):
        role = AdventureMember.objects.filter(adventure_id=OuterRef('adventure_id'), profile=self.profile).values('role')[:1]
        return Destination.objects.filter(adventure__in=self.adventures, location__icontains=self.results).select_related('adventure__profile__user').annotate(member_role=Subquery(role)).order_by('-timestamp')

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        res = self.results
        adventures = self.adventures
        role = AdventureMember.objects.filter(adventure_id=OuterRef('pk'), profile=self.profile).values('role')[:1]
        child_role = AdventureMember.objects.filter(adventure_id=OuterRef('destination__adventure_id'), profile=self.profile).values('role')[:1]

        context['profile'] = self.profile
        context['pfp'] = self.profile.profile_image
        context['back_url'] = reverse('home')
        context['search_icon'] = reverse('search')
        context['results'] = res
        context['current_scope'] = self.current_scope
        context['destinations'] = self.object_list
        context['adventures'] = adventures.filter(title__icontains=res).select_related('profile__user').annotate(member_role=Subquery(role)).order_by('-date_created')
        context['activities'] = Activity.objects.filter(destination__adventure__in=adventures, location__icontains=res).select_related('destination__adventure__profile__user').annotate(member_role=Subquery(child_role)).order_by('-timestamp')
        context['lodgings'] = Lodging.objects.filter(destination__adventure__in=adventures, location__icontains=res).select_related('destination__adventure__profile__user').annotate(member_role=Subquery(child_role)).order_by('-timestamp')
        context['journals'] = JournalEntry.objects.filter(destination__adventure__in=adventures, title__icontains=res).select_related('destination__adventure__profile__user').annotate(member_role=Subquery(child_role)).order_by('-timestamp')
        context['transportations'] = (
            Transportation.objects.filter(destination__adventure__in=adventures, location__icontains=res) |
            Transportation.objects.filter(destination__adventure__in=adventures, final_location__icontains=res)
        ).distinct().select_related('destination__adventure__profile__user').annotate(member_role=Subquery(child_role))
        return context

#miscellaneous
class PrintItineraryView(AdventureAccessMixin, TemplateView):
    permission_model = Adventure
    required_role = 'view'

    '''allow users to export the items in their itinerary'''
    template_name = 'project/print_itinerary.html'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)

        adventure = Adventure.objects.get(pk=self.kwargs['pk'])
        itinerary = adventure.get_all_itinerary_items()

        grouped_itinerary = OrderedDict()

        for item in itinerary:
            day = item.start_datetime.date()

            if day not in grouped_itinerary:
                grouped_itinerary[day] = []

            grouped_itinerary[day].append(item)

        profile = self.get_profile()

        context['adventure'] = adventure
        context['itinerary'] = grouped_itinerary
        context['trip_packet'] = trip_snapshot(adventure)
        context['print_sections'] = [{'key':key,'label':label} for key,label in [('destinations','Destinations'),('planning','Planning'),('itinerary','Itinerary / bookings'),('budget','Budget'),('packing','Packing'),('journals','Journals')]]
        context['profile'] = profile
        context['pfp'] = profile.profile_image
        context['back_url'] = reverse('adventure', args=[adventure.pk])
        context['search_icon'] = reverse('search')

        return context

#friends and profile sharing views
class ProfileShareView(ProfileRequiredMixin, TemplateView):
    template_name = 'project/profile_share.html'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        profile = self.get_profile()
        link, created = ProfileShareLink.objects.get_or_create(profile=profile)
        context['profile'] = profile
        context['pfp'] = profile.profile_image
        context['share_url'] = self.request.build_absolute_uri(reverse('connect_profile', args=[link.token]))
        context['back_url'] = reverse('profile')
        return context

class ProfileQRView(ProfileRequiredMixin, View):
    def get(self, request, *args, **kwargs):
        import qrcode
        from qrcode.image.svg import SvgPathImage
        link, created = ProfileShareLink.objects.get_or_create(profile=self.get_profile())
        url = request.build_absolute_uri(reverse('connect_profile', args=[link.token]))
        image = qrcode.make(url, image_factory=SvgPathImage)
        output = BytesIO()
        image.save(output)
        response = HttpResponse(output.getvalue(), content_type='image/svg+xml')
        response['Cache-Control'] = 'private, no-store'
        return response

class ConnectProfileView(ProfileRequiredMixin, TemplateView):
    template_name = 'project/connect_profile.html'

    def get_shared_profile(self):
        return get_object_or_404(ProfileShareLink.objects.select_related('profile__user'), token=self.kwargs['token']).profile

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        profile = self.get_profile()
        shared = self.get_shared_profile()
        context['profile'] = profile
        context['pfp'] = profile.profile_image
        context['shared_profile'] = shared
        context['connection'] = FriendRequest.objects.filter(pair_key=FriendRequest.get_pair_key(profile, shared)).first()
        context['back_url'] = reverse('friends')
        return context

    @transaction.atomic
    def post(self, request, *args, **kwargs):
        profile = self.get_profile()
        shared = self.get_shared_profile()
        if profile.pk == shared.pk:
            return HttpResponseBadRequest('You cannot add yourself.')
        # Lock the pair in a consistent order for requests sent simultaneously.
        list(Profile.objects.select_for_update().filter(pk__in=[profile.pk, shared.pk]).order_by('pk'))
        connection, created = FriendRequest.objects.get_or_create(pair_key=FriendRequest.get_pair_key(profile, shared), defaults={'from_profile': profile, 'to_profile': shared})
        if not created and connection.status in ['declined', 'cancelled']:
            connection.from_profile = profile
            connection.to_profile = shared
            connection.status = 'pending'
            connection.save()
        return redirect('connect_profile', token=kwargs['token'])

class FriendsView(ProfileRequiredMixin, TemplateView):
    template_name = 'project/friends.html'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        profile = self.get_profile()
        context['profile'] = profile
        context['pfp'] = profile.profile_image
        context['friends'] = profile.get_friends()
        context['friendships'] = FriendRequest.objects.filter(Q(from_profile=profile) | Q(to_profile=profile), status='accepted').select_related('from_profile__user', 'to_profile__user')
        context['incoming'] = FriendRequest.objects.filter(to_profile=profile, status='pending').select_related('from_profile__user')
        context['outgoing'] = FriendRequest.objects.filter(from_profile=profile, status='pending').select_related('to_profile__user')
        context['back_url'] = reverse('profile')
        return context

    @transaction.atomic
    def post(self, request, *args, **kwargs):
        profile = self.get_profile()
        request_id = request.POST.get('request_id', '')
        if not request_id.isdecimal():
            raise Http404('Request not found.')
        connection = get_object_or_404(FriendRequest.objects.filter(Q(from_profile=profile) | Q(to_profile=profile)), pk=request_id)
        list(Profile.objects.select_for_update().filter(pk__in=[connection.from_profile_id, connection.to_profile_id]).order_by('pk'))
        connection = FriendRequest.objects.select_for_update().get(pk=connection.pk)
        action = request.POST.get('action')

        if action in ['accept', 'decline'] and connection.to_profile_id == profile.pk and connection.status == 'pending':
            connection.status = 'accepted' if action == 'accept' else 'declined'
        elif action == 'cancel' and connection.from_profile_id == profile.pk and connection.status == 'pending':
            connection.status = 'cancelled'
        elif action == 'remove' and connection.status == 'accepted':
            connection.status = 'cancelled'
        else:
            return HttpResponseBadRequest('This request cannot be changed.')

        connection.save()
        return redirect('friends')

class AdventureMembersView(AdventureAccessMixin, TemplateView):
    '''owner manages members and sends invitations to accepted friends'''
    template_name = 'project/adventure_members.html'
    permission_model = Adventure
    required_role = 'owner'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        profile = self.get_profile()
        adventure = self.access_adventure
        context['adventure'] = adventure
        context['members'] = adventure.members.select_related('profile__user').order_by('profile__user__username')
        context['pending_invitations'] = adventure.invitations.filter(status='pending').select_related('to_profile__user')
        context['form'] = kwargs.get('form', AdventureInvitationForm(profile))
        context['profile'] = profile
        context['pfp'] = profile.profile_image
        context['back_url'] = reverse('adventure', args=[adventure.pk])
        context['back_url'] = reverse('adventure', args=[adventure.pk])
        return context

    @transaction.atomic
    def post(self, request, *args, **kwargs):
        profile = self.get_profile()
        adventure = Adventure.objects.select_for_update().get(pk=self.access_adventure.pk)
        action = request.POST.get('action')
        form = AdventureInvitationForm(profile, request.POST)

        if action == 'invite':
            if form.is_valid():
                friend = form.cleaned_data['friend']
                if friend.pk == adventure.profile_id or adventure.members.filter(profile=friend).exists():
                    form.add_error('friend', 'That person already has access.')
                else:
                    invitation, created = AdventureInvitation.objects.get_or_create(adventure=adventure, to_profile=friend, defaults={'invited_by': profile, 'role': form.cleaned_data['role']})
                    if not created and invitation.status == 'pending':
                        form.add_error('friend', 'An invitation is already pending.')
                    else:
                        if not created:
                            invitation.invited_by = profile
                            invitation.role = form.cleaned_data['role']
                            invitation.status = 'pending'
                            invitation.save()
                        return redirect('adventure_members', pk=adventure.pk)
            return self.render_to_response(self.get_context_data(form=form), status=400)

        if action == 'cancel_invitation':
            invitation_id = request.POST.get('invitation_id', '')
            if not invitation_id.isdecimal():
                raise Http404('Invitation not found.')
            invitation = get_object_or_404(AdventureInvitation, pk=invitation_id, adventure=adventure, status='pending')
            invitation.status = 'cancelled'
            invitation.save(update_fields=['status', 'updated_at'])
            return redirect('adventure_members', pk=adventure.pk)

        if action in ['update', 'remove']:
            member_id = request.POST.get('member_id', '')
            if not member_id.isdecimal():
                raise Http404('Member not found.')
            member = get_object_or_404(AdventureMember, pk=member_id, adventure=adventure)
            if action == 'remove':
                member.delete()
            else:
                role = request.POST.get('role')
                if role not in ['viewer', 'editor']:
                    return HttpResponseBadRequest('Choose viewer or editor.')
                member.role = role
                member.save(update_fields=['role'])
            return redirect('adventure_members', pk=adventure.pk)
        return HttpResponseBadRequest('Choose a valid action.')

class AdventureInvitationsView(ProfileRequiredMixin, TemplateView):
    template_name = 'project/adventure_invitations.html'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        profile = self.get_profile()
        context['profile'] = profile
        context['pfp'] = profile.profile_image
        context['invitations'] = profile.adventure_invitations.filter(status='pending').select_related('adventure', 'invited_by__user')
        context['back_url'] = reverse('friends')
        return context

    @transaction.atomic
    def post(self, request, *args, **kwargs):
        profile = self.get_profile()
        invitation_id = request.POST.get('invitation_id', '')
        if not invitation_id.isdecimal():
            raise Http404('Invitation not found.')
        invitation = get_object_or_404(AdventureInvitation, pk=invitation_id, to_profile=profile)
        adventure = Adventure.objects.select_for_update().get(pk=invitation.adventure_id)
        invitation = get_object_or_404(AdventureInvitation.objects.select_for_update(), pk=invitation.pk, to_profile=profile, status='pending')
        action = request.POST.get('action')
        if action not in ['accept', 'decline']:
            return HttpResponseBadRequest('Choose accept or decline.')

        if action == 'accept':
            if invitation.invited_by_id != adventure.profile_id or not profile.get_friends().filter(pk=adventure.profile_id).exists():
                invitation.status = 'cancelled'
                invitation.save(update_fields=['status', 'updated_at'])
                return HttpResponseBadRequest('This invitation is no longer valid.')
            if invitation.role not in ['viewer', 'editor']:
                return HttpResponseBadRequest('Invalid invitation role.')
            if profile.pk != adventure.profile_id:
                AdventureMember.objects.get_or_create(adventure=adventure, profile=profile, defaults={'role': invitation.role})
            invitation.status = 'accepted'
        else:
            invitation.status = 'declined'
        invitation.save(update_fields=['status', 'updated_at'])
        return redirect('adventure_invitations')

# Email verification and password recovery

recovery_logger = logging.getLogger(__name__)

def recovery_ready():
    return len(getattr(settings, 'RECOVERY_TOKEN_SECRET', '')) >= 32

def recovery_origin():
    origin = settings.ARCHIVE_PUBLIC_ORIGIN.rstrip('/')
    parts = urlsplit(origin)
    if parts.scheme not in ['http', 'https'] or not parts.netloc or parts.path or parts.query or parts.fragment or parts.username:
        raise ImproperlyConfigured('ARCHIVE_PUBLIC_ORIGIN must be an origin such as https://cs-webapps.bu.edu, without a path.')
    return origin

def recovery_email_context(request):
    profile = None
    if request.user.is_authenticated:
        profile = Profile.objects.filter(user=request.user).only('recovery_email', 'pending_email').first()
    current_page = request.resolver_match.url_name if request.resolver_match else ''
    return {
        'show_recovery_email_prompt': bool(profile and not profile.recovery_email and current_page not in ['recovery_email', 'verify_recovery_email']),
        'recovery_email_pending': bool(profile and profile.pending_email),
    }

def queue_verification_email(request, profile):
    if not recovery_ready():
        messages.warning(request, 'Your account is saved, but email verification is temporarily unavailable. You can try again from your profile.')
        return
    now = timezone.now()
    recent = now - timedelta(seconds=60)
    if (profile.email_sent_at and profile.email_sent_at > recent) or Profile.objects.filter(pending_email=profile.pending_email, email_sent_at__gt=recent).exclude(pk=profile.pk).exists():
        messages.info(request, 'A verification email was recently sent. Please wait a minute before requesting another.')
        return
    profile.email_sent_at = now
    profile.save(update_fields=['email_sent_at'])
    token = signing.dumps({'profile': profile.pk, 'email': profile.pending_email, 'nonce': str(profile.email_token)}, key=settings.RECOVERY_TOKEN_SECRET, salt='project.recovery-email')
    url = recovery_origin() + reverse('verify_recovery_email', args=[token])
    email = profile.pending_email
    nonce = profile.email_token
    text = render_to_string('project/verify_email_message.txt', {'username': profile.user.username, 'verify_url': url})

    def deliver():
        try:
            send_mail('Verify your Adventure Archive email', text, settings.DEFAULT_FROM_EMAIL, [email], fail_silently=False)
            messages.success(request, 'Check your inbox for a verification link. It expires in 24 hours.')
        except Exception:
            recovery_logger.exception('Could not send a recovery-email verification message.')
            Profile.objects.filter(pk=profile.pk, email_token=nonce).update(email_sent_at=None)
            messages.error(request, 'We couldn’t send the verification email right now. You can try again from your profile.')

    transaction.on_commit(deliver)

@method_decorator(sensitive_post_parameters('current_password'), name='dispatch')
class RecoveryEmailView(ProfileRequiredMixin, TemplateView):
    template_name = 'project/recovery_email.html'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        profile = self.get_profile()
        context['profile'] = profile
        context['pfp'] = profile.profile_image
        context['back_url'] = reverse('profile')
        context['form'] = kwargs.get('form', RecoveryEmailForm(profile=profile))
        return context

    @transaction.atomic
    def post(self, request, *args, **kwargs):
        profile = Profile.objects.select_for_update().select_related('user').get(pk=self.get_profile().pk)
        action = request.POST.get('action', 'save')
        if action == 'cancel':
            profile.pending_email = ''
            profile.email_token = uuid.uuid4()
            profile.save(update_fields=['pending_email', 'email_token'])
            messages.info(request, 'Pending email verification cancelled.')
        elif action == 'resend':
            if not profile.pending_email:
                return HttpResponseBadRequest('There is no pending email to verify.')
            queue_verification_email(request, profile)
        elif action == 'save':
            form = RecoveryEmailForm(request.POST, profile=profile)
            if not form.is_valid():
                return self.render_to_response(self.get_context_data(form=form), status=400)
            email = form.cleaned_data['email']
            if email == profile.recovery_email:
                form.add_error('email', 'This email is already verified.')
                return self.render_to_response(self.get_context_data(form=form), status=400)
            if email != profile.pending_email:
                profile.pending_email = email
                profile.email_token = uuid.uuid4()
                # Keep the send cooldown when changing a pending address.
                profile.save(update_fields=['pending_email', 'email_token'])
            queue_verification_email(request, profile)
        else:
            return HttpResponseBadRequest('Choose a valid action.')
        return redirect('recovery_email')


@method_decorator(never_cache, name='dispatch')
class VerifyRecoveryEmailView(ProfileRequiredMixin, TemplateView):
    template_name = 'project/verify_email.html'

    def valid_token(self, profile):
        if not recovery_ready():
            return False
        try:
            data = signing.loads(self.kwargs['token'], key=settings.RECOVERY_TOKEN_SECRET, salt='project.recovery-email', max_age=86400, fallback_keys=[])
        except signing.BadSignature:
            return False
        return bool(profile.pending_email and data.get('profile') == profile.pk and data.get('email') == profile.pending_email and data.get('nonce') == str(profile.email_token))

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        profile = self.get_profile()
        context['profile'] = profile
        context['pfp'] = profile.profile_image
        context['back_url'] = reverse('recovery_email')
        context['valid_link'] = self.valid_token(profile)
        return context

    def post(self, request, *args, **kwargs):
        try:
            with transaction.atomic():
                profile = Profile.objects.select_for_update().select_related('user').get(pk=self.get_profile().pk)
                if not self.valid_token(profile):
                    return self.render_to_response(self.get_context_data(), status=400)
                if Profile.objects.filter(recovery_email__iexact=profile.pending_email).exclude(pk=profile.pk).exists():
                    messages.error(request, 'This address is already being used for recovery by another account. Please choose another email.')
                    return redirect('recovery_email')
                profile.recovery_email = profile.pending_email.lower()
                profile.pending_email = ''
                profile.email_token = uuid.uuid4()
                profile.email_sent_at = None
                profile.reset_email_sent_at = None
                profile.save(update_fields=['recovery_email', 'pending_email', 'email_token', 'email_sent_at', 'reset_email_sent_at'])
                profile.user.email = profile.recovery_email
                profile.user.save(update_fields=['email'])
        except IntegrityError:
            messages.error(request, 'This email is already being used for recovery. Please choose another address.')
            return redirect('recovery_email')
        messages.success(request, 'Your recovery email is verified. You can now use it if you forget your username or password.')
        return redirect('recovery_email')

class RecoveryTokenGenerator(PasswordResetTokenGenerator):
    # Recovery links use a separate private key, not a key committed with the coursework.
    @property
    def secret(self):
        if not recovery_ready():
            raise ImproperlyConfigured('Configure a private RECOVERY_TOKEN_SECRET before enabling account recovery.')
        return settings.RECOVERY_TOKEN_SECRET

    @property
    def secret_fallbacks(self):
        return []

    def _make_hash_value(self, user, timestamp):
        email = Profile.objects.filter(user=user).values_list('recovery_email', flat=True).first() or ''
        return super()._make_hash_value(user, timestamp) + email

recovery_tokens = RecoveryTokenGenerator()

class ArchivePasswordResetView(auth_views.PasswordResetView):
    form_class = RecoveryPasswordResetForm
    template_name = 'project/password_reset.html'
    email_template_name = 'project/password_reset_message.txt'
    subject_template_name = 'project/password_reset_subject.txt'
    token_generator = recovery_tokens

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['back_url'] = reverse('project_login')
        return context

    def form_valid(self, form):
        if not recovery_ready():
            form.add_error(None, 'Account recovery is temporarily unavailable. Please try again later.')
            return self.form_invalid(form)
        origin = urlsplit(recovery_origin())
        form.save(domain_override=origin.netloc, use_https=origin.scheme == 'https', token_generator=self.token_generator, from_email=settings.DEFAULT_FROM_EMAIL, email_template_name=self.email_template_name, subject_template_name=self.subject_template_name, request=self.request)
        return redirect('archive_password_reset_done')

class ArchivePasswordResetConfirmView(auth_views.PasswordResetConfirmView):
    template_name = 'project/password_reset_confirm.html'
    token_generator = recovery_tokens

    def get_user(self, uidb64):
        user = super().get_user(uidb64)
        if not user or not user.is_active or not user.has_usable_password() or not recovery_ready():
            return None
        profile = Profile.objects.filter(user=user, recovery_email__isnull=False).first()
        if not profile or not profile.recovery_email or user.email.lower() != profile.recovery_email.lower():
            return None
        return user

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['back_url'] = reverse('project_login')
        return context

def edit_display(model, name, value):
    '''format a stored value for people reading the log'''
    if value is None or value == '':
        return 'Not added'
    if model is None:
        return str(value)

    try:
        field = model._meta.get_field(name)
    except FieldDoesNotExist:
        return str(value)

    if name in ['price', 'budget', 'planned_cost', 'actual_cost', 'amount_paid', 'amount']:
        return '$' + format(Decimal(str(value)), ',.2f')
    if name == 'amenities':
        labels = dict(Lodging.AMENITY_CHOICES)
        return ', '.join(labels.get(item, item) for item in value) or 'None selected'
    if field.choices:
        return str(dict(field.flatchoices).get(value, value))
    if isinstance(field, models.BooleanField):
        return 'Yes' if value else 'No'
    if isinstance(field, models.FileField):
        return PurePosixPath(str(value)).name
    if isinstance(field, (models.DateField, models.TimeField)):
        try:
            parsed = field.to_python(value)
            if isinstance(field, models.DateTimeField) and timezone.is_aware(parsed):
                parsed = timezone.localtime(parsed)
            return localize(parsed)
        except (ValueError, TypeError, ValidationError):
            return str(value)
    if name in ['price', 'budget']:
        return f'${float(value):,.2f}'
    return str(value)


class AdventureHistoryView(AdventureAccessMixin, TemplateView):
    '''show readable edits with filters and links back to trip content'''
    template_name = 'project/adventure_history.html'
    permission_model = Adventure
    required_role = 'view'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        adventure = self.access_adventure
        profile = self.get_profile()
        kinds = {
            'adventure': (Adventure, 'Adventure', 'adventure'),
            'destination': (Destination, 'Destination', 'destination'),
            'transportation': (Transportation, 'Transportation', 'transportation'),
            'activity': (Activity, 'Activity', 'activity'),
            'lodging': (Lodging, 'Accommodation', 'lodging'),
            'journalentry': (JournalEntry, 'Journal entry', 'journal'),
            'packingitem': (PackingItem, 'Packing item', 'packing_item'),
            'media': (Media, 'Media', 'media'),
            'adventuretask': (AdventureTask, 'Adventure task', 'adventure'),
            'destinationtask': (DestinationTask, 'Destination task', 'destination'),
        }
        changes = adventure.changes.select_related('edited_by__user')
        context['total_changes'] = changes.count()
        context['editors'] = changes.exclude(edited_by=None).values('edited_by_id', 'edited_by__user__username').distinct().order_by('edited_by__user__username')
        kind = self.request.GET.get('kind', '')
        editor = self.request.GET.get('editor', '')
        query = self.request.GET.get('q', '').strip()[:200]

        if kind:
            changes = changes.filter(object_type=kind) if kind in kinds else changes.none()
        if editor:
            changes = changes.filter(edited_by_id=editor) if editor.isdecimal() else changes.none()
        if query:
            changes = changes.filter(Q(object_name__icontains=query) | Q(editor_name__icontains=query))

        page = Paginator(changes, 25).get_page(self.request.GET.get('page'))
        labels = {'isCompleted': 'Completed', 'isPacked': 'Packed', 'isHighPriority': 'High priority'}

        for change in page:
            model, label, route = kinds.get(change.object_type, (None, change.object_type, None))
            change.kind_label = label
            change.action_label = {'edited': 'Edited', 'created': 'Added', 'deleted': 'Removed'}.get(change.action, change.action.capitalize())
            change.rows = []
            change.item_url = ''

            for name in change.before.keys() | change.after.keys():
                old = change.before.get(name)
                new = change.after.get(name)
                if old == new:
                    continue
                field_label = labels.get(name, name.replace('_', ' ').capitalize())
                if model and name not in labels:
                    try:
                        field_label = str(model._meta.get_field(name).verbose_name).capitalize()
                    except FieldDoesNotExist:
                        pass
                change.rows.append({'label': field_label, 'before': edit_display(model, name, old), 'after': edit_display(model, name, new)})

            change.rows.sort(key=lambda row: row['label'])
            change.field_count = len(change.rows)
            item = model.objects.filter(pk=change.object_id).first() if model and route else None

            if item:
                if isinstance(item, Adventure):
                    parent = item
                elif isinstance(item, (Destination, PackingItem, AdventureTask)):
                    parent = item.adventure
                elif isinstance(item, Media):
                    parent = item.entry.destination.adventure
                else:
                    parent = item.destination.adventure

                if parent.pk == adventure.pk:
                    if isinstance(item, AdventureTask):
                        change.item_url = reverse(route, args=[adventure.pk]) + '?tab=planning'
                    elif isinstance(item, DestinationTask):
                        change.item_url = reverse(route, args=[item.destination_id]) + '?tab=planning'
                    else:
                        change.item_url = reverse(route, args=[item.pk])

        context['adventure'] = adventure
        context['changes'] = page
        context['page_obj'] = page
        context['kind_choices'] = [(key, value[1]) for key, value in kinds.items()]
        context['current_kind'] = kind
        context['current_editor'] = editor
        context['query'] = query
        context['profile'] = profile
        context['pfp'] = profile.profile_image
        context['back_url'] = reverse('adventure', args=[adventure.pk])
        params = self.request.GET.copy()
        params.pop('page', None)
        context['filter_query'] = params.urlencode()
        return context


# Budget, flight, address lookup and trip export views
class AdventureBudgetView(AdventureDetailView):
    template_name = 'project/adventure.html'
    def get(self, request, *args, **kwargs):
        return redirect(reverse('adventure', args=[self.access_adventure.pk]) + '?tab=expenses')
    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        profile = self.get_profile()
        context.update({'profile': profile, 'pfp': profile.profile_image, 'search_icon': reverse('search'), 'adventure': self.access_adventure, 'budget': budget_data(self.access_adventure), 'expense_form': BudgetExpenseForm(), 'target_form': BudgetTargetForm(), 'active_tab': 'expenses', 'budget_action': reverse('adventure_budget', args=[self.access_adventure.pk]), 'back_url': reverse('adventure', args=[self.access_adventure.pk])})
        return context

    def save_all(self, request, adventure):
        '''validate every budget row before saving the submitted changes'''
        try:
            rows = json.loads(request.POST.get('rows', '[]'))
            targets = json.loads(request.POST.get('targets', '[]'))
        except (ValueError, TypeError):
            return JsonResponse({'errors': ['The budget could not be read. Please reload and try again.']}, status=400)
        if not isinstance(rows, list) or not isinstance(targets, list) or len(rows) > 250 or len(targets) > 20:
            return JsonResponse({'errors': ['Too many rows or invalid budget data.']}, status=400)
        pending, pending_targets, errors, seen = [], [], [], set()
        for index, row in enumerate(rows, 1):
            if not isinstance(row, dict) or any(not isinstance(value, (str, int, float, type(None))) for value in row.values()):
                return JsonResponse({'errors': ['Invalid expense row.']}, status=400)
            kind, item_id = row.get('kind'), str(row.get('item_id', ''))
            if kind not in ['new_extra', 'extra', 'transportation', 'lodging', 'activity']:
                raise Http404()
            if kind != 'new_extra' and (not item_id.isdecimal() or (kind, item_id) in seen):
                raise Http404()
            seen.add((kind, item_id))
            if kind in ['new_extra', 'extra']:
                item = BudgetExpense(adventure=adventure) if kind == 'new_extra' else get_object_or_404(BudgetExpense, pk=item_id, adventure=adventure)
                form = BudgetExpenseForm(row, instance=item)
            else:
                model = {'transportation': Transportation, 'lodging': Lodging, 'activity': Activity}[kind]
                item = get_object_or_404(model, pk=item_id, destination__adventure=adventure)
                if item.booking_status == 'not_needed':
                    errors.append(f'Row {index}: no booking is needed, so this item has no budget payment action.')
                    continue
                if item.booking_status == 'confirmed':
                    row['amount_paid'] = row.get('price', '')
                form = BudgetPaymentForm(row)
            if form.is_valid():
                if kind not in ['new_extra', 'extra'] and form.cleaned_data['amount_paid'] > form.cleaned_data['price']:
                    form.add_error('amount_paid', 'Paid cannot exceed the price.')
            if form.errors:
                errors.extend(f"Row {index}: {message}" for messages in form.errors.values() for message in messages)
            else:
                pending.append((kind, item, form))
        categories = set()
        for row in targets:
            if not isinstance(row, dict) or set(row) != {'category', 'amount'} or any(not isinstance(value, str) for value in row.values()):
                return JsonResponse({'errors': ['Invalid category limit.']}, status=400)
            form = BudgetTargetForm(row)
            if form.is_valid() and row['category'] not in categories:
                categories.add(row['category'])
                pending_targets.append(form.cleaned_data)
            else:
                errors.append('Check the category limits; categories must be valid and unique, with a nonnegative amount.')
        unchanged = sum(adventure.budget_targets.exclude(category__in=categories).values_list('amount', flat=True), Decimal(0))
        if unchanged + sum((row['amount'] for row in pending_targets), Decimal(0)) > Decimal(str(adventure.budget)):
            errors.append('Category limits cannot exceed the adventure budget. Increase the budget or reduce a limit.')
        if errors:
            return JsonResponse({'errors': errors}, status=400)
        for kind, item, form in pending:
            if kind in ['new_extra', 'extra']:
                form.save()
            else:
                before = edit_values(item)
                item.price, item.amount_paid, item.actual_cost = form.cleaned_data['price'], form.cleaned_data['amount_paid'], None
                item.last_edited_by = self.get_profile()
                item.save()
                log_edit(item, self.get_profile(), before)
        for row in pending_targets:
            adventure.budget_targets.update_or_create(category=row['category'], defaults={'amount': row['amount']})
        return JsonResponse({'url': reverse('adventure', args=[adventure.pk]) + '?tab=expenses'})

    def post(self, request, *args, **kwargs):
        if self.access_role not in ['owner', 'editor']:
            raise Http404()
        adventure = self.access_adventure
        self.object = adventure
        action = request.POST.get('action')
        if action == 'bulk':
            return self.save_all(request, adventure)
        if action in ['delete', 'edit_extra', 'payment'] and not request.POST.get('item_id', '').isdecimal():
            raise Http404()
        context = self.get_context_data(**kwargs)
        if action == 'target':
            form = BudgetTargetForm(request.POST)
            if form.is_valid():
                other = sum(adventure.budget_targets.exclude(category=form.cleaned_data['category']).values_list('amount', flat=True), Decimal(0))
                if other + form.cleaned_data['amount'] > adventure.budget:
                    form.add_error('amount', 'Category limits cannot exceed the adventure budget. Increase the trip budget or reduce another limit.')
            if form.is_valid():
                adventure.budget_targets.update_or_create(category=form.cleaned_data['category'], defaults={'amount': form.cleaned_data['amount']})
                return redirect(reverse('adventure', args=[adventure.pk]) + '?tab=expenses')
            context['target_form'] = form
        elif action == 'delete':
            if self.access_role != 'owner':
                raise Http404()
            item = get_object_or_404(BudgetExpense, pk=request.POST.get('item_id'), adventure=adventure)
            item.delete()
            return redirect(reverse('adventure', args=[adventure.pk]) + '?tab=expenses')
        elif action in ['extra', 'edit_extra']:
            instance = get_object_or_404(BudgetExpense, pk=request.POST.get('item_id'), adventure=adventure) if action == 'edit_extra' else BudgetExpense(adventure=adventure)
            form = BudgetExpenseForm(request.POST, instance=instance)
            if form.is_valid():
                form.save()
                return redirect(reverse('adventure', args=[adventure.pk]) + '?tab=expenses')
            context['expense_form'] = form
            context['editing_expense'] = instance.pk if action == 'edit_extra' else None
        elif action == 'payment':
            model = {'transportation': Transportation, 'lodging': Lodging, 'activity': Activity}.get(request.POST.get('kind'))
            if not model:
                raise Http404()
            item = get_object_or_404(model, pk=request.POST.get('item_id'), destination__adventure=adventure)
            if item.booking_status == 'not_needed':
                context['payment_errors'] = 'No booking is needed, so this item has no budget payment action.'
                return self.render_to_response(context, status=400)
            payment_values = request.POST.copy()
            mark_paid = payment_values.get('booked_paid') == 'yes'
            if mark_paid or item.booking_status == 'confirmed':
                payment_values['amount_paid'] = payment_values.get('price', '')
            form = BudgetPaymentForm(payment_values)
            if form.is_valid():
                if item.booking_status == 'confirmed' or mark_paid:
                    form.cleaned_data['amount_paid'] = form.cleaned_data['price']
                if form.cleaned_data['amount_paid'] > form.cleaned_data['price']:
                    form.add_error('amount_paid', 'Paid cannot exceed the price.')
                else:
                    before = edit_values(item)
                    if mark_paid:
                        item.booking_status = 'confirmed'
                    item.price, item.amount_paid = form.cleaned_data['price'], form.cleaned_data['amount_paid']
                    item.actual_cost = None
                    item.last_edited_by = self.get_profile()
                    item.save()
                    log_edit(item, self.get_profile(), before)
                    return redirect(reverse('adventure', args=[adventure.pk]) + '?tab=expenses')
            context['payment_errors'] = form.errors
        else:
            raise Http404()
        return self.render_to_response(context, status=400)


class FlightInformationView(AdventureAccessMixin, View):
    permission_model = Transportation
    def get(self, request, *args, **kwargs):
        item = get_object_or_404(Transportation, pk=kwargs['pk'], travel_type='flight')
        response = JsonResponse(flight_information(item))
        response['Cache-Control'] = 'private, no-store'
        return response


class AddressLookupView(ProfileRequiredMixin, View):
    '''Convert a supplied place address without exposing any stored trip data.'''
    def get(self, request, *args, **kwargs):
        query = request.GET.get('q', '').strip()
        if not 3 <= len(query) <= 500:
            return JsonResponse({'error': 'Enter a complete address.', 'results': []}, status=400)
        key = f'address-requests:{request.user.pk}'
        count = cache.get(key, 0)
        if count >= 60:
            return JsonResponse({'error': 'Please wait a minute before more searches.', 'results': []}, status=429)
        cache.set(key, count + 1, 60)
        response = JsonResponse(geocode_address(query))
        response['Cache-Control'] = 'private, no-store'
        return response


class TripExportView(AdventureAccessMixin, View):
    '''Download the same trip contents the visitor is permitted to read.'''
    def get(self, request, *args, **kwargs):
        data=trip_snapshot(self.access_adventure)
        format=kwargs['format']
        if format=='ics':
            response=HttpResponse(trip_calendar(self.access_adventure, origin=request.build_absolute_uri('/').rstrip('/')),content_type='text/calendar; charset=utf-8')
        elif format=='json':
            response=HttpResponse(json.dumps(data,cls=DjangoJSONEncoder,ensure_ascii=False,indent=2),content_type='application/json; charset=utf-8')
        elif format=='zip':
            response=HttpResponse(trip_spreadsheets(data),content_type='application/zip')
        elif format=='csv':
            buffer=io.StringIO()
            writer=csv.writer(buffer)
            for row in csv_records(data):
                writer.writerow([safe_csv_cell(value) for value in row])
            response=HttpResponse('\ufeff'+buffer.getvalue(),content_type='text/csv; charset=utf-8')
        else:
            raise Http404()
        filename = slugify(self.access_adventure.title)[:120] or 'adventure'
        response['Content-Disposition']=f'attachment; filename="{filename}.{format}"'
        response['Cache-Control']='private, no-store'
        return response


class PackingTemplateView(AdventureAccessMixin, View):
    required_role = 'edit'

    def post(self, request, *args, **kwargs):
        adventure, profile = self.access_adventure, self.get_profile()
        action = request.POST.get('action')
        if action == 'save_template':
            name = request.POST.get('name', '').strip()
            items = list(PackingItem.objects.filter(adventure=adventure).values('item', 'item_type', 'notes'))
            if not name or len(name) > 100 or not items:
                messages.error(request, 'Enter a template name (up to 100 characters) and add at least one packing item.')
            else:
                PackingTemplate.objects.create(profile=profile, name=name, items=items)
                messages.success(request, 'Packing template saved to your account.')
        elif action in ['apply_template', 'delete_template']:
            template_id = request.POST.get('template_id', '')
            if not template_id.isdecimal():
                raise Http404()
            template = get_object_or_404(PackingTemplate, pk=template_id, profile=profile)
            if action == 'delete_template':
                template.delete()
                messages.success(request, 'Packing template deleted. Trip items were kept.')
            else:
                existing = {(p.item.strip().casefold(), p.item_type) for p in PackingItem.objects.filter(adventure=adventure)}
                added = 0
                for value in template.items:
                    key = (value['item'].strip().casefold(), value['item_type'])
                    if key in existing:
                        continue
                    item = PackingItem.objects.create(adventure=adventure, item=value['item'], item_type=value['item_type'], notes=value.get('notes', ''), isPacked=False)
                    log_edit(item, profile, {}, action='created')
                    existing.add(key)
                    added += 1
                messages.success(request, f'Added {added} unpacked items; existing items were kept.')
        else:
            raise Http404()
        return redirect(reverse('adventure', args=[adventure.pk]) + '?tab=packing')


class TravelPreferencesView(ProfileRequiredMixin, TemplateView):
    template_name = 'project/travel_preferences.html'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        profile = self.get_profile()
        editing = kwargs.get('editing_program')
        programs = list(profile.travel_programs.all())
        for item in programs:
            item.edit_form = kwargs['program_form'] if editing == item.pk and kwargs.get('program_form') is not None else TravelProgramForm(instance=item)
        context.update({'profile':profile, 'pfp':profile.profile_image, 'back_url':reverse('profile'), 'programs':programs, 'preferences_form':kwargs.get('preferences_form') if kwargs.get('preferences_form') is not None else TravelPreferencesForm(instance=profile), 'program_form':kwargs.get('program_form') if not editing and kwargs.get('program_form') is not None else TravelProgramForm()})
        return context

    def post(self, request, *args, **kwargs):
        profile = self.get_profile()
        action = request.POST.get('action')
        if action == 'preferences':
            form = TravelPreferencesForm(request.POST, instance=profile)
            if not form.is_valid():
                return self.render_to_response(self.get_context_data(preferences_form=form),status=400)
            form.save()
            messages.success(request, 'Travel preferences saved.')
        elif action in ['save_program', 'delete_program']:
            program_id = request.POST.get('program_id', '')
            if program_id and not program_id.isdecimal():
                raise Http404()
            if action == 'delete_program' and not program_id:
                raise Http404()
            item = get_object_or_404(TravelProgram, pk=program_id, profile=profile) if program_id else TravelProgram(profile=profile)
            if action == 'delete_program':
                item.delete()
                messages.success(request, 'Travel program removed.')
            else:
                form = TravelProgramForm(request.POST, instance=item)
                if not form.is_valid():
                    return self.render_to_response(self.get_context_data(program_form=form,editing_program=item.pk),status=400)
                form.save()
                messages.success(request, 'Travel program saved.')
        else:
            raise Http404()
        return redirect('travel_preferences')


class DestinationCalendarView(AdventureAccessMixin, View):
    permission_model = Destination

    def get(self, request, *args, **kwargs):
        destination = get_object_or_404(Destination, pk=kwargs['pk'], adventure=self.access_adventure)
        items = [item for item in self.access_adventure.get_all_itinerary_items() if item.destination_id == destination.pk]
        response = HttpResponse(trip_calendar(self.access_adventure, items=items, origin=request.build_absolute_uri('/').rstrip('/')), content_type='text/calendar; charset=utf-8')
        response['Content-Disposition'] = f'attachment; filename="{slugify(destination.location)[:100] or "destination"}.ics"'
        response['Cache-Control'] = 'private, no-store'
        return response


class RemovePackingItemView(AdventureAccessMixin, View):
    permission_model = PackingItem
    required_role = 'owner'

    def post(self, request, *args, **kwargs):
        item = get_object_or_404(PackingItem, pk=kwargs['pk'], adventure=self.access_adventure)
        log_edit(item, self.get_profile(), edit_values(item), action='deleted')
        item.delete()
        if request.POST.get('return_to') == 'list':
            return redirect('packing_list', self.access_adventure.pk)
        return redirect(reverse('adventure',args=[self.access_adventure.pk])+'?tab=packing')
