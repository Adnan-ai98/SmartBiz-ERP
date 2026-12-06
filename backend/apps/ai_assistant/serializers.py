from __future__ import annotations

from rest_framework import serializers

from .models import Conversation, Message, ToolCall, UsageDaily


class ToolCallSerializer(serializers.ModelSerializer):
    tool = serializers.CharField(source="tool_name")

    class Meta:
        model = ToolCall
        fields = ["id", "tool", "arguments", "status", "duration_ms", "result_summary"]


class AiMessageSerializer(serializers.ModelSerializer):
    tool_calls = ToolCallSerializer(many=True, read_only=True)

    class Meta:
        model = Message
        fields = [
            "id",
            "role",
            "content",
            "sources",
            "notice",
            "tool_calls",
            "input_tokens",
            "output_tokens",
            "created_at",
        ]


class ConversationSerializer(serializers.ModelSerializer):
    class Meta:
        model = Conversation
        fields = ["id", "title", "provider", "model", "created_at", "updated_at"]
        read_only_fields = ["provider", "model"]


class ConversationDetailSerializer(ConversationSerializer):
    messages = serializers.SerializerMethodField()

    class Meta(ConversationSerializer.Meta):
        fields = [*ConversationSerializer.Meta.fields, "messages"]

    def get_messages(self, obj: Conversation) -> list[dict]:
        qs = obj.messages.exclude(role="tool").prefetch_related("tool_calls")
        return AiMessageSerializer(qs, many=True).data  # type: ignore[return-value]


class AskInput(serializers.Serializer):
    content = serializers.CharField(max_length=2000, trim_whitespace=True)


class UsageRowSerializer(serializers.ModelSerializer):
    user = serializers.SerializerMethodField()

    class Meta:
        model = UsageDaily
        fields = ["day", "user", "requests", "input_tokens", "output_tokens"]

    def get_user(self, obj: UsageDaily) -> str:
        return obj.user.full_name or obj.user.email
