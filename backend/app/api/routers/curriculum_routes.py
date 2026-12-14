from __future__ import annotations

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from sqlalchemy.orm import Session, joinedload

from app.db.session import get_db
from app.models import Chapter, CurriculumDocument, Subject, Topic
from app.schemas.common import (
    ChapterCreate,
    ChapterOut,
    DocumentOut,
    DocumentVerifyRequest,
    RevisionNotesOut,
    SubjectCreate,
    SubjectOut,
    SubjectSummary,
    TopicCreate,
    TopicOut,
)
from app.services.curriculum import (
    import_document,
    import_official_grade10_from_disk,
    save_upload,
    seed_sample_curriculum,
    verify_document,
)
from app.services.progress import ensure_default_student, subject_summaries
from app.services.revision_notes import build_revision_notes

router = APIRouter(tags=["curriculum"])


@router.post("/admin/seed-sample", response_model=SubjectOut)
def seed_sample(db: Session = Depends(get_db)) -> Subject:
    subject = seed_sample_curriculum(db)
    return (
        db.query(Subject)
        .options(joinedload(Subject.chapters).joinedload(Chapter.topics))
        .filter(Subject.id == subject.id)
        .one()
    )


@router.post("/admin/import-grade10")
def import_grade10(force: bool = False, db: Session = Depends(get_db)) -> dict:
    """Import bundled CDC PDFs from curriculum/grade10 into the live index."""
    return import_official_grade10_from_disk(db, force=force)


@router.get("/subjects", response_model=list[SubjectOut])
def list_subjects(db: Session = Depends(get_db)) -> list[Subject]:
    from app.services.subject_filters import is_student_facing_subject

    subjects = (
        db.query(Subject)
        .options(joinedload(Subject.chapters).joinedload(Chapter.topics))
        .order_by(Subject.sort_order)
        .all()
    )
    return [s for s in subjects if is_student_facing_subject(s)]


@router.get("/subjects/summary", response_model=list[SubjectSummary])
def subjects_summary(student_id: int | None = None, db: Session = Depends(get_db)) -> list[SubjectSummary]:
    from app.models import Student

    if student_id is None:
        sid = ensure_default_student(db).id
    else:
        if not db.get(Student, student_id):
            raise HTTPException(404, "Student not found")
        sid = student_id
    return subject_summaries(db, sid)


@router.post("/subjects", response_model=SubjectOut)
def create_subject(payload: SubjectCreate, db: Session = Depends(get_db)) -> Subject:
    subject = Subject(**payload.model_dump())
    db.add(subject)
    db.commit()
    db.refresh(subject)
    return subject


@router.get("/subjects/{subject_id}", response_model=SubjectOut)
def get_subject(subject_id: int, db: Session = Depends(get_db)) -> Subject:
    subject = (
        db.query(Subject)
        .options(joinedload(Subject.chapters).joinedload(Chapter.topics))
        .filter(Subject.id == subject_id)
        .first()
    )
    if not subject:
        raise HTTPException(404, "Subject not found")
    return subject


@router.post("/subjects/{subject_id}/chapters", response_model=ChapterOut)
def create_chapter(subject_id: int, payload: ChapterCreate, db: Session = Depends(get_db)) -> Chapter:
    subject = db.get(Subject, subject_id)
    if not subject:
        raise HTTPException(404, "Subject not found")
    data = payload.model_dump(exclude={"topics"})
    chapter = Chapter(subject_id=subject_id, **data)
    db.add(chapter)
    db.flush()
    for t in payload.topics:
        db.add(Topic(chapter_id=chapter.id, **t.model_dump()))
    db.commit()
    return (
        db.query(Chapter)
        .options(joinedload(Chapter.topics))
        .filter(Chapter.id == chapter.id)
        .one()
    )


@router.post("/chapters/{chapter_id}/topics", response_model=TopicOut)
def create_topic(chapter_id: int, payload: TopicCreate, db: Session = Depends(get_db)) -> Topic:
    chapter = db.get(Chapter, chapter_id)
    if not chapter:
        raise HTTPException(404, "Chapter not found")
    topic = Topic(chapter_id=chapter_id, **payload.model_dump())
    db.add(topic)
    db.commit()
    db.refresh(topic)
    return topic


@router.get("/topics/{topic_id}", response_model=TopicOut)
def get_topic(topic_id: int, db: Session = Depends(get_db)) -> Topic:
    topic = db.get(Topic, topic_id)
    if not topic:
        raise HTTPException(404, "Topic not found")
    return topic


@router.get("/chapters/{chapter_id}/notes", response_model=RevisionNotesOut)
def chapter_notes(
    chapter_id: int,
    language: str = "en",
    db: Session = Depends(get_db),
) -> dict:
    try:
        return build_revision_notes(db, chapter_id=chapter_id, language=language)
    except ValueError as exc:
        raise HTTPException(404, str(exc)) from exc


@router.get("/topics/{topic_id}/notes", response_model=RevisionNotesOut)
def topic_notes(
    topic_id: int,
    language: str = "en",
    db: Session = Depends(get_db),
) -> dict:
    try:
        return build_revision_notes(db, topic_id=topic_id, language=language)
    except ValueError as exc:
        raise HTTPException(404, str(exc)) from exc


@router.get("/documents", response_model=list[DocumentOut])
def list_documents(db: Session = Depends(get_db)) -> list[CurriculumDocument]:
    return db.query(CurriculumDocument).order_by(CurriculumDocument.imported_at.desc()).all()


@router.post("/documents/import", response_model=DocumentOut)
async def import_curriculum_document(
    file: UploadFile = File(...),
    title: str = Form(...),
    subject_id: int | None = Form(None),
    book_title: str | None = Form(None),
    edition: str | None = Form(None),
    publication_year: int | None = Form(None),
    source: str | None = Form(None),
    is_sample: bool = Form(False),
    auto_organize: bool = Form(True),
    verify: bool = Form(False),
    db: Session = Depends(get_db),
) -> CurriculumDocument:
    content = await file.read()
    if not content:
        raise HTTPException(400, "Empty file")
    path = save_upload(file.filename or "upload.bin", content)
    try:
        doc = import_document(
            db,
            file_path=path,
            title=title,
            subject_id=subject_id,
            book_title=book_title,
            edition=edition,
            publication_year=publication_year,
            source=source,
            is_sample=is_sample,
            auto_organize=auto_organize,
            verify=verify,
        )
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(400, f"Import failed: {exc}") from exc
    return doc


@router.post("/documents/{document_id}/verify", response_model=DocumentOut)
def verify_curriculum_document(
    document_id: int,
    payload: DocumentVerifyRequest,
    db: Session = Depends(get_db),
) -> CurriculumDocument:
    try:
        return verify_document(db, document_id, notes=payload.admin_notes)
    except ValueError as exc:
        raise HTTPException(404, str(exc)) from exc
