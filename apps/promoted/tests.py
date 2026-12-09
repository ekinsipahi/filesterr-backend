"""Follow gate (apps/promoted) — who sees it, ledger rules, counters, Linksterr protocol."""
import hashlib
import hmac
import json
from datetime import timedelta
from unittest import mock

from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from apps.files.models import File
from apps.users.models import User
from apps.users.services import TokenService

from . import linksterr, services
from .models import PromotedCampaign, PromotedDailyStat, PromotedExposure, PromotedSyncState

CHROME = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
          "Chrome/131.0.0.0 Safari/537.36")
CLEAN_DE = {"country": "DE", "ip": "203.0.113.9", "is_proxy": False, "is_vpn": False, "is_hosting": False}
VPN_DE = {**CLEAN_DE, "is_vpn": True}


def campaign(**kw):
    defaults = dict(name="@brand", status="active", platform="instagram", cta_url="https://instagram.com/brand")
    defaults.update(kw)
    return PromotedCampaign.objects.create(**defaults)


@override_settings(PROMOTED_GATE_ENABLED=True, PROMOTED_TURNSTILE=False)
class GateTests(TestCase):
    def setUp(self):
        self.owner = User.objects.create_user(email="up@example.com", password="Sup3r-secret-pw!")
        self.file = File.objects.create(original_name="a.zip", size=5, status=File.Status.READY,
                                        owner=self.owner, storage_key="t/a")
        self.c = campaign()
        self.client = APIClient(HTTP_USER_AGENT=CHROME)
        patcher = mock.patch("apps.promoted.services.visitor_geo", return_value=CLEAN_DE)
        self.geo = patcher.start()
        self.addCleanup(patcher.stop)

    def gate(self, placement="download", file=None, client=None):
        client = client or self.client
        token = file.share_token if file is not None else self.file.share_token
        return client.get(f"/api/v1/gate/?placement={placement}&file={token}&lang=tr").json()

    # ── who sees it ─────────────────────────────────────────────────────────
    def test_free_owner_file_shows_gate_in_visitor_language(self):
        body = self.gate()
        self.assertIsNotNone(body["gate"], body)
        g = body["gate"]
        self.assertEqual((g["handle"], g["platform"], g["lang"]), ("brand", "instagram", "tr"))
        self.assertIn("@brand", g["texts"]["title"])
        self.assertTrue(g["needs_username"])
        self.assertTrue(g["click_url"].startswith("/api/v1/gate/click/?t="))
        self.assertIn(services.DEVICE_COOKIE, self.client.cookies)

    def test_premium_owner_file_has_no_gate(self):
        self.owner.plan = "premium"
        self.owner.save(update_fields=["plan"])
        self.assertEqual(self.gate(), {"gate": None, "reason": "owner_premium"})

    def test_premium_visitor_has_no_gate(self):
        visitor = User.objects.create_user(email="v@example.com", password="Sup3r-secret-pw!", plan="pro")
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {TokenService.make_pair(visitor)['access']}")
        self.assertEqual(self.gate()["reason"], "visitor_premium")

    def test_bots_and_disabled_flag_get_no_gate(self):
        bot = APIClient(HTTP_USER_AGENT="Googlebot/2.1 (+http://www.google.com/bot.html)")
        self.assertEqual(self.gate(client=bot)["reason"], "bot")
        with override_settings(PROMOTED_GATE_ENABLED=False):
            self.assertEqual(self.gate()["reason"], "disabled")

    def test_country_targeting_and_placements(self):
        self.c.countries = "US"
        self.c.save()
        self.assertEqual(self.gate()["reason"], "none_left")             # DE visitor, US-only campaign
        campaign(name="@up", cta_url="https://instagram.com/uponly", placements="upload")
        self.assertEqual(self.gate()["reason"], "none_left")             # upload-only never on download
        anon = File.objects.create(original_name="b", size=1, status=File.Status.READY, storage_key="t/b")
        self.assertEqual(self.gate("upload", file=anon)["gate"]["handle"], "uponly")

    # ── ledger rules ────────────────────────────────────────────────────────
    def test_reload_shows_same_campaign_and_counts_one_impression(self):
        first = self.gate()["gate"]
        second = self.gate()["gate"]
        self.assertEqual(first["campaign"], second["campaign"])
        self.c.refresh_from_db()
        self.assertEqual(self.c.impressions, 1)
        self.assertEqual(PromotedExposure.objects.get().shows, 2)

    def test_full_flow_click_confirm_then_next_campaign(self):
        other = campaign(name="@two", cta_url="https://instagram.com/two")
        g = self.gate()["gate"]
        res = self.client.post("/api/v1/gate/confirm/", {"t": g["token"], "u": "me.user"}, format="json")
        self.assertEqual(res.status_code, 409)                        # must tap Follow first
        click = self.client.get(g["click_url"])
        self.assertEqual(click.status_code, 302)
        self.assertIn(click["Location"], ("https://instagram.com/brand", "https://instagram.com/two"))
        self.client.get(g["click_url"])                               # second click: not counted again
        res = self.client.post("/api/v1/gate/confirm/", {"t": g["token"], "u": "@bad name"}, format="json")
        self.assertEqual(res.json()["error"], "username_required")
        res = self.client.post("/api/v1/gate/confirm/",
                               {"t": g["token"], "u": "@me.user", "ti": "8.2300.0"}, format="json")
        self.assertEqual(res.status_code, 200, res.content)
        self.client.post("/api/v1/gate/back/", {"t": g["token"], "s": 14}, format="json")
        shown = PromotedCampaign.objects.get(pk=g["campaign"])
        self.assertEqual((shown.impressions, shown.clicks, shown.confirms), (1, 1, 1))
        exp = PromotedExposure.objects.get(campaign=shown)
        self.assertEqual((exp.username, exp.typing, exp.back_sec), ("me.user", "8.2300.0", 14))
        day = PromotedDailyStat.objects.get(campaign=shown)
        self.assertEqual((day.country, day.placement, day.returns, day.back_likely), ("DE", "download", 1, 1))
        nxt = self.gate()["gate"]                                     # confirmed → the other campaign
        self.assertEqual(nxt["campaign"], ({self.c.pk, other.pk} - {shown.pk}).pop())
        g2 = nxt
        self.client.get(g2["click_url"])
        self.client.post("/api/v1/gate/confirm/", {"t": g2["token"], "u": "me.user"}, format="json")
        self.assertEqual(self.gate()["reason"], "all_done")           # followed everything → no gate

    def _follow(self, g, client=None):
        client = client or self.client
        client.get(g["click_url"])
        res = client.post("/api/v1/gate/confirm/", {"t": g["token"], "u": "me.user"}, format="json")
        self.assertEqual(res.status_code, 200, res.content)

    def test_priority_country_campaign_is_asked_first(self):
        de_first = campaign(name="@de", cta_url="https://instagram.com/defirst", priority_countries="DE")
        for _ in range(3):                                            # a fresh DE visitor, every time
            fresh = APIClient(HTTP_USER_AGENT=CHROME)
            self.assertEqual(self.gate(client=fresh)["gate"]["campaign"], de_first.pk)
        self._follow(self.gate()["gate"])
        self.assertEqual(self.gate()["gate"]["campaign"], self.c.pk)  # then the rest

    def test_followed_account_is_not_asked_again_on_another_device(self):
        me = User.objects.create_user(email="me@example.com", password="Sup3r-secret-pw!")
        bearer = f"Bearer {TokenService.make_pair(me)['access']}"
        phone, laptop = APIClient(HTTP_USER_AGENT=CHROME), APIClient(HTTP_USER_AGENT=CHROME)
        phone.credentials(HTTP_AUTHORIZATION=bearer)
        laptop.credentials(HTTP_AUTHORIZATION=bearer)
        self._follow(self.gate(client=phone)["gate"], client=phone)
        self.assertEqual(self.gate(client=laptop)["reason"], "all_done")

    # ── Instagram or TikTok? (Linksterr /r/ platform choice) ─────────────────
    def test_instagram_and_tiktok_available_asks_platform_first(self):
        tt = campaign(name="@tt", platform="tiktok", cta_url="https://www.tiktok.com/@ttbrand")
        body = self.gate()
        self.assertEqual((body["gate"], body["reason"]), (None, "choice"))
        self.assertEqual(body["choice"]["platforms"], ["instagram", "tiktok"])
        self.assertFalse(PromotedExposure.objects.exists())               # nothing counted before the pick
        res = self.client.post("/api/v1/gate/choose/", {"t": body["choice"]["token"], "p": "tiktok"}, format="json")
        g = res.json()["gate"]
        self.assertEqual((g["platform"], g["handle"], res.json()["reason"]), ("tiktok", "ttbrand", "new"))
        self.assertIn("Step 1 of 2", g["texts"]["step"])
        again = self.client.post("/api/v1/gate/choose/", {"t": body["choice"]["token"], "p": "tiktok"}, format="json")
        self.assertEqual(again.json()["reason"], "pending")                # double tap: same row
        tt.refresh_from_db()
        self.c.refresh_from_db()
        self.assertEqual((tt.impressions, self.c.impressions), (1, 0))   # only the picked one
        # came back without following: asked again, so someone without TikTok can still take Instagram
        back = self.gate()
        self.assertEqual(back["reason"], "choice")
        res = self.client.post("/api/v1/gate/choose/", {"t": back["choice"]["token"], "p": "tiktok"}, format="json")
        self.assertEqual((res.json()["gate"]["campaign"], res.json()["reason"]), (tt.pk, "pending"))
        tt.refresh_from_db()
        self.assertEqual(tt.impressions, 1)                                # same row, impression not recounted
        self._follow(res.json()["gate"])
        self.assertEqual(self.gate()["gate"]["campaign"], self.c.pk)      # one platform left → straight to it

    def test_switching_platform_after_picking_one(self):
        tt = campaign(name="@tt", platform="tiktok", cta_url="https://www.tiktok.com/@ttbrand")
        token = self.gate()["choice"]["token"]
        ig = self.client.post("/api/v1/gate/choose/", {"t": token, "p": "instagram"}, format="json").json()["gate"]
        self.assertEqual(ig["campaign"], self.c.pk)
        sw = self.client.post("/api/v1/gate/choose/", {"t": token, "p": "tiktok"}, format="json").json()["gate"]
        self.assertEqual(sw["campaign"], tt.pk)                            # "choose another platform"
        self._follow(sw)
        self.assertEqual(self.gate()["gate"]["campaign"], self.c.pk)      # Instagram still waits, no choice left
        self._follow(self.gate()["gate"])
        self.assertEqual(self.gate()["reason"], "all_done")
        campaign(name="@new", platform="tiktok", cta_url="https://www.tiktok.com/@newbrand")
        self.assertEqual(self.gate()["gate"]["handle"], "newbrand")       # a new account → shown again

    def test_choice_token_is_bound_to_the_device(self):
        campaign(name="@tt", platform="tiktok", cta_url="https://www.tiktok.com/@ttbrand")
        token = self.gate()["choice"]["token"]
        stranger = APIClient(HTTP_USER_AGENT=CHROME)
        stranger.cookies[services.DEVICE_COOKIE] = "e" * 32
        res = stranger.post("/api/v1/gate/choose/", {"t": token, "p": "tiktok"}, format="json")
        self.assertEqual(res.status_code, 400)
        res = self.client.post("/api/v1/gate/choose/", {"t": token, "p": "youtube"}, format="json")
        self.assertEqual(res.status_code, 400)
        self.assertFalse(PromotedExposure.objects.exists())

    def test_choice_can_be_switched_off(self):
        campaign(name="@tt", platform="tiktok", cta_url="https://www.tiktok.com/@ttbrand")
        with override_settings(PROMOTED_PLATFORM_CHOICE=False):
            self.assertIsNotNone(self.gate()["gate"])

    def test_vpn_traffic_is_logged_but_not_counted(self):
        self.geo.return_value = VPN_DE
        g = self.gate()["gate"]
        self.client.get(g["click_url"])
        self.c.refresh_from_db()
        self.assertEqual((self.c.impressions, self.c.clicks), (0, 0))
        exp = PromotedExposure.objects.get()
        self.assertTrue(exp.is_vpn and not exp.counted and exp.clicked_at)

    def test_token_from_another_device_is_ignored(self):
        g = self.gate()["gate"]
        stranger = APIClient(HTTP_USER_AGENT=CHROME)
        stranger.cookies[services.DEVICE_COOKIE] = "f" * 32
        res = stranger.get(g["click_url"])
        self.assertEqual(res.status_code, 302)
        self.assertNotIn("instagram.com", res["Location"])
        self.assertIsNone(PromotedExposure.objects.get().clicked_at)
        forged = stranger.post("/api/v1/gate/confirm/", {"t": "garbage", "u": "x"}, format="json")
        self.assertEqual(forged.status_code, 400)

    def test_premium_choice_is_recorded(self):
        g = self.gate()["gate"]
        self.client.post("/api/v1/gate/premium/", {"t": g["token"]}, format="json")
        self.client.post("/api/v1/gate/premium/", {"t": g["token"]}, format="json")
        self.c.refresh_from_db()
        self.assertEqual(self.c.premium_clicks, 1)


