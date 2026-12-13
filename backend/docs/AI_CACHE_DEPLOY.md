# AI response cache — deployment

## Overview

Shared Redis cache reduces duplicate NVIDIA Nemotron calls for **first-turn tutor** questions and **chapter practice question** generation. Evaluations and multi-turn chat bypass the cache.

## Enable in production (Render)

1. Provision Redis-compatible storage:
   - [Render Key Value](https://render.com/docs/key-value) (Valkey 8) — recommended on the same workspace; use the **internal** URL from the API service.
   - [Upstash Redis](https://upstash.com/) — serverless; set `REDIS_URL` to the TLS URL.
2. On **neb-tutor-api**, set environment variables (see `backend/.env.example`).
3. Deploy. `GET /api/health` should show `ai_cache.available: true`.
4. Monitor `GET /api/admin/cache/stats` (requires `ADMIN_PASSWORD`).

**Cost:** Render Key Value and Upstash are paid products; budget roughly $7–15/mo for small traffic (check current pricing).

## Work without Redis

Leave `REDIS_URL` empty. The API calls Nemotron directly; no errors.

## Rollback

- Set `AI_CACHE_ENABLED=false` and redeploy, or
- Remove `REDIS_URL`, or
- `POST /api/admin/cache/clear` then bump `AI_CACHE_VERSION`.

## Local development

```bash
docker compose up redis
export REDIS_URL=redis://localhost:6379/0
cd backend && uvicorn app.main:app --reload
```

## Benchmark

```bash
cd backend
PYTHONPATH=. python scripts/benchmark_ai_cache.py
```