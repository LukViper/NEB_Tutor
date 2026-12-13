"""Replaceable inference provider (NVIDIA Nemotron API + offline fallback)."""

from __future__ import annotations

import logging
from abc import ABC, abstractmethod
from typing import Any

import httpx

from app.config import get_settings
from app.schemas.common import AIStatus
from app.services.ai_cache.service import get_or_generate
from app.services.ai_cache.types import CacheLookupMeta, GenerationCacheSpec

logger = logging.getLogger(__name__)


REFUSAL_MESSAGE = (
    "I couldn't verify this from the approved Grade 10 study materials. "
    "Please check with your teacher or provide the relevant textbook page."
)


class InferenceProvider(ABC):
    @abstractmethod
    async def is_available(self) -> AIStatus: ...

    @abstractmethod
    async def generate(
        self,
        prompt: str,
        system: str | None = None,
        temperature: float = 0.3,
        max_tokens: int = 1024,
    ) -> str: ...


class NemotronProvider(InferenceProvider):
    """NVIDIA Build / NIM OpenAI-compatible chat completions (Nemotron)."""

    def __init__(
        self,
        base_url: str | None = None,
        model: str | None = None,
        api_key: str | None = None,
    ) -> None:
        settings = get_settings()
        self.base_url = (base_url or settings.inference_base_url).rstrip("/")
        self.model = model or settings.inference_model
        self.api_key = (api_key if api_key is not None else settings.nvidia_api_key).strip()
        self.timeout = settings.inference_timeout_seconds

    def _headers(self) -> dict[str, str]:
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json",
        }
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        return headers

    async def is_available(self) -> AIStatus:
        if not self.api_key:
            return AIStatus(
                connected=False,
                provider="nemotron",
                base_url=self.base_url,
                model=self.model,
                detail="Set NVIDIA_API_KEY in backend/.env (https://build.nvidia.com/settings)",
            )
        try:
            # Lightweight probe — models list if exposed; otherwise a tiny chat call is too expensive.
            async with httpx.AsyncClient(timeout=12.0) as client:
                resp = await client.get(f"{self.base_url}/models", headers=self._headers())
                if resp.status_code in {401, 403}:
                    return AIStatus(
                        connected=False,
                        provider="nemotron",
                        base_url=self.base_url,
                        model=self.model,
                        detail=f"Auth failed (HTTP {resp.status_code}). Check NVIDIA_API_KEY.",
                    )
                if resp.status_code == 200:
                    return AIStatus(
                        connected=True,
                        provider="nemotron",
                        base_url=self.base_url,
                        model=self.model,
                        detail="ok",
                    )
                # Some gateways hide /models; treat other 2xx/404 with valid key as usable.
                if resp.status_code == 404:
                    return AIStatus(
                        connected=True,
                        provider="nemotron",
                        base_url=self.base_url,
                        model=self.model,
                        detail="ok (models endpoint unavailable)",
                    )
                return AIStatus(
                    connected=False,
                    provider="nemotron",
                    base_url=self.base_url,
                    model=self.model,
                    detail=f"HTTP {resp.status_code}: {resp.text[:200]}",
                )
        except Exception as exc:  # noqa: BLE001
            return AIStatus(
                connected=False,
                provider="nemotron",
                base_url=self.base_url,
                model=self.model,
                detail=str(exc),
            )

    async def generate(
        self,
        prompt: str,
        system: str | None = None,
        temperature: float = 0.3,
        max_tokens: int = 1024,
    ) -> str:
        if not self.api_key:
            raise RuntimeError("NVIDIA_API_KEY is not set")

        messages: list[dict[str, str]] = []
        if system:
            messages.append({"role": "system", "content": system})
        messages.append({"role": "user", "content": prompt})

        payload: dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "temperature": temperature,
            "top_p": 0.95,
            "max_tokens": max_tokens,
            "stream": False,
            # Prefer direct answers for tutoring (skip long chain-of-thought when supported).
            "chat_template_kwargs": {"enable_thinking": False},
        }

        async with httpx.AsyncClient(timeout=self.timeout) as client:
            resp = await client.post(
                f"{self.base_url}/chat/completions",
                headers=self._headers(),
                json=payload,
            )
            resp.raise_for_status()
            data = resp.json()
            choices = data.get("choices") or []
            if not choices:
                return ""
            message = choices[0].get("message") or {}
            content = message.get("content")
            if isinstance(content, list):
                parts = []
                for part in content:
                    if isinstance(part, dict) and part.get("type") == "text":
                        parts.append(part.get("text") or "")
                    elif isinstance(part, str):
                        parts.append(part)
                text = "".join(parts).strip()
            else:
                text = (content or "").strip()
            # Some Nemotron variants put the answer in reasoning_content when content is empty.
            if not text:
                reasoning = message.get("reasoning_content")
                if isinstance(reasoning, str):
                    text = reasoning.strip()
            return text


