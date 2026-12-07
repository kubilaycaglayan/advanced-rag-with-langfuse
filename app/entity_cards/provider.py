"""One Ollama extraction call per attempt; no fallback or verifier model."""
from __future__ import annotations

import os
import requests

from app.entity_cards.contract import GENERATION, effective_prompt, schema
from app.identity import canonical_json


class ProviderConfigurationError(RuntimeError):
    pass


class TransientProviderError(RuntimeError):
    def __init__(self, message, retry_after=0):
        super().__init__(message)
        self.retry_after = retry_after


def extraction_request(model, sources):
    return {"model": model, "stream": False, "think": False, "format": schema(),
            "messages": [{"role": "system", "content": effective_prompt()},
                         {"role": "user", "content": canonical_json({"passages": list(sources.values())})}],
            "options": GENERATION}


class OllamaExtractor:
    def __init__(self, model, digest, base_url=None):
        self.model = model
        self.digest = digest
        self.base_url = (base_url or os.getenv("OLLAMA_URL", "http://127.0.0.1:11434")).rstrip("/")

    def check_identity(self):
        response = requests.get(self.base_url + "/api/tags", timeout=(10, 30))
        response.raise_for_status()
        installed = {row["name"]: row.get("digest") for row in response.json().get("models", [])}
        if installed.get(self.model) != self.digest:
            raise ProviderConfigurationError("model is missing or installed digest differs from frozen variant")

    def extract(self, sources):
        request = extraction_request(self.model, sources)
        try:
            response = requests.post(self.base_url + "/api/chat", json=request, timeout=(10, 900))
        except (requests.Timeout, requests.ConnectionError) as exc:
            raise TransientProviderError(str(exc)) from exc
        if response.status_code in {401, 403, 400, 404, 422}:
            raise ProviderConfigurationError(f"Ollama configuration error HTTP {response.status_code}: {response.text}")
        if response.status_code in {408, 429} or response.status_code >= 500:
            try:
                delay = float(response.headers.get("Retry-After", 0))
            except ValueError:
                delay = 0
            raise TransientProviderError(f"Ollama HTTP {response.status_code}: {response.text}", min(max(delay, 0), 60))
        response.raise_for_status()
        # Persist the entire response (including done_reason, usage and timings) before parsing.
        try:
            return response.json()
        except ValueError:
            return {"done": False, "response_text": response.text, "http_status": response.status_code}
