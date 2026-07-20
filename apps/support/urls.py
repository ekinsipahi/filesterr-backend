from django.urls import path

from .api.views import MyTicketsView, TicketDetailView, TicketReplyView

urlpatterns = [
    path('tickets/',                       MyTicketsView.as_view(),    name='ticket-list'),
    path('tickets/<uuid:ticket_id>/',      TicketDetailView.as_view(), name='ticket-detail'),
    path('tickets/<uuid:ticket_id>/reply/', TicketReplyView.as_view(), name='ticket-reply'),
]
