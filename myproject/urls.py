from django.contrib import admin
from django.urls import include, path

from backups.views import backup_health

urlpatterns = [
    path('admin/', admin.site.urls),
    path('accounts/', include('allauth.urls')),
    path('health/backup/', backup_health, name='backup_health'),
    path('', include('voting.urls')),
    path('', include('curation.urls')),
    path('', include('myapp.urls')),
]
