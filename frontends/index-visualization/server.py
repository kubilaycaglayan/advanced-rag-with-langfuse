"""Read-only, loopback-only Millennium Index Visualization frontend."""
import argparse
from collections import defaultdict
from functools import cached_property
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
from xml.etree import ElementTree
from zipfile import BadZipFile, ZipFile
import re
import sys
from urllib.error import HTTPError
from urllib.parse import parse_qs, quote, unquote, urlsplit
from urllib.request import Request, urlopen

STATIC = Path(__file__).resolve().parent / "static"
ROOT = STATIC.parents[2]
DATA = ROOT / "data" / "millennium"
BOOKS = ROOT / "corpora" / "millennium" / "books"
DEFAULT_CARDS = "millennium_books_6ceed065d4141e932cac_entities_068793a427c6.json"
DEFAULT_EVENTS = "millennium_books_a7ebc5a988df037cd2ee_events_a81e895eff71.json"
EVENT_PAGE_SIZE = 20
DEFAULT_SCENES = "millennium_books_6ceed065d4141e932cac_scenes_d267667d8462"
DEFAULT_CHAT_MODELS = [
    {"id": "q4", "label": "Q4", "model": "qwen3-8b:v2.33-distill-zeroprose-q4km"},
    {"id": "q8", "label": "Q8", "model": "qwen3-8b:v2.33-distill-zeroprose-q8"},
]


BOOK_ORDER = {
    "The Girl with the Dragon Tattoo": 0,
    "The Girl Who Played with Fire": 1,
    "The Girl Who Kicked the Hornet's Nest": 2,
}


def scroll_points(qdrant, collection, *, vectors=False):
    url = f"{qdrant.rstrip('/')}/collections/{quote(collection, safe='')}/points/scroll"
    body = {"limit": 256, "with_payload": True, "with_vector": vectors}
    while True:
        request = Request(url, json.dumps(body).encode(), {"Content-Type": "application/json"})
        with urlopen(request, timeout=15) as response:
            result = json.load(response)["result"]
        for point in result["points"]:
            yield point
        if result["next_page_offset"] is None:
            break
        body["offset"] = result["next_page_offset"]


def load_passages(qdrant, collection):
    for point in scroll_points(qdrant, collection):
        yield point["payload"] | {"id": str(point["id"])}


def section_order(epub):
    """Read the same EPUB spine that passage extraction traverses."""
    with ZipFile(epub) as archive:
        container = ElementTree.fromstring(archive.read("META-INF/container.xml"))
        package_path = container.find(".//{*}rootfile").attrib["full-path"]
        package = ElementTree.fromstring(archive.read(package_path))
    sections = {item.attrib["id"]: unquote(item.attrib["href"])
                for item in package.findall("./{*}manifest/{*}item")}
    return {sections[item.attrib["idref"]]: index
            for index, item in enumerate(package.findall("./{*}spine/{*}itemref"))}


