# Progress Log

## Status: Core end-to-end workflow complete (2026-05-06)

Live smoke check:
- `GET /api/health` → ok
- `GET /api/ai/status` → Ollama disconnected (expected until installed)
- `POST /api/tutor/message` photosynthesis → grounded SAMPLE reply with sources
- Flutter `analyze`: no errors (info-only async context lints)
- Backend pytest: 11 passed

### Phase 1 — Foundation
- [x] Repository inspected (empty)
- [x] `plan.md` created
- [x] Backend scaffold + SQLite schema
- [x] API routers
- [x] Flutter UI foundation (7 screens + shell)
- [x] Subject/chapter/topic management

### Phase 2 — Curriculum
- [x] PDF/TXT ingestion
- [x] Chunking + metadata
- [x] Local FAISS + hash/MiniLM embeddings
- [x] Retrieval + source references + refusal policy

### Phase 3 — AI Tutor
- [x] Inference provider abstraction (Ollama + offline grounded fallback)
- [x] Socratic teaching phases
- [x] Grounded responses + conversation persistence

### Phase 4 — Exam Preparation
- [x] Answer evaluation (estimated marks)
- [x] Practice assessments (1E/2M/3H configurable)
- [x] Mistake tracking

### Phase 5 — Image Support
- [x] Camera / gallery (Flutter)
- [x] OCR pipeline (Tesseract when installed)
- [x] Correction + explain/evaluate flow

### Phase 6 — Student Memory
- [x] Topic progress statuses
- [x] Session resume via dashboard
- [x] Recommendations + weakness fields

### Phase 7 — Finalization
- [x] Backend tests: **11 passed**
- [x] Documentation (README, plan, progress)
- [ ] APK built on this machine (instructions provided; requires device/emulator)
- [ ] Ollama / Tesseract installed on host (documented; not pre-installed)

## Test results

```
cd backend && .venv/bin/pytest -q
# 11 passed
```

## Notes

- Started: 2026-05-06
- SAMPLE Science data is explicitly labelled — not official CDC content
- Live LLM requires Ollama + `qwen2.5:3b-instruct` (or configured model)
- Android cleartext HTTP enabled for local LAN backend during development
