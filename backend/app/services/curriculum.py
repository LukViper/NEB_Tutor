"""PDF/document ingestion, chunking, and curriculum organization."""

from __future__ import annotations

import logging
import re
import shutil
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import (
    Chapter,
    CurriculumDocument,
    DocumentChunk,
    DocumentVerification,
    Subject,
    Topic,
)
from app.services.embeddings import get_vector_store
from app.services.chapter_i18n import localize_title, looks_devanagari
from app.services.pdf_text import (
    detect_chapters,
    detect_pdf_page_offset,
    extract_pdf_pages,
    page_ref_label,
)

logger = logging.getLogger(__name__)


def chunk_text(text: str, chunk_size: int | None = None, overlap: int | None = None) -> list[str]:
    settings = get_settings()
    size = chunk_size or settings.chunk_size
    ov = overlap or settings.chunk_overlap
    words = text.split()
    if not words:
        return []
    chunks: list[str] = []
    start = 0
    while start < len(words):
        end = min(start + size, len(words))
        chunk = " ".join(words[start:end]).strip()
        if chunk:
            chunks.append(chunk)
        if end >= len(words):
            break
        start = max(end - ov, start + 1)
    return chunks


def save_upload(filename: str, content: bytes) -> Path:
    settings = get_settings()
    safe = re.sub(r"[^a-zA-Z0-9._\-]", "_", filename)
    dest = settings.upload_path / safe
    # Avoid overwrite collisions
    if dest.exists():
        stem, suffix = dest.stem, dest.suffix
        n = 1
        while dest.exists():
            dest = settings.upload_path / f"{stem}_{n}{suffix}"
            n += 1
    dest.write_bytes(content)
    return dest


