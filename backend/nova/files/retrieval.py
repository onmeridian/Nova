"""Select evidence from already authorized, normalized documents."""
import asyncio
import logging
import os
import re
from collections import Counter
from math import log

from azure.core.exceptions import AzureError

from nova.files.indexer import DocumentIndex
from nova.files.normalizer import IngestionRejected, InputNormalizer
from nova.files.store import read_original, read_pages
from nova.llm.settings import get_llm_provider

logger = logging.getLogger(__name__)
# Characters of document text per question. Hosted models read long documents whole; a local model's
# window (OLLAMA_NUM_CTX) is small, and so may be the window of a person's own compatible endpoint.
CONTEXT_LIMIT = 16_000
HOSTED_CONTEXT_LIMIT = max(CONTEXT_LIMIT, int(os.getenv("NOVA_DOCUMENT_CONTEXT_CHARS", "60000")))
_HOSTED = {"azure_openai", "openai", "anthropic"}
_PAGE = re.compile(r"\bpage\s*#?\s*(\d{1,6})\b", re.I)
_OVERVIEW = re.compile(r"\b(summary|summari[sz]e|overview|outline|analyze attached document)\b", re.I)
_END = re.compile(r"\b((last|final) (page|line|section|paragraph|row|chapter)|ending|conclusion|end of)\b", re.I)
_START = re.compile(r"\b(first (page|line|section|paragraph|row|chapter)|opening|beginning|introduction)\b", re.I)


def context_limit():
    """How much document text the model of this request can take."""
    return HOSTED_CONTEXT_LIMIT if get_llm_provider() in _HOSTED else CONTEXT_LIMIT


async def _expand(record, user_id):
    """Use the same extraction and safety checks as ingestion, even before indexing."""
    old_preview = record.get("kind") == "tabular" and "further rows not shown" in record["text"]
    if (record.get("truncated") or old_preview) and record.get("kind") in {"document", "text", "tabular"}:
        if record.get("index_status") == "ready" and record.get("pages_stored") and record.get("index_complete_pages"):
            pages = await asyncio.to_thread(read_pages, user_id, record["file_id"])
            if pages and len(pages) == record.get("page_count"):
                return {**record, "pages": pages, "truncated": record.get("index_truncated", True)}
        from nova.files.jobs import INDEX_MAX_CHARS

        try:
            data = await asyncio.to_thread(read_original, record)
        except (OSError, AzureError):
            logger.warning("Original unavailable for %s, using partial extraction", record["file_id"])
            return {**record, "truncated": True}
        expanded = await InputNormalizer.normalize_file(
            data, record["filename"], record.get("mime") or "", user_id=user_id,
            file_id=record["file_id"], trace_id="retrieval", max_chars=INDEX_MAX_CHARS,
        )
        return {**record, **expanded}
    if record.get("pages_stored") and not record.get("pages"):
        pages = await asyncio.to_thread(read_pages, user_id, record["file_id"])
        return {**record, "pages": pages}
    return record


