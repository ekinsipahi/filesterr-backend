"""
MediaFire REST API v1.5 client.

Used to store files for anonymous/free plan users, keeping abuse risk off R2.
Files are distributed across multiple MediaFire accounts tracked in MediaFireAccount.
Each account has its own app_id/api_key (registered separately on MediaFire Dev Portal).
"""

import hashlib
import json
import logging
import time
import urllib.error
import urllib.parse
import urllib.request

from django.utils import timezone
from datetime import timedelta

logger = logging.getLogger(__name__)


MEDIAFIRE_API = 'https://www.mediafire.com/api/1.5'


# ── Auth ──────────────────────────────────────────────────────────────────────

def _compute_signature(email: str, password: str, app_id: str, api_key: str) -> str:
    user_secret = hashlib.sha1(f"{api_key}{app_id}".encode()).hexdigest()
    raw = f"{email.lower()}{password}{app_id}{user_secret}"
    return hashlib.md5(raw.encode()).hexdigest()


def get_session_token(account) -> str:
    """Return a valid session token, refreshing from API if expired."""
    now = timezone.now()
    if (
        account.session_token
        and account.session_token_expires_at
        and account.session_token_expires_at > now
    ):
        return account.session_token

    app_id  = account.app_id
    api_key = account.api_key

    sig = _compute_signature(account.email, account.password, app_id, api_key)
    params = urllib.parse.urlencode({
        'email':          account.email,
        'password':       account.password,
        'application_id': app_id,
        'signature':      sig,
        'token_version':  '2',
        'response_format': 'json',
    })
    url = f"{MEDIAFIRE_API}/user/get_session_token.php?{params}"

    try:
        with urllib.request.urlopen(url, timeout=10) as r:
            data = json.loads(r.read())
    except urllib.error.URLError as e:
        raise RuntimeError(f"MediaFire auth failed: {e}")

    result = data.get('response', {})
    if result.get('result') != 'Success':
        raise RuntimeError(f"MediaFire auth error: {result.get('message', 'unknown')}")

    token = result['session_token']
    # Store token with 9-minute TTL (MediaFire tokens last 10 min)
    expires = now + timedelta(minutes=9)
    account.session_token = token
    account.session_token_expires_at = expires
    account.save(update_fields=['session_token', 'session_token_expires_at'])

    return token


# ── Upload ────────────────────────────────────────────────────────────────────

def upload_file(account, file_data: bytes, filename: str) -> str:
    """Upload bytes to MediaFire. Returns quickkey. Raises RuntimeError on failure."""
    token = get_session_token(account)

    params = urllib.parse.urlencode({
        'session_token':       token,
        'response_format':     'json',
        'action_on_duplicate': 'keep',
    })
    url = f"{MEDIAFIRE_API}/upload/simple.php?{params}"

    encoded_name = urllib.parse.quote(filename, safe='')
    req = urllib.request.Request(
        url,
        data=file_data,
        method='POST',
        headers={
            'Content-Type': 'application/octet-stream',
            'x-filename':   encoded_name,
            'x-filesize':   str(len(file_data)),
        },
    )

    try:
        with urllib.request.urlopen(req, timeout=300) as r:
            data = json.loads(r.read())
    except urllib.error.URLError as e:
        raise RuntimeError(f"MediaFire upload failed: {e}")

    result = data.get('response', {})
    if result.get('result') != 'Success':
        raise RuntimeError(f"MediaFire upload error: {result.get('message', 'unknown')}")

    upload_key = result.get('doupload', {}).get('key')
    if not upload_key:
        raise RuntimeError("MediaFire upload: no upload key in response")

    return _poll_for_quickkey(upload_key, token)


def _poll_for_quickkey(upload_key: str, token: str, max_attempts: int = 60, interval: float = 1.0) -> str:
    """Poll upload/poll_upload until quickkey is available (status=99)."""
    for _ in range(max_attempts):
        params = urllib.parse.urlencode({
            'key':             upload_key,
            'session_token':   token,
            'response_format': 'json',
        })
        url = f"{MEDIAFIRE_API}/upload/poll_upload.php?{params}"

        try:
            with urllib.request.urlopen(url, timeout=10) as r:
                data = json.loads(r.read())
        except urllib.error.URLError:
            time.sleep(interval)
            continue

        doupload = data.get('response', {}).get('doupload', {})

        if doupload.get('fileerror'):
            raise RuntimeError(f"MediaFire upload processing error: {doupload['fileerror']}")

        if str(doupload.get('status', '')) == '99':
            quickkey = doupload.get('quickkey')
            if quickkey:
                return quickkey

        time.sleep(interval)

    raise RuntimeError("MediaFire upload: timed out waiting for quickkey")


# ── Download ──────────────────────────────────────────────────────────────────

def get_download_link(account, quickkey: str) -> str:
    """Return a direct download URL for the quickkey."""
    token = get_session_token(account)

    params = urllib.parse.urlencode({
        'quick_key':       quickkey,
        'link_type':       'direct_download',
        'session_token':   token,
        'response_format': 'json',
    })
    url = f"{MEDIAFIRE_API}/file/get_links.php?{params}"

    try:
        with urllib.request.urlopen(url, timeout=10) as r:
            data = json.loads(r.read())
    except urllib.error.URLError as e:
        raise RuntimeError(f"MediaFire get_links failed: {e}")

    result = data.get('response', {})
    if result.get('result') != 'Success':
        raise RuntimeError(f"MediaFire get_links error: {result.get('message', 'unknown')}")

    links = result.get('links', [])
    if not links:
        raise RuntimeError("MediaFire: no download links returned")

    direct_url = links[0].get('direct_download')
    if not direct_url:
        raise RuntimeError("MediaFire: direct_download URL missing")

    return direct_url


# ── Delete ────────────────────────────────────────────────────────────────────

def delete_file(account, quickkey: str) -> None:
    """Delete a file from MediaFire. Never raises — logs silently on failure."""
    try:
        token = get_session_token(account)
        data = urllib.parse.urlencode({
            'quick_key':       quickkey,
            'session_token':   token,
            'response_format': 'json',
        }).encode()
        req = urllib.request.Request(
            f"{MEDIAFIRE_API}/file/delete.php",
            data=data,
            method='POST',
            headers={'Content-Type': 'application/x-www-form-urlencoded'},
        )
        with urllib.request.urlopen(req, timeout=10):
            pass
    except Exception:
        logger.warning('MediaFire delete failed for quickkey %s', quickkey, exc_info=True)


# ── Account selection ─────────────────────────────────────────────────────────

def pick_account(file_size: int):
    """
    Return the MediaFireAccount with the most available space that can fit file_size.
    Returns None if no account has enough room.
    """
    from apps.core.models import MediaFireAccount
    from django.db.models import F, ExpressionWrapper, BigIntegerField

    try:
        account = (
            MediaFireAccount.objects
            .filter(is_active=True)
            .annotate(
                available=ExpressionWrapper(
                    F('storage_limit_bytes') - F('used_bytes'),
                    output_field=BigIntegerField(),
                )
            )
            .filter(available__gte=file_size)
            .order_by('-available')
            .first()
        )
        return account
    except Exception:
        logger.exception('pick_account DB query failed')
        return None
