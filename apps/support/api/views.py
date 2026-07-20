from django.shortcuts import get_object_or_404
from rest_framework import permissions, status
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.support.models import Ticket, TicketMessage, notify_admin_new_ticket
from .serializers import (
    CreateTicketSerializer,
    TicketDetailSerializer,
    TicketListSerializer,
)


class MyTicketsView(APIView):
    """GET  /api/v1/support/tickets/  — the current user's tickets
       POST /api/v1/support/tickets/  — open a new ticket (subject + first message)"""
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        qs = Ticket.objects.filter(user=request.user).prefetch_related('messages')
        return Response(TicketListSerializer(qs, many=True).data)

    def post(self, request):
        ser = CreateTicketSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        data = ser.validated_data

        ticket = Ticket.objects.create(
            user=request.user,
            subject=data['subject'].strip(),
            category=data['category'],
        )
        first = TicketMessage.objects.create(
            ticket=ticket, author=request.user,
            body=data['message'].strip(), is_staff=False,
        )
        notify_admin_new_ticket(ticket, first)
        return Response(TicketDetailSerializer(ticket).data, status=status.HTTP_201_CREATED)


class TicketDetailView(APIView):
    """GET /api/v1/support/tickets/<id>/ — a ticket with its full message thread."""
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request, ticket_id):
        ticket = get_object_or_404(Ticket, id=ticket_id, user=request.user)
        return Response(TicketDetailSerializer(ticket).data)


class TicketReplyView(APIView):
    """POST /api/v1/support/tickets/<id>/reply/ — add a reply to your own ticket."""
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request, ticket_id):
        ticket = get_object_or_404(Ticket, id=ticket_id, user=request.user)
        if ticket.status == Ticket.Status.CLOSED:
            return Response(
                {'error': {'code': 'closed', 'message': 'This ticket is closed.'}},
                status=status.HTTP_400_BAD_REQUEST,
            )
        body = (request.data.get('body') or '').strip()
        if not body:
            return Response(
                {'error': {'code': 'empty', 'message': 'Message cannot be empty.'}},
                status=status.HTTP_400_BAD_REQUEST,
            )

        TicketMessage.objects.create(ticket=ticket, author=request.user, body=body, is_staff=False)
        # A user reply on a pending ticket moves it back to open (needs support).
        if ticket.status == Ticket.Status.PENDING:
            ticket.status = Ticket.Status.OPEN
            ticket.save(update_fields=['status', 'updated_at'])

        ticket.refresh_from_db()
        return Response(TicketDetailSerializer(ticket).data)
