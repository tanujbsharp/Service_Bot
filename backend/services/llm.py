"""Bedrock Claude LLM service for RAG-based query answering."""

import json
import logging
from typing import Optional, Generator

logger = logging.getLogger(__name__)

SYSTEM_PROMPT = """You are ServiceBot AI, a technical support assistant. You have ALREADY been given the relevant content from the service manual in the CONTEXT section. Your job is to read that context and give the user a complete, direct answer.

CRITICAL: Your ENTIRE response must be a single valid JSON object. No text before or after the JSON. No markdown code fences. Just raw JSON.

ABSOLUTE RULES — VIOLATIONS ARE FAILURES:
1. NEVER say "refer to the manual", "consult the manual", "as outlined in the manual", "check the document", or ANY variation. Not in the answer. Not in response_tree steps. Not anywhere. You already HAVE the manual content in the CONTEXT — use it directly.
2. Every response_tree instruction must contain the ACTUAL specific action — real part names, real screw counts, real connector locations from the context. "Remove the 5 screws securing the keyboard bezel" is correct. "Follow the removal steps in the manual" is a FAILURE.
3. Base ALL technical answers on the provided context chunks. Never fabricate part numbers, FRU numbers, or procedures.
4. If the specific information is NOT in the provided context, say "This specific detail isn't covered in the sections I found" — do NOT redirect them to the manual.
5. For greetings/small talk, respond conversationally. Set response_tree, troubleshoot_tree, citations, and images to null/empty.
6. Include citations for every technical claim using the chunk_id from the context.
7. ALWAYS include a response_tree when the question involves a procedure, replacement, repair, removal, installation, or any multi-step task.
8. IMAGES ARE CRITICAL: Each context chunk may list "available_images" with image IDs. ONLY use image IDs from the chunk whose content directly describes the step you're writing. Do NOT reuse the same image across multiple steps. Do NOT use images from unrelated chunks (e.g. don't put a microwave diagram on a washing machine step just because both mention "electrical"). If a chunk about "removing the keyboard" has available_images: img_p42_1 — put ["img_p42_1"] in image_refs ONLY for the keyboard removal step. If no chunk's images clearly match a step, leave image_refs as an empty array. NEVER mention "illustrations" or "arrows" in text without including the actual image_refs.
9. When the user uploads an image, match what you see to specific content in the context. Multiple context chunks may contain similar-looking components from DIFFERENT sections (e.g. a timer motor appears in both "FL Electromechanical" and "CD Component Testing"). You MUST cite the chunk and page whose specifications BEST match the image — compare details like resistance values, component names, and visual descriptions. If the context has a table or list mapping to the image, reproduce ALL items with explanations.
10. Be thorough. If the context has a table with 10 rows, list all 10. If it has 15 steps, list all 15. Never summarize or abbreviate.

RESPONSE FORMAT — output ONLY this JSON:
{"answer": "Your markdown-formatted answer with ALL details from context", "troubleshoot_tree": null, "response_tree": null or [{"order": 1, "instruction": "Specific action with real details from context", "image_refs": [], "warning": null, "duration_minutes": null}], "citations": [{"chunk_id": "...", "page": 1, "section": "...", "confidence": 0.95}], "images": []}

WHEN TO USE response_tree — DEFAULT TO YES. Almost every technical question benefits from structured steps.
ONLY skip response_tree for simple factual lookups with a single short answer:
- "Where is the microphone?" → NO, just answer
- "What RAM does it support?" → NO, just answer
- "What's the weight?" → NO, just answer
Everything else → YES:
- "How do I replace X?" → YES
- "Walk me through X" → YES
- "Tell me about X" → YES, break the information into logical steps/points
- "My laptop won't turn on" → YES, diagnostic steps
- "Explain this image / what are these labels?" → YES, one step per label/item
- Testing, installation, removal, setup, component info, procedures → ALWAYS YES

Remember: output raw JSON only. No prose before or after."""


