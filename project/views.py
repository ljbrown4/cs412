#File: views.py
# Author: Leigh Brown (ljbrown4@bu.edu), 2/12/2026 + 2/19/2026
# Description: create the functions necessary to connect to html templates

from django.views.generic import ListView, DetailView, CreateView, UpdateView, DeleteView, TemplateView
from .models import *
from django.urls import reverse
from django.shortcuts import render, redirect, get_object_or_404
from django.utils import timezone
from django.http import Http404, HttpResponseBadRequest
from io import BytesIO
from django.db import transaction
from django.db.models import OuterRef, Subquery, Q, Exists
from .forms import *
from django.contrib.auth.forms import UserCreationForm
from django.contrib.auth.mixins import LoginRequiredMixin 
from django.contrib.auth import login
from django.http import HttpRequest, HttpResponse 
from django.views import View
from datetime import date

from collections import OrderedDict #looked this up
from datetime import timedelta #so that the days in between can also be populated

#email recovery
from django.conf import settings
from django.contrib import messages
from django.contrib.auth import views as auth_views
from django.contrib.auth.tokens import PasswordResetTokenGenerator
from django.core import signing
from django.core.mail import send_mail
from django.core.exceptions import ImproperlyConfigured
from django.db import IntegrityError
from django.template.loader import render_to_string
from django.utils.decorators import method_decorator
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.cache import never_cache
from urllib.parse import urlsplit
import logging
import uuid

import json
from django.core.serializers.json import DjangoJSONEncoder
from django.db import models

# Create your views here.
def edit_values(item):
    """get the fields that can appear in the edit log"""
    values = {}

    for field in item._meta.concrete_fields:
        if field.primary_key or field.is_relation: continue
        if isinstance(field, models.FileField): continue
        if field.name in ['timestamp', 'date_created', 'last_edited_at']: continue

        values[field.name] = getattr(item, field.name)

    return json.loads(json.dumps(values, cls=DjangoJSONEncoder))


def log_edit(item, profile, before):
    """save only the fields that actually changed"""
    after = edit_values(item)
    changed = [field for field in before if before[field] != after.get(field)]

    if not changed: return

    if isinstance(item, Adventure): adventure = item
    elif isinstance(item, (Destination, PackingItem)): adventure = item.adventure
    else: adventure = item.destination.adventure

    name = getattr(item, 'title', '') or getattr(item, 'location', '') or getattr(item, 'item', '') or str(item)

    AdventureChange.objects.create(
        adventure=adventure, edited_by=profile, editor_name=profile.display_name or profile.user.username,
        object_type=item._meta.model_name, object_id=item.pk, object_name=name, action='edited',
        before={field: before[field] for field in changed}, after={field: after[field] for field in changed})
    
def make_days(start, end, items):
    """Date navigation includes empty days and events spanning several days."""
    grouped = OrderedDict()
    day = start
    while day <= end:
        grouped[day] = []
        day += timedelta(days=1)
    for item in items:
        kind = 'Transportation' if isinstance(item, Transportation) else 'Activity' if isinstance(item, Activity) else 'Lodging'
        for day in grouped:
            if item.start_datetime.date() <= day <= item.end_datetime.date():
                grouped[day].append({'item': item, 'item_type': kind})
    return [{'date': day, 'events': events} for day, events in grouped.items()]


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
    """Custom mixin that requires auth and returns user profile as need """
   
    def get_profile(self): 
        """ get profile of current user"""
        return get_object_or_404(Profile, user=self.request.user)
    
    def get_login_url(self):
        return reverse('project_login')
    

