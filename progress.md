# AI Cache — Progress

## Done

- [x] Backend audit and `plan.md`
- [x] Config env vars (`REDIS_URL`, `AI_CACHE_*`)
- [x] `app/services/ai_cache/` module (keys, policy, Redis, single-flight, metrics)
- [x] `InferenceRouter.generate_cached`
- [x] Tutor first-turn + practice question integration
- [x] Evaluations remain uncached (direct `generate`)
- [x] Admin cache API (`/api/admin/cache/*`)
- [x] Health includes cache summary
- [x] Tests `tests/test_ai_cache.py` (10 passed locally)
- [x] Benchmark `scripts/benchmark_ai_cache.py`
- [x] `docker-compose.yml`, `backend/docs/AI_CACHE_DEPLOY.md`, `.env.example`, `render.yaml` hooks
- [x] Core tests adjusted for SAMPLE subject API filter + retrieval `db=` session

## Tests (local)

| Suite | Result |
|-------|--------|
| `tests/test_ai_cache.py` | 10 passed |
| Full `tests/` | run `PYTHONPATH=. pytest tests/` in backend venv |

## Benchmark (mocked 50ms generation)

| Concurrency | Mode | AI generations |
|-------------|------|----------------|
| 1 | no cache | 1 |
| 1 | cache | 1 |
| 10 | no cache | 10 |
| 10 | cache + coalesce | 1 |
| 100 | no cache | 100 |
| 100 | cache + coalesce | 1 |

## Outstanding

- Operator: set `REDIS_URL` on Render (Key Value / Upstash)
- Optional: admin HTML panel section for cache stats

## Issues

- PyPI install may timeout in some CI/sandbox environments; use project venv on dev machines.