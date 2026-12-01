import asyncio
import hashlib
import io
from dataclasses import dataclass
from enum import Enum
from typing import Tuple

from PIL import Image, ImageOps, UnidentifiedImageError

MAX_FILE_SIZE = 10 * 1024 * 1024  # 10 MiB
MAX_IMAGE_PIXELS = 12_000_000  # safety cap for product images
# Keep Pillow's global limit high enough for promo banners (40 MP) while enforcing 12 MP per-image here
Image.MAX_IMAGE_PIXELS = max(Image.MAX_IMAGE_PIXELS or 40_000_000, 40_000_000)

MAIN_MAX_SIZE = (800, 800)
THUMB_SIZE = (300, 300)
WEBP_QUALITY = 82

_RESAMPLE = getattr(Image, "Resampling", Image).LANCZOS

FALLBACK_MIME = {
    "JPEG": "image/jpeg",
    "JPG": "image/jpeg",
    "PNG": "image/png",
    "WEBP": "image/webp",
    "GIF": "image/gif",
}


class ImageValidationError(Exception):
    """Raised when an image fails validation checks."""


class ImageProcessingError(Exception):
    """Raised when processing (orientation, conversion, etc.) fails."""


class ImageMime(Enum):
    JPEG = "image/jpeg"
    PNG = "image/png"
    WEBP = "image/webp"


@dataclass(frozen=True)
class ImageValidationResult:
    mime: str
    width: int
    height: int
    size_bytes: int


@dataclass(frozen=True)
class ProcessedImage:
    main_bytes: bytes
    thumb_bytes: bytes
    mime: str
    dimensions: Tuple[int, int]
    raw_hash: str
    processed_hash: str
    main_size: int
    thumb_size: int


def _hash_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def validate_image(data: bytes) -> ImageValidationResult:
    """Validate raw image bytes against size, pixel limits, format, and integrity."""
    if not isinstance(data, (bytes, bytearray)) or len(data) == 0:
        raise ImageValidationError("Bo'sh rasm fayli")
    if len(data) > MAX_FILE_SIZE:
        raise ImageValidationError(f"File exceeds maximum allowed size of {MAX_FILE_SIZE // (1024 * 1024)} MiB")

    try:
        with Image.open(io.BytesIO(data)) as img:
            img.verify()
    except (UnidentifiedImageError, Image.DecompressionBombError, OSError, ValueError, TypeError) as exc:
        raise ImageValidationError("File is not a recognizable image or is corrupted") from exc

    try:
        with Image.open(io.BytesIO(data)) as img:
            if getattr(img, "is_animated", False) or getattr(img, "n_frames", 1) > 1:
                raise ImageValidationError("Animated images are not supported")

            fmt = img.format
            if not fmt:
                raise ImageValidationError("Unable to determine image format")

            detected_mime = None
            if hasattr(Image, "MIME") and isinstance(Image.MIME, dict):
                detected_mime = Image.MIME.get(fmt)
            if not detected_mime:
                detected_mime = FALLBACK_MIME.get(fmt.upper())
            if not detected_mime:
                raise ImageValidationError(f"Unsupported or fake image format: {fmt}")

            width, height = img.size
            if width <= 0 or height <= 0:
                raise ImageValidationError("Invalid image dimensions")
            if width * height > MAX_IMAGE_PIXELS:
                raise ImageValidationError("Image pixel dimensions exceed safety limit")

            try:
                img.load()
            except Exception as load_exc:
                raise ImageValidationError("Corrupted image structure or renamed non-image payload") from load_exc

            return ImageValidationResult(
                mime=detected_mime,
                width=width,
                height=height,
                size_bytes=len(data),
            )
    except ImageValidationError:
        raise
    except Exception as exc:
        raise ImageValidationError("Failed to validate image structure") from exc


def _process_image_sync(data: bytes) -> ProcessedImage:
    raw_hash = _hash_bytes(data)
    try:
        with io.BytesIO(data) as in_buf:
            with Image.open(in_buf) as img:
                transposed = ImageOps.exif_transpose(img)
                img_rgb = transposed.convert("RGB")
                try:
                    main_img = img_rgb.copy()
                    main_img.thumbnail(MAIN_MAX_SIZE, _RESAMPLE)
                    dimensions = main_img.size

                    w, h = img_rgb.size
                    if w > h:
                        new_h = THUMB_SIZE[1]
                        new_w = max(THUMB_SIZE[0], int(round(w * (THUMB_SIZE[1] / h))))
                        thumb_img = img_rgb.resize((new_w, new_h), _RESAMPLE)
                        left = (new_w - THUMB_SIZE[0]) // 2
                        thumb_img = thumb_img.crop((left, 0, left + THUMB_SIZE[0], THUMB_SIZE[1]))
                    else:
                        new_w = THUMB_SIZE[0]
                        new_h = max(THUMB_SIZE[1], int(round(h * (THUMB_SIZE[0] / w))))
                        thumb_img = img_rgb.resize((new_w, new_h), _RESAMPLE)
                        top = (new_h - THUMB_SIZE[1]) // 2
                        thumb_img = thumb_img.crop((0, top, THUMB_SIZE[0], top + THUMB_SIZE[1]))

                    def _save_webp(pil_img: Image.Image) -> bytes:
                        with io.BytesIO() as buf:
                            pil_img.save(buf, format="WEBP", quality=WEBP_QUALITY, method=6)
                            return buf.getvalue()

                    main_bytes = _save_webp(main_img)
                    thumb_bytes = _save_webp(thumb_img)
                finally:
                    img_rgb.close()

                processed_hash = _hash_bytes(main_bytes + thumb_bytes)
                return ProcessedImage(
                    main_bytes=main_bytes,
                    thumb_bytes=thumb_bytes,
                    mime=ImageMime.WEBP.value,
                    dimensions=dimensions,
                    raw_hash=raw_hash,
                    processed_hash=processed_hash,
                    main_size=len(main_bytes),
                    thumb_size=len(thumb_bytes),
                )
    except Exception as exc:
        raise ImageProcessingError("Failed to process image") from exc


async def process_image(data: bytes) -> ProcessedImage:
    return await asyncio.to_thread(_process_image_sync, data)


async def validate_and_process(data: bytes) -> ProcessedImage:
    validate_image(data)
    return await process_image(data)


__all__ = [
    "ImageValidationError",
    "ImageProcessingError",
    "ImageValidationResult",
    "ProcessedImage",
    "validate_image",
    "process_image",
    "validate_and_process",
]
