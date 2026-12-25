import io
import os
import secrets

from fastapi import HTTPException, UploadFile
from fastapi.concurrency import run_in_threadpool
from PIL import Image, ImageOps, UnidentifiedImageError

from .config import settings

MAX_UPLOAD = 8 * 1024 * 1024
Image.MAX_IMAGE_PIXELS = 30_000_000


async def save_image(upload: UploadFile) -> str:
    raw = await upload.read(MAX_UPLOAD + 1)
    if len(raw) > MAX_UPLOAD:
        raise HTTPException(400, "Each photo must be under 8 MB.")
    return await run_in_threadpool(_store, raw)


def _store(raw: bytes) -> str:
    try:
        opened = Image.open(io.BytesIO(raw))
        if opened.width * opened.height > Image.MAX_IMAGE_PIXELS:
            raise HTTPException(400, "That photo is too large. Use one under 30 megapixels.")
        im = ImageOps.exif_transpose(opened).convert("RGBA")
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError):
        raise HTTPException(400, "Upload a JPG, PNG or WebP photo.")
    im.thumbnail((1200, 1500))
    im.info.clear()  # drop location and camera data
    name = secrets.token_hex(12) + ".webp"
    final = settings.data_dir / "uploads" / name
    partial = final.with_suffix(".partial")
    try:
        with open(partial, "wb") as out:
            im.save(out, "WEBP", quality=82)
            out.flush()
            os.fsync(out.fileno())
        os.replace(partial, final)
    finally:
        partial.unlink(missing_ok=True)
    return name
