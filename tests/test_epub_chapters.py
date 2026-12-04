import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from ebooklib import epub

from app.indexing.passages import _extract


class EpubChapterTests(unittest.TestCase):
    def test_chapter_spans_multiple_spine_documents(self):
        book = epub.EpubBook()
        book.set_identifier("split-chapter")
        book.set_title("Split chapter")
        book.set_language("en")
        docs = []
        for index, content in enumerate((
            "<p>CHAPTER 1</p>",
            "<p>First chapter opening.</p>",
            "<p>First chapter continuation.</p>",
            "<h1>CHAPTER 2</h1><p>Second chapter opening.</p>",
            "<h1>A NOTE ABOUT THE AUTHOR</h1><p>Author biography.</p>",
        )):
            doc = epub.EpubHtml(title=str(index), file_name=f"section-{index}.xhtml")
            doc.content = content
            book.add_item(doc)
            docs.append(doc)
        book.toc = [epub.Link(docs[0].file_name, "CHAPTER 1", "chapter-one")]
        book.spine = docs
        book.add_item(epub.EpubNcx())
        with TemporaryDirectory() as directory:
            path = Path(directory) / "split.epub"
            epub.write_epub(str(path), book)
            labels = {row["text"]: row["chapter"] for row in _extract(path, 1200)}
        self.assertEqual(labels["First chapter opening."], "CHAPTER 1")
        self.assertEqual(labels["First chapter continuation."], "CHAPTER 1")
        self.assertEqual(labels["Second chapter opening."], "CHAPTER 2")
        self.assertEqual(labels["Author biography."], "A NOTE ABOUT THE AUTHOR")
