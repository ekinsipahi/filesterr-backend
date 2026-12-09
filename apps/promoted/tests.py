"""Follow gate (apps/promoted) — who sees it, ledger rules, counters, Linksterr protocol."""
import hashlib
import hmac
import io
import json
from datetime import timedelta, timezone as dt_timezone
from unittest import mock

from django.core.management import call_command
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from apps.files.models import File
from apps.users.models import User
from apps.users.services import TokenService

from . import linksterr, services
from .models import (PartnerIdMap, PromotedCampaign, PromotedDailyStat, PromotedExposure,
                     PromotedSyncState, UploaderEarning)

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

    def test_premium_owner_file_shows_gate_until_switched_off(self):
        # Owner 2026-12-09: paid files carry the sponsor step by default (that is what earns); the owner may turn it
        # off per file, and only while on a paid plan.
        self.owner.plan = "premium"
        self.owner.save(update_fields=["plan"])
        self.assertIsNotNone(self.gate()["gate"])
        self.file.gate_off = True
        self.file.save(update_fields=["gate_off"])
        self.assertEqual(self.gate(), {"gate": None, "reason": "owner_off"})
        self.owner.plan = "free"   # downgraded: a switch left on no longer counts
        self.owner.save(update_fields=["plan"])
        self.assertIsNotNone(self.gate()["gate"])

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
        self.assertNotIn("a" * 32, json.dumps(events))                    # only the keyed device id leaves
        self.assertEqual({ev["device"] for ev in events}, {linksterr.partner_id("device", "a" * 32)})
        self.assertEqual(out["accepted"], 4)
        self.assertTrue(PromotedSyncState.get(linksterr.CURSOR_KEY))
        with mock.patch.object(linksterr, "_request") as req:          # nothing new → nothing sent
            PromotedExposure.objects.filter(pk=e.pk).update(updated_at=now - timedelta(hours=1))
            linksterr.push_events()
            req.assert_not_called()


SALT = "s" * 40


@override_settings(LINKSTERR_PARTNER_URL="https://linksterr.example", LINKSTERR_PARTNER_SECRET="k" * 40,
                   FILESTERR_ID_SALT=SALT)
