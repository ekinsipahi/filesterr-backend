"""
Render Cron Job — every hour.
Tasks: cleanup_expired_files, pull_ad_stats
"""
import os, sys
import requests

url    = os.environ['BACKEND_URL'].rstrip('/') + '/api/v1/cron/'
secret = os.environ['CRON_SECRET']
headers = {
    'Authorization': f'Bearer {secret}',
    'Content-Type': 'application/json',
}

tasks = ['cleanup_expired_files', 'pull_ad_stats']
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
