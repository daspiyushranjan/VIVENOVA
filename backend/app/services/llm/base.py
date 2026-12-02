from abc import ABC, abstractmethod
from typing import List, Dict, Any, Optional, AsyncIterator

class LLMProvider(ABC):
    @abstractmethod
    def generate_chat(
        self,
        messages: List[Dict[str, str]],
        system_instruction: Optional[str] = None
    ) -> str:
        """Generate response given a list of chat messages."""
        pass

    @abstractmethod
    def generate_structured(
        self,
        prompt: str,
        response_schema: Any,
        system_instruction: Optional[str] = None
    ) -> Any:
        """Generate structured response adhering to Pydantic/JSON schema."""
        pass

    @abstractmethod
    def embed_text(self, text: str) -> List[float]:
        """Generate embedding vector for text."""
        pass

    @abstractmethod
    def embed_batch(self, texts: List[str]) -> List[List[float]]:
        """Generate embedding vectors for a batch of texts."""
        pass

    @abstractmethod
    async def stream_chat(
        self,
        messages: List[Dict[str, str]],
        system_instruction: Optional[str] = None
    ) -> AsyncIterator[str]:
        """Stream response tokens for real-time chat."""
        pass

    def generate_agent_content(
        self,
        contents: Any,
        config: Any
    ) -> Any:
        """Execute one multi-turn agent model step with optional function calling."""
        raise NotImplementedError("generate_agent_content not implemented for this provider.")