class UploaderEarningsTests(TestCase):
    """Filesterr side of uploader earnings: pseudonymous ids out, Linksterr's computed rows in."""

    def setUp(self):
        self.owner = User.objects.create_user(email="up@example.com", password="x" * 12, plan="premium")
        self.file = File.objects.create(original_name="a.zip", size=1, status=File.Status.READY, owner=self.owner,
                                        uploader_device="b" * 32)
        self.c = campaign(linksterr_id=21, source="linksterr")

    def _exposure(self, **kw):
        d = dict(campaign=self.c, device="a" * 32, placement="download", country="DE", counted=True,
                 file=self.file, ip_address="203.0.113.9")
        d.update(kw)
        return PromotedExposure.objects.create(**d)

    def _push(self):
        sent = []
        with mock.patch.object(linksterr, "_request", side_effect=lambda m, p, payload=None: sent.append(payload)
                               or {"accepted": len(payload["events"]), "duplicates": 0, "rejected": []}):
            linksterr.push_events()
        return [ev for b in sent for ev in b["events"]]

    @staticmethod
    def _h(kind, value):
        return hmac.new(SALT.encode(), f"{kind}:{value}".encode(), hashlib.sha256).hexdigest()[:32]

    def test_same_pseudonymous_ids_on_every_event_and_no_raw_values(self):
        now = timezone.now()
        e = self._exposure(clicked_at=now, back_sec=20, confirmed_at=now, confirm_counted=True, username="v.isitor")
        events = self._push()
        self.assertEqual(len(events), 4)
        day = e.first_shown_at.astimezone(dt_timezone.utc).date().isoformat()
        want = {"owner": self._h("owner", self.owner.pk), "file": self._h("file", self.file.pk),
                "device": self._h("device", "a" * 32), "ip": self._h("ip", f"{day}:203.0.113.9"), "plan": "premium"}
        for ev in events:
            self.assertEqual({k: ev[k] for k in want}, want)
        blob = json.dumps(events)
        for raw in ("a" * 32, "203.0.113.9", str(self.file.pk), str(self.owner.pk), "a.zip"):
            self.assertNotIn(raw, blob)
        self.assertEqual(dict(PartnerIdMap.objects.values_list("hash", "object_id")),
                         {want["owner"]: str(self.owner.pk), want["file"]: str(self.file.pk)})

    def test_no_owner_for_own_views_upload_gate_and_anonymous_files(self):
        anon = File.objects.create(original_name="b.zip", size=1, status=File.Status.READY)
        cases = [
            self._exposure(device="1" * 32, user=self.owner),                 # logged-in owner
            self._exposure(device="b" * 32),                                  # the browser that uploaded it
            self._exposure(device="2" * 32, placement="upload"),              # upload gate never earns
            self._exposure(device="3" * 32, file=anon),                       # no account owner
        ]
        events = self._push()
        self.assertEqual(len(events), len(cases))
        for ev in events:
            self.assertEqual((ev["owner"], ev["file"], ev["plan"]), ("", "", ""))
            self.assertRegex(ev["device"], r"^[0-9a-f]{32}$")
        self.assertFalse(PartnerIdMap.objects.exists())

    def test_without_salt_nothing_extra_leaves(self):
        self._exposure()
        with mock.patch.object(linksterr, "_salt", return_value=""):
            events = self._push()
        self.assertFalse({"owner", "file", "device", "ip", "plan"} & set(events[0]))

    def test_salt_derived_from_secret_key_when_unset(self):
        with override_settings(FILESTERR_ID_SALT="", SECRET_KEY="s" * 50):
            a = linksterr.partner_id("owner", 7)
            self.assertEqual(a, linksterr.partner_id("owner", 7))           # stable
            self.assertRegex(a, r"^[0-9a-f]{32}$")
            self.assertNotEqual(linksterr._salt(), "s" * 50)                # SECRET_KEY itself is never the key
        with override_settings(FILESTERR_ID_SALT="", SECRET_KEY="t" * 50):
            self.assertNotEqual(a, linksterr.partner_id("owner", 7))
        with override_settings(FILESTERR_ID_SALT="explicit", SECRET_KEY="s" * 50):
            self.assertNotEqual(a, linksterr.partner_id("owner", 7))        # explicit salt wins

    def test_dwell_beacon_one_value_per_day_sent_from_five_seconds(self):
        e = self._exposure()
        token = services.make_token(e)
        client = APIClient()
        url = "/api/v1/gate/dwell/"
        self.assertEqual(client.post(url, {"t": token, "s": 3}, format="json").status_code, 204)
        self.assertEqual([ev["type"] for ev in self._push()], ["impression"])      # < 5 s is not sent
        client.post(url, {"t": token, "s": 8}, format="json")
        client.post(url, {"t": token, "s": 4}, format="json")                      # never lowers the day's value
        e.refresh_from_db()
        self.assertEqual(e.dwell_sec, 8)
        dwell = [ev for ev in self._push() if ev["type"] == "dwell"]
        day = e.dwell_at.astimezone(dt_timezone.utc).date().isoformat()
        self.assertEqual([(d["id"], d["seconds"]) for d in dwell], [(f"fx{e.pk}:dwell:{day}", 8)])
        client.post(url, {"t": "forged", "s": 900}, format="json")
        e.refresh_from_db()
        self.assertEqual(e.dwell_sec, 8)

    def test_pull_maps_rows_drops_vanished_pending_rows_and_never_rewrites_final_days(self):
        self._exposure()
        self._push()                                                            # writes the id map
        oh, fh = self._h("owner", self.owner.pk), self._h("file", self.file.pk)
        day = timezone.now().date() - timedelta(days=1)
        row = {"owner": oh, "file": fh, "country": "DE", "campaign": 21, "card_id": 3, "premium": True,
               "visitors": 40, "taps": 5, "follows": "2.4100", "amount_usd": "0.021300"}
        stray = {**row, "country": "FR", "amount_usd": "0.5"}
        nobody = {**row, "owner": "", "file": "", "country": "US"}
        paths = []

        def reply(rows, final):
            return lambda m, p, payload=None: paths.append(p) or {"date": str(day), "final": final, "live": False,
                                                                  "rows": rows}
        with mock.patch.object(linksterr, "_request", side_effect=reply([row, stray, nobody], False)):
            linksterr.pull_earnings(dates=[day])
        self.assertEqual(paths, [f"{linksterr.EARNINGS_PATH}?date={day.isoformat()}"])   # query is signed
        self.assertEqual(UploaderEarning.objects.count(), 2)                    # no-owner row not stored
        e = UploaderEarning.objects.get(country="DE")
        self.assertEqual((e.owner, e.file, e.visitors, str(e.amount_usd), e.final, e.live),
                         (self.owner, self.file, 40, "0.021300", False, False))
        with mock.patch.object(linksterr, "_request", side_effect=reply([row], True)):
            linksterr.pull_earnings(dates=[day])
        self.assertEqual(list(UploaderEarning.objects.values_list("country", "final")), [("DE", True)])
        with mock.patch.object(linksterr, "_request", side_effect=reply([{**row, "amount_usd": "9"}], True)):
            linksterr.pull_earnings(dates=[day])
        self.assertEqual(str(UploaderEarning.objects.get().amount_usd), "0.021300")    # final day untouched

    def test_earnings_dates_include_pending_days(self):
        today = timezone.now().date()
        UploaderEarning.objects.create(date=today - timedelta(days=9), owner_hash="c" * 32, campaign=1)
        self.assertEqual(linksterr.earnings_dates(today),
                         sorted({today, today - timedelta(days=1), today - timedelta(days=2),
                                 today - timedelta(days=9)}))

    def test_earnings_404_before_linksterr_deploys_is_quiet(self):
        with mock.patch.object(linksterr, "_request",
                               side_effect=linksterr.PartnerError("GET → HTTP 404", status=404)):
            self.assertIsNone(linksterr.run_earnings())
        with mock.patch.object(linksterr, "_request",
                               side_effect=linksterr.PartnerError("GET → HTTP 500", status=500)):
            with self.assertRaises(linksterr.PartnerError):
                linksterr.run_earnings()
        self.assertTrue(linksterr._locked("earnings"))                       # lock released both times
        linksterr._unlock("earnings")

    def test_sync_command_survives_missing_earnings_endpoint(self):
        self._exposure()
        def fake(method, path, payload=None):
            if path.startswith(linksterr.EARNINGS_PATH):
                raise linksterr.PartnerError("HTTP 404", status=404)
            if method == "GET":
                return {"campaigns": [{"id": 21, "name": "@brand", "status": "active", "platform": "instagram",
                                       "cta_url": "https://instagram.com/brand"}]}
            return {"accepted": len(payload["events"]), "duplicates": 0, "rejected": []}
        out = io.StringIO()
        with mock.patch.object(linksterr, "_request", side_effect=fake):
            call_command("sync_linksterr", stdout=out)
        self.assertIn('"accepted": 1,', out.getvalue().split("push:")[1])
        self.assertIn('earnings: {"skipped"', out.getvalue())

    def test_first_successful_earnings_pull_rewinds_push_cursor_once(self):
        later = "2026-12-10T08:00:00+00:00"
        PromotedSyncState.put(linksterr.CURSOR_KEY, later)
        with mock.patch.object(linksterr, "_request",
                               side_effect=linksterr.PartnerError("GET → HTTP 404", status=404)):
            linksterr.run_earnings()
        self.assertEqual(PromotedSyncState.get(linksterr.CURSOR_KEY), later)          # Linksterr not live yet
        empty = {"date": "2026-12-10", "final": False, "live": False, "rows": []}
        with mock.patch.object(linksterr, "_request", return_value=empty):
            linksterr.run_earnings()
        self.assertEqual(PromotedSyncState.get(linksterr.CURSOR_KEY), linksterr.REPUSH_FROM.isoformat())
        PromotedSyncState.put(linksterr.CURSOR_KEY, later)                              # pushes move it on again
        with mock.patch.object(linksterr, "_request", return_value=empty):
            linksterr.run_earnings()
        self.assertEqual(PromotedSyncState.get(linksterr.CURSOR_KEY), later)          # only once
        self.assertTrue(linksterr._locked("push"))                                     # push lock released
        linksterr._unlock("push")

    def test_repush_waits_while_a_push_is_running(self):
        PromotedSyncState.put(linksterr.CURSOR_KEY, "2026-12-10T08:00:00+00:00")
        self.assertTrue(linksterr._locked("push"))
        try:
            linksterr._repush_once_after_linksterr_upgrade()
        finally:
            linksterr._unlock("push")
        self.assertFalse(PromotedSyncState.get(linksterr.REPUSH_DONE_KEY))            # retried next hour