def import_document(
    db: Session,
    *,
    file_path: Path,
    title: str,
    subject_id: int | None = None,
    book_title: str | None = None,
    edition: str | None = None,
    publication_year: int | None = None,
    source: str | None = None,
    is_sample: bool = False,
    auto_organize: bool = True,
    verify: bool = False,
) -> CurriculumDocument:
    pages = extract_pdf_pages(file_path) if file_path.suffix.lower() == ".pdf" else [(1, file_path.read_text(encoding="utf-8", errors="ignore"))]
    doc = CurriculumDocument(
        subject_id=subject_id,
        title=title,
        book_title=book_title or title,
        edition=edition,
        publication_year=publication_year,
        source=source,
        file_path=str(file_path),
        file_type=file_path.suffix.lstrip(".").lower() or "txt",
        verification_status=(
            DocumentVerification.VERIFIED.value if verify else DocumentVerification.PENDING.value
        ),
        is_sample=is_sample,
        page_count=len(pages),
    )
    db.add(doc)
    db.flush()

    chapter_map: dict[int, Chapter] = {}
    overview_chapter: Chapter | None = None
    pdf_page_offset = 0
    if auto_organize and subject_id:
        detected = detect_chapters(pages, file_path=file_path if file_path.suffix.lower() == ".pdf" else None)
        if detected and file_path.suffix.lower() == ".pdf":
            pdf_page_offset = detect_pdf_page_offset(pages, detected, file_path=file_path)
        subject = db.get(Subject, subject_id)
        subject_code = subject.code if subject else ""
        for item in detected:
            refs = page_ref_label(item.get("page_start"), item.get("page_end"))
            title_en, title_ne = localize_title(subject_code, item["number"], item["title"])
            existing = (
                db.query(Chapter)
                .filter(Chapter.subject_id == subject_id, Chapter.number == item["number"])
                .first()
            )
            if existing:
                chapter = existing
                # Refresh metadata when re-importing with better extraction
                chapter.title_en = title_en or chapter.title_en
                if title_ne:
                    chapter.title_ne = title_ne
                chapter.page_start = item.get("page_start") or chapter.page_start
                chapter.page_end = item.get("page_end") or chapter.page_end
                topic = (
                    db.query(Topic)
                    .filter(Topic.chapter_id == chapter.id)
                    .order_by(Topic.sort_order)
                    .first()
                )
                if topic:
                    if refs and (not topic.textbook_page_refs or "SAMPLE" in (topic.textbook_page_refs or "")):
                        topic.textbook_page_refs = refs
                    if verify:
                        topic.content_status = DocumentVerification.VERIFIED.value
                    topic.title_en = f"{title_en} — Overview"
                    if title_ne:
                        topic.title_ne = title_ne
                else:
                    db.add(
                        Topic(
                            chapter_id=chapter.id,
                            slug=f"ch{item['number']}-overview",
                            title_en=f"{title_en} — Overview",
                            title_ne=title_ne,
                            textbook_page_refs=refs,
                            content_status=(
                                DocumentVerification.VERIFIED.value
                                if verify
                                else DocumentVerification.PENDING.value
                            ),
                            sort_order=0,
                        )
                    )
            else:
                chapter = Chapter(
                    subject_id=subject_id,
                    number=item["number"],
                    title_en=title_en,
                    title_ne=title_ne,
                    page_start=item.get("page_start"),
                    page_end=item.get("page_end"),
                    sort_order=item["number"],
                )
                db.add(chapter)
                db.flush()
                db.add(
                    Topic(
                        chapter_id=chapter.id,
                        slug=f"ch{item['number']}-overview",
                        title_en=f"{title_en} — Overview",
                        title_ne=title_ne,
                        textbook_page_refs=refs,
                        content_status=(
                            DocumentVerification.VERIFIED.value
                            if verify
                            else DocumentVerification.PENDING.value
                        ),
                        sort_order=0,
                    )
                )
            chapter_map[item["number"]] = chapter

        if not chapter_map:
            overview_chapter = (
                db.query(Chapter)
                .filter(Chapter.subject_id == subject_id, Chapter.number == 1)
                .first()
            )
            if not overview_chapter:
                overview_chapter = Chapter(
                    subject_id=subject_id,
                    number=1,
                    title_en=f"{(subject.name_en if subject else title)} — Full Textbook",
                    page_start=1,
                    page_end=len(pages) or None,
                    sort_order=1,
                )
                db.add(overview_chapter)
                db.flush()
                db.add(
                    Topic(
                        chapter_id=overview_chapter.id,
                        slug=f"subject-{subject_id}-textbook",
                        title_en=f"{(subject.name_en if subject else title)} Textbook",
                        textbook_page_refs=page_ref_label(1, len(pages) or None),
                        content_status=(
                            DocumentVerification.VERIFIED.value
                            if verify
                            else DocumentVerification.PENDING.value
                        ),
                        sort_order=1,
                    )
                )
            chapter_map[1] = overview_chapter
            if overview_chapter.page_start is None:
                overview_chapter.page_start = 1
            if overview_chapter.page_end is None:
                overview_chapter.page_end = len(pages) or 10**9
            topic = (
                db.query(Topic)
                .filter(Topic.chapter_id == overview_chapter.id)
                .order_by(Topic.sort_order)
                .first()
            )
            if topic and not topic.textbook_page_refs:
                topic.textbook_page_refs = page_ref_label(
                    overview_chapter.page_start, overview_chapter.page_end
                )

    store = get_vector_store()
    texts_to_embed: list[str] = []
    metas: list[dict[str, Any]] = []
    chunk_rows: list[DocumentChunk] = []

    for pdf_page_num, text in pages:
        if not text.strip():
            continue
        # Store printed textbook page numbers (students cite these, TOC uses these)
        printed_page: int | None
        if pdf_page_offset and pdf_page_num > pdf_page_offset:
            printed_page = pdf_page_num - pdf_page_offset
        elif pdf_page_offset and pdf_page_num <= pdf_page_offset:
            printed_page = None  # cover / preface / TOC
        else:
            printed_page = pdf_page_num

        chapter_id = None
        topic_id = None
        if printed_page is not None:
            for num, ch in chapter_map.items():
                start = ch.page_start or 0
                end = ch.page_end or 10**9
                if start <= printed_page <= end:
                    chapter_id = ch.id
                    topic = (
                        db.query(Topic)
                        .filter(Topic.chapter_id == ch.id)
                        .order_by(Topic.sort_order)
                        .first()
                    )
                    if topic:
                        topic_id = topic.id
                        if topic.content_status == DocumentVerification.MISSING.value:
                            topic.content_status = DocumentVerification.PENDING.value
                    break

        for idx, chunk in enumerate(chunk_text(text)):
            row = DocumentChunk(
                document_id=doc.id,
                subject_id=subject_id,
                chapter_id=chapter_id,
                topic_id=topic_id,
                book_title=doc.book_title,
                edition=doc.edition,
                page_number=printed_page,
                chunk_index=idx,
                content=chunk,
            )
            db.add(row)
            db.flush()
            chunk_rows.append(row)
            texts_to_embed.append(chunk)
            metas.append(
                {
                    "chunk_id": row.id,
                    "document_id": doc.id,
                    "subject_id": subject_id,
                    "chapter_id": chapter_id,
                    "topic_id": topic_id,
                    "book_title": doc.book_title,
                    "edition": doc.edition,
                    "page_number": printed_page,
                    "content": chunk,
                    "is_sample": is_sample,
                    "verification_status": doc.verification_status,
                }
            )

    if texts_to_embed:
        embedding_ids = store.add(texts_to_embed, metas)
        for row, eid in zip(chunk_rows, embedding_ids, strict=False):
            row.embedding_id = eid

    db.commit()
    db.refresh(doc)
    logger.info("Imported document %s with %s chunks", doc.id, len(chunk_rows))
    return doc


