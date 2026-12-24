"""Unit and integration tests for Index Visualization version tabs and routing."""

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import importlib.util
import json
from pathlib import Path
import threading
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import pytest


SERVER_PATH = Path(__file__).parents[1] / "frontends" / "index-visualization" / "server.py"
SPEC = importlib.util.spec_from_file_location("index_visualization_server_versions", SERVER_PATH)
SERVER = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(SERVER)


class FakeCatalog:
    """Minimal corpus-agnostic in-memory catalog matching server.Catalog's interface."""

    def __init__(
        self,
        *,
        snapshot,
        collection,
        qdrant_url,
        cards,
        passages,
        scene_collection=None,
        events_path=None,
        model="fake-model",
    ):
        self.qdrant = qdrant_url.rstrip("/")
        self.collection = collection
        self.scene_collection = scene_collection
        self.events_path = events_path
        self.model = model
        self.passages = {p["id"]: p for p in passages}
        self.spines = {p["book_file"]: {p["section"]: 0} for p in passages}
        self.neighbors = {}
        ids = [p["id"] for p in passages]
        for idx, pid in enumerate(ids):
            self.neighbors[pid] = {
                "previous": ids[idx - 1] if idx > 0 else None,
                "next": ids[idx + 1] if idx + 1 < len(ids) else None,
            }
        self._cards = {c["key"]: c for c in cards}
        self.directory = {
            c["key"]: {
                "key": c["key"],
                "name": c["name"],
                "types": c["types"],
                "mentions": c["mentions"],
                "aliases": c.get("aliases", []),
            }
            for c in cards
        }
        self.card_links = {}
        for c in cards:
            for pid in c["members"]:
                self.card_links.setdefault(pid, set()).add(c["key"])
        self.index = {
            "snapshot": snapshot,
            "collection": collection,
            "cards": list(self.directory.values()),
            "passageCount": len(self.card_links),
            "relationshipCount": 0,
        }

    def position(self, row):
        return (row["book"], row["book_file"], self.spines[row["book_file"]][row["section"]],
                row["paragraph"], row["part"])

    def references(self, members):
        fields = ("id", "book", "chapter", "section", "paragraph", "paragraph_end", "part", "part_end")
        return [
            {field: row.get(field) for field in fields}
            for row in sorted((self.passages[member] for member in members), key=self.position)
        ]

    def card(self, key):
        raw = self._cards[key]
        return self.directory[key] | {
            "claims": [{"text": fact, "windows": []} for fact in raw.get("facts", [])],
            "passages": self.references(raw["members"]),
            "relationships": [],
        }

    def passage(self, member):
        return self.passages[member] | self.neighbors[member] | {
            "cards": [self.directory[key] for key in sorted(self.card_links.get(member, ()))],
        }

    @property
    def events(self):
        return SERVER.EventCatalog(self, self.events_path)

    @property
    def scenes(self):
        return SERVER.Catalog.scenes.func(self)

    @property
    def scene_map(self):
        return SERVER.Catalog.scene_map.func(self)

    def similar_scenes(self, scene, hide_overlaps):
        return SERVER.Catalog.similar_scenes(self, scene, hide_overlaps)


class MockBackend:
    """Loopback mock for Qdrant and retrieval app APIs used during tests."""

    def __init__(self, collections, search_hits=None):
        self.collections = collections
        self.search_hits = search_hits or {}
        self.search_requests = []
        self._server = None
        self._thread = None

    def __enter__(self):
        backend = self

        class MockHandler(BaseHTTPRequestHandler):
            def log_message(self, format, *args):
                return

            def _read_json(self):
                length = int(self.headers.get("Content-Length", "0"))
                return json.loads(self.rfile.read(length)) if length else {}

            def _send_json(self, payload, status=200):
                raw = json.dumps(payload).encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def do_POST(self):
                body = self._read_json()
                if self.path.startswith("/collections/") and self.path.endswith("/points/scroll"):
                    collection = self.path.split("/")[2]
                    if collection not in backend.collections:
                        self._send_json({"status": "error"}, 404)
                        return
                    points = backend.collections[collection]
                    with_vector = body.get("with_vector", False)
                    out = [
                        {"id": p["id"], "payload": p["payload"], **({"vector": p["vector"]} if with_vector else {})}
                        for p in points
                    ]
                    self._send_json({"result": {"points": out, "next_page_offset": None}})
                    return
                if self.path.startswith("/collections/") and self.path.endswith("/points/query"):
                    collection = self.path.split("/")[2]
                    points = backend.collections.get(collection, [])
                    seed = body.get("query")
                    hits = [
                        {"id": p["id"], "score": 0.91 - 0.05 * idx}
                        for idx, p in enumerate(points)
                        if p["id"] != seed
                    ]
                    self._send_json({"result": {"points": hits}})
                    return
                if self.path == "/retrieval/scene-search":
                    backend.search_requests.append(body)
                    collection = body.get("collection")
                    hits = backend.search_hits.get(collection, [])
                    self._send_json({"hits": hits})
                    return
                self._send_json({"error": "Not found"}, 404)

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), MockHandler)
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()
        return self

    @property
    def url(self):
        return f"http://127.0.0.1:{self._server.server_port}"

    def __exit__(self, exc_type, exc, tb):
        self._server.shutdown()
        self._server.server_close()


class RunningVizServer:
    """Context manager running the real Index Visualization HTTP handler on an ephemeral port."""

    def __init__(self, handler_cls):
        self._handler_cls = handler_cls
        self._server = None
        self._thread = None

    def __enter__(self):
        self._server = ThreadingHTTPServer(("127.0.0.1", 0), self._handler_cls)
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()
        return self

    @property
    def url(self):
        return f"http://127.0.0.1:{self._server.server_port}"

    def __exit__(self, exc_type, exc, tb):
        self._server.shutdown()
        self._server.server_close()


