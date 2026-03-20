"""Knowledge base endpoints."""

import os
import uuid
import shutil
import logging
import threading

from django.conf import settings as django_settings
from rest_framework.decorators import api_view, parser_classes
from rest_framework.parsers import MultiPartParser
from rest_framework.response import Response
from rest_framework import status

from api.models import KnowledgeBase, TextChunk, ExtractedImage
from services.doc_processor import process_document, get_uploads_dir, get_images_dir
from services.chunker import chunk_pages
from services.embedder import get_embedder
from services.vector_store import VectorStore

logger = logging.getLogger(__name__)

MAX_FILE_SIZE = 50 * 1024 * 1024  # 50MB
ALLOWED_EXTENSIONS = {'pdf', 'docx'}


def _get_file_ext(filename: str) -> str:
    if '.' not in filename:
        return ''
    return filename.rsplit('.', 1)[1].lower()


def _process_document_task(file_path, kb_id, file_type, filename):
    """Background task to process an uploaded document."""
    try:
        kb = KnowledgeBase.objects.get(kb_id=kb_id)
        kb.progress_pct = 10.0
        kb.save()

        pages, images = process_document(file_path, kb_id, file_type)

        kb.progress_pct = 40.0
        kb.total_pages = len(pages)
        kb.save()

        for img in images:
            ExtractedImage.objects.create(
                image_id=img.image_id,
                kb_id=kb_id,
                filename=img.filename,
                page_number=img.page_number,
                bbox_x0=img.bbox[0],
                bbox_y0=img.bbox[1],
                bbox_x1=img.bbox[2],
                bbox_y1=img.bbox[3],
                width=img.width,
                height=img.height,
                caption=getattr(img, 'caption', ''),
                figure_type=getattr(img, 'figure_type', 'embedded'),
            )

        kb.total_images = len(images)
        kb.progress_pct = 60.0
        kb.save()

        chunks = chunk_pages(pages, images, kb_id)

        kb.progress_pct = 80.0
        kb.save()

        for chunk in chunks:
            TextChunk.objects.create(
                chunk_id=chunk.chunk_id,
                kb_id=kb_id,
                content=chunk.content,
                page_number=chunk.page_number,
                section_heading=chunk.section_heading,
                paragraph_index=chunk.paragraph_index,
                char_offset_start=chunk.char_offset_start,
                char_offset_end=chunk.char_offset_end,
                image_ids=chunk.image_ids,
                chunk_type=getattr(chunk, 'chunk_type', 'text'),
                procedure_id=getattr(chunk, 'procedure_id', ''),
                step_number=getattr(chunk, 'step_number', 0),
                linked_figure_ids=getattr(chunk, 'linked_figure_ids', []),
            )

        kb.total_chunks = len(chunks)
        kb.progress_pct = 90.0
        kb.save()

        embedder = get_embedder(django_settings.USE_LLM, django_settings.AWS_REGION)
        chunk_texts = [c.content for c in chunks]
        chunk_id_list = [c.chunk_id for c in chunks]
        embeddings = embedder.embed_batch(chunk_texts)

        vector_store = VectorStore(kb_id, dimension=embeddings.shape[1])
        vector_store.build_index(embeddings, chunk_id_list)
        vector_store.save()

        kb.progress_pct = 100.0
        kb.status = 'ready'
        kb.save()

        logger.info('KB %s processed: %d pages, %d chunks, %d images',
                     kb_id, len(pages), len(chunks), len(images))

    except Exception as e:
        logger.error('Failed to process KB %s: %s', kb_id, e)
        try:
            kb = KnowledgeBase.objects.get(kb_id=kb_id)
            kb.status = 'error'
            kb.progress_pct = 0.0
            kb.save()
        except KnowledgeBase.DoesNotExist:
            pass


@api_view(['POST'])
@parser_classes([MultiPartParser])
def upload_kb(request):
    """Upload a knowledge base document (PDF/DOCX)."""
    file = request.FILES.get('file')
    if not file:
        return Response({'detail': 'No file provided'}, status=status.HTTP_400_BAD_REQUEST)

    ext = _get_file_ext(file.name)
    if ext not in ALLOWED_EXTENSIONS:
        return Response(
            {'detail': f"Unsupported file type. Allowed: {', '.join(ALLOWED_EXTENSIONS)}"},
            status=status.HTTP_400_BAD_REQUEST,
        )

    content = file.read()

    if len(content) == 0:
        return Response({'detail': 'Empty file'}, status=status.HTTP_400_BAD_REQUEST)

    if len(content) > MAX_FILE_SIZE:
        return Response({'detail': 'File too large (max 50MB)'}, status=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE)

    if ext == 'pdf' and not content[:5] == b'%PDF-':
        return Response({'detail': 'Invalid PDF file'}, status=status.HTTP_400_BAD_REQUEST)
    if ext == 'docx' and not content[:2] == b'PK':
        return Response({'detail': 'Invalid DOCX file'}, status=status.HTTP_400_BAD_REQUEST)

    # Only one KB allowed at a time — delete all existing KBs before creating new one
    for old_kb in KnowledgeBase.objects.all():
        old_id = old_kb.kb_id
        TextChunk.objects.filter(kb_id=old_id).delete()
        ExtractedImage.objects.filter(kb_id=old_id).delete()
        old_dir = get_uploads_dir(old_id)
        if os.path.exists(old_dir):
            shutil.rmtree(old_dir)
        old_kb.delete()
        logger.info('Replaced existing KB %s', old_id)

    kb_id = uuid.uuid4().hex[:16]
    uploads_dir = get_uploads_dir(kb_id)
    file_path = os.path.join(uploads_dir, file.name)
    with open(file_path, 'wb') as f:
        f.write(content)

    KnowledgeBase.objects.create(
        kb_id=kb_id,
        filename=file.name,
        file_type=ext,
        status='processing',
    )

    thread = threading.Thread(
        target=_process_document_task,
        args=(file_path, kb_id, ext, file.name),
    )
    thread.start()

    return Response({'kb_id': kb_id, 'status': 'processing'})


