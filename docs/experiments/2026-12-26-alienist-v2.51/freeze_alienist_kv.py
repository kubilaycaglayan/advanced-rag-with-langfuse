"""Prefill qwen4:35b-a3b with The Alienist and freeze llama-server slot 0."""
from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.experiments.full_corpus_baseline import load_corpus_prompt

OUT = Path(__file__).resolve().parent
KV_DIR = ROOT / "data/thealienist/teacher-kv"
PROMPT_PATH = KV_DIR / "corpus-system-prompt.txt"
META_PATH = KV_DIR / "corpus-prompt-meta.json"
SLOT_NAME = "qwen4-35b-a3b-corpus-slot0-nothink.bin"
THINKING = {"enable_thinking": False}
LOG_PATH = KV_DIR / "llama-server.log"
RESULT_PATH = OUT / "kv-freeze.json"
SERVER = "/usr/local/lib/ollama/llama-server"
MODEL = "/usr/share/ollama/.ollama/models/blobs/sha256-daea797ee6a0390bb39e5326cc8655400d2adaff038a9ef663991723546af1f5"
HOST = "127.0.0.1"
PORT = 11437
BASE = f"http://{HOST}:{PORT}"
CTX = 900096
LIBPATH = "/usr/local/lib/ollama/rocm_v7_2:/usr/local/lib/ollama"
BACKEND = "/usr/local/lib/ollama/rocm_v7_2/libggml-hip.so"
MILLENNIUM_SLOT = ROOT / "data/millennium/teacher-kv/qwen4-35b-a3b-corpus-slot0-nothink.bin"


def log(message: str) -> None:
    print(message, flush=True)


def http_json(method: str, path: str, payload: dict | None = None, timeout: float = 30.0):
    data = None if payload is None else json.dumps(payload).encode("utf-8")
    request = Request(
        BASE + path,
        data=data,
        method=method,
        headers={"Content-Type": "application/json"} if data is not None else {},
    )
    try:
        with urlopen(request, timeout=timeout) as response:
            body = response.read().decode("utf-8")
            if not body:
                return response.status, {}
            try:
                return response.status, json.loads(body)
            except json.JSONDecodeError:
                return response.status, {"text": body}
    except HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"{method} {path} failed: HTTP {exc.code}: {body[:500]}") from exc


def wait_health(timeout: float = 180.0) -> None:
    deadline = time.time() + timeout
    last = None
    while time.time() < deadline:
        try:
            status, body = http_json("GET", "/health", timeout=5)
            if status == 200:
                log(f"HEALTH {body}")
                return
        except Exception as exc:  # noqa: BLE001
            last = exc
        time.sleep(2)
    raise RuntimeError(f"llama-server did not become healthy: {last}")


