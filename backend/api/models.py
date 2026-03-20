"""Django ORM models for ServiceBot AI."""

from django.db import models


class KnowledgeBase(models.Model):
    """Knowledge base metadata."""
    kb_id = models.CharField(max_length=64, primary_key=True)
    filename = models.CharField(max_length=255)
    file_type = models.CharField(max_length=10)
    status = models.CharField(max_length=20, default='processing')
    progress_pct = models.FloatField(default=0.0)
    total_pages = models.IntegerField(default=0)
    total_chunks = models.IntegerField(default=0)
    total_images = models.IntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'knowledge_bases'


class TextChunk(models.Model):
    """Text chunk from a processed document."""
    chunk_id = models.CharField(max_length=128, primary_key=True)
    kb_id = models.CharField(max_length=64, db_index=True)
    content = models.TextField()
    page_number = models.IntegerField()
    section_heading = models.CharField(max_length=512, default='')
    paragraph_index = models.IntegerField(default=0)
    char_offset_start = models.IntegerField(default=0)
    char_offset_end = models.IntegerField(default=0)
    image_ids = models.JSONField(default=list)
    chunk_type = models.CharField(max_length=32, default='text')
    procedure_id = models.CharField(max_length=128, default='', db_index=True)
    step_number = models.IntegerField(default=0)
    linked_figure_ids = models.JSONField(default=list)

    class Meta:
        db_table = 'text_chunks'


class ExtractedImage(models.Model):
    """Image extracted from a document."""
    image_id = models.CharField(max_length=128, primary_key=True)
    kb_id = models.CharField(max_length=64, db_index=True)
    filename = models.CharField(max_length=255)
    page_number = models.IntegerField()
    bbox_x0 = models.FloatField(default=0.0)
    bbox_y0 = models.FloatField(default=0.0)
    bbox_x1 = models.FloatField(default=0.0)
    bbox_y1 = models.FloatField(default=0.0)
    width = models.IntegerField(default=0)
    height = models.IntegerField(default=0)
    caption = models.TextField(default='', blank=True)
    figure_type = models.CharField(max_length=32, default='embedded')

    class Meta:
        db_table = 'extracted_images'
