"""Document processing service — extracts text and images from PDF/DOCX."""

import os
import uuid
import logging
from typing import Optional

import fitz  # PyMuPDF
from docx import Document as DocxDocument
from PIL import Image
import io

logger = logging.getLogger(__name__)

UPLOADS_DIR = os.path.join(os.path.dirname(os.path.dirname(__file__)), "backend", "uploads")
# Correct path — relative to where main.py runs
UPLOADS_DIR = os.path.join(os.path.dirname(__file__), "..", "uploads")

# Image quality thresholds
MIN_IMAGE_WIDTH = 80     # pixels — skip tiny icons/bullets
MIN_IMAGE_HEIGHT = 80    # pixels
MIN_IMAGE_AREA = 10000   # width * height — skip very small images
MAX_ASPECT_RATIO = 8.0   # skip extremely elongated decorative lines


class BlockInfo:
    """A text block with layout metadata from PDF."""
    def __init__(self, text: str, bbox: tuple, font_size: float, is_heading: bool = False):
        self.text = text
        self.bbox = bbox  # (x0, y0, x1, y1)
        self.font_size = font_size
        self.is_heading = is_heading


class PageText:
    """Extracted text from a single page."""
    def __init__(self, page_number: int, text: str, headings: list[str],
                 blocks: list[BlockInfo] | None = None):
        self.page_number = page_number
        self.text = text
        self.headings = headings
        self.blocks = blocks or []


class ExtractedImageInfo:
    """Metadata for an extracted image."""
    def __init__(self, image_id: str, filename: str, page_number: int,
                 bbox: tuple[float, float, float, float], width: int, height: int,
                 caption: str = '', figure_type: str = 'embedded'):
        self.image_id = image_id
        self.filename = filename
        self.page_number = page_number
        self.bbox = bbox
        self.width = width
        self.height = height
        self.caption = caption
        self.figure_type = figure_type


def get_uploads_dir(kb_id: str) -> str:
    """Get the uploads directory for a given KB."""
    base = os.path.join(os.path.dirname(__file__), "..", "uploads", kb_id)
    os.makedirs(base, exist_ok=True)
    return base


def get_images_dir(kb_id: str) -> str:
    """Get the images directory for a given KB."""
    img_dir = os.path.join(get_uploads_dir(kb_id), "images")
    os.makedirs(img_dir, exist_ok=True)
    return img_dir


def _is_useful_image(width: int, height: int) -> bool:
    """Filter out junk images: tiny icons, decorative lines, QR-like noise."""
    if width < MIN_IMAGE_WIDTH or height < MIN_IMAGE_HEIGHT:
        return False
    if width * height < MIN_IMAGE_AREA:
        return False
    aspect = max(width, height) / max(min(width, height), 1)
    if aspect > MAX_ASPECT_RATIO:
        return False
    return True


def _is_likely_logo(
    img_bbox: tuple[float, float, float, float],
    page_width: float,
    page_height: float,
    width: int,
    height: int,
    page_number: int,
    seen_dimensions: dict[tuple[int, int], int],
) -> bool:
    """Detect company logos and repeated decorative images.

    Logos tend to be: small relative to the page, positioned in headers/footers,
    and repeated on multiple pages with identical dimensions.
    """
    img_area = width * height
    page_area = page_width * page_height
    area_ratio = img_area / max(page_area, 1)

    y_top = img_bbox[1]
    y_bottom = img_bbox[3]
    img_height_pts = y_bottom - y_top

    # Small image in the top or bottom 12% of the page — likely a header/footer logo
    is_header = y_top < page_height * 0.12
    is_footer = y_bottom > page_height * 0.88
    is_small = area_ratio < 0.04 and img_height_pts < 80

    if is_small and (is_header or is_footer):
        return True

    # Same-dimension image appearing on 3+ pages — repeated logo/watermark
    dim_key = (width, height)
    count = seen_dimensions.get(dim_key, 0)
    if count >= 3 and area_ratio < 0.08:
        return True

    return False


def _render_page_as_image(page, page_number: int, kb_id: str, images_dir: str, dpi: int = 150) -> ExtractedImageInfo:
    """Render a full PDF page as a PNG image.

    This produces the actual visual layout of the page as you'd see it in a PDF viewer,
    including all diagrams, tables, labels, and composite images.
    """
    zoom = dpi / 72.0
    mat = fitz.Matrix(zoom, zoom)
    pix = page.get_pixmap(matrix=mat, alpha=False)

    render_id = f"pagerender_{kb_id}_{page_number}"
    render_filename = f"{render_id}.png"
    render_path = os.path.join(images_dir, render_filename)
    pix.save(render_path)

    return ExtractedImageInfo(
        image_id=render_id,
        filename=render_filename,
        page_number=page_number,
        bbox=(0.0, 0.0, float(pix.width), float(pix.height)),
        width=pix.width,
        figure_type='page_render',
        height=pix.height,
    )


