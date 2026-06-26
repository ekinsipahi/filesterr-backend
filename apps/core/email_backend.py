"""
Resend HTTP API email backend — uses HTTPS (port 443) instead of SMTP.
Render free tier blocks outbound SMTP; this backend bypasses it entirely.
"""
import requests
from django.conf import settings
from django.core.mail.backends.base import BaseEmailBackend


class ResendEmailBackend(BaseEmailBackend):
    API_URL = 'https://api.resend.com/emails'

    def send_messages(self, email_messages):
        api_key = getattr(settings, 'RESEND_API_KEY', '')
        if not api_key:
            if not self.fail_silently:
                raise RuntimeError('RESEND_API_KEY is not set.')
            return 0

        sent = 0
        for message in email_messages:
            payload = {
                'from':    message.from_email,
                'to':      message.to,
                'subject': message.subject,
                'text':    message.body,
            }
            for content, mimetype in getattr(message, 'alternatives', []):
                if mimetype == 'text/html':
                    payload['html'] = content
                    break

            try:
                res = requests.post(
                    self.API_URL,
                    json=payload,
                    headers={'Authorization': f'Bearer {api_key}'},
                    timeout=15,
                )
                res.raise_for_status()
                sent += 1
            except Exception as exc:
                if not self.fail_silently:
                    raise
        return sent
