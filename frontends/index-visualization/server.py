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


def resolve_spines(books, passages):
    """Resolve section ordering for each book_file, falling back when EPUBs were renamed."""
    sections_by_file = defaultdict(set)
    title_by_file = {}
    for row in passages.values():
        book_file = row["book_file"]
        sections_by_file[book_file].add(row["section"])
        title_by_file.setdefault(book_file, row.get("book") or "")

    candidates = None
    spines = {}
    for book_file, needed_sections in sections_by_file.items():
        direct = books / book_file
        if direct.is_file():
            spines[book_file] = section_order(direct)
            continue
        if candidates is None:
            candidates = []
            if books.is_dir():
                for epub in sorted(books.glob("*.epub")):
                    try:
                        candidates.append((epub.name, section_order(epub)))
                    except (OSError, BadZipFile, ElementTree.ParseError, KeyError, AttributeError):
                        continue
        title = title_by_file.get(book_file, "").casefold()
        matched = None
        for epub_name, order in candidates:
            if needed_sections <= order.keys():
                if title and title in epub_name.casefold():
                    matched = order
                    break
                if matched is None:
                    matched = order
        if matched is None:
            for epub_name, order in candidates:
                if title and title in epub_name.casefold():
                    matched = dict(order)
                    break
        if matched is None:
            matched = {}
        else:
            matched = dict(matched)
        next_idx = max(matched.values(), default=-1) + 1
        for section in sorted(needed_sections - matched.keys()):
            matched[section] = next_idx
            next_idx += 1
        spines[book_file] = matched
    return spines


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
        self.spines = resolve_spines(books, self.passages)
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
        try:
            manifest, data = load_artifact(artifact_id, corpus_checksum=corpus_hash)
        except ValueError as exc:
            if "corpus content mismatch" not in str(exc):
                raise
            manifest, data = load_artifact(artifact_id)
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
        self.spines = resolve_spines(books, self.passages)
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


class UnknownVersion(ValueError):
    """The request named an index version this server does not expose."""


class UnconfiguredVersionResource(LookupError):
    """The requested version does not have this visualization configured."""


LEGACY_LINKS = [
    {"id": "entity-cards", "label": "Entity cards", "href": "/entity-cards"},
    {"id": "passage-embeddings", "label": "Passage Embeddings", "href": "/passage-embeddings"},
    {"id": "scene-summary-embeddings", "label": "Scene Summary Embeddings", "href": "/scene-summary-embeddings"},
    {"id": "keyword-name-lookup", "label": "Keyword & Name Lookup", "href": "/keyword-name-lookup"},
    {"id": "contextual-passage-embeddings", "label": "Contextual Passage Embeddings", "href": "/contextual-passage-embeddings"},
    {"id": "extracted-events", "label": "Extracted Events", "href": "/extracted-events"},
    {"id": "model-chat", "label": "Model Chat", "href": "/model-chat"},
]


def parse_version(query):
    params = parse_qs(query) if isinstance(query, str) else query
    version = params.get("version", [""])[0]
    if version in ("", "legacy"):
        return "legacy"
    if version == "teacher":
        return "teacher"
    raise UnknownVersion(version)


