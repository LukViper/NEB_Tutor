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


def _ordered_content_tokens(query: str) -> list[str]:
    """Distinctive query words in order (for title/story phrase matching)."""
    stop = {
        "the", "and", "for", "with", "what", "was", "were", "are", "you", "your",
        "this", "that", "from", "about", "story", "name", "names", "moral", "of",
        "two", "can", "how", "why", "who", "when", "where", "does", "did", "have",
        "english", "science", "math", "maths", "mathematics", "nepali", "grade",
        "please", "tell", "explain", "mean", "meaning", "character", "characters",
        "girl", "gurl", "nmae", "naame",
    }
    ordered: list[str] = []
    seen: set[str] = set()
    for t in re.findall(r"[a-zA-Z\u0900-\u097F]+", (query or "").lower()):
        if t in stop or len(t) <= 2 or t in seen:
            continue
        seen.add(t)
        ordered.append(t)
    return ordered


def _toc_like_penalty(content: str, page_number: Any) -> float:
    """Down-rank contents/index chunks that only list unit titles."""
    page_nums = len(re.findall(r"\b\d{2,3}\b", content))
    if page_nums >= 8:
        return 0.22
    if page_number is None and page_nums >= 4:
        return 0.28
    if len(content) > 900 and page_nums >= 5:
        return 0.35
    return 1.0


def _phrase_proximity_bonus(content: str, tokens: list[str]) -> float:
    """Boost when query content words appear in order in a short window (titles)."""
    if len(tokens) < 2:
        return 0.0
    positions: list[int] = []
    cursor = 0
    for t in tokens:
        m = re.search(rf"\b{re.escape(t)}\b", content[cursor:])
        if not m:
            # Allow non-ordered fallback search from start
            m = re.search(rf"\b{re.escape(t)}\b", content)
            if not m:
                return 0.0
            positions.append(m.start())
            cursor = m.end()
            continue
        positions.append(cursor + m.start())
        cursor = cursor + m.end()
    if len(positions) < 2:
        return 0.0
    span = max(positions) - min(positions)
    in_order = positions == sorted(positions)
    if in_order and span <= 48:
        return 0.55
    if in_order and span <= 100:
        return 0.35
    if span <= 80:
        return 0.15
    return 0.0


def _lexical_fallback(
    query: str,
    *,
    top_k: int,
    filters: dict[str, Any] | None,
    verified_only: bool,
) -> list[dict[str, Any]]:
    """Keyword overlap search over FAISS metadata when vector scores are weak."""
    store = get_vector_store()
    content_tokens = _ordered_content_tokens(query)
    if not content_tokens:
        content_tokens = list(_tokenize(query))
    if not content_tokens or not store.meta:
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
        raw = item.get("content") or item.get("preview") or ""
        content = raw.lower()
        overlap = sum(1 for t in content_tokens if t in content)
        if overlap <= 0:
            continue
        # Bonus when several distinctive tokens co-occur (story titles / character names).
        score = overlap / max(len(content_tokens), 1)
        if overlap >= 2:
            score += 0.15 * (overlap - 1)
        score += _phrase_proximity_bonus(content, content_tokens)
        # Prefer the actual lesson page (title near the start) over TOC listings.
        head = content[:160]
        head_hits = sum(1 for t in content_tokens if t in head)
        if head_hits >= min(2, len(content_tokens)):
            score += 0.4
        # Soft-penalize partial title matches (e.g. "little girls" on unrelated grammar pages).
        if len(content_tokens) >= 3 and overlap < len(content_tokens):
            score *= 0.45 + 0.55 * (overlap / len(content_tokens))
        score *= _toc_like_penalty(content, item.get("page_number"))
        row = dict(item)
        row["score"] = min(score, 1.0)
        scored.append(row)
    scored.sort(key=lambda r: float(r["score"]), reverse=True)
    return scored[:top_k]


def _passage_key(row: dict[str, Any]) -> tuple[Any, ...]:
    return (
        row.get("chunk_id"),
        row.get("document_id"),
        row.get("page_number"),
        (row.get("content") or "")[:48],
    )


