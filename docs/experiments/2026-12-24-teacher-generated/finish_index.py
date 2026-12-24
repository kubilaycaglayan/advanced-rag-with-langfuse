"""Build or validate the current v2.34 passage, scene, and entity indexes."""
from __future__ import annotations

import json

from app.indexing.passages import build_index
from app.pipelines.resolver import resolve


def main() -> None:
    resolved = resolve("v2.34")
    result = build_index(resolved.config)
    if result["collection"] != resolved.index["collection"]:
        raise SystemExit(f"built collection {result['collection']} differs from {resolved.index['collection']}")
    print(json.dumps(result, indent=2, default=str))


if __name__ == "__main__":
    main()
