"""Stage 4 hierarchical summary wrapper. Live llama-server calls require --confirm-inference."""
from __future__ import annotations

import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[4]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.indexing.teacher_summaries import cli

CONFIG = Path(__file__).with_name("config.json")


def main(argv=None) -> int:
    config = json.loads(CONFIG.read_text())
    argv = list(sys.argv[1:] if argv is None else argv)
    defaults = [
        "--llama-server-url", config["llama_server_url"],
        "--model", config["model"],
        "--think", str(config["think"]),
        "--temperature", str(config["temperature"]),
        "--id-slot", str(config["id_slot"]),
        "--slot-filename", config["slot_filename"],
        "--ledger-dir", str(ROOT / config["ledger_dir"]),
        "--output-dir", str(ROOT / config["output_dir"] / "summaries"),
    ]
    if config.get("timeout") is not None:
        defaults.extend(["--timeout", str(config["timeout"])])
    if config.get("max_tokens") is not None:
        defaults.extend(["--max-tokens", str(config["max_tokens"])])
    if config.get("repeat_penalty") is not None:
        defaults.extend(["--repeat-penalty", str(config["repeat_penalty"])])
    if config.get("max_attempts") is not None:
        defaults.extend(["--max-attempts", str(config["max_attempts"])])
    defaults.append("--stream" if config.get("stream", True) else "--no-stream")
    return cli(defaults + argv)


if __name__ == "__main__":
    raise SystemExit(main())
