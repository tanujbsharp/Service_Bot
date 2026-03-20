"""Chat endpoints with RAG pipeline."""

import logging

from django.conf import settings as django_settings
from rest_framework.decorators import api_view
from rest_framework.response import Response
from rest_framework import status

from api.models import TextChunk, KnowledgeBase
from services.embedder import get_embedder
from services.vector_store import VectorStore
from services.llm import (
    build_rag_prompt,
    invoke_bedrock,
    describe_image_with_bedrock,
    get_mock_response,
)

logger = logging.getLogger(__name__)


def _get_context_chunks(kb_id, query, top_k=8):
    """Retrieve relevant context chunks via vector search."""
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
                'chunk_type': chunk.chunk_type or 'text',
                'procedure_id': chunk.procedure_id or '',
                'step_number': chunk.step_number or 0,
                'linked_figure_ids': chunk.linked_figure_ids or [],
            })
        except TextChunk.DoesNotExist:
            pass

    context = _rerank_chunks(context)
    return context


def _rerank_chunks(context: list[dict]) -> list[dict]:
    """Re-rank context chunks: boost procedure steps, penalize generic headings,
    and ensure section diversity so similar sections don't crowd each other out."""
    GENERIC_HEADINGS = {'table of contents', 'contents', 'index', 'about this manual',
                        'legal information', 'trademarks', 'notices'}

    for chunk in context:
        base_score = chunk.get('score', 0.0)
        # Boost procedure steps — they're the most actionable content
        if chunk.get('chunk_type') == 'procedure_step':
            chunk['score'] = base_score * 1.5
        # Penalize generic/TOC content
        heading = (chunk.get('section_heading') or '').lower().strip()
        if heading in GENERIC_HEADINGS:
            chunk['score'] = base_score * 0.5

    context.sort(key=lambda c: c.get('score', 0), reverse=True)

    # Section diversity: don't let one section take all top slots when multiple
    # sections have similar scores. Keep first 2 chunks per section in order,
    # then interleave the rest. This helps when similar content exists across
    # sections (e.g. timer motor in FL vs CD component testing).
    section_count: dict[str, int] = {}
    prioritised: list[dict] = []
    deferred: list[dict] = []
    for chunk in context:
        sec = (chunk.get('section_heading') or '').strip()
        section_count[sec] = section_count.get(sec, 0) + 1
        if section_count[sec] <= 2:
            prioritised.append(chunk)
        else:
            deferred.append(chunk)

    return prioritised + deferred


def _expand_to_bundle(context_chunks: list[dict], kb_id: str, max_total: int = 12) -> list[dict]:
    """Expand context by fetching sibling procedure steps.

    If a procedure_step chunk is in the results, fetch all other steps
    from the same procedure to give the LLM the complete procedure.
    Limits expansion to top 2 procedures to avoid flooding with generic content.
    """
    existing_ids = {c['chunk_id'] for c in context_chunks}

    # Count how many retrieved chunks belong to each procedure — expand only top 2
    proc_counts: dict[str, int] = {}
    for c in context_chunks:
        pid = c.get('procedure_id', '')
        if pid and c.get('chunk_type') == 'procedure_step':
            proc_counts[pid] = proc_counts.get(pid, 0) + 1

    if not proc_counts:
        return context_chunks

    # Take top 2 procedures by retrieval count
    top_procs = sorted(proc_counts, key=proc_counts.get, reverse=True)[:2]

    # Fetch sibling steps only for top procedures
    siblings = TextChunk.objects.filter(
        kb_id=kb_id,
        procedure_id__in=top_procs,
        chunk_type='procedure_step',
    ).exclude(chunk_id__in=existing_ids).order_by('step_number')

    for chunk in siblings:
        if len(context_chunks) >= max_total:
            break
        context_chunks.append({
            'chunk_id': chunk.chunk_id,
            'content': chunk.content,
            'page_number': chunk.page_number,
            'section_heading': chunk.section_heading,
            'image_ids': chunk.image_ids or [],
            'score': 0.5,
            'chunk_type': chunk.chunk_type or 'text',
            'procedure_id': chunk.procedure_id or '',
            'step_number': chunk.step_number or 0,
            'linked_figure_ids': chunk.linked_figure_ids or [],
        })

    # Sort procedure chunks by step order, keep non-procedure chunks at the end
    context_chunks.sort(key=lambda c: (
        0 if c.get('chunk_type') == 'procedure_step' else 1,
        c.get('procedure_id', ''),
        c.get('step_number', 0),
    ))
    return context_chunks


@api_view(['POST'])
def chat_query(request):
    """Send a chat query with RAG."""
    message = request.data.get('message', '').strip()
    kb_id = request.data.get('kb_id', '')
    images = request.data.get('images', [])

    if not message:
        return Response({'detail': 'Message cannot be empty'}, status=status.HTTP_400_BAD_REQUEST)

    # USE_LLM=0: return mock response using RAG context for relevant images
    if not django_settings.USE_LLM:
        context_chunks = _get_context_chunks(kb_id, message) if kb_id else []
        mock = get_mock_response(message, context_chunks=context_chunks, kb_id=kb_id)
        return Response(mock)

    # Check KB exists if provided
    if kb_id and not KnowledgeBase.objects.filter(kb_id=kb_id).exists():
        return Response({'detail': 'Knowledge base not found'}, status=status.HTTP_404_NOT_FOUND)

    # Handle image: get description for search, keep base64 for LLM
    image_description = ''
    image_base64 = ''
    image_media_type = 'image/png'
    if images:
        import boto3
        client = boto3.client('bedrock-runtime', region_name=django_settings.AWS_REGION)
        for img_data in images[:1]:
            if 'base64,' in img_data:
                # Extract media type from data URI if present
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

    # Use image description to augment vector search for better retrieval
    search_query = message
    if image_description:
        search_query = f"{message} {image_description}"

    # Retrieve more chunks for image queries to cover multiple similar sections
    retrieve_k = 12 if image_description else 8
    context_chunks = _get_context_chunks(kb_id, search_query, top_k=retrieve_k) if kb_id else []

    # Expand procedure bundles — if we found a step, fetch its siblings
    if context_chunks and kb_id:
        context_chunks = _expand_to_bundle(context_chunks, kb_id)

    # Build prompt with the actual image included (multimodal)
    messages = build_rag_prompt(
        message, context_chunks, image_description,
        image_base64=image_base64, image_media_type=image_media_type,
    )

    import boto3
    client = boto3.client('bedrock-runtime', region_name=django_settings.AWS_REGION)
    try:
        result = invoke_bedrock(client, django_settings.BEDROCK_MODEL_ID, messages, context_chunks=context_chunks)
        return Response(result)
    except Exception as e:
        logger.error('Bedrock invocation failed: %s', e)
        return Response({'detail': 'LLM invocation failed'}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)


@api_view(['POST'])
def chat_query_multimodal(request):
    """Send a multimodal chat query (text + images)."""
    return chat_query(request)
