"""Retrieval-augmented generation helpers with curriculum grounding checks."""

from __future__ import annotations

import re
from typing import Any

from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import CurriculumDocument, DocumentChunk, DocumentVerification
from app.schemas.common import SourceReference
from app.services.embeddings import get_vector_store
from app.services.inference import REFUSAL_MESSAGE


def _tokenize(text: str) -> set[str]:
    return {t for t in re.findall(r"[a-zA-Z\u0900-\u097F]+", text.lower()) if len(t) > 3}


def _lexical_fallback(
    query: str,
    *,
    top_k: int,
    filters: dict[str, Any] | None,
    verified_only: bool,
) -> list[dict[str, Any]]:
    """Keyword overlap search over FAISS metadata when vector scores are weak."""
    store = get_vector_store()
    q_tokens = _tokenize(query)
    if not q_tokens or not store.meta:
        return []
    scored: list[dict[str, Any]] = []
    for item in store.meta:
        if filters:
            skip = False
            for key, value in filters.items():
                if value is None:
                    continue
                if item.get(key) != value:
                    skip = True
                    break
            if skip:
                continue
        if verified_only and item.get("verification_status") != DocumentVerification.VERIFIED.value:
            continue
        if item.get("is_sample"):
            continue
        content = (item.get("content") or item.get("preview") or "").lower()
        overlap = sum(1 for t in q_tokens if t in content)
        if overlap <= 0:
            continue
        row = dict(item)
        row["score"] = overlap / max(len(q_tokens), 1)
        scored.append(row)
    scored.sort(key=lambda r: r["score"], reverse=True)
    return scored[:top_k]


def _filter_verified(results: list[dict[str, Any]], *, verified_only: bool) -> list[dict[str, Any]]:
    if verified_only:
        return [
            r
            for r in results
            if r.get("verification_status") == DocumentVerification.VERIFIED.value
            and not r.get("is_sample")
        ]
    return [r for r in results if not r.get("is_sample")]


def retrieve_passages(
    query: str,
    *,
    subject_id: int | None = None,
    chapter_id: int | None = None,
    topic_id: int | None = None,
    verified_only: bool = True,
    top_k: int | None = None,
    lock_subject: bool = True,
) -> list[dict[str, Any]]:
    """Retrieve textbook passages.

    Broadening order when empty: topic → chapter → subject.
    When ``lock_subject`` and ``subject_id`` are set, never leave that subject.
    """
    settings = get_settings()
    k = top_k or settings.retrieval_top_k
    store = get_vector_store()

    filter_ladder: list[dict[str, Any]] = []
    if topic_id:
        filter_ladder.append({"topic_id": topic_id})
    if chapter_id:
        filter_ladder.append({"chapter_id": chapter_id})
    if subject_id:
        filter_ladder.append({"subject_id": subject_id})
    if not filter_ladder:
        filter_ladder.append({})

    results: list[dict[str, Any]] = []
    for filters in filter_ladder:
        results = _filter_verified(
            store.search(query, top_k=k, filters=filters or None),
            verified_only=verified_only,
        )
        if results:
            break
        results = _lexical_fallback(
            query, top_k=k, filters=filters or None, verified_only=verified_only
        )
        if results:
            break

    # Only leave the subject harness when explicitly unlocked and still empty
    if not results and not (lock_subject and subject_id):
        results = _filter_verified(store.search(query, top_k=k), verified_only=verified_only)
        if not results:
            results = _lexical_fallback(query, top_k=k, filters=None, verified_only=verified_only)
    return results


def chapter_passages_for_practice(
    *,
    subject_id: int | None,
    chapter_id: int | None,
    topic_id: int | None,
    query: str,
    top_k: int = 12,
) -> list[dict[str, Any]]:
    """Pull a richer set of chapter/subject passages for question writing."""
    return retrieve_passages(
        query,
        subject_id=subject_id,
        chapter_id=chapter_id,
        topic_id=topic_id,
        verified_only=True,
        top_k=top_k,
        lock_subject=True,
    )


def to_source_refs(passages: list[dict[str, Any]]) -> list[SourceReference]:
    refs: list[SourceReference] = []
    for p in passages:
        refs.append(
            SourceReference(
                document_id=p.get("document_id"),
                book_title=p.get("book_title"),
                edition=p.get("edition"),
                page_number=p.get("page_number"),
                chapter_id=p.get("chapter_id"),
                topic_id=p.get("topic_id"),
                excerpt=(p.get("content") or p.get("preview") or "")[:280],
                score=p.get("score"),
            )
        )
    return refs


def build_context_block(passages: list[dict[str, Any]]) -> str:
    if not passages:
        return "(none)"
    parts: list[str] = []
    for i, p in enumerate(passages, start=1):
        label = p.get("book_title") or "Approved material"
        page = p.get("page_number")
        page_bit = f", p.{page}" if page else ""
        sample = " [SAMPLE DATA]" if p.get("is_sample") else ""
        content = p.get("content") or p.get("preview") or ""
        parts.append(f"[{i}] {label}{page_bit}{sample}:\n{content}")
    return "\n\n".join(parts)


def is_grounding_sufficient(passages: list[dict[str, Any]], query: str) -> bool:
    """Conservative check: retrieved text must overlap the student query.

    Vector score alone is not enough — prevents unrelated questions from being
    answered from an active topic's cached definitions.
    """
    if not passages:
        return False
    q_tokens = _tokenize(query)
    if not q_tokens:
        return False
    joined = " ".join((p.get("content") or "") for p in passages).lower()
    overlap = sum(1 for t in q_tokens if t in joined)
    # Require meaningful overlap with the student's actual question terms
    needed = 1 if len(q_tokens) <= 3 else max(2, len(q_tokens) // 5)
    return overlap >= needed


def get_db_chunks_for_topic(db: Session, topic_id: int, limit: int = 8) -> list[DocumentChunk]:
    return (
        db.query(DocumentChunk)
        .join(CurriculumDocument)
        .filter(
            DocumentChunk.topic_id == topic_id,
            CurriculumDocument.verification_status == DocumentVerification.VERIFIED.value,
        )
        .limit(limit)
        .all()
    )


def refusal_payload() -> dict[str, Any]:
    return {
        "reply": REFUSAL_MESSAGE,
        "grounded": False,
        "refusal": True,
        "sources": [],
    }