def http_json(url, *, method="GET", body=None):
    data = json.dumps(body).encode("utf-8") if body is not None else None
    headers = {"Content-Type": "application/json"} if body is not None else {}
    req = Request(url, data=data, headers=headers, method=method)
    try:
        with urlopen(req, timeout=10) as resp:
            return resp.status, json.load(resp)
    except HTTPError as exc:
        return exc.code, json.load(exc)


@pytest.fixture
def fixture_env(tmp_path):
    passages = [
        {
            "id": "p-1",
            "book": "Volume One",
            "book_file": "vol1.epub",
            "chapter": "Chapter 1",
            "section": "ch01.xhtml",
            "paragraph": 1,
            "paragraph_end": 1,
            "part": 0,
            "part_end": 0,
            "text": "The archivist opened the ledger in the north wing.",
        },
        {
            "id": "p-2",
            "book": "Volume One",
            "book_file": "vol1.epub",
            "chapter": "Chapter 1",
            "section": "ch01.xhtml",
            "paragraph": 2,
            "paragraph_end": 2,
            "part": 0,
            "part_end": 0,
            "text": "The courier delivered a sealed map before dawn.",
        },
        {
            "id": "p-3",
            "book": "Volume Two",
            "book_file": "vol2.epub",
            "chapter": "Chapter 2",
            "section": "ch02.xhtml",
            "paragraph": 5,
            "paragraph_end": 5,
            "part": 0,
            "part_end": 0,
            "text": "The observatory log confirmed the second signal.",
        },
    ]

    legacy_events_path = tmp_path / "legacy_events.json"
    legacy_events_path.write_text(
        json.dumps([
            {"fact": "Legacy event: ledger opened.", "members": ["p-1"], "people": ["Archivist"]},
        ]),
        encoding="utf-8",
    )
    teacher_events_path = tmp_path / "teacher_events.json"
    teacher_events_path.write_text(
        json.dumps([
            {"fact": "Teacher event: sealed map delivered.", "members": ["p-2"], "people": ["Courier"]},
            {"fact": "Teacher event: second signal verified.", "members": ["p-3"], "people": ["Observer"]},
        ]),
        encoding="utf-8",
    )
    teacher_hierarchy_path = tmp_path / "teacher_hierarchy.json"
    teacher_hierarchy_path.write_text(
        json.dumps({
            "corpus_main_plotline": {
                "id": "cmp-1",
                "title": "Tracing the Hidden Signal Network",
                "summary": "Across both volumes, investigators connect the north-wing ledger to the observatory signal.",
                "members": ["p-1", "p-3"],
            },
            "corpus_subplots": [
                {
                    "id": "cs-1",
                    "title": "Courier Chain Across Borders",
                    "summary": "A parallel side story tracks how sealed maps move between regional couriers.",
                    "passage_ids": ["p-2"],
                }
            ],
            "corpus_reversals": [
                {
                    "id": "cr-1",
                    "kind": "false_premise_disproven",
                    "title": "Alleged Loss of the Archive Ledger",
                    "premise": "Authorities initially believed the archive ledger had been destroyed decades earlier.",
                    "held_by": "Regional council",
                    "reality": "The ledger remained intact in the north wing and matched the second observatory signal.",
                    "premise_members": ["p-1"],
                    "resolution_members": ["p-3"],
                },
                {
                    "id": "cr-2",
                    "kind": "dismissed_truth_confirmed",
                    "title": "Early Warning of a Second Transmission",
                    "premise": "A junior analyst's warning about a second scheduled signal was dismissed as noise.",
                    "held_by": ["Senior observers", "Archive committee"],
                    "reality": "The observatory log confirmed the second signal exactly as warned.",
                    "members": ["p-3"],
                },
            ],
            "documents": [
                {
                    "id": "doc-1",
                    "title": "Volume One",
                    "summary": "Document overview of the archive ledger and dawn delivery.",
                    "members": ["p-1", "p-2"],
                    "main_plotline": {
                        "id": "d1-main",
                        "title": "Uncovering the North-Wing Ledger",
                        "summary": "The archivist opens the ledger and receives a sealed map pointing to a wider network.",
                        "members": ["p-1", "p-2"],
                    },
                    "subplots": [
                        {
                            "id": "d1-sub-1",
                            "title": "Dawn Courier Exchange",
                            "summary": "A discreet handoff before sunrise establishes an unexpected courier contact.",
                            "passage_id": "p-2",
                        }
                    ],
                    "reversals": [
                        {
                            "id": "d1-rev-1",
                            "kind": "false_premise_disproven",
                            "title": "Routine Dawn Delivery",
                            "premise": "Staff assumed the dawn parcel was an ordinary supply manifest.",
                            "held_by": "Gatehouse clerks",
                            "reality": "The courier delivered a sealed map tied directly to the north-wing ledger.",
                            "premise_members": ["p-1"],
                            "resolution_members": ["p-2"],
                        }
                    ],
                    "chapters": [
                        {
                            "id": "ch-1",
                            "title": "Chapter 1",
                            "summary": "Chapter summary covering the north wing and sealed map.",
                            "members": ["p-1", "p-2"],
                            "scenes": [
                                {
                                    "id": "sc-1",
                                    "title": "North Wing Ledger",
                                    "summary": "The archivist opens the ledger in the north wing.",
                                    "passage_id": "p-1",
                                },
                                {
                                    "id": "sc-2",
                                    "title": "Dawn Delivery",
                                    "summary": "A courier delivers a sealed map before dawn.",
                                    "members": ["p-2"],
                                },
                            ],
                        }
                    ],
                },
                {
                    "id": "doc-2",
                    "title": "Volume Two",
                    "summary": "Document overview of the observatory signal confirmation.",
                    "main_plotline": {
                        "id": "d2-main",
                        "title": "Confirming the Second Signal",
                        "summary": "Observatory records corroborate the second transmission predicted by the ledger.",
                        "members": ["p-3"],
                    },
                    "subplots": [
                        {
                            "id": "d2-sub-1",
                            "title": "Observatory Calibration Notes",
                            "summary": "Side notes reveal how the instrument log captured faint timing anomalies.",
                            "members": ["p-3"],
                        }
                    ],
                    "chapters": [
                        {
                            "id": "ch-2",
                            "title": "Chapter 2",
                            "summary": "Chapter summary of the second signal log.",
                            "scenes": [
                                {
                                    "id": "sc-3",
                                    "title": "Observatory Confirmation",
                                    "summary": "The observatory log confirms the second signal.",
                                    "members": ["p-3"],
                                }
                            ],
                        }
                    ],
                },
            ],
        }),
        encoding="utf-8",
    )
    broken_hierarchy_path = tmp_path / "broken_hierarchy.json"
    broken_hierarchy_path.write_text(
        json.dumps({
            "corpus_main_plotline": {"summary": "Broken arc.", "members": ["missing-arc-passage"]},
            "documents": [],
        }),
        encoding="utf-8",
    )
    invalid_reversal_path = tmp_path / "invalid_reversal.json"
    invalid_reversal_path.write_text(
        json.dumps({
            "corpus_reversals": [
                {"kind": "unsupported_kind", "premise": "x", "reality": "y"}
            ],
            "documents": [],
        }),
        encoding="utf-8",
    )
    minimal_hierarchy_path = tmp_path / "minimal_hierarchy.json"
    minimal_hierarchy_path.write_text(
        json.dumps({
            "documents": [
                {
                    "id": "doc-min",
                    "title": "Minimal Volume",
                    "summary": "No arcs or reversals.",
                    "chapters": [
                        {
                            "title": "Chapter 1",
                            "summary": "Plain summary.",
                            "scenes": [{"summary": "Plain scene.", "members": ["p-1"]}],
                        }
                    ],
                }
            ]
        }),
        encoding="utf-8",
    )

    legacy_collection = "corpus_passages_v1"
    legacy_scene_collection = f"{legacy_collection}_scenes_legacy"
    teacher_scene_collection = "teacher_hierarchical_scenes_v1"
    broken_scene_collection = "teacher_broken_scenes_v1"

    collections = {
        legacy_scene_collection: [
            {"id": "ls-1", "payload": {"summary": "Legacy scene one summary.", "members": ["p-1"]}, "vector": [1.0, 0.0, 0.0]},
            {"id": "ls-2", "payload": {"summary": "Legacy scene two summary.", "members": ["p-2"]}, "vector": [0.0, 1.0, 0.0]},
        ],
        teacher_scene_collection: [
            {"id": "ts-1", "payload": {"summary": "Teacher scene alpha summary.", "members": ["p-1", "p-2"]}, "vector": [0.9, 0.1, 0.0]},
            {"id": "ts-2", "payload": {"summary": "Teacher scene beta summary.", "members": ["p-3"]}, "vector": [0.1, 0.9, 0.2]},
        ],
        broken_scene_collection: [
            {"id": "bs-1", "payload": {"summary": "Broken scene.", "members": ["missing-id"]}, "vector": [1.0, 0.0]},
        ],
    }
    search_hits = {
        legacy_scene_collection: [{"id": "ls-1", "cosine_similarity": 0.88}],
        teacher_scene_collection: [{"id": "ts-2", "cosine_similarity": 0.95}],
    }

    with MockBackend(collections, search_hits) as backend:
        legacy_catalog = FakeCatalog(
            snapshot="legacy_cards.json",
            collection=legacy_collection,
            qdrant_url=backend.url,
            cards=[
                {
                    "key": "archivist",
                    "name": "Archivist",
                    "types": ["person"],
                    "mentions": 4,
                    "aliases": ["Keeper"],
                    "members": ["p-1"],
                    "facts": ["Legacy claim about the ledger."],
                }
            ],
            passages=passages,
            scene_collection=legacy_scene_collection,
            events_path=legacy_events_path,
        )
        compared_catalog = FakeCatalog(
            snapshot="ec2_compared_artifact",
            collection=legacy_collection,
            qdrant_url=backend.url,
            cards=[
                {
                    "key": "archivist",
                    "name": "Archivist (Compared)",
                    "types": ["person"],
                    "mentions": 5,
                    "aliases": [],
                    "members": ["p-1"],
                    "facts": ["Compared legacy claim."],
                }
            ],
            passages=passages,
            model="compare-model",
        )
        teacher_catalog = FakeCatalog(
            snapshot="ec2_teacher_artifact",
            collection=legacy_collection,
            qdrant_url=backend.url,
            cards=[
                {
                    "key": "courier",
                    "name": "Courier",
                    "types": ["person"],
                    "mentions": 9,
                    "aliases": ["Night Runner"],
                    "members": ["p-2"],
                    "facts": ["Teacher-generated claim about the sealed map."],
                },
                {
                    "key": "observer",
                    "name": "Observer",
                    "types": ["person"],
                    "mentions": 6,
                    "aliases": ["Signal Watcher"],
                    "members": ["p-3"],
                    "facts": ["Teacher-generated claim about the observatory log."],
                },
            ],
            passages=passages,
            scene_collection=teacher_scene_collection,
            model="teacher-model",
        )
        yield {
            "backend": backend,
            "legacy_catalog": legacy_catalog,
            "compared_catalog": compared_catalog,
            "teacher_catalog": teacher_catalog,
            "teacher_events_path": teacher_events_path,
            "teacher_hierarchy_path": teacher_hierarchy_path,
            "broken_hierarchy_path": broken_hierarchy_path,
            "invalid_reversal_path": invalid_reversal_path,
            "minimal_hierarchy_path": minimal_hierarchy_path,
            "legacy_scene_collection": legacy_scene_collection,
            "teacher_scene_collection": teacher_scene_collection,
            "broken_scene_collection": broken_scene_collection,
        }


