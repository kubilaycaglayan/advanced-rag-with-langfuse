"""Read-only, loopback-only Millennium Index Visualization frontend."""
import argparse
from collections import defaultdict
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
from xml.etree import ElementTree
from zipfile import BadZipFile, ZipFile
import re
from urllib.parse import quote, unquote, urlsplit
from urllib.request import Request, urlopen

STATIC = Path(__file__).resolve().parent / "static"
ROOT = STATIC.parents[2]
DATA = ROOT / "data" / "millennium"
BOOKS = ROOT / "corpora" / "millennium" / "books"
DEFAULT_CARDS = "millennium_books_6ceed065d4141e932cac_entities_068793a427c6.json"


def load_passages(qdrant, collection):
    url = f"{qdrant.rstrip('/')}/collections/{quote(collection, safe='')}/points/scroll"
    body = {"limit": 256, "with_payload": True, "with_vector": False}
    while True:
        request = Request(url, json.dumps(body).encode(), {"Content-Type": "application/json"})
        with urlopen(request, timeout=15) as response:
            result = json.load(response)["result"]
        for point in result["points"]:
            yield point["payload"] | {"id": str(point["id"])}
        if result["next_page_offset"] is None:
            break
        body["offset"] = result["next_page_offset"]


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
    def __init__(self, cards_path, cache_path, qdrant, books=BOOKS):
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
        fields = ("id", "book", "chapter", "section", "paragraph")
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

    def passage(self, member):
        return self.passages[member] | self.neighbors[member] | {
            "cards": [self.directory[key] for key in sorted(self.card_links.get(member, ()))],
        }


def handler_for(catalog):
    class Handler(BaseHTTPRequestHandler):
        def send(self, content, content_type, status=200):
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(content)))
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Security-Policy", "default-src 'self'; object-src 'none'; frame-ancestors 'none'")
            self.end_headers()
            self.wfile.write(content)

        def do_GET(self):
            path = urlsplit(self.path).path
            assets = {
                "/": ("index.html", "text/html"),
                "/entity-cards": ("entity-cards.html", "text/html"),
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
                if path == "/api/index":
                    result = catalog.index
                elif path.startswith("/api/card/"):
                    result = catalog.card(unquote(path.removeprefix("/api/card/")))
                elif path.startswith("/api/passage/"):
                    result = catalog.passage(unquote(path.removeprefix("/api/passage/")))
                else:
                    raise KeyError(path)
            except KeyError:
                self.send(b'{"error":"Not found"}', "application/json", 404)
                return
            self.send(json.dumps(result, ensure_ascii=False).encode(), "application/json; charset=utf-8")

    return Handler


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--cards", type=Path, default=DATA / "entity-cards" / DEFAULT_CARDS)
    parser.add_argument("--cache", type=Path, default=DATA / "entities.jsonl")
    parser.add_argument("--books", type=Path, default=BOOKS)
    parser.add_argument("--qdrant", default="http://127.0.0.1:6334")
    args = parser.parse_args()
    try:
        catalog = Catalog(args.cards, args.cache, args.qdrant, args.books)
        with ThreadingHTTPServer(("127.0.0.1", args.port), handler_for(catalog)) as server:
            print(f"Millennium Index Visualization at http://127.0.0.1:{server.server_port}", flush=True)
            server.serve_forever()
    except (OSError, ValueError, KeyError, BadZipFile, ElementTree.ParseError) as exc:
        parser.exit(1, f"Could not start Index Visualization: {exc}\n")
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
