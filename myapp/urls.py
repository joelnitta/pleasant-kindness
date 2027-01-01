from django.urls import path

from members.views import import_members, settings

from . import views

urlpatterns = [
    path('', views.index, name='index'),
    path('about/', views.about, name='about'),
    path('health/', views.health_check, name='health_check'),
    path('members/', views.members, name='members'),
    path('settings/', settings, name='settings'),
    path('staff/', views.staff_dashboard, name='staff_dashboard'),
    path('staff/members/import/', import_members, name='import_members'),
]
