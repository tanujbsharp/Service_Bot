"""API URL configuration."""

from django.urls import path
from rest_framework.decorators import api_view
from rest_framework.response import Response

from api.views import kb, chat, viewer


@api_view(['GET'])
def health_check(request):
    """Health check endpoint."""
    return Response({'status': 'ok', 'version': '1.0.0'})


urlpatterns = [
    # Health
    path('health', health_check),

    # Knowledge Base
    path('api/v1/kb/upload', kb.upload_kb),
    path('api/v1/kb/<str:kb_id>/status', kb.get_kb_status),
    path('api/v1/kb/<str:kb_id>/images', kb.get_kb_images),
    path('api/v1/kb/<str:kb_id>/images/<str:image_id>', kb.get_kb_image_file),
    path('api/v1/kb/<str:kb_id>/search', kb.search_kb),
    path('api/v1/kb/<str:kb_id>', kb.delete_kb),

    # Chat
    path('api/v1/chat/query', chat.chat_query),
    path('api/v1/chat/query-multimodal', chat.chat_query_multimodal),

    # Viewer
    path('api/v1/viewer/<str:kb_id>', viewer.get_viewer_data),
    path('api/v1/viewer/<str:kb_id>/page/<int:page_number>', viewer.get_page_content),
]