def unload_ollama_models() -> None:
    listed = subprocess.run(["ollama", "ps"], check=False, capture_output=True, text=True)
    log("OLLAMA_PS_BEFORE\n" + (listed.stdout or listed.stderr))
    with urlopen("http://127.0.0.1:11434/api/ps", timeout=10) as response:
        loaded = json.loads(response.read().decode("utf-8")).get("models") or []
    for item in loaded:
        name = item.get("name")
        if name:
            subprocess.run(["ollama", "stop", name], check=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    time.sleep(2)
    with urlopen("http://127.0.0.1:11434/api/ps", timeout=10) as response:
        still = json.loads(response.read().decode("utf-8")).get("models") or []
    if still:
        names = ", ".join(item.get("name", "?") for item in still)
        raise RuntimeError(f"Ollama still has loaded models: {names}")
    log("OLLAMA unloaded")


def start_server() -> subprocess.Popen:
    KV_DIR.mkdir(parents=True, exist_ok=True)
    env = os.environ.copy()
    env["LD_LIBRARY_PATH"] = LIBPATH
    env["GGML_BACKEND_PATH"] = BACKEND
    command = [
        SERVER,
        "-m", MODEL,
        "--no-mmproj",
        "-c", str(CTX),
        "-ngl", "999",
        "-fa", "on",
        "-ctk", "q8_0",
        "-ctv", "q8_0",
        "-np", "1",
        "--slot-save-path", str(KV_DIR),
        "--host", HOST,
        "--port", str(PORT),
        "--jinja",
        "--no-context-shift",
        "--alias", "qwen4:35b-a3b",
        "--spec-type", "draft-mtp",
        "--spec-draft-n-max", "4",
        "--spec-draft-backend-sampling",
        "--load-mode", "dio",
        "-b", "512",
        "-ub", "512",
    ]
    log("START " + " ".join(command))
    log_file = LOG_PATH.open("w", encoding="utf-8")
    process = subprocess.Popen(
        command,
        stdout=log_file,
        stderr=subprocess.STDOUT,
        env=env,
        start_new_session=True,
    )
    process.log_file = log_file  # type: ignore[attr-defined]
    return process


def stop_server(process: subprocess.Popen | None) -> None:
    if process is None or process.poll() is not None:
        return
    process.send_signal(signal.SIGTERM)
    try:
        process.wait(timeout=30)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait(timeout=10)


def slot_state() -> dict:
    _, body = http_json("GET", "/slots", timeout=10)
    if isinstance(body, list) and body:
        return body[0]
    if isinstance(body, dict):
        slots = body.get("slots") or body.get("data")
        if isinstance(slots, list) and slots:
            return slots[0]
        return body
    return {"raw": body}


def main() -> None:
    if not MILLENNIUM_SLOT.exists():
        raise RuntimeError(f"Millennium KV slot missing before Alienist freeze: {MILLENNIUM_SLOT}")
    millennium_bytes = MILLENNIUM_SLOT.stat().st_size
    KV_DIR.mkdir(parents=True, exist_ok=True)
    corpus_dir = ROOT / "corpora/thealienist/books"
    system_prompt, corpus_summary = load_corpus_prompt(corpus_dir)
    PROMPT_PATH.write_bytes(system_prompt.encode("utf-8"))
    META_PATH.write_text(json.dumps(corpus_summary, indent=2) + "\n", encoding="utf-8")
    log(f"PROMPT chars={corpus_summary['total_chars']} sha256={corpus_summary['system_prompt_sha256']}")

    unload_ollama_models()
    process = start_server()
    result: dict = {
        "server": SERVER,
        "model_blob": MODEL,
        "port": PORT,
        "ctx_size": CTX,
        "kv_cache_type": "q8_0",
        "ld_library_path": LIBPATH,
        "ggml_backend_path": BACKEND,
        "slot_save_path": str(KV_DIR / SLOT_NAME),
        "enable_thinking": False,
        "spec_type": "draft-mtp",
        "spec_draft_n_max": 4,
        "load_mode": "dio",
        "batch_size": 512,
        "ubatch_size": 512,
        "corpus": corpus_summary,
        "millennium_slot_bytes_before": millennium_bytes,
    }
    try:
        if process.poll() is not None:
            raise RuntimeError(f"llama-server exited early with {process.returncode}; see {LOG_PATH}")
        wait_health()
        _, tokens = http_json("POST", "/tokenize", {"content": system_prompt}, timeout=120)
        token_count = len(tokens.get("tokens") or [])
        result["corpus_tokens"] = token_count
        log(f"TOKENS {token_count}")
        if token_count <= 0 or token_count >= CTX - 2048:
            raise RuntimeError(f"Corpus token count {token_count} does not fit context {CTX}")

        prefill_payload = {
            "model": "qwen4:35b-a3b",
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": "Reply with the single word OK."},
            ],
            "max_tokens": 1,
            "temperature": 0,
            "cache_prompt": True,
            "id_slot": 0,
            "chat_template_kwargs": THINKING,
        }
        log("PREFILL start")
        started = time.perf_counter()
        _, prefill = http_json("POST", "/v1/chat/completions", prefill_payload, timeout=3600)
        prefill_seconds = round(time.perf_counter() - started, 3)
        usage = prefill.get("usage") or {}
        result["prefill_seconds"] = prefill_seconds
        result["prefill_usage"] = usage
        result["prefill_slot"] = slot_state()
        log(f"PREFILL done seconds={prefill_seconds} usage={usage}")

        save_started = time.perf_counter()
        _, saved = http_json("POST", "/slots/0?action=save", {"filename": SLOT_NAME}, timeout=600)
        save_seconds = round(time.perf_counter() - save_started, 3)
        slot_file = KV_DIR / SLOT_NAME
        if not slot_file.exists() or slot_file.stat().st_size <= 0:
            raise RuntimeError(f"Slot save did not create {slot_file}")
        result["save_seconds"] = save_seconds
        result["save_response"] = saved
        result["slot_file_bytes"] = slot_file.stat().st_size
        log(f"SAVE seconds={save_seconds} bytes={slot_file.stat().st_size} response={saved}")

        _, erased = http_json("POST", "/slots/0?action=erase", {}, timeout=60)
        result["erase_response"] = erased
        result["slot_after_erase"] = slot_state()
        log(f"ERASE {erased}")

        restore_started = time.perf_counter()
        _, restored = http_json("POST", "/slots/0?action=restore", {"filename": SLOT_NAME}, timeout=600)
        restore_seconds = round(time.perf_counter() - restore_started, 3)
        result["restore_seconds"] = restore_seconds
        result["restore_response"] = restored
        result["slot_after_restore"] = slot_state()
        log(f"RESTORE seconds={restore_seconds} response={restored}")

        follow_payload = {
            "model": "qwen4:35b-a3b",
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": "Reply with a short paragraph of at least 80 words about why cached prefixes help long-context decoding."},
            ],
            "max_tokens": 128,
            "temperature": 0,
            "cache_prompt": True,
            "id_slot": 0,
            "chat_template_kwargs": THINKING,
        }
        follow_started = time.perf_counter()
        _, follow = http_json("POST", "/v1/chat/completions", follow_payload, timeout=600)
        follow_seconds = round(time.perf_counter() - follow_started, 3)
        follow_message = ((follow.get("choices") or [{}])[0].get("message") or {})
        reasoning = follow_message.get("reasoning_content") or follow_message.get("reasoning") or ""
        content = follow_message.get("content") or ""
        result["cached_followup_seconds"] = follow_seconds
        result["cached_followup_usage"] = follow.get("usage") or {}
        result["cached_followup_timings"] = follow.get("timings") or {}
        result["cached_followup_content"] = content
        result["cached_followup_reasoning_content"] = reasoning
        result["cached_followup_decode_tps"] = (follow.get("timings") or {}).get("predicted_per_second")
        log(f"FOLLOWUP seconds={follow_seconds} usage={result['cached_followup_usage']} decode_tps={result['cached_followup_decode_tps']}")

        cached = ((result["cached_followup_usage"].get("prompt_tokens_details") or {}).get("cached_tokens") or 0)
        prompt_tokens = result["cached_followup_usage"].get("prompt_tokens") or 0
        if restore_seconds > 60:
            raise RuntimeError(f"Slot restore took {restore_seconds}s; expected an instant restore")
        if follow_seconds > 60:
            raise RuntimeError(f"Cached follow-up took {follow_seconds}s; KV restore did not reuse the prefix")
        if prompt_tokens <= 0 or cached < prompt_tokens - 64:
            raise RuntimeError(f"Cached follow-up reused {cached} of {prompt_tokens} prompt tokens")
        if reasoning.strip():
            raise RuntimeError("Cached follow-up produced reasoning tokens with thinking disabled")
        if not content.strip():
            raise RuntimeError("Cached follow-up returned empty content with thinking disabled")
        if MILLENNIUM_SLOT.stat().st_size != millennium_bytes:
            raise RuntimeError("Millennium KV slot size changed during Alienist freeze")
        result["millennium_slot_bytes_after"] = MILLENNIUM_SLOT.stat().st_size
        result["status"] = "completed"
        result["server_pid"] = process.pid
        RESULT_PATH.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
        log("DONE")
    except Exception:
        result["status"] = "failed"
        RESULT_PATH.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
        stop_server(process)
        raise
    finally:
        if process.poll() is not None:
            log(f"SERVER exited {process.returncode}")
        log_file = getattr(process, "log_file", None)
        if log_file is not None:
            log_file.flush()


if __name__ == "__main__":
    main()
