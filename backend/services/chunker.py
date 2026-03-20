"""Text chunking service with positional metadata and procedure-aware chunking."""

import re
import uuid
import logging

from services.doc_processor import PageText, ExtractedImageInfo

logger = logging.getLogger(__name__)

# Tuned for ~30+ chunks on a typical 10-page service manual
CHUNK_SIZE_CHARS = 1200   # ~300 tokens — smaller chunks for better retrieval granularity
OVERLAP_CHARS = 200       # ~50 tokens overlap

# Pattern to detect numbered procedure steps
STEP_RE = re.compile(
    r'^(?:step\s+)?(\d{1,2})[.)]\s+(.+)',
    re.IGNORECASE,
)


class ChunkInfo:
    """A text chunk with positional metadata."""
    def __init__(
        self,
        chunk_id: str,
        kb_id: str,
        content: str,
        page_number: int,
        section_heading: str,
        paragraph_index: int,
        char_offset_start: int,
        char_offset_end: int,
        image_ids: list[str],
        chunk_type: str = 'text',
        procedure_id: str = '',
        step_number: int = 0,
        linked_figure_ids: list[str] | None = None,
    ):
        self.chunk_id = chunk_id
        self.kb_id = kb_id
        self.content = content
        self.page_number = page_number
        self.section_heading = section_heading
        self.paragraph_index = paragraph_index
        self.char_offset_start = char_offset_start
        self.char_offset_end = char_offset_end
        self.image_ids = image_ids
        self.chunk_type = chunk_type
        self.procedure_id = procedure_id
        self.step_number = step_number
        self.linked_figure_ids = linked_figure_ids or []


def find_nearest_heading(headings: list[str], text: str, offset: int) -> str:
    """Find the nearest heading before the given offset in the text."""
    best_heading = ""
    for heading in headings:
        idx = text.find(heading)
        if idx != -1 and idx <= offset:
            best_heading = heading
    return best_heading


def _estimate_chunk_y_range(
    char_start: int,
    char_end: int,
    page_char_start: int,
    page_char_end: int,
    page_height: float = 842.0,
) -> tuple[float, float]:
    """Estimate the Y position of a chunk on its page based on character offsets."""
    page_chars = max(page_char_end - page_char_start, 1)
    start_ratio = max(0.0, min(1.0, (char_start - page_char_start) / page_chars))
    end_ratio = max(0.0, min(1.0, (char_end - page_char_start) / page_chars))
    return start_ratio * page_height, end_ratio * page_height


def find_nearby_images(
    page_number: int,
    chunk_y_start: float,
    chunk_y_end: float,
    images: list[ExtractedImageInfo],
) -> list[str]:
    """Find images spatially near the chunk on the same page."""
    PROXIMITY = 150.0  # ~2 inches tolerance
    nearby = []
    for img in images:
        if img.page_number != page_number:
            continue
        # Skip page renders — only match real embedded images
        if img.image_id.startswith('pagerender_'):
            continue
        img_y0 = img.bbox[1]
        img_y1 = img.bbox[3]
        if img_y0 <= chunk_y_end + PROXIMITY and img_y1 >= chunk_y_start - PROXIMITY:
            nearby.append(img.image_id)
    return nearby


def _find_procedures(text: str) -> list[tuple[str, list[tuple[int, str, int]]]]:
    """Detect numbered step sequences in text.

    Returns list of (heading, [(step_num, full_step_text, line_index), ...]).
    Only returns sequences with 2+ consecutive steps.
    """
    lines = text.split('\n')
    procedures: list[tuple[str, list[tuple[int, str, int]]]] = []
    current_steps: list[tuple[int, str, int]] = []
    current_heading = ""
    prev_step_num = 0

    for i, line in enumerate(lines):
        stripped = line.strip()
        match = STEP_RE.match(stripped)

        if match:
            step_num = int(match.group(1))

            # New procedure starts at step 1 (or if gap from previous)
            if step_num == 1 or (step_num != prev_step_num + 1 and current_steps):
                if len(current_steps) >= 2:
                    procedures.append((current_heading, current_steps))
                current_steps = []
                # Look back for heading
                if step_num == 1:
                    current_heading = ""
                    for j in range(i - 1, max(i - 6, -1), -1):
                        h = lines[j].strip()
                        if h and not STEP_RE.match(h) and len(h) < 120:
                            current_heading = h
                            break

            # Accumulate multi-line step text (continuation lines until next step/blank)
            full_step_text = stripped
            for k in range(i + 1, min(i + 8, len(lines))):
                next_line = lines[k].strip()
                if not next_line or STEP_RE.match(next_line):
                    break
                # Continuation line — not a step, not blank, not a heading-like line
                if len(next_line) < 120:
                    full_step_text += " " + next_line

            current_steps.append((step_num, full_step_text, i))
            prev_step_num = step_num

        elif stripped and not current_steps:
            # Track potential heading before steps begin
            if len(stripped) < 120:
                current_heading = stripped

    # Don't forget last procedure
    if len(current_steps) >= 2:
        procedures.append((current_heading, current_steps))

    return procedures