def verify_document(db: Session, document_id: int, notes: str | None = None) -> CurriculumDocument:
    from datetime import datetime

    doc = db.get(CurriculumDocument, document_id)
    if not doc:
        raise ValueError("Document not found")
    doc.verification_status = DocumentVerification.VERIFIED.value
    doc.verified_at = datetime.utcnow()
    if notes:
        doc.admin_notes = notes
    # Mark related topics
    topic_ids = {
        c.topic_id for c in db.query(DocumentChunk).filter(DocumentChunk.document_id == document_id).all() if c.topic_id
    }
    for tid in topic_ids:
        topic = db.get(Topic, tid)
        if topic:
            topic.content_status = DocumentVerification.VERIFIED.value
    # Update FAISS meta verification flags
    store = get_vector_store()
    for m in store.meta:
        if m.get("document_id") == document_id:
            m["verification_status"] = DocumentVerification.VERIFIED.value
    store.save()
    db.commit()
    db.refresh(doc)
    return doc


SAMPLE_SCIENCE_TEXT = """SAMPLE DATA — NOT OFFICIAL CDC CONTENT
NEB Grade 10 Science — Sample excerpt for development testing only.

Chapter 1: Force and Motion (SAMPLE)
Force is a push or pull acting on an object that can change its state of rest or motion.
The SI unit of force is the newton (N). Force can be calculated using F = ma,
where m is mass in kilograms and a is acceleration in m/s².

Newton's first law of motion states that an object remains at rest or continues in
uniform motion in a straight line unless acted upon by an external unbalanced force.
This tendency of objects to resist change in their state of motion is called inertia.

Chapter 1 continued: Photosynthesis (SAMPLE)
Photosynthesis is the process by which green plants make food (glucose) using carbon dioxide
and water in the presence of sunlight and chlorophyll, releasing oxygen as a by-product.
The overall word equation: carbon dioxide + water → glucose + oxygen (sunlight, chlorophyll).
Essential points for SEE answers: carbon dioxide, water, sunlight, chlorophyll, glucose/food, oxygen.
"""


