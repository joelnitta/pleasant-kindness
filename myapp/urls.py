from django.urls import path

from members.views import (
    connect_account,
    connect_callback,
    disconnect_account,
    import_members,
    settings,
)

from . import views

urlpatterns = [
    path('', views.index, name='index'),
    path('about/', views.about, name='about'),
    path('health/', views.health_check, name='health_check'),
    path('members/', views.members, name='members'),
    path('settings/', settings, name='settings'),
    path('settings/connect/<slug:slug>/', connect_account, name='connect_account'),
    path('settings/connect/<slug:slug>/callback/', connect_callback, name='connect_callback'),
    path('settings/disconnect/<slug:slug>/', disconnect_account, name='disconnect_account'),
    path('staff/', views.staff_dashboard, name='staff_dashboard'),
    path('staff/members/import/', import_members, name='import_members'),
]