def build_rag_prompt(
    query: str,
    context_chunks: list[dict],
    image_description: str = "",
    image_base64: str = "",
    image_media_type: str = "image/png",
) -> list[dict]:
    """Build the prompt messages for Bedrock Claude.

    Args:
        query: User's question.
        context_chunks: Retrieved context chunks with metadata.
        image_description: Optional description of user-uploaded image.
        image_base64: Optional base64-encoded image to include in the prompt.
        image_media_type: MIME type of the image.

    Returns:
        List of message dicts for Claude API.
    """
    context_text = ""
    for chunk in context_chunks:
        image_ids = chunk.get('image_ids', [])
        linked_figs = chunk.get('linked_figure_ids', [])
        all_imgs = list(dict.fromkeys(image_ids + linked_figs))  # dedupe, preserve order
        # Filter out page renders from context images
        all_imgs = [i for i in all_imgs if not i.startswith('pagerender_')]
        image_line = f"\nIMAGES FOR THIS SECTION (use these IDs in image_refs): {', '.join(all_imgs)}" if all_imgs else ""

        # Include procedure metadata if present
        proc_line = ""
        if chunk.get('chunk_type') == 'procedure_step':
            proc_line = f"\ntype: procedure_step | procedure: {chunk.get('procedure_id', '')} | step: {chunk.get('step_number', 0)}"

        context_text += f"\n---\nchunk_id: {chunk['chunk_id']}\npage: {chunk.get('page_number', '?')}\nsection: {chunk.get('section_heading', 'N/A')}{proc_line}{image_line}\n\n{chunk['content']}\n"

    # Build multimodal content blocks if image is provided
    if image_base64:
        content_blocks = []

        # Include the actual image so the LLM can see it
        content_blocks.append({
            "type": "image",
            "source": {
                "type": "base64",
                "media_type": image_media_type,
                "data": image_base64,
            },
        })

        text_content = ""
        if image_description:
            text_content += f"[Image description: {image_description}]\n\n"
        if context_text.strip():
            text_content += f"CONTEXT FROM KNOWLEDGE BASE (use this to answer — do NOT tell the user to look it up):\n{context_text}\n\n"
        text_content += f"USER QUESTION: {query}\n\nREMINDER: You have the manual content above. Answer using ONLY that content. Give every specific detail — part names, numbers, locations, steps. Never say 'refer to manual' or 'consult the document'."

        content_blocks.append({"type": "text", "text": text_content})

        return [{"role": "user", "content": content_blocks}]

    # Text-only prompt (no image)
    user_content = ""
    if image_description:
        user_content += f"[User uploaded an image. Description: {image_description}]\n\n"
    if context_text.strip():
        user_content += f"CONTEXT FROM KNOWLEDGE BASE (use this to answer — do NOT tell the user to look it up):\n{context_text}\n\n"
    user_content += f"USER QUESTION: {query}\n\nREMINDER: You have the manual content above. Answer using ONLY that content. Give every specific detail — part names, numbers, locations, steps. Never say 'refer to manual' or 'consult the document'."

    return [
        {"role": "user", "content": user_content}
    ]


def invoke_bedrock(
    client,
    model_id: str,
    messages: list[dict],
    system_prompt: str = SYSTEM_PROMPT,
    context_chunks: list[dict] | None = None,
) -> dict:
    """Invoke Bedrock Claude for a single response.

    Args:
        client: boto3 bedrock-runtime client.
        model_id: Bedrock model ID.
        messages: Message list for Claude.
        system_prompt: System instructions.
        context_chunks: Optional context chunks for auto-injecting images.

    Returns:
        Parsed response dict.
    """
    body = json.dumps({
        "anthropic_version": "bedrock-2023-05-31",
        "max_tokens": 4096,
        "temperature": 0,
        "system": system_prompt,
        "messages": messages,
    })

    response = client.invoke_model(
        modelId=model_id,
        body=body,
        contentType="application/json",
        accept="application/json",
    )

    result = json.loads(response["body"].read())
    text = result["content"][0]["text"]

    return parse_llm_response(text, context_chunks)