def test_cli_arg_parser_supports_additive_teacher_flags():
    parser = SERVER.build_arg_parser()
    defaults = parser.parse_args([])
    assert defaults.teacher_entity_index is None
    assert defaults.teacher_events is None
    assert defaults.teacher_scenes is None
    assert defaults.teacher_hierarchy is None

    parsed = parser.parse_args([
        "--port", "8999",
        "--compare-entity-index", "ec2_legacy_compare",
        "--teacher-entity-index", "ec2_teacher_1",
        "--teacher-events", "/tmp/teacher-events.json",
        "--teacher-scenes", "teacher_scenes_v1",
        "--teacher-hierarchy", "/tmp/teacher-hierarchy.json",
    ])
    assert parsed.port == 8999
    assert parsed.compare_entity_index == "ec2_legacy_compare"
    assert parsed.teacher_entity_index == "ec2_teacher_1"
    assert parsed.teacher_events == Path("/tmp/teacher-events.json")
    assert parsed.teacher_scenes == "teacher_scenes_v1"
    assert parsed.teacher_hierarchy == Path("/tmp/teacher-hierarchy.json")


def test_legacy_only_mode_preserves_all_legacy_routes_and_rejects_teacher(fixture_env):
    legacy = fixture_env["legacy_catalog"]
    compared = fixture_env["compared_catalog"]
    backend = fixture_env["backend"]
    catalogs = {"current": legacy, "ec2_compared_artifact": compared}
    indexes = [
        SERVER.describe_index("current", legacy, "Current index"),
        SERVER.describe_index("ec2_compared_artifact", compared, "compare-model (new)"),
    ]
    handler = SERVER.handler_for(catalogs, default="current", indexes=indexes, app_url=backend.url)

    with RunningVizServer(handler) as viz:
        status, versions = http_json(f"{viz.url}/api/versions")
        assert status == 200
        assert versions["default"] == "legacy"
        assert versions["has_teacher"] is False
        assert [v["id"] for v in versions["versions"]] == ["legacy"]
        assert len(versions["versions"][0]["links"]) == 7

        status, idx_meta = http_json(f"{viz.url}/api/indexes")
        assert status == 200
        assert idx_meta["default"] == "current"
        assert "version" not in idx_meta
        assert [i["id"] for i in idx_meta["indexes"]] == ["current", "ec2_compared_artifact"]

        status, idx_data = http_json(f"{viz.url}/api/index")
        assert status == 200
        assert idx_data["snapshot"] == "legacy_cards.json"
        assert "version" not in idx_data

        status, events_cat = http_json(f"{viz.url}/api/events/catalog")
        assert status == 200
        assert events_cat["snapshot"] == "legacy_events.json"
        assert "version" not in events_cat

        status, scenes_data = http_json(f"{viz.url}/api/scenes")
        assert status == 200
        assert scenes_data["collection"] == fixture_env["legacy_scene_collection"]
        assert [s["id"] for s in scenes_data["scenes"]] == ["ls-1", "ls-2"]

        status, search_res = http_json(
            f"{viz.url}/api/scene-search", method="POST", body={"query": "ledger", "k": 5}
        )
        assert status == 200
        assert search_res["hits"][0]["id"] == "ls-1"
        assert backend.search_requests[-1]["collection"] == fixture_env["legacy_scene_collection"]

        for endpoint in (
            "/api/indexes?version=teacher",
            "/api/index?version=teacher",
            "/api/card/archivist?version=teacher",
            "/api/passage/p-1?version=teacher",
            "/api/events?version=teacher",
            "/api/events/catalog?version=teacher",
            "/api/scenes?version=teacher",
            "/api/scene-map?version=teacher",
            "/api/scene-neighbors/ls-1?version=teacher",
            "/api/hierarchy",
            "/api/hierarchy?version=teacher",
        ):
            code, err = http_json(f"{viz.url}{endpoint}")
            assert code == 404, endpoint
            assert "error" in err

        code, err = http_json(
            f"{viz.url}/api/scene-search?version=teacher", method="POST", body={"query": "ledger", "k": 5}
        )
        assert code == 404
        assert "error" in err

        code, err = http_json(f"{viz.url}/api/index?version=bogus")
        assert code == 400
        assert err["error"] == "Unknown version."

        code, legacy_explicit = http_json(f"{viz.url}/api/index?version=legacy")
        assert code == 200
        assert legacy_explicit["snapshot"] == "legacy_cards.json"


