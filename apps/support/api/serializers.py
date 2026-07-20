from rest_framework import serializers

from apps.support.models import Ticket, TicketMessage


class TicketMessageSerializer(serializers.ModelSerializer):
    class Meta:
        model  = TicketMessage
        fields = ['id', 'body', 'is_staff', 'created_at']


class TicketListSerializer(serializers.ModelSerializer):
    last_message  = serializers.SerializerMethodField()
    message_count = serializers.SerializerMethodField()

    class Meta:
        model  = Ticket
        fields = ['id', 'subject', 'category', 'status',
                  'created_at', 'updated_at', 'last_message', 'message_count']

    def get_message_count(self, obj):
        return obj.messages.count()

    def get_last_message(self, obj):
        m = obj.messages.order_by('-created_at').first()
        if not m:
            return None
        return {
            'body':       (m.body[:120] + ('…' if len(m.body) > 120 else '')),
            'is_staff':   m.is_staff,
            'created_at': m.created_at,
        }


class TicketDetailSerializer(serializers.ModelSerializer):
    messages = TicketMessageSerializer(many=True, read_only=True)

    class Meta:
        model  = Ticket
        fields = ['id', 'subject', 'category', 'status',
                  'created_at', 'updated_at', 'messages']


class CreateTicketSerializer(serializers.Serializer):
    subject  = serializers.CharField(max_length=200)
    category = serializers.ChoiceField(choices=Ticket.Category.choices,
                                       default=Ticket.Category.GENERAL)
    message  = serializers.CharField()