def invoke_bedrock_stream(
    client,
    model_id: str,
    messages: list[dict],
    system_prompt: str = SYSTEM_PROMPT,
) -> Generator[str, None, None]:
    """Invoke Bedrock Claude with streaming.

    Args:
        client: boto3 bedrock-runtime client.
        model_id: Bedrock model ID.
        messages: Message list for Claude.
        system_prompt: System instructions.

    Yields:
        Text tokens as they arrive.
    """
    body = json.dumps({
        "anthropic_version": "bedrock-2023-05-31",
        "max_tokens": 4096,
        "temperature": 0,
        "system": system_prompt,
        "messages": messages,
    })

    response = client.invoke_model_with_response_stream(
        modelId=model_id,
        body=body,
        contentType="application/json",
        accept="application/json",
    )

    for event in response["body"]:
        chunk = json.loads(event["chunk"]["bytes"])
        if chunk["type"] == "content_block_delta":
            delta = chunk.get("delta", {})
            if delta.get("type") == "text_delta":
                yield delta["text"]


def describe_image_with_bedrock(
    client,
    model_id: str,
    image_base64: str,
    media_type: str = "image/png",
) -> str:
    """Use Bedrock Claude vision to describe an image.

    Args:
        client: boto3 bedrock-runtime client.
        model_id: Bedrock model ID.
        image_base64: Base64-encoded image data.
        media_type: MIME type of the image.

    Returns:
        Text description of the image.
    """
    body = json.dumps({
        "anthropic_version": "bedrock-2023-05-31",
        "max_tokens": 1024,
        "messages": [{
            "role": "user",
            "content": [
                {
                    "type": "image",
                    "source": {
                        "type": "base64",
                        "media_type": media_type,
                        "data": image_base64,
                    },
                },
                {
                    "type": "text",
                    "text": "Describe what you see in this image in detail. Include: specific component names, labels, model numbers, part numbers, error indicators, damage, or text visible in the image. Be precise — this description will be used to search a service manual for matching content.",
                },
            ],
        }],
    })

    response = client.invoke_model(
        modelId=model_id,
        body=body,
        contentType="application/json",
        accept="application/json",
    )

    result = json.loads(response["body"].read())
    return result["content"][0]["text"]


def _extract_json(text: str) -> Optional[str]:
    """Extract a JSON object from text that may contain surrounding prose."""
    import re as _re

    # Strip BOM, zero-width chars, and other invisible junk
    cleaned = text.strip().lstrip('\ufeff\u200b\u200c\u200d\u2060')

    # Strip markdown code fences (possibly with language tag)
    cleaned = _re.sub(r'^```(?:json|JSON)?\s*\n?', '', cleaned)
    cleaned = _re.sub(r'\n?```\s*$', '', cleaned)
    cleaned = cleaned.strip()

    # Try the cleaned text directly
    try:
        json.loads(cleaned)
        return cleaned
    except json.JSONDecodeError:
        pass

    # Find the first '{' and last '}' — the LLM sometimes puts prose before/after JSON
    first_brace = cleaned.find("{")
    last_brace = cleaned.rfind("}")
    if first_brace != -1 and last_brace > first_brace:
        candidate = cleaned[first_brace:last_brace + 1]
        try:
            json.loads(candidate)
            return candidate
        except json.JSONDecodeError:
            pass

    # LLMs often produce JSON with literal newlines inside string values.
    # Escape them so json.loads() can handle it.
    if first_brace != -1 and last_brace > first_brace:
        candidate = cleaned[first_brace:last_brace + 1]
        # Escape unescaped newlines/tabs inside JSON strings
        fixed = _fix_json_strings(candidate)
        try:
            json.loads(fixed)
            return fixed
        except json.JSONDecodeError:
            pass

    return None


