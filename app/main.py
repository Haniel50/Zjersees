import asyncio
import logging
import os
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.staticfiles import StaticFiles
import httpx
from sqlalchemy.exc import DataError, OperationalError
from starlette.exceptions import HTTPException
from starlette.middleware.sessions import SessionMiddleware
from starlette.responses import HTMLResponse, PlainTextResponse, RedirectResponse, Response

from . import admin, news, shop
from .config import settings
from .db import POSTGRES, Image, Session, backup, init_db
from .web import render

init_db()
if not settings.admin_password:
    logging.warning("ADMIN_PASSWORD is missing or shorter than 10 characters: admin login is disabled.")

BACKUP_EVERY = 6 * 60 * 60


async def keep_backing_up():
    while True:
        try:
            await asyncio.to_thread(backup)
        except Exception:  # a failed backup must never take the store down
            logging.exception("Automatic backup failed")
        await asyncio.sleep(BACKUP_EVERY)


async def stay_awake(url):
    """A free Render service sleeps after 15 quiet minutes and greets the next visitor with a loading screen.
    Visiting our own public address keeps it up. /healthz never touches the database."""
    async with httpx.AsyncClient(timeout=30) as client:
        while True:
            await asyncio.sleep(10 * 60)
            try:
                await client.get(url + "/healthz")
            except httpx.HTTPError:
                logging.warning("Keep-awake request failed")


@asynccontextmanager
async def lifespan(app):
    tasks = [asyncio.create_task(news.keep_fresh())]
    if not POSTGRES:  # on Postgres the host's disk is temporary, so copies kept there would be pointless
        tasks.append(asyncio.create_task(keep_backing_up()))
    if os.environ.get("RENDER_EXTERNAL_URL"):
        tasks.append(asyncio.create_task(stay_awake(os.environ["RENDER_EXTERNAL_URL"])))
    yield
    for task in tasks:
        task.cancel()


app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
app.add_middleware(GZipMiddleware, minimum_size=600)
app.add_middleware(SessionMiddleware, secret_key=settings.secret_key, same_site="lax",
                   https_only=settings.base_url.startswith("https"))
app.mount("/static", StaticFiles(directory=Path(__file__).parent / "static"), name="static")
app.include_router(shop.router)
app.include_router(admin.router)


CSP = ("default-src 'self'; script-src 'self'; img-src 'self' data: blob:; "
       "style-src 'self' 'unsafe-inline'; font-src 'self'; "
       "frame-ancestors 'none'; base-uri 'self'; object-src 'none'")


@app.middleware("http")
async def body_limit(request: Request, call_next):
    if request.method == "POST":
        path = request.url.path
        # admin upload routes check the login before reading the body
        uploads = path.startswith(("/admin/products", "/admin/batches", "/admin/settings", "/admin/logos"))
        limit = 45 if uploads else 9 if path.endswith("/review") else 1
        size = request.headers.get("content-length", "")
        if not size.isdecimal() or int(size) > limit * 1024 * 1024:
            return PlainTextResponse("That upload is too large. Use smaller photos.", 413)
    return await call_next(request)


@app.get("/uploads/{name}")
def photo(name: str):
    with Session() as s:
        found = s.get(Image, name)
    if not found:
        return PlainTextResponse("Not found", 404)
    return Response(found.data, media_type="image/webp",
                    headers={"Cache-Control": "public, max-age=31536000, immutable"})


@app.get("/robots.txt")
def robots():
    return PlainTextResponse("User-agent: *\nDisallow: /admin\nDisallow: /order\nDisallow: /checkout\n")


@app.exception_handler(Exception)
async def crashed(request: Request, exc: Exception):
    logging.error("Unhandled error on %s", request.url.path.split("/")[1], exc_info=exc)
    return HTMLResponse('<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width">'
                        '<title>Zee\'s Stores</title><body style="background:#000;color:#f5f5f2;font-family:sans-serif;padding:24px">'
                        '<h1>Something went wrong.</h1><p>Please try again. If you were paying, check your order before paying twice.</p>'
                        '<a style="color:#d6b94b" href="/">Back to the shop</a>', 500)


@app.middleware("http")
async def headers(request: Request, call_next):
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "same-origin"
    response.headers["Content-Security-Policy"] = CSP
    if settings.base_url.startswith("https"):
        response.headers["Strict-Transport-Security"] = "max-age=31536000"
    if request.url.path.startswith("/static"):
        fixed = request.url.query or request.url.path.startswith("/static/fonts")
        response.headers["Cache-Control"] = "public, max-age=31536000, immutable" if fixed else "public, max-age=3600"
    if request.url.path.startswith(("/admin", "/order", "/track-order", "/checkout")):
        response.headers["Cache-Control"] = "no-store"
    return response


@app.exception_handler(OperationalError)
async def database_busy(request: Request, exc: OperationalError):
    logging.error("Database error: %s", exc.orig)
    return PlainTextResponse("We couldn't save that just now. Please try again in a minute.", 503,
                             headers={"Retry-After": "60"})


@app.exception_handler(DataError)
@app.exception_handler(OverflowError)
async def too_big(request: Request, exc: Exception):
    return render(request, "error.html", 400, message="Something you entered is too large or not allowed.")


@app.api_route("/healthz", methods=["GET", "HEAD"])
def healthz():
    return PlainTextResponse("ok")


@app.exception_handler(HTTPException)
async def http_error(request: Request, exc: HTTPException):
    if exc.status_code == 303:
        return RedirectResponse(exc.headers["Location"], 303)
    if request.url.path.startswith("/webhooks") or request.headers.get("x-fetch"):
        return PlainTextResponse(str(exc.detail), exc.status_code)
    return render(request, "error.html", exc.status_code, message=exc.detail)
