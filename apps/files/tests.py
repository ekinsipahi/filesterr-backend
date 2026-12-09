"""
Security regression tests — 2026-12-09 incident (i1816 probes).
"""
from django.test import TestCase
from rest_framework.test import APIClient

from apps.core.models import DeviceFingerprint
from apps.files.models import File
from apps.users.models import User
from apps.users.services import TokenService


def _auth(client, user):
    client.credentials(HTTP_AUTHORIZATION=f'Bearer {TokenService.make_pair(user)["access"]}')


class AnonymousFileIdorTests(TestCase):
    def setUp(self):
        self.fp = DeviceFingerprint.objects.create(fp_hash='victim-device-hash')
        self.anon_file = File.objects.create(
            original_name='victim.pdf', size=10, mime_type='application/pdf',
            status=File.Status.READY, fingerprint=self.fp, is_anonymous=True, storage_key='t/victim',
        )
        self.attacker = User.objects.create_user(email='att@example.com', password='Sup3r-secret-pw!')
        self.client = APIClient()

    def test_logged_in_stranger_cannot_delete_anonymous_file_by_token(self):
        _auth(self.client, self.attacker)
        res = self.client.delete(f'/api/v1/files/delete/{self.anon_file.share_token}/')
        self.assertEqual(res.status_code, 403)
        self.anon_file.refresh_from_db()
        self.assertEqual(self.anon_file.status, File.Status.READY)

    def test_logged_in_stranger_cannot_read_or_delete_anonymous_file_by_id(self):
        _auth(self.client, self.attacker)
        self.assertEqual(self.client.get(f'/api/v1/files/{self.anon_file.pk}/').status_code, 403)
        self.assertEqual(self.client.delete(f'/api/v1/files/{self.anon_file.pk}/').status_code, 403)

    def test_owner_can_still_read_own_file(self):
        owned = File.objects.create(original_name='mine.txt', size=1, status=File.Status.READY,
                                    owner=self.attacker, storage_key='t/mine')
        _auth(self.client, self.attacker)
        self.assertEqual(self.client.get(f'/api/v1/files/{owned.pk}/').status_code, 200)


class PublicInfoLeakTests(TestCase):
    def test_public_info_hides_email_and_id_and_reports_ads(self):
        owner = User.objects.create_user(email='owner@example.com', password='Sup3r-secret-pw!')
        f = File.objects.create(original_name='a.txt', size=1, status=File.Status.READY,
                                owner=owner, storage_key='t/pub')
        res = APIClient().get(f'/api/v1/files/public/{f.share_token}/')
        self.assertEqual(res.status_code, 200, res.content)
        body = res.json()
        self.assertNotIn('owner_email', body)
        self.assertNotIn('id', body)
        self.assertNotIn('owner@example.com', res.content.decode())
        self.assertTrue(body['ads'])                      # free owner → ads/gate on
        owner.plan = 'premium'
        owner.save(update_fields=['plan'])
        # Owner 2026-12-09: paid files carry the sponsor step too (it is what earns) until switched off per file.
        self.assertTrue(APIClient().get(f'/api/v1/files/public/{f.share_token}/').json()['ads'])
        f.gate_off = True
        f.save(update_fields=['gate_off'])
        self.assertFalse(APIClient().get(f'/api/v1/files/public/{f.share_token}/').json()['ads'])


class PaidFileSettingsTests(TestCase):
    """PATCH /files/<id>/settings/: password, one-time and the sponsor-step switch are Premium+ only."""

    def setUp(self):
        self.user = User.objects.create_user(email='set@example.com', password='Sup3r-secret-pw!')
        self.file = File.objects.create(original_name='s.txt', size=1, status=File.Status.READY,
                                        owner=self.user, storage_key='t/set')
        self.client = APIClient()
        _auth(self.client, self.user)
        self.url = f'/api/v1/files/{self.file.pk}/settings/'

    def test_free_plan_cannot_use_paid_settings(self):
        for body in ({'password': 'hunter22'}, {'is_one_time': True}, {'gate_off': True}):
            self.assertEqual(self.client.patch(self.url, body, format='json').status_code, 403, body)
        self.file.refresh_from_db()
        self.assertFalse(self.file.is_password_protected or self.file.is_one_time or self.file.gate_off)

    def test_premium_switches_sponsor_step_off_and_on(self):
        self.user.plan = 'premium'
        self.user.save(update_fields=['plan'])
        res = self.client.patch(self.url, {'gate_off': True}, format='json')
        self.assertEqual(res.status_code, 200, res.content)
        self.assertTrue(res.json()['gate_off'])
        self.assertEqual(self.client.patch(self.url, {'gate_off': 'yes'}, format='json').status_code, 400)
        self.assertFalse(self.client.patch(self.url, {'gate_off': False}, format='json').json()['gate_off'])

    def test_stranger_cannot_change_someone_elses_file(self):
        other = User.objects.create_user(email='other@example.com', password='Sup3r-secret-pw!', plan='pro')
        c = APIClient()
        _auth(c, other)
        self.assertEqual(c.patch(self.url, {'gate_off': True}, format='json').status_code, 404)
        self.file.refresh_from_db()
        self.assertFalse(self.file.gate_off)