def _make_proc_id(kb_id: str, page_number: int, heading: str) -> str:
    """Create a procedure ID from heading text."""
    slug = re.sub(r'[^a-z0-9]+', '_', heading.lower())[:50].strip('_') if heading else 'unnamed'
    return f"proc_{kb_id}_p{page_number}_{slug}"


def _find_images_for_step(
    page_number: int,
    line_index: int,
    total_lines: int,
    images: list[ExtractedImageInfo],
    page_blocks: list = None,
) -> tuple[list[str], list[str]]:
    """Find images spatially near a specific procedure step.

    Uses the step's estimated Y position on the page to find nearby images,
    rather than associating all page images with every step.
    Also checks the adjacent page (page_number + 1) since diagrams are
    often on the facing page in service manuals.
    Returns (image_ids, linked_figure_ids).
    """
    PAGE_HEIGHT = 842.0  # PDF points (A4)
    PROXIMITY = 200.0    # ~2.8 inches — generous for procedure diagrams

    # Estimate the step's Y position from its line index
    line_ratio = line_index / max(total_lines, 1)
    step_y = line_ratio * PAGE_HEIGHT

    image_ids = []
    for img in images:
        if img.image_id.startswith('pagerender_'):
            continue
        # Same page: spatial proximity check
        if img.page_number == page_number:
            img_y_center = (img.bbox[1] + img.bbox[3]) / 2.0
            if abs(img_y_center - step_y) <= PROXIMITY:
                image_ids.append(img.image_id)
        # Adjacent page: include images that are near the top (continuation)
        # or near the bottom (preceding), as manuals often place diagrams
        # on the facing page
        elif img.page_number == page_number + 1:
            img_y_top = img.bbox[1]
            if img_y_top < PAGE_HEIGHT * 0.5:  # top half of next page
                image_ids.append(img.image_id)

    # Captioned images additionally tracked as linked figures
    linked = [img_id for img_id in image_ids
              if any(getattr(img, 'caption', '') and img.image_id == img_id
                     for img in images)]

    return image_ids, linked