def _write_sample_file() -> Path:
    sample_path = Path(__file__).resolve().parents[2] / "sample_data" / "sample_science_grade10.txt"
    sample_path.parent.mkdir(parents=True, exist_ok=True)
    sample_path.write_text(SAMPLE_SCIENCE_TEXT, encoding="utf-8")
    settings = get_settings()
    dest = settings.upload_path / "sample_science_grade10.txt"
    shutil.copy(sample_path, dest)
    return dest


def _index_sample_chunks(
    db: Session,
    *,
    subject: Subject,
    chapter: Chapter,
    topics: list[Topic],
    doc: CurriculumDocument,
) -> None:
    store = get_vector_store()
    chunks = chunk_text(SAMPLE_SCIENCE_TEXT, chunk_size=80, overlap=20)
    topic_by_slug = {t.slug: t for t in topics}
    for idx, chunk in enumerate(chunks):
        topic = topics[0]
        lower = chunk.lower()
        if "newton" in lower or "inertia" in lower:
            topic = topic_by_slug["newtons-first-law"]
        elif "photosynthesis" in lower or "glucose" in lower or "chlorophyll" in lower:
            topic = topic_by_slug["photosynthesis-sample"]
        elif "force" in lower or "f = ma" in lower:
            topic = topic_by_slug["force-definition"]
        row = DocumentChunk(
            document_id=doc.id,
            subject_id=subject.id,
            chapter_id=chapter.id,
            topic_id=topic.id,
            book_title=doc.book_title,
            edition=doc.edition,
            page_number=1 if "photosynthesis" not in lower else 3,
            chunk_index=idx,
            content=chunk,
        )
        db.add(row)
        db.flush()
        eids = store.add(
            [chunk],
            [
                {
                    "chunk_id": row.id,
                    "document_id": doc.id,
                    "subject_id": subject.id,
                    "chapter_id": chapter.id,
                    "topic_id": topic.id,
                    "book_title": doc.book_title,
                    "edition": doc.edition,
                    "page_number": row.page_number,
                    "content": chunk,
                    "is_sample": True,
                    "verification_status": DocumentVerification.VERIFIED.value,
                }
            ],
        )
        row.embedding_id = eids[0]


def _ensure_shell_subjects(db: Session) -> None:
    for code, name_en, name_ne, order in [
        ("MATH-SAMPLE", "Optional Mathematics (SAMPLE shell)", "ऐच्छिक गणित (नमूना)", 2),
        ("ENG-SAMPLE", "English (SAMPLE shell)", "अंग्रेजी (नमूना)", 3),
        ("NEP-SAMPLE", "Nepali (SAMPLE shell)", "नेपाली (नमूना)", 4),
    ]:
        if not db.query(Subject).filter(Subject.code == code).first():
            db.add(
                Subject(
                    code=code,
                    name_en=name_en,
                    name_ne=name_ne,
                    description="Empty SAMPLE subject shell — import official textbook to populate.",
                    sort_order=order,
                )
            )


