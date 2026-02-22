"""Document knowledge base — storage and retrieval layer.

Chunks documents into 512-token pieces, embeds them with sentence-transformers,
and stores everything in a SQLite table alongside the main memory database.
Retrieval is by cosine similarity on the embeddings, with plain text fallback
(SQLite LIKE) when embeddings are unavailable.

Drop files into ~/.antidote/documents/ and call ingest_document() (or use
the IngestDocumentTool) to make them searchable.
"""

from __future__ import annotations

import logging
import os
import struct

import aiosqlite

from antidote.memory.embedder import get_embedder

logger = logging.getLogger(__name__)

_SCHEMA = """
CREATE TABLE IF NOT EXISTS documents (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    filename    TEXT NOT NULL,
    chunk_index INTEGER NOT NULL DEFAULT 0,
    content     TEXT NOT NULL,
    embedding   BLOB,
    created_at  TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_documents_filename ON documents(filename);
"""

_CHUNK_SIZE = 512      # tokens (approximated as chars / 4)
_CHUNK_OVERLAP = 50    # token overlap between chunks
_CHUNK_CHARS = _CHUNK_SIZE * 4
_OVERLAP_CHARS = _CHUNK_OVERLAP * 4


def _chunk_text(text: str) -> list[str]:
    """Split text into overlapping chunks of ~512 tokens."""
    chunks = []
    start = 0
    while start < len(text):
        end = start + _CHUNK_CHARS
        chunk = text[start:end].strip()
        if chunk:
            chunks.append(chunk)
        if end >= len(text):
            break
        start = end - _OVERLAP_CHARS
    return chunks


def _embedding_to_blob(vec) -> bytes | None:
    """Serialize a float32 numpy array to bytes for SQLite BLOB storage."""
    if vec is None:
        return None
    try:
        return struct.pack(f"{len(vec)}f", *vec)
    except Exception:
        return None


def _blob_to_embedding(blob: bytes):
    """Deserialize a BLOB back to a list of floats."""
    if not blob:
        return None
    try:
        import numpy as np
        n = len(blob) // 4
        floats = struct.unpack(f"{n}f", blob)
        return np.array(floats, dtype="float32")
    except Exception:
        return None


def parse_document(path: str) -> str:
    """Extract plain text from a file. Supports PDF, DOCX, XLSX, TXT/MD."""
    ext = os.path.splitext(path)[1].lower()
    try:
        if ext == ".pdf":
            try:
                import PyPDF2
                with open(path, "rb") as f:
                    reader = PyPDF2.PdfReader(f)
                    return "\n".join(
                        page.extract_text() or "" for page in reader.pages
                    )
            except ImportError:
                logger.warning("PyPDF2 not installed — install with: pip install PyPDF2")
                return ""

        elif ext in (".docx",):
            try:
                import docx
                doc = docx.Document(path)
                return "\n".join(para.text for para in doc.paragraphs)
            except ImportError:
                logger.warning("python-docx not installed — install with: pip install python-docx")
                return ""

        elif ext in (".xlsx", ".xls"):
            try:
                import openpyxl
                wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
                lines = []
                for sheet in wb.worksheets:
                    for row in sheet.iter_rows(values_only=True):
                        row_text = "\t".join(str(c) if c is not None else "" for c in row)
                        if row_text.strip():
                            lines.append(row_text)
                return "\n".join(lines)
            except ImportError:
                logger.warning("openpyxl not installed — install with: pip install openpyxl")
                return ""

        else:
            # Plain text, markdown, CSV, etc.
            with open(path, "r", encoding="utf-8", errors="replace") as f:
                return f.read()

    except Exception as exc:
        logger.error("Failed to parse document '%s': %s", path, exc)
        return ""


