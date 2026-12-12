# How NEB Grade 10 AI Tutor Is Made

This document explains the full system: what each part does, how data flows, and how the pieces fit together.

---

## 1. What this product is

**NEB Tutor** is a Grade 10 (SEE) study app for Nepal. It does **not** answer from the open internet. It teaches from **official CDC Grade 10 textbooks** that ship with the project (plus optional SAMPLE seed data).

Students use a **Flutter Android app**. All intelligence runs on a **FastAPI backend** that:

1. Extracts and indexes textbook PDFs  
2. Retrieves the right chapter passages (RAG)  
3. Asks an LLM (NVIDIA Nemotron) to answer **only from those passages**  
4. Builds practice assessments from the same chapter text  
5. Tracks progress in SQLite  

Live API (Render): `https://neb-tutor-api.onrender.com`  
APK build output: `dist/NEB_Tutor_1.0.0.apk`

---

## 2. Repository layout

```
NEB_teacher/
├── backend/                 # FastAPI API + RAG + LLM + SQLite/FAISS
│   ├── app/
│   │   ├── main.py          # App startup, CORS, routers, CDC import thread
│   │   ├── config.py        # Settings from env (.env / Render)
│   │   ├── api/routers/     # HTTP endpoints
│   │   ├── models/          # SQLAlchemy tables
│   │   ├── schemas/         # Pydantic request/response models
│   │   ├── db/              # Engine + session
│   │   └── services/        # Business logic (PDF, RAG, tutor, practice, OCR…)
│   ├── data/                # Runtime DB, FAISS index, uploads, backups
│   ├── requirements.txt
│   └── tests/
├── mobile/                  # Flutter Android (and optional web/linux) client
│   └── lib/
│       ├── main.dart
│       ├── config/          # API base URL via --dart-define
│       ├── services/        # HTTP client + app state
│       ├── screens/         # Home, Subjects, Tutor, Practice, Progress, Scan, Settings
│       └── theme/
├── curriculum/grade10/      # Bundled official CDC PDFs + MANIFEST.json
├── dist/                    # Built APK(s) for install
├── scripts/                 # Helper scripts
├── render.yaml              # Render web-service blueprint
├── README.md                # Quick start
└── HOW_IT_WORKS.md          # This file
```

---

## 3. High-level architecture

```
┌────────────────────┐         HTTPS/JSON          ┌──────────────────────────────┐
│  Flutter Android   │  ─────────────────────────► │  FastAPI (Render / local)     │
│  NEB Tutor app     │  ◄───────────────────────── │                              │
└────────────────────┘                             │  ┌────────┐  ┌─────────────┐ │
                                                   │  │ SQLite │  │ FAISS index │ │
                                                   │  └────────┘  └─────────────┘ │
                                                   │         ▲           ▲        │
                                                   │         │  ingest   │        │
                                                   │  ┌──────┴───────────┴─────┐  │
                                                   │  │ curriculum/grade10 PDFs│  │
                                                   │  └────────────────────────┘  │
                                                   │                │             │
                                                   │                ▼             │
                                                   │     NVIDIA Nemotron API      │
                                                   └──────────────────────────────┘
```

**Rule of the system:** the LLM never “knows” the curriculum by itself. Every tutoring/practice answer is grounded in retrieved textbook chunks. If retrieval fails, the API refuses or falls back carefully.

---

## 4. Backend: how it is built

### 4.1 Startup (`backend/app/main.py`)

On boot the API:

1. Creates data folders and initializes SQLite tables  
2. Ensures a default student exists  
3. Seeds **SAMPLE** Science shell content (labelled SAMPLE — not official CDC)  
4. Starts a **background thread** that imports bundled CDC PDFs from `curriculum/grade10/`  
5. Mounts routers under `/api/...`

On Render’s free plan the filesystem is **ephemeral**, so every deploy/restart re-imports PDFs into a fresh SQLite + FAISS store. Import takes roughly 1–2 minutes; subjects may show empty chapters until it finishes.

### 4.2 Data model (SQLite)

Core tables in `backend/app/models/entities.py`:

| Entity | Role |
|--------|------|
| `Student` | Profile, preferred language (`en` / `ne`) |
| `Subject` | e.g. SCI, MATH, ENG… |
| `Chapter` | Unit with `page_start` / `page_end` (**printed** textbook pages) |
| `Topic` | Usually one “— Overview” topic per chapter for practice hooks |
| `CurriculumDocument` | One imported book (title, edition, verified flag) |
| `DocumentChunk` | Page text slices with `chapter_id`, `page_number`, embedding id |
| `LearningSession` / `ConversationMessage` | Tutor chat history |
| `Assessment` / `Question` / `StudentAnswer` / `EvaluationResult` | Practice exams |
| `TopicProgress` / `MistakeRecord` | Progress tracking |

### 4.3 PDF → chapters → chunks (`pdf_text.py` + `curriculum.py`)

This is the hardest part of the project and the foundation for everything else.

