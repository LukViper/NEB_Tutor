# NEB Grade 10 AI Tutor

Curriculum-restricted personal AI tutor for Nepal’s NEB Grade 10 (SEE).  
Teaches from **approved imported materials only**, trains exam answer writing, tracks progress in SQLite, and uses **NVIDIA Nemotron** (free trial API) for tutoring.

## Stack

| Layer | Tech |
|-------|------|
| Android app | Flutter |
| Backend | Python FastAPI |
| Database | SQLite |
| Retrieval | FAISS + local/hash embeddings (optional `sentence-transformers`) |
| LLM | NVIDIA Nemotron API (`integrate.api.nvidia.com`) |
| OCR | Tesseract + OpenCV preprocess |

## Quick start

### 1. Backend

```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
mkdir -p data/uploads data/faiss data/backups
uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload
```

API docs: http://127.0.0.1:8000/docs  
Health: http://127.0.0.1:8000/api/health

On first start the API seeds **clearly labelled SAMPLE** Science content (not official CDC text).

### 2. NVIDIA Nemotron API

1. Create a free API key at https://build.nvidia.com/settings  
2. Put it in `backend/.env`:

```bash
NVIDIA_API_KEY=nvapi-...
INFERENCE_BASE_URL=https://integrate.api.nvidia.com/v1
INFERENCE_MODEL=nvidia/nemotron-3.5-lightning-30b-a3b
# Optional stronger model:
# INFERENCE_MODEL=nvidia/nemotron-3.5-lightning-30b-a3b
```

Check status: `GET /api/ai/status`

Without a key, the app still serves textbooks, progress, and grounded template replies that refuse unsupported claims.

### 3. Optional better embeddings

```bash
pip install sentence-transformers
# in .env:
# EMBEDDING_MODEL=sentence-transformers/all-MiniLM-L6-v2
```

Without this package the backend uses deterministic lexical hash embeddings (fine for SAMPLE data / tests; install MiniLM for production retrieval quality).

### 4. OCR (optional)

```bash
sudo dnf install tesseract tesseract-langpack-eng tesseract-langpack-nep
# or: sudo apt install tesseract-ocr tesseract-ocr-eng tesseract-ocr-nep
```

Handwriting / math OCR may be imperfect. The Scan screen always asks the student to confirm/correct extracted text.

### 5. Flutter Android app

```bash
cd mobile
flutter pub get
# Emulator (maps host loopback):
flutter run --dart-define=API_BASE_URL=http://10.0.2.2:8000
# Physical device — use your laptop LAN IP:
flutter run --dart-define=API_BASE_URL=http://192.168.x.x:8000
```

Or set the API URL in **Settings** inside the app.

### 6. Build APK

```bash
cd mobile
flutter build apk --release --dart-define=API_BASE_URL=http://192.168.x.x:8000
# Output: build/app/outputs/flutter-apk/app-release.apk
```

## Import official textbooks

1. Download Grade 10 materials from CDC:
   - https://moecdc.gov.np/
   - Catalogue: https://lib.moecdc.gov.np/catalog/opac_css/index.php?id=20&lvl=etagere_see
2. Open the app → **Settings** → **Import textbook / notes** (or `POST /api/documents/import`).
3. Fill **title, book title, edition, publication year, source**.
4. Click **Verify** after review (`POST /api/documents/{id}/verify`).
5. Only **verified** documents are used as educational evidence.

Do not assume every online PDF is the current edition. Store edition/year/source for every import.

## App screens

1. **Home** — continue learning, weak topics, scores, AI connection banner  
2. **Subjects** — chapters/topics + open tutor or practice  
3. **Tutor** — Socratic, curriculum-grounded chat with source citations  
4. **Practice** — configurable 1 easy / 2 medium / 3 hard assessment  
5. **Progress** — topic status, assessment history  
6. **Scan** — camera/gallery OCR → confirm → explain/evaluate  
7. **Settings** — language, theme, API URL, document admin, backup  

## Definition-of-done workflows

| Workflow | How |
|----------|-----|
| Import textbook | Settings import or `/api/documents/import` |
| Organize subject/chapter/topic | Auto chapter detection + admin APIs |
| Ask grounded question | Tutor tab / `/api/tutor/message` |
| Follow-up checks | Socratic phases in tutor engine |
| Exam feedback | Practice submit / `/api/assessments/questions/{id}/answer` |
| 6-question assessment | Practice start |
| Persist in SQLite | Automatic |
| Resume after reopen | Home → Continue learning |
| OCR + correct | Scan tab |
| AI offline still usable | Progress + subjects + documents remain via backend |

## Tests

```bash
cd backend
source .venv/bin/activate
pytest -q
```

## Project layout

```
NEB_teacher/
├── plan.md
├── progress.md
├── README.md
├── backend/          # FastAPI + SQLite + RAG + tutor
└── mobile/           # Flutter Android app
```

## Honest limitations

- SAMPLE curriculum is **not** official CDC text — replace with verified imports.
- Without `NVIDIA_API_KEY`, tutoring uses grounded templates (no invented facts) but is less interactive.
- Hash embeddings are weaker than MiniLM; install `sentence-transformers` for better RAG.
- OCR quality depends on Tesseract install and image clarity.
- AI marks are **estimated practice scores**, never official NEB marks.