class DocStore:
    """Stores and searches document chunks with vector embeddings.

    Usage:
        store = DocStore("~/.antidote/memory.db")
        await store.initialize()
        count = await store.ingest("/path/to/doc.pdf")
        results = await store.search("quarterly revenue")
    """

    def __init__(self, db_path: str) -> None:
        self._db_path = os.path.expanduser(db_path)
        self._db: aiosqlite.Connection | None = None

    async def initialize(self) -> None:
        os.makedirs(os.path.dirname(self._db_path), exist_ok=True)
        self._db = await aiosqlite.connect(self._db_path)
        await self._db.execute("PRAGMA journal_mode=WAL")
        await self._db.executescript(_SCHEMA)
        await self._db.commit()

    async def _ensure_db(self) -> aiosqlite.Connection:
        if self._db is None:
            await self.initialize()
        assert self._db is not None
        return self._db

    async def ingest(self, path: str) -> int:
        """Parse, chunk, embed, and store a document. Returns chunk count."""
        db = await self._ensure_db()
        filename = os.path.basename(path)

        # Remove existing chunks for this file
        await db.execute("DELETE FROM documents WHERE filename = ?", (filename,))
        await db.commit()

        text = parse_document(path)
        if not text.strip():
            logger.warning("No text extracted from '%s'", path)
            return 0

        chunks = _chunk_text(text)
        embedder = get_embedder()

        for idx, chunk in enumerate(chunks):
            embedding_blob = None
            if embedder is not None:
                vec = embedder.encode(chunk)
                embedding_blob = _embedding_to_blob(vec)

            await db.execute(
                "INSERT INTO documents (filename, chunk_index, content, embedding) VALUES (?, ?, ?, ?)",
                (filename, idx, chunk, embedding_blob),
            )

        await db.commit()
        logger.info("Ingested '%s': %d chunk(s)", filename, len(chunks))
        return len(chunks)

    async def search(self, query: str, limit: int = 5) -> list[dict]:
        """Return top-k chunks most relevant to the query.

        Uses cosine similarity when embeddings are available, otherwise
        falls back to a simple LIKE keyword search.
        """
        db = await self._ensure_db()
        embedder = get_embedder()

        if embedder is not None:
            query_vec = embedder.encode(query)
            if query_vec is not None:
                return await self._vector_search(db, query_vec, limit)

        return await self._keyword_search(db, query, limit)

    async def _vector_search(self, db, query_vec, limit: int) -> list[dict]:
        """Cosine similarity search over stored embeddings."""
        results = []
        async with db.execute(
            "SELECT id, filename, chunk_index, content, embedding FROM documents WHERE embedding IS NOT NULL"
        ) as cursor:
            async for row in cursor:
                blob = row[4]
                chunk_vec = _blob_to_embedding(blob)
                if chunk_vec is None:
                    continue
                embedder = get_embedder()
                score = embedder.cosine(query_vec, chunk_vec) if embedder else 0.0
                results.append({
                    "id": row[0],
                    "filename": row[1],
                    "chunk_index": row[2],
                    "content": row[3],
                    "score": score,
                })

        results.sort(key=lambda x: x["score"], reverse=True)
        return results[:limit]

    async def _keyword_search(self, db, query: str, limit: int) -> list[dict]:
        """Simple LIKE keyword search fallback."""
        results = []
        words = query.split()[:5]  # Use first 5 words to avoid over-filtering
        for word in words:
            async with db.execute(
                "SELECT id, filename, chunk_index, content FROM documents WHERE content LIKE ? LIMIT ?",
                (f"%{word}%", limit),
            ) as cursor:
                async for row in cursor:
                    entry = {
                        "id": row[0],
                        "filename": row[1],
                        "chunk_index": row[2],
                        "content": row[3],
                        "score": 0.5,
                    }
                    if entry not in results:
                        results.append(entry)
            if len(results) >= limit:
                break

        return results[:limit]

    async def list_documents(self) -> list[str]:
        """Return a list of all ingested filenames."""
        db = await self._ensure_db()
        names = set()
        async with db.execute("SELECT DISTINCT filename FROM documents ORDER BY filename") as cursor:
            async for row in cursor:
                names.add(row[0])
        return sorted(names)

    async def delete_document(self, filename: str) -> int:
        """Remove all chunks for a given filename. Returns chunk count deleted."""
        db = await self._ensure_db()
        async with db.execute(
            "DELETE FROM documents WHERE filename = ?", (filename,)
        ) as cursor:
            deleted = cursor.rowcount
        await db.commit()
        return deleted

    async def close(self) -> None:
        if self._db is not None:
            await self._db.close()
            self._db = None