class OfflineFallbackProvider(InferenceProvider):
    """Simple mentor-style helper when Nemotron is unavailable."""

    async def is_available(self) -> AIStatus:
        settings = get_settings()
        return AIStatus(
            connected=False,
            provider="offline",
            base_url=settings.inference_base_url,
            model=settings.inference_model,
            detail="Offline template mode — set NVIDIA_API_KEY for full tutoring",
        )

    async def generate(
        self,
        prompt: str,
        system: str | None = None,
        temperature: float = 0.3,
        max_tokens: int = 1024,
    ) -> str:
        student = ""
        if "STUDENT:" in prompt:
            student = prompt.split("STUDENT:", 1)[1].strip()[:280]
        context = ""
        for marker in ("CONTEXT (textbook excerpts", "CONTEXT (approved", "CONTEXT:"):
            if marker in prompt:
                after = prompt.split(marker, 1)[1]
                context = after.split("RECENT_DIALOGUE:", 1)[0].strip() if "RECENT_DIALOGUE:" in after else after
                context = context.split("STUDENT:", 1)[0].strip()
                break
        thin = (not context) or context.lower().startswith("(no textbook") or context.lower() in {
            "none",
            "n/a",
            "(none)",
        }
        if thin:
            return (
                "I'm here as your Grade 10 mentor. "
                f"You asked: {student or 'about this topic'}.\n\n"
                "The live AI model is offline right now, so I can't give a full interactive explanation. "
                "Please try again in a moment, or ask your teacher to confirm the details.\n\n"
                "Meanwhile: break the question into definition → key points → one example — that SEE pattern always helps."
            )
        return (
            "Here's what your textbook notes say about this:\n\n"
            f"{context[:1200]}\n\n"
            "Try restating the key idea in your own words — I'm here to check you.\n"
            "(Live mentor model offline — set NVIDIA_API_KEY for fuller chat.)"
            + (f"\n\nYou asked: {student}" if student else "")
        )


class InferenceRouter:
    """Tries primary provider; falls back to offline grounded templates."""

    def __init__(self) -> None:
        self.primary = NemotronProvider()
        self.fallback = OfflineFallbackProvider()

    async def status(self) -> AIStatus:
        return await self.primary.is_available()

    async def generate(
        self,
        prompt: str,
        system: str | None = None,
        temperature: float = 0.3,
        max_tokens: int = 1024,
        allow_offline: bool = True,
    ) -> tuple[str, bool]:
        """Returns (text, used_live_model)."""
        status = await self.primary.is_available()
        if status.connected:
            try:
                text = await self.primary.generate(prompt, system, temperature, max_tokens)
                return text, True
            except Exception as exc:  # noqa: BLE001
                logger.warning("Primary inference failed: %s", exc)
                if not allow_offline:
                    raise
        if allow_offline:
            text = await self.fallback.generate(prompt, system, temperature, max_tokens)
            return text, False
        raise RuntimeError("Inference unavailable")

    async def generate_cached(
        self,
        spec: GenerationCacheSpec,
        prompt: str,
        system: str | None = None,
        temperature: float = 0.3,
        max_tokens: int = 1024,
        allow_offline: bool = True,
    ) -> tuple[str, bool, CacheLookupMeta]:
        async def _run() -> tuple[str, bool]:
            return await self.generate(
                prompt,
                system=system,
                temperature=temperature,
                max_tokens=max_tokens,
                allow_offline=allow_offline,
            )

        return await get_or_generate(spec, _run, prompt_for_token_estimate=(system or "") + prompt)


_router: InferenceRouter | None = None


def get_inference() -> InferenceRouter:
    global _router
    if _router is None:
        _router = InferenceRouter()
    return _router


def reset_inference() -> None:
    """Clear cached router (useful after env/config changes)."""
    global _router
    _router = None