class Catalog:
    def __init__(self, cards_path, cache_path, qdrant, books=BOOKS, scene_collection=None, events_path=None):
        self.qdrant = qdrant.rstrip("/")
        self.scene_collection = scene_collection
        self.events_path = events_path
        self.collection = cards_path.name.partition("_entities_")[0]
        if not re.fullmatch(r"millennium_books_[a-f0-9]+_entities_[a-f0-9]+\.json", cards_path.name):
            raise ValueError("Expected a Millennium entity card filename")
        snapshot = json.loads(cards_path.read_text(encoding="utf-8"))
        self.cards = {card["key"]: card for card in snapshot["cards"]}
        self.card_links = defaultdict(set)
        self.relationships = defaultdict(list)
        self.sources = defaultdict(lambda: defaultdict(set))
        aliases = defaultdict(list)
        for alias, key in snapshot["alias"].items():
            aliases[key].append(alias)

        names = {}
        for edge in snapshot["edges"]:
            if edge["names"]:
                names.setdefault(edge["from"], edge["names"][0])
            self.relationships[edge["from"]].append(edge)
            if edge["to"] != edge["from"]:
                self.relationships[edge["to"]].append(edge)
            for member in edge["members"]:
                self.card_links[member].update(key for key in (edge["from"], edge["to"]) if key in self.cards)

        self.directory = {}
        for key, card in self.cards.items():
            self.directory[key] = {"key": key, "name": names.get(key) or card["text"].split(" (", 1)[0],
                                   "types": card["types"], "mentions": card["mentions"], "aliases": aliases[key]}
            for member in card["members"]:
                self.card_links[member].add(key)

        self.passages = {row["id"]: row for row in load_passages(qdrant, self.collection)}
        missing = self.card_links.keys() - self.passages.keys()
        if missing:
            raise ValueError(f"{len(missing)} card or relationship passages are missing from {self.collection}")
        self.neighbors = {}
        by_book = defaultdict(list)
        self.spines = {name: section_order(books / name)
                       for name in {row["book_file"] for row in self.passages.values()}}
        for row in sorted(self.passages.values(), key=self.position):
            by_book[row.get("book_file") or row["book"]].append(row["id"])
        for ids in by_book.values():
            for index, member in enumerate(ids):
                self.neighbors[member] = {"previous": ids[index - 1] if index else None,
                                          "next": ids[index + 1] if index + 1 < len(ids) else None}

        if cache_path.is_file():
            with cache_path.open(encoding="utf-8") as handle:
                for line in handle:
                    try:
                        window = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    members = window.get("members") or []
                    if not members or any(member not in self.passages for member in members):
                        continue
                    for mention in window.get("entities") or []:
                        fact = mention.get("fact") if isinstance(mention, dict) else None
                        if isinstance(fact, str):
                            self.sources[fact][tuple(members)] = set(members)

        self.index = {"snapshot": cards_path.name, "collection": self.collection,
                      "cards": list(self.directory.values()), "passageCount": len(self.card_links),
                      "relationshipCount": len(snapshot["edges"])}

    def position(self, row):
        return (row["book"], row["book_file"], self.spines[row["book_file"]][row["section"]],
                row["paragraph"], row["part"])

    def references(self, members):
        fields = ("id", "book", "chapter", "section", "paragraph", "paragraph_end", "part", "part_end")
        return [{field: row.get(field) for field in fields}
                for row in sorted((self.passages[member] for member in members), key=self.position)]

    def card(self, key):
        card = self.cards[key]
        members = set(card["members"])
        return self.directory[key] | {
            "claims": [{"text": fact, "windows": [self.references(window)
                        for window in self.sources.get(fact, {}).values() if window <= members]}
                       for fact in card["facts"]],
            "passages": self.references(members),
            "relationships": [
                {"from": edge["from"], "to": edge["to"], "label": edge["relation"],
                 "other": self.directory.get(other) or {"key": other, "name": other.title()},
                 "hasCard": other in self.cards, "passages": self.references(edge["members"])}
                for edge in sorted(self.relationships[key], key=lambda edge: -edge["count"])
                for other in [edge["to"] if edge["from"] == key else edge["from"]]
            ],
        }

    def similar_passages(self, member, book):
        seed = self.passages[member]
        exclude = {"has_id": [member]}
        filters = {"must_not": [exclude]}
        if book:
            filters["must"] = [{"key": "book", "match": {"value": book}}]
        endpoint = f"{self.qdrant}/collections/{quote(self.collection, safe='')}/points/query"
        body = {"query": member, "filter": filters, "limit": 12}
        request = Request(endpoint, json.dumps(body).encode(), {"Content-Type": "application/json"})
        with urlopen(request, timeout=15) as response:
            points = json.load(response)["result"]["points"]
        return {"seed": seed, "hits": [
            self.passages[str(point["id"])] | {"cosine_similarity": point["score"]} for point in points
        ]}

    @cached_property
    def scenes(self):
        if not self.scene_collection:
            raise OSError("No scene collection configured for this passage snapshot")
        if not self.scene_collection.startswith(f"{self.collection}_scenes_"):
            raise OSError("Scene collection does not match the passage snapshot")
        rows = []
        for point in scroll_points(self.qdrant, self.scene_collection):
            payload = point["payload"]
            passages = self.references(payload["members"])
            first = self.passages[passages[0]["id"]]
            rows.append(((BOOK_ORDER.get(first["book"], len(BOOK_ORDER)), *self.position(first)), {
                "id": str(point["id"]), "book": first["book"], "chapter": first["chapter"] or first["section"],
                "section": first["section"], "summary": payload["summary"], "passages": passages,
            }))
        rows.sort(key=lambda item: (item[0], item[1]["id"]))
        return {row["id"]: row for _, row in rows}

    @cached_property
    def scene_map(self):
        import numpy as np

        points = {str(point["id"]): point["vector"]
                  for point in scroll_points(self.qdrant, self.scene_collection, vectors=True)}
        ids = list(self.scenes)
        if points.keys() != self.scenes.keys():
            raise ValueError("Scene vectors do not match the summary catalog")
        matrix = np.array([points[scene] for scene in ids], dtype=float)
        matrix -= matrix.mean(axis=0)
        _, axes = np.linalg.eigh(matrix.T @ matrix)
        axes = axes[:, -2:][:, ::-1]
        for axis in axes.T:
            if axis[np.abs(axis).argmax()] < 0:
                axis *= -1
        return [{"id": scene, "x": float(x), "y": float(y)}
                for scene, (x, y) in zip(ids, matrix @ axes)]

    def similar_scenes(self, scene, hide_overlaps):
        seed = self.scenes[scene]
        members = {row["id"] for row in seed["passages"]}
        excluded = [{"has_id": [scene]}]
        if hide_overlaps:
            excluded.append({"key": "members", "match": {"any": sorted(members)}})
        endpoint = f"{self.qdrant}/collections/{quote(self.scene_collection, safe='')}/points/query"
        body = {"query": scene, "filter": {"must_not": excluded}, "limit": 12}
        request = Request(endpoint, json.dumps(body).encode(), {"Content-Type": "application/json"})
        with urlopen(request, timeout=15) as response:
            points = json.load(response)["result"]["points"]
        return [{"id": str(point["id"]), "cosine_similarity": point["score"],
                 "shared_passages": len(members.intersection(
                     row["id"] for row in self.scenes[str(point["id"])]["passages"]))}
                for point in points]

    @cached_property
    def events(self):
        return EventCatalog(self, self.events_path)

    def passage(self, member):
        return self.passages[member] | self.neighbors[member] | {
            "cards": [self.directory[key] for key in sorted(self.card_links.get(member, ()))],
        }



