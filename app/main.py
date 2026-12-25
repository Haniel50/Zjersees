import asyncio
import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.staticfiles import StaticFiles
from sqlalchemy import text
from sqlalchemy.exc import OperationalError
from starlette.exceptions import HTTPException
from starlette.middleware.sessions import SessionMiddleware
from starlette.responses import HTMLResponse, PlainTextResponse, RedirectResponse

from . import admin, shop
from .config import settings
from .db import Session, backup, init_db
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


@asynccontextmanager
async def lifespan(app):
    task = asyncio.create_task(keep_backing_up())
    yield
    task.cancel()


app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
app.add_middleware(SessionMiddleware, secret_key=settings.secret_key, same_site="lax",
                   https_only=settings.base_url.startswith("https"))
app.mount("/static", StaticFiles(directory=Path(__file__).parent / "static"), name="static")
app.mount("/uploads", StaticFiles(directory=settings.data_dir / "uploads"), name="uploads")
app.include_router(shop.router)
app.include_router(admin.router)


CSP = ("default-src 'self'; script-src 'self'; img-src 'self' data:; "
       "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; font-src https://fonts.gstatic.com; "
       "frame-ancestors 'none'; base-uri 'self'; object-src 'none'")


@app.middleware("http")
async def body_limit(request: Request, call_next):
    if request.method == "POST":
        path = request.url.path
        # admin upload routes check the login before reading the body
        uploads = path.startswith(("/admin/products", "/admin/batches", "/admin/settings"))
        limit = 45 if uploads else 9 if path.endswith("/review") else 1
        size = request.headers.get("content-length", "")
        if not size.isdecimal() or int(size) > limit * 1024 * 1024:
            return PlainTextResponse("That upload is too large. Use smaller photos.", 413)
    return await call_next(request)


@app.get("/robots.txt")
def robots():
    return PlainTextResponse("User-agent: *\nDisallow: /admin\nDisallow: /order\nDisallow: /checkout\n")


@app.exception_handler(Exception)
async def crashed(request: Request, exc: Exception):
    logging.error("Unhandled error on %s", request.url.path.split("/")[1], exc_info=exc)
    return HTMLResponse('<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width">'
                        '<title>Zjerzees</title><body style="background:#101010;color:#f5f5f2;font-family:sans-serif;padding:24px">'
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
    if request.url.path.startswith(("/admin", "/order", "/track-order", "/checkout")):
        response.headers["Cache-Control"] = "no-store"
    return response


@app.exception_handler(OperationalError)
async def database_busy(request: Request, exc: OperationalError):
    logging.error("Database error: %s", exc.orig)
    return PlainTextResponse("We couldn't save that just now. Please try again in a minute.", 503,
                             headers={"Retry-After": "60"})


@app.exception_handler(OverflowError)
async def too_big(request: Request, exc: OverflowError):
    return render(request, "error.html", 400, message="That number is too large.")


@app.api_route("/healthz", methods=["GET", "HEAD"])
def healthz():
    with Session() as s:
        s.execute(text("SELECT 1"))
    return PlainTextResponse("ok")


@app.exception_handler(HTTPException)
async def http_error(request: Request, exc: HTTPException):
    if exc.status_code == 303:
        return RedirectResponse(exc.headers["Location"], 303)
    if request.url.path.startswith("/webhooks") or request.headers.get("x-fetch"):
        return PlainTextResponse(str(exc.detail), exc.status_code)
    return render(request, "error.html", exc.status_code, message=exc.detail)
