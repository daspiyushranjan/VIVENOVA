import time
import logging
from typing import List, Dict, Any, Optional, AsyncIterator
from google import genai
from google.genai import types
from google.genai.errors import APIError, ServerError, ClientError
from app.config import settings
from app.services.llm.base import LLMProvider

logger = logging.getLogger("deskpilot.gemini")

class GeminiProvider(LLMProvider):
    def __init__(
        self,
        api_key: Optional[str] = None,
        model: Optional[str] = None,
        embed_model: Optional[str] = None
    ):
        self.api_key = api_key or settings.GEMINI_API_KEY
        self.model = model or settings.GEMINI_MODEL
        self.embed_model = embed_model or settings.GEMINI_EMBED_MODEL
        if not self.api_key:
            self.client = None
        else:
            self.client = genai.Client(api_key=self.api_key)

    def _ensure_client(self):
        if not self.client:
            raise ValueError("GEMINI_API_KEY is not configured.")

    def _call_with_retry(self, fn, *args, max_retries: int = 3, initial_delay: float = 0.8, **kwargs):
        delay = initial_delay
        last_err = None
        for attempt in range(max_retries):
            try:
                return fn(*args, **kwargs)
            except (ServerError, ClientError, APIError, Exception) as e:
                err_str = str(e).lower()
                last_err = e
                # Never retry invalid API key or auth errors
                if any(k in err_str for k in ["api_key_invalid", "api key not valid", "permission_denied"]):
                    raise e
                # Check for rate limit / 429 / resource exhausted / temporary 503
                if any(k in err_str for k in ["429", "resource_exhausted", "quota", "503", "unavailable"]):
                    logger.warning(f"Rate limited or unavailable on attempt {attempt+1}/{max_retries}. Backoff {delay}s: {e}")
                    time.sleep(delay)
                    delay *= 2.0
                else:
                    raise e
        raise last_err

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

        response = self._call_with_retry(
            self.client.models.generate_content,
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

        response = self._call_with_retry(
            self.client.models.generate_content,
            model=self.model,
            contents=prompt,
            config=config
        )
        return response.parsed or response.text

    def embed_text(self, text: str) -> List[float]:
        self._ensure_client()
        batch_res = self.embed_batch([text])
        if batch_res:
            return batch_res[0]
        return []

    def embed_batch(self, texts: List[str]) -> List[List[float]]:
        self._ensure_client()
        if not texts:
            return []

        # Gemini supports batch embeddings. Process in sub-batches of up to 50 items.
        batch_size = 50
        all_embeddings = []

        for i in range(0, len(texts), batch_size):
            chunk = texts[i:i + batch_size]
            response = self._call_with_retry(
                self.client.models.embed_content,
                model=self.embed_model,
                contents=chunk
            )
            if response and response.embeddings:
                for item in response.embeddings:
                    all_embeddings.append(item.values)
            else:
                # Fallback if single embedding returned
                all_embeddings.append([])

        return all_embeddings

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

    def generate_agent_content(
        self,
        contents: Any,
        config: Any
    ) -> Any:
        self._ensure_client()
        return self._call_with_retry(
            self.client.models.generate_content,
            model=self.model,
            contents=contents,
            config=config
        )
