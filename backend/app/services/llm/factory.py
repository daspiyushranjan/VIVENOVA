from app.services.llm.base import LLMProvider
from app.services.llm.gemini import GeminiProvider

_provider_instance: LLMProvider | None = None

def get_llm_provider() -> LLMProvider:
    global _provider_instance
    if _provider_instance is None:
        _provider_instance = GeminiProvider()
    return _provider_instance
