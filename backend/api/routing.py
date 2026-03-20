"""WebSocket URL routing."""

from django.urls import path
from api.consumers import ChatStreamConsumer

websocket_urlpatterns = [
    path('api/v1/chat/stream', ChatStreamConsumer.as_asgi()),
]