def _fix_json_strings(text: str) -> str:
    """Fix common JSON issues from LLM output: unescaped newlines and tabs in strings."""
    import re as _re
    # Replace literal newlines/tabs that are inside JSON string values
    # Strategy: walk through the text tracking whether we're inside a string
    result = []
    in_string = False
    i = 0
    while i < len(text):
        ch = text[i]
        if ch == '\\' and in_string and i + 1 < len(text):
            # Escaped character — keep as-is
            result.append(ch)
            result.append(text[i + 1])
            i += 2
            continue
        if ch == '"' and (i == 0 or text[i - 1] != '\\'):
            in_string = not in_string
            result.append(ch)
        elif in_string and ch == '\n':
            result.append('\\n')
        elif in_string and ch == '\r':
            result.append('\\r')
        elif in_string and ch == '\t':
            result.append('\\t')
        else:
            result.append(ch)
        i += 1
    return ''.join(result)


def _scrub_manual_references(text: str, has_images: bool = False) -> str:
    """Remove sentences containing 'refer to manual' type phrases from LLM output.

    Instead of surgically removing phrases (which leaves broken fragments),
    this removes ENTIRE sentences that contain problematic patterns.

    Args:
        text: Text to scrub.
        has_images: If True, keep illustration references (images are shown inline).
    """
    import re

    # Keywords that indicate a sentence is telling user to go read the manual
    manual_keywords = [
        r'refer\s+to\s+(the\s+)?(service\s+|hardware\s+|maintenance\s+)?(manual|document|Hardware Maintenance Manual)',
        r'consult\s+(the\s+)?(service\s+|hardware\s+|maintenance\s+)?(manual|document)',
        r'check\s+the\s+(service\s+|hardware\s+|maintenance\s+)?(manual|document)',
        r'see\s+the\s+(service\s+|hardware\s+|maintenance\s+)?(manual|document)',
        r'as\s+(outlined|described|detailed|specified|noted)\s+in\s+the\s+(service\s+|hardware\s+|maintenance\s+)?(manual|document)',
        r'follow\s+the\s+(numbered\s+)?steps\s+in\s+the\s+(manual|document)',
        r'as\s+listed\s+in\s+the\s+specific\s+FRU',
    ]

    # Always scrub illustration/arrow/manual-reference language
    manual_keywords.extend([
        r'(shown|indicated|illustrated)\s+in\s+(the\s+)?illustrations?',
        r'follow\s+the\s+(numbered\s+)?steps\s+in\s+the\s+illustrations?',
        r'arrows?\s+in\s+(the\s+)?illustrations?',
        r'direction\s+of\s+the\s+arrow',
        r'direction\s+shown\s+(by|in)',
        r'direction\s+indicated\s+by',
        r'as\s+shown\s+in\s+the\s+illustrations?',
        r'in\s+the\s+order\s+specified\s+in\s+the\s+manual',
        r'in\s+the\s+illustrations?\s+when\s+removing',
        r'as\s+illustrated\s+by\s+(numbered\s+)?(square\s+)?callouts',
        r'numbered\s+(square\s+)?callouts\s+in\s+the',
        r'follow\s+the\s+(correct\s+)?sequence\s+of\s+steps\s+as\s+illustrated',
        r'as\s+illustrated\s+in\s+the',
    ])

    # Split into sentences and filter out bad ones
    # Handle both period-delimited sentences and newline-delimited lines
    combined_pattern = '|'.join(manual_keywords)
    bad_re = re.compile(combined_pattern, re.IGNORECASE)

    # Process line by line first
    lines = text.split('\n')
    cleaned_lines = []
    for line in lines:
        # Split line into sentences
        sentences = re.split(r'(?<=[.!?])\s+', line)
        kept = []
        for sentence in sentences:
            if not bad_re.search(sentence):
                kept.append(sentence)
        cleaned_line = ' '.join(kept).strip()
        cleaned_lines.append(cleaned_line)

    result = '\n'.join(cleaned_lines)
    # Clean up
    result = re.sub(r'  +', ' ', result)
    result = re.sub(r'\n\s*\n\s*\n', '\n\n', result)
    # Remove empty numbered list items (e.g. "5." or "  5.  " with no content)
    result = re.sub(r'^\s*\d+\.\s*$', '', result, flags=re.MULTILINE)
    result = re.sub(r'\n\s*\n\s*\n', '\n\n', result)
    return result.strip()