def seed_sample_curriculum(db: Session, *, force_reindex: bool = False) -> Subject:
    """Load clearly labelled SAMPLE Science content for development/tests."""
    store = get_vector_store()
    existing = db.query(Subject).filter(Subject.code == "SCI-SAMPLE").first()
    if existing and store.meta and not force_reindex:
        _ensure_shell_subjects(db)
        db.commit()
        return existing

    if existing:
        for doc in list(existing.documents):
            db.delete(doc)
        db.flush()
        subject = existing
        chapter = (
            db.query(Chapter)
            .filter(Chapter.subject_id == subject.id, Chapter.number == 1)
            .first()
        )
        topics = (
            db.query(Topic).filter(Topic.chapter_id == chapter.id).order_by(Topic.sort_order).all()
            if chapter
            else []
        )
        if chapter and len(topics) >= 3:
            dest = _write_sample_file()
            doc = CurriculumDocument(
                subject_id=subject.id,
                title="SAMPLE Science Grade 10 Excerpt",
                book_title="SAMPLE Science Grade 10 (Not Official)",
                edition="SAMPLE-1",
                publication_year=2024,
                source="Internal sample data — not CDC",
                file_path=str(dest),
                file_type="txt",
                verification_status=DocumentVerification.VERIFIED.value,
                is_sample=True,
                page_count=1,
                admin_notes="Clearly labelled SAMPLE. Replace with official imported textbooks.",
            )
            db.add(doc)
            db.flush()
            _index_sample_chunks(db, subject=subject, chapter=chapter, topics=topics, doc=doc)
            _ensure_shell_subjects(db)
            db.commit()
            db.refresh(subject)
            return subject

    subject = Subject(
        code="SCI-SAMPLE",
        name_en="Science (SAMPLE DATA)",
        name_ne="विज्ञान (नमूना)",
        description="SAMPLE curriculum content for development only — NOT official CDC textbook text.",
        sort_order=1,
    )
    db.add(subject)
    db.flush()

    chapter = Chapter(
        subject_id=subject.id,
        number=1,
        title_en="Force and Motion (SAMPLE)",
        title_ne="बल र गति (नमूना)",
        learning_objectives="Define force; describe Newton's first law; solve basic F=ma problems. [SAMPLE]",
        page_start=1,
        page_end=4,
        sort_order=1,
    )
    db.add(chapter)
    db.flush()

    topics = [
        Topic(
            chapter_id=chapter.id,
            slug="force-definition",
            title_en="Definition of Force (SAMPLE)",
            learning_objectives="State the definition of force and give everyday examples.",
            definitions="Force is a push or pull acting on an object that can change its state of rest or motion. [SAMPLE]",
            formulas="F = ma (where F is force, m is mass, a is acceleration) [SAMPLE]",
            examples="Pushing a cart, kicking a ball, lifting a bag. [SAMPLE]",
            textbook_page_refs="SAMPLE pp.1-2",
            content_status=DocumentVerification.VERIFIED.value,
            sort_order=1,
        ),
        Topic(
            chapter_id=chapter.id,
            slug="newtons-first-law",
            title_en="Newton's First Law (SAMPLE)",
            learning_objectives="Explain inertia and Newton's first law of motion.",
            definitions=(
                "Newton's first law: An object remains at rest or in uniform motion in a straight line "
                "unless acted upon by an external unbalanced force. This property is called inertia. [SAMPLE]"
            ),
            examples="A passenger tends to lean forward when a bus suddenly stops. [SAMPLE]",
            textbook_page_refs="SAMPLE pp.2-3",
            content_status=DocumentVerification.VERIFIED.value,
            sort_order=2,
        ),
        Topic(
            chapter_id=chapter.id,
            slug="photosynthesis-sample",
            title_en="Photosynthesis (SAMPLE)",
            learning_objectives="Define photosynthesis and list required conditions.",
            definitions=(
                "Photosynthesis is the process by which green plants make food (glucose) using carbon dioxide "
                "and water in the presence of sunlight and chlorophyll, releasing oxygen. [SAMPLE]"
            ),
            formulas="6CO₂ + 6H₂O → C₆H₁₂O₆ + 6O₂ (in presence of sunlight and chlorophyll) [SAMPLE]",
            examples="A potted plant kept in sunlight produces starch in leaves. [SAMPLE]",
            textbook_page_refs="SAMPLE pp.3-4",
            content_status=DocumentVerification.VERIFIED.value,
            sort_order=3,
        ),
    ]
    for t in topics:
        db.add(t)
    db.flush()

    dest = _write_sample_file()
    doc = CurriculumDocument(
        subject_id=subject.id,
        title="SAMPLE Science Grade 10 Excerpt",
        book_title="SAMPLE Science Grade 10 (Not Official)",
        edition="SAMPLE-1",
        publication_year=2024,
        source="Internal sample data — not CDC",
        file_path=str(dest),
        file_type="txt",
        verification_status=DocumentVerification.VERIFIED.value,
        is_sample=True,
        page_count=1,
        admin_notes="Clearly labelled SAMPLE. Replace with official imported textbooks.",
    )
    db.add(doc)
    db.flush()
    _index_sample_chunks(db, subject=subject, chapter=chapter, topics=topics, doc=doc)
    _ensure_shell_subjects(db)
    db.commit()
    db.refresh(subject)
    return subject