@override_settings(LINKSTERR_PARTNER_URL="https://linksterr.example", LINKSTERR_PARTNER_SECRET="k" * 40,
                   FILESTERR_ID_SALT=SALT)
class EarningsApiTests(TestCase):
    RATES = {"model": "unified", "creator_share": "0.25", "premium_multiplier": "1.8", "min_dwell_sec": 5,
             "max_devices_per_ip": 3, "pay_since": None, "live": False, "final_after_days": 2}

    def setUp(self):
        self.user = User.objects.create_user(email="earn@example.com", password="x" * 12)
        self.file = File.objects.create(original_name="pack.zip", size=1, status=File.Status.READY, owner=self.user)
        self.client = APIClient()
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {TokenService.make_pair(self.user)['access']}")

    def _row(self, days_ago, live, final, amount, visitors, **kw):
        d = timezone.now().date() - timedelta(days=days_ago)
        return UploaderEarning.objects.create(date=d, owner_hash="a" * 32, file_hash="b" * 32, campaign=1 + days_ago,
                                              owner=self.user, file=self.file, visitors=visitors,
                                              amount_usd=amount, live=live, final=final, **kw)

    def test_rates_empty_until_fetched_then_validated(self):
        self.assertEqual(self.client.get("/api/v1/earnings/rates/").json()["available"], False)
        bad = {**self.RATES, "premium_multiplier": "99", "min_dwell_sec": True, "pay_since": "nope"}
        with mock.patch.object(linksterr, "_request", return_value=bad):
            linksterr.refresh_rates()
        r = APIClient().get("/api/v1/earnings/rates/").json()
        self.assertEqual((r["available"], r["premium_multiplier"], r["min_dwell_sec"]), (True, None, None))
        with mock.patch.object(linksterr, "_request", return_value=self.RATES):
            linksterr.refresh_rates()
        r = APIClient().get("/api/v1/earnings/rates/").json()
        self.assertEqual((r["premium_multiplier"], r["min_dwell_sec"], r["live"]), ("1.8", 5, False))
        self.assertEqual(r["payout_min_usd"], {"free": "5.00", "premium": "2.00"})

    def test_shadow_mode_shows_visitors_but_no_money(self):
        self._row(5, live=False, final=True, amount="1.25", visitors=40)
        r = self.client.get("/api/v1/earnings/me/").json()
        self.assertEqual((r["live"], r["visitors_30d"], r["confirmed_usd"], r["pending_usd"]), (False, 40, None, None))
        self.assertNotIn("amount_usd", r["days"][0])
        self.assertEqual(r["files"][0]["visitors_30d"], 40)
        self.assertNotIn("amount_usd_30d", r["files"][0])
        self.assertEqual(r["payout_min_usd"], "5.00")

    def test_live_rows_split_confirmed_and_pending(self):
        self._row(5, live=True, final=True, amount="1.25", visitors=40)
        self._row(0, live=True, final=False, amount="0.30", visitors=9)
        self._row(40, live=True, final=True, amount="2.00", visitors=70)        # outside the 30-day charts
        r = self.client.get("/api/v1/earnings/me/").json()
        self.assertEqual((r["live"], r["confirmed_usd"], r["pending_usd"], r["visitors_30d"]),
                         (True, "3.25", "0.30", 49))
        self.assertEqual(r["files"][0]["amount_usd_30d"], "1.55")
        self.assertEqual(r["days"][-1], {"date": timezone.now().date().isoformat(), "visitors": 9, "amount_usd": "0.30"})

    def test_only_own_rows_and_login_required(self):
        other = User.objects.create_user(email="other@example.com", password="x" * 12)
        UploaderEarning.objects.create(date=timezone.now().date(), owner_hash="c" * 32, campaign=9, owner=other,
                                       visitors=500, amount_usd="9", live=True, final=True)
        r = self.client.get("/api/v1/earnings/me/").json()
        self.assertEqual((r["visitors_30d"], r["confirmed_usd"]), (0, None))
        self.assertEqual(APIClient().get("/api/v1/earnings/me/").status_code, 401)