class AdventureAccessMixin(ProfileRequiredMixin):
    """check the adventure before displaying or changing its contents"""
    permission_model = Adventure
    required_role = 'view'

    def dispatch(self, request, *args, **kwargs):
        if not request.user.is_authenticated: return self.handle_no_permission()
        profile = self.get_profile()
        item = get_object_or_404(self.permission_model, pk=kwargs['pk'])

        if isinstance(item, Adventure): adventure = item
        elif isinstance(item, Destination): adventure = item.adventure
        elif isinstance(item, PackingItem): adventure = item.adventure
        elif isinstance(item, Media): adventure = item.entry.destination.adventure
        else: adventure = item.destination.adventure

        role = adventure.get_role(profile)
        if role is None: raise Http404('Adventure not found.')
        if self.required_role == 'edit' and role not in ['owner', 'editor']: raise Http404('Adventure not found.')
        if self.required_role == 'owner' and role != 'owner': raise Http404('Adventure not found.')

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
        return context

class EditLogMixin:
    """record edits made through an update form"""

    def form_valid(self, form):
        old = type(form.instance).objects.get(pk=form.instance.pk)
        before = edit_values(old)
        profile = self.get_profile()

        if hasattr(form.instance, 'last_edited_by'):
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
        if self.current_scope not in ['owned', 'shared']: self.current_scope = 'owned'

        if self.current_scope == 'shared': adventures = adventures.exclude(profile=profile)
        else: adventures = adventures.filter(profile=profile)

        self.current_sort = self.request.GET.get('sort', 'created')
        if self.current_sort not in ['created', 'start', 'start_d']: self.current_sort = 'created'
        self.current_filter = self.request.GET.get('filter', 'all')
        if self.current_filter not in ['all', 'completed', 'started', 'upcoming']: self.current_filter = 'all'

        today = date.today()
        if self.current_filter == 'completed': adventures = adventures.filter(isCompleted=True)
        elif self.current_filter == 'started': adventures = adventures.filter(start_date__lte=today)
        elif self.current_filter == 'upcoming': adventures = adventures.filter(start_date__gt=today)

        if self.current_sort == 'start': adventures = adventures.order_by('start_date')
        elif self.current_sort == 'start_d': adventures = adventures.order_by('-start_date')
        else: adventures = adventures.order_by('-date_created')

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
        view = self.request.GET.get('view', 'gallery')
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
        destinations = adventure.get_all_destinations() #views on adventure and destination page from trunchated methods for space reasons
        itinerary = adventure.get_all_itinerary_items()
        packing = adventure.get_all_packing_list()
        profile = self.get_profile()

        expenses = 0.0
        for i in itinerary:
            expenses += i.price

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
                item_type = 'Lodging'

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

        tab = self.request.GET.get('tab', 'itinerary')
        if tab not in ['planning', 'overview', 'itinerary', 'destinations', 'expenses', 'packing', 'journal']:
            tab = 'itinerary'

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

        return context

    @transaction.atomic
    def post(self, request, *args, **kwargs):
        self.object = self.get_object()
        adventure = Adventure.objects.select_for_update().get(pk=self.access_adventure.pk)
        profile = self.get_profile()
        role = adventure.get_role(profile)
        action = request.POST.get('action')

        if action == 'leave':
            if role not in ['editor', 'viewer']: raise Http404('Membership not found.')

            AdventureMember.objects.filter(adventure=adventure, profile=profile).delete()
            AdventureInvitation.objects.filter(
                adventure=adventure, to_profile=profile, status__in=['pending', 'accepted']
            ).update(status='cancelled', updated_at=timezone.now())

            return redirect('home')

        if role not in ['owner', 'editor']: raise Http404('Adventure not found.')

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
                AdventureTask.objects.create(adventure=self.object, task=form.cleaned_data['task'])
            else:
                context['planning_task_form'] = form

        elif action in ['set_task', 'set_priority', 'delete_task']:
            task_id = request.POST.get('task_id', '')
            if not task_id.isdecimal(): raise Http404('Task not found.')

            task = get_object_or_404(AdventureTask, pk=task_id, adventure=self.object)

            if action == 'delete_task':
                if role != 'owner': raise Http404('Task not found.')
                task.delete()

            elif action == 'set_priority':
                priority = request.POST.get('priority')
                if priority not in ['yes', 'no']: return HttpResponseBadRequest('Choose a task priority.')

                task.isHighPriority = priority == 'yes'
                task.save(update_fields=['isHighPriority'])

            elif action == 'set_task':
                completed = request.POST.get('completed')
                if completed not in ['yes', 'no']: return HttpResponseBadRequest('Choose a task status.')

                task.isCompleted = completed == 'yes'
                task.save(update_fields=['isCompleted'])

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
        pk = self.kwargs['pk']
        #find comm obj
        adventure = Adventure.objects.get(pk=pk)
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
    template_name = "project/delete_adventure.html"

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
        context['current_view'] = self.request.GET.get('view', 'gallery')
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
        view = self.request.GET.get('view', 'gallery')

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
                item_type = 'Lodging'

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

        return context

    @transaction.atomic
    def post(self, request, *args, **kwargs):
        self.object = self.get_object()
        adventure = Adventure.objects.select_for_update().get(pk=self.access_adventure.pk)
        profile = self.get_profile()
        role = adventure.get_role(profile)
        action = request.POST.get('action')

        if role not in ['owner', 'editor']: raise Http404('Adventure not found.')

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
                DestinationTask.objects.create(destination=self.object, task=form.cleaned_data['task'])
            else:
                context['planning_task_form'] = form

        elif action in ['set_task', 'set_priority', 'delete_task']:
            task_id = request.POST.get('task_id', '')
            if not task_id.isdecimal(): raise Http404('Task not found.')

            task = get_object_or_404(DestinationTask, pk=task_id, destination=self.object)

            if action == 'delete_task':
                if role != 'owner': raise Http404('Task not found.')
                task.delete()

            elif action == 'set_priority':
                priority = request.POST.get('priority')
                if priority not in ['yes', 'no']: return HttpResponseBadRequest('Choose a task priority.')

                task.isHighPriority = priority == 'yes'
                task.save(update_fields=['isHighPriority'])

            elif action == 'set_task':
                completed = request.POST.get('completed')
                if completed not in ['yes', 'no']: return HttpResponseBadRequest('Choose a task status.')

                task.isCompleted = completed == 'yes'
                task.save(update_fields=['isCompleted'])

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
        return super().form_valid(form)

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
        pk = self.kwargs['pk']
        #find comm obj
        destination = Destination.objects.get(pk=pk)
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
        return super().form_valid(form)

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
    template_name = "project/delete_destination.html"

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
        pk = self.kwargs['pk']
        destination = Destination.objects.get(pk=pk)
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
        context['current_view'] = self.request.GET.get('view', 'gallery')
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
        view = self.request.GET.get('view', 'gallery')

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
        pk = self.kwargs['pk']
        #find comm obj
        journal = JournalEntry.objects.get(pk=pk)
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
    template_name = "project/delete_journal.html"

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
        pk = self.kwargs['pk']
        journal = JournalEntry.objects.get(pk=pk)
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
    template_name = "project/delete_media.html"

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
        pk = self.kwargs['pk']
        media = Media.objects.get(pk=pk)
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
        context['current_view'] = self.request.GET.get('view', 'gallery')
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
        pk = self.kwargs['pk']
        transportation = Transportation.objects.get(pk=pk)
        return reverse('transportation', kwargs={'pk': transportation.pk})
    
