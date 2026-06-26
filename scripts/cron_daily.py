"""
Render Cron Job — every day at 02:00 UTC.
Tasks: decay_bandit_params, send_expiry_reminders
"""
import os, sys
import requests

url    = os.environ['BACKEND_URL'].rstrip('/') + '/api/v1/cron/'
secret = os.environ['CRON_SECRET']
headers = {
    'Authorization': f'Bearer {secret}',
    'Content-Type': 'application/json',
}

tasks = ['decay_bandit_params', 'send_expiry_reminders']
failed = False

for task in tasks:
    try:
        r = requests.post(url, json={'task': task}, headers=headers, timeout=60)
        print(f'[{task}] {r.status_code}: {r.json()}')
        if not r.ok:
            failed = True
    except Exception as e:
        print(f'[{task}] ERROR: {e}', file=sys.stderr)
        failed = True

sys.exit(1 if failed else 0)