def _merge_vector_and_lexical(
    vector_hits: list[dict[str, Any]],
    lexical_hits: list[dict[str, Any]],
    *,
    top_k: int,
) -> list[dict[str, Any]]:
    """Blend embedding hits with keyword hits.

    Hash embeddings often rank unrelated pages highly; strong lexical matches
    (story titles, character names) must win for textbook Q&A.
    """
    if not vector_hits and not lexical_hits:
        return []
    best_lex = max((float(r.get("score") or 0) for r in lexical_hits), default=0.0)
    # When lexical evidence is solid, lead with it.
    if best_lex >= 0.34 and lexical_hits:
        ordered = list(lexical_hits)
        seen = {_passage_key(r) for r in ordered}
        for row in vector_hits:
            key = _passage_key(row)
            if key in seen:
                continue
            ordered.append(row)
            seen.add(key)
        return ordered[:top_k]
    ordered = list(vector_hits)
    seen = {_passage_key(r) for r in ordered}
    for row in lexical_hits:
        key = _passage_key(row)
        if key in seen:
            continue
        ordered.append(row)
        seen.add(key)
    return ordered[:top_k]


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


def _include_neighbor_pages(
    hits: list[dict[str, Any]],
    *,
    store: Any,
    filters: dict[str, Any] | None,
    verified_only: bool,
    top_k: int,
    radius: int = 2,
) -> list[dict[str, Any]]:
    """When a strong lesson page hits, pull adjacent pages (story continues)."""
    if not hits or radius <= 0:
        return hits
    # Only expand from strong title/story hits — never from weak keyword noise.
    seeds: list[dict[str, Any]] = []
    for h in hits:
        score = float(h.get("score") or 0)
        page = h.get("page_number")
        if score < 0.85 or page is None:
            continue
        try:
            int(page)
        except (TypeError, ValueError):
            continue
        seeds.append(h)
        if len(seeds) >= 2:
            break
    if not seeds:
        return hits
    best = float(seeds[0].get("score") or 0)
    seed_pages = {int(h["page_number"]) for h in seeds}
    # Prefer following pages (stories continue forward); keep one page back for intros.
    wanted: set[int] = set()
    for p in seed_pages:
        wanted.add(p - 1)
        for d in range(0, radius + 1):
            wanted.add(p + d)
    ordered = list(hits)
    seen = {_passage_key(r) for r in ordered}
    for item in store.meta:
        page = item.get("page_number")
        if page not in wanted:
            continue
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
        key = _passage_key(item)
        if key in seen:
            continue
        row = dict(item)
        # Keep neighbors just under the seed so they stay in the context window.
        row["score"] = min(best - 0.01, 0.95)
        ordered.append(row)
        seen.add(key)
    ordered.sort(key=lambda r: float(r.get("score") or 0), reverse=True)
    return ordered[:top_k]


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
            vector_hits = _filter_verified(
                store.search(qtext, top_k=max(k, 8), filters=filters or None),
                verified_only=verified_only,
            )
            # Lexical search uses the student's raw wording first so subject/chapter
            # expansion does not flood scores with "English" / TOC hits.
            lexical_hits = _lexical_fallback(
                query, top_k=max(k, 8), filters=filters or None, verified_only=verified_only
            )
            if qtext != query:
                extra = _lexical_fallback(
                    qtext, top_k=max(k, 8), filters=filters or None, verified_only=verified_only
                )
                seen = {_passage_key(r) for r in lexical_hits}
                for row in extra:
                    key = _passage_key(row)
                    if key in seen:
                        continue
                    lexical_hits.append(row)
                    seen.add(key)
                lexical_hits.sort(key=lambda r: float(r.get("score") or 0), reverse=True)
                lexical_hits = lexical_hits[: max(k, 8)]
            results = _merge_vector_and_lexical(vector_hits, lexical_hits, top_k=k)
            if results:
                break
        if results:
            break

    results = filter_passages_to_pages(results, page_start=page_start, page_end=page_end)
    results = _include_neighbor_pages(
        results,
        store=store,
        filters={"subject_id": subject_id} if subject_id else None,
        verified_only=verified_only,
        top_k=max(k, 6),
        radius=2,
    )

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