OFFICIAL_GRADE10_BOOKS: list[dict[str, Any]] = [
    {
        "code": "ENG",
        "name_en": "English",
        "name_ne": "अङ्ग्रेजी",
        "file": "NEB_G10_English_2082.pdf",
        "title": "English Grade 10 (2082)",
        "year": 2082,
        "sort_order": 10,
    },
    {
        "code": "NEP",
        "name_en": "Nepali",
        "name_ne": "नेपाली",
        "file": "NEB_G10_Nepali_2082.pdf",
        "title": "Nepali Grade 10 (2082)",
        "year": 2082,
        "sort_order": 20,
    },
    {
        "code": "MATH",
        "name_en": "Mathematics",
        "name_ne": "गणित",
        "file": "NEB_G10_Mathematics_2081.pdf",
        "title": "Mathematics Grade 10 (2081)",
        "year": 2081,
        "sort_order": 30,
    },
    {
        "code": "SCI",
        "name_en": "Science and Technology",
        "name_ne": "विज्ञान तथा प्रविधि",
        "file": "NEB_G10_Science_Technology_2082.pdf",
        "title": "Science and Technology Grade 10 (2082)",
        "year": 2082,
        "sort_order": 40,
    },
    {
        "code": "SOC",
        "name_en": "Social Studies",
        "name_ne": "सामाजिक अध्ययन",
        "file": "NEB_G10_Social_Studies_2082.pdf",
        "title": "Social Studies Grade 10 (2082)",
        "year": 2082,
        "sort_order": 50,
    },
    {
        "code": "OPTMATH",
        "name_en": "Optional Mathematics",
        "name_ne": "ऐच्छिक गणित",
        # Prefer English edition — extractable Unicode text + clear Lesson TOC
        "file": "NEB_G10_Optional_Mathematics_English.pdf",
        "title": "Optional Mathematics Grade 10 (English)",
        "year": 2082,
        "sort_order": 60,
    },
    {
        "code": "ACCOUNT",
        "name_en": "Office Operations and Accounting",
        "name_ne": "कार्यालय सञ्चालन तथा लेखा",
        "file": "NEB_G10_Office_Operations_Accounting_2082.pdf",
        "title": "Office Operations and Accounting Grade 10 (2082)",
        "year": 2082,
        "sort_order": 70,
    },
    {
        "code": "COMP",
        "name_en": "Computer Science",
        "name_ne": "कम्प्युटर विज्ञान",
        "file": "NEB_G10_Computer_Science_2082.pdf",
        "title": "Computer Science Grade 10 (2082)",
        "year": 2082,
        "sort_order": 80,
    },
    {
        "code": "ECON",
        "name_en": "Economics",
        "name_ne": "अर्थशास्त्र",
        "file": "NEB_G10_Economics_2082.pdf",
        "title": "Economics Grade 10 (2082)",
        "year": 2082,
        "sort_order": 90,
    },
]


def curriculum_grade10_dir() -> Path:
    """Repo curriculum/grade10 next to backend/."""
    return Path(__file__).resolve().parents[3] / "curriculum" / "grade10"