@override_settings(LINKSTERR_PARTNER_URL="https://linksterr.example", LINKSTERR_PARTNER_SECRET="k" * 40)
class LinksterrSyncTests(TestCase):
    def test_signature_matches_linksterr_spec(self):
        body = b'{"events":[]}'
        h = linksterr.sign_headers("POST", linksterr.EVENTS_PATH, body, now=1796770000)
        canon = "\n".join(["1796770000", h["X-Sterr-Nonce"], "POST", linksterr.EVENTS_PATH,
                           hashlib.sha256(body).hexdigest()]).encode()
        self.assertEqual(h["X-Sterr-Signature"],
                         "v1=" + hmac.new(b"k" * 40, canon, hashlib.sha256).hexdigest())
        self.assertEqual(h["X-Sterr-Partner"], "filesterr")
        self.assertRegex(h["X-Sterr-Nonce"], r"^[0-9a-f]{32}$")

    def test_disabled_without_https_or_long_secret(self):
        self.assertTrue(linksterr.enabled())
        with override_settings(LINKSTERR_PARTNER_SECRET="short"):
            self.assertFalse(linksterr.enabled())
        with override_settings(LINKSTERR_PARTNER_URL="http://linksterr.example", DEBUG=False):
            self.assertFalse(linksterr.enabled())

    def test_mirror_creates_updates_and_ends(self):
        remote = {"campaigns": [
            {"id": 7, "name": "@a", "status": "active", "live": True, "platform": "tiktok",
             "cta_url": "https://www.tiktok.com/@a", "priority": 2, "heat": "hot", "countries": "EUROPE"},
            {"id": 8, "name": "@b", "status": "paused", "platform": "instagram", "cta_url": "https://instagram.com/b"},
            {"id": 9, "name": "@js", "status": "active", "platform": "instagram", "cta_url": "javascript:alert(1)"},
        ]}
        with mock.patch.object(linksterr, "_request", return_value=remote):
            out = linksterr.mirror_campaigns()
        self.assertEqual(out["created"], [7])
        self.assertEqual(out["skipped"][0]["linksterr"], 9)               # non-http link refused
        c = PromotedCampaign.objects.get(linksterr_id=7)
        self.assertEqual((c.status, c.platform, c.heat, c.priority, c.source), ("active", "tiktok", "hot", 2, "linksterr"))
        self.assertFalse(PromotedCampaign.objects.filter(linksterr_id=8).exists())
        remote["campaigns"][0].update(status="paused", priority=4)
        with mock.patch.object(linksterr, "_request", return_value=remote):
            linksterr.mirror_campaigns()
        c.refresh_from_db()
        self.assertEqual((c.status, c.priority), ("paused", 4))
        with mock.patch.object(linksterr, "_request", return_value={"campaigns": []}):
            out = linksterr.mirror_campaigns()
        c.refresh_from_db()
        self.assertEqual((c.status, out["ended"]), ("ended", [7]))
        self.assertTrue(c.status_log.filter(note__startswith="linksterr:").exists())

    def test_owner_switch_off_survives_mirror(self):
        remote = {"campaigns": [{"id": 3, "name": "@x", "status": "active", "platform": "instagram",
                                 "cta_url": "https://instagram.com/x"}]}
        with mock.patch.object(linksterr, "_request", return_value=remote):
            linksterr.mirror_campaigns()
            PromotedCampaign.objects.filter(linksterr_id=3).update(enabled_here=False)
            linksterr.mirror_campaigns()
        self.assertFalse(PromotedCampaign.objects.get(linksterr_id=3).enabled_here)
        self.assertEqual(services.live_campaigns("download"), [])

    def test_push_sends_stable_event_ids_and_moves_cursor(self):
        c = campaign(linksterr_id=12, source="linksterr")
        manual = campaign(name="@m", cta_url="https://instagram.com/m")
        now = timezone.now()
        e = PromotedExposure.objects.create(campaign=c, device="a" * 32, placement="download", country="IT",
                                            counted=True, clicked_at=now, back_sec=9, confirmed_at=now,
                                            confirm_counted=True, username="u.ser", turnstile="ok")
        PromotedExposure.objects.create(campaign=manual, device="a" * 32, placement="download")
        sent = []
        with mock.patch.object(linksterr, "_request",
                               side_effect=lambda m, p, payload=None: sent.append(payload) or
                               {"accepted": len(payload["events"]), "duplicates": 0, "rejected": []}):
            out = linksterr.push_events()
        events = sent[0]["events"]
        self.assertEqual(sorted(ev["id"] for ev in events),
                         sorted(f"fx{e.pk}:{t}" for t in ("impression", "click", "back", "confirm")))
        self.assertTrue(all(ev["campaign"] == 12 for ev in events))       # manual campaigns never leave
        confirm = next(ev for ev in events if ev["type"] == "confirm")
        self.assertEqual((confirm["username"], confirm["turnstile"], confirm["country"]), ("u.ser", "ok", "IT"))
        self.assertNotIn("device", json.dumps(events))
        self.assertEqual(out["accepted"], 4)
        self.assertTrue(PromotedSyncState.get(linksterr.CURSOR_KEY))
        with mock.patch.object(linksterr, "_request") as req:          # nothing new → nothing sent
            PromotedExposure.objects.filter(pk=e.pk).update(updated_at=now - timedelta(hours=1))
            linksterr.push_events()
            req.assert_not_called()
