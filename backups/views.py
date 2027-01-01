from datetime import timedelta

from django.http import JsonResponse
from django.utils import timezone
from django.views.decorators.cache import never_cache

from .models import BackupRecord

# Backups run daily; this leaves some room for delays.
MAX_AGE = timedelta(hours=30)


@never_cache
def backup_health(request):
    """Public, so that a monitor outside Railway can notice missing backups."""
    last = BackupRecord.objects.first()
    ok = last is not None and timezone.now() - last.created_at < MAX_AGE
    return JsonResponse(
        {
            'status': 'ok' if ok else 'overdue',
            'last_backup': last.created_at.isoformat() if last else None,
        },
        status=200 if ok else 503,
    )