@api_view(['GET'])
def get_kb_status(request, kb_id):
    """Get knowledge base processing status."""
    try:
        kb = KnowledgeBase.objects.get(kb_id=kb_id)
    except KnowledgeBase.DoesNotExist:
        return Response({'detail': 'Knowledge base not found'}, status=status.HTTP_404_NOT_FOUND)

    result = {
        'status': kb.status,
        'progress_pct': kb.progress_pct,
    }
    if kb.status == 'ready':
        result['stats'] = {
            'pages': kb.total_pages,
            'chunks': kb.total_chunks,
            'images': kb.total_images,
        }
    return Response(result)


@api_view(['GET'])
def get_kb_images(request, kb_id):
    """Get extracted images for a knowledge base."""
    if not KnowledgeBase.objects.filter(kb_id=kb_id).exists():
        return Response({'detail': 'Knowledge base not found'}, status=status.HTTP_404_NOT_FOUND)

    images = ExtractedImage.objects.filter(kb_id=kb_id)
    return Response({
        'kb_id': kb_id,
        'images': [
            {
                'image_id': img.image_id,
                'filename': img.filename,
                'page_number': img.page_number,
                'bbox': {
                    'x0': img.bbox_x0, 'y0': img.bbox_y0,
                    'x1': img.bbox_x1, 'y1': img.bbox_y1,
                },
                'width': img.width,
                'height': img.height,
                'url': f'/api/v1/kb/{kb_id}/images/{img.image_id}',
            }
            for img in images
        ],
    })


@api_view(['GET'])
def get_kb_image_file(request, kb_id, image_id):
    """Serve an extracted image file."""
    try:
        img = ExtractedImage.objects.get(kb_id=kb_id, image_id=image_id)
    except ExtractedImage.DoesNotExist:
        return Response({'detail': 'Image not found'}, status=status.HTTP_404_NOT_FOUND)

    image_path = os.path.join(get_images_dir(kb_id), img.filename)
    if not os.path.exists(image_path):
        return Response({'detail': 'Image file not found on disk'}, status=status.HTTP_404_NOT_FOUND)

    from django.http import FileResponse
    return FileResponse(open(image_path, 'rb'))


@api_view(['POST'])
def search_kb(request, kb_id):
    """Search a knowledge base using vector similarity."""
    if not KnowledgeBase.objects.filter(kb_id=kb_id).exists():
        return Response({'detail': 'Knowledge base not found'}, status=status.HTTP_404_NOT_FOUND)

    query = request.data.get('query', '').strip()
    if not query:
        return Response({'detail': 'Query cannot be empty'}, status=status.HTTP_400_BAD_REQUEST)

    top_k = request.data.get('top_k', 5)

    embedder = get_embedder(django_settings.USE_LLM, django_settings.AWS_REGION)

    if not django_settings.USE_LLM:
        chunks = TextChunk.objects.filter(kb_id=kb_id)
        embedder.fit([c.content for c in chunks])

    vector_store = VectorStore(kb_id, dimension=getattr(embedder, 'dimension', 1024))
    if not vector_store.load():
        return Response({'detail': 'Vector index not found'}, status=status.HTTP_404_NOT_FOUND)

    query_embedding = embedder.embed(query)
    results = vector_store.search(query_embedding, top_k=top_k)

    response_results = []
    for chunk_id, score in results:
        try:
            chunk = TextChunk.objects.get(chunk_id=chunk_id)
            response_results.append({
                'chunk_id': chunk.chunk_id,
                'content': chunk.content,
                'page_number': chunk.page_number,
                'section_heading': chunk.section_heading,
                'score': round(score, 4),
                'image_ids': chunk.image_ids or [],
            })
        except TextChunk.DoesNotExist:
            pass

    return Response({'kb_id': kb_id, 'query': query, 'results': response_results})


@api_view(['DELETE'])
def delete_kb(request, kb_id):
    """Delete a knowledge base and all associated data."""
    if not KnowledgeBase.objects.filter(kb_id=kb_id).exists():
        return Response({'detail': 'Knowledge base not found'}, status=status.HTTP_404_NOT_FOUND)

    TextChunk.objects.filter(kb_id=kb_id).delete()
    ExtractedImage.objects.filter(kb_id=kb_id).delete()
    KnowledgeBase.objects.filter(kb_id=kb_id).delete()

    uploads_dir = get_uploads_dir(kb_id)
    if os.path.exists(uploads_dir):
        shutil.rmtree(uploads_dir)

    return Response({'status': 'deleted', 'kb_id': kb_id})
