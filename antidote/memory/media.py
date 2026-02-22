"""Media/content file store for Antidote.

Stores physical files under ~/.antidote/media/{images|videos|audio|documents}/
with UUID-prefixed filenames to avoid collisions. Metadata is kept in SQLite.

File type is detected from MIME type or extension via the stdlib mimetypes module.
"""

from __future__ import annotations

import logging
import mimetypes
import os
import uuid
from typing import Any

import aiosqlite

from antidote.memory.activity_log import now_sast

logger = logging.getLogger(__name__)

_SCHEMA = """
CREATE TABLE IF NOT EXISTS media_items (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    filename        TEXT    NOT NULL,
    original_name   TEXT    NOT NULL,
    file_type       TEXT    NOT NULL,
    mime_type       TEXT    NOT NULL DEFAULT '',
    file_size_bytes INTEGER NOT NULL DEFAULT 0,
    file_path       TEXT    NOT NULL,
    description     TEXT    NOT NULL DEFAULT '',
    tags            TEXT    NOT NULL DEFAULT '',
    uploaded_by     TEXT    NOT NULL DEFAULT 'admin',
    uploaded_at     TEXT    NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_media_file_type ON media_items(file_type);
CREATE INDEX IF NOT EXISTS idx_media_uploaded_by ON media_items(uploaded_by);
"""

# Maps MIME prefix → subdirectory name
_MIME_TO_TYPE: dict[str, str] = {
    "image": "images",
    "video": "videos",
    "audio": "audio",
}


def _detect_file_type(original_name: str, mime_type: str) -> tuple[str, str]:
    """Return (file_type, mime_type) pair.

    file_type: 'image' | 'video' | 'audio' | 'document'
    """
    if not mime_type:
        guessed, _ = mimetypes.guess_type(original_name)
        mime_type = guessed or "application/octet-stream"

    prefix = mime_type.split("/")[0]
    file_type = _MIME_TO_TYPE.get(prefix, "document")
    return file_type, mime_type


def _subdir_for_type(file_type: str) -> str:
    return {
        "image": "images",
        "video": "videos",
        "audio": "audio",
        "document": "documents",
    }.get(file_type, "documents")


class MediaStore:
    """SQLite-backed file store for images, videos, audio, and documents."""

    def __init__(self, db_path: str, storage_dir: str) -> None:
        self._db_path = db_path
        self._storage_dir = storage_dir
        self._db: aiosqlite.Connection | None = None

    async def initialize(self) -> None:
        """Create schema and storage subdirectories."""
        os.makedirs(self._storage_dir, exist_ok=True)
        for subdir in ("images", "videos", "audio", "documents"):
            os.makedirs(os.path.join(self._storage_dir, subdir), exist_ok=True)

        self._db = await aiosqlite.connect(self._db_path)
        self._db.row_factory = aiosqlite.Row
        await self._db.execute("PRAGMA journal_mode=WAL")
        await self._db.executescript(_SCHEMA)
        await self._db.commit()
        logger.debug("MediaStore initialized at %s", self._db_path)

    async def save_file(
        self,
        file_bytes: bytes,
        original_name: str,
        mime_type: str = "",
        uploaded_by: str = "admin",
        description: str = "",
        tags: str = "",
    ) -> dict[str, Any]:
        """Save file bytes and record metadata. Returns the saved item dict."""
        if self._db is None:
            raise RuntimeError("MediaStore not initialized")

        file_type, resolved_mime = _detect_file_type(original_name, mime_type)
        subdir = _subdir_for_type(file_type)

        # Build a UUID-prefixed filename to avoid collisions
        ext = os.path.splitext(original_name)[1] or ""
        unique_name = f"{uuid.uuid4().hex}{ext}"
        file_path = os.path.join(self._storage_dir, subdir, unique_name)

        with open(file_path, "wb") as fh:
            fh.write(file_bytes)

        file_size = len(file_bytes)
        uploaded_at = now_sast()

        cursor = await self._db.execute(
            """INSERT INTO media_items
               (filename, original_name, file_type, mime_type, file_size_bytes,
                file_path, description, tags, uploaded_by, uploaded_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                unique_name,
                original_name,
                file_type,
                resolved_mime,
                file_size,
                file_path,
                description,
                tags,
                uploaded_by,
                uploaded_at,
            ),
        )
        await self._db.commit()
        row_id = cursor.lastrowid or 0

        return {
            "id": row_id,
            "filename": unique_name,
            "original_name": original_name,
            "file_type": file_type,
            "mime_type": resolved_mime,
            "file_size_bytes": file_size,
            "file_path": file_path,
            "description": description,
            "tags": tags,
            "uploaded_by": uploaded_by,
            "uploaded_at": uploaded_at,
        }

    async def list_all(self, file_type_filter: str | None = None) -> list[dict[str, Any]]:
        """Return all media items, optionally filtered by file_type."""
        if self._db is None:
            return []
        try:
            if file_type_filter:
                async with self._db.execute(
                    "SELECT * FROM media_items WHERE file_type=? ORDER BY uploaded_at DESC",
                    (file_type_filter,),
                ) as cur:
                    rows = await cur.fetchall()
            else:
                async with self._db.execute(
                    "SELECT * FROM media_items ORDER BY uploaded_at DESC"
                ) as cur:
                    rows = await cur.fetchall()
            return [dict(r) for r in rows]
        except Exception as exc:
            logger.warning("MediaStore.list_all failed: %s", exc)
            return []

    async def get_by_id(self, media_id: int) -> dict[str, Any] | None:
        """Return metadata dict for a single item, or None."""
        if self._db is None:
            return None
        try:
            async with self._db.execute(
                "SELECT * FROM media_items WHERE id=?", (media_id,)
            ) as cur:
                row = await cur.fetchone()
            return dict(row) if row else None
        except Exception as exc:
            logger.warning("MediaStore.get_by_id failed: %s", exc)
            return None

    async def get_file_bytes(self, media_id: int) -> tuple[bytes, str] | None:
        """Return (file_bytes, mime_type) or None if not found."""
        item = await self.get_by_id(media_id)
        if not item:
            return None
        file_path = item["file_path"]
        if not os.path.exists(file_path):
            return None
        try:
            with open(file_path, "rb") as fh:
                data = fh.read()
            return data, item["mime_type"]
        except OSError as exc:
            logger.warning("MediaStore.get_file_bytes read error: %s", exc)
            return None

    async def delete_by_id(self, media_id: int) -> bool:
        """Delete DB record and physical file. Returns True on success."""
        if self._db is None:
            return False
        item = await self.get_by_id(media_id)
        if not item:
            return False
        # Remove physical file first
        try:
            if os.path.exists(item["file_path"]):
                os.unlink(item["file_path"])
        except OSError as exc:
            logger.warning("MediaStore: could not delete file %s: %s", item["file_path"], exc)
        # Always remove DB row
        try:
            await self._db.execute("DELETE FROM media_items WHERE id=?", (media_id,))
            await self._db.commit()
            return True
        except Exception as exc:
            logger.warning("MediaStore.delete_by_id DB error: %s", exc)
            return False

    async def close(self) -> None:
        if self._db is not None:
            await self._db.close()
            self._db = None
