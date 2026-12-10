from datetime import date, timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core import mail
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from apps.promoted.models import UploaderEarning

from .models import PayoutMethod, PayoutRequest, PayoutSettingsHistory

URL = '/api/v1/payouts/'


@override_settings(SUPPORT_NOTIFY_EMAIL='owner@example.com')
class PayoutTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user('u@example.com', 'pw-123456', is_email_verified=True)
        self.c = APIClient()
        self.c.force_authenticate(self.user)
        PayoutMethod.objects.create(code='paypal', label='PayPal', account_format='email')
        PayoutMethod.objects.create(code='usdt_trc20', label='USDT', account_format='wallet', account_prefix='T')
        PayoutMethod.objects.create(code='old', label='Old', is_active=False)
        self._day = 0

    def earn(self, usd, final=True, live=True):
        self._day += 1
        UploaderEarning.objects.create(date=date(2026, 12, 1) + timedelta(days=self._day), owner_hash=f'h{self._day}',
                                       campaign=1, owner=self.user, amount_usd=Decimal(usd), final=final, live=live)

    def setup_paypal(self):
        r = self.c.put(URL + 'settings/', {'method': 'paypal', 'account': 'me@pay.example'}, format='json')
        self.assertEqual(r.status_code, 200, r.content)

    def request(self, amount=None):
        with self.captureOnCommitCallbacks(execute=True):
            return self.c.post(URL + 'request/', {} if amount is None else {'amount': amount}, format='json')

    # ── overview ────────────────────────────────────────────────────────────
    def test_login_required(self):
        self.assertEqual(APIClient().get(URL).status_code, 401)

    def test_shadow_mode_shows_no_money_and_blocks(self):
        self.earn('9.00', live=False)
        d = self.c.get(URL).json()
        self.assertFalse(d['live'])
        self.assertEqual(d['balance']['available'], '0.00')
        self.assertEqual(d['blocked_reason'], 'not_live')
        self.assertEqual([m['code'] for m in d['methods']], ['paypal', 'usdt_trc20'])   # inactive hidden

    def test_balance_counts_only_final_live_rows(self):
        self.earn('7.505'); self.earn('3.00', final=False); self.earn('4.00', live=False)
        d = self.c.get(URL).json()
        self.assertEqual(d['balance']['confirmed'], '7.50')
        self.assertEqual(d['balance']['available'], '7.50')
        self.assertEqual(d['minimum_usd'], '5.00')
        self.assertEqual(d['blocked_reason'], 'method_required')

    # ── settings ────────────────────────────────────────────────────────────
    def test_settings_validation_and_history(self):
        bad = [({'method': 'paypal', 'account': 'not-an-email'}, 'account_invalid'),
               ({'method': 'usdt_trc20', 'account': 'X' * 34}, 'account_invalid'),
               ({'method': 'paypal', 'account': ''}, 'account_required'),
               ({'method': 'old', 'account': 'a@b.co'}, 'method_unavailable'),
               ({'method': 'nope', 'account': 'a@b.co'}, 'method_unavailable')]
        for body, code in bad:
            r = self.c.put(URL + 'settings/', body, format='json')
            self.assertEqual((r.status_code, r.json()['error']['code']), (400, code), body)
        self.setup_paypal()
        self.c.put(URL + 'settings/', {'method': 'usdt_trc20', 'account': 'T' + 'a1' * 17}, format='json')
        self.c.put(URL + 'settings/', {'method': 'usdt_trc20', 'account': 'T' + 'a1' * 17}, format='json')  # no change
        self.assertEqual(PayoutSettingsHistory.objects.filter(user=self.user).count(), 2)
        self.assertEqual(self.c.get(URL).json()['settings']['method'], 'usdt_trc20')

    # ── requests ────────────────────────────────────────────────────────────
    def test_request_whole_balance_then_one_at_a_time(self):
        self.earn('7.50'); self.setup_paypal()
        r = self.request()
        self.assertEqual(r.status_code, 201, r.content)
        d = r.json()
        self.assertEqual(d['created']['amount_usd'], '7.50')
        self.assertEqual(d['balance']['available'], '0.00')
        self.assertEqual(d['blocked_reason'], 'request_open')
        self.assertEqual(self.request().json()['error']['code'], 'request_open')
        self.assertEqual(len(mail.outbox), 1)                      # owner told about the new request
        self.assertIn('owner@example.com', mail.outbox[0].to)
        pr = PayoutRequest.objects.get()
        self.assertFalse(pr.is_priority)
        self.assertEqual(pr.account, 'me@pay.example')

    def test_minimum_depends_on_plan(self):
        self.earn('4.00'); self.setup_paypal()
        r = self.request()
        self.assertEqual((r.status_code, r.json()['error']['code']), (400, 'below_minimum'))
        self.user.plan = 'premium'; self.user.save()
        self.c.force_authenticate(self.user)
        r = self.request('2.50')
        self.assertEqual(r.status_code, 201, r.content)
        self.assertTrue(PayoutRequest.objects.get().is_priority)

    def test_method_minimum_can_raise_the_floor(self):
        PayoutMethod.objects.filter(code='paypal').update(min_amount=Decimal('10'))
        self.earn('7.50'); self.setup_paypal()
        self.assertEqual(self.request().json()['error']['code'], 'below_minimum')

    def test_bad_amounts(self):
        self.earn('7.50'); self.setup_paypal()
        for amount, code in [('100', 'insufficient_balance'), ('abc', 'invalid_amount'), ('NaN', 'invalid_amount'),
                             ('Infinity', 'invalid_amount'), ('-5', 'below_minimum'), ('4.99', 'below_minimum')]:
            r = self.request(amount)
            self.assertEqual((r.status_code, r.json()['error']['code']), (400, code), amount)
        self.assertFalse(PayoutRequest.objects.exists())

    def test_unverified_email_cannot_request(self):
        self.earn('7.50'); self.setup_paypal()
        self.user.is_email_verified = False; self.user.save()
        self.c.force_authenticate(self.user)
        self.assertEqual(self.request().json()['error']['code'], 'email_unverified')

    def test_rejected_gives_balance_back_and_emails_user(self):
        self.earn('7.50'); self.setup_paypal(); self.request()
        pr = PayoutRequest.objects.get()
        pr.status = PayoutRequest.REJECTED; pr.note = 'Wrong account'; pr.save()
        pr.refresh_from_db()
        self.assertIsNotNone(pr.processed_at)
        d = self.c.get(URL).json()
        self.assertEqual(d['balance']['available'], '7.50')
        self.assertIsNone(d['blocked_reason'])
        self.assertIn('u@example.com', mail.outbox[-1].to)
        self.assertIn('Wrong account', mail.outbox[-1].body)

    def test_paid_stays_out_of_balance(self):
        self.earn('7.50'); self.setup_paypal(); self.request()
        pr = PayoutRequest.objects.get()
        pr.status = PayoutRequest.PAID; pr.tx_hash = 'TX123'; pr.save()
        self.earn('6.00')
        d = self.c.get(URL).json()
        self.assertEqual(d['balance']['paid'], '7.50')
        self.assertEqual(d['balance']['available'], '6.00')
        self.assertEqual(d['requests'][0]['tx_hash'], 'TX123')
        self.assertIn('TX123', mail.outbox[-1].body)

    def test_open_request_keeps_its_account_after_settings_change(self):
        self.earn('7.50'); self.setup_paypal(); self.request()
        self.c.put(URL + 'settings/', {'method': 'paypal', 'account': 'other@pay.example'}, format='json')
        self.assertEqual(PayoutRequest.objects.get().account, 'me@pay.example')
        self.assertEqual(self.c.get(URL).json()['requests'][0]['account'], 'me@p…mple')

    def test_users_never_see_each_others_payouts(self):
        self.earn('7.50'); self.setup_paypal(); self.request()
        other = get_user_model().objects.create_user('o@example.com', 'pw-123456', is_email_verified=True)
        c2 = APIClient(); c2.force_authenticate(other)
        d = c2.get(URL).json()
        self.assertEqual(d['requests'], [])
        self.assertEqual(d['balance']['available'], '0.00')
        self.assertEqual(d['settings'], {'method': None, 'account': ''})
