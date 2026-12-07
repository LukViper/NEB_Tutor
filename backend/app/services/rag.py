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

# Common Grade 10 Science English → Nepali lookup to bridge bilingual retrieval
_TERM_GLOSS = {
    "motion": "गति चाल",
    "force": "बल",
    "pressure": "चाप",
    "heat": "ताप",
    "wave": "तरङ्ग",
    "electricity": "विद्युत्",
    "magnetism": "चुम्बकत्व",
    "gravity": "गुरुत्व",
    "acceleration": "प्रवेग",
    "velocity": "वेग",
    "mass": "पिण्ड द्रव्यमान",
    "weight": "तौल भार",
    "energy": "ऊर्जा",
    "work": "कार्य",
    "power": "शक्ति",
    "heredity": "वंशानुक्रम",
    "photosynthesis": "प्रकाश संश्लेषण",
    "cell": "कोष",
    "atom": "परमाणु",
    "molecule": "अणु",
    "gas": "ग्यास",
    "metal": "धातु",
    "acid": "अम्ल",
    "base": "क्षार",
    "universe": "ब्रह्माण्ड",
    "classification": "वर्गीकरण",
    "honey": "मौरी मह",
    "bee": "मौरी",
    "set": "समुच्चय समुचय",
    "sets": "समुच्चय समुचय",
    "union": "संयोग ∪",
    "intersection": "प्रतिच्छेद ∩",
    "venn": "भेन चित्र",
    "cardinality": "उपादान संख्या",
    "compound interest": "चक्रीय ब्याज",
}


def _tokenize(text: str) -> set[str]:
    return {t for t in re.findall(r"[a-zA-Z\u0900-\u097F]+", text.lower()) if len(t) > 2}


def expand_query(
    query: str,
    *,
    chapter_title_en: str | None = None,
    chapter_title_ne: str | None = None,
    subject_name: str | None = None,
) -> str:
    """Expand English questions with chapter titles + Nepali glossary terms."""
    parts = [query]
    for title in (chapter_title_en, chapter_title_ne, subject_name):
        if title:
            clean = re.sub(r"\s*[—\-]\s*Overview\s*$", "", title, flags=re.I).strip()
            if clean:
                parts.append(clean)
    q_lower = query.lower()
    for eng, nep in _TERM_GLOSS.items():
        if re.search(rf"\b{re.escape(eng)}\b", q_lower):
            parts.append(nep)
            parts.append(eng)
    return " ".join(parts)


def _filter_verified(results: list[dict[str, Any]], *, verified_only: bool) -> list[dict[str, Any]]:
    if verified_only:
        return [
            r
            for r in results
            if r.get("verification_status") == DocumentVerification.VERIFIED.value
            and not r.get("is_sample")
        ]
    return [r for r in results if not r.get("is_sample")]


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


def _chunk_to_passage(chunk: DocumentChunk) -> dict[str, Any]:
    return {
        "chunk_id": chunk.id,
        "document_id": chunk.document_id,
        "subject_id": chunk.subject_id,
        "chapter_id": chunk.chapter_id,
        "topic_id": chunk.topic_id,
        "book_title": chunk.book_title,
        "edition": chunk.edition,
        "page_number": chunk.page_number,
        "content": chunk.content,
        "score": 0.55,
        "verification_status": DocumentVerification.VERIFIED.value,
        "is_sample": False,
    }


def get_db_chunks_for_chapter(
    db: Session,
    *,
    chapter_id: int | None = None,
    topic_id: int | None = None,
    subject_id: int | None = None,
    page_start: int | None = None,
    page_end: int | None = None,
    limit: int = 16,
) -> list[dict[str, Any]]:
    """Direct DB fallback when vector search misses bilingual queries."""
    q = (
        db.query(DocumentChunk)
        .join(CurriculumDocument, DocumentChunk.document_id == CurriculumDocument.id)
        .filter(
            CurriculumDocument.verification_status == DocumentVerification.VERIFIED.value,
            CurriculumDocument.is_sample.is_(False),
        )
    )
    if topic_id:
        q = q.filter(DocumentChunk.topic_id == topic_id)
    elif chapter_id:
        q = q.filter(DocumentChunk.chapter_id == chapter_id)
    elif subject_id:
        q = q.filter(DocumentChunk.subject_id == subject_id)
    else:
        return []
    if page_start is not None:
        q = q.filter(DocumentChunk.page_number >= page_start)
    if page_end is not None:
        q = q.filter(DocumentChunk.page_number <= page_end)
    rows = q.order_by(DocumentChunk.page_number.asc().nulls_last(), DocumentChunk.id).limit(limit).all()
    passages = [_chunk_to_passage(r) for r in rows if (r.content or "").strip()]
    # If chapter_id tagging drifted, fall back to page-window within subject
    if not passages and subject_id and page_start is not None:
        q2 = (
            db.query(DocumentChunk)
            .join(CurriculumDocument, DocumentChunk.document_id == CurriculumDocument.id)
            .filter(
                CurriculumDocument.verification_status == DocumentVerification.VERIFIED.value,
                CurriculumDocument.is_sample.is_(False),
                DocumentChunk.subject_id == subject_id,
                DocumentChunk.page_number >= page_start,
            )
        )
        if page_end is not None:
            q2 = q2.filter(DocumentChunk.page_number <= page_end)
        rows = q2.order_by(DocumentChunk.page_number.asc().nulls_last(), DocumentChunk.id).limit(limit).all()
        passages = [_chunk_to_passage(r) for r in rows if (r.content or "").strip()]
    return passages


