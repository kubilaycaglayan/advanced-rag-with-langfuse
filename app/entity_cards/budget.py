"""Comparison-only model request guard, including retries and answer evaluators."""
from contextlib import contextmanager
from pathlib import Path
import json
import threading
import time
from unittest.mock import patch

import requests

from app.entity_cards.build import atomic_json
from app.identity import canonical_json


@contextmanager
def bounded_inference(path, limits, *, usd_cap, local_output_cap=4096):
    """One in-flight HTTP model call; worst-case reservation, never cache-credit guesses.

    Local judge requests lacking a cap receive the frozen comparison cap. Unbounded
    Codex/opencode executors are rejected, not substituted. Their limits must be
    implemented at their gateway before using them in this comparison.
    """
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    ledger = json.loads(path.read_text()) if path.exists() else {"requests": 0, "tokens": 0, "usd": 0, "seconds": 0, "calls": []}
    started = time.monotonic()
    mutex = threading.Lock()
    original = requests.sessions.Session.request

    def guarded(session, method, url, **kwargs):
        body = kwargs.get("json")
        if method.upper() != "POST" or not isinstance(body, dict) or "model" not in body:
            return original(session, method, url, **kwargs)
        if not mutex.acquire(blocking=False):
            raise RuntimeError("comparison permits only one in-flight model request")
        try:
            if not (url.endswith("/api/chat") or url.endswith("/api/generate") or url.endswith("/v1/responses") or url.endswith("/v1/chat/completions")):
                raise RuntimeError("unbounded model gateway is not enabled for comparison")
            body = json.loads(canonical_json(body))
            if "/api/" in url:
                options = body.setdefault("options", {})
                if not options.get("num_predict"):
                    options["num_predict"] = local_output_cap
                output = options["num_predict"]
                price = 0
            else:
                output = body.get("max_output_tokens", body.get("max_completion_tokens"))
                if body["model"] != "gpt-6-luna":
                    raise RuntimeError("no reliable configured currency rate for this paid comparison model")
                # Same uncached rates as app/models/agent.py; reserve at higher output rate.
                price = 0.50 / 1_000_000
            if type(output) is not int or output <= 0:
                raise RuntimeError("comparison model request has no finite output cap")
            reserve = len(canonical_json(body).encode()) + 1024 + output
            if (ledger["requests"] + 1 > limits.requests or ledger["tokens"] + reserve > limits.tokens
                    or ledger["usd"] + reserve * price > usd_cap
                    or ledger["seconds"] + time.monotonic() - started >= limits.seconds
                    or (sum(p.stat().st_size for p in path.parent.rglob("*") if p.is_file()) + reserve * 16 > limits.storage_bytes)):
                raise RuntimeError("comparison budget exhausted before dispatch")
            ledger["requests"] += 1
            ledger["tokens"] += reserve
            ledger["usd"] += reserve * price
            record = {"url": url, "model": body["model"], "reserved_tokens": reserve, "reserved_usd": reserve * price}
            ledger["calls"].append(record)
            atomic_json(path, ledger)
            kwargs["json"] = body
            response = original(session, method, url, **kwargs)
            try:
                reply = response.json()
                record["usage"] = reply.get("usage") or {"input": reply.get("prompt_eval_count"), "output": reply.get("eval_count")}
            except ValueError:
                record["usage"] = None
            atomic_json(path, ledger)
            return response
        finally:
            mutex.release()
    try:
        with patch.object(requests.sessions.Session, "request", guarded):
            yield ledger
    finally:
        ledger["seconds"] += time.monotonic() - started
        atomic_json(path, ledger)
