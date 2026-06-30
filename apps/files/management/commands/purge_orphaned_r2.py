"""
Delete R2 objects that have no live File record (orphans).

An object is an ORPHAN if no File row references its key with a status other
than DELETED. This cleans up:
  • objects whose File was marked DELETED but never removed from R2
    (the old exists()-guard bug), and
  • objects with no File row at all.

ALWAYS dry-run first:
    python manage.py purge_orphaned_r2 --dry-run

Then delete for real:
    python manage.py purge_orphaned_r2

Options:
    --prefix uploads/   only scan keys under this prefix (default: uploads/)
    --dry-run           list orphans without deleting
"""
from django.core.files.storage import default_storage
from django.core.management.base import BaseCommand, CommandError

from apps.files.models import File


def _fmt(n):
    for u in ('B', 'KB', 'MB', 'GB', 'TB'):
        if n < 1024:
            return f'{n:.1f} {u}'
        n /= 1024
    return f'{n:.1f} PB'


class Command(BaseCommand):
    help = 'Delete R2 objects that have no live (non-deleted) File record.'

    def add_arguments(self, parser):
        parser.add_argument('--dry-run', action='store_true',
                            help='List orphans without deleting.')
        parser.add_argument('--prefix', default='uploads/',
                            help='Only scan object keys under this prefix (default: uploads/).')

    def handle(self, *args, **opts):
        dry    = opts['dry_run']
        prefix = opts['prefix']

        storage = default_storage
        if not hasattr(storage, 'bucket_name') or not hasattr(storage, 'connection'):
            raise CommandError(
                'default_storage is not an S3/R2 backend (got %s). Run with prod settings.'
                % type(storage).__name__
            )
        client = storage.connection.meta.client
        bucket = storage.bucket_name

        # Keys that must be KEPT — referenced by a File that is not DELETED.
        valid = set(
            File.objects
            .exclude(status=File.Status.DELETED)
            .exclude(storage_key='')
            .values_list('storage_key', flat=True)
        )
        self.stdout.write(f'{len(valid)} live storage keys in DB · bucket={bucket} · prefix={prefix!r}')

        paginator = client.get_paginator('list_objects_v2')
        batch, scanned, orphans, deleted, freed = [], 0, 0, 0, 0

        for page in paginator.paginate(Bucket=bucket, Prefix=prefix):
            for obj in page.get('Contents', []):
                key, size = obj['Key'], obj.get('Size', 0)
                scanned += 1
                if key in valid:
                    continue
                orphans += 1
                freed += size
                if dry:
                    self.stdout.write(f'  [dry-run] orphan: {key} ({_fmt(size)})')
                    continue
                batch.append({'Key': key})
                if len(batch) == 1000:          # S3/R2 delete_objects caps at 1000
                    deleted += self._delete(client, bucket, batch)
                    batch = []

        if batch and not dry:
            deleted += self._delete(client, bucket, batch)

        if dry:
            self.stdout.write(self.style.WARNING(
                f'Dry run — scanned {scanned}, found {orphans} orphans ({_fmt(freed)}). Nothing deleted.'
            ))
        else:
            self.stdout.write(self.style.SUCCESS(
                f'Done — scanned {scanned}, deleted {deleted}/{orphans} orphans, freed {_fmt(freed)}.'
            ))

    def _delete(self, client, bucket, objs):
        resp = client.delete_objects(Bucket=bucket, Delete={'Objects': objs, 'Quiet': True})
        errors = resp.get('Errors', []) or []
        for e in errors:
            self.stderr.write(f'  delete error {e.get("Key")}: {e.get("Message")}')
        return len(objs) - len(errors)
