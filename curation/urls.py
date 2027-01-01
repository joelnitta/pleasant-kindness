from django.urls import path

from . import views

urlpatterns = [
    path('curators/apply/', views.apply, name='apply_as_curator'),
    path('curators/', views.curators, name='curators'),
    path('curators/<str:orcid>/', views.curator, name='curator'),
    path(
        'staff/curators/', views.manage_applications,
        name='manage_applications',
    ),
    path(
        'staff/curators/<int:pk>/', views.decide_application,
        name='decide_application',
    ),
    path(
        'staff/requests/', views.manage_requests, name='manage_requests',
    ),
    path(
        'staff/requests/<int:number>/', views.decide_request,
        name='decide_request',
    ),
    path('leaderboard/', views.leaderboard, name='leaderboard'),
    path('my-genera/', views.my_genera, name='my_genera'),
    path('unchecked/', views.unchecked_names, name='unchecked_names'),
    path(
        'unchecked/<str:genus_name>/', views.unchecked_genus,
        name='unchecked_genus',
    ),
]
