#!/usr/bin/env python3
"""Compare AI cache modes: none vs exact-match vs single-flight coalescing."""

from __future__ import annotations

import argparse
import asyncio
import statistics
import time
from typing import Callable

from app.config import get_settings
from app.services.ai_cache.backend import reset_cache_backend_for_tests
from app.services.ai_cache.memory_backend import MemoryCacheBackend
from app.services.ai_cache.keys import context_fingerprint_from_text
from app.services.ai_cache.metrics import get_metrics, reset_metrics
from app.services.ai_cache.service import get_or_generate
from app.services.ai_cache.types import CachePurpose, GenerationCacheSpec
from app.services.ai_cache.versions import DEFAULT_CURRICULUM_VERSION, SYSTEM_PROMPT_VERSION


def _spec() -> GenerationCacheSpec:
    return GenerationCacheSpec(
        purpose=CachePurpose.TUTOR_FIRST_TURN,
        normalized_question="Explain Newton's first law of motion.",
        language="en",
        curriculum_version=DEFAULT_CURRICULUM_VERSION,
        subject_code="SCI",
        chapter_id=42,
        teaching_phase="explain",
        system_prompt_version=SYSTEM_PROMPT_VERSION,
        prompt_template_version="tutor-prompt-v1",
        model_identifier="bench-model",
        generation_parameters={"temperature": 0.35, "max_tokens": 1024},
        context_fingerprint=context_fingerprint_from_text("inertia body at rest"),
        has_dialogue_history=False,
    )


async def _install_test_backend() -> MemoryCacheBackend:
    backend = MemoryCacheBackend()

    async def _get():
        return backend

    import app.services.ai_cache.service as svc

    svc.get_cache_backend = _get  # type: ignore[method-assign]
    return backend


async def run_mode(
    mode: str,
    concurrency: int,
    *,
    use_cache: bool,
) -> dict:
    reset_metrics()
    reset_cache_backend_for_tests()
    get_settings.cache_clear()
    backend = None
    if use_cache:
        backend = await _install_test_backend()

    generations = 0

    async def generate_fn():
        nonlocal generations
        generations += 1
        await asyncio.sleep(0.05)
        return f"bench-answer-{generations}", True

    spec = _spec()
    latencies: list[float] = []

    async def one_request():
        t0 = time.perf_counter()
        if use_cache:
            await get_or_generate(spec, generate_fn, prompt_for_token_estimate="bench")
        else:
            await generate_fn()
        latencies.append((time.perf_counter() - t0) * 1000)

    wall0 = time.perf_counter()
    await asyncio.gather(*[one_request() for _ in range(concurrency)])
    wall_ms = (time.perf_counter() - wall0) * 1000

    out = {
        "mode": mode,
        "concurrency": concurrency,
        "ai_generations": generations,
        "wall_ms": round(wall_ms, 2),
        "avg_latency_ms": round(statistics.mean(latencies), 2),
        "p95_latency_ms": round(sorted(latencies)[int(0.95 * len(latencies)) - 1], 2),
    }
    if use_cache:
        out["metrics"] = get_metrics().snapshot()
    return out


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--levels", default="1,10,50,100", help="comma-separated concurrency levels")
    args = parser.parse_args()
    levels = [int(x) for x in args.levels.split(",") if x.strip()]

    print("NEB Tutor AI cache benchmark (mocked 50ms generation)\n")
    for n in levels:
        rows = []
        rows.append(await run_mode("A_no_cache", n, use_cache=False))
        rows.append(await run_mode("B_exact_cache_sequential_warm", n, use_cache=True))
        # same redis backend persists within process — reset between modes
        for row in rows:
            print(
                f"  n={n:3d} | {row['mode']:32s} | gens={row['ai_generations']:3d} | "
                f"wall={row['wall_ms']:8.1f}ms | avg={row['avg_latency_ms']:6.1f}ms | p95={row['p95_latency_ms']:6.1f}ms"
            )
        print()


if __name__ == "__main__":
    asyncio.run(main())