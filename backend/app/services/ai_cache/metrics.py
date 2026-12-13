"""In-process cache metrics (aggregate only — no prompts)."""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from typing import Any


@dataclass
class CacheMetrics:
    total_ai_requests: int = 0
    cache_hits: int = 0
    cache_misses: int = 0
    ai_generations: int = 0
    coalesced_waits: int = 0
    lock_acquisition_failures: int = 0
    cache_read_failures: int = 0
    cache_write_failures: int = 0
    duplicate_prevented: int = 0
    input_tokens_saved: int = 0
    output_tokens_saved: int = 0
    lookup_latency_ms_total: float = 0.0
    lookup_count: int = 0
    generation_latency_ms_total: float = 0.0
    generation_count: int = 0

    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    def record_lookup(self, elapsed_ms: float) -> None:
        with self._lock:
            self.lookup_count += 1
            self.lookup_latency_ms_total += elapsed_ms

    def record_hit(self, input_tokens: int, output_tokens: int) -> None:
        with self._lock:
            self.cache_hits += 1
            self.input_tokens_saved += input_tokens
            self.output_tokens_saved += output_tokens

    def record_miss(self) -> None:
        with self._lock:
            self.cache_misses += 1

    def record_generation(self, elapsed_ms: float) -> None:
        with self._lock:
            self.ai_generations += 1
            self.generation_count += 1
            self.generation_latency_ms_total += elapsed_ms

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            lookups = self.lookup_count or 1
            gens = self.generation_count or 1
            total = self.cache_hits + self.cache_misses
            hit_ratio = (self.cache_hits / total) if total else 0.0
            return {
                "total_ai_requests": self.total_ai_requests,
                "cache_hits": self.cache_hits,
                "cache_misses": self.cache_misses,
                "cache_hit_ratio": round(hit_ratio, 4),
                "ai_generations": self.ai_generations,
                "duplicate_requests_prevented": self.duplicate_prevented,
                "coalesced_waits": self.coalesced_waits,
                "lock_acquisition_failures": self.lock_acquisition_failures,
                "cache_read_failures": self.cache_read_failures,
                "cache_write_failures": self.cache_write_failures,
                "avg_cache_lookup_ms": round(self.lookup_latency_ms_total / lookups, 3),
                "avg_ai_generation_ms": round(self.generation_latency_ms_total / gens, 3),
                "estimated_input_tokens_saved": self.input_tokens_saved,
                "estimated_output_tokens_saved": self.output_tokens_saved,
                "estimated_api_calls_saved": self.cache_hits + self.duplicate_prevented,
            }


_metrics = CacheMetrics()


def get_metrics() -> CacheMetrics:
    return _metrics


def reset_metrics() -> None:
    global _metrics
    _metrics = CacheMetrics()


class LookupTimer:
    def __enter__(self) -> LookupTimer:
        self._t0 = time.perf_counter()
        return self

    def __exit__(self, *_: object) -> None:
        get_metrics().record_lookup((time.perf_counter() - self._t0) * 1000)