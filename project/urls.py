# File: urls.py
# Author: Leigh Brown (ljbrown4@bu.edu), 4/15/2026
# Description: paths to each page

from django.urls import path, reverse_lazy
from . import views
from .views import *
from django.contrib.auth import views as auth_views

urlpatterns = [
    path('packing/<int:pk>/remove/', RemovePackingItemView.as_view(), name='remove_packing_item'),
    path('profile/travel/', TravelPreferencesView.as_view(), name='travel_preferences'),
    path('destination/<int:pk>/calendar/', DestinationCalendarView.as_view(), name='destination_calendar'),
    path('adventure/<int:pk>/packing-template/', PackingTemplateView.as_view(), name='packing_template'),
    path('adventure/<int:pk>/export/<str:format>/', TripExportView.as_view(), name='trip_export'),
    path('maps/address/', AddressLookupView.as_view(), name='address_lookup'),
    path('adventure/<int:pk>/budget/', AdventureBudgetView.as_view(), name='adventure_budget'),
    path('transportation/<int:pk>/flight/', FlightInformationView.as_view(), name='flight_information'),
    #email urls
    path('profile/email/', RecoveryEmailView.as_view(), name='recovery_email'),
    path('profile/email/verify/<str:token>/', VerifyRecoveryEmailView.as_view(), name='verify_recovery_email'),
    path('password/reset/', ArchivePasswordResetView.as_view(), name='archive_password_reset'),
    path('password/reset/sent/', auth_views.PasswordResetDoneView.as_view(template_name='project/password_reset_done.html', extra_context={'back_url': reverse_lazy('project_login')}), name='archive_password_reset_done'),
    path('password/reset/<uidb64>/<token>/', ArchivePasswordResetConfirmView.as_view(success_url=reverse_lazy('archive_password_reset_complete')), name='archive_password_reset_confirm'),
    path('password/reset/complete/', auth_views.PasswordResetCompleteView.as_view(template_name='project/password_reset_complete.html', extra_context={'back_url': reverse_lazy('project_login')}), name='archive_password_reset_complete'),

    #adventure urls
    path('', AdventureListView.as_view(), name="home"),
    path('home', AdventureListView.as_view(), name="home"),
    path('adventure/<int:pk>', AdventureDetailView.as_view(), name="adventure"),
    path('profile/create_adventure', CreateAdventureView.as_view(), name='create_adventure'),
    path('adventure/<int:pk>/update', UpdateAdventureView.as_view(), name='update_adventure'),
    path('adventure/<int:pk>/delete', DeleteAdventureView.as_view(), name='delete_adventure'),
    path('adventure/<int:pk>/members', AdventureMembersView.as_view(), name='adventure_members'),

    #destination urls
    path('adventure/<int:pk>/destinations', AdventureDestinationListView.as_view(), name="adventure_destinations"),
    path('destination/<int:pk>', DestinationDetailView.as_view(), name="destination"),
    path('adventure/<int:pk>/create_destination', CreateDestinationView.as_view(), name='create_destination'),
    path('destination/<int:pk>/update', UpdateDestinationView.as_view(), name='update_destination'),
    path('destination/<int:pk>/delete', DeleteDestinationView.as_view(), name='delete_destination'),
    path('destinations', DestinationListView.as_view(), name='destinations'),

    #journal urls
    path('destination/<int:pk>/journals', DestinationJournalListView.as_view(), name="destination_journals"),
    path('journals', JournalListView.as_view(), name='journals'),
    path('journal/<int:pk>', JournalDetailView.as_view(), name="journal"),
    path('destination/<int:pk>/create_journal', CreateJournalView.as_view(), name='create_journal'),
    path('journal/<int:pk>/update', UpdateJournalView.as_view(), name='update_journal'),
    path('journal/<int:pk>/delete', DeleteJournalView.as_view(), name='delete_journal'),

    #media views
    path('media/<int:pk>', MediaDetailView.as_view(), name='media'),
    path('journal/<int:pk>/create_media', CreateMediaView.as_view(), name='create_media'),
    path('media/<int:pk>/delete', DeleteMediaView.as_view(), name='delete_media'),

    #transportation urls
    path('destination/<int:pk>/transportations', TransportationListView.as_view(), name="transportations"),
    path('transportation/<int:pk>', TransportationDetailView.as_view(), name="transportation"),
    path('destination/<int:pk>/create_transportation', CreateTransportationView.as_view(), name='create_transportation'),
    path('transportation/<int:pk>/update', UpdateTransportationView.as_view(), name='update_transportation'),
    path('transportation/<int:pk>/delete', DeleteTransportationView.as_view(), name='delete_transportation'),

    #lodging urls
    path('destination/<int:pk>/lodgings', LodgingListView.as_view(), name="lodgings"),
    path('lodging/<int:pk>', LodgingDetailView.as_view(), name="lodging"),
    path('destination/<int:pk>/create_lodging', CreateLodgingView.as_view(), name='create_lodging'),
    path('lodging/<int:pk>/update', UpdateLodgingView.as_view(), name='update_lodging'),
    path('lodging/<int:pk>/delete', DeleteLodgingView.as_view(), name='delete_lodging'),

    #activity urls
    path('destination/<int:pk>/activities', ActivityListView.as_view(), name="activities"),
    path('activity/<int:pk>', ActivityDetailView.as_view(), name="activity"),
    path('destination/<int:pk>/create_activity', CreateActivityView.as_view(), name='create_activity'),
    path('activity/<int:pk>/update', UpdateActivityView.as_view(), name='update_activity'),
    path('activity/<int:pk>/delete', DeleteActivityView.as_view(), name='delete_activity'),

    #profile views
    path('profile/', ProfileDetailView.as_view(), name='profile'),
    path('create_profile/', CreateProfileView.as_view(), name='create_profile'),
    path('profile/update', UpdateProfileView.as_view(), name='update_profile'),

    #packing views
    path('adventure/<int:pk>/packing_list', PackingListView.as_view(), name="packing_list"),
    path('packing/<int:pk>', PackingDetailView.as_view(), name="packing_item"),
    path('adventure/<int:pk>/create_item', CreatePackingView.as_view(), name='create_item'),
    path('packing/<int:pk>/update_item', UpdatePackingView.as_view(), name='update_item'),
    path('packing/<int:pk>/delete_item', DeletePackingView.as_view(), name='delete_item'),

    #authentication
    path('login/', auth_views.LoginView.as_view(template_name="project/login.html"), name="project_login"),
    path('logout/', auth_views.LogoutView.as_view(next_page='project_login'), name='logout'),
    path('logout/confirm/', views.LogoutConfirmView.as_view(), name='logout_confirm'),

    #miscellaneous
    path('information/', InformationView.as_view(), name='information'),
    path('search', SearchView.as_view(), name="search"),
    path('adventure/<int:pk>/print/',PrintItineraryView.as_view(), name='print_itinerary'),

    #profile sharing
    path('profile/share/', ProfileShareView.as_view(), name='profile_share'),
    path('profile/share/qr/', ProfileQRView.as_view(), name='profile_qr'),
    path('profile/connect/<uuid:token>/', ConnectProfileView.as_view(), name='connect_profile'),
    path('friends/', FriendsView.as_view(), name='friends'),
    path('invitations/', AdventureInvitationsView.as_view(), name='adventure_invitations'),
    path('profile/<int:pk>/', OtherProfileDetailView.as_view(), name='other_profile'),

    path('adventure/<int:pk>/history/', AdventureHistoryView.as_view(), name='adventure_history'),
]


