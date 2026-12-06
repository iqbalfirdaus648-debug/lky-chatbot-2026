"""Provider layer: Gemini (default, free tier), OpenAI, Anthropic, and an offline mock.

Plain urllib, no SDKs. Three operations: text(), json(), embed().
"""
from __future__ import annotations

import json
import os
import re
import time
import urllib.error
import urllib.request

DEFAULT_MODELS = {
    "gemini": "gemini-3.5-flash",
    "openai": "gpt-4.1-mini",
    "anthropic": "claude-sonnet-5-5",
    "mock": "mock-v1",
}
EMBED_MODELS = {"gemini": "gemini-embedding-001", "openai": "text-embedding-3-small", "mock": "mock-hash-embed"}
EMBED_DIM = 768


class LLMError(RuntimeError):
    pass


def _post(url: str, body: dict, headers: dict, timeout: int = 120) -> dict:
    data = json.dumps(body).encode()
    for attempt in range(5):
        req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json", **headers})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return json.loads(r.read())
        except urllib.error.HTTPError as e:
            msg = e.read().decode(errors="ignore")[:500]
            if e.code in (429, 500, 502, 503, 504) and attempt < 4:
                wait = 2 ** attempt * 5
                print(f"    {e.code} from provider, retrying in {wait}s")
                time.sleep(wait)
                continue
            raise LLMError(f"HTTP {e.code}: {msg}") from None
        except urllib.error.URLError as e:
            if attempt < 4:
                time.sleep(5)
                continue
            raise LLMError(str(e)) from None
    raise LLMError("unreachable")


def extract_json(text: str) -> dict:
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip())
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        s, e = text.find("{"), text.rfind("}")
        if s != -1 and e > s:
            return json.loads(text[s : e + 1])
        raise


class LLM:
    def __init__(self, provider: str = "gemini", model: str | None = None):
        self.provider = provider
        self.model = model or os.getenv("LLM_MODEL") or DEFAULT_MODELS[provider]
        self.embed_model = os.getenv("EMBED_MODEL") or EMBED_MODELS.get(provider)
        self.calls = 0
        self.key = {"gemini": os.getenv("GEMINI_API_KEY"), "openai": os.getenv("OPENAI_API_KEY"),
                    "anthropic": os.getenv("ANTHROPIC_API_KEY"), "mock": "mock"}[provider]
        if not self.key:
            raise LLMError(f"No API key for {provider}. Set {provider.upper()}_API_KEY or use --provider mock.")

    # ---------- public ----------
    def text(self, system: str, user: str, temperature: float = 0.7) -> str:
        return self._complete(system, user, temperature, as_json=False).strip()

    def json(self, system: str, user: str, temperature: float = 0.2) -> dict:
        raw = self._complete(system, user, temperature, as_json=True)
        try:
            return extract_json(raw)
        except json.JSONDecodeError:
            return extract_json(self._complete(system, user + "\n\nReturn ONLY valid JSON.", temperature, True))

    def can_embed(self) -> bool:
        return self.provider in ("gemini", "openai", "mock")

    def embed(self, texts: list[str], task: str = "RETRIEVAL_DOCUMENT") -> list[list[float]]:
        out: list[list[float]] = []
        for i in range(0, len(texts), 50):
            out += self._embed_batch(texts[i : i + 50], task)
        return out

    # ---------- providers ----------
    def _complete(self, system: str, user: str, temperature: float, as_json: bool) -> str:
        self.calls += 1
        if self.provider == "gemini":
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{self.model}:generateContent"
            cfg = {"temperature": temperature}
            if as_json:
                cfg["responseMimeType"] = "application/json"
            body = {"systemInstruction": {"parts": [{"text": system}]},
                    "contents": [{"role": "user", "parts": [{"text": user}]}], "generationConfig": cfg}
            r = _post(url, body, {"x-goog-api-key": self.key})
            try:
                return "".join(p.get("text", "") for p in r["candidates"][0]["content"]["parts"])
            except (KeyError, IndexError):
                raise LLMError(f"Unexpected Gemini response (blocked?): {json.dumps(r)[:400]}") from None
        if self.provider == "openai":
            body = {"model": self.model, "temperature": temperature,
                    "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]}
            if as_json:
                body["response_format"] = {"type": "json_object"}
            r = _post("https://api.openai.com/v1/chat/completions", body, {"Authorization": f"Bearer {self.key}"})
            return r["choices"][0]["message"]["content"]
        if self.provider == "anthropic":
            body = {"model": self.model, "max_tokens": 1500, "temperature": temperature, "system": system,
                    "messages": [{"role": "user", "content": user}]}
            r = _post("https://api.anthropic.com/v1/messages", body,
                      {"x-api-key": self.key, "anthropic-version": "2023-06-01"})
            return "".join(b.get("text", "") for b in r["content"])
        if self.provider == "mock":
            from .mock import respond
            return respond(system, user)
        raise ValueError(self.provider)

    def _embed_batch(self, texts: list[str], task: str) -> list[list[float]]:
        if self.provider == "gemini":
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{self.embed_model}:batchEmbedContents"
            body = {"requests": [{"model": f"models/{self.embed_model}", "content": {"parts": [{"text": t}]},
                                  "taskType": task, "outputDimensionality": EMBED_DIM} for t in texts]}
            r = _post(url, body, {"x-goog-api-key": self.key})
            return [e["values"] for e in r["embeddings"]]
        if self.provider == "openai":
            r = _post("https://api.openai.com/v1/embeddings",
                      {"model": self.embed_model, "input": texts, "dimensions": EMBED_DIM},
                      {"Authorization": f"Bearer {self.key}"})
            return [d["embedding"] for d in r["data"]]
        if self.provider == "mock":
            from .mock import embed
            return [embed(t) for t in texts]
        raise LLMError(f"{self.provider} has no embedding endpoint configured")
