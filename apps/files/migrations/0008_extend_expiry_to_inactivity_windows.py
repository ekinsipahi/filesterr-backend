"""Owner 2026-12-09: free tiers moved to inactivity windows (anonymous 7 days, free account 30 days, reset by
every real download). Existing files keep at least created_at + the new window. A deadline is never shortened,
so grace windows of former Premium files are untouched. Windows are fixed here on purpose: later PLAN_CONFIG
changes must not rewrite history."""
from datetime import timedelta

from django.db import migrations
from django.db.models import F

ANON_DAYS = 7
FREE_DAYS = 30


def extend(apps, schema_editor):
    File = apps.get_model("files", "File")
    anon_window = F("created_at") + timedelta(days=ANON_DAYS)
    File.objects.filter(
        is_anonymous=True, expires_at__isnull=False, status__in=("ready", "uploading"),
        expires_at__lt=anon_window,
    ).update(expires_at=anon_window)
    free_window = F("created_at") + timedelta(days=FREE_DAYS)
    File.objects.filter(
        is_anonymous=False, owner__plan="free", expires_at__isnull=False,
        status__in=("ready", "uploading", "claimed"), expires_at__lt=free_window,
    ).update(expires_at=free_window)


class Migration(migrations.Migration):

    dependencies = [
        ("files", "0007_file_uploader_device"),
    ]

    operations = [
        migrations.RunPython(extend, migrations.RunPython.noop),
    ]