def test_partial_teacher_mode_exposes_only_configured_indexes(fixture_env):
    legacy = fixture_env["legacy_catalog"]
    backend = fixture_env["backend"]

    # Case 1: Only teacher events configured (no teacher entity cards, no teacher scenes)
    teacher_events_only = SERVER.TeacherVersion(
        events_catalog=legacy,
        events_path=fixture_env["teacher_events_path"],
    )
    handler = SERVER.handler_for(
        {"current": legacy},
        default="current",
        indexes=[SERVER.describe_index("current", legacy, "Current index")],
        app_url=backend.url,
        teacher=teacher_events_only,
    )
    with RunningVizServer(handler) as viz:
        status, versions = http_json(f"{viz.url}/api/versions")
        assert status == 200
        assert versions["has_teacher"] is True
        teacher_entry = next(v for v in versions["versions"] if v["id"] == "teacher")
        assert teacher_entry["label"] == "Teacher-Generated"
        assert teacher_entry["links"] == [
            {"id": "extracted-events", "label": "Extracted Events", "href": "/extracted-events?version=teacher"}
        ]

        status, ev_cat = http_json(f"{viz.url}/api/events/catalog?version=teacher")
        assert status == 200
        assert ev_cat["snapshot"] == "teacher_events.json"
        assert ev_cat["version"] == "teacher"
        assert ev_cat["entity_cards_version"] == ""

        status, ev_rows = http_json(f"{viz.url}/api/events?version=teacher")
        assert status == 200
        assert ev_rows["total"] == 2
        assert "Teacher event" in ev_rows["events"][0]["fact"]

        assert http_json(f"{viz.url}/api/index?version=teacher")[0] == 404
        assert http_json(f"{viz.url}/api/scenes?version=teacher")[0] == 404
        assert http_json(f"{viz.url}/api/hierarchy?version=teacher")[0] == 404

    # Case 2: Only teacher hierarchy configured (no teacher entity cards, scenes, or events)
    teacher_hierarchy_only = SERVER.TeacherVersion(
        hierarchy_catalog=legacy,
        hierarchy_path=fixture_env["teacher_hierarchy_path"],
    )
    handler2 = SERVER.handler_for(
        {"current": legacy},
        default="current",
        indexes=[SERVER.describe_index("current", legacy, "Current index")],
        app_url=backend.url,
        teacher=teacher_hierarchy_only,
    )
    with RunningVizServer(handler2) as viz:
        status, versions = http_json(f"{viz.url}/api/versions")
        assert status == 200
        assert versions["has_teacher"] is True
        teacher_entry = next(v for v in versions["versions"] if v["id"] == "teacher")
        assert teacher_entry["links"] == [
            {
                "id": "hierarchical-summaries",
                "label": "Hierarchical Summaries",
                "href": "/hierarchical-summaries?version=teacher",
            }
        ]
        # Legacy version does not expose /api/hierarchy
        assert http_json(f"{viz.url}/api/hierarchy")[0] == 404
        assert http_json(f"{viz.url}/api/hierarchy?version=bogus")[0] == 400

        status, h_data = http_json(f"{viz.url}/api/hierarchy?version=teacher")
        assert status == 200
        assert h_data["snapshot"] == "teacher_hierarchy.json"
        assert h_data["version"] == "teacher"
        assert h_data["entity_cards_version"] == ""
        assert h_data["counts"] == {
            "documents": 2,
            "chapters": 2,
            "scenes": 3,
            "corpus_subplots": 1,
            "document_subplots": 2,
            "corpus_reversals": 2,
            "document_reversals": 1,
        }
        assert h_data["corpus_main_plotline"]["title"] == "Tracing the Hidden Signal Network"
        assert [p["id"] for p in h_data["corpus_main_plotline"]["passages"]] == ["p-1", "p-3"]
        assert len(h_data["corpus_subplots"]) == 1
        assert [p["id"] for p in h_data["corpus_subplots"][0]["passages"]] == ["p-2"]
        assert [r["kind"] for r in h_data["corpus_reversals"]] == [
            "false_premise_disproven",
            "dismissed_truth_confirmed",
        ]
        assert h_data["corpus_reversals"][0]["held_by"] == "Regional council"
        assert [p["id"] for p in h_data["corpus_reversals"][0]["premise_passages"]] == ["p-1"]
        assert [p["id"] for p in h_data["corpus_reversals"][0]["resolution_passages"]] == ["p-3"]
        assert h_data["corpus_reversals"][1]["held_by"] == "Senior observers, Archive committee"
        assert [p["id"] for p in h_data["corpus_reversals"][1]["passages"]] == ["p-3"]
        assert h_data["documents"][0]["main_plotline"]["title"] == "Uncovering the North-Wing Ledger"
        assert len(h_data["documents"][0]["subplots"]) == 1
        assert len(h_data["documents"][0]["reversals"]) == 1
        assert h_data["documents"][0]["reversals"][0]["kind"] == "false_premise_disproven"
        assert [p["id"] for p in h_data["documents"][0]["reversals"][0]["resolution_passages"]] == ["p-2"]
        assert h_data["documents"][1]["reversals"] == []
        first_scene = h_data["documents"][0]["chapters"][0]["scenes"][0]
        assert first_scene["title"] == "North Wing Ledger"
        assert [p["id"] for p in first_scene["passages"]] == ["p-1"]


