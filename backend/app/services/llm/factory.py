from app.services.llm.base import LLMProvider
from app.services.llm.gemini import GeminiProvider

_provider_instance: LLMProvider | None = None

def get_llm_provider() -> LLMProvider:
    global _provider_instance
    if _provider_instance is None:
        _provider_instance = GeminiProvider()
    return _provider_instance

def set_llm_provider(provider: Optional[LLMProvider]) -> None:
    """Override the singleton LLM provider (primarily for testing with FakeLLMProvider)."""
    global _provider_instance
    _provider_instance = provider