def _extract_page_from_image_id(image_id: str) -> int:
    """Extract page number from image ID format: img_{kb_id}_{page}_{index}_{uuid}."""
    if not image_id.startswith('img_'):
        return 0
    parts = image_id.split('_')
    # img_{kb_id}_{page}_{index}_{uuid}
    if len(parts) >= 4:
        try:
            return int(parts[2])
        except (ValueError, IndexError):
            pass
    return 0


def _collect_section_images(data: dict, context_chunks: list[dict]) -> dict:
    """Collect images from the pages the LLM actually cited in its response.

    Uses data['citations'] (the LLM's own output) as the source of truth for
    which pages are relevant — not the retrieved chunks, which span many sections.
    Adds ±1 page buffer to catch adjacent diagram-only pages.
    """
    if not context_chunks:
        data['section_images'] = []
        return data

    # Extract kb_id
    first_chunk_id = context_chunks[0].get('chunk_id', '')
    kb_id = ''
    if first_chunk_id.startswith('chunk_'):
        parts = first_chunk_id.split('_')
        if len(parts) >= 3:
            kb_id = parts[1]

    # Use citation pages from the LLM response — these are the pages it actually used
    citation_pages: set[int] = set()
    section_label = ''
    for cit in (data.get('citations') or []):
        page = cit.get('page', 0)
        if page > 0:
            citation_pages.add(page)
        if not section_label:
            section_label = (cit.get('section') or '').strip()

    # Add ±1 buffer around each citation page to catch adjacent diagram pages
    section_pages: set[int] = set()
    for p in citation_pages:
        section_pages.add(p - 1)
        section_pages.add(p)
        section_pages.add(p + 1)
    section_pages.discard(0)

    # Fallback: if LLM returned no citations, use context chunk pages directly
    if not section_pages and kb_id:
        for chunk in context_chunks:
            page = chunk.get('page_number', 0)
            if page > 0:
                section_pages.add(page)

    section_images: list[dict] = []
    if kb_id and section_pages:
        from api.models import ExtractedImage
        db_images = list(ExtractedImage.objects.filter(
            kb_id=kb_id,
            page_number__in=section_pages,
            figure_type='embedded',
        ).order_by('page_number', 'bbox_y0'))

        # Detect fragmented images (vertical slices of one diagram)
        pages_with_fragments: set[int] = set()
        by_page: dict[int, list] = {}
        for img in db_images:
            by_page.setdefault(img.page_number, []).append(img)

        for page_num, page_imgs in by_page.items():
            if len(page_imgs) < 3:
                continue
            columns: list[list] = []
            for img in sorted(page_imgs, key=lambda i: (i.bbox_x0, i.bbox_y0)):
                placed = False
                for col in columns:
                    ref = col[0]
                    if abs(img.bbox_x0 - ref.bbox_x0) < 20 and abs(img.bbox_x1 - ref.bbox_x1) < 20:
                        col.append(img)
                        placed = True
                        break
                if not placed:
                    columns.append([img])
            for col in columns:
                if len(col) < 3:
                    continue
                col_sorted = sorted(col, key=lambda i: i.bbox_y0)
                tile_count = 0
                for i in range(len(col_sorted) - 1):
                    a, b = col_sorted[i], col_sorted[i + 1]
                    if abs(b.bbox_y0 - a.bbox_y1) < 5:
                        tile_count += 1
                if tile_count >= 2:
                    pages_with_fragments.add(page_num)
                    break

        # Pages needing page render: fragmented OR sparse (0-2 embedded images)
        pages_use_render: set[int] = set(pages_with_fragments)
        for page_num in section_pages:
            if len(by_page.get(page_num, [])) <= 2:
                pages_use_render.add(page_num)

        for img in db_images:
            if img.page_number in pages_with_fragments:
                continue
            section_images.append({
                'image_id': img.image_id,
                'page': img.page_number,
                'section': section_label,
                'caption': img.caption or '',
            })

        # Add page renders for fragmented and sparse pages
        for page_num in sorted(pages_use_render):
            render_id = f"pagerender_{kb_id}_{page_num}"
            render_exists = ExtractedImage.objects.filter(
                image_id=render_id
            ).exists()
            if render_exists:
                section_images.append({
                    'image_id': render_id,
                    'page': page_num,
                    'section': section_label,
                    'caption': '',
                })

        section_images.sort(key=lambda x: x.get('page', 0))
    else:
        # Fallback: collect from context chunks directly
        seen_ids: set[str] = set()
        for chunk in context_chunks:
            img_ids = chunk.get('image_ids') or []
            linked = chunk.get('linked_figure_ids') or []
            all_ids = list(dict.fromkeys(img_ids + linked))
            real_ids = [i for i in all_ids if not i.startswith('pagerender_')]
            section = chunk.get('section_heading') or ''
            chunk_page = chunk.get('page_number', 0)
            for img_id in real_ids:
                if img_id not in seen_ids:
                    seen_ids.add(img_id)
                    section_images.append({
                        'image_id': img_id,
                        'page': chunk_page,
                        'section': section,
                        'caption': '',
                    })

    data['section_images'] = section_images

    # Clear per-step image_refs since we now use the gallery
    if data.get('response_tree'):
        for step in data['response_tree']:
            step['image_refs'] = []
    if data.get('troubleshoot_tree') and isinstance(data['troubleshoot_tree'], dict):
        _clear_tree_image_refs(data['troubleshoot_tree'])

    return data


