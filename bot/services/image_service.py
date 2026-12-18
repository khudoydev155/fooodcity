# bot/services/image_service.py
"""Image Service – orchestration layer for GUSTO / Food City image pipeline."""

import asyncio
import logging
import time
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Tuple
from urllib.parse import urlparse

from bot.config import config
from bot.database import db
from bot.utils.image_processor import (
    ImageProcessingError,
    ImageValidationError,
    ProcessedImage,
    process_image,
    validate_image,
)
from bot.utils.storage_helper import (
    StorageError,
    UploadError,
    archive_file,
    delete_file,
    upload_file,
)

logger = logging.getLogger(__name__)

_PRODUCT_UPLOAD_LOCKS: dict[str, tuple[asyncio.Lock, float]] = {}


def _get_product_lock(product_code: str) -> asyncio.Lock:
    now = time.monotonic()
    ttl = max(30, int(getattr(config, "UPLOAD_LOCK_TTL_SECONDS", 120) or 120))
    stale = [k for k, (lk, ts) in _PRODUCT_UPLOAD_LOCKS.items() if not lk.locked() and (now - ts) > ttl]
    for k in stale:
        _PRODUCT_UPLOAD_LOCKS.pop(k, None)
    entry = _PRODUCT_UPLOAD_LOCKS.get(product_code)
    if entry is None:
        lock = asyncio.Lock()
    else:
        lock = entry[0]
    _PRODUCT_UPLOAD_LOCKS[product_code] = (lock, now)
    return lock


@dataclass(frozen=True)
class ImageUploadResult:
    main_url: str
    thumb_url: str
    was_duplicate: bool = False
    raw_hash: str = ""
    processed_hash: str = ""
    dimensions: Tuple[int, int] = (0, 0)
    size_main: int = 0
    size_thumb: int = 0


class ImageServiceError(Exception):
    """Base class for unrecoverable errors raised by :class:`ImageService`."""


def _extract_storage_path(public_url: str) -> str:
    """Extracts object key relative to the configured bucket from a Supabase public URL."""
    parsed = urlparse(str(public_url or ""))
    parts = parsed.path.split("/public/")
    if len(parts) != 2:
        return ""
    key = parts[1].lstrip("/")
    bucket_prefix = f"{config.STORAGE_BUCKET}/"
    if key.startswith(bucket_prefix):
        key = key[len(bucket_prefix):]
    return key


