from app.services.ai_cache.service import cache_health, clear_all_cache, clear_cache_for_curriculum, clear_cache_for_subject, get_or_generate
from app.services.ai_cache.types import CachePurpose, CacheLookupMeta, GenerationCacheSpec

__all__ = [
    "CacheLookupMeta",
    "CachePurpose",
    "GenerationCacheSpec",
    "cache_health",
    "clear_all_cache",
    "clear_cache_for_curriculum",
    "clear_cache_for_subject",
    "get_or_generate",
]