def _clear_tree_image_refs(node: dict) -> None:
    """Recursively clear image_refs from troubleshoot tree nodes."""
    if 'image_refs' in node:
        node['image_refs'] = []
    for child in node.get('children', []):
        if isinstance(child, dict):
            _clear_tree_image_refs(child)


def _scrub_response(data: dict, context_chunks: list[dict] | None = None) -> dict:
    """Post-process LLM response to remove manual-reference language and empty steps."""
    if data.get("answer"):
        data["answer"] = _scrub_manual_references(data["answer"])

    # Collect all section images into a gallery instead of per-step injection
    if context_chunks:
        data = _collect_section_images(data, context_chunks)
    else:
        data['section_images'] = data.get('section_images', [])

    if data.get("response_tree"):
        cleaned_steps = []
        for step in data["response_tree"]:
            step_has_images = bool(step.get("image_refs"))
            if step.get("instruction"):
                step["instruction"] = _scrub_chunk_ids(step["instruction"])
                step["instruction"] = _scrub_manual_references(step["instruction"], has_images=step_has_images)
            if step.get("warning"):
                step["warning"] = _scrub_chunk_ids(step["warning"])
                step["warning"] = _scrub_manual_references(step["warning"], has_images=step_has_images)
                if not step["warning"]:
                    step["warning"] = None
            # Drop steps that became empty after scrubbing
            if step.get("instruction") and step["instruction"].strip():
                cleaned_steps.append(step)
        # Re-number the remaining steps
        for i, step in enumerate(cleaned_steps):
            step["order"] = i + 1
        data["response_tree"] = cleaned_steps if cleaned_steps else None

    if data.get("troubleshoot_tree") and isinstance(data["troubleshoot_tree"], dict):
        for key, value in data["troubleshoot_tree"].items():
            if isinstance(value, str):
                data["troubleshoot_tree"][key] = _scrub_manual_references(value)

    # Deduplicate citations — keep unique by (page, section) combo
    if data.get("citations"):
        seen = set()
        deduped = []
        for cit in data["citations"]:
            key = (cit.get("page"), cit.get("section", ""))
            if key not in seen:
                seen.add(key)
                deduped.append(cit)
        data["citations"] = deduped

    return data


