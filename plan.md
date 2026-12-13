# AI Response Caching — Implementation Plan

## Audit summary (backend)

| Area | Finding |
|------|---------|
| Framework | FastAPI (`app/main.py`), SQLite via SQLAlchemy |
| AI entry | `InferenceRouter.generate()` in `app/services/inference.py` — NVIDIA Nemotron (OpenAI-compatible) + offline fallback |
| AI call sites | `tutor.py` (mentor chat, optional retry), `evaluation.py` (answer grading JSON, chapter practice question JSON) |
| Streaming | None — all completions are non-streaming (`stream: false`) |
| Tutor | RAG context + `RECENT_DIALOGUE`; greetings bypass AI |
| Personalization | Evaluations include student answer; tutor follow-ups use dialogue history |
| Admin | HTTP Basic on `/api/admin/*` when `ADMIN_PASSWORD` set |
| Deploy | Render web service (`render.yaml`), optional Vercel Blob persistence; no Redis today |
| Tests | `pytest` + `conftest.py` isolated SQLite/FAISS |

## Architectural decisions

1. **Central cache service** (`app/services/ai_cache/`) — not a rewrite of tutor/evaluation; callers pass a `GenerationCacheSpec` and a coroutine for the actual generation.
2. **Wire point** — `InferenceRouter.generate_cached()` delegates to `AICacheService` which wraps existing `generate()`.
3. **Redis required for shared cache** — if `REDIS_URL` is unset or Redis errors, fall back to direct AI (no fabricated cache, no process-local shared dict in production).
4. **Cache key** — canonical JSON → SHA-256; includes grade, curriculum version, scope (subject/chapter/topic), normalized question or deterministic operation id, language, phase/style, prompt versions, model id, generation params, and **RAG context fingerprint** so identical scope+question shares entries only when grounding matches.
5. **Eligibility (explicit policy)**  
   - **Allow**: first-turn tutor questions (no prior session messages), chapter practice question generation (deterministic config + chapter context).  
   - **Deny**: evaluations, conversation continuation, retry-specific prompts treated as separate keys (still cacheable per exact prompt if first-turn retry path — rare).
6. **Single-flight** — Redis `SET key token NX EX` + poll cache with backoff; release via Lua compare-and-del; local asyncio waiters on same process coalesced via `asyncio.Event` map.
7. **TTL** — policy module + env defaults; global `AI_CACHE_VERSION` for prompt/curriculum invalidation.
8. **Observability** — in-process metrics struct; exposed on `/api/admin/cache/*` (no prompt bodies).
9. **Tests** — `fakeredis` for integration-style tests; mock generation counters for coalescing.

## Module layout

```
app/services/ai_cache/
  types.py       # GenerationCacheSpec, CachePurpose
  normalize.py   # question normalization (NFKC, whitespace)
  policy.py      # eligibility + TTL
  keys.py        # canonical payload + sha256
  metrics.py     # counters + latency hooks
  backend.py     # Redis backend (optional)
  coalesce.py    # single-flight orchestration
  service.py     # get_or_generate public API
```

## Rollout

1. Config + Redis backend + metrics — **done**
2. Keys, policy, service + inference hook — **done**
3. Tutor + practice integration (eval bypass) — **done**
4. Admin endpoints + health — **done**
5. Tests + benchmark script — **done**
6. `docker-compose.yml`, `.env.example`, `render.yaml` comments, deploy doc — **done**

## Production Redis options (Render)

- **Render Key Value** (Valkey 8): paid, persistent, private network — recommended for multi-instance API.  
- **Upstash Redis**: serverless, per-request pricing (~free tier limits).  
- **Self-hosted Redis** on another VPS: operational cost only.  

Free Render web tier has **no** bundled Redis; caching stays off until `REDIS_URL` is set.

## Rollback

- Set `AI_CACHE_ENABLED=false` or remove `REDIS_URL` → immediate bypass.  
- Clear keys via admin API if bad entries shipped.  
- Bump `AI_CACHE_VERSION` to invalidate without flush.