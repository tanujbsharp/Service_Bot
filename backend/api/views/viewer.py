"""Document viewer endpoints."""

import logging

from rest_framework.decorators import api_view
from rest_framework.response import Response
from rest_framework import status

from api.models import KnowledgeBase, TextChunk, ExtractedImage

logger = logging.getLogger(__name__)


@api_view(['GET'])
def get_viewer_data(request, kb_id):
    """Get document metadata and page info for viewer."""
    try:
        kb = KnowledgeBase.objects.get(kb_id=kb_id)
    except KnowledgeBase.DoesNotExist:
        return Response({'detail': 'Knowledge base not found'}, status=status.HTTP_404_NOT_FOUND)

    chunks = TextChunk.objects.filter(kb_id=kb_id).order_by('page_number', 'paragraph_index')
    images = ExtractedImage.objects.filter(kb_id=kb_id).order_by('page_number')

    pages = {}
    for chunk in chunks:
        page = chunk.page_number
        if page not in pages:
            pages[page] = []
        pages[page].append({
            'chunk_id': chunk.chunk_id,
            'content': chunk.content,
            'section_heading': chunk.section_heading,
            'paragraph_index': chunk.paragraph_index,
        })

    # Separate page renders from individual extracted images
    page_renders = {}
    page_images = {}
    for img in images:
        page = img.page_number
        url = f'/api/v1/kb/{kb_id}/images/{img.image_id}'

        # Page renders have IDs starting with "pagerender_"
        if img.image_id.startswith('pagerender_'):
            page_renders[page] = url
        else:
            if page not in page_images:
                page_images[page] = []
            page_images[page].append({
                'image_id': img.image_id,
                'filename': img.filename,
                'url': url,
            })

    total_pages = max(pages.keys()) if pages else 0

    return Response({
        'kb_id': kb_id,
        'filename': kb.filename,
        'file_type': kb.file_type,
        'total_pages': total_pages,
        'pages': {
            str(p): {
                'chunks': pages.get(p, []),
                'images': page_images.get(p, []),
                'page_render': page_renders.get(p, None),
            }
            for p in range(1, total_pages + 1)
        },
    })


@api_view(['GET'])
def get_page_content(request, kb_id, page_number):
    """Get content for a specific page."""
    if not KnowledgeBase.objects.filter(kb_id=kb_id).exists():
        return Response({'detail': 'Knowledge base not found'}, status=status.HTTP_404_NOT_FOUND)

    chunks = TextChunk.objects.filter(
        kb_id=kb_id, page_number=page_number
    ).order_by('paragraph_index')

    images = ExtractedImage.objects.filter(
        kb_id=kb_id, page_number=page_number
    ).order_by('image_id')

    page_render = None
    individual_images = []
    for img in images:
        url = f'/api/v1/kb/{kb_id}/images/{img.image_id}'
        if img.image_id.startswith('pagerender_'):
            page_render = url
        else:
            individual_images.append({
                'image_id': img.image_id,
                'filename': img.filename,
                'url': url,
            })

    return Response({
        'page_number': page_number,
        'chunks': [
            {
                'chunk_id': c.chunk_id,
                'content': c.content,
                'section_heading': c.section_heading,
                'paragraph_index': c.paragraph_index,
            }
            for c in chunks
        ],
        'images': individual_images,
        'page_render': page_render,
    })