def _subject_needs_reextract(db: Session, subject_id: int) -> bool:
    """True when chapters are still a single Full Textbook shell or topics lack page refs."""
    subject = db.get(Subject, subject_id)
    chapters = db.query(Chapter).filter(Chapter.subject_id == subject_id).all()
    if not chapters:
        return True
    if len(chapters) == 1 and "Full Textbook" in (chapters[0].title_en or ""):
        return True
    expected_units = {"COMP": 5, "ECON": 6, "SCI": 19}
    if subject and subject.code in expected_units and len(chapters) != expected_units[subject.code]:
        return True
    # Social was previously split into every lesson; prefer unit-level English chapters
    if subject and subject.code == "SOC" and len(chapters) > 15:
        return True
    # Nepali-only display titles for subjects that have official English CDC names
    if subject and subject.code in {"SCI", "ACCOUNT", "SOC", "ECON", "COMP"}:
        nepali_titles = sum(1 for c in chapters if looks_devanagari(c.title_en))
        if nepali_titles >= max(1, len(chapters) // 2):
            return True
    # Printed-vs-PDF offset bug: Ch1 p.1 wrongly bound to cover/preface
    ch1 = next((c for c in chapters if (c.number or 0) == 1), None)
    if ch1 and (ch1.page_start or 0) <= 1:
        sample = (
            db.query(DocumentChunk)
            .filter(
                DocumentChunk.chapter_id == ch1.id,
                DocumentChunk.page_number.isnot(None),
                DocumentChunk.page_number <= 3,
            )
            .order_by(DocumentChunk.page_number.asc())
            .first()
        )
        content = (sample.content if sample else "") or ""
        preface_markers = (
            "उद्देश्य",
            "हाम्रो भनाइ",
            "प्रकाशक",
            "Curriculum Development",
            "table of contents",
            "विषयसूची",
            "सर्वाधिकार",
        )
        title_hint = (ch1.title_en or "").split("(")[0].strip()
        title_ok = bool(title_hint) and (
            title_hint.lower() in content.lower() or title_hint in content
        )
        if sample and not title_ok and any(m.lower() in content.lower() or m in content for m in preface_markers):
            return True
    topics = (
        db.query(Topic)
        .join(Chapter, Topic.chapter_id == Chapter.id)
        .filter(Chapter.subject_id == subject_id)
        .all()
    )
    if not topics:
        return True
    missing_refs = sum(1 for t in topics if not t.textbook_page_refs)
    return missing_refs >= max(1, len(topics) // 2)


def apply_english_chapter_titles(db: Session) -> dict[str, int]:
    """Rename chapter/topic display titles to official English where mapped (no re-embed)."""
    updated = 0
    for subject in db.query(Subject).filter(Subject.code.in_(["SCI", "ACCOUNT", "SOC", "MATH", "COMP", "ECON"])).all():
        for chapter in db.query(Chapter).filter(Chapter.subject_id == subject.id).all():
            title_en, title_ne = localize_title(subject.code, chapter.number, chapter.title_en or "")
            # Keep existing Nepali if we already have it
            if looks_devanagari(chapter.title_en) and not title_ne:
                title_ne = chapter.title_en
            if title_en and title_en != chapter.title_en:
                chapter.title_en = title_en
                if title_ne:
                    chapter.title_ne = title_ne
                for topic in db.query(Topic).filter(Topic.chapter_id == chapter.id).all():
                    if topic.title_en.endswith("— Overview") or topic.title_en.endswith("- Overview") or looks_devanagari(topic.title_en):
                        topic.title_en = f"{title_en} — Overview"
                    if title_ne:
                        topic.title_ne = title_ne
                updated += 1
    if updated:
        db.commit()
    return {"updated_chapters": updated}


def _purge_subject_curriculum(db: Session, subject_id: int) -> None:
    """Remove official docs/chunks/chapters for a clean re-import."""
    docs = (
        db.query(CurriculumDocument)
        .filter(
            CurriculumDocument.subject_id == subject_id,
            CurriculumDocument.is_sample.is_(False),
        )
        .all()
    )
    for d in docs:
        db.delete(d)
    for ch in db.query(Chapter).filter(Chapter.subject_id == subject_id).all():
        db.delete(ch)
    db.flush()


def import_official_grade10_from_disk(db: Session, *, force: bool = False) -> dict[str, Any]:
    """Import bundled CDC PDFs into subjects + FAISS. Safe to call repeatedly."""
    root = curriculum_grade10_dir()
    imported: list[dict[str, Any]] = []
    skipped: list[str] = []
    missing: list[str] = []
    reextracted: list[str] = []

    if not root.exists():
        return {
            "ok": False,
            "error": f"Missing curriculum folder: {root}",
            "imported": [],
            "skipped": [],
            "missing": [],
            "reextracted": [],
        }

    # Ensure subjects exist and decide whether a full refresh is needed.
    # Refreshing any subject clears FAISS and reimports all official books so
    # embedding IDs stay consistent.
    refresh_all = force
    for book in OFFICIAL_GRADE10_BOOKS:
        pdf = root / book["file"]
        if not pdf.exists():
            missing.append(book["file"])
            continue
        subject = db.query(Subject).filter(Subject.code == book["code"]).first()
        if not subject:
            subject = Subject(
                code=book["code"],
                name_en=book["name_en"],
                name_ne=book["name_ne"],
                description=f"CDC Grade 10 {book['name_en']} textbook",
                sort_order=book["sort_order"],
            )
            db.add(subject)
            db.flush()
            refresh_all = True
            continue
        existing = (
            db.query(CurriculumDocument)
            .filter(
                CurriculumDocument.subject_id == subject.id,
                CurriculumDocument.is_sample.is_(False),
            )
            .order_by(CurriculumDocument.id.desc())
            .first()
        )
        if existing is None:
            refresh_all = True
        elif existing.title != book["title"] or _subject_needs_reextract(db, subject.id):
            refresh_all = True
            reextracted.append(book["code"])

    if not refresh_all:
        for book in OFFICIAL_GRADE10_BOOKS:
            if (root / book["file"]).exists():
                skipped.append(book["code"])
        return {
            "ok": True,
            "curriculum_dir": str(root),
            "imported": [],
            "skipped": skipped,
            "missing": missing,
            "reextracted": [],
        }

    store = get_vector_store()
    store.clear()

    for book in OFFICIAL_GRADE10_BOOKS:
        pdf = root / book["file"]
        if not pdf.exists():
            continue
        subject = db.query(Subject).filter(Subject.code == book["code"]).first()
        if not subject:
            continue
        _purge_subject_curriculum(db, subject.id)
        dest = save_upload(pdf.name, pdf.read_bytes())
        doc = import_document(
            db,
            file_path=dest,
            title=book["title"],
            subject_id=subject.id,
            book_title=book["title"],
            edition="CDC",
            publication_year=book["year"],
            source="CDC Nepal (bundled curriculum/grade10)",
            is_sample=False,
            auto_organize=True,
            verify=True,
        )
        imported.append(
            {
                "code": book["code"],
                "document_id": doc.id,
                "pages": doc.page_count,
                "refreshed": True,
            }
        )

    for doc in db.query(CurriculumDocument).filter(CurriculumDocument.is_sample.is_(True)).all():
        doc.verification_status = DocumentVerification.PENDING.value
        doc.admin_notes = (doc.admin_notes or "") + " | Demoted after official CDC import."
    for shell in db.query(Subject).filter(Subject.code.like("%SAMPLE%")).all():
        shell.is_active = False
    db.commit()

    return {
        "ok": True,
        "curriculum_dir": str(root),
        "imported": imported,
        "skipped": skipped,
        "missing": missing,
        "reextracted": reextracted or [i["code"] for i in imported],
    }