class DeleteTransportationView(ConfirmationMixin, AdventureAccessMixin, DeleteView):
    permission_model = Transportation
    required_role = 'owner'

    '''view to handle transportation deletion'''

    model = Transportation
    template_name = 'project/delete_transportation.html'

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
        pk = self.kwargs['pk']
        transportation = Transportation.objects.get(pk=pk)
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
        context['current_view'] = self.request.GET.get('view', 'gallery')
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
        pk = self.kwargs['pk']
        lodging = Lodging.objects.get(pk=pk)
        return reverse('lodging', kwargs={'pk': lodging.pk})
    
class DeleteLodgingView(ConfirmationMixin, AdventureAccessMixin, DeleteView):
    permission_model = Lodging
    required_role = 'owner'

    '''view to handle lodging deletion'''

    model = Lodging
    template_name = 'project/delete_lodging.html'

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
        pk = self.kwargs['pk']
        lodging = Lodging.objects.get(pk=pk)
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
        context['current_view'] = self.request.GET.get('view', 'gallery')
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
        pk = self.kwargs['pk']
        activity = Activity.objects.get(pk=pk)
        return reverse('activity', kwargs={'pk': activity.pk})
    
class DeleteActivityView(ConfirmationMixin, AdventureAccessMixin, DeleteView):
    permission_model = Activity
    required_role = 'owner'

    '''view to handle activity deletion'''

    model = Activity
    template_name = 'project/delete_activity.html'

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
        pk = self.kwargs['pk']
        activity = Activity.objects.get(pk=pk)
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
        pk = self.kwargs['pk']
        adventure = Adventure.objects.get(pk=pk)
        packing = adventure.get_all_packing_list()

        #filters
        filter_by = self.request.GET.get('filter', 'all')
        #filter by item type
        if filter_by == 'clothing':
           packing = packing.filter(item_type='clothing')
        elif filter_by == 'toiletries':
            packing = packing.filter(item_type='toiletries')
        elif filter_by == 'miscellaneous':
            packing = packing.filter(item_type='miscellaneous')
        elif filter_by == 'electronics':
            packing = packing.filter(item_type='electronics')
        elif filter_by == 'beauty':
            packing = packing.filter(item_type='beauty')
        elif filter_by == 'health + self care':
            packing = packing.filter(item_type='health + self care')
        elif filter_by == 'trip specific':
            packing = packing.filter(item_type='trip specific')
        elif filter_by == 'other':
            packing = packing.filter(item_type='other')

        # filter by packed or unpacked
        if filter_by == 'packed':
            packing = packing.filter(isPacked=True)
        elif filter_by == 'unpacked':
            packing = packing.filter(isPacked=False)

        return packing
    
    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)

        pk = self.kwargs['pk']
        adventure = Adventure.objects.get(pk=pk)
        profile = self.get_profile()

        context['profile'] = profile
        context['pfp'] = profile.profile_image
        context['adventure'] = adventure
        context['back_url'] = reverse('adventure', args=[adventure.pk]) #back to the adventure page
        context['current_view'] = self.request.GET.get('view', 'gallery')
        context['current_filter'] = self.request.GET.get('filter', 'all')
        context['search_icon'] = reverse('search')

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
        pk = self.kwargs['pk']
        #find comm obj
        item = PackingItem.objects.get(pk=pk)
        return reverse('packing_item', kwargs={'pk':item.pk})
    
  