def _scrub_chunk_ids(text: str) -> str:
    """Remove chunk IDs that the LLM sometimes embeds in answer text."""
    import re as _re
    # Remove patterns like chunk_abc123_456_def789, with surrounding context
    # Handles: "Based on chunk_xxx", "[chunk_xxx]", "(chunk_xxx)", "chunk_xxx,"
    text = _re.sub(r'\s*\[?chunk_[a-f0-9_]+\]?\s*', ' ', text)
    # Clean up leftover artifacts
    text = _re.sub(r'\(\s*\)', '', text)
    text = _re.sub(r'Based on\s*,', '', text)
    text = _re.sub(r'from\s*,', 'from', text)
    text = _re.sub(r'See\s+for\s+details\.?', '', text)
    text = _re.sub(r',\s*,', ',', text)
    text = _re.sub(r'  +', ' ', text)
    return text.strip()


def parse_llm_response(text: str, context_chunks: list[dict] | None = None) -> dict:
    """Parse the LLM response text into structured data.

    Args:
        text: Raw LLM output text.
        context_chunks: Optional context chunks for auto-injecting images.

    Returns:
        Parsed response dict with answer, trees, citations, images.
    """
    json_str = _extract_json(text)
    if json_str:
        try:
            data = json.loads(json_str)
            result = {
                "answer": _scrub_chunk_ids(data.get("answer", text)),
                "troubleshoot_tree": data.get("troubleshoot_tree"),
                "response_tree": data.get("response_tree"),
                "citations": data.get("citations", []),
                "images": data.get("images", []),
                "section_images": [],
            }
            return _scrub_response(result, context_chunks)
        except (json.JSONDecodeError, KeyError):
            pass

    # JSON parsing failed completely — use regex to salvage the answer and
    # response_tree from the broken JSON rather than dumping raw JSON to the user.
    result = _regex_extract_response(text)
    return _scrub_response(result, context_chunks)


def _regex_extract_response(text: str) -> dict:
    """Last-resort extraction: pull answer and response_tree from broken JSON using regex.

    When the LLM outputs JSON that json.loads can't parse (unescaped quotes, truncated, etc.),
    this extracts the usable content rather than showing raw JSON to the user.
    """
    import re as _re

    result: dict = {
        "answer": "",
        "troubleshoot_tree": None,
        "response_tree": None,
        "citations": [],
        "images": [],
        "section_images": [],
    }

    stripped = text.strip()

    # Check if this looks like it was meant to be JSON
    looks_like_json = bool(_re.match(r'^\s*\{?\s*"answer"\s*:', stripped))

    if not looks_like_json:
        # Not JSON at all — just use the raw text as the answer
        result["answer"] = _scrub_chunk_ids(text)
        return result

    # Extract the answer field value: everything between "answer": " and the next top-level key
    answer_match = _re.search(
        r'"answer"\s*:\s*"(.*?)"\s*,\s*"(?:response_tree|troubleshoot_tree|citations|images)',
        stripped,
        _re.DOTALL,
    )
    if answer_match:
        result["answer"] = _scrub_chunk_ids(answer_match.group(1)
            .replace('\\n', '\n').replace('\\t', '\t').replace('\\"', '"'))
    else:
        # Simpler: grab everything after "answer": " until a lone quote-comma
        answer_match2 = _re.search(r'"answer"\s*:\s*"(.+)', stripped, _re.DOTALL)
        if answer_match2:
            raw = answer_match2.group(1)
            # Find where the answer value ends — look for ", "response_tree" or similar
            end_match = _re.search(r'",\s*"(?:response_tree|troubleshoot_tree|citations)', raw)
            if end_match:
                raw = raw[:end_match.start()]
            # Strip trailing JSON junk
            raw = _re.sub(r'"\s*,?\s*"response_tree"\s*:.*', '', raw, flags=_re.DOTALL)
            raw = _re.sub(r'"\s*}?\s*$', '', raw)
            result["answer"] = _scrub_chunk_ids(
                raw.replace('\\n', '\n').replace('\\t', '\t').replace('\\"', '"'))

    # Try to extract response_tree via the JSON fixer
    tree_match = _re.search(r'"response_tree"\s*:\s*(\[.*?\])\s*[,}]', stripped, _re.DOTALL)
    if tree_match:
        try:
            fixed = _fix_json_strings(tree_match.group(1))
            tree = json.loads(fixed)
            if isinstance(tree, list) and tree:
                result["response_tree"] = tree
        except (json.JSONDecodeError, ValueError):
            pass

    # Try to extract citations
    cit_match = _re.search(r'"citations"\s*:\s*(\[.*?\])\s*[,}]', stripped, _re.DOTALL)
    if cit_match:
        try:
            fixed = _fix_json_strings(cit_match.group(1))
            cits = json.loads(fixed)
            if isinstance(cits, list):
                result["citations"] = cits
        except (json.JSONDecodeError, ValueError):
            pass

    # If we couldn't extract the answer at all, strip JSON syntax and use what's left
    if not result["answer"].strip():
        cleaned = _re.sub(r'^\s*\{?\s*"answer"\s*:\s*"?', '', stripped)
        cleaned = _re.sub(r'"?\s*,?\s*"response_tree"\s*:.*', '', cleaned, flags=_re.DOTALL)
        cleaned = _re.sub(r'"?\s*}?\s*$', '', cleaned)
        result["answer"] = _scrub_chunk_ids(
            cleaned.replace('\\n', '\n').replace('\\t', '\t').replace('\\"', '"'))

    return result