class ImageService:
    """High-level, async-safe image upload orchestration with upload-before-archive rollback."""

    @staticmethod
    async def cleanup_menu_item_storage(images: list[dict[str, Any]]) -> None:
        """Best-effort Storage cleanup when a menu item is deleted or replaced."""
        if not images or db.storage_client is None:
            return
        paths: list[str] = []
        for img in images:
            for key_field, url_field in (("storage_path", "image_url"), ("thumb_path", "thumb_url")):
                path = str(img.get(key_field) or _extract_storage_path(img.get(url_field) or "")).strip()
                if path and path not in paths:
                    paths.append(path)
        if not paths:
            return
        await asyncio.gather(*(delete_file(p) for p in paths), return_exceptions=True)

    @staticmethod
    async def delete_storage_url(public_url: str | None) -> bool:
        """Removes a Supabase Storage object referenced by public_url (e.g. old banner/story)."""
        if not public_url or db.storage_client is None:
            return False
        key = _extract_storage_path(public_url)
        if not key:
            return False
        try:
            await delete_file(key)
            return True
        except Exception as exc:
            logger.warning("Failed deleting orphan storage object %s: %s", key, exc)
            return False

    @staticmethod
    async def upload_product_image(
        product_code: str,
        raw_bytes: bytes,
        uploaded_by: int = 0,
    ) -> ImageUploadResult:
        logger.info("image_service.upload.start product_code=%s", product_code)

        # 1. Validation
        try:
            val_res = validate_image(raw_bytes)
            if val_res.mime not in ("image/jpeg", "image/png", "image/webp"):
                raise ImageValidationError("Faqat JPG, PNG yoki WEBP formatidagi rasmlar qabul qilinadi")
        except ImageValidationError as exc:
            logger.warning("image_service.validation_failed product_code=%s error=%s", product_code, exc)
            raise ImageServiceError(str(exc)) from exc

        # 2. Processing
        try:
            processed: ProcessedImage = await process_image(raw_bytes)
        except ImageProcessingError as exc:
            logger.error("image_service.processing_failed product_code=%s error=%s", product_code, exc)
            raise ImageServiceError(str(exc)) from exc

        lock = _get_product_lock(product_code)
        async with lock:
            # 3. Fetch menu item & deduplicate
            menu_item = await db.get_menu_item_by_product_code(product_code)
            if not menu_item:
                raise ImageServiceError(f"Menu item not found for product code: {product_code}")
            menu_item_id = menu_item["id"]

            prev_active = await db._query(
                """
                SELECT id, image_hash, storage_path, thumb_path, image_url, thumb_url
                FROM menu_item_images
                WHERE menu_item_id = %s AND is_active = TRUE AND is_deleted = FALSE
                """,
                (menu_item_id,),
            )
            for rec in prev_active:
                if rec.get("image_hash") == processed.raw_hash and menu_item.get("image_url"):
                    logger.info("image_service.duplicate_detected product_code=%s image_id=%s", product_code, rec["id"])
                    return ImageUploadResult(
                        main_url=menu_item.get("image_url") or "",
                        thumb_url=menu_item.get("image_thumb_url") or "",
                        was_duplicate=True,
                        raw_hash=processed.raw_hash,
                        processed_hash=processed.processed_hash,
                        dimensions=processed.dimensions,
                        size_main=len(processed.main_bytes),
                        size_thumb=len(processed.thumb_bytes),
                    )

            # 4. Upload NEW versioned main & thumbnail FIRST (existing images remain untouched on failure)
            version = uuid.uuid4().hex[:8]
            main_key = f"products/{product_code}/{version}_main.webp"
            thumb_key = f"products/{product_code}/{version}_thumb.webp"
            try:
                main_url = await upload_file(product_code, processed.main_bytes, kind="main", version=version)
                thumb_url = await upload_file(product_code, processed.thumb_bytes, kind="thumb", version=version)
            except UploadError as exc:
                logger.error("image_service.upload_failed product_code=%s error=%s", product_code, exc)
                await asyncio.gather(
                    delete_file(main_key),
                    delete_file(thumb_key),
                    return_exceptions=True,
                )
                raise ImageServiceError(str(exc)) from exc

            # 5. Deactivate previous DB image rows only after new files uploaded safely, then insert new row
            archived_db_ids: list[str] = []
            for prev in prev_active:
                archived_db_ids.append(prev["id"])
                await db._update_rows(
                    "menu_item_images",
                    {"is_active": False, "is_archived": True, "archived_at": datetime.now(timezone.utc).isoformat()},
                    {"id": prev["id"]},
                )

            image_id = str(uuid.uuid4())
            record = {
                "id": image_id,
                "menu_item_id": menu_item_id,
                "image_type": "MAIN",
                "image_url": main_url,
                "thumb_url": thumb_url,
                "storage_path": main_key,
                "thumb_path": thumb_key,
                "image_hash": processed.raw_hash,
                "mime_type": "image/webp",
                "file_size": len(processed.main_bytes),
                "width": processed.dimensions[0],
                "height": processed.dimensions[1],
                "is_primary": True,
                "is_active": True,
                "is_archived": False,
                "is_deleted": False,
                "uploaded_by": uploaded_by,
                "created_at": datetime.now(timezone.utc).isoformat(),
            }
            try:
                inserted = await db.insert_image_record(record)
                if not inserted:
                    raise ImageServiceError("Failed to insert image record into DB")
            except Exception as exc:
                logger.error("image_service.db_insert_failed_rollback product_code=%s error=%s", product_code, exc)
                await asyncio.gather(
                    delete_file(main_key),
                    delete_file(thumb_key),
                    return_exceptions=True,
                )
                for prev_id in archived_db_ids:
                    await db._update_rows(
                        "menu_item_images",
                        {"is_active": True, "is_archived": False, "archived_at": None},
                        {"id": prev_id},
                    )
                raise ImageServiceError("DB insert failed – uploads rolled back") from exc

            # 6. Update menu_items row
            try:
                updated = await db.update_menu_item_image_urls(menu_item_id, main_url, thumb_url)
                if not updated:
                    raise ImageServiceError("Failed to update menu_items URLs")
            except Exception as exc:
                logger.error("image_service.menu_item_update_failed_rollback product_code=%s error=%s", product_code, exc)
                await db._query("DELETE FROM menu_item_images WHERE id = %s", (image_id,))
                await asyncio.gather(
                    delete_file(main_key),
                    delete_file(thumb_key),
                    return_exceptions=True,
                )
                for prev_id in archived_db_ids:
                    await db._update_rows(
                        "menu_item_images",
                        {"is_active": True, "is_archived": False, "archived_at": None},
                        {"id": prev_id},
                    )
                raise ImageServiceError("menu_items update failed – all changes rolled back") from exc

            # 7. Safely move previous Storage files to archive AFTER live URLs swapped cleanly
            for prev in prev_active:
                for key_field, url_field in (("storage_path", "image_url"), ("thumb_path", "thumb_url")):
                    prev_path = prev.get(key_field) or _extract_storage_path(prev.get(url_field) or "")
                    if prev_path:
                        try:
                            await archive_file(product_code, prev_path)
                        except StorageError as exc:
                            logger.warning(
                                "image_service.post_swap_archive_warning product_code=%s path=%s error=%s",
                                product_code,
                                prev_path,
                                exc,
                            )

            logger.info("image_service.upload_success product_code=%s image_id=%s", product_code, image_id)
            return ImageUploadResult(
                main_url=main_url,
                thumb_url=thumb_url,
                was_duplicate=False,
                raw_hash=processed.raw_hash,
                processed_hash=processed.processed_hash,
                dimensions=processed.dimensions,
                size_main=len(processed.main_bytes),
                size_thumb=len(processed.thumb_bytes),
            )
