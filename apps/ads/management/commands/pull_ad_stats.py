"""
python manage.py pull_ad_stats [--date YYYY-MM-DD]

Manually pull CPM stats from all ad networks and update bandit rewards.
Defaults to yesterday if no date given.
"""
from datetime import date, timedelta

from django.core.management.base import BaseCommand

from apps.ads.tasks import (
    _apply_cpms,
    _pull_adsterra,
    _pull_adcash,
    _pull_monetag,
)


class Command(BaseCommand):
    help = 'Pull ad stats from all networks and update bandit rewards.'

    def add_arguments(self, parser):
        parser.add_argument(
            '--date',
            type=str,
            default=None,
            help='Date to pull stats for (YYYY-MM-DD). Defaults to yesterday.',
        )

    def handle(self, *args, **options):
        if options['date']:
            target_date = date.fromisoformat(options['date'])
        else:
            target_date = date.today() - timedelta(days=1)

        date_str = target_date.isoformat()
        self.stdout.write(f'Pulling stats for {date_str}…')

        pullers = {
            'adsterra': _pull_adsterra,
            'adcash':   _pull_adcash,
            'monetag':  _pull_monetag,
        }

        for network_name, puller_fn in pullers.items():
            try:
                self.stdout.write(f'  {network_name}… ', ending='')
                zone_cpms = puller_fn(date_str)
                if not zone_cpms:
                    self.stdout.write(self.style.WARNING('no data / no API key'))
                    continue
                _apply_cpms(network_name, zone_cpms, target_date)
                self.stdout.write(self.style.SUCCESS(f'{len(zone_cpms)} zones updated'))
            except Exception as e:
                self.stdout.write(self.style.ERROR(f'FAILED: {e}'))

        self.stdout.write(self.style.SUCCESS('Done.'))
