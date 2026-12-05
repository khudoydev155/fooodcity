# bot/services/image_service.py
"""Image Service – orchestration layer for Food City image pipeline."""

import asyncio
import logging
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Tuple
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
    DeleteError,
    StorageError,
    UploadError,
    archive_file,
    delete_file,
    upload_file,
)

logger = logging.getLogger(__name__)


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
    parsed = urlparse(public_url)
    parts = parsed.path.split("/public/")
    if len(parts) != 2:
        return ""
    key = parts[1].lstrip("/")
    bucket_prefix = f"{config.STORAGE_BUCKET}/"
    if key.startswith(bucket_prefix):
        key = key[len(bucket_prefix):]
    return key


class ImageService:
    """High-level, async-safe image upload orchestration."""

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

        # 3. Fetch menu item & deduplicate
        menu_item = await db.get_menu_item_by_product_code(product_code)
        if not menu_item:
            raise ImageServiceError(f"Menu item not found for product code: {product_code}")
        menu_item_id = menu_item["id"]

        existing = await db._run_sync(
            db.client.table("menu_item_images")
            .select("id", "image_hash")
            .eq("menu_item_id", menu_item_id)
            .eq("is_active", True)
            .eq("is_deleted", False)
            .execute,
        )
        for rec in (existing.data or []):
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

        # 4. Archive previous active images FIRST so we never move the newly uploaded files
        archived_rows = []
        try:
            archived_rows = await db.archive_active_images(menu_item_id)
            for prev in archived_rows:
                prev_main = prev.get("storage_path") or _extract_storage_path(prev.get("image_url") or "")
                if prev_main:
                    await archive_file(product_code, prev_main)
                prev_thumb = prev.get("thumb_path") or _extract_storage_path(prev.get("thumb_url") or "")
                if prev_thumb:
                    await archive_file(product_code, prev_thumb)
        except (DeleteError, StorageError) as exc:
            logger.error("image_service.archive_failed product_code=%s error=%s", product_code, exc)
            for prev in archived_rows:
                await db._run_sync(
                    db.client.table("menu_item_images")
                    .update({"is_active": True, "is_archived": False, "archived_at": None})
                    .eq("id", prev["id"])
                    .execute
                )
            raise ImageServiceError("archive failure – aborted before upload") from exc

        # 5. Upload versioned main & thumbnail (cache-busting & collision-free)
        version = uuid.uuid4().hex[:8]
        main_key = f"products/{product_code}/{version}_main.webp"
        thumb_key = f"products/{product_code}/{version}_thumb.webp"
        try:
            main_url = await upload_file(product_code, processed.main_bytes, kind="main", version=version)
            thumb_url = await upload_file(product_code, processed.thumb_bytes, kind="thumb", version=version)
        except UploadError as exc:
            logger.error("image_service.upload_failed product_code=%s error=%s", product_code, exc)
            await delete_file(main_key)
            for prev in archived_rows:
                await db._run_sync(
                    db.client.table("menu_item_images")
                    .update({"is_active": True, "is_archived": False, "archived_at": None})
                    .eq("id", prev["id"])
                    .execute
                )
            raise ImageServiceError(str(exc)) from exc

        # 6. Persist image record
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
            for prev in archived_rows:
                await db._run_sync(
                    db.client.table("menu_item_images")
                    .update({"is_active": True, "is_archived": False, "archived_at": None})
                    .eq("id", prev["id"])
                    .execute
                )
            raise ImageServiceError("DB insert failed – uploads rolled back") from exc

        # 7. Update menu_items row
        try:
            updated = await db.update_menu_item_image_urls(menu_item_id, main_url, thumb_url)
            if not updated:
                raise ImageServiceError("Failed to update menu_items URLs")
        except Exception as exc:
            logger.error("image_service.menu_item_update_failed_rollback product_code=%s error=%s", product_code, exc)
            await db._run_sync(
                db.client.table("menu_item_images").delete().eq("id", image_id).execute,
            )
            await asyncio.gather(
                delete_file(main_key),
                delete_file(thumb_key),
                return_exceptions=True,
            )
            for prev in archived_rows:
                await db._run_sync(
                    db.client.table("menu_item_images")
                    .update({"is_active": True, "is_archived": False, "archived_at": None})
                    .eq("id", prev["id"])
                    .execute
                )
            raise ImageServiceError("menu_items update failed – all changes rolled back") from exc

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
