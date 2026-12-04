# Millennium Entity Explorer

Run from the repository root with Python 3.9 or newer, the local Millennium data files and source EPUBs, and Qdrant running.

```sh
python frontends/entity-explorer/server.py
```

Open [the explorer](http://127.0.0.1:8765). The server binds to IPv4 loopback and uses the card file and Qdrant collection verified against Millennium v2.20. It loads the catalog at startup and reads from Qdrant without changing the index. It needs neither the question-answering backend nor the Millennium frontend.

- Search by name or alias and filter by entity type.
- Open a card to see extracted claims, relationship evidence, and passages grouped by book.
- Use Graph to browse the current entity’s immediate neighbors.
- Open source passages, read adjacent passages in EPUB reading order, and follow links back to cards.
- Bookmark card and passage URLs. Use the Data source panel to see the exact snapshot and collection.

The default Qdrant address is `http://127.0.0.1:6334`. Use `--qdrant URL` if the address differs and `--port PORT` if 8765 is occupied. To switch snapshots, pass `--cards PATH` and, if needed, the matching extraction cache with `--cache PATH`. Use `--books DIRECTORY` if the source EPUBs are stored outside the corpus directory. The server derives the collection from the card filename and checks that all referenced passages exist. Source windows are shown when the extraction cache provides matching evidence.
