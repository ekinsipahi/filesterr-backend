"""
Mirror Linksterr campaigns and/or push gate events to Linksterr (apps/promoted/linksterr.py).

    python manage.py sync_linksterr                 # both: pull campaigns, push events
    python manage.py sync_linksterr --pull --dry-run
    python manage.py sync_linksterr --push --since 2026-12-01T00:00:00Z
"""
import json

from django.core.management.base import BaseCommand, CommandError
from django.utils.dateparse import parse_datetime


class Command(BaseCommand):
    help = "Sync promoted campaigns/events with Linksterr over the signed partner API."

    def add_arguments(self, parser):
        parser.add_argument("--pull", action="store_true", help="Only mirror campaigns")
        parser.add_argument("--push", action="store_true", help="Only push events")
        parser.add_argument("--dry-run", action="store_true")
        parser.add_argument("--since", default="", help="Push: resend events changed since this ISO time")

    def handle(self, *args, **opts):
        from apps.promoted import linksterr
        if not linksterr.enabled():
            raise CommandError("Set LINKSTERR_PARTNER_URL (https) and LINKSTERR_PARTNER_SECRET (≥ 32 chars).")
        both = not opts["pull"] and not opts["push"]
        if opts["pull"] or both:
            out = linksterr.mirror_campaigns(dry_run=opts["dry_run"])
            self.stdout.write("pull: " + json.dumps(out, default=str))
        if opts["push"] or both:
            since = parse_datetime(opts["since"]) if opts["since"] else None
            if opts["since"] and since is None:
                raise CommandError("--since must be an ISO datetime")
            out = linksterr.push_events(since=since, dry_run=opts["dry_run"])
            self.stdout.write("push: " + json.dumps(out, default=str))
