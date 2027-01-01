from django.urls import path

from . import views

urlpatterns = [
    path('ballots/', views.ballot_list, name='ballot_list'),
    path('ballots/<int:pk>/', views.ballot_detail, name='ballot_detail'),
    path('staff/ballots/', views.manage_ballots, name='manage_ballots'),
    path('staff/ballots/<int:pk>/', views.manage_ballot, name='manage_ballot'),
    path(
        'staff/ballots/<int:pk>/<str:action>/',
        views.ballot_action, name='ballot_action',
    ),
]
