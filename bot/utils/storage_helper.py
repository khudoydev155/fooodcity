import asyncio
import logging
import os
from datetime import datetime, timezone
from typing import Any, Optional

from supabase import Client, create_client
from bot.config import config

IMAGE_BUCKET = config.STORAGE_BUCKET

logger = logging.getLogger(__name__)


class StorageError(RuntimeError):
    """Base class for storage-related errors."""


class UploadError(StorageError):
    """Raised when an upload cannot be completed."""


class DeleteError(StorageError):
    """Raised when deletion fails."""


def _get_client() -> Client:
    from bot.database import db
    if db.client is not None:
        return db.client
    url = config.SUPABASE_URL or os.getenv("PROJECT_URL")
    key = config.SUPABASE_SERVICE_KEY or os.getenv("SERVICE_ROLE")
    if not url or not key:
        raise StorageError("Supabase credentials are not set in the environment")
    return create_client(url, key)


def _get_storage() -> Any:
    return _get_client().storage.from_(IMAGE_BUCKET)


def _normalize_object_path(path: str) -> str:
    clean = str(path or "").lstrip("/")
    bucket_prefix = f"{IMAGE_BUCKET}/"
    if clean.startswith(bucket_prefix):
        clean = clean[len(bucket_prefix):]
    return clean


def _timestamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S")


def _main_path(product_code: str, version: str | None = None) -> str:
    if version:
        return f"products/{product_code}/{version}_main.webp"
    return f"products/{product_code}/main.webp"


def _thumb_path(product_code: str, version: str | None = None) -> str:
    if version:
        return f"products/{product_code}/{version}_thumb.webp"
    return f"products/{product_code}/thumb.webp"


def _archive_path(product_code: str, original_path: str) -> str:
    base, ext = os.path.splitext(os.path.basename(original_path))
    return f"archive/products/{product_code}/{base}_{_timestamp()}{ext}"


async def upload_file(
    product_code: str,
    data: bytes,
    *,
    thumbnail: bool = False,
    kind: Optional[str] = None,
    version: Optional[str] = None,
    content_type: str = "image/webp",
) -> str:
    """Upload *data* to Supabase Storage safely via a synchronous worker thread."""
    is_thumb = thumbnail or (kind == "thumb")
    path = _thumb_path(product_code, version) if is_thumb else _main_path(product_code, version)
    logger.info("Uploading image product_code=%s path=%s thumbnail=%s", product_code, path, is_thumb)
    storage = _get_storage()
    try:
        def _upload():
            return storage.upload(
                path,
                data,
                file_options={"content-type": content_type, "x-upsert": "true"},
            )

        result = await asyncio.to_thread(_upload)
        status_code = getattr(result, "status_code", 200)
        if status_code not in (200, 201):
            text = getattr(result, "text", str(result))
            raise UploadError(f"Upload failed with status {status_code}: {text}")
        url = storage.get_public_url(path)
        logger.info("Upload succeeded product_code=%s path=%s", product_code, path)
        return url
    except UploadError:
        raise
    except Exception as exc:
        logger.error("Upload failed product_code=%s path=%s", product_code, path, exc_info=True)
        raise UploadError(str(exc)) from exc


async def delete_file(path: str) -> None:
    """Delete a file at *path* from the bucket."""
    clean_path = _normalize_object_path(path)
    if not clean_path:
        return
    logger.info("Deleting file path=%s", clean_path)
    storage = _get_storage()
    try:
        def _delete():
            return storage.remove([clean_path])

        result = await asyncio.to_thread(_delete)
        if result is not None and not isinstance(result, (list, dict)):
            raise DeleteError(f"Unexpected delete response: {result}")
        logger.info("Deletion succeeded path=%s", clean_path)
    except DeleteError:
        raise
    except Exception as exc:
        logger.error("Deletion failed path=%s", clean_path, exc_info=True)
        raise DeleteError(str(exc)) from exc


async def archive_file(product_code: str, original_path: str) -> str:
    """Move *original_path* to the archive folder."""
    clean_path = _normalize_object_path(original_path)
    if not clean_path:
        return ""
    archive_path = _archive_path(product_code, clean_path)
    logger.info("Archiving file original_path=%s archive_path=%s", clean_path, archive_path)
    storage = _get_storage()
    try:
        def _move():
            return storage.move(clean_path, archive_path)

        await asyncio.to_thread(_move)
        url = storage.get_public_url(archive_path)
        logger.info("Archive move succeeded archive_path=%s", archive_path)
        return url
    except Exception as exc:
        err_low = str(exc).lower()
        if "not found" in err_low or "404" in err_low or "no such" in err_low:
            logger.warning("Archive skipped; source missing original_path=%s", clean_path)
            return ""
        logger.error(
            "Archive operation failed original_path=%s archive_path=%s",
            clean_path,
            archive_path,
            exc_info=True,
        )
        raise StorageError(str(exc)) from exc


async def get_public_url(path: str) -> str:
    storage = _get_storage()
    return storage.get_public_url(_normalize_object_path(path))


__all__ = [
    "upload_file",
    "delete_file",
    "archive_file",
    "get_public_url",
    "UploadError",
    "DeleteError",
    "StorageError",
]