def filter_passages_to_pages(
    passages: list[dict[str, Any]],
    *,
    page_start: int | None,
    page_end: int | None,
) -> list[dict[str, Any]]:
    """Keep only chunks inside the chapter page window.

    When bounds are set, never fall back to out-of-range / unpaged chunks —
    that was mixing other units into practice prompts.
    """
    if page_start is None:
        return passages
    end = page_end or 10**9
    return [
        p
        for p in passages
        if isinstance(p.get("page_number"), int) and page_start <= int(p["page_number"]) <= end
    ]


def clean_passage_text(content: str | None) -> str:
    """Strip CDC running headers and common Preeti conversion leftovers."""
    text = re.sub(r"\s+", " ", (content or "").strip())
    text = re.sub(r"विज्ञान तथा प्रविधि\s*:\s*कक्षा\s*१०\s*", "", text)
    text = re.sub(r"Science and Technology[^\n]{0,60}", "", text, flags=re.I)
    # Preeti page/section markers that survive conversion (ज्ञठछ, ज्ञडट, …)
    text = re.sub(r"(?:^|\s)ज्ञ[\u0900-\u097F0-9०-९]{1,4}\s*", " ", text)
    # Formula OCR junk like (ज.गत ं ज्ञ द्द बतद्द, खद्द . गद्द ं द्द बज)
    text = re.sub(r"\([^)]*(?:द्द|््)[^)]*\)", " ", text)
    text = re.sub(r"(?:\s*द्द\s*){2,}", " ", text)
    text = re.sub(r"अभ्यास\s*[०-९0-9]*\s*", "", text)
    return re.sub(r"\s+", " ", text).strip(" .|")


