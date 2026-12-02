"""Cliente LLM mínimo y sin SDKs: Anthropic (Claude), OpenAI (o compatibles: Groq,
OpenRouter, DeepSeek...), Google Gemini, Ollama (local, gratis) y 'demo' (sin API)."""
import json
import os
import re
import time

import requests

DEFAULT_MODELS = {
    "anthropic": "claude-sonnet-5-5",
    "openai": "gpt-4o-mini",
    "gemini": "gemini-2.5-flash",
    "ollama": "llama3.1",
    "demo": "demo",
}
ENV_KEYS = {"anthropic": "ANTHROPIC_API_KEY", "openai": "OPENAI_API_KEY", "gemini": "GEMINI_API_KEY"}
RETRY_STATUS = {408, 429, 500, 502, 503, 504, 529}


class LLMError(Exception):
    pass


def extract_json(text: str):
    """Saca el primer objeto JSON de una respuesta (tolera ```json ... ``` y texto extra)."""
    text = re.sub(r"```(?:json)?", "", text).strip()
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end == -1:
        raise ValueError("La respuesta no contiene JSON")
    return json.loads(text[start:end + 1])


class LLM:
    def __init__(self, provider="anthropic", model=None, base_url=None, temperature=0.2, timeout=180):
        self.provider = provider.lower()
        if self.provider not in DEFAULT_MODELS:
            raise LLMError(f"Proveedor desconocido: {provider}. Usa: {', '.join(DEFAULT_MODELS)}")
        self.model = model or DEFAULT_MODELS[self.provider]
        self.base_url = base_url
        self.temperature = temperature
        self.timeout = timeout
        self.api_key = None
        if self.provider in ENV_KEYS:
            env = ENV_KEYS[self.provider]
            self.api_key = os.getenv(env)
            if not self.api_key:
                raise LLMError(f"Falta la variable {env} (ponla en el archivo .env)")
        self.calls = 0

    # ------------------------------------------------------------------ HTTP
    def _post(self, url, headers, payload):
        last = None
        for attempt in range(4):
            try:
                r = requests.post(url, headers=headers, json=payload, timeout=self.timeout)
            except requests.RequestException as e:
                last = str(e)
                time.sleep(3 * 2 ** attempt)
                continue
            if r.status_code in RETRY_STATUS:
                last = f"{r.status_code}: {r.text[:300]}"
                time.sleep(3 * 2 ** attempt)
                continue
            if r.status_code >= 400:
                raise LLMError(f"{self.provider} respondió {r.status_code}: {r.text[:500]}")
            return r.json()
        raise LLMError(f"{self.provider}: demasiados reintentos ({last})")

    # ------------------------------------------------------------------ chat
    def chat(self, system: str, user: str, max_tokens: int = 4000) -> str:
        self.calls += 1
        p = self.provider
        if p == "anthropic":
            payload = {"model": self.model, "max_tokens": max_tokens, "system": system,
                       "messages": [{"role": "user", "content": user}]}
            if self.temperature is not None:
                payload["temperature"] = self.temperature
            data = self._post(
                (self.base_url or "https://api.anthropic.com") + "/v1/messages",
                {"x-api-key": self.api_key, "anthropic-version": "2023-06-01",
                 "content-type": "application/json"},
                payload)
            return "".join(b.get("text", "") for b in data.get("content", []) if b.get("type") == "text")

        if p == "openai":
            payload = {"model": self.model,
                       "messages": [{"role": "system", "content": system},
                                    {"role": "user", "content": user}]}
            if self.temperature is not None:
                payload["temperature"] = self.temperature
            data = self._post(
                (self.base_url or "https://api.openai.com/v1").rstrip("/") + "/chat/completions",
                {"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"},
                payload)
            return data["choices"][0]["message"]["content"] or ""

        if p == "gemini":
            base = (self.base_url or "https://generativelanguage.googleapis.com/v1beta").rstrip("/")
            gen = {"maxOutputTokens": max_tokens}
            if self.temperature is not None:
                gen["temperature"] = self.temperature
            data = self._post(
                f"{base}/models/{self.model}:generateContent",
                {"x-goog-api-key": self.api_key, "Content-Type": "application/json"},
                {"systemInstruction": {"parts": [{"text": system}]},
                 "contents": [{"role": "user", "parts": [{"text": user}]}],
                 "generationConfig": gen})
            parts = data["candidates"][0]["content"].get("parts", [])
            return "".join(x.get("text", "") for x in parts)

        if p == "ollama":
            data = self._post(
                (self.base_url or "http://localhost:11434").rstrip("/") + "/api/chat",
                {"Content-Type": "application/json"},
                {"model": self.model, "stream": False,
                 "options": {"temperature": self.temperature or 0},
                 "messages": [{"role": "system", "content": system},
                              {"role": "user", "content": user}]})
            return data["message"]["content"]

        raise LLMError("El modo demo solo funciona con chat_json(fallback=...)")

    def chat_json(self, system: str, user: str, fallback=None, max_tokens: int = 4000) -> dict:
        """Pide JSON; si viene mal formado reintenta una vez. En modo demo usa `fallback()`."""
        if self.provider == "demo":
            if fallback is None:
                raise LLMError("Modo demo sin fallback")
            return fallback()
        system = system + "\n\nResponde ÚNICAMENTE con un objeto JSON válido, sin texto antes ni después."
        raw = self.chat(system, user, max_tokens)
        try:
            return extract_json(raw)
        except (ValueError, json.JSONDecodeError) as e:
            raw = self.chat(system, user + f"\n\nTu respuesta anterior no era JSON válido ({e}). "
                                           "Devuelve solo el JSON.", max_tokens)
            return extract_json(raw)
