"""
Security regression tests — 2026-12-09 premium self-grant incident.

`plan` used to be client-writable on register and PATCH /auth/me/, and both
payment webhooks skipped signature checks when their secret was missing.
"""
import hashlib
import hmac
import json
import time

from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from apps.users.models import User
from apps.users.services import TokenService


class PlanCannotBeSelfGrantedTests(TestCase):
    def setUp(self):
        self.client = APIClient()

    def test_register_ignores_plan(self):
        res = self.client.post('/api/v1/auth/register/', {
            'email': 'attacker@example.com', 'username': 'i186x',
            'password': 'Sup3r-secret-pw!', 'password2': 'Sup3r-secret-pw!',
            'plan': 'promax',
        }, format='json')
        self.assertIn(res.status_code, (200, 201), res.content)
        user = User.objects.get(email='attacker@example.com')
        self.assertEqual(user.plan, 'free')

    def test_patch_me_cannot_change_plan_or_email(self):
        user = User.objects.create_user(email='free@example.com', password='Sup3r-secret-pw!')
        user.is_email_verified = True
        user.save(update_fields=['is_email_verified'])
        access = TokenService.make_pair(user)['access']
        self.client.credentials(HTTP_AUTHORIZATION=f'Bearer {access}')
        res = self.client.patch('/api/v1/auth/me/', {
            'plan': 'promax', 'email': 'victim@example.com', 'username': 'newname',
        }, format='json')
        self.assertEqual(res.status_code, 200, res.content)
        user.refresh_from_db()
        self.assertEqual(user.plan, 'free')
        self.assertEqual(user.email, 'free@example.com')
        self.assertEqual(user.username, 'newname')      # harmless profile fields still editable
        self.assertEqual(res.json()['plan'], 'free')


class WebhooksFailClosedTests(TestCase):
    @override_settings(DEBUG=False, NOWPAYMENTS_IPN_SECRET='')
    def test_nowpayments_rejects_when_secret_missing(self):
        from apps.payments.services import verify_ipn_signature
        self.assertFalse(verify_ipn_signature(b'{"payment_status":"finished"}', 'anything'))

    @override_settings(DEBUG=False, NOWPAYMENTS_IPN_SECRET='s3cret')
    def test_nowpayments_valid_signature_still_passes(self):
        from apps.payments.services import verify_ipn_signature
        body = {'payment_status': 'finished', 'order_id': 'x'}
        sorted_str = json.dumps(dict(sorted(body.items())), separators=(',', ':'))
        sig = hmac.new(b's3cret', sorted_str.encode(), hashlib.sha512).hexdigest()
        self.assertTrue(verify_ipn_signature(json.dumps(body).encode(), sig))
        self.assertFalse(verify_ipn_signature(json.dumps(body).encode(), ''))

    @override_settings(DEBUG=False, PADDLE_WEBHOOK_SECRET='')
    def test_paddle_rejects_when_secret_missing(self):
        from apps.payments.paddle import verify_signature
        self.assertFalse(verify_signature(b'{}', 'ts=1;h1=abc'))

    @override_settings(DEBUG=False, PADDLE_WEBHOOK_SECRET='pdl')
    def test_paddle_signature_and_replay_window(self):
        from apps.payments.paddle import verify_signature
        raw = b'{"event_type":"subscription.created"}'

        def header(ts):
            h1 = hmac.new(b'pdl', f'{ts}:{raw.decode()}'.encode(), hashlib.sha256).hexdigest()
            return f'ts={ts};h1={h1}'

        self.assertTrue(verify_signature(raw, header(int(time.time()))))
        self.assertFalse(verify_signature(raw, header(int(time.time()) - 3600)))   # replayed
        self.assertFalse(verify_signature(raw, ''))