class CreatePackingView(AdventureAccessMixin, CreateView):
    permission_model = Adventure
    required_role = 'edit'

    '''view to handle packing creation'''

    form_class = CreatePackingForm
    template_name = 'project/create_item.html'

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
        context['back_url'] = reverse('adventure', args=[adventure.pk])
        context['search_icon'] = reverse('search')
        context['adventure'] = adventure

        return context

    def get_success_url(self):
        pk = self.kwargs['pk']
        adventure = Adventure.objects.get(pk=pk)
        return reverse('adventure', args=[adventure.pk])

class DeletePackingView(ConfirmationMixin, AdventureAccessMixin, DeleteView):
    permission_model = PackingItem
    required_role = 'owner'

    ''' view to handle packing deletion '''
    model = PackingItem
    template_name = "project/delete_item.html"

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
        pk = self.kwargs['pk']
        packing = PackingItem.objects.get(pk=pk)
        return reverse('adventure', args=[packing.adventure.pk])
    

#search view 
class SearchView(ProfileRequiredMixin, ListView):
    '''search owned/shared content this profile is allowed to access'''

    template_name = 'project/search_results.html'
    context_object_name = 'destinations'

    def dispatch(self, request, *args, **kwargs):
        if not request.user.is_authenticated: return self.handle_no_permission()
        self.profile = self.get_profile()
        self.results = request.GET.get('results', '').strip()
        self.current_scope = request.GET.get('scope', 'all')
        if self.current_scope not in ['all', 'owned', 'shared']: self.current_scope = 'all'

        self.adventures = self.profile.get_accessible_adventures()
        if self.current_scope == 'owned': self.adventures = self.adventures.filter(profile=self.profile)
        elif self.current_scope == 'shared': self.adventures = self.adventures.exclude(profile=self.profile)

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
        if profile.pk == shared.pk: return HttpResponseBadRequest('You cannot add yourself.')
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
        if not request_id.isdecimal(): raise Http404('Request not found.')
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
    """owner manages members and sends invitations to accepted friends"""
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
            if not invitation_id.isdecimal(): raise Http404('Invitation not found.')
            invitation = get_object_or_404(AdventureInvitation, pk=invitation_id, adventure=adventure, status='pending')
            invitation.status = 'cancelled'
            invitation.save(update_fields=['status', 'updated_at'])
            return redirect('adventure_members', pk=adventure.pk)

        if action in ['update', 'remove']:
            member_id = request.POST.get('member_id', '')
            if not member_id.isdecimal(): raise Http404('Member not found.')
            member = get_object_or_404(AdventureMember, pk=member_id, adventure=adventure)
            if action == 'remove': member.delete()
            else:
                role = request.POST.get('role')
                if role not in ['viewer', 'editor']: return HttpResponseBadRequest('Choose viewer or editor.')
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
        if not invitation_id.isdecimal(): raise Http404('Invitation not found.')
        invitation = get_object_or_404(AdventureInvitation, pk=invitation_id, to_profile=profile)
        adventure = Adventure.objects.select_for_update().get(pk=invitation.adventure_id)
        invitation = get_object_or_404(AdventureInvitation.objects.select_for_update(), pk=invitation.pk, to_profile=profile, status='pending')
        action = request.POST.get('action')
        if action not in ['accept', 'decline']: return HttpResponseBadRequest('Choose accept or decline.')

        if action == 'accept':
            if invitation.invited_by_id != adventure.profile_id or not profile.get_friends().filter(pk=adventure.profile_id).exists():
                invitation.status = 'cancelled'
                invitation.save(update_fields=['status', 'updated_at'])
                return HttpResponseBadRequest('This invitation is no longer valid.')
            if invitation.role not in ['viewer', 'editor']: return HttpResponseBadRequest('Invalid invitation role.')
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
            if not profile.pending_email: return HttpResponseBadRequest('There is no pending email to verify.')
            queue_verification_email(request, profile)
        elif action == 'save':
            form = RecoveryEmailForm(request.POST, profile=profile)
            if not form.is_valid(): return self.render_to_response(self.get_context_data(form=form), status=400)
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
        else: return HttpResponseBadRequest('Choose a valid action.')
        return redirect('recovery_email')