def extract_pdf(file_path: str, kb_id: str) -> tuple[list[PageText], list[ExtractedImageInfo]]:
    """Extract text and images from a PDF file.

    Args:
        file_path: Path to the PDF file.
        kb_id: Knowledge base ID for organizing extracted files.

    Returns:
        Tuple of (page_texts, extracted_images).
    """
    pages: list[PageText] = []
    images: list[ExtractedImageInfo] = []
    images_dir = get_images_dir(kb_id)

    doc = fitz.open(file_path)

    # Track image dimensions across pages to detect repeated logos/watermarks
    seen_dimensions: dict[tuple[int, int], int] = {}

    # First pass: count how often each image dimension appears across all pages
    for page_num in range(len(doc)):
        page = doc[page_num]
        for img in page.get_images(full=True):
            try:
                base_image = doc.extract_image(img[0])
                if base_image:
                    pil_img = Image.open(io.BytesIO(base_image["image"]))
                    dim_key = pil_img.size
                    seen_dimensions[dim_key] = seen_dimensions.get(dim_key, 0) + 1
            except Exception:
                pass

    for page_num in range(len(doc)):
        page = doc[page_num]
        page_number = page_num + 1

        # --- Layout-aware text extraction using get_text("dict") ---
        page_dict = page.get_text("dict")
        blocks: list[BlockInfo] = []
        text_parts: list[str] = []
        span_font_sizes: list[float] = []

        for block in page_dict.get("blocks", []):
            if block["type"] != 0:  # skip image blocks in dict output
                continue
            block_line_parts: list[str] = []
            max_font_size = 0.0
            for line in block.get("lines", []):
                line_text = ""
                for span in line.get("spans", []):
                    line_text += span["text"]
                    span_font_sizes.append(span["size"])
                    max_font_size = max(max_font_size, span["size"])
                block_line_parts.append(line_text)

            block_text = "\n".join(block_line_parts).strip()
            if block_text:
                blocks.append(BlockInfo(
                    text=block_text,
                    bbox=tuple(block["bbox"]),
                    font_size=max_font_size,
                ))
                text_parts.append(block_text)

        # Classify headings by font size (larger than median = heading)
        if span_font_sizes:
            sorted_sizes = sorted(span_font_sizes)
            median_size = sorted_sizes[len(sorted_sizes) // 2]
            for b in blocks:
                if b.font_size > median_size + 1.5 and len(b.text) < 120:
                    b.is_heading = True

        text = "\n".join(text_parts)
        headings = [b.text for b in blocks if b.is_heading]

        pages.append(PageText(
            page_number=page_number, text=text, headings=headings, blocks=blocks,
        ))

        # Render full page as an image (the actual visual layout)
        try:
            page_render = _render_page_as_image(page, page_number, kb_id, images_dir)
            images.append(page_render)
        except Exception as e:
            logger.warning("Failed to render page %d as image: %s", page_number, e)

        # Extract individual embedded images for RAG chunk-image association
        page_embedded_images: list[ExtractedImageInfo] = []
        image_list = page.get_images(full=True)
        for img_index, img in enumerate(image_list):
            xref = img[0]
            try:
                base_image = doc.extract_image(xref)
                if base_image is None:
                    continue

                image_bytes = base_image["image"]
                image_ext = base_image.get("ext", "png")

                pil_img = Image.open(io.BytesIO(image_bytes))
                width, height = pil_img.size

                if not _is_useful_image(width, height):
                    logger.debug(
                        "Skipping small/decorative image on page %d: %dx%d",
                        page_number, width, height,
                    )
                    continue

                # Get bbox early so we can check for logos
                img_rects = page.get_image_rects(xref)
                if img_rects:
                    rect = img_rects[0]
                    bbox = (rect.x0, rect.y0, rect.x1, rect.y1)
                else:
                    bbox = (0.0, 0.0, float(width), float(height))

                page_rect = page.rect
                if _is_likely_logo(bbox, page_rect.width, page_rect.height,
                                   width, height, page_number, seen_dimensions):
                    logger.debug(
                        "Skipping likely logo/watermark on page %d: %dx%d at y=%.0f",
                        page_number, width, height, bbox[1],
                    )
                    continue

                image_id = f"img_{kb_id}_{page_number}_{img_index}_{uuid.uuid4().hex[:8]}"
                image_filename = f"{image_id}.{image_ext}"
                image_path = os.path.join(images_dir, image_filename)

                with open(image_path, "wb") as f:
                    f.write(image_bytes)

                img_info = ExtractedImageInfo(
                    image_id=image_id,
                    filename=image_filename,
                    page_number=page_number,
                    bbox=bbox,
                    width=width,
                    height=height,
                )
                page_embedded_images.append(img_info)
                images.append(img_info)
            except Exception as e:
                logger.warning("Failed to extract image %d from page %d: %s", img_index, page_number, e)

        # --- Caption detection: find text blocks near each embedded image ---
        import re as _re
        for img_info in page_embedded_images:
            img_bottom = img_info.bbox[3]
            img_top = img_info.bbox[1]
            img_cx = (img_info.bbox[0] + img_info.bbox[2]) / 2.0
            best_caption = ""
            best_dist = 80.0  # max ~1 inch in PDF points

            for b in blocks:
                b_top = b.bbox[1]
                b_cx = (b.bbox[0] + b.bbox[2]) / 2.0
                if abs(b_cx - img_cx) > 200:  # too far horizontally
                    continue
                # Below image
                dist_below = b_top - img_bottom
                # Above image
                dist_above = img_top - b.bbox[3]
                dist = min(
                    dist_below if dist_below >= 0 else 999.0,
                    dist_above if dist_above >= 0 else 999.0,
                )
                if dist < best_dist and len(b.text) < 200 and not b.is_heading:
                    if _re.match(r'^(figure|fig\.?|image|diagram|table|\d)', b.text, _re.IGNORECASE) or dist < 25:
                        best_caption = b.text
                        best_dist = dist
            if best_caption:
                img_info.caption = best_caption

    doc.close()
    logger.info("Extracted %d pages, %d images (incl. page renders) from PDF", len(pages), len(images))
    return pages, images


def extract_docx(file_path: str, kb_id: str) -> tuple[list[PageText], list[ExtractedImageInfo]]:
    """Extract text and images from a DOCX file.

    Args:
        file_path: Path to the DOCX file.
        kb_id: Knowledge base ID for organizing extracted files.

    Returns:
        Tuple of (page_texts, extracted_images).
    """
    doc = DocxDocument(file_path)
    images_dir = get_images_dir(kb_id)
    images: list[ExtractedImageInfo] = []

    # Extract text — DOCX doesn't have pages, approximate by paragraph count
    all_text = []
    headings = []
    current_page = 1
    chars_per_page = 3000  # Approximate chars per page
    current_chars = 0

    page_texts: list[PageText] = []
    current_page_text = []
    current_page_headings: list[str] = []

    for para in doc.paragraphs:
        text = para.text.strip()
        if not text:
            continue

        # Check if this is a heading
        if para.style and para.style.name and "Heading" in para.style.name:
            headings.append(text)
            current_page_headings.append(text)

        current_page_text.append(text)
        current_chars += len(text)

        # Approximate page break
        if current_chars >= chars_per_page:
            page_texts.append(PageText(
                page_number=current_page,
                text="\n".join(current_page_text),
                headings=current_page_headings.copy(),
            ))
            current_page += 1
            current_chars = 0
            current_page_text = []
            current_page_headings = []

    # Add remaining text
    if current_page_text:
        page_texts.append(PageText(
            page_number=current_page,
            text="\n".join(current_page_text),
            headings=current_page_headings.copy(),
        ))

    # Extract images from DOCX
    from docx.opc.constants import RELATIONSHIP_TYPE as RT
    img_index = 0
    for rel in doc.part.rels.values():
        if "image" in rel.reltype:
            try:
                image_data = rel.target_part.blob
                ext = rel.target_ref.split(".")[-1] if "." in rel.target_ref else "png"

                pil_img = Image.open(io.BytesIO(image_data))
                width, height = pil_img.size

                if not _is_useful_image(width, height):
                    logger.debug("Skipping small/decorative DOCX image: %dx%d", width, height)
                    continue

                image_id = f"img_{kb_id}_docx_{img_index}_{uuid.uuid4().hex[:8]}"
                image_filename = f"{image_id}.{ext}"
                image_path = os.path.join(images_dir, image_filename)

                with open(image_path, "wb") as f:
                    f.write(image_data)

                # Approximate page — distribute images evenly across pages
                approx_page = min(img_index + 1, len(page_texts)) if page_texts else 1

                images.append(ExtractedImageInfo(
                    image_id=image_id,
                    filename=image_filename,
                    page_number=approx_page,
                    bbox=(0.0, 0.0, float(width), float(height)),
                    width=width,
                    height=height,
                ))
                img_index += 1
            except Exception as e:
                logger.warning("Failed to extract DOCX image %d: %s", img_index, e)

    return page_texts, images


def process_document(file_path: str, kb_id: str, file_type: str) -> tuple[list[PageText], list[ExtractedImageInfo]]:
    """Process a document and extract text and images.

    Args:
        file_path: Path to the uploaded file.
        kb_id: Knowledge base ID.
        file_type: File extension (pdf or docx).

    Returns:
        Tuple of (page_texts, extracted_images).
    """
    if file_type == "pdf":
        return extract_pdf(file_path, kb_id)
    elif file_type == "docx":
        return extract_docx(file_path, kb_id)
    else:
        raise ValueError(f"Unsupported file type: {file_type}")
