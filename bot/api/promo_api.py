import asyncio
import io
import logging
import uuid

from aiohttp import web
from PIL import Image, ImageOps, UnidentifiedImageError

from bot.api.router import require_admin_role, routes, verify_admin_token
from bot.config import config
from bot.database import db

logger = logging.getLogger(__name__)
MAX_PROMO_IMAGE_BYTES = 10 * 1024 * 1024
PROMO_IMAGE_BUCKET = config.STORAGE_BUCKET
PROMO_FIELDS = (
    "id,kind,title_uz,title_ru,title_en,subtitle_uz,subtitle_ru,subtitle_en,"
    "image_url,link_url,sort_order,is_active,created_at,updated_at"
)


def _convert_promo_webp_sync(raw_bytes: bytes) -> bytes:
    with Image.open(io.BytesIO(raw_bytes)) as source:
        if source.format not in {"JPEG", "PNG", "WEBP"}:
            raise ValueError("Unsupported format")
        if source.width * source.height > 40_000_000:
            raise ValueError("Image too large")
        image = ImageOps.exif_transpose(source).convert("RGB")
        image.thumbnail((1920, 1920), getattr(Image, "Resampling", Image).LANCZOS)
        output = io.BytesIO()
        image.save(output, format="WEBP", quality=82, method=6)
        return output.getvalue()


@routes.get("/api/promotions")
async def get_public_promotions(request: web.Request):
    try:
        promos = await db.get_public_promotions()
        return web.json_response(promos, headers={"Cache-Control": "public, max-age=30"})
    except Exception:
        logger.exception("Public promotions query failed")
        return web.json_response({"error": "Promolarni yuklab bo'lmadi"}, status=503)


@routes.get("/api/admin/promotions")
async def get_admin_promotions(request: web.Request):
    if not verify_admin_token(request):
        return web.json_response({"error": "Unauthorized"}, status=401)
    try:
        result = await db._query(
            f"SELECT {PROMO_FIELDS} FROM promotional_content ORDER BY kind, sort_order"
        )
        return web.json_response(result)
    except Exception:
        logger.exception("Admin promotions query failed")
        return web.json_response({"error": "Promolarni yuklab bo'lmadi"}, status=503)


@routes.post("/api/admin/promotions/upload")
async def upload_promotion_image(request: web.Request):
    if not verify_admin_token(request):
        return web.json_response({"error": "Unauthorized"}, status=401)
    if not request.content_type or not request.content_type.startswith("multipart/"):
        return web.json_response({"error": "Rasm multipart formatda yuborilishi kerak"}, status=415)

    try:
        reader = await request.multipart()
        image_field = None
        while True:
            part = await reader.next()
            if part is None:
                break
            if part.name == "image":
                image_field = part
                break
            await part.read()
        if image_field is None:
            return web.json_response({"error": "Rasm fayli topilmadi"}, status=400)
        buf = bytearray()
        while True:
            chunk = await image_field.read_chunk(size=64 * 1024)
            if not chunk:
                break
            if len(buf) + len(chunk) > MAX_PROMO_IMAGE_BYTES:
                return web.json_response({"error": "Rasm hajmi 10 MB dan oshmasligi kerak"}, status=413)
            buf.extend(chunk)
        raw_bytes = bytes(buf)
    except Exception:
        logger.exception("Promotion image multipart read failed")
        return web.json_response({"error": "Rasmni o'qib bo'lmadi"}, status=400)

    if not raw_bytes:
        return web.json_response({"error": "Bo'sh rasm fayli"}, status=400)

    try:
        webp_bytes = await asyncio.to_thread(_convert_promo_webp_sync, raw_bytes)
    except Image.DecompressionBombError:
        return web.json_response({"error": "Rasm o'lchami juda katta"}, status=413)
    except ValueError as ve:
        if "too large" in str(ve):
            return web.json_response({"error": "Rasm o'lchami juda katta"}, status=413)
        return web.json_response({"error": "JPG, PNG yoki WEBP rasm tanlang"}, status=415)
    except (UnidentifiedImageError, OSError):
        return web.json_response({"error": "Rasm fayli yaroqsiz"}, status=415)

    object_path = f"promotions/{uuid.uuid4().hex}.webp"
    try:
        if db.storage_client is None:
            raise RuntimeError("Supabase Storage credentials are not configured")
        await db._run_sync(
            lambda: db.storage_client.storage.from_(PROMO_IMAGE_BUCKET).upload(
                object_path,
                webp_bytes,
                file_options={"content-type": "image/webp", "upsert": "false"},
            )
        )
        image_url = db.storage_client.storage.from_(PROMO_IMAGE_BUCKET).get_public_url(object_path)
        return web.json_response({"image_url": image_url})
    except Exception:
        logger.exception("Promotion image upload failed")
        return web.json_response({"error": "Rasmni saqlab bo'lmadi"}, status=503)