class ArtifactCatalog(Catalog):
    """The redesigned UI uses the same validated artifact loader as answering tools."""
    def __init__(self, artifact_id, qdrant, books=BOOKS, scene_collection=None):
        if str(ROOT) not in sys.path:
            sys.path.insert(0, str(ROOT))
        from app.entity_cards.artifacts import load_artifact, verify_sources
        from app.entity_cards.contract import digest
        from app.entity_cards.readers import project
        from app.entity_cards.validation import source_inventory
        corpus_hash = digest([{"path": p.name, "sha256": __import__("hashlib").sha256(p.read_bytes()).hexdigest()}
                              for p in sorted(books.glob("*.epub"))])
        manifest, data = load_artifact(artifact_id, corpus_checksum=corpus_hash)
        self.model = manifest["contract"]["model"]["name"]
        self.projected = project(manifest, data)
        self.qdrant = qdrant.rstrip("/")
        self.collection = manifest["collection"]
        self.scene_collection = scene_collection
        self.events_path = None
        self.passages = source_inventory(load_passages(qdrant, self.collection))
        verify_sources(data, self.passages)
        self.cards = {card["key"]: card for card in self.projected["cards"]}
        self.directory = {key: {"key": key, "name": c["name"], "types": c["types"], "mentions": c["mentions"], "aliases": c["aliases"], "search_names": c["search_names"]}
                          for key, c in self.cards.items()}
        self.card_links = defaultdict(set)
        for card in self.cards.values():
            for pid in card["members"]:
                self.card_links[pid].add(card["key"])
        self.spines = {name: section_order(books / name) for name in {row["book_file"] for row in self.passages.values()}}
        self.neighbors = {}
        by_book = defaultdict(list)
        for row in sorted(self.passages.values(), key=self.position):
            by_book[row["book_file"]].append(row["id"])
        for ids in by_book.values():
            for i, pid in enumerate(ids):
                self.neighbors[pid] = {"previous": ids[i-1] if i else None, "next": ids[i+1] if i+1 < len(ids) else None}
        self.index = {"snapshot": artifact_id, "artifact_id": artifact_id, "manifest_checksum": manifest["manifest_checksum"],
                      "collection": self.collection, "cards": list(self.directory.values()), "passageCount": len(self.card_links),
                      "relationshipCount": len(data["relationships"])}

    def card(self, key):
        from app.entity_cards.readers import card_payload
        payload = card_payload(self.projected, key)
        payload["format"] = "entity-claims-v2"
        for claim in payload["claims"]:
            claim["support_references"] = self.references(claim["support_passage_ids"])
            claim["context_references"] = self.references(claim["extraction_context_ids"])
        for name in payload["name_records"]:
            name["support_references"] = self.references([self.projected["evidence"][eid]["passage_id"] for eid in name["support"]])
        payload["passages"] = self.references(payload["members"])
        for relation in payload["relationships"]:
            other = relation["object"] if relation["subject"] == key else relation["subject"]
            relation.update({"from": relation["subject"], "to": relation["object"], "other": self.directory[other],
                             "hasCard": True, "label": relation["label"] + " — " + relation["qualification"],
                             "passages": self.references(list(dict.fromkeys(
                                self.projected["evidence"][eid]["passage_id"] for cid in relation["claims"]
                                for eid in self.projected["claims"][cid]["support"])))})
        return payload


