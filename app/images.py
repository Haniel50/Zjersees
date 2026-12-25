import io
import secrets

from fastapi import HTTPException, UploadFile
from fastapi.concurrency import run_in_threadpool
from PIL import Image, ImageOps, UnidentifiedImageError

from .db import Image as StoredImage
from .db import Write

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
    out = io.BytesIO()
    im.save(out, "WEBP", quality=82)
    with Write.begin() as s:
        s.add(StoredImage(name=name, data=out.getvalue()))
    return name