def test_full_multi_version_mode_isolates_legacy_and_teacher_routes(fixture_env):
    legacy = fixture_env["legacy_catalog"]
    compared = fixture_env["compared_catalog"]
    teacher_cards = fixture_env["teacher_catalog"]
    backend = fixture_env["backend"]

    teacher = SERVER.TeacherVersion(
        entity_catalogs={"ec2_teacher_artifact": teacher_cards},
        entity_default="ec2_teacher_artifact",
        entity_indexes=[SERVER.describe_index("ec2_teacher_artifact", teacher_cards, teacher_cards.model)],
        events_catalog=teacher_cards,
        events_path=fixture_env["teacher_events_path"],
        scene_catalog=teacher_cards,
        scene_collection=fixture_env["teacher_scene_collection"],
        hierarchy_catalog=teacher_cards,
        hierarchy_path=fixture_env["teacher_hierarchy_path"],
    )
    handler = SERVER.handler_for(
        {"current": legacy, "ec2_compared_artifact": compared},
        default="current",
        indexes=[
            SERVER.describe_index("current", legacy, "Current index"),
            SERVER.describe_index("ec2_compared_artifact", compared, "compare-model (new)"),
        ],
        app_url=backend.url,
        teacher=teacher,
    )

    with RunningVizServer(handler) as viz:
        status, versions = http_json(f"{viz.url}/api/versions")
        assert status == 200
        assert versions["default"] == "legacy"
        assert versions["has_teacher"] is True
        teacher_entry = next(v for v in versions["versions"] if v["id"] == "teacher")
        assert [link["id"] for link in teacher_entry["links"]] == [
            "entity-cards",
            "scene-summary-embeddings",
            "hierarchical-summaries",
            "extracted-events",
        ]
        assert all(link["href"].endswith("?version=teacher") for link in teacher_entry["links"])

        # Entity cards: legacy vs teacher
        status, leg_idx = http_json(f"{viz.url}/api/index")
        assert status == 200
        assert [c["key"] for c in leg_idx["cards"]] == ["archivist"]

        status, cmp_idx = http_json(f"{viz.url}/api/index?index=ec2_compared_artifact")
        assert status == 200
        assert cmp_idx["cards"][0]["name"] == "Archivist (Compared)"

        status, t_indexes = http_json(f"{viz.url}/api/indexes?version=teacher")
        assert status == 200
        assert t_indexes["default"] == "ec2_teacher_artifact"
        assert t_indexes["version"] == "teacher"
        assert len(t_indexes["indexes"]) == 1

        status, t_idx = http_json(f"{viz.url}/api/index?version=teacher")
        assert status == 200
        assert t_idx["version"] == "teacher"
        assert {c["key"] for c in t_idx["cards"]} == {"courier", "observer"}

        status, t_card = http_json(f"{viz.url}/api/card/courier?version=teacher")
        assert status == 200
        assert t_card["claims"][0]["text"] == "Teacher-generated claim about the sealed map."

        status, t_passage = http_json(f"{viz.url}/api/passage/p-2?version=teacher")
        assert status == 200
        assert [c["key"] for c in t_passage["cards"]] == ["courier"]

        # Events: legacy vs teacher (teacher expands aliases via teacher entity catalog)
        status, leg_ev = http_json(f"{viz.url}/api/events")
        assert status == 200
        assert leg_ev["total"] == 1
        assert leg_ev["events"][0]["fact"] == "Legacy event: ledger opened."

        status, t_ev_cat = http_json(f"{viz.url}/api/events/catalog?version=teacher")
        assert status == 200
        assert t_ev_cat["entity_cards_version"] == "teacher"
        assert "card:courier" in t_ev_cat["names"]
        assert "Night Runner" in t_ev_cat["names"]["card:courier"]["aliases"]

        status, t_ev = http_json(f"{viz.url}/api/events?version=teacher&name=card:courier")
        assert status == 200
        assert t_ev["total"] == 1
        assert t_ev["events"][0]["fact"] == "Teacher event: sealed map delivered."

        # Scenes: legacy vs teacher (accepts arbitrary teacher collection name)
        status, leg_scenes = http_json(f"{viz.url}/api/scenes")
        assert status == 200
        assert leg_scenes["collection"] == fixture_env["legacy_scene_collection"]

        status, t_scenes = http_json(f"{viz.url}/api/scenes?version=teacher")
        assert status == 200
        assert t_scenes["collection"] == fixture_env["teacher_scene_collection"]
        assert t_scenes["version"] == "teacher"
        assert t_scenes["entity_cards_version"] == "teacher"
        assert [s["id"] for s in t_scenes["scenes"]] == ["ts-1", "ts-2"]

        status, t_map = http_json(f"{viz.url}/api/scene-map?version=teacher")
        assert status == 200
        assert [pt["id"] for pt in t_map] == ["ts-1", "ts-2"]

        status, t_neighbors = http_json(f"{viz.url}/api/scene-neighbors/ts-1?version=teacher")
        assert status == 200
        assert t_neighbors[0]["id"] == "ts-2"

        status, t_search = http_json(
            f"{viz.url}/api/scene-search?version=teacher", method="POST", body={"query": "signal", "k": 5}
        )
        assert status == 200
        assert t_search["hits"][0]["id"] == "ts-2"
        assert backend.search_requests[-1]["collection"] == fixture_env["teacher_scene_collection"]

        # Fallback version in POST body
        status, t_search_body = http_json(
            f"{viz.url}/api/scene-search", method="POST", body={"query": "signal", "k": 5, "version": "teacher"}
        )
        assert status == 200
        assert t_search_body["hits"][0]["id"] == "ts-2"

        # Unknown version in POST scene-search
        status, bad_search = http_json(
            f"{viz.url}/api/scene-search?version=other", method="POST", body={"query": "signal", "k": 5}
        )
        assert status == 400
        assert bad_search["error"] == "Unknown version."

        # Hierarchy in full multi-version mode links passages to teacher entity cards
        status, h_data = http_json(f"{viz.url}/api/hierarchy?version=teacher")
        assert status == 200
        assert h_data["entity_cards_version"] == "teacher"
        assert h_data["counts"] == {
            "documents": 2,
            "chapters": 2,
            "scenes": 3,
            "corpus_subplots": 1,
            "document_subplots": 2,
            "corpus_reversals": 2,
            "document_reversals": 1,
        }
        assert h_data["corpus_main_plotline"]["id"] == "cmp-1"
        assert len(h_data["corpus_reversals"]) == 2
        assert h_data["documents"][1]["main_plotline"]["id"] == "d2-main"
        assert http_json(f"{viz.url}/api/hierarchy")[0] == 404