# ── language before geo (owner 2026-12-09, same rules as Linksterr gateway/audience.py) ──
RU_KB = "йфыняжэх"            # KeyQ KeyA KeyS KeyY Semicolon Quote BracketLeft BracketRight
IT_KB = "qasyòàè+"
CLEAN_RU = {**CLEAN_DE, "country": "RU"}
VPN_NL = {**CLEAN_DE, "country": "NL", "is_vpn": True}


@override_settings(PROMOTED_GATE_ENABLED=True, PROMOTED_TURNSTILE=False)
class AudienceTests(TestCase):
    def setUp(self):
        from . import audience
        audience._blocked_cache.update(at=0.0, lists=None)
        self.A = audience
        self.owner = User.objects.create_user(email="up2@example.com", password="Sup3r-secret-pw!")
        self.file = File.objects.create(original_name="b.zip", size=5, status=File.Status.READY,
                                        owner=self.owner, storage_key="t/b")
        self.perfume = campaign(name="@perfume", cta_url="https://instagram.com/perfume", priority=24,
                                priority_countries="US,AU")
        self.its = campaign(name="@its", cta_url="https://instagram.com/its", priority=24,
                            priority_countries="US,AU", priority_languages="en")
        self.iaia = campaign(name="@iaia", cta_url="https://instagram.com/iaia", priority=24,
                             priority_countries="IT", priority_languages="it")
        self.feja = campaign(name="@feja", platform="tiktok", cta_url="https://www.tiktok.com/@feja",
                             priority_countries="RUSSIAN", priority_languages="ru,uk,be,kk")
        self.plot = campaign(name="@plot", platform="tiktok", cta_url="https://www.tiktok.com/@plot")

    def options(self, aud):
        live = services.live_campaigns("download")
        return services.platform_options([c for c in live if services._targets(c, aud)], aud)

    def test_keyboard_beats_language_beats_english_and_geo(self):
        b = self.A.build
        ru_kb = b(cc="NL", tunnel=True, header="en-US", client={"k": RU_KB})
        self.assertEqual((self.feja.priority_rank(ru_kb), self.its.priority_rank(ru_kb)), (3, 1))
        for _ in range(10):
            self.assertEqual(services.pick(services.eligible(ru_kb, "download")).pk, self.feja.pk)
            self.assertEqual(self.options(ru_kb)["tiktok"].pk, self.feja.pk)      # outside its RUSSIAN countries too
        italian_in_us = b(cc="US", header="it-IT")
        for _ in range(10):
            self.assertEqual(services.pick(services.eligible(italian_in_us, "download")).pk, self.iaia.pk)
        english = b(cc="NG", header="en-NG")
        for _ in range(10):
            self.assertEqual(self.options(english)["instagram"].pk, self.its.pk)
        us = {services.pick(services.eligible(b(cc="US", header="en-US"), "download")).pk for _ in range(40)}
        self.assertEqual(us, {self.perfume.pk, self.its.pk})                     # geo ties with English
        self.assertEqual(self.feja.priority_rank(b(cc="KZ", header="en-US")), 1)  # no language match → the region
        self.assertEqual(self.iaia.priority_rank(b(cc="CH", header="de-CH", client={"k": IT_KB})), 3)
        self.assertEqual(self.its.priority_rank(b(cc="BR", header="pt-BR")), 0)
        vpn_us = b(cc="NL", tunnel=True, header="es-ES", client={"z": "America/New_York"})
        self.assertEqual(self.perfume.priority_rank(vpn_us), 1)                  # time zone, not the VPN IP

    def test_clean_russian_ip_gets_no_instagram_a_vpn_gets_both(self):
        clean = self.A.build(cc="RU", header="ru-RU")
        self.assertEqual(clean.blocked, {"instagram"})
        self.assertEqual(self.options(clean), {})                                # no choice: Instagram does not open
        self.assertEqual({services.pick(services.eligible(clean, "download")).platform for _ in range(20)},
                         {"tiktok"})
        vpn = self.A.build(cc="NL", tunnel=True, header="ru-RU")
        self.assertEqual(set(self.options(vpn)), {"instagram", "tiktok"})
        with mock.patch("apps.promoted.services.visitor_geo", return_value=CLEAN_RU):
            body = APIClient(HTTP_USER_AGENT=CHROME).get(
                f"/api/v1/gate/?placement=download&file={self.file.share_token}&lang=ru&pl=ru-RU").json()
        self.assertEqual((body["reason"], body["gate"]["platform"], body["gate"]["campaign"]),
                         ("new", "tiktok", self.feja.pk))

    def test_gate_reads_keyboard_and_time_zone_and_records_them(self):
        client = APIClient(HTTP_USER_AGENT=CHROME, HTTP_ACCEPT_LANGUAGE="en-US,en;q=0.9")
        q = f"/api/v1/gate/?placement=download&file={self.file.share_token}&lang=en&kb={RU_KB}&tz=Europe/Moscow"
        with mock.patch("apps.promoted.services.visitor_geo", return_value=VPN_NL):
            body = client.get(q).json()
            self.assertEqual(body["reason"], "choice")
            res = client.post("/api/v1/gate/choose/", {"t": body["choice"]["token"], "p": "tiktok"}, format="json")
        self.assertEqual(res.json()["gate"]["campaign"], self.feja.pk)
        exp = PromotedExposure.objects.get(campaign=self.feja)
        self.assertEqual(exp.audience, {"lang": "en", "kb": "ru", "tz": "Europe/Moscow", "tzc": "RU"})
        self.assertFalse(exp.counted)                                             # a VPN still never counts

    def test_malformed_signals_are_dropped(self):
        c = self.A.clean_client
        self.assertEqual(c({"pl": "ru-RU", "kb": RU_KB, "tz": "Europe/Rome"}),
                         {"l": "ru-RU", "k": RU_KB, "z": "Europe/Rome"})
        self.assertEqual(c({"pl": "<script>", "kb": "short", "tz": "Mars/Base"}), {})
        self.assertEqual(c({"pl": "x" * 500, "kb": RU_KB * 3, "tz": "Europe/" + "a" * 60}), {})
        self.assertEqual(self.A.clean_languages("RU, uk;it,<b>,english,en"), "en,it,ru,uk")

    def test_mirror_pulls_languages_and_blocked_platforms(self):
        remote = {"campaigns": [{"id": 8, "name": "@its_sswss", "status": "active", "platform": "instagram",
                                 "cta_url": "https://instagram.com/its_sswss", "priority_countries": "US,AU",
                                 "priority_languages": "en, <x>"}],
                  "blocked_platforms": {"instagram": ["RU", "IR", "zz", "R1"], "tiktok": ["IN"], "x": ["US"]}}
        with override_settings(LINKSTERR_PARTNER_SECRET="k" * 40, LINKSTERR_PARTNER_URL="https://linksterr.example"):
            with mock.patch.object(linksterr, "_request", return_value=remote):
                out = linksterr.mirror_campaigns()
        self.assertEqual(PromotedCampaign.objects.get(linksterr_id=8).priority_languages, "en")
        self.assertEqual(out["blocked"], {"instagram": "IR,RU,ZZ", "tiktok": "IN"})
        self.assertEqual(self.A.blocked_lists()["tiktok"], {"IN"})
        self.assertEqual(self.A.build(cc="CN").blocked, set())                    # Linksterr's list replaced the default
        too_long = {"campaigns": remote["campaigns"], "blocked_platforms": {"tiktok": [f"{a}{b}" for a in "ABCDEFGHIJK"
                                                                                         for b in "XY"]}}
        with override_settings(LINKSTERR_PARTNER_SECRET="k" * 40, LINKSTERR_PARTNER_URL="https://linksterr.example"):
            with mock.patch.object(linksterr, "_request", return_value=too_long):
                linksterr.mirror_campaigns()
        self.assertEqual(self.A.blocked_lists()["tiktok"], {"IN"})                # does not fit → the previous list stays