def is_readable_passage(content: str | None) -> bool:
    """Reject Preeti leftovers / exercise-header junk that break practice prompts."""
    text = clean_passage_text(content)
    if len(text) < 40:
        return False
    letters = re.findall(r"[A-Za-z\u0900-\u097F]", text)
    if len(letters) < 24:
        return False
    # Still-garbled clusters after cleaning
    if re.search(r"ज्ञट|टघ|क््|ज्ञ्|्््|(?:\sद्द\s){2,}", text):
        return False
    words = re.findall(r"[A-Za-z\u0900-\u097F]{3,}", text)
    if len(words) < 6:
        return False
    # Too many leftover short halant fragments → unusable for student prompts
    junk = len(re.findall(r"[\u0900-\u097F]्(?![\u0900-\u097F])", text))
    return junk <= max(2, len(words) // 8)


def filter_readable_passages(passages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    cleaned: list[dict[str, Any]] = []
    for p in passages:
        text = clean_passage_text(p.get("content"))
        if not is_readable_passage(text):
            continue
        item = dict(p)
        item["content"] = text
        cleaned.append(item)
    return cleaned or passages


def retrieve_passages(
    query: str,
    *,
    subject_id: int | None = None,
    chapter_id: int | None = None,
    topic_id: int | None = None,
    verified_only: bool = True,
    top_k: int | None = None,
    lock_subject: bool = True,
    db: Session | None = None,
    chapter_title_en: str | None = None,
    chapter_title_ne: str | None = None,
    subject_name: str | None = None,
    page_start: int | None = None,
    page_end: int | None = None,
) -> list[dict[str, Any]]:
    """Retrieve textbook passages.

    Broadening order when empty: topic → chapter → subject.
    When ``lock_subject`` and ``subject_id`` are set, never leave that subject.
    Falls back to DB chapter chunks for bilingual English↔Nepali gaps.
    """
    settings = get_settings()
    k = top_k or settings.retrieval_top_k
    store = get_vector_store()
    expanded = expand_query(
        query,
        chapter_title_en=chapter_title_en,
        chapter_title_ne=chapter_title_ne,
        subject_name=subject_name,
    )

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
        for qtext in (expanded, query):
            results = _filter_verified(
                store.search(qtext, top_k=k, filters=filters or None),
                verified_only=verified_only,
            )
            if results:
                break
            results = _lexical_fallback(
                qtext, top_k=k, filters=filters or None, verified_only=verified_only
            )
            if results:
                break
        if results:
            break

    results = filter_passages_to_pages(results, page_start=page_start, page_end=page_end)

    if (not results) and db is not None and (chapter_id or topic_id or subject_id or page_start):
        results = get_db_chunks_for_chapter(
            db,
            chapter_id=chapter_id,
            topic_id=topic_id,
            subject_id=subject_id,
            page_start=page_start,
            page_end=page_end,
            limit=max(k, 12),
        )

    if not results and not (lock_subject and subject_id):
        results = _filter_verified(store.search(expanded, top_k=k), verified_only=verified_only)
        if not results:
            results = _lexical_fallback(expanded, top_k=k, filters=None, verified_only=verified_only)
        results = filter_passages_to_pages(results, page_start=page_start, page_end=page_end)
    return results


def chapter_passages_for_practice(
    *,
    subject_id: int | None,
    chapter_id: int | None,
    topic_id: int | None,
    query: str,
    top_k: int = 12,
    db: Session | None = None,
    chapter_title_en: str | None = None,
    chapter_title_ne: str | None = None,
    subject_name: str | None = None,
    page_start: int | None = None,
    page_end: int | None = None,
) -> list[dict[str, Any]]:
    """Pull a richer set of chapter/subject passages for question writing."""
    passages = retrieve_passages(
        query,
        subject_id=subject_id,
        chapter_id=chapter_id,
        topic_id=topic_id,
        verified_only=True,
        top_k=top_k,
        lock_subject=True,
        db=db,
        chapter_title_en=chapter_title_en,
        chapter_title_ne=chapter_title_ne,
        subject_name=subject_name,
        page_start=page_start,
        page_end=page_end,
    )
    passages = filter_passages_to_pages(passages, page_start=page_start, page_end=page_end)
    if db is not None:
        extra = get_db_chunks_for_chapter(
            db,
            chapter_id=chapter_id,
            topic_id=topic_id,
            subject_id=subject_id,
            page_start=page_start,
            page_end=page_end,
            limit=top_k,
        )
        seen = {(p.get("chunk_id"), p.get("page_number"), (p.get("content") or "")[:40]) for p in passages}
        for p in extra:
            key = (p.get("chunk_id"), p.get("page_number"), (p.get("content") or "")[:40])
            if key not in seen:
                passages.append(p)
                seen.add(key)
        passages = filter_passages_to_pages(passages, page_start=page_start, page_end=page_end)
    return filter_readable_passages(passages)[:top_k]


def to_source_refs(passages: list[dict[str, Any]]) -> list[SourceReference]:
    refs: list[SourceReference] = []
    for p in passages:
        excerpt = clean_passage_text(p.get("content") or p.get("preview") or "")
        refs.append(
            SourceReference(
                document_id=p.get("document_id"),
                book_title=p.get("book_title"),
                edition=p.get("edition"),
                page_number=p.get("page_number"),
                chapter_id=p.get("chapter_id"),
                topic_id=p.get("topic_id"),
                excerpt=excerpt[:280],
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
        content = clean_passage_text(p.get("content") or p.get("preview") or "")
        parts.append(f"[{i}] {label}{page_bit}{sample}:\n{content}")
    return "\n\n".join(parts)


def is_grounding_sufficient(
    passages: list[dict[str, Any]],
    query: str,
    *,
    chapter_locked: bool = False,
    scope_titles: list[str] | None = None,
) -> bool:
    """Grounding check.

    When the session is locked to a chapter and we already retrieved that chapter's
    textbook chunks, accept them even if the student asked in English while the
    book text is Nepali (bilingual gap).
    """
    if not passages:
        return False
    if not any((p.get("content") or "").strip() for p in passages):
        return False

    if chapter_locked:
        return True

    q_tokens = _tokenize(query)
    for title in scope_titles or []:
        q_tokens |= _tokenize(title)
    # Include glossary expansions for overlap checks
    for eng, nep in _TERM_GLOSS.items():
        if eng in (query or "").lower():
            q_tokens |= _tokenize(nep)
            q_tokens.add(eng)
    if not q_tokens:
        return bool(passages)

    joined = " ".join((p.get("content") or "") for p in passages).lower()
    # Also allow overlap against titles stored on passages
    joined += " " + " ".join(str(p.get("book_title") or "") for p in passages).lower()
    overlap = sum(1 for t in q_tokens if t in joined)
    needed = 1 if len(q_tokens) <= 4 else max(2, len(q_tokens) // 6)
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