def test_teacher_hierarchy_returns_503_when_passage_ids_are_missing(fixture_env):
    legacy = fixture_env["legacy_catalog"]
    backend = fixture_env["backend"]
    for bad_path in (fixture_env["broken_hierarchy_path"], fixture_env["invalid_reversal_path"]):
        teacher = SERVER.TeacherVersion(
            hierarchy_catalog=legacy,
            hierarchy_path=bad_path,
        )
        handler = SERVER.handler_for(
            {"current": legacy},
            default="current",
            indexes=[SERVER.describe_index("current", legacy, "Current index")],
            app_url=backend.url,
            teacher=teacher,
        )
        with RunningVizServer(handler) as viz:
            code, payload = http_json(f"{viz.url}/api/hierarchy?version=teacher")
            assert code == 503
            assert "hierarchy" in payload["error"].lower()


def test_teacher_hierarchy_backwards_compatible_when_reversals_omitted(fixture_env):
    legacy = fixture_env["legacy_catalog"]
    backend = fixture_env["backend"]
    teacher = SERVER.TeacherVersion(
        hierarchy_catalog=legacy,
        hierarchy_path=fixture_env["minimal_hierarchy_path"],
    )
    handler = SERVER.handler_for(
        {"current": legacy},
        default="current",
        indexes=[SERVER.describe_index("current", legacy, "Current index")],
        app_url=backend.url,
        teacher=teacher,
    )
    with RunningVizServer(handler) as viz:
        status, h_data = http_json(f"{viz.url}/api/hierarchy?version=teacher")
        assert status == 200
        assert h_data["corpus_main_plotline"] is None
        assert h_data["corpus_subplots"] == []
        assert h_data["corpus_reversals"] == []
        assert h_data["documents"][0]["reversals"] == []
        assert h_data["counts"]["corpus_reversals"] == 0
        assert h_data["counts"]["document_reversals"] == 0


