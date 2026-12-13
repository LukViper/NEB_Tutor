"""In-process waiter coalescing (complements Redis distributed lock)."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field


@dataclass
class _Inflight:
    event: asyncio.Event = field(default_factory=asyncio.Event)
    result: tuple[str, bool] | None = None
    error: BaseException | None = None


_inflight: dict[str, _Inflight] = {}
_guard = asyncio.Lock()


async def register_waiter(digest: str) -> tuple[bool, _Inflight]:
    """Return (is_leader, inflight)."""
    async with _guard:
        existing = _inflight.get(digest)
        if existing is not None and not existing.event.is_set():
            return False, existing
        leader = _Inflight()
        _inflight[digest] = leader
        return True, leader


async def complete_leader(digest: str, inflight: _Inflight, result: tuple[str, bool] | None, error: BaseException | None) -> None:
    inflight.result = result
    inflight.error = error
    inflight.event.set()
    async with _guard:
        if _inflight.get(digest) is inflight:
            del _inflight[digest]


async def wait_on_follower(inflight: _Inflight, timeout: float) -> tuple[str, bool]:
    await asyncio.wait_for(inflight.event.wait(), timeout=timeout)
    if inflight.error is not None:
        raise inflight.error
    if inflight.result is None:
        raise RuntimeError("Coalesced generation finished without result")
    return inflight.result