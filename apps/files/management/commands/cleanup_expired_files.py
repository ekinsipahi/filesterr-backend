from datetime import timedelta

from django.conf import settings
from django.core.management.base import BaseCommand
from django.utils import timezone

from apps.files.models import File
from apps.files.services import delete_file_from_backend


class Command(BaseCommand):
    help = 'Delete files that have exceeded their plan retention period.'

    def add_arguments(self, parser):
        parser.add_argument('--dry-run', action='store_true', help='Print what would be deleted without deleting.')

    def handle(self, *args, **options):
        dry_run = options['dry_run']
        now = timezone.now()
        total_deleted = 0
        total_errors  = 0

        for plan_slug, cfg in settings.PLAN_CONFIG.items():
            retention_days = cfg.get('retention_days')
            if not retention_days:
                continue  # paid plans — no auto-delete

            cutoff = now - timedelta(days=retention_days)

            if plan_slug == 'anonymous':
                qs = File.objects.filter(
                    is_anonymous=True,
                    status__in=(File.Status.READY, File.Status.UPLOADING),
                    created_at__lt=cutoff,
                # Downloads keep a file alive (expires_at moves forward): never delete before its deadline.
                ).exclude(expires_at__gt=now)
            else:
                qs = File.objects.filter(
                    owner__plan=plan_slug,
                    is_anonymous=False,
                    status__in=(File.Status.READY, File.Status.UPLOADING, File.Status.CLAIMED),
                    created_at__lt=cutoff,
                # Never delete a file whose own deadline is still in the future
                # (e.g. a former-premium file inside its grace window).
                ).exclude(expires_at__gt=now)

            count = qs.count()
            self.stdout.write(f'[{plan_slug}] {count} files older than {retention_days}d')

            deleted_pks = []
            for file_obj in qs.select_related('mediafire_account').iterator(chunk_size=200):
                if dry_run:
                    self.stdout.write(
                        f'  [dry-run] would delete: {file_obj.original_name} '
                        f'(id={file_obj.id}, backend={file_obj.storage_backend})'
                    )
                    continue
                # Only mark the DB row deleted if the object actually left storage —
                # otherwise keep it so the next run retries (no orphaned R2 objects).
                if delete_file_from_backend(file_obj):
                    deleted_pks.append(file_obj.pk)
                else:
                    self.stderr.write(f'  storage delete failed for {file_obj.id} — keeping DB row for retry')
                    total_errors += 1

                # Batch DB status updates every 200 rows
                if len(deleted_pks) >= 200:
                    File.objects.filter(pk__in=deleted_pks).update(
                        status=File.Status.DELETED, updated_at=now,
                    )
                    total_deleted += len(deleted_pks)
                    deleted_pks = []

            if deleted_pks:
                File.objects.filter(pk__in=deleted_pks).update(
                    status=File.Status.DELETED, updated_at=now,
                )
                total_deleted += len(deleted_pks)

        if dry_run:
            self.stdout.write(self.style.WARNING('Dry run — nothing was deleted.'))
        else:
            self.stdout.write(self.style.SUCCESS(f'Done. Deleted {total_deleted} files, {total_errors} errors.'))
