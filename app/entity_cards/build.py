"""Explicit, bounded, resumable entity-only builds; never touches scenes/passages."""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
import fcntl
import json
import os
from pathlib import Path
import time

from app.entity_cards.artifacts import OUTPUTS, checksum, registry_path
from app.entity_cards.contract import GENERATION, SCHEMA_VERSION, VIEW_VERSION, contract_identity, digest, effective_prompt, schema
from app.entity_cards.merge import merge_windows
from app.entity_cards.provider import ProviderConfigurationError, TransientProviderError
from app.entity_cards.validation import IncompleteWindow, source_inventory, validate_window, parse_response
from app.identity import canonical_json


@contextmanager
def lock(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a") as handle:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise RuntimeError("another entity build owns this lock") from exc
        try:
            yield
        finally:
            fcntl.flock(handle, fcntl.LOCK_UN)


def atomic_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(".tmp")
    with temp.open("w") as handle:
        handle.write(canonical_json(value) + "\n")
        handle.flush()
        os.fsync(handle.fileno())
    temp.replace(path)


def append(path, row):
    with path.open("a") as handle:
        handle.write(canonical_json(row) + "\n")
        handle.flush()
        os.fsync(handle.fileno())


def read_rows(path):
    rows = []
    if path.exists():
        lines = path.read_text().splitlines()
        for index, line in enumerate(lines):
            try:
                rows.append(json.loads(line))
            except ValueError:
                # Crash-torn trailing rows are NOT successful checkpoints.
                if index != len(lines) - 1:
                    raise ValueError(f"corrupt checkpoint in {path.name}")
                raise ValueError(f"torn trailing checkpoint in {path.name}; inspect before resuming")
    return rows


def implementation_fingerprint():
    directory = Path(__file__).parent
    return digest({p.name: checksum(p) for p in sorted(directory.iterdir()) if p.suffix in {".py", ".json", ".txt"}})


def windows_from_sources(sources, source_pin=None):
    if source_pin and source_pin.get("scope") == "sample":
        windows = source_pin["sample"]["windows"]
        return [{pid: sources[pid] for pid in record["members"]} for record in windows]
    # Freeze supplied inventory order (EPUB spine order must be supplied by inventory command).
    from app.indexing.scenes import scene_windows
    from types import SimpleNamespace
    points = [SimpleNamespace(id=row["id"], payload=row) for row in sources.values()]
    return [{str(p.id): sources[str(p.id)] for p in window} for window in scene_windows(points, 6, 6)]


def build_contract(sources, variant, collection, corpus, corpus_checksum, resolutions=None, source_pin=None):
    return {"contract": contract_identity(), "implementation": implementation_fingerprint(), "variant": variant,
            "collection": collection, "corpus": corpus, "corpus_checksum": corpus_checksum,
            "sources": [{"id": key, "source_id": row["source_id"], "text_checksum": row["text_checksum"]} for key, row in sources.items()],
            "window_members": [list(window) for window in windows_from_sources(sources, source_pin)], "resolutions": resolutions or {}, "source_pin": source_pin or {}}


@dataclass(frozen=True)
class Limits:
    requests: int
    tokens: int
    seconds: int
    storage_bytes: int

    def __post_init__(self):
        if any(type(value) is not int or value <= 0 for value in self.__dict__.values()):
            raise ValueError("explicit positive request/token/time/storage limits required")


def request_reservation(window):
    # UTF-8 byte count bounds token count conservatively (not a tokenizer estimate).
    # Add a fixed envelope margin; reserve full output before EVERY dispatch, including retries.
    from app.entity_cards.provider import extraction_request
    return len(canonical_json(extraction_request("frozen-model-placeholder", window)).encode()) + 1024 + GENERATION["num_predict"]


def estimate(sources, source_pin=None):
    windows = windows_from_sources(sources, source_pin)
    reservations = [request_reservation(w) for w in windows]
    return {"windows": len(windows), "initial_requests": len(windows), "max_attempts": 3,
            "worst_case_requests": 3 * len(windows), "reserved_token_upper_bound": 3 * sum(reservations),
            "largest_request_token_upper_bound": max(reservations, default=0),
            "context_length": GENERATION["num_ctx"], "output_tokens": GENERATION["num_predict"],
            "pricing": "unknown (local Ollama); tokens are conservative byte bounds, not measured usage"}


def build(*, sources, variant, collection, corpus, corpus_checksum, root, provider, limits, authorization, resolutions=None, source_pin=None):
    """provider is injectable for offline tests; production CLI checks a reviewed authorization file."""
    sources = source_inventory(list(sources.values()))
    contract = build_contract(sources, variant, collection, corpus, corpus_checksum, resolutions, source_pin)
    build_id = digest(contract)
    if authorization.get("phase_2_authorized") is not True or authorization.get("build_contract") != build_id:
        raise ValueError("Phase 2 authorization must explicitly match this frozen build contract")
    if source_pin and source_pin.get("scope") == "full":
        acceptance = authorization.get("sample_acceptance", {})
        if (authorization.get("full_build_authorized") is not True or acceptance.get("reviewed") is not True
                or acceptance.get("mandatory_cases_passed") is not True or acceptance.get("coverage_reviewed") is not True
                or not acceptance.get("baseline_dependent_gates") or not acceptance.get("review_checksum")):
            raise ValueError("full builds require explicit authorization and reviewed sample/baseline acceptance")
    artifact_id = "ec1_" + build_id
    root = Path(root)
    directory = root / "entity-card-experiments" / "model-comparison-v1" / variant["id"] / "builds" / build_id
    directory.mkdir(parents=True, exist_ok=True)
    with lock(root / "entity-card-experiments" / ".build.lock"), lock(directory / ".lock"):
        if (directory / "manifest.json").exists():
            manifest = json.loads((directory / "manifest.json").read_text())
            reg_path = registry_path(root)
            with lock(reg_path.with_suffix(".lock")):
                registry = json.loads(reg_path.read_text()) if reg_path.exists() else {}
                if artifact_id not in registry:
                    if manifest.get("build_id") != build_id or manifest.get("state") != "complete":
                        raise ValueError("orphan manifest identity mismatch")
                    for filename, expected in manifest["outputs"].items():
                        if Path(filename).name != filename or checksum(directory / filename) != expected:
                            raise ValueError("orphan output checksum mismatch")
                    registry[artifact_id] = {"manifest": str((directory / "manifest.json").relative_to(root)), "checksum": checksum(directory / "manifest.json")}
                    atomic_json(reg_path, registry)
                    return manifest
            raise ValueError("completed build is immutable; select it instead of rebuilding")
        atomic_json(directory / "contract.json", contract)
        ledger_path = directory / "budget.json"
        ledger = json.loads(ledger_path.read_text()) if ledger_path.exists() else {"requests": 0, "tokens": 0, "seconds": 0, "attempts": {}}
        start = time.monotonic()
        provider.check_identity()
        rows = read_rows(directory / "windows.jsonl")
        successes = {row["window_id"]: row["validated"] for row in rows if row["status"] == "success"}
        attempts = dict(ledger.get("attempts", {}))
        for row in read_rows(directory / "raw.jsonl"):
            attempts[row["window_id"]] = max(attempts.get(row["window_id"], 0), row["attempt"])
        ordered = []
        try:
            for window in windows_from_sources(sources, source_pin):
                wid = digest({"build": build_id, "members": list(window)})
                if wid in successes:
                    ordered.append(successes[wid])
                    continue
                result = None
                for attempt in range(attempts.get(wid, 0) + 1, 4):
                    if contract_identity() != contract["contract"] or implementation_fingerprint() != contract["implementation"]:
                        raise ProviderConfigurationError("extraction implementation/contract changed during build")
                    elapsed = ledger["seconds"] + time.monotonic() - start
                    stored = sum(p.stat().st_size for p in directory.iterdir() if p.is_file())
                    reserve = request_reservation(window)
                    if reserve > GENERATION["num_ctx"]:
                        raise ValueError("conservative input/output bound exceeds shared context budget")
                    if ledger["requests"] + 1 > limits.requests or ledger["tokens"] + reserve > limits.tokens:
                        raise RuntimeError("request/token budget exhausted before dispatch")
                    if elapsed >= limits.seconds or stored + reserve * 16 > limits.storage_bytes:
                        raise RuntimeError("time/storage budget exhausted before dispatch")
                    ledger.setdefault("attempts", {})[wid] = attempt
                    ledger["requests"] += 1
                    ledger["tokens"] += reserve
                    atomic_json(ledger_path, ledger)  # reservation survives crashes
                    raw = {"window_id": wid, "attempt": attempt, "reserved_tokens": reserve}
                    append(directory / "raw.jsonl", raw | {"status": "dispatched"})
                    error = None
                    try:
                        response = provider.extract(window)
                        append(directory / "raw.jsonl", raw | {"status": "response", "response": response})
                        if not isinstance(response, dict):
                            raise IncompleteWindow("provider response is not an object")
                        if response.get("done") is not True or response.get("done_reason") not in {"stop", None}:
                            raise IncompleteWindow("provider response incomplete/truncated")
                        output_count = response.get("eval_count")
                        if output_count is not None and (type(output_count) is not int or output_count < 0):
                            raise IncompleteWindow("invalid provider output usage")
                        if response.get("done_reason") is None and output_count is not None and output_count >= GENERATION["num_predict"]:
                            raise IncompleteWindow("unknown termination at output limit")
                        message = response.get("message")
                        if not isinstance(message, dict) or not isinstance(message.get("content"), str):
                            raise IncompleteWindow("missing structured response content")
                        payload = parse_response(message["content"])
                        result = validate_window(payload, window, wid)
                        result["usage"] = {"input": response.get("prompt_eval_count"), "output": response.get("eval_count")}
                        append(directory / "windows.jsonl", {"window_id": wid, "status": "success", "validated": result})
                        break
                    except ProviderConfigurationError as exc:
                        append(directory / "windows.jsonl", {"window_id": wid, "status": "failed", "attempt": attempt, "error": str(exc), "fatal": True})
                        raise
                    except (ValueError, IncompleteWindow, TransientProviderError) as exc:
                        error = str(exc)
                        append(directory / "windows.jsonl", {"window_id": wid, "status": "failed", "attempt": attempt, "error": error})
                        if attempt < 3:
                            time.sleep(max(min(2 ** (attempt - 1), 8), getattr(exc, "retry_after", 0)))
                if result is None:
                    raise IncompleteWindow(f"window {wid} exhausted attempts; no complete publication")
                ordered.append(result)
            if contract_identity() != contract["contract"] or implementation_fingerprint() != contract["implementation"]:
                raise ProviderConfigurationError("extraction implementation/contract changed before publication")
            data = merge_windows(ordered, resolutions)
            data["sources"] = sources
            # Provenance is direct and immutable, with build/model/prompt identity in the manifest.
            for claim in [*data["claims"], *data["rejected"]]:
                for provenance in claim["provenance"]:
                    provenance["build_id"] = build_id
            for key in OUTPUTS:
                atomic_json(directory / f"{key}.json", data[key])
            (directory / "prompt.txt").write_text(effective_prompt())
            atomic_json(directory / "schema.json", schema())
            if sum(p.stat().st_size for p in directory.iterdir() if p.is_file()) + 100000 > limits.storage_bytes:
                raise RuntimeError("storage budget exhausted before publication")
            provider.check_identity()
            ledger["seconds"] += time.monotonic() - start
            start = time.monotonic()
            atomic_json(ledger_path, ledger)
            manifest = {"artifact_id": artifact_id, "state": "complete", "schema": SCHEMA_VERSION,
                        "views_version": VIEW_VERSION, "collection": collection, "corpus": corpus,
                        "corpus_checksum": corpus_checksum, "build_id": build_id, "contract": contract,
                        "windows": len(ordered), "counts": {key: len(data[key]) for key in OUTPUTS},
                        "outputs": {f"{key}.json": checksum(directory / f"{key}.json") for key in OUTPUTS}}
            # Include raw, checkpoints and contract in the immutable checksummed inventory.
            for filename in ("raw.jsonl", "windows.jsonl", "contract.json", "budget.json", "prompt.txt", "schema.json"):
                if not (directory / filename).exists():
                    (directory / filename).touch()
                manifest["outputs"][filename] = checksum(directory / filename)
            atomic_json(directory / "manifest.json", manifest)
            reg_path = registry_path(root)
            with lock(reg_path.with_suffix(".lock")):
                registry = json.loads(reg_path.read_text()) if reg_path.exists() else {}
                if artifact_id in registry:
                    raise ValueError("artifact already registered")
                registry[artifact_id] = {"manifest": str((directory / "manifest.json").relative_to(root)),
                                         "checksum": checksum(directory / "manifest.json")}
                atomic_json(reg_path, registry)
            return manifest
        finally:
            if not (directory / "manifest.json").exists():
                ledger["seconds"] += time.monotonic() - start
                atomic_json(ledger_path, ledger)
