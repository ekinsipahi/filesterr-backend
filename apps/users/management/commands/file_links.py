"""
Print a user's files with their share + direct-download links.

    python manage.py file_links ekinsipahi8@gmail.com
"""
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError


class Command(BaseCommand):
    help = "Print a user's files with share + direct-download links."

    def add_arguments(self, parser):
        parser.add_argument('email')

    def handle(self, *args, **options):
        from apps.users.models import User
        from apps.files.models import File

        frontend = getattr(settings, 'FRONTEND_URL', 'https://filesterr.com').rstrip('/')

        try:
            user = User.objects.get(email__iexact=options['email'].strip())
        except User.DoesNotExist:
            raise CommandError(f"No user found with email {options['email']!r}")

        files = (
            File.objects
            .filter(owner=user, status__in=('ready', 'claimed'))
            .order_by('-created_at')
        )
        if not files:
            self.stdout.write('No active files for this user.')
            return

        for f in files:
            never = ' [never expires]' if f.expires_at is None else f' [expires {f.expires_at:%Y-%m-%d}]'
            self.stdout.write(f'\n• {f.original_name}  ({f.size_display}){never}')
            self.stdout.write(f'  share:  {frontend}/f/{f.share_token}')
            self.stdout.write(f'  direct: {frontend}/api/v1/files/public/{f.share_token}/download/?redirect=1')