def _windows(text, width):
    for start in range(0, len(text), width - width // 5):
        yield text[start:start + width]
        if start + width >= len(text):
            break


def _terms(text):
    return set(re.findall(r"\w+", text.casefold()))


def _rank(query, windows):
    # Rare query terms (including identifiers) outweigh boilerplate.
    terms = _terms(query)
    matches = [terms & _terms(window) for window in windows]
    frequency = Counter(term for match in matches for term in match)
    weights = {term: log((1 + len(windows)) / n) for term, n in frequency.items()}
    return sorted(range(len(windows)), key=lambda i: -sum(weights[t] for t in matches[i]))


def _select(record, query, user_id, budget):
    pages = record.get("pages") or []
    requested = {int(page) for page in _PAGE.findall(query)}
    if requested and pages:
        pages = [p for p in pages if p["page"] in requested]
        if not pages:
            return "[Requested page unavailable]", True
    text = record["text"]
    if pages:
        text = "\n".join(f"[Page {p['page']}]\n{p['text']}" for p in pages)
    if len(text) <= budget:
        return text, bool(requested and pages)

    end = _END.search(query)
    start = _START.search(query)
    overview = _OVERVIEW.search(query)
    if end and not start and not overview:
        return text[-budget:], True
    if start and not end and not overview:
        return text[:budget], True

    width = min(1300, max(32, budget // 4 - 10))
    windows = list(_windows(text, width))
    if overview or (start and end):
        count = min(len(windows), max(2, (budget - 24) // (width + 5)))
        samples = [windows[round(i * (len(windows) - 1) / (count - 1))] for i in range(count)]
        samples[-1] = text[-width:]
        return ("[Sampled excerpts only]\n" + "\n...\n".join(samples))[:budget], True

    ranked = _rank(query, windows)
    candidates = [windows[ranked[0]]]
    if record.get("index_status") == "ready" and not requested:
        try:
            hits = DocumentIndex.search(
                query, user_id, doc_ids=[record["file_id"]], k=4, include_flagged=False,
            )
            for hit in hits:
                if hit["doc_id"] != record["file_id"] or hit.get("injection_flagged"):
                    continue
                page = hit.get("page_start")
                label = f"[Page {page}] " if page else ""
                candidates.append(label + hit["text"][:max(width, (budget - width - 100) // 4)])
        except Exception:
            logger.warning("Semantic search unavailable for %s", record["file_id"], exc_info=True)
    candidates.extend(windows[i] for i in ranked[1:])
    if record.get("kind") == "tabular" and text.startswith("[Sheet:"):
        candidates.insert(0, "\n".join(text.split("\n", 3)[:3])[:width])
    selected = []
    remaining = budget
    for candidate in candidates:
        if candidate and candidate not in selected:
            selected.append(candidate[:remaining])
            remaining -= len(candidate) + 5
            if remaining <= 0:
                break
    return "\n...\n".join(selected), True


_PAGE_MARKER = re.compile(r"\[Page\s+(\d{1,6})\]", re.I)
SOURCE_PASSAGE_LIMIT = 2_000


def _first_page_number(text: str, requested_pages: set[int] | None = None) -> int | None:
    match = _PAGE_MARKER.search(text or "")
    if match:
        return int(match.group(1))
    if requested_pages:
        return min(requested_pages)
    return None


async def document_context_with_sources(query, attachments, user_id, knowledge_ids=()):
    """Build document context block and structured source citations for UI display."""
    documents = []
    for item in InputNormalizer.usable_attachments(attachments):
        if item.get("user_id", user_id) != user_id:
            raise ValueError("Document owner mismatch")
        expanded = await _expand(item, user_id)
        if not InputNormalizer.usable_attachments([expanded]):
            raise IngestionRejected("Document could not be safely extracted.", code="unreadable_document")
        documents.append(expanded)
    if not documents:
        return "", []

    knowledge_set = set(knowledge_ids or ())
    requested_pages = {int(page) for page in _PAGE.findall(query or "")}

    # Reserve space for every fence, status flag and source label before ranking.
    shells = []
    for doc in documents:
        source = "Agent knowledge" if doc["file_id"] in knowledge_set else "Chat attachment"
        shells.append({**doc, "text": f"[{source}]\n", "truncated": True})
    remaining = context_limit() - len(InputNormalizer.render_attachment_block(shells))
    if remaining < 100 * len(documents):
        raise IngestionRejected("Too many documents for the available context", code="context_limit")
    sources_by_index: dict[int, dict] = {}
    order = sorted(range(len(documents)), key=lambda i: len(documents[i]["text"]))
    for n, i in enumerate(order):
        doc = documents[i]
        allowance = remaining // (len(documents) - n)
        excerpt, partial = await asyncio.to_thread(_select, doc, query, user_id, allowance)
        shells[i]["text"] += excerpt
        is_truncated = bool(partial or doc.get("truncated", False))
        shells[i]["truncated"] = is_truncated
        remaining -= len(excerpt)
        sources_by_index[i] = {
            "file_id": doc["file_id"],
            "filename": doc.get("filename") or doc["file_id"],
            "source_type": "knowledge" if doc["file_id"] in knowledge_set else "attachment",
            "page": _first_page_number(excerpt, requested_pages if doc.get("pages") else None),
            "passage": excerpt[:SOURCE_PASSAGE_LIMIT],
            "truncated": is_truncated or len(excerpt) > SOURCE_PASSAGE_LIMIT,
        }
    sources = [sources_by_index[i] for i in range(len(documents)) if i in sources_by_index]
    return InputNormalizer.render_attachment_block(shells), sources


async def document_context(query, attachments, user_id, knowledge_ids=()):
    """Share the planner limit fairly, redistributing unused space from small files."""
    block, _ = await document_context_with_sources(query, attachments, user_id, knowledge_ids)
    return block
