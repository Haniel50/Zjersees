"""Football headlines from publishers' own RSS feeds: title, source, time and a link back to them.
No article text or pictures are copied. Pages only ever read the cached list, so a slow feed never slows the store."""
import asyncio
import logging
import re
import xml.etree.ElementTree as ET
from datetime import timezone
from email.utils import parsedate_to_datetime

import httpx

from .config import settings
from .db import now

# fixed addresses: the admin picks from these and can't point the server anywhere else
SOURCES = {"bbc": ("BBC Sport", "https://feeds.bbci.co.uk/sport/football/rss.xml"),
           "sky": ("Sky Sports", "https://www.skysports.com/rss/11095"),
           "espn": ("ESPN", "https://www.espn.com/espn/rss/soccer/news")}
TOPICS = (("Transfers", r"transfers?|signs?|signing|loan|bid|deal|window|contract"),
          ("Champions League", r"champions league|europa|conference league|uefa"),
          ("Premier League", r"premier league|arsenal|chelsea|liverpool|man city|manchester|man utd|man united|tottenham|spurs|newcastle|villa"),
          ("Across Europe", r"la liga|serie a|bundesliga|ligue 1|real madrid|barcelona|bayern|dortmund|psg|juventus|milan|napoli|roma"))


def topic(title: str) -> str:
    return next((name for name, words in TOPICS if re.search(rf"\b({words})\b", title, re.I)), "More football")


def grouped(items: list) -> list:
    order = [name for name, _ in TOPICS] + ["More football"]
    return [(name, [x for x in items if x["topic"] == name]) for name in order if any(x["topic"] == name for x in items)]


EVERY = 10 * 60
MAX_BYTES = 2_000_000
_cache: dict[str, list] = {}
checked_at = None


def parse(source: str, body: bytes) -> list:
    if len(body) > MAX_BYTES or b"<!DOCTYPE" in body or b"<!ENTITY" in body:
        raise ValueError("unexpected feed")
    found = []
    for item in ET.fromstring(body).iter("item"):
        title = " ".join((item.findtext("title") or "").split())[:200]
        link = (item.findtext("link") or "").strip()
        if not title or not link.startswith("https://"):
            continue
        try:
            at = parsedate_to_datetime(item.findtext("pubDate") or "")
            at = at.astimezone(timezone.utc).replace(tzinfo=None) if at.tzinfo else at
        except (TypeError, ValueError):
            continue
        found.append({"title": title, "link": link, "source": SOURCES[source][0], "at": at, "topic": topic(title)})
    return sorted(found, key=lambda x: x["at"], reverse=True)[:15]


def chosen() -> list:
    return [k for k in settings.news_sources.split(",") if k in SOURCES]


def headlines(limit: int = 40) -> list:
    items = [item for k in chosen() for item in _cache.get(k, [])]
    return sorted(items, key=lambda x: x["at"], reverse=True)[:limit]


async def refresh(client):
    global checked_at

    async def one(key):
        try:
            reply = await client.get(SOURCES[key][1])
            reply.raise_for_status()
            _cache[key] = parse(key, reply.content)
        except Exception as problem:  # keep the last good list
            logging.warning("News feed %s failed: %s", key, problem)

    await asyncio.gather(*(one(k) for k in chosen()))
    checked_at = now()


async def keep_fresh():
    async with httpx.AsyncClient(timeout=15, follow_redirects=True,
                                 headers={"User-Agent": "ZeesStores/1.0 (news headlines)"}) as client:
        while True:
            await refresh(client)
            await asyncio.sleep(EVERY)
