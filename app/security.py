import hmac
import os
import secrets
import time
from collections import defaultdict, deque

from fastapi import HTTPException, Request


def csrf_token(request: Request) -> str:
    if "csrf" not in request.session:
        request.session["csrf"] = secrets.token_urlsafe(24)
    return request.session["csrf"]


async def check_csrf(request: Request):
    form = await request.form()
    sent = str(form.get("csrf", ""))
    if not sent or not hmac.compare_digest(sent.encode(), request.session.get("csrf", "").encode()):
        raise HTTPException(403, "Your session expired. Go back, refresh the page and try again.")


_hits: dict[str, deque] = defaultdict(deque)


def rate_limit(key: str, limit: int, window: int = 600):
    q, t = _hits[key], time.time()
    while q and q[0] < t - window:
        q.popleft()
    if len(q) >= limit:
        raise HTTPException(429, "Too many attempts. Please wait a few minutes.")
    q.append(t)


def client_ip(request: Request) -> str:
    if os.environ.get("RENDER"):  # behind Cloudflare, the last forwarded hop is shared by everyone
        real = request.headers.get("cf-connecting-ip") or request.headers.get("true-client-ip")
        if real:
            return real
    forwarded = request.headers.get("x-forwarded-for", "")
    return forwarded.split(",")[-1].strip() or (request.client.host if request.client else "?")