class EventCatalog:
    def __init__(self, catalog, path):
        if path is None:
            raise ValueError("No event snapshot configured")
        raw = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(raw, list):
            raise ValueError("Expected a list of event records")
        self.snapshot = path.name
        self.rows = []
        extracted = defaultdict(set)
        try:
            for record in raw:
                fact = record["fact"]
                members = record["members"]
                people = record["people"]
                if (not isinstance(fact, str) or not isinstance(members, list) or not members or not isinstance(people, list)
                        or not all(isinstance(name, str) for name in people)):
                    raise ValueError("Invalid event source window or names")
                passages = catalog.references(set(members))
                first = catalog.passages[passages[0]["id"]]
                book = first["book"]
                chapter = first["chapter"] or first["section"]
                row = {"fact": fact, "people": people, "passages": passages,
                       "book": book, "chapter": chapter}
                order = (BOOK_ORDER.get(book, len(BOOK_ORDER)), *catalog.position(first))
                self.rows.append((order, row))
                for name in people:
                    extracted[name.casefold()].add(name)
        except (KeyError, TypeError) as exc:
            raise ValueError("Event records do not match the passage catalog") from exc
        self.rows = [row for _, row in sorted(self.rows, key=lambda pair: pair[0])]
        self.books = list(dict.fromkeys(row["book"] for row in self.rows))
        self.names = self.build_names(catalog.directory, extracted)

    @staticmethod
    def build_names(directory, extracted):
        candidates = defaultdict(set)
        for key, card in directory.items():
            for name in (key, card["name"], *card["aliases"]):
                candidates[name.casefold()].add(key)

        matched = defaultdict(set)
        options = {}
        for name, spellings in extracted.items():
            keys = candidates[name]
            if len(keys) == 1:
                matched[next(iter(keys))].update(spellings)
            else:
                options["name:" + name] = {
                    "label": min(spellings), "aliases": [], "matched": sorted(spellings),
                    "choices": sorted(keys),
                }

        for key, spellings in matched.items():
            card = directory[key]
            label = min(extracted.get(key.casefold(), (card["name"],)))
            aliases = {}
            for name in (key, card["name"], *card["aliases"], *sorted(spellings)):
                if name.casefold() != label.casefold():
                    aliases[name.casefold()] = name
            options["card:" + key] = {
                "label": label, "aliases": sorted(aliases.values(), key=str.casefold),
                "matched": sorted(spellings), "choices": [],
            }
        return dict(sorted(options.items(), key=lambda item: (item[1]["label"].casefold(), item[0])))

    def search(self, query):
        def param(key):
            return query.get(key, [""])[0]

        name = self.names.get(param("name"))
        matching_names = set(name["matched"]) if name else set()
        term = param("q").strip().casefold()
        book = param("book")
        requested_page = param("page")
        page = int(requested_page) if re.fullmatch(r"[0-9]{1,9}", requested_page) else 1

        rows = []
        chapters = {}
        for row in self.rows:
            if ((book and row["book"] != book)
                    or (term and term not in row["fact"].casefold())
                    or (name and matching_names.isdisjoint(row["people"]))):
                continue
            key = (row["book"], row["chapter"])
            if key not in chapters:
                chapters[key] = {"id": len(chapters) + 1, "book": key[0], "chapter": key[1],
                                 "count": 0, "page": len(rows) // EVENT_PAGE_SIZE + 1}
            chapter = chapters[key]
            chapter["count"] += 1
            rows.append(row | {"chapter_id": chapter["id"]})

        page_count = max(1, (len(rows) + EVENT_PAGE_SIZE - 1) // EVENT_PAGE_SIZE)
        page = min(max(1, page), page_count)
        start = (page - 1) * EVENT_PAGE_SIZE
        return {"page": page, "page_count": page_count, "total": len(rows), "start": start,
                "events": rows[start:start + EVENT_PAGE_SIZE], "chapters": list(chapters.values())}


class UnknownIndex(ValueError):
    """The request named an entity index this server does not expose."""


def select_catalog(catalogs, default, query):
    key = parse_qs(query).get("index", [default])[0]
    if key not in catalogs:
        raise UnknownIndex(key)
    return key, catalogs[key]


def describe_index(key, catalog, label):
    index = catalog.index
    return {"id": key, "label": label, "snapshot": index["snapshot"], "collection": index["collection"],
            "cards": len(index["cards"]), "relationships": index["relationshipCount"],
            "passages": index["passageCount"]}


def parse_chat_models(specs):
    """Parse repeatable ID=LABEL=OLLAMA_TAG options for future model comparisons."""
    if not specs:
        return DEFAULT_CHAT_MODELS
    models = []
    for spec in specs:
        parts = spec.split("=", 2)
        if len(parts) != 3 or not all(parts):
            raise ValueError("chat models must use ID=LABEL=OLLAMA_TAG")
        model_id, label, model = parts
        if not re.fullmatch(r"[a-z0-9][a-z0-9_-]*", model_id):
            raise ValueError(f"invalid chat model id: {model_id}")
        models.append({"id": model_id, "label": label, "model": model})
    return models


def handler_for(catalogs, *, default="current", indexes=None, app_url="http://127.0.0.1:8001",
                chat_models=None, chat_pipeline="v2.33", chat_app_url=None):
    chat_models = chat_models or DEFAULT_CHAT_MODELS
    chat_models_by_id = {model["id"]: model for model in chat_models}
    class Handler(BaseHTTPRequestHandler):
        def send(self, content, content_type, status=200):
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(content)))
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Security-Policy", "default-src 'self'; object-src 'none'; frame-ancestors 'none'")
            self.end_headers()
            self.wfile.write(content)

        def send_json(self, result, status=200):
            self.send(json.dumps(result, ensure_ascii=False).encode(), "application/json; charset=utf-8", status)

        def do_POST(self):
            catalog = catalogs[default]
            route = self.path.removeprefix("/api/")
            if self.path != f"/api/{route}" or route not in {
                "semantic-search", "scene-search", "keyword-search", "name-lookup", "question-names",
                "contextual-search", "model-chat",
            }:
                self.send_json({"error": "Not found"}, 404)
                return
            if self.headers.get_content_type() != "application/json":
                self.send_json({"error": "Send a JSON search request."}, 415)
                return
            try:
                length = int(self.headers.get("Content-Length", "0"))
                if not 0 < length <= 16384:
                    raise ValueError
                body = json.loads(self.rfile.read(length))
                if not isinstance(body, dict):
                    raise ValueError
            except (ValueError, UnicodeError):
                self.send_json({"error": "Invalid search request."}, 400)
                return
            if route == "model-chat":
                question = body.get("question")
                model_id = body.get("model_id")
                comparison_id = body.get("comparison_id")
                if not isinstance(question, str) or not question.strip() or len(question) > 2000:
                    self.send_json({"error": "Enter a question of up to 2,000 characters."}, 400)
                    return
                model = chat_models_by_id.get(model_id)
                if model is None:
                    self.send_json({"error": "Choose a configured model."}, 400)
                    return
                if comparison_id is not None and (not isinstance(comparison_id, str) or not comparison_id.strip()
                                                  or len(comparison_id) > 200):
                    self.send_json({"error": "Invalid comparison id."}, 400)
                    return
                payload = {
                    "question": question.strip(), "pipeline": chat_pipeline,
                    "settings": {"agent_model": model["model"]}, "source": "frontend",
                    "session_id": f"model-comparison-{comparison_id or model_id}",
                    "user_id": "index-visualization-model-chat", "comparison_id": comparison_id,
                    "cache_mode": "bypass",
                }
                request = Request(
                    f"{(chat_app_url or app_url).rstrip('/')}/ask/stream", json.dumps(payload).encode(),
                    {"Content-Type": "application/json", "Accept": "application/x-ndjson"},
                )
                try:
                    with urlopen(request, timeout=960) as response:
                        self.send_response(response.status)
                        self.send_header("Content-Type", "application/x-ndjson; charset=utf-8")
                        self.send_header("Cache-Control", "no-cache")
                        self.send_header("X-Accel-Buffering", "no")
                        self.send_header("X-Content-Type-Options", "nosniff")
                        self.send_header("Content-Security-Policy", "default-src 'self'; object-src 'none'; frame-ancestors 'none'")
                        self.end_headers()
                        for line in response:
                            self.wfile.write(line)
                            self.wfile.flush()
                except HTTPError as exc:
                    try:
                        detail = json.load(exc).get("detail")
                    except (ValueError, AttributeError):
                        detail = None
                    self.send_json({"error": detail if isinstance(detail, str) else "The model could not answer this question."},
                                   502 if exc.code >= 500 else exc.code)
                except (OSError, ValueError):
                    self.send_json({"error": "Could not reach the answering pipeline."}, 503)
                return
            scene_search = route == "scene-search"
            if scene_search and not catalog.scene_collection:
                self.send_json({"error": "No scene index is configured for this snapshot."}, 503)
                return
            collection = catalog.scene_collection if scene_search else catalog.collection
            scope = "scene" if scene_search else "passage"
            payload = {"query": body.get("query"), "k": body.get("k", 5)}
            if route == "contextual-search":
                payload["ranking"] = body.get("ranking", "cosine")
            else:
                payload["collection"] = collection
            request = Request(
                f"{app_url.rstrip('/')}/retrieval/{route}",
                json.dumps(payload).encode(),
                {"Content-Type": "application/json"},
            )
            try:
                with urlopen(request, timeout=120) as response:
                    result = json.load(response)
            except HTTPError as exc:
                if route == "contextual-search" and exc.code == 503:
                    try:
                        detail = json.load(exc).get("detail")
                    except (ValueError, AttributeError):
                        detail = None
                    message = detail if isinstance(detail, str) else "Contextual passage comparison is unavailable."
                    self.send_json({"error": message}, 503)
                elif exc.code == 409:
                    self.send_json({"error": f"This request requires the active {scope} snapshot."}, 409)
                elif exc.code == 422 or exc.code == 400:
                    self.send_json({"error": "Enter a query and request between 1 and 10 results."}, 400)
                else:
                    self.send_json({"error": "The retrieval request failed."}, 503)
                return
            except (OSError, ValueError):
                self.send_json({"error": "Could not reach the retrieval service."}, 503)
                return
            self.send_json(result)

        def do_GET(self):
            route = urlsplit(self.path)
            path = route.path
            catalog = catalogs[default]
            assets = {
                "/": ("index.html", "text/html"),
                "/entity-cards": ("entity-cards.html", "text/html"),
                "/passage-embeddings": ("passage-embeddings.html", "text/html"),
                "/passage-embeddings.js": ("passage-embeddings.js", "text/javascript"),
                "/scene-summary-embeddings": ("scene-summary-embeddings.html", "text/html"),
                "/scene-summary-embeddings.js": ("scene-summary-embeddings.js", "text/javascript"),
                "/keyword-name-lookup": ("keyword-name-lookup.html", "text/html"),
                "/keyword-name-lookup.js": ("keyword-name-lookup.js", "text/javascript"),
                "/contextual-passage-embeddings": ("contextual-passage-embeddings.html", "text/html"),
                "/contextual-passage-embeddings.js": ("contextual-passage-embeddings.js", "text/javascript"),
                "/extracted-events": ("extracted-events.html", "text/html"),
                "/extracted-events.js": ("extracted-events.js", "text/javascript"),
                "/model-chat": ("model-chat.html", "text/html"),
                "/model-chat.js": ("model-chat.js", "text/javascript"),
                "/style.css": ("style.css", "text/css"),
                "/home.js": ("home.js", "text/javascript"),
                "/entity-cards.js": ("entity-cards.js", "text/javascript"),
            }
            if path in assets:
                name, content_type = assets[path]
                asset = STATIC / name
                if asset.is_file():
                    self.send(asset.read_bytes(), content_type + "; charset=utf-8")
                    return

            try:
                if path == "/api/indexes":
                    result = {"default": default, "indexes": indexes or []}
                elif path == "/api/model-chat/config":
                    result = {"pipeline": chat_pipeline,
                              "models": [{"id": model["id"], "label": model["label"], "model": model["model"]}
                                         for model in chat_models]}
                elif path == "/api/index":
                    key, catalog = select_catalog(catalogs, default, route.query)
                    result = {**catalog.index, "index": key}
                elif path.startswith("/api/card/"):
                    _, catalog = select_catalog(catalogs, default, route.query)
                    result = catalog.card(unquote(path.removeprefix("/api/card/")))
                elif path.startswith("/api/passage/"):
                    _, catalog = select_catalog(catalogs, default, route.query)
                    result = catalog.passage(unquote(path.removeprefix("/api/passage/")))
                elif path == "/api/events":
                    result = catalog.events.search(parse_qs(route.query))
                elif path == "/api/events/catalog":
                    events = catalog.events
                    result = {"snapshot": events.snapshot, "books": events.books, "names": events.names}
                elif path == "/api/embeddings":
                    result = {"collection": catalog.collection,
                              "passages": catalog.references(catalog.passages)}
                elif path.startswith("/api/neighbors/"):
                    member = unquote(path.removeprefix("/api/neighbors/"))
                    book = parse_qs(route.query).get("book", [""])[0]
                    result = catalog.similar_passages(member, book)
                elif path == "/api/scenes":
                    result = {"collection": catalog.scene_collection, "scenes": list(catalog.scenes.values())}
                elif path == "/api/scene-map":
                    result = catalog.scene_map if catalog.scenes else []
                elif path.startswith("/api/scene-neighbors/"):
                    scene = unquote(path.removeprefix("/api/scene-neighbors/"))
                    hide_overlaps = parse_qs(route.query).get("hide_overlaps") == ["1"]
                    result = catalog.similar_scenes(scene, hide_overlaps)
                else:
                    raise KeyError(path)
            except UnknownIndex:
                self.send_json({"error": "Unknown entity index."}, 400)
                return
            except KeyError:
                self.send(b'{"error":"Not found"}', "application/json", 404)
                return
            except (OSError, ValueError, ImportError):
                scope = {"events": "event", "scenes": "scene", "scene-map": "scene",
                         "scene-neighbors": "scene"}.get(path.split("/")[2], "passage")
                self.send_json({"error": f"Could not load the {scope} index data."}, 503)
                return
            self.send_json(result)

    return Handler


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--entity-index", help="Immutable registered entity artifact ID; serve it instead of the legacy snapshot")
    parser.add_argument("--compare-entity-index", help="Immutable entity artifact ID to offer next to the legacy snapshot")
    parser.add_argument("--cards", type=Path, default=DATA / "entity-cards" / DEFAULT_CARDS)
    parser.add_argument("--cache", type=Path, default=DATA / "entities.jsonl")
    parser.add_argument("--books", type=Path, default=BOOKS)
    parser.add_argument("--qdrant", default="http://127.0.0.1:6334")
    parser.add_argument("--app-url", default="http://127.0.0.1:8001")
    parser.add_argument("--chat-app-url", help="Optional dedicated Model Chat backend URL")
    parser.add_argument("--chat-pipeline", default="v2.33")
    parser.add_argument("--chat-model", action="append", default=[], metavar="ID=LABEL=OLLAMA_TAG",
                        help="Model available to Model Chat; repeat to register additional models")
    parser.add_argument("--scenes", help="Scene collection paired with the passage snapshot")
    parser.add_argument("--events", type=Path, help="Event snapshot to pair with the passage collection")
    args = parser.parse_args()
    if args.entity_index and args.compare_entity_index:
        parser.error("--entity-index and --compare-entity-index are mutually exclusive")
    try:
        scenes = args.scenes or (DEFAULT_SCENES if args.cards.name == DEFAULT_CARDS else None)
        events = args.events or (DATA / "entity-cards" / DEFAULT_EVENTS if args.cards.name == DEFAULT_CARDS else None)
        catalogs, indexes = {}, []
        if args.entity_index:
            catalog = ArtifactCatalog(args.entity_index, args.qdrant, args.books, args.scenes)
            catalogs[args.entity_index] = catalog
            indexes.append(describe_index(args.entity_index, catalog, catalog.model))
            default = args.entity_index
        else:
            catalog = Catalog(args.cards, args.cache, args.qdrant, args.books, scenes, events)
            catalogs["current"] = catalog
            indexes.append(describe_index("current", catalog, "Current index"))
            default = "current"
            if args.compare_entity_index:
                compared = ArtifactCatalog(args.compare_entity_index, args.qdrant, args.books, args.scenes)
                catalogs[args.compare_entity_index] = compared
                indexes.append(describe_index(args.compare_entity_index, compared,
                                              f"{compared.model} (new)"))
        handler = handler_for(catalogs, default=default, indexes=indexes, app_url=args.app_url,
                              chat_models=parse_chat_models(args.chat_model), chat_pipeline=args.chat_pipeline,
                              chat_app_url=args.chat_app_url)
        with ThreadingHTTPServer(("127.0.0.1", args.port), handler) as server:
            print(f"Millennium Index Visualization at http://127.0.0.1:{server.server_port}", flush=True)
            server.serve_forever()
    except (OSError, ValueError, KeyError, BadZipFile, ElementTree.ParseError) as exc:
        parser.exit(1, f"Could not start Index Visualization: {exc}\n")
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