class InactivityRetentionTests(TestCase):
    """Owner 2026-12-09: free tiers live while they get traffic. Each real download restarts the window."""
    CHROME = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
              "Chrome/131.0.0.0 Safari/537.36")

    def _file(self, **kw):
        from django.core.files.base import ContentFile
        from django.core.files.storage import default_storage
        key = default_storage.save("uploads/t/r.txt", ContentFile(b"hello"))
        d = dict(original_name="r.txt", size=5, status=File.Status.READY, storage_key=key, mime_type="text/plain")
        d.update(kw)
        return File.objects.create(**d)

    def _download(self, f, ua=None):
        return APIClient(HTTP_USER_AGENT=ua or self.CHROME).get(f"/api/v1/files/public/{f.share_token}/download/")

    def test_download_restarts_free_and_anonymous_windows(self):
        from datetime import timedelta
        from django.utils import timezone
        soon = timezone.now() + timedelta(days=1)
        owner = User.objects.create_user(email="free@example.com", password="Sup3r-secret-pw!")
        free = self._file(owner=owner, expires_at=soon)
        anon = self._file(is_anonymous=True, expires_at=soon)
        for f, days in ((free, 30), (anon, 7)):
            self.assertEqual(self._download(f).status_code, 200)
            f.refresh_from_db()
            self.assertAlmostEqual((f.expires_at - timezone.now()).total_seconds(), days * 86400, delta=60)

    def test_never_shortens_and_premium_never_gets_a_deadline(self):
        from datetime import timedelta
        from django.utils import timezone
        owner = User.objects.create_user(email="grace@example.com", password="Sup3r-secret-pw!")
        far = timezone.now() + timedelta(days=60)                       # e.g. a former-premium grace window
        f = self._file(owner=owner, expires_at=far)
        self._download(f)
        f.refresh_from_db()
        self.assertEqual(f.expires_at, far)
        prem = User.objects.create_user(email="prem@example.com", password="Sup3r-secret-pw!", plan="premium")
        p = self._file(owner=prem, expires_at=None)
        self._download(p)
        p.refresh_from_db()
        self.assertIsNone(p.expires_at)

    def test_bot_download_does_not_keep_a_file_alive(self):
        from datetime import timedelta
        from django.utils import timezone
        soon = timezone.now() + timedelta(days=1)
        f = self._file(is_anonymous=True, expires_at=soon)
        self._download(f, ua="Googlebot/2.1 (+http://www.google.com/bot.html)")
        f.refresh_from_db()
        self.assertEqual(f.expires_at, soon)

    def test_cleanup_keeps_downloaded_anonymous_file(self):
        from datetime import timedelta
        from unittest import mock
        from django.core.management import call_command
        from django.utils import timezone
        old = timezone.now() - timedelta(days=10)
        alive = self._file(is_anonymous=True, expires_at=timezone.now() + timedelta(days=3))
        dead = self._file(is_anonymous=True, expires_at=timezone.now() - timedelta(hours=1))
        File.objects.filter(pk__in=[alive.pk, dead.pk]).update(created_at=old)
        with mock.patch("apps.files.management.commands.cleanup_expired_files.delete_file_from_backend",
                        return_value=True):
            call_command("cleanup_expired_files", stdout=__import__("io").StringIO())
        alive.refresh_from_db(); dead.refresh_from_db()
        self.assertEqual((alive.status, dead.status), (File.Status.READY, File.Status.DELETED))

    def test_migration_extends_existing_deadlines_only_upwards(self):
        from datetime import timedelta
        from importlib import import_module
        from django.apps import apps as django_apps
        from django.utils import timezone
        mig = import_module("apps.files.migrations.0008_extend_expiry_to_inactivity_windows")
        owner = User.objects.create_user(email="old@example.com", password="Sup3r-secret-pw!")
        created = timezone.now() - timedelta(days=5)
        short = self._file(owner=owner, expires_at=created + timedelta(days=7))
        longer = self._file(owner=owner, expires_at=created + timedelta(days=90))
        anon = self._file(is_anonymous=True, expires_at=created + timedelta(days=1))
        File.objects.filter(pk__in=[short.pk, longer.pk, anon.pk]).update(created_at=created)
        mig.extend(django_apps, None)
        for f in (short, longer, anon):
            f.refresh_from_db()
        self.assertEqual(short.expires_at, short.created_at + timedelta(days=30))
        self.assertEqual(longer.expires_at, created + timedelta(days=90))
        self.assertEqual(anon.expires_at, anon.created_at + timedelta(days=7))