def chunk_pages(
    pages: list[PageText],
    images: list[ExtractedImageInfo],
    kb_id: str,
) -> list[ChunkInfo]:
    """Chunk extracted page texts with procedure-aware + sliding window chunking.

    Phase 1: Detect numbered step sequences and create one chunk per step.
    Phase 2: Sliding window for remaining non-procedure text.
    """
    chunks: list[ChunkInfo] = []
    paragraph_index = 0
    procedure_pages: set[int] = set()  # pages that have procedures

    # ========= Phase 1: Procedure-aware chunking =========
    for page in pages:
        procedures = _find_procedures(page.text)
        if not procedures:
            continue

        procedure_pages.add(page.page_number)
        total_lines = max(len(page.text.split('\n')), 1)

        for heading, steps in procedures:
            proc_id = _make_proc_id(kb_id, page.page_number, heading)

            for step_num, step_text, line_idx in steps:
                image_ids, linked_figs = _find_images_for_step(
                    page.page_number, line_idx, total_lines, images,
                    page_blocks=page.blocks,
                )

                chunk_id = f"chunk_{kb_id}_{paragraph_index}_{uuid.uuid4().hex[:8]}"
                chunks.append(ChunkInfo(
                    chunk_id=chunk_id,
                    kb_id=kb_id,
                    content=step_text,
                    page_number=page.page_number,
                    section_heading=heading,
                    paragraph_index=paragraph_index,
                    char_offset_start=0,
                    char_offset_end=len(step_text),
                    image_ids=image_ids,
                    chunk_type='procedure_step',
                    procedure_id=proc_id,
                    step_number=step_num,
                    linked_figure_ids=linked_figs,
                ))
                paragraph_index += 1

        # Create a context chunk for non-step text on procedure pages
        # (prerequisites, post-requisites, introductory text)
        step_texts = set()
        for _, steps_list in procedures:
            for _, step_text, _ in steps_list:
                step_texts.add(step_text)

        remaining_lines = []
        for line in page.text.split('\n'):
            stripped = line.strip()
            if stripped and stripped not in step_texts and not STEP_RE.match(stripped):
                remaining_lines.append(stripped)

        remaining = '\n'.join(remaining_lines).strip()
        if remaining and len(remaining) > 50:
            chunk_id = f"chunk_{kb_id}_{paragraph_index}_{uuid.uuid4().hex[:8]}"
            heading_for_remaining = procedures[0][0] if procedures else ''
            chunks.append(ChunkInfo(
                chunk_id=chunk_id,
                kb_id=kb_id,
                content=remaining,
                page_number=page.page_number,
                section_heading=heading_for_remaining,
                paragraph_index=paragraph_index,
                char_offset_start=0,
                char_offset_end=len(remaining),
                image_ids=find_nearby_images(page.page_number, 0, 842.0, images),
                chunk_type='text',
            ))
            paragraph_index += 1

    # ========= Phase 2: Sliding window for non-procedure pages =========
    non_proc_pages = [p for p in pages if p.page_number not in procedure_pages]

    if non_proc_pages:
        full_text = ""
        page_boundaries: list[tuple[int, int, int, list[str]]] = []

        for page in non_proc_pages:
            start = len(full_text)
            full_text += page.text + "\n"
            end = len(full_text)
            page_boundaries.append((start, end, page.page_number, page.headings))

        pos = 0
        while pos < len(full_text):
            chunk_end = min(pos + CHUNK_SIZE_CHARS, len(full_text))

            # Try to break at a sentence boundary
            if chunk_end < len(full_text):
                search_start = max(chunk_end - 200, pos)
                best_break = chunk_end
                for i in range(chunk_end, search_start, -1):
                    if full_text[i - 1] in (".", "\n", "!", "?"):
                        best_break = i
                        break
                chunk_end = best_break

            chunk_text = full_text[pos:chunk_end].strip()

            if not chunk_text:
                pos = chunk_end
                continue

            # Determine which page this chunk belongs to
            chunk_page = 1
            chunk_headings: list[str] = []
            page_char_start = 0
            page_char_end = 0
            for boundary_start, boundary_end, page_num, headings in page_boundaries:
                if boundary_start <= pos < boundary_end:
                    chunk_page = page_num
                    chunk_headings = headings
                    page_char_start = boundary_start
                    page_char_end = boundary_end
                    break

            section_heading = find_nearest_heading(
                chunk_headings,
                full_text[page_char_start:page_char_end],
                pos - page_char_start,
            ) if chunk_page <= len(page_boundaries) else ""

            y_start, y_end = _estimate_chunk_y_range(
                pos, chunk_end, page_char_start, page_char_end,
            )
            image_ids = find_nearby_images(chunk_page, y_start, y_end, images)

            chunk_id = f"chunk_{kb_id}_{paragraph_index}_{uuid.uuid4().hex[:8]}"
            chunks.append(ChunkInfo(
                chunk_id=chunk_id,
                kb_id=kb_id,
                content=chunk_text,
                page_number=chunk_page,
                section_heading=section_heading,
                paragraph_index=paragraph_index,
                char_offset_start=pos,
                char_offset_end=chunk_end,
                image_ids=image_ids,
            ))
            paragraph_index += 1

            next_pos = chunk_end - OVERLAP_CHARS
            if next_pos <= pos:
                next_pos = chunk_end
            pos = next_pos

    proc_count = sum(1 for c in chunks if c.chunk_type == 'procedure_step')
    logger.info(
        "Created %d chunks (%d procedure steps, %d text) from %d pages",
        len(chunks), proc_count, len(chunks) - proc_count, len(pages),
    )
    return chunks