class TeacherScenes:
    """Read-only scene summary catalog for an additive versioned scene collection."""
    def __init__(self, base_catalog, scene_collection):
        self.base = base_catalog
        self.qdrant = base_catalog.qdrant
        self.scene_collection = scene_collection

    @cached_property
    def scenes(self):
        if not self.scene_collection:
            raise OSError("No scene collection configured for this version")
        rows = []
        for point in scroll_points(self.qdrant, self.scene_collection):
            payload = point["payload"]
            try:
                passages = self.base.references(payload["members"])
                first = self.base.passages[passages[0]["id"]]
                summary = payload["summary"]
            except (KeyError, TypeError, IndexError) as exc:
                raise ValueError("Scene records do not match the passage catalog") from exc
            rows.append(((BOOK_ORDER.get(first["book"], len(BOOK_ORDER)), *self.base.position(first)), {
                "id": str(point["id"]), "book": first["book"], "chapter": first["chapter"] or first["section"],
                "section": first["section"], "summary": summary, "passages": passages,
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


VALID_REVERSAL_KINDS = ("false_premise_disproven", "dismissed_truth_confirmed")


class HierarchyCatalog:
    """Read-only narrative arcs, reversals, and Document -> Chapter/Section -> Scene summary tree."""
    def __init__(self, catalog, path):
        if path is None:
            raise ValueError("No hierarchical summary snapshot configured")
        raw = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(raw, dict):
            raw_docs = raw.get("documents")
            if raw_docs is None:
                raw_docs = raw.get("books")
            raw_corpus_main = raw.get("corpus_main_plotline")
            raw_corpus_subplots = raw.get("corpus_subplots")
            raw_corpus_reversals = raw.get("corpus_reversals")
        elif isinstance(raw, list):
            raw_docs = raw
            raw_corpus_main = None
            raw_corpus_subplots = None
            raw_corpus_reversals = None
        else:
            raw_docs = None
            raw_corpus_main = None
            raw_corpus_subplots = None
            raw_corpus_reversals = None
        if not isinstance(raw_docs, list):
            raise ValueError("Expected a hierarchical summary document list")
        self.snapshot = path.name
        self.documents = []
        chapter_count = 0
        scene_count = 0
        document_subplot_count = 0
        document_reversal_count = 0
        try:
            self.corpus_main_plotline = self._parse_arc(catalog, raw_corpus_main, "corpus-main-plotline")
            self.corpus_subplots = self._parse_arc_list(catalog, raw_corpus_subplots, "corpus-subplot")
            self.corpus_reversals = self._parse_reversal_list(catalog, raw_corpus_reversals, "corpus-reversal")
            for doc_idx, doc in enumerate(raw_docs):
                if not isinstance(doc, dict):
                    raise ValueError("Invalid document node")
                doc_id = str(doc.get("id") or f"doc-{doc_idx + 1}")
                doc_title = doc.get("title") or doc.get("book") or doc.get("name")
                doc_summary = doc.get("summary", "")
                if not isinstance(doc_title, str) or not doc_title.strip() or not isinstance(doc_summary, str):
                    raise ValueError("Invalid document title or summary")
                doc_passages = self._resolve_passages(catalog, doc)
                doc_main_plotline = self._parse_arc(catalog, doc.get("main_plotline"), f"{doc_id}-main-plotline")
                doc_subplots = self._parse_arc_list(catalog, doc.get("subplots"), f"{doc_id}-subplot")
                doc_reversals = self._parse_reversal_list(catalog, doc.get("reversals"), f"{doc_id}-reversal")
                document_subplot_count += len(doc_subplots)
                document_reversal_count += len(doc_reversals)
                raw_chapters = doc.get("chapters")
                if raw_chapters is None:
                    raw_chapters = doc.get("sections", [])
                if not isinstance(raw_chapters, list):
                    raise ValueError("Invalid chapter list")
                chapters = []
                for ch_idx, ch in enumerate(raw_chapters):
                    if not isinstance(ch, dict):
                        raise ValueError("Invalid chapter node")
                    ch_id = str(ch.get("id") or f"{doc_id}-ch-{ch_idx + 1}")
                    ch_title = ch.get("title") or ch.get("chapter") or ch.get("section") or ch.get("name")
                    ch_summary = ch.get("summary", "")
                    if not isinstance(ch_title, str) or not ch_title.strip() or not isinstance(ch_summary, str):
                        raise ValueError("Invalid chapter title or summary")
                    ch_passages = self._resolve_passages(catalog, ch)
                    raw_scenes = ch.get("scenes", [])
                    if not isinstance(raw_scenes, list):
                        raise ValueError("Invalid scene list")
                    scenes = []
                    for sc_idx, sc in enumerate(raw_scenes):
                        if not isinstance(sc, dict):
                            raise ValueError("Invalid scene node")
                        sc_id = str(sc.get("id") or f"{ch_id}-sc-{sc_idx + 1}")
                        sc_title = sc.get("title") or sc.get("name") or ""
                        sc_summary = sc.get("summary")
                        if not isinstance(sc_title, str) or not isinstance(sc_summary, str):
                            raise ValueError("Invalid scene title or summary")
                        sc_passages = self._resolve_passages(catalog, sc)
                        scenes.append({
                            "id": sc_id,
                            "title": sc_title,
                            "summary": sc_summary,
                            "passages": sc_passages,
                        })
                    scene_count += len(scenes)
                    chapters.append({
                        "id": ch_id,
                        "title": ch_title,
                        "summary": ch_summary,
                        "passages": ch_passages,
                        "scenes": scenes,
                    })
                chapter_count += len(chapters)
                self.documents.append({
                    "id": doc_id,
                    "title": doc_title,
                    "summary": doc_summary,
                    "passages": doc_passages,
                    "main_plotline": doc_main_plotline,
                    "subplots": doc_subplots,
                    "reversals": doc_reversals,
                    "chapters": chapters,
                })
        except (KeyError, TypeError) as exc:
            raise ValueError("Hierarchy records do not match the passage catalog") from exc
        self.counts = {
            "documents": len(self.documents),
            "chapters": chapter_count,
            "scenes": scene_count,
            "corpus_subplots": len(self.corpus_subplots),
            "document_subplots": document_subplot_count,
            "corpus_reversals": len(self.corpus_reversals),
            "document_reversals": document_reversal_count,
        }

    @classmethod
    def _parse_reversal_list(cls, catalog, raw_items, prefix):
        if raw_items is None:
            return []
        if not isinstance(raw_items, list):
            raise ValueError("Expected a list of reversals")
        items = []
        for idx, raw_item in enumerate(raw_items):
            if not isinstance(raw_item, dict):
                raise ValueError("Invalid reversal node")
            kind = raw_item.get("kind")
            if kind not in VALID_REVERSAL_KINDS:
                raise ValueError(f"Invalid reversal kind: {kind}")
            rev_id = str(raw_item.get("id") or f"{prefix}-{idx + 1}")
            title = raw_item.get("title") or raw_item.get("name") or ""
            premise = raw_item.get("premise")
            reality = raw_item.get("reality")
            if reality is None:
                reality = raw_item.get("resolution")
            held_by = raw_item.get("held_by", "")
            if isinstance(held_by, list):
                if not all(isinstance(item, str) for item in held_by):
                    raise ValueError("Invalid reversal held_by list")
                held_by = ", ".join(item.strip() for item in held_by if item.strip())
            elif held_by is None:
                held_by = ""
            if (not isinstance(title, str) or not isinstance(premise, str) or not premise.strip()
                    or not isinstance(reality, str) or not reality.strip() or not isinstance(held_by, str)):
                raise ValueError("Invalid reversal fields")
            items.append({
                "id": rev_id,
                "kind": kind,
                "title": title,
                "premise": premise,
                "held_by": held_by,
                "reality": reality,
                "premise_passages": cls._resolve_passages(
                    catalog, raw_item, keys=("premise_members", "premise_passage_ids"), single_key="premise_passage_id"
                ),
                "resolution_passages": cls._resolve_passages(
                    catalog, raw_item, keys=("resolution_members", "resolution_passage_ids"), single_key="resolution_passage_id"
                ),
                "passages": cls._resolve_passages(catalog, raw_item),
            })
        return items

    @classmethod
    def _parse_arc(cls, catalog, raw_arc, default_id):
        if raw_arc is None:
            return None
        if isinstance(raw_arc, str):
            text = raw_arc.strip()
            if not text:
                return None
            return {"id": default_id, "title": "", "summary": text, "passages": []}
        if not isinstance(raw_arc, dict):
            raise ValueError("Invalid narrative arc node")
        arc_id = str(raw_arc.get("id") or default_id)
        title = raw_arc.get("title") or raw_arc.get("name") or ""
        summary = raw_arc.get("summary")
        if summary is None:
            summary = raw_arc.get("text")
        if summary is None:
            summary = raw_arc.get("description")
        if not isinstance(title, str) or not isinstance(summary, str) or not summary.strip():
            raise ValueError("Invalid narrative arc title or summary")
        passages = cls._resolve_passages(catalog, raw_arc)
        return {"id": arc_id, "title": title, "summary": summary, "passages": passages}

    @classmethod
    def _parse_arc_list(cls, catalog, raw_arcs, prefix):
        if raw_arcs is None:
            return []
        if not isinstance(raw_arcs, list):
            raise ValueError("Expected a list of subplots")
        items = []
        for idx, raw_arc in enumerate(raw_arcs):
            parsed = cls._parse_arc(catalog, raw_arc, f"{prefix}-{idx + 1}")
            if parsed is not None:
                items.append(parsed)
        return items

    @staticmethod
    def _resolve_passages(catalog, node, *, keys=("members", "passage_ids"), single_key="passage_id"):
        members = None
        for key in keys:
            if node.get(key) is not None:
                members = node.get(key)
                break
        if members is None and single_key and node.get(single_key) is not None:
            members = [node.get(single_key)]
        if not members:
            return []
        if not isinstance(members, list) or not all(isinstance(pid, str) and pid for pid in members):
            raise ValueError("Invalid passage reference list")
        return catalog.references(set(members))


class TeacherVersion:
    """Additive read-only container for optional teacher-generated indexes."""
    def __init__(self, *, entity_catalogs=None, entity_default=None, entity_indexes=None,
                 events_catalog=None, events_path=None, scene_catalog=None, scene_collection=None,
                 hierarchy_catalog=None, hierarchy_path=None):
        self.entity_catalogs = entity_catalogs or {}
        self.entity_default = entity_default
        self.entity_indexes = entity_indexes or []
        self._events_base = events_catalog
        self.events_path = events_path
        self._scenes_base = scene_catalog
        self.scene_collection = scene_collection
        self._scenes = TeacherScenes(scene_catalog, scene_collection) if (scene_catalog and scene_collection) else None
        self._hierarchy_base = hierarchy_catalog
        self.hierarchy_path = hierarchy_path

    @property
    def has_entity_cards(self):
        return bool(self.entity_catalogs and self.entity_default)

    @property
    def has_events(self):
        return self.events_path is not None and self._events_base is not None

    @property
    def has_scenes(self):
        return self._scenes is not None

    @property
    def has_hierarchy(self):
        return self.hierarchy_path is not None and self._hierarchy_base is not None

    @property
    def has_any(self):
        return self.has_entity_cards or self.has_events or self.has_scenes or self.has_hierarchy

    @cached_property
    def events(self):
        if not self.has_events:
            raise UnconfiguredVersionResource("event")
        return EventCatalog(self._events_base, self.events_path)

    @property
    def scenes_provider(self):
        if not self.has_scenes:
            raise UnconfiguredVersionResource("scene")
        return self._scenes

    @cached_property
    def hierarchy(self):
        if not self.has_hierarchy:
            raise UnconfiguredVersionResource("hierarchy")
        return HierarchyCatalog(self._hierarchy_base, self.hierarchy_path)

    def links(self):
        items = []
        if self.has_entity_cards:
            items.append({"id": "entity-cards", "label": "Entity cards", "href": "/entity-cards?version=teacher"})
        if self.has_scenes:
            items.append({"id": "scene-summary-embeddings", "label": "Scene Summary Embeddings",
                          "href": "/scene-summary-embeddings?version=teacher"})
        if self.has_hierarchy:
            items.append({"id": "hierarchical-summaries", "label": "Hierarchical Summaries",
                          "href": "/hierarchical-summaries?version=teacher"})
        if self.has_events:
            items.append({"id": "extracted-events", "label": "Extracted Events",
                          "href": "/extracted-events?version=teacher"})
        return items


def versions_payload(teacher=None):
    versions = [{"id": "legacy", "label": "Legacy", "links": list(LEGACY_LINKS)}]
    has_teacher = bool(teacher and teacher.has_any)
    if has_teacher:
        versions.append({"id": "teacher", "label": "Teacher-Generated", "links": teacher.links()})
    return {"default": "legacy", "has_teacher": has_teacher, "versions": versions}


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
                chat_models=None, chat_pipeline="v2.33", chat_app_url=None, teacher=None):
    chat_models = chat_models or DEFAULT_CHAT_MODELS
    chat_models_by_id = {model["id"]: model for model in chat_models}

    def entity_scope(version):
        if version == "legacy":
            return catalogs, default, indexes or []
        if not (teacher and teacher.has_entity_cards):
            raise UnconfiguredVersionResource("entity")
        return teacher.entity_catalogs, teacher.entity_default, teacher.entity_indexes

    def events_scope(version):
        if version == "legacy":
            return catalogs[default].events
        if not (teacher and teacher.has_events):
            raise UnconfiguredVersionResource("event")
        return teacher.events

    def scenes_scope(version):
        if version == "legacy":
            return catalogs[default]
        if not (teacher and teacher.has_scenes):
            raise UnconfiguredVersionResource("scene")
        return teacher.scenes_provider

    def hierarchy_scope(version):
        if version == "legacy":
            raise UnconfiguredVersionResource("hierarchy")
        if not (teacher and teacher.has_hierarchy):
            raise UnconfiguredVersionResource("hierarchy")
        return teacher.hierarchy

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
            parsed = urlsplit(self.path)
            path = parsed.path
            route = path.removeprefix("/api/")
            if path != f"/api/{route}" or route not in {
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
            if scene_search:
                try:
                    version_query = parsed.query
                    if not parse_qs(version_query).get("version") and isinstance(body.get("version"), str):
                        version_query = {"version": [body["version"]]}
                    version = parse_version(version_query)
                    scene_provider = scenes_scope(version)
                except UnknownVersion:
                    self.send_json({"error": "Unknown version."}, 400)
                    return
                except UnconfiguredVersionResource:
                    self.send_json({"error": "Teacher-generated scene index is not configured."}, 404)
                    return
                if not scene_provider.scene_collection:
                    self.send_json({"error": "No scene index is configured for this snapshot."}, 503)
                    return
                collection = scene_provider.scene_collection
            else:
                collection = catalog.collection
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
                "/hierarchical-summaries": ("hierarchical-summaries.html", "text/html"),
                "/hierarchical-summaries.js": ("hierarchical-summaries.js", "text/javascript"),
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
                if path == "/api/versions":
                    result = versions_payload(teacher)
                elif path == "/api/indexes":
                    version = parse_version(route.query)
                    _, scoped_default, scoped_indexes = entity_scope(version)
                    result = {"default": scoped_default, "indexes": scoped_indexes}
                    if version == "teacher":
                        result["version"] = "teacher"
                elif path == "/api/model-chat/config":
                    result = {"pipeline": chat_pipeline,
                              "models": [{"id": model["id"], "label": model["label"], "model": model["model"]}
                                         for model in chat_models]}
                elif path == "/api/index":
                    version = parse_version(route.query)
                    scoped_catalogs, scoped_default, _ = entity_scope(version)
                    key, selected = select_catalog(scoped_catalogs, scoped_default, route.query)
                    result = {**selected.index, "index": key}
                    if version == "teacher":
                        result["version"] = "teacher"
                elif path.startswith("/api/card/"):
                    version = parse_version(route.query)
                    scoped_catalogs, scoped_default, _ = entity_scope(version)
                    _, selected = select_catalog(scoped_catalogs, scoped_default, route.query)
                    result = selected.card(unquote(path.removeprefix("/api/card/")))
                elif path.startswith("/api/passage/"):
                    version = parse_version(route.query)
                    scoped_catalogs, scoped_default, _ = entity_scope(version)
                    _, selected = select_catalog(scoped_catalogs, scoped_default, route.query)
                    result = selected.passage(unquote(path.removeprefix("/api/passage/")))
                elif path == "/api/events":
                    version = parse_version(route.query)
                    result = events_scope(version).search(parse_qs(route.query))
                elif path == "/api/events/catalog":
                    version = parse_version(route.query)
                    events = events_scope(version)
                    result = {"snapshot": events.snapshot, "books": events.books, "names": events.names}
                    if version == "teacher":
                        result["version"] = "teacher"
                        result["entity_cards_version"] = "teacher" if (teacher and teacher.has_entity_cards) else ""
                elif path == "/api/embeddings":
                    result = {"collection": catalog.collection,
                              "passages": catalog.references(catalog.passages)}
                elif path.startswith("/api/neighbors/"):
                    member = unquote(path.removeprefix("/api/neighbors/"))
                    book = parse_qs(route.query).get("book", [""])[0]
                    result = catalog.similar_passages(member, book)
                elif path == "/api/scenes":
                    version = parse_version(route.query)
                    provider = scenes_scope(version)
                    result = {"collection": provider.scene_collection, "scenes": list(provider.scenes.values())}
                    if version == "teacher":
                        result["version"] = "teacher"
                        result["entity_cards_version"] = "teacher" if (teacher and teacher.has_entity_cards) else ""
                elif path == "/api/scene-map":
                    version = parse_version(route.query)
                    provider = scenes_scope(version)
                    result = provider.scene_map if provider.scenes else []
                elif path.startswith("/api/scene-neighbors/"):
                    version = parse_version(route.query)
                    provider = scenes_scope(version)
                    scene = unquote(path.removeprefix("/api/scene-neighbors/"))
                    hide_overlaps = parse_qs(route.query).get("hide_overlaps") == ["1"]
                    result = provider.similar_scenes(scene, hide_overlaps)
                elif path == "/api/hierarchy":
                    version = parse_version(route.query)
                    hierarchy = hierarchy_scope(version)
                    result = {
                        "snapshot": hierarchy.snapshot,
                        "version": version,
                        "entity_cards_version": "teacher" if (teacher and teacher.has_entity_cards) else "",
                        "counts": hierarchy.counts,
                        "corpus_main_plotline": hierarchy.corpus_main_plotline,
                        "corpus_subplots": hierarchy.corpus_subplots,
                        "corpus_reversals": hierarchy.corpus_reversals,
                        "documents": hierarchy.documents,
                    }
                else:
                    raise KeyError(path)
            except UnknownIndex:
                self.send_json({"error": "Unknown entity index."}, 400)
                return
            except UnknownVersion:
                self.send_json({"error": "Unknown version."}, 400)
                return
            except UnconfiguredVersionResource as exc:
                self.send_json({"error": f"Teacher-generated {exc} index is not configured."}, 404)
                return
            except KeyError:
                self.send(b'{"error":"Not found"}', "application/json", 404)
                return
            except (OSError, ValueError, ImportError):
                scope = {"events": "event", "scenes": "scene", "scene-map": "scene",
                         "scene-neighbors": "scene", "hierarchy": "hierarchy"}.get(path.split("/")[2], "passage")
                self.send_json({"error": f"Could not load the {scope} index data."}, 503)
                return
            self.send_json(result)

    return Handler


def build_arg_parser():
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
    parser.add_argument("--teacher-entity-index", help="Optional teacher-generated registered entity artifact ID")
    parser.add_argument("--teacher-events", type=Path, help="Optional teacher-generated event snapshot path")
    parser.add_argument("--teacher-scenes", help="Optional teacher-generated scene collection name")
    parser.add_argument("--teacher-hierarchy", type=Path, help="Optional teacher-generated hierarchical summary JSON path")
    return parser


def main():
    parser = build_arg_parser()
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
        teacher = None
        if args.teacher_entity_index or args.teacher_events or args.teacher_scenes or args.teacher_hierarchy:
            teacher_catalogs, teacher_indexes, teacher_default = {}, [], None
            teacher_entity_catalog = None
            if args.teacher_entity_index:
                teacher_entity_catalog = ArtifactCatalog(
                    args.teacher_entity_index, args.qdrant, args.books, args.teacher_scenes
                )
                teacher_catalogs[args.teacher_entity_index] = teacher_entity_catalog
                teacher_indexes.append(describe_index(
                    args.teacher_entity_index, teacher_entity_catalog, teacher_entity_catalog.model
                ))
                teacher_default = args.teacher_entity_index
            teacher_base = teacher_entity_catalog or catalogs[default]
            teacher = TeacherVersion(
                entity_catalogs=teacher_catalogs,
                entity_default=teacher_default,
                entity_indexes=teacher_indexes,
                events_catalog=teacher_base if args.teacher_events else None,
                events_path=args.teacher_events,
                scene_catalog=teacher_base if args.teacher_scenes else None,
                scene_collection=args.teacher_scenes,
                hierarchy_catalog=teacher_base if args.teacher_hierarchy else None,
                hierarchy_path=args.teacher_hierarchy,
            )
        handler = handler_for(catalogs, default=default, indexes=indexes, app_url=args.app_url,
                              chat_models=parse_chat_models(args.chat_model), chat_pipeline=args.chat_pipeline,
                              chat_app_url=args.chat_app_url, teacher=teacher)
        with ThreadingHTTPServer(("127.0.0.1", args.port), handler) as server:
            print(f"Millennium Index Visualization at http://127.0.0.1:{server.server_port}", flush=True)
            server.serve_forever()
    except (OSError, ValueError, KeyError, BadZipFile, ElementTree.ParseError) as exc:
        parser.exit(1, f"Could not start Index Visualization: {exc}\n")
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