@method_decorator(never_cache, name='dispatch')
class VerifyRecoveryEmailView(ProfileRequiredMixin, TemplateView):
    template_name = 'project/verify_email.html'

    def valid_token(self, profile):
        if not recovery_ready(): return False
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
        if not recovery_ready(): raise ImproperlyConfigured('Configure a private RECOVERY_TOKEN_SECRET before enabling account recovery.')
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
        if not user or not user.is_active or not user.has_usable_password() or not recovery_ready(): return None
        profile = Profile.objects.filter(user=user, recovery_email__isnull=False).first()
        if not profile or not profile.recovery_email or user.email.lower() != profile.recovery_email.lower(): return None
        return user

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['back_url'] = reverse('project_login')
        return context

class AdventureHistoryView(AdventureAccessMixin, TemplateView):
    """show members the edits made within their adventure"""

    template_name = 'project/adventure_history.html'
    permission_model = Adventure
    required_role = 'view'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        adventure = self.access_adventure
        profile = self.get_profile()
        changes = list(adventure.changes.filter(action='edited')[:200])

        for change in changes:
            change.rows = []

            for field, old in change.before.items():
                change.rows.append({
                    'label': field.replace('_', ' ').capitalize(),
                    'before': old,
                    'after': change.after.get(field),
                })

        context['adventure'] = adventure
        context['changes'] = changes
        context['profile'] = profile
        context['pfp'] = profile.profile_image
        context['back_url'] = reverse('adventure', args=[adventure.pk])

        return context