from django.contrib import admin
from django.urls import include, path
from django.views.generic import RedirectView

from backups.views import backup_health

urlpatterns = [
    path('admin/', admin.site.urls),
    # Instead of allauth's own page for managing addresses.
    path('accounts/email/', RedirectView.as_view(pattern_name='settings')),
    path('accounts/', include('allauth.urls')),
    path('health/backup/', backup_health, name='backup_health'),
    path('', include('voting.urls')),
    path('', include('curation.urls')),
    path('', include('myapp.urls')),
]
