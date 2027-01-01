from django.db import models


class BackupRecord(models.Model):
    """A backup that was stored successfully. Used to notice missing ones."""

    name = models.CharField(max_length=200)
    size = models.PositiveBigIntegerField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return self.name
