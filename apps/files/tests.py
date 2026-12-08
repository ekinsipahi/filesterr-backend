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
        self.assertFalse(APIClient().get(f'/api/v1/files/public/{f.share_token}/').json()['ads'])
