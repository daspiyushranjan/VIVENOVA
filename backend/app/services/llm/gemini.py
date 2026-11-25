from typing import List, Dict, Any, Optional, AsyncIterator
from google import genai
from google.genai import types
from app.config import settings
from app.services.llm.base import LLMProvider

class GeminiProvider(LLMProvider):
    def __init__(self, api_key: Optional[str] = None, model: Optional[str] = None):
        self.api_key = api_key or settings.GEMINI_API_KEY
        self.model = model or settings.GEMINI_MODEL
        if not self.api_key:
            self.client = None
        else:
            self.client = genai.Client(api_key=self.api_key)

    def _ensure_client(self):
        if not self.client:
            raise ValueError("GEMINI_API_KEY is not configured.")

    def generate_chat(
        self,
        messages: List[Dict[str, str]],
        system_instruction: Optional[str] = None
    ) -> str:
        self._ensure_client()
        contents = []
        for m in messages:
            contents.append(f"{m.get('role', 'user')}: {m.get('content', '')}")
        full_prompt = "\n".join(contents)

        config = types.GenerateContentConfig()
        if system_instruction:
            config.system_instruction = system_instruction

        response = self.client.models.generate_content(
            model=self.model,
            contents=full_prompt,
            config=config
        )
        return response.text or ""

    def generate_structured(
        self,
        prompt: str,
        response_schema: Any,
        system_instruction: Optional[str] = None
    ) -> Any:
        self._ensure_client()
        config = types.GenerateContentConfig(
            response_mime_type="application/json",
            response_schema=response_schema
        )
        if system_instruction:
            config.system_instruction = system_instruction

        response = self.client.models.generate_content(
            model=self.model,
            contents=prompt,
            config=config
        )
        return response.parsed or response.text

    def embed_text(self, text: str) -> List[float]:
        self._ensure_client()
        response = self.client.models.embed_content(
            model="text-embedding-004",
            contents=text
        )
        if response.embedding:
            return response.embedding.values
        return []

    async def stream_chat(
        self,
        messages: List[Dict[str, str]],
        system_instruction: Optional[str] = None
    ) -> AsyncIterator[str]:
        self._ensure_client()
        contents = []
        for m in messages:
            contents.append(f"{m.get('role', 'user')}: {m.get('content', '')}")
        full_prompt = "\n".join(contents)

        config = types.GenerateContentConfig()
        if system_instruction:
            config.system_instruction = system_instruction

        for chunk in self.client.models.generate_content_stream(
            model=self.model,
            contents=full_prompt,
            config=config
        ):
            if chunk.text:
                yield chunk.text