1. **Extract pages** with PyMuPDF (`extract_pdf_pages`)  
2. **Preeti → Unicode** for Nepali CDC fonts (`nepali-converter` when available)  
3. **Detect chapters** from the book’s table of contents (`detect_chapters`)  
4. **Map English display titles** via `chapter_i18n.py` (CDC English names for Science, Social, Accounting, Math, …)  
5. **Fix printed-page vs PDF-page offset**  
   - TOC lists *printed* pages (what students see in the book)  
   - PDF extractors use *PDF indices* (cover/preface/TOC come first)  
   - `detect_pdf_page_offset` + known offsets (e.g. Math `+6`, Science `+4`) align them  
6. **Chunk** page text and store rows with **printed** `page_number`  
7. **Embed** chunks into FAISS (`embeddings.py`)  
8. Tag each chunk with `subject_id` / `chapter_id` using the printed page window  

Without the page-offset fix, Math “Ch 1: Sets” used to retrieve the book’s preface (“education objectives”) instead of Sets.

### 4.4 Retrieval / RAG (`rag.py`)

When a student asks a question:

1. Expand the query with bilingual glossary terms (`motion` → `गति`, `sets` → `समुच्चय`, …)  
2. Search FAISS with filters: topic → chapter → subject (never leave the locked subject)  
3. Lexical fallback if vectors miss  
4. **Filter to the chapter’s printed page window** (strict — no falling back to other units)  
5. DB page-window fallback for English questions against Nepali text  
6. Clean Preeti leftovers before showing excerpts (`clean_passage_text`)  

Grounding check (`is_grounding_sufficient`) decides whether the LLM is allowed to answer or must refuse.

### 4.5 Tutor (`tutor.py` + `tutor_routes.py`)

Flow:

1. Resolve subject / chapter / topic from the request  
2. Create or resume a `LearningSession`  
3. If greeting → short English/Nepali hello (language flag)  
4. Else retrieve passages (optionally narrow to `p.3` when the student asks for a page)  
5. Build a prompt with **CONTEXT = textbook only**  
6. Call NVIDIA Nemotron via `inference.py`  
7. Save student + tutor messages; return reply + source citations  

**Language:** default is **English**. Nepali replies only when `language=ne`. Textbook context may still be Nepali; the model is instructed to translate into English.

**Harness:** stay inside the assigned subject/chapter; cite `(Book, p.X)`; ask one short check question after explaining.

### 4.6 Practice assessments (`evaluation.py` + `assessment_routes.py`)

1. Student starts practice from a **chapter** (mobile Subjects → Practice)  
2. Backend pulls chapter passages inside the page window  
3. Tries LLM-generated SEE-style questions (JSON); repairs bad escapes when needed  
4. Falls back to passage-based question bank (not vague “Overview” templates)  
5. Skips garbled Preeti/exercise-banner snippets  
6. On answer submit: retrieve context again, score with LLM + keyword heuristics, store mistakes  

Config defaults: mix of easy / medium / hard with estimated marks (practice only, not official NEB marks).

### 4.7 Other services

| Service | Purpose |
|---------|---------|
| `inference.py` | NVIDIA OpenAI-compatible chat client; template fallback without API key |
| `embeddings.py` | FAISS vector store; MiniLM if installed, else hash embeddings |
| `ocr.py` | Tesseract + OpenCV preprocess for Scan screen |
| `progress.py` | Dashboard, topic status, default student |
| `backup.py` | DB/FAISS backup helpers |
| `chapter_i18n.py` | Official English chapter title maps |

### 4.8 Main API surface

| Prefix | Responsibility |
|--------|----------------|
| `/api/health`, `/api/ai/status` | Health + LLM connectivity |
| `/api/students` | Student profile / language |
| `/api/subjects`, documents, chapters | Curriculum browse + import/verify |
| `/api/tutor/message`, sessions | Chat + history |
| `/api/assessments` | Start practice, answer, complete |
| `/api/dashboard`, progress | Home screen data |
| `/api/ocr` | Scan → text → explain/evaluate |

Interactive docs locally: `http://127.0.0.1:8000/docs`

---

## 5. Mobile app: how it is built

### 5.1 Stack

- **Flutter** (Dart)  
- State: simple `ChangeNotifier` (`AppState`)  
- HTTP: thin `ApiClient` posting JSON to the backend  
- Persistence: `SharedPreferences` (theme, language, API URL, chat index)  

### 5.2 Screens (`mobile/lib/screens/`)

| Screen | What it does |
|--------|----------------|
| `home_screen.dart` | Continue learning, weak topics, AI banner |
| `subjects_screen.dart` | List subjects → chapters → open Tutor or Practice |
| `tutor_screen.dart` | Chapter-locked chat, New/Clear, history, citations |
| `practice_screen.dart` | Run assessment questions, submit answers |
| `progress_screen.dart` | Topic status + assessment history |
| `scan_screen.dart` | Camera/gallery OCR → confirm → send to API |
| `settings_screen.dart` | Language, dark mode, API base URL, import/admin |
| `shell_screen.dart` | Bottom navigation shell |

