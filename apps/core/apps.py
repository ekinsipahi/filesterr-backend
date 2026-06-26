import os

from django.apps import AppConfig


class CoreConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name  = 'apps.core'
    label = 'core'

    def ready(self):
        import sys
        argv = sys.argv
        is_devserver = len(argv) > 1 and argv[1] == 'runserver'
        is_mgmt_only = len(argv) > 1 and not is_devserver

        if not is_mgmt_only:
            if not is_devserver or os.environ.get('RUN_MAIN') == 'true':
                from apps.core import scheduler
                scheduler.start()
