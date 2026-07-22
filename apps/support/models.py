import logging
import uuid

from django.conf import settings
from django.db import models
from django.db.models.signals import post_save
from django.dispatch import receiver
from django.utils import timezone

logger = logging.getLogger(__name__)


class Ticket(models.Model):
    class Status(models.TextChoices):
        OPEN    = 'open',    'Open'        # waiting for support
        PENDING = 'pending', 'Pending'     # support replied, waiting on user
        CLOSED  = 'closed',  'Closed'

    class Category(models.TextChoices):
        GENERAL   = 'general',   'General'
        BILLING   = 'billing',   'Billing & payments'
        TECHNICAL = 'technical', 'Technical'
        ABUSE     = 'abuse',     'Report / Abuse'

    id         = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user       = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='tickets')
    subject    = models.CharField(max_length=200)
    category   = models.CharField(max_length=16, choices=Category.choices, default=Category.GENERAL)
    status     = models.CharField(max_length=12, choices=Status.choices, default=Status.OPEN, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True, db_index=True)

    class Meta:
        ordering = ['-updated_at']

    def __str__(self):
        return f'#{str(self.id)[:8]} · {self.subject}'


class TicketMessage(models.Model):
    id         = models.BigAutoField(primary_key=True)
    ticket     = models.ForeignKey(Ticket, on_delete=models.CASCADE, related_name='messages')
    author     = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
                                   null=True, blank=True, related_name='ticket_messages')
    body       = models.TextField()
    is_staff   = models.BooleanField(default=False)  # True = reply from support
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['created_at']

    def __str__(self):
        return f'{"staff" if self.is_staff else "user"} message on {self.ticket_id}'


@receiver(post_save, sender=TicketMessage)
def _on_ticket_message(sender, instance, created, **kwargs):
    if not created:
        return
    ticket = instance.ticket
    now = timezone.now()

    if instance.is_staff:
        # Support replied → awaiting the user, and notify them.
        Ticket.objects.filter(pk=ticket.pk).exclude(status=Ticket.Status.CLOSED).update(
            status=Ticket.Status.PENDING, updated_at=now,
        )
        _notify_user_of_reply(ticket, instance)
    else:
        # User message → just bump updated_at (reopen handled in the reply view).
        Ticket.objects.filter(pk=ticket.pk).update(updated_at=now)


def notify_admin_new_ticket(ticket, first_message):
    """Email the support inbox when a new ticket is opened (styled HTML). Never raises."""
    try:
        from datetime import datetime
        from django.core.mail import send_mail
        from django.template.loader import render_to_string

        to = getattr(settings, 'SUPPORT_NOTIFY_EMAIL', '')
        if not to:
            return
        admin_base = getattr(settings, 'ADMIN_BASE_URL', '').rstrip('/')
        admin_link = f'{admin_base}/admin/support/ticket/{ticket.id}/change/' if admin_base \
                     else '#'
        user_email = getattr(ticket.user, 'email', '(unknown)')

        html = render_to_string('emails/admin_new_ticket.html', {
            'category':   ticket.get_category_display(),
            'subject':    ticket.subject,
            'user_email': user_email,
            'body':       first_message.body,
            'admin_link': admin_link,
            'year':       datetime.now().year,
        })
        send_mail(
            subject=f'🎫 New ticket on Filesterr — {ticket.subject}',
            message=(
                f'New support ticket on Filesterr.\n\n'
                f'From:     {user_email}\n'
                f'Category: {ticket.get_category_display()}\n'
                f'Subject:  {ticket.subject}\n\n'
                f'Message:\n{first_message.body}\n\n'
                f'Open: {admin_link}'
            ),
            from_email=settings.DEFAULT_FROM_EMAIL,
            recipient_list=[to],
            html_message=html,
            fail_silently=True,
        )
    except Exception:
        logger.exception('admin new-ticket notification failed for ticket %s', ticket.pk)


def _notify_user_of_reply(ticket, message):
    """Email the ticket owner when support replies (styled HTML via Resend). Never raises."""
    try:
        from datetime import datetime
        from django.core.mail import send_mail
        from django.template.loader import render_to_string

        email = getattr(ticket.user, 'email', '')
        if not email:
            return
        frontend   = getattr(settings, 'FRONTEND_URL', 'https://filesterr.com')
        ticket_url = f'{frontend}/dashboard/support/{ticket.id}'

        html = render_to_string('emails/ticket_reply.html', {
            'subject':      ticket.subject,
            'reply_body':   message.body,
            'ticket_url':   ticket_url,
            'frontend_url': frontend,
            'year':         datetime.now().year,
        })
        send_mail(
            subject=f'🎉 Support replied to "{ticket.subject}" — Filesterr',
            message=(
                f'Support replied to your ticket "{ticket.subject}":\n\n'
                f'{message.body}\n\nView and reply: {ticket_url}'
            ),
            from_email=settings.DEFAULT_FROM_EMAIL,
            recipient_list=[email],
            html_message=html,
            fail_silently=True,
        )
    except Exception:
        logger.exception('ticket reply notification failed for ticket %s', ticket.pk)
