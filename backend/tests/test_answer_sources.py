"""Tests for structured source citations returned by document retrieval."""

from __future__ import annotations

import asyncio

from nova.files import retrieval


def test_document_context_with_sources_returns_knowledge_and_attachment_passages():
    attachments = [
        {
            "file_id": "file_kb_1",
            "filename": "policy.pdf",
            "kind": "document",
            "extraction_status": "ok",
            "user_id": "user-1",
            "text": "Policy details",
            "pages": [
                {"page": 1, "text": "Intro overview."},
                {"page": 2, "text": "Vacation policy grants 20 paid days annually."},
            ],
            "truncated": False,
        },
        {
            "file_id": "file_att_1",
            "filename": "notes.txt",
            "kind": "text",
            "extraction_status": "ok",
            "user_id": "user-1",
            "text": "Action item: share Q4 figures.",
            "truncated": False,
        },
    ]

    block, sources = asyncio.run(
        retrieval.document_context_with_sources(
            "What does page 2 say about vacation?",
            attachments,
            "user-1",
            knowledge_ids=("file_kb_1",),
        )
    )

    assert "policy.pdf" in block
    assert "notes.txt" in block
    assert len(sources) == 2

    kb_src = next(s for s in sources if s["file_id"] == "file_kb_1")
    assert kb_src["filename"] == "policy.pdf"
    assert kb_src["source_type"] == "knowledge"
    assert kb_src["page"] == 2
    assert "20 paid days" in kb_src["passage"]

    att_src = next(s for s in sources if s["file_id"] == "file_att_1")
    assert att_src["filename"] == "notes.txt"
    assert att_src["source_type"] == "attachment"
    assert att_src["page"] is None
    assert "share Q4 figures" in att_src["passage"]


def test_document_context_wrapper_still_returns_string():
    attachments = [
        {
            "file_id": "file_1",
            "filename": "doc.txt",
            "kind": "text",
            "extraction_status": "ok",
            "user_id": "user-1",
            "text": "Hello world.",
            "truncated": False,
        }
    ]
    block = asyncio.run(retrieval.document_context("hello", attachments, "user-1"))
    assert isinstance(block, str)
    assert "Hello world." in block
