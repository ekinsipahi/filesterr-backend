"""Data-collection regressions (owner 2026-12-09: "verileri daha düzgün toplamamız gerekecek")."""
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.test import TestCase
from rest_framework.test import APIClient

from apps.analytics.models import FileEvent
from apps.files.models import File

CHROME = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
          "Chrome/131.0.0.0 Safari/537.36")


class DownloadCountingTests(TestCase):
    def setUp(self):
        key = default_storage.save("uploads/t/one.txt", ContentFile(b"hello"))
        self.file = File.objects.create(original_name="one.txt", size=5, status=File.Status.READY,
                                        storage_key=key, mime_type="text/plain")
        self.client = APIClient(HTTP_USER_AGENT=CHROME)

    def test_one_download_is_one_event_and_one_count(self):
        # the old frontend posted this AND the download endpoint recorded it → 2 rows, count bumped early
        self.client.post("/api/v1/analytics/event/",
                         {"share_token": str(self.file.share_token), "event_type": "download"}, format="json")
        res = self.client.get(f"/api/v1/files/public/{self.file.share_token}/download/")
        self.assertEqual(res.status_code, 200)
        self.file.refresh_from_db()
        self.assertEqual(self.file.download_count, 1)
        self.assertEqual(FileEvent.objects.filter(file=self.file, event_type="download").count(), 1)

    def test_wrong_password_is_not_a_download(self):
        from django.contrib.auth.hashers import make_password
        File.objects.filter(pk=self.file.pk).update(is_password_protected=True, password_hash=make_password("pw"))
        res = self.client.get(f"/api/v1/files/public/{self.file.share_token}/download/?password=nope")
        self.assertEqual(res.status_code, 403)
        self.file.refresh_from_db()
        self.assertEqual(self.file.download_count, 0)
        self.assertFalse(FileEvent.objects.filter(event_type="download").exists())

    def test_bot_download_is_logged_but_not_on_the_public_counter(self):
        bot = APIClient(HTTP_USER_AGENT="Googlebot/2.1 (+http://www.google.com/bot.html)")
        bot.get(f"/api/v1/files/public/{self.file.share_token}/download/")
        self.file.refresh_from_db()
        self.assertEqual(self.file.download_count, 0)
        self.assertTrue(FileEvent.objects.filter(event_type="download", is_bot=True).exists())

    def test_share_click_still_recorded(self):
        self.client.post("/api/v1/analytics/event/",
                         {"share_token": str(self.file.share_token), "event_type": "share_click"}, format="json")
        self.assertEqual(FileEvent.objects.filter(event_type="share_click").count(), 1)
