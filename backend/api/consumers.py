"""WebSocket consumer for streaming chat responses."""

import json
import logging

from channels.generic.websocket import WebsocketConsumer
from django.conf import settings as django_settings

from api.models import TextChunk
from services.embedder import get_embedder
from services.vector_store import VectorStore
from services.llm import (
    build_rag_prompt,
    invoke_bedrock_stream,
    describe_image_with_bedrock,
    get_mock_response,
    parse_llm_response,
    SYSTEM_PROMPT,
)

logger = logging.getLogger(__name__)


class ChatStreamConsumer(WebsocketConsumer):
    """Synchronous WebSocket consumer for chat streaming."""

    def connect(self):
        self.accept()

    def disconnect(self, close_code):
        logger.info('WebSocket client disconnected')

    def receive(self, text_data=None, bytes_data=None):
        try:
            request = json.loads(text_data)
            message = request.get('message', '').strip()
            kb_id = request.get('kb_id', '')

            if not message:
                self.send(text_data=json.dumps({'type': 'error', 'detail': 'Message cannot be empty'}))
                return

            # USE_LLM=0: send mock response using RAG context for relevant images
            if not django_settings.USE_LLM:
                context_chunks = self._get_context_chunks(kb_id, message) if kb_id else []
                mock = get_mock_response(message, context_chunks=context_chunks, kb_id=kb_id)
                words = mock['answer'].split(' ')
                for i, word in enumerate(words):
                    token = word + (' ' if i < len(words) - 1 else '')
                    self.send(text_data=json.dumps({'type': 'token', 'content': token}))

                self.send(text_data=json.dumps({
                    'type': 'complete',
                    'answer': mock['answer'],
                    'troubleshoot_tree': mock.get('troubleshoot_tree'),
                    'response_tree': mock.get('response_tree'),
                    'citations': mock.get('citations', []),
                    'images': mock.get('images', []),
                }))
                return

            # Real Bedrock streaming
            images = request.get('images', [])
            image_description = ''
            image_base64 = ''
            image_media_type = 'image/png'

            import boto3
            client = boto3.client('bedrock-runtime', region_name=django_settings.AWS_REGION)

            if images:
                for img_data in images[:1]:
                    if 'base64,' in img_data:
                        header = img_data.split('base64,')[0]
                        if 'image/jpeg' in header:
                            image_media_type = 'image/jpeg'
                        elif 'image/webp' in header:
                            image_media_type = 'image/webp'
                        elif 'image/gif' in header:
                            image_media_type = 'image/gif'
                        image_base64 = img_data.split('base64,')[1]
                    else:
                        image_base64 = img_data
                    try:
                        image_description = describe_image_with_bedrock(
                            client, django_settings.BEDROCK_MODEL_ID, image_base64, image_media_type
                        )
                    except Exception as e:
                        logger.warning('Image description failed: %s', e)

            # Use image description to augment vector search
            search_query = message
            if image_description:
                search_query = f"{message} {image_description}"

            context_chunks = []
            if kb_id:
                context_chunks = self._get_context_chunks(kb_id, search_query)

            messages = build_rag_prompt(
                message, context_chunks, image_description,
                image_base64=image_base64, image_media_type=image_media_type,
            )

            full_text = ''
            for token in invoke_bedrock_stream(client, django_settings.BEDROCK_MODEL_ID, messages):
                full_text += token
                self.send(text_data=json.dumps({'type': 'token', 'content': token}))

            parsed = parse_llm_response(full_text, context_chunks)
            self.send(text_data=json.dumps({'type': 'complete', **parsed}))

        except Exception as e:
            logger.error('WebSocket error: %s', e)
            try:
                self.send(text_data=json.dumps({'type': 'error', 'detail': str(e)}))
            except Exception:
                pass

    def _get_context_chunks(self, kb_id, query, top_k=8):
        embedder = get_embedder(django_settings.USE_LLM, django_settings.AWS_REGION)

        if not django_settings.USE_LLM:
            chunks = TextChunk.objects.filter(kb_id=kb_id)
            if chunks.exists():
                embedder.fit([c.content for c in chunks])

        vector_store = VectorStore(kb_id)
        if not vector_store.load():
            return []

        query_embedding = embedder.embed(query)
        results = vector_store.search(query_embedding, top_k=top_k)

        context = []
        for chunk_id, score in results:
            try:
                chunk = TextChunk.objects.get(chunk_id=chunk_id)
                context.append({
                    'chunk_id': chunk.chunk_id,
                    'content': chunk.content,
                    'page_number': chunk.page_number,
                    'section_heading': chunk.section_heading,
                    'image_ids': chunk.image_ids or [],
                    'score': score,
                })
            except TextChunk.DoesNotExist:
                pass
        return context