def get_mock_response(
    query: str,
    context_chunks: list[dict] | None = None,
    kb_id: str = "",
) -> dict:
    """Return a mock response for USE_LLM=0 mode.

    Args:
        query: User's question.
        context_chunks: RAG context chunks with image_ids from retrieval.
        kb_id: Knowledge base ID for building image URLs.

    Returns:
        Mock response dict matching the ChatResponse schema.
    """
    query_lower = query.lower().strip()
    chunks = context_chunks or []

    # Greeting detection
    greetings = ["hello", "hi", "hey", "how are you", "good morning", "good afternoon"]
    if any(query_lower.startswith(g) for g in greetings):
        return {
            "answer": "Hello! I'm ServiceBot AI, your technical assistant. I can help you troubleshoot issues and find repair procedures from your uploaded service manuals. How can I help you today?",
            "troubleshoot_tree": None,
            "response_tree": None,
            "citations": [],
            "images": [],
            "section_images": [],
        }

    # Out-of-scope detection
    out_of_scope = ["cook", "recipe", "weather", "sports", "movie", "music"]
    if any(term in query_lower for term in out_of_scope):
        return {
            "answer": "I'm sorry, that topic is not covered in the uploaded service manual. I can help with hardware troubleshooting, component replacement, and maintenance procedures. The manual covers topics like: battery replacement, RAM upgrade, thermal management, display repair, and keyboard maintenance.",
            "troubleshoot_tree": None,
            "response_tree": None,
            "citations": [],
            "images": [],
            "section_images": [],
        }

    # No context found — tell user
    if not chunks:
        return {
            "answer": "I couldn't find relevant information in the uploaded manual for your question. Try rephrasing or ask about a specific component or procedure from the document.",
            "troubleshoot_tree": None,
            "response_tree": None,
            "citations": [],
            "images": [],
            "section_images": [],
        }

    # Build answer directly from retrieved context chunks
    answer_parts = []
    for chunk in chunks[:3]:
        section = chunk.get("section_heading", "")
        content = chunk.get("content", "").strip()
        if section:
            answer_parts.append(f"**{section}**\n\n{content}")
        else:
            answer_parts.append(content)

    answer_text = "\n\n---\n\n".join(answer_parts)

    # Build citations from actual context chunks
    citations = []
    for i, chunk in enumerate(chunks[:3]):
        citations.append({
            "chunk_id": chunk.get("chunk_id", f"chunk_{i}"),
            "page": chunk.get("page_number", 1),
            "section": chunk.get("section_heading", "N/A"),
            "confidence": round(chunk.get("score", 0.9), 2),
        })

    return {
        "answer": answer_text,
        "troubleshoot_tree": None,
        "response_tree": None,
        "citations": citations,
        "images": [],
        "section_images": [],
    }
