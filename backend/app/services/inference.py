"""Replaceable inference provider (NVIDIA Nemotron API + offline fallback)."""

from __future__ import annotations

import logging
from abc import ABC, abstractmethod
from typing import Any

import httpx

from app.config import get_settings
from app.schemas.common import AIStatus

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
                return "".join(parts).strip()
            return (content or "").strip()


class OfflineFallbackProvider(InferenceProvider):
    """Deterministic grounded helper used when Nemotron is unavailable.

    Does NOT invent curriculum facts. Only formats retrieved context or refuses.
    """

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
        if "CONTEXT:" in prompt:
            after = prompt.split("CONTEXT:", 1)[1]
            context = after.split("STUDENT:", 1)[0].strip() if "STUDENT:" in after else after.strip()
            if not context or context.lower() in {"none", "n/a", "(none)"}:
                return REFUSAL_MESSAGE
            student = ""
            if "STUDENT:" in prompt:
                student = prompt.split("STUDENT:", 1)[1].strip()[:280]
            return (
                "Based only on the approved Grade 10 materials provided:\n\n"
                f"{context[:1200]}\n\n"
                "Check: Can you restate the key idea in your own words?\n"
                "(AI model offline — configure NVIDIA Nemotron API for interactive Socratic tutoring.)"
                + (f"\n\nYou asked: {student}" if student else "")
            )
        return REFUSAL_MESSAGE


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
