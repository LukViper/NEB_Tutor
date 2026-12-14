"""Pydantic schemas for API request/response models."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class ORMModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


# --- Students ---


class StudentCreate(BaseModel):
    name: str
    preferred_language: str = "en"
    grade: str = "10"
    learning_preferences: str | None = None
    username: str | None = None
    password: str | None = None


class StudentOut(ORMModel):
    id: int
    name: str
    username: str | None = None
    preferred_language: str
    grade: str
    learning_preferences: str | None
    created_at: datetime


# --- Curriculum structure ---


class TopicCreate(BaseModel):
    slug: str
    title_en: str
    title_ne: str | None = None
    learning_objectives: str | None = None
    definitions: str | None = None
    formulas: str | None = None
    examples: str | None = None
    textbook_page_refs: str | None = None
    content_status: str = "missing"
    sort_order: int = 0
    parent_topic_id: int | None = None


class RevisionQA(BaseModel):
    question: str
    answer: str = ""
    marks: float = 1.0
    kind: str = "written"
    type_label: str | None = None
    how_to_solve: list[str] = Field(default_factory=list)
    lose_marks: list[str] = Field(default_factory=list)
    ask_tutor_prompt: str | None = None


class RevisionPointCard(BaseModel):
    text: str
    ask_meaning: str
    ask_how_to_write: str


class RevisionQuestionType(BaseModel):
    marks: float
    label: str
    could_ask: str
    how_to_solve: list[str] = Field(default_factory=list)
    lose_marks: list[str] = Field(default_factory=list)


class RevisionWorkflow(BaseModel):
    title: str
    steps: list[str] = Field(default_factory=list)
    lose_marks: list[str] = Field(default_factory=list)


class RevisionNotesOut(BaseModel):
    subject_id: int | None = None
    subject_code: str
    subject_name: str
    chapter_id: int
    chapter_number: int
    chapter_title: str
    topic_id: int | None = None
    topic_title: str
    language: str = "en"
    source: str
    from_question_bank: bool = False
    exam_shape: str = ""
    topic_marks: float | None = None
    paper_total: float | None = None
    important_topics: list[str] = Field(default_factory=list)
    important_points: list[str] = Field(default_factory=list)
    point_cards: list[RevisionPointCard] = Field(default_factory=list)
    formulas: list[str] = Field(default_factory=list)
    question_types: list[RevisionQuestionType] = Field(default_factory=list)
    solution_workflow: RevisionWorkflow | None = None
    questions: list[RevisionQA] = Field(default_factory=list)
    tutor_hints: dict[str, str] = Field(default_factory=dict)
    empty_reason: str | None = None


class TopicOut(ORMModel):
    id: int
    chapter_id: int
    slug: str
    title_en: str
    title_ne: str | None
    learning_objectives: str | None
    definitions: str | None
    formulas: str | None
    examples: str | None
    textbook_page_refs: str | None
    content_status: str
    sort_order: int


class ChapterCreate(BaseModel):
    number: int
    title_en: str
    title_ne: str | None = None
    learning_objectives: str | None = None
    page_start: int | None = None
    page_end: int | None = None
    sort_order: int = 0
    topics: list[TopicCreate] = Field(default_factory=list)


class ChapterOut(ORMModel):
    id: int
    subject_id: int
    number: int
    title_en: str
    title_ne: str | None
    learning_objectives: str | None
    page_start: int | None
    page_end: int | None
    sort_order: int
    topics: list[TopicOut] = Field(default_factory=list)


class SubjectCreate(BaseModel):
    code: str
    name_en: str
    name_ne: str | None = None
    description: str | None = None
    sort_order: int = 0


class SubjectOut(ORMModel):
    id: int
    code: str
    name_en: str
    name_ne: str | None
    description: str | None
    sort_order: int
    is_active: bool
    chapters: list[ChapterOut] = Field(default_factory=list)


class SubjectSummary(ORMModel):
    id: int
    code: str
    name_en: str
    name_ne: str | None
    chapter_count: int = 0
    topic_count: int = 0
    completion_pct: float = 0.0


# --- Documents ---


class DocumentOut(ORMModel):
    id: int
    subject_id: int | None
    title: str
    book_title: str | None
    edition: str | None
    publication_year: int | None
    source: str | None
    file_path: str
    file_type: str
    verification_status: str
    is_sample: bool
    page_count: int | None
    imported_at: datetime
    verified_at: datetime | None


class DocumentVerifyRequest(BaseModel):
    verification_status: str = "verified"
    admin_notes: str | None = None


class DocumentOrganizeRequest(BaseModel):
    subject_id: int | None = None
    chapter_hints: list[dict[str, Any]] = Field(default_factory=list)


# --- Tutor ---


class SourceReference(BaseModel):
    document_id: int | None = None
    book_title: str | None = None
    edition: str | None = None
    page_number: int | None = None
    chapter_id: int | None = None
    topic_id: int | None = None
    excerpt: str | None = None
    score: float | None = None


class TutorMessageRequest(BaseModel):
    student_id: int
    message: str
    session_id: int | None = None
    subject_id: int | None = None
    chapter_id: int | None = None
    topic_id: int | None = None
    language: str = "en"


class TutorMessageResponse(BaseModel):
    session_id: int
    reply: str
    teaching_phase: str
    sources: list[SourceReference] = Field(default_factory=list)
    grounded: bool = True
    refusal: bool = False
    follow_up_question: str | None = None


class SessionOut(ORMModel):
    id: int
    student_id: int
    subject_id: int | None
    chapter_id: int | None
    topic_id: int | None
    teaching_phase: str
    title: str | None
    is_active: bool
    summary: str | None
    started_at: datetime
    last_interaction_at: datetime


class MessageOut(ORMModel):
    id: int
    session_id: int
    role: str
    content: str
    teaching_phase: str | None
    sources_json: str | None
    created_at: datetime


# --- Assessment / evaluation ---


class AssessmentConfig(BaseModel):
    easy: int = 2
    medium: int = 2
    hard: int = 1
    marks_easy: float = 1.0
    marks_medium: float = 2.0
    marks_hard: float = 4.0
    use_see_grid: bool = True


class AssessmentCreate(BaseModel):
    student_id: int
    topic_id: int | None = None
    chapter_id: int | None = None
    subject_id: int | None = None
    title: str | None = None
    config: AssessmentConfig = Field(default_factory=AssessmentConfig)


class QuestionOut(ORMModel):
    id: int
    assessment_id: int
    prompt: str
    difficulty: str
    max_marks: float
    sort_order: int


class AssessmentOut(ORMModel):
    id: int
    student_id: int
    topic_id: int | None
    title: str
    total_questions: int
    estimated_score: float | None
    max_score: float | None
    status: str
    questions: list[QuestionOut] = Field(default_factory=list)
    created_at: datetime


class AnswerSubmit(BaseModel):
    student_id: int
    answer_text: str


class EvaluationOut(BaseModel):
    estimated_score: float
    max_marks: float
    is_estimated: bool = True
    disclaimer: str = (
        "This is an AI-estimated score for practice only. "
        "It is not an official NEB mark."
    )
    correct_points: list[str] = Field(default_factory=list)
    missing_points: list[str] = Field(default_factory=list)
    incorrect_statements: list[str] = Field(default_factory=list)
    improvements: list[str] = Field(default_factory=list)
    model_answer: str | None = None
    model_answer_rationale: str | None = None
    sources: list[SourceReference] = Field(default_factory=list)


# --- Progress ---


class ProgressOut(ORMModel):
    id: int
    student_id: int
    topic_id: int
    subject_id: int | None
    chapter_id: int | None
    status: str
    understanding_score: float
    attempts: int
    weaknesses: str | None
    next_recommended_activity: str | None
    last_studied_at: datetime | None


class ProgressUpdate(BaseModel):
    status: str | None = None
    understanding_score: float | None = None
    weaknesses: str | None = None
    next_recommended_activity: str | None = None


class DashboardOut(BaseModel):
    student: StudentOut
    continue_learning: SessionOut | None = None
    subjects: list[SubjectSummary] = Field(default_factory=list)
    weak_topics: list[ProgressOut] = Field(default_factory=list)
    recent_scores: list[dict[str, Any]] = Field(default_factory=list)
    daily_recommendation: str | None = None
    ai_connected: bool = False
    ai_model: str | None = None


# --- OCR ---


class OCRResult(BaseModel):
    extracted_text: str
    confidence: float | None = None
    needs_confirmation: bool = True
    warning: str | None = None


class OCRConfirmRequest(BaseModel):
    student_id: int
    corrected_text: str
    action: str = "explain"  # explain | evaluate
    subject_id: int | None = None
    topic_id: int | None = None
    max_marks: float = 2.0


# --- System ---


class AIStatus(BaseModel):
    connected: bool
    provider: str
    base_url: str
    model: str
    detail: str | None = None


class BackupOut(BaseModel):
    backup_path: str
    created_at: datetime
    size_bytes: int
