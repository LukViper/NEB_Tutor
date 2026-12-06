# NEB Grade 10 AI Tutor — Architecture Plan

## Goal

Curriculum-restricted personal AI tutor for Nepal NEB Grade 10 (SEE). Free to develop and operate: no paid AI APIs.

## Stack

| Layer | Choice | Rationale |
|-------|--------|-----------|
| Mobile | Flutter (Android-first) | Available SDK; single codebase; camera/OCR plugins |
| Backend | Python 3 + FastAPI | Fast, typed, easy local AI integration |
| Database | SQLite + Alembic migrations | Zero-cost, file-backed, backup-friendly |
| Vector store | FAISS + local embeddings (`sentence-transformers`) | Free, local, reliable on 16GB RAM |
| LLM | NVIDIA Nemotron API via replaceable `InferenceProvider` | Free trial key from build.nvidia.com |
| Embeddings | `all-MiniLM-L6-v2` (local) | Small, fast, free |
| PDF | `pypdf` | Free text extraction |
| OCR | Tesseract (`pytesseract`) + OpenCV preprocess | Free, local |
| Config | `.env` / environment variables | No hardcoded secrets |

## Inference modes

1. **Development / production**: NVIDIA Nemotron (`https://integrate.api.nvidia.com/v1`)
2. **Runtime**: Configurable `INFERENCE_BASE_URL`
3. **Future**: On-device (abstracted; not required for MVP)

App remains usable offline for textbooks + progress when AI is disconnected.

## Repository layout

```
NEB_teacher/
├── plan.md
├── progress.md
├── README.md
├── backend/
│   ├── requirements.txt
│   ├── .env.example
│   ├── alembic/
│   ├── app/
│   │   ├── main.py
│   │   ├── config.py
│   │   ├── db/
│   │   ├── models/
│   │   ├── schemas/
│   │   ├── api/routers/
│   │   └── services/   # RAG, tutor, OCR, evaluation, curriculum
│   ├── tests/
│   └── sample_data/
└── mobile/             # Flutter app
```

## Data model (core)

Students, Subjects, Chapters, Topics, CurriculumDocuments, DocumentChunks,
LearningSessions, ConversationMessages, TopicProgress, Assessments,
Questions, StudentAnswers, EvaluationResults, MistakeRecords, ModelConfig.

Topic statuses: `not_started` | `learning` | `practicing` | `needs_improvement` | `completed` | `mastered`

Document verification: `verified` | `pending` | `missing`

## RAG pipeline

PDF import → extract → segment → chunk (+ metadata) → embed → FAISS → retrieve → grounded prompt → response + citations.

Refuse when retrieval insufficient (curriculum restriction policy).

## Teaching engine

Socratic sequence: Understand → Explain → Check → Exam prep → Practice (configurable 1E/2M/3H default).

## Marking engine

Estimated scores only; textbook-grounded feedback; model answers; never claim official NEB marks.

## Phases

1. Foundation — DB, API, Flutter shell, subjects/chapters/topics
2. Curriculum — PDF ingest, embeddings, retrieval
3. AI Tutor — Ollama, Socratic, grounded chat
4. Exam prep — evaluation, practice assessments
5. Image/OCR — camera, gallery, correction
6. Memory — progress, resume, recommendations
7. Polish — tests, docs, APK build notes

## Hardware notes (dev laptop)

Intel i5-11260H, RTX 2050 4GB, 16GB RAM, Fedora. Prefer Qwen2.5 3B Instruct quantized; CPU offload via Ollama if VRAM tight.

## Honest limitations

- Handwriting / math OCR imperfect; always show extract for confirmation.
- Sample curriculum data is labelled SAMPLE — not official CDC text.
- Official textbooks must be imported by the administrator (copyright).
- On-device inference is future work; laptop must be reachable for AI in dev mode.