def _validated_promotion(data: object) -> dict | None:
    if not isinstance(data, dict):
        return None
    kind = data.get("kind")
    image_url = data.get("image_url")
    if (
        kind not in {"story", "banner"}
        or not isinstance(image_url, str)
        or not image_url.strip()
        or len(image_url) > 2048
        or not isinstance(data.get("is_active", True), bool)
    ):
        return None
    clean_image_url = image_url.strip()
    if not (
        clean_image_url.startswith(("https://", "http://"))
        or (clean_image_url.startswith("/") and not clean_image_url.startswith("//"))
    ):
        return None
    try:
        sort_order_raw = data.get("sort_order", 0)
        if isinstance(sort_order_raw, bool):
            return None
        sort_order = int(sort_order_raw)
    except (TypeError, ValueError):
        return None
    row: dict = {
        "kind": kind,
        "image_url": clean_image_url,
        "sort_order": sort_order,
        "is_active": bool(data.get("is_active", True)),
    }
    if row["sort_order"] < 0:
        return None
    if data.get("link_url") is not None:
        link_url = str(data["link_url"]).strip()
        if len(link_url) > 2048 or (link_url and not link_url.startswith(("https://", "http://", "tg://"))):
            return None
        row["link_url"] = link_url or None
    for field in (
        "title_uz", "title_ru", "title_en",
        "subtitle_uz", "subtitle_ru", "subtitle_en",
    ):
        value = data.get(field)
        text = str(value).strip() if value is not None else ""
        if len(text) > (120 if field.startswith("title_") else 500):
            return None
        row[field] = text
    return row


@routes.post("/api/admin/promotions")
async def create_promotion(request: web.Request):
    if not verify_admin_token(request):
        return web.json_response({"error": "Unauthorized"}, status=401)
    try:
        payload = await request.json()
        row = _validated_promotion(payload)
    except Exception:
        return web.json_response({"error": "So'rov JSON formati noto'g'ri"}, status=400)
    if row is None:
        return web.json_response({"error": "Promo turi, rasm, tartib yoki havolani tekshiring"}, status=400)
    try:
        result = await db._insert_row("promotional_content", row)
        db.invalidate_promo_cache()
        return web.json_response(result or row, status=201)
    except Exception:
        logger.exception("Promotion create failed")
        return web.json_response({"error": "Promoni saqlab bo'lmadi"}, status=503)


@routes.put("/api/admin/promotions/{promo_id}")
async def update_promotion(request: web.Request):
    if not verify_admin_token(request):
        return web.json_response({"error": "Unauthorized"}, status=401)
    try:
        payload = await request.json()
        row = _validated_promotion(payload)
    except Exception:
        return web.json_response({"error": "So'rov JSON formati noto'g'ri"}, status=400)
    if row is None:
        return web.json_response({"error": "Promo turi, rasm, tartib yoki havolani tekshiring"}, status=400)
    promo_id = request.match_info["promo_id"]
    try:
        existing_rows = await db._query(
            f"SELECT {PROMO_FIELDS} FROM promotional_content WHERE id = %s LIMIT 1",
            (promo_id,),
        )
        old_image_url = existing_rows[0].get("image_url") if existing_rows else None
        rows = await db._update_rows(
            "promotional_content", row, {"id": promo_id}
        )
        if not rows:
            return web.json_response({"error": "Promo topilmadi"}, status=404)
        db.invalidate_promo_cache()
        if old_image_url and old_image_url != row["image_url"]:
            from bot.services.image_service import ImageService
            await ImageService.delete_storage_url(old_image_url)
        return web.json_response(rows[0])
    except Exception:
        logger.exception("Promotion update failed")
        return web.json_response({"error": "Promoni yangilab bo'lmadi"}, status=503)


@routes.delete("/api/admin/promotions/{promo_id}")
async def delete_promotion(request: web.Request):
    payload, err = require_admin_role(request, ("superadmin",))
    if err is not None:
        return err
    promo_id = request.match_info["promo_id"]
    try:
        rows = await db._query(
            "DELETE FROM promotional_content WHERE id = %s RETURNING id, image_url",
            (promo_id,),
        )
        if not rows:
            return web.json_response({"error": "Promo topilmadi"}, status=404)
        db.invalidate_promo_cache()
        old_url = rows[0].get("image_url")
        if old_url:
            from bot.services.image_service import ImageService
            await ImageService.delete_storage_url(old_url)
        await db.log_admin_audit(int((payload or {}).get("id") or 0), str((payload or {}).get("role") or ""), "delete_promotion", "promotion", promo_id)
        return web.json_response({"success": True})
    except Exception:
        logger.exception("Promotion delete failed")
        return web.json_response({"error": "Promoni o'chirib bo'lmadi"}, status=503)