def test_teacher_scenes_returns_503_when_passage_ids_are_missing(fixture_env):
    legacy = fixture_env["legacy_catalog"]
    backend = fixture_env["backend"]
    teacher = SERVER.TeacherVersion(
        scene_catalog=legacy,
        scene_collection=fixture_env["broken_scene_collection"],
    )
    handler = SERVER.handler_for(
        {"current": legacy},
        default="current",
        indexes=[SERVER.describe_index("current", legacy, "Current index")],
        app_url=backend.url,
        teacher=teacher,
    )
    with RunningVizServer(handler) as viz:
        code, payload = http_json(f"{viz.url}/api/scenes?version=teacher")
        assert code == 503
        assert "scene" in payload["error"].lower()


def test_browser_home_and_versioned_pages_end_to_end(fixture_env):
    playwright_sync = pytest.importorskip("playwright.sync_api")
    legacy = fixture_env["legacy_catalog"]
    teacher_cards = fixture_env["teacher_catalog"]
    backend = fixture_env["backend"]

    with playwright_sync.sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        try:
            # 1. Legacy-only mode: no version tabs, only the 7 legacy links, zero headings/descriptions
            legacy_handler = SERVER.handler_for(
                {"current": legacy},
                default="current",
                indexes=[SERVER.describe_index("current", legacy, "Current index")],
                app_url=backend.url,
            )
            with RunningVizServer(legacy_handler) as viz:
                page = browser.new_page()
                page.goto(f"{viz.url}/", wait_until="networkidle")
                assert page.locator("#version-tabs").is_hidden()
                assert page.locator("h1, h2, h3, h4, h5, h6, p").count() == 0
                links = page.locator("#index-list a").all_text_contents()
                assert len(links) == 7
                assert "Entity cards" in links

                # Even with ?version=teacher in legacy-only mode, tab bar remains hidden
                page.goto(f"{viz.url}/?version=teacher", wait_until="networkidle")
                assert page.locator("#version-tabs").is_hidden()
                assert page.locator("#index-list a").count() == 7
                page.close()

            # 2. Partial teacher mode: entity cards + events only (no scenes placeholder)
            partial_teacher = SERVER.TeacherVersion(
                entity_catalogs={"ec2_teacher_artifact": teacher_cards},
                entity_default="ec2_teacher_artifact",
                entity_indexes=[SERVER.describe_index("ec2_teacher_artifact", teacher_cards, teacher_cards.model)],
                events_catalog=teacher_cards,
                events_path=fixture_env["teacher_events_path"],
            )
            partial_handler = SERVER.handler_for(
                {"current": legacy},
                default="current",
                indexes=[SERVER.describe_index("current", legacy, "Current index")],
                app_url=backend.url,
                teacher=partial_teacher,
            )
            with RunningVizServer(partial_handler) as viz:
                page = browser.new_page()
                page.goto(f"{viz.url}/", wait_until="networkidle")
                assert page.locator("#version-tabs").is_visible()
                assert page.locator("h1, h2, h3, h4, h5, h6, p").count() == 0
                assert page.locator('#version-tabs a[data-version="legacy"]').get_attribute("aria-current") == "page"
                assert page.locator("#index-list a").count() == 7

                page.click('#version-tabs a[data-version="teacher"]')
                assert page.url.endswith("/?version=teacher")
                assert page.locator('#version-tabs a[data-version="teacher"]').get_attribute("aria-current") == "page"
                assert page.locator("h1, h2, h3, h4, h5, h6, p").count() == 0
                teacher_links = page.locator("#index-list a").all_text_contents()
                assert teacher_links == ["Entity cards", "Extracted Events"]
                page.close()

            # 3. Full multi-version mode: navigate home -> each teacher visualization -> back to teacher tab
            full_teacher = SERVER.TeacherVersion(
                entity_catalogs={"ec2_teacher_artifact": teacher_cards},
                entity_default="ec2_teacher_artifact",
                entity_indexes=[SERVER.describe_index("ec2_teacher_artifact", teacher_cards, teacher_cards.model)],
                events_catalog=teacher_cards,
                events_path=fixture_env["teacher_events_path"],
                scene_catalog=teacher_cards,
                scene_collection=fixture_env["teacher_scene_collection"],
                hierarchy_catalog=teacher_cards,
                hierarchy_path=fixture_env["teacher_hierarchy_path"],
            )
            full_handler = SERVER.handler_for(
                {"current": legacy},
                default="current",
                indexes=[SERVER.describe_index("current", legacy, "Current index")],
                app_url=backend.url,
                teacher=full_teacher,
            )
            with RunningVizServer(full_handler) as viz:
                page = browser.new_page()
                page.goto(f"{viz.url}/?version=teacher", wait_until="networkidle")
                assert page.locator("#index-list a").all_text_contents() == [
                    "Entity cards",
                    "Scene Summary Embeddings",
                    "Hierarchical Summaries",
                    "Extracted Events",
                ]

                # Entity cards (Teacher-Generated)
                page.click('#index-list a:has-text("Entity cards")')
                page.wait_for_selector("#results a")
                assert "?version=teacher" in page.url
                assert page.locator(".masthead h1 .version-badge").text_content() == "Teacher-Generated"
                assert page.locator(".index-navigation a").get_attribute("href") == "/?version=teacher"
                directory_text = page.locator("#results").text_content()
                assert "Courier" in directory_text
                assert "Archivist" not in directory_text
                page.click('#results a:has-text("Courier")')
                page.wait_for_selector("#card h2")
                assert "Teacher-generated claim about the sealed map." in page.locator("#card").text_content()

                # Back to Teacher-Generated tab via "All indexes"
                page.click(".index-navigation a")
                page.wait_for_selector('#version-tabs a[data-version="teacher"][aria-current="page"]')
                assert page.url.endswith("/?version=teacher")

                # Extracted Events (Teacher-Generated)
                page.click('#index-list a:has-text("Extracted Events")')
                page.wait_for_selector(".event-record")
                assert "?version=teacher" in page.url
                assert page.locator(".masthead > a").get_attribute("href") == "/?version=teacher"
                events_text = page.locator("#event-results").text_content()
                assert "Teacher event: sealed map delivered." in events_text
                assert "Legacy event" not in events_text
                # Filtering preserves version=teacher
                page.fill("#event-query", "signal")
                page.click("#event-filters button")
                playwright_sync.expect(page.locator("#events-status")).to_contain_text("1 of 1")
                assert "version=teacher" in page.url
                # Source passage links route to teacher entity cards
                first_source_href = page.locator(".event-record details a").first.get_attribute("href")
                assert first_source_href.startswith("/entity-cards?version=teacher#")

                # Back to Teacher-Generated tab and open Scene Summary Embeddings
                page.click(".masthead > a")
                page.wait_for_selector('#version-tabs a[data-version="teacher"][aria-current="page"]')
                page.click('#index-list a:has-text("Scene Summary Embeddings")')
                page.wait_for_selector("#selected-scene h2")
                assert "?version=teacher" in page.url
                assert page.locator(".masthead > a").get_attribute("href") == "/?version=teacher"
                assert "Teacher scene alpha summary." in page.locator("#selected-scene").text_content()
                assert fixture_env["teacher_scene_collection"] in page.locator("#scene-source").text_content()
                scene_source_href = page.locator("#selected-scene details a").first.get_attribute("href")
                assert scene_source_href.startswith("/entity-cards?version=teacher#")

                # Switch to Embedding Map and verify canvas renders teacher scenes
                page.click('[data-view="map"]')
                playwright_sync.expect(page.locator("#scene-map-status")).to_contain_text("2 scenes")
                assert page.locator("#scene-plot").is_visible()

                # Back to Teacher-Generated tab and open Hierarchical Summaries
                page.click(".masthead > a")
                page.wait_for_selector('#version-tabs a[data-version="teacher"][aria-current="page"]')
                page.click('#index-list a:has-text("Hierarchical Summaries")')
                page.wait_for_selector(".hierarchy-doc")
                assert "?version=teacher" in page.url
                assert page.locator(".masthead h1 .version-badge").text_content() == "Teacher-Generated"
                assert page.locator(".masthead > a").get_attribute("href") == "/?version=teacher"
                assert page.locator(".hierarchy-corpus").count() == 1
                assert page.locator('[data-arc-kind="corpus-main"]').count() == 1
                assert page.locator('[data-arc-kind="corpus-subplot"]').count() == 1
                assert page.locator('[data-arc-kind="document-main"]').count() == 2
                assert page.locator('[data-arc-kind="document-subplot"]').count() == 2
                assert page.locator('[data-reversal-scope="corpus"][data-reversal-kind="false_premise_disproven"]').count() == 1
                assert page.locator('[data-reversal-scope="corpus"][data-reversal-kind="dismissed_truth_confirmed"]').count() == 1
                assert page.locator('[data-reversal-scope="document"][data-reversal-kind="false_premise_disproven"]').count() == 1
                assert page.locator(".hierarchy-doc").count() == 2
                assert page.locator(".hierarchy-scene").count() == 3

                # Click grounded resolution passage chip on a corpus reversal
                page.locator('[data-reversal-scope="corpus"][data-reversal-kind="false_premise_disproven"] button[data-passage-id="p-3"]').click()
                playwright_sync.expect(page.locator("#hierarchy-reader")).to_contain_text(
                    "The observatory log confirmed the second signal."
                )

                # Click grounded resolution passage chip on a document reversal
                page.locator('[data-reversal-scope="document"] button[data-passage-id="p-2"]').click()
                playwright_sync.expect(page.locator("#hierarchy-reader")).to_contain_text(
                    "The courier delivered a sealed map before dawn."
                )
                open_href = page.locator('#hierarchy-reader a:has-text("Open in Entity cards")').get_attribute("href")
                assert open_href.startswith("/entity-cards?version=teacher#")

                # Filter summaries by a reversal-only held_by term
                page.fill("#hierarchy-query", "Regional council")
                assert page.locator('[data-reversal-scope="corpus"]').count() == 1
                assert page.locator(".hierarchy-doc").count() == 0

                # Filter summaries by a corpus-subplot-only term
                page.fill("#hierarchy-query", "regional couriers")
                assert page.locator('[data-arc-kind="corpus-subplot"]').count() == 1
                assert page.locator(".hierarchy-doc").count() == 0

                # Filter summaries by a document/scene term
                page.fill("#hierarchy-query", "observatory")
                playwright_sync.expect(page.locator("#hierarchy-status")).to_contain_text("1 of 2 documents")
                assert page.locator(".hierarchy-doc").count() == 1
                assert page.locator(".hierarchy-scene").count() == 1

                # Clear search, filter by single document (hides corpus arcs/reversals, keeps document ones)
                page.fill("#hierarchy-query", "")
                page.select_option("#hierarchy-document", "doc-1")
                assert page.locator(".hierarchy-corpus").count() == 0
                assert page.locator(".hierarchy-doc").count() == 1
                assert page.locator('[data-arc-kind="document-main"]').count() == 1
                assert page.locator('[data-arc-kind="document-subplot"]').count() == 1
                assert page.locator('[data-reversal-scope="document"]').count() == 1

                # Return via "All indexes"
                page.click(".masthead > a")
                page.wait_for_selector('#version-tabs a[data-version="teacher"][aria-current="page"]')
                assert page.url.endswith("/?version=teacher")

                # Legacy views remain 100% untouched on the same server
                page.goto(f"{viz.url}/entity-cards", wait_until="networkidle")
                page.wait_for_selector("#results a")
                assert page.locator(".masthead h1 .version-badge").count() == 0
                assert page.locator(".index-navigation a").get_attribute("href") == "/"
                assert "Archivist" in page.locator("#results").text_content()
                assert "Courier" not in page.locator("#results").text_content()
                page.close()
        finally:
            browser.close()