### 5.3 Talking to the backend

- Default emulator URL: `http://10.0.2.2:8000` (`AppConfig`)  
- Release APK points at the Render URL via:

  ```bash
  flutter build apk --release \
    --dart-define=API_BASE_URL=https://neb-tutor-api.onrender.com
  ```

- Settings can override the API base at runtime  
- Tutor sends `language: en|ne` from Settings → Preferred language  

### 5.4 UX constraints wired into the product

- Tutor is **subject/chapter locked** (banner + system message)  
- Practice starts from the **current chapter**, not a random sample topic  
- Answers should be **English by default**; Nepali only if chosen in Settings  

---

## 6. Curriculum packaging

`curriculum/grade10/` holds the official PDFs used in production import, described by `MANIFEST.json` (subject → primary file, sources, sizes).

Typical subjects imported:

- English, Nepali, Mathematics  
- Science and Technology  
- Social Studies  
- Optional Mathematics  
- Office Operations and Accounting  

English-scan PDFs with little extractable text are avoided when a Nepali CDC PDF + English title map works better.

---

## 7. Deployment

### Backend (Render)

`render.yaml` defines a free Python web service:

- Root: `backend/`  
- Start: `uvicorn app.main:app --host 0.0.0.0 --port $PORT`  
- Secret: `NVIDIA_API_KEY`  
- SQLite path under `./data/` (ephemeral on free tier)  

Push to `master` → Render auto-deploys → background CDC reimport.

### Android APK

```bash
cd mobile
flutter build apk --release \
  --dart-define=API_BASE_URL=https://neb-tutor-api.onrender.com
# copy to dist/
```

Install notes live in `dist/ANDROID_INSTALL.txt`.

---

## 8. End-to-end student journeys

### Tutor

1. Open Subjects → pick e.g. Math → Ch 1 Sets → Tutor  
2. App opens a session scoped to that chapter  
3. Student asks in English (or sends `p.3`)  
4. Backend retrieves Sets pages only → LLM explains in English → cites book pages  
5. Messages stored so History can reopen the chat  

### Practice

1. Same chapter → Practice  
2. Backend builds 6 SEE-style questions from chapter passages  
3. Student answers → estimated marks + feedback + sources  
4. Progress / mistakes update for Home  

### Scan (optional)

1. Photo of notes/homework  
2. OCR extracts text → student confirms  
3. Backend explains or evaluates using the same RAG harness  

---

## 9. Design decisions (why it is built this way)

| Decision | Why |
|----------|-----|
| Curriculum-locked RAG | Prevents hallucinations and off-syllabus teaching |
| Printed page numbers | Students cite the physical book; TOC uses printed pages |
| PDF page offset map | CDC PDFs have cover/TOC before page 1 |
| English replies by default | Most UI and SEE writing practice are English-facing; Nepali books are translated at answer time |
| Chapter practice, not topic “Overview” | Avoids empty meta questions like “Why is X — Overview important?” |
| Strict page windows | Stops Ch 7 Motion mixing with other Science units |
| Preeti cleanup | Nepali CDC fonts otherwise produce unreadable practice prompts |
| Sample + official import | App works offline/tests without CDC files; production uses real books |
| Ephemeral SQLite on free Render | Cheap hosting; tradeoff is reimport after every deploy |

---

## 10. Local development (short)

```bash
# Backend
cd backend
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env   # add NVIDIA_API_KEY
uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload

# Mobile (emulator)
cd mobile
flutter pub get
flutter run --dart-define=API_BASE_URL=http://10.0.2.2:8000
```

Put CDC PDFs under `curriculum/grade10/` (see `MANIFEST.json`). On startup the API will detect and import them.

---

## 11. Key files cheat sheet

| If you want to change… | Edit |
|------------------------|------|
| Boot / import-on-start | `backend/app/main.py` |
| PDF extract, TOC, page offset | `backend/app/services/pdf_text.py` |
| Import + chunking + reextract rules | `backend/app/services/curriculum.py` |
| English chapter names | `backend/app/services/chapter_i18n.py` |
| Retrieval / grounding / glossary | `backend/app/services/rag.py` |
| Tutor prompts & language | `backend/app/services/tutor.py` |
| Practice question generation | `backend/app/services/evaluation.py` |
| LLM client | `backend/app/services/inference.py` |
| Flutter API calls / language | `mobile/lib/services/app_state.dart` |
| Tutor UI | `mobile/lib/screens/tutor_screen.dart` |
| Practice UI | `mobile/lib/screens/practice_screen.dart` |
| Render deploy | `render.yaml` |

---

## 12. Mental model (one sentence)

**Ship CDC PDFs → extract & align chapters → embed chunks → retrieve only inside the open chapter → ask Nemotron to teach/test in English from that context → store chats and scores in SQLite → Flutter shows it on Android.**
