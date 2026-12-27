"""Unit checks for unique-quote qrels remapping."""
import unittest

from app.evaluation.qrels_remap import match_passage, remap_qrels


PASSAGES = [
    {"id": "aaaaaaaa-1111", "text": "alpha quote lives here", "book": "Book A", "chapter": None, "paragraph": 3},
    {"id": "bbbbbbbb-2222", "text": "beta quote lives here", "book": "Book B", "chapter": "Two", "paragraph": 8},
]


class QrelsRemapChecks(unittest.TestCase):
    def test_unique_quote_rewrites_ids(self):
        document = {
            "version": 5,
            "index_collection": "old",
            "datasets": {"set": {"item": {"question": "q", "passages": [{
                "id": "old-id", "short_id": "old-id"[:8], "book": "Book A",
                "paragraph_start": 3, "paragraph_end": 3, "relevance": "direct",
                "quote": "alpha quote lives here",
            }]}}},
        }
        remapped = remap_qrels(document, "new-collection", PASSAGES)
        row = remapped["datasets"]["set"]["item"]["passages"][0]
        self.assertEqual(remapped["index_collection"], "new-collection")
        self.assertEqual(row["id"], "aaaaaaaa-1111")
        self.assertEqual(row["short_id"], "aaaaaaaa")
        self.assertEqual(remapped["remap"]["rewritten_ids"], 1)
        self.assertEqual(document["datasets"]["set"]["item"]["passages"][0]["id"], "old-id")

    def test_missing_or_ambiguous_quotes_fail_closed(self):
        with self.assertRaisesRegex(ValueError, "not found"):
            match_passage({"quote": "missing", "short_id": "x"}, PASSAGES)
        ambiguous = PASSAGES + [{"id": "cccccccc-3333", "text": "alpha quote lives here too",
                                 "book": "Book A", "chapter": None, "paragraph": 4}]
        with self.assertRaisesRegex(ValueError, "matched 2"):
            match_passage({"quote": "alpha quote lives here", "short_id": "x", "book": "Book A"},
                          ambiguous)

    def test_book_filter_disambiguates_duplicate_quotes(self):
        passages = [
            {"id": "aaaaaaaa-1111", "text": "shared quote", "book": "Book A", "paragraph": 1},
            {"id": "bbbbbbbb-2222", "text": "shared quote", "book": "Book B", "paragraph": 1},
        ]
        match = match_passage({"quote": "shared quote", "book": "Book B", "paragraph_start": 1,
                               "short_id": "x"}, passages)
        self.assertEqual(match["id"], "bbbbbbbb-2222")


if __name__ == "__main__":
    unittest.main()
