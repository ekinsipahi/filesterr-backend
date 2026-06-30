"""
Delete R2 objects that have no live File record (orphans).

An object is an ORPHAN if no File row references its key with a status other
than DELETED. This cleans up objects whose File was marked DELETED but never
removed from R2, and objects with no File row at all.

NOTE on the endpoint:
  This deployment's R2_ENDPOINT_URL mistakenly includes the bucket name
  (…r2.cloudflarestorage.com/<bucket>). With path-style addressing that double-
  prefixes the bucket, so uploads/downloads work (always the same path) but
  ListObjectsV2 fails (NoSuchKey). For listing/deleting we build a corrected
  client from the host only, and match live files against BOTH possible real
  key forms (storage_key and "<bucket>/storage_key").

ALWAYS dry-run first:
    DJANGO_SETTINGS_MODULE=config.settings.prod python manage.py purge_orphaned_r2 --dry-run
Then for real:
    DJANGO_SETTINGS_MODULE=config.settings.prod python manage.py purge_orphaned_r2
"""
import urllib.parse

import boto3
from botocore.config import Config
from django.conf import settings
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
                            help='Only consider object keys containing this (default: uploads/).')

    def handle(self, *args, **opts):
        dry    = opts['dry_run']
        prefix = opts['prefix']

        bucket = getattr(settings, 'AWS_STORAGE_BUCKET_NAME', '') or ''
        endpoint = getattr(settings, 'AWS_S3_ENDPOINT_URL', '') or ''
        if not bucket or not endpoint:
            raise CommandError(
                'R2 not configured. Run with prod settings:\n'
                '  DJANGO_SETTINGS_MODULE=config.settings.prod python manage.py purge_orphaned_r2 --dry-run'
            )

        # Corrected endpoint = scheme://host (drop any /<bucket> path baked into it).
        p = urllib.parse.urlparse(endpoint)
        base_endpoint = f'{p.scheme}://{p.netloc}'
        client = boto3.client(
            's3',
            endpoint_url=base_endpoint,
            aws_access_key_id=getattr(settings, 'AWS_ACCESS_KEY_ID', ''),
            aws_secret_access_key=getattr(settings, 'AWS_SECRET_ACCESS_KEY', ''),
            region_name='auto',
            config=Config(signature_version='s3v4', s3={'addressing_style': 'path'}),
        )

        # Live keys, in both possible real forms (plain and bucket-prefixed).
        live = set(
            File.objects.exclude(status=File.Status.DELETED)
            .exclude(storage_key='')
            .values_list('storage_key', flat=True)
        )
        valid = live | {f'{bucket}/{k}' for k in live}
        self.stdout.write(
            f'{len(live)} live keys in DB · bucket={bucket} · endpoint={base_endpoint} · prefix~={prefix!r}'
        )

        batch, scanned, orphans, deleted, freed = [], 0, 0, 0, 0
        token = None
        while True:
            kwargs = {'Bucket': bucket, 'MaxKeys': 1000}
            if token:
                kwargs['ContinuationToken'] = token
            resp = client.list_objects_v2(**kwargs)

            for obj in resp.get('Contents', []):
                key, size = obj['Key'], obj.get('Size', 0)
                if prefix and prefix not in key:
                    continue
                scanned += 1
                if key in valid:
                    continue
                orphans += 1
                freed += size
                if dry:
                    self.stdout.write(f'  [dry-run] orphan: {key} ({_fmt(size)})')
                    continue
                batch.append({'Key': key})
                if len(batch) == 1000:
                    deleted += self._delete(client, bucket, batch)
                    batch = []

            if resp.get('IsTruncated'):
                token = resp.get('NextContinuationToken')
            else:
                break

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
