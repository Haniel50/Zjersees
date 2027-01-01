import asyncio
import hashlib
import hmac
import io
import json
import os
import re
import sqlite3
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing

os.environ.update(DATABASE_URL=os.environ.get("TEST_DATABASE_URL", ""), DATA_DIR=tempfile.mkdtemp(), ADMIN_PASSWORD="pw-for-tests", KORAPAY_SECRET_KEY="sk_test_x",
                  SEED_DEMO="1", DELIVERY_FEE="500", CUSTOM_FEE="2000", BANK_ACCOUNT_NUMBER="0000000000")

import httpx
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app import korapay, security
from app.config import settings
from app.db import POSTGRES, Order, Product, Session, backup, check_database, engine, select
from app.restore import restore
from app.main import app

charges = {}


def fake_call(method, path, **kw):
    if method == "POST":
        charges[kw["json"]["reference"]] = {"status": "processing", "amount": f"{kw['json']['amount']}.00", "currency": "NGN"}
        return {"checkout_url": "https://checkout.korapay.com/x/pay"}
    return charges[path.rsplit("/", 1)[1]]


korapay._call = fake_call


def token(c, path="/"):
    c.get(path)
    return re.search(r'name="csrf" value="([^"]+)"', c.get("/product/1").text).group(1)


def buy(c, method="online", **extra):
    csrf = token(c)
    c.post("/bag/add", data={"csrf": csrf, "product_id": 1, "size": "M", "custom_name": "ade", "custom_number": "9"})
    form = {"csrf": csrf, "name": "Test Buyer", "phone": "+234 801 234 5678", "email": "t@example.com",
            "delivery_method": "delivery", "location": "Hall A", "payment_method": method, "total": "1", **extra}
    return c.post("/checkout", data=form, follow_redirects=False), csrf


def last_order():
    with Session() as s:
        return s.scalars(select(Order).order_by(Order.id.desc())).first()


def sign(data):
    return hmac.new(b"sk_test_x", json.dumps(data, separators=(",", ":")).encode(), hashlib.sha256).hexdigest()


def test_pages_load():
    c = TestClient(app)
    for path in ["/", "/shop", "/shop/countries", "/shop/clubs", "/shop/clubs?g=La%20Liga&t=barcelona",
                 "/search?q=arsenal+home", "/product/1", "/bag", "/track-order", "/admin/login"]:
        assert c.get(path).status_code == 200, path
    assert c.get("/product/999").status_code == 404


def test_order_priced_by_server_and_paid_only_after_verification():
    c = TestClient(app)
    r, _ = buy(c)
    assert r.headers["location"].startswith("https://checkout.korapay.com")
    o = last_order()
    assert (o.total, o.phone, o.payment_status) == (80000 + 2000 + 500, "08012345678", "pending")
    ref = o.payments[0].reference
    data = {"reference": "KPY-1", "payment_reference": ref, "status": "success", "amount": o.total}
    body = json.dumps({"event": "charge.success", "data": data})
    assert c.post("/webhooks/korapay", content=body, headers={"x-korapay-signature": "bad"}).status_code == 401
    good = {"x-korapay-signature": sign(data)}
    assert c.post("/webhooks/korapay", content=body, headers=good).status_code == 200
    assert last_order().payment_status == "pending"  # Korapay's API still says processing
    charges[ref]["status"] = "success"
    c.post("/webhooks/korapay", content=body, headers=good)
    assert last_order().payment_status == "paid"


def test_underpayment_is_not_accepted():
    c = TestClient(app)
    buy(c)
    o = last_order()
    charges[o.payments[0].reference].update(status="success", amount="100.00")
    c.get(f"/order/{o.reference}?t={o.token}")
    o = last_order()
    assert o.payment_status == "pending" and "CHECK PAYMENT" in o.internal_notes


def test_privacy_and_csrf():
    c = TestClient(app)
    buy(c, "cash")
    o = last_order()
    other = TestClient(app)
    assert other.get(f"/order/{o.reference}?t=wrong").status_code == 404
    csrf = token(other)
    wrong = other.post("/track-order", data={"csrf": csrf, "reference": o.reference, "phone": "08000000000"})
    assert "Test Buyer" not in wrong.text and "No order matches" in wrong.text
    right = other.post("/track-order", data={"csrf": csrf, "reference": o.reference, "phone": "08012345678"})
    assert "In Production" in right.text
    assert other.post("/bag/add", data={"product_id": 1, "size": "M"}).status_code == 403
    assert other.get("/admin/orders", follow_redirects=False).headers["location"] == "/admin/login"


def test_admin_manages_products_and_orders():
    shopper = TestClient(app)
    buy(shopper, "transfer")
    o = last_order()
    c = TestClient(app)
    csrf = token(c)
    assert c.post("/admin/login", data={"csrf": csrf, "username": "admin", "password": "no"}).status_code == 401
    c.post("/admin/login", data={"csrf": csrf, "username": "admin", "password": "pw-for-tests"})
    csrf = re.search(r'name="csrf" value="([^"]+)"', c.get("/admin").text).group(1)
    png = io.BytesIO()
    Image.new("RGB", (400, 500), "#333").save(png, "PNG")
    data = {"csrf": csrf, "name": "New Kit", "team": "Test FC", "category": "club", "price": "45,000",
            "sizes": ["S", "M"], "available": "on", "active": "on"}
    r = c.post("/admin/products/new", data=data, files={"front": ("a.png", png.getvalue(), "image/png")})
    assert "New Kit" in r.text and "/uploads/" in r.text
    bad = c.post("/admin/products/new", data=data, files={"front": ("a.png", b"<script>", "image/png")})
    assert bad.status_code == 400
    for page in ["/admin", "/admin?view=unpaid", f"/admin/orders/{o.id}", "/admin/products", "/admin/products/new",
                 "/admin/products/1"]:
        assert c.get(page).status_code == 200, page
    c.post(f"/admin/orders/{o.id}", data={"csrf": csrf, "status": "on_the_way", "payment_status": "paid", "public_update": "Left today"})
    o = last_order()
    assert (o.status, o.payment_status, o.public_update) == ("on_the_way", "paid", "Left today")


def admin_client():
    security._hits.clear()  # each test starts with a fresh login allowance
    c = TestClient(app)
    csrf = token(c)
    c.post("/admin/login", data={"csrf": csrf, "username": "admin", "password": "pw-for-tests"})
    return c, re.search(r'name="csrf" value="([^"]+)"', c.get("/admin").text).group(1)


def test_group_buy_from_creation_to_close():
    a, csrf = admin_client()
    form = {"csrf": csrf, "name": "Batch One", "opens_at": "2020-01-01T00:00", "closes_at": "2099-01-01T00:00",
            "delivery_estimate": "soon", "products": ["1"], "price_1": "60000"}
    r = a.post("/admin/batches/new", data=form, follow_redirects=False)
    url = r.headers["location"]
    bid = int(url.rsplit("/", 1)[1])
    c = TestClient(app)
    assert c.get(f"/group-buys/{bid}").status_code == 404  # draft is private
    a.post(url + "/status", data={"csrf": csrf, "status": "open"})
    assert "Batch One" in c.get("/group-buys").text and "60,000" in c.get(f"/group-buys/{bid}").text
    t = token(c)
    add = {"csrf": t, "product_id": 1, "size": "M", "batch_id": bid}
    assert c.post("/bag/add", data=add).status_code == 200
    mixed = c.post("/bag/add", data={"csrf": t, "product_id": 2, "size": "M"}, headers={"x-fetch": "1"})
    assert mixed.status_code == 400
    order = {"csrf": t, "name": "Batch Buyer", "phone": "08011111111", "delivery_method": "collection",
             "location": "Gate", "payment_method": "cash"}
    c.post("/checkout", data=order)
    o = last_order()
    assert (o.total, o.items[0].batch_id) == (60000, bid)
    a.post(url + "/stage", data={"csrf": csrf, "status": "in_production"})
    assert last_order().status == "received"  # unpaid orders don't move
    a.post(f"/admin/orders/{o.id}", data={"csrf": csrf, "status": "received", "payment_status": "paid"})
    a.post(url + "/stage", data={"csrf": csrf, "status": "in_production"})
    assert last_order().status == "in_production"
    c.post("/bag/add", data=add)
    a.post(url + "/status", data={"csrf": csrf, "status": "closed"})
    r = c.post("/checkout", data=order, follow_redirects=False)
    assert r.headers["location"] == "/bag"  # closed while in the bag
    assert c.post("/bag/add", data=add, headers={"x-fetch": "1"}).status_code == 400


def test_review_needs_delivery_and_approval():
    c = TestClient(app)
    _, t = buy(c, "cash")
    o = last_order()
    review = {"csrf": t, "t": o.token, "display_name": "Ada", "rating": "5", "text": "Lovely shirt indeed"}
    assert c.post(f"/order/{o.reference}/review", data=review).status_code == 400
    a, csrf = admin_client()
    a.post(f"/admin/orders/{o.id}", data={"csrf": csrf, "status": "delivered", "payment_status": "paid"})
    c.post(f"/order/{o.reference}/review", data=review)
    assert "Lovely shirt indeed" not in c.get("/product/1").text
    a.post("/admin/reviews/1", data={"csrf": csrf, "status": "approved"})
    assert "Lovely shirt indeed" in c.get("/product/1").text


def test_settings_customers_and_new_pages():
    a, csrf = admin_client()
    a.post("/admin/settings", data={"csrf": csrf, "telegram": "@zeestores", "snapchat": "zees", "instagram": ""})
    home = a.get("/").text
    assert 'href="https://t.me/zeestores"' in home and 'href="https://www.snapchat.com/add/zees"' in home
    bad = a.post("/admin/settings", data={"csrf": csrf, "instagram": "javascript:alert(1)"})
    assert bad.status_code == 400
    a.post("/admin/settings", data={"csrf": csrf, "delivery_fee": "700", "custom_fee": "2000",
                                    "bank_account_number": "0000000000", "chest_M": "100 cm"})
    assert "100 cm" in a.get("/product/1").text
    for page in ["/admin", "/admin/batches", "/admin/batches/new", "/admin/batches/1", "/admin?q=buyer",
                 "/admin/reviews", "/admin/settings", "/collections", "/group-buys"]:
        assert a.get(page).status_code == 200, page
    assert "Buyer" in a.get("/admin?view=all").text


def test_homepage_photos_upload_and_remove():
    a, csrf = admin_client()
    png = io.BytesIO()
    Image.new("RGB", (800, 500), "#654").save(png, "PNG")
    a.post("/admin/settings", data={"csrf": csrf}, files={"photo_national": ("h.png", png.getvalue(), "image/png"),
                                                           "photo_club": ("c.png", png.getvalue(), "image/png")})
    mine = [settings.photo_national, settings.photo_club]
    assert all(mine) and all(name in a.get("/").text for name in mine)
    a.post("/admin/settings", data={"csrf": csrf, "remove_photo_national": "on", "remove_photo_club": "on"})
    assert not any(name in a.get("/").text for name in mine)


def test_logos_upload_by_file_name():
    a, csrf = admin_client()
    png = io.BytesIO()
    Image.new("RGBA", (200, 200), (200, 0, 0, 0)).save(png, "PNG")
    files = [("bulk", (n, png.getvalue(), "image/png")) for n in ("Arsenal.png", "premier league.PNG", "nobody.png")]
    page = a.post("/admin/logos", data={"csrf": csrf}, files=files).text
    assert "Updated 2 logos" in page and "nobody.png" in page
    shop = a.get("/shop").text
    assert settings.badges["arsenal"] in shop and settings.badges["league-premier-league"] in shop
    assert 'data-mode="countries"' in shop and "COUNTRY" not in shop
    a.post("/admin/logos", data={"csrf": csrf, "remove:arsenal": "on", "remove:league-premier-league": "on"})
    assert not settings.badges["arsenal"] and not settings.badges["league-premier-league"]


def test_bad_numbers_do_not_crash():
    c = TestClient(app, raise_server_exceptions=False)
    t = token(c)
    for r in [c.get("/product/99999999999999999999"), c.get("/group-buys/99999999999999999999"),
              c.get("/shop/clubs?g=%C2%B2&t=%C2%B2"), c.post("/bag/add", data={"csrf": t, "product_id": "²", "size": "M"}),
              c.post("/bag/update", data={"csrf": t, "index": "²", "qty": "1"})]:
        assert r.status_code < 500


def test_return_from_korapay_survives_an_added_query():
    c = TestClient(app)
    buy(c)
    o = last_order()
    r = c.get(f"/pay/return/{o.reference}/{o.token}?reference=abc")
    assert r.status_code == 200 and o.reference in r.text
    assert c.get(f"/pay/return/{o.reference}/wrong").status_code == 404
    assert c.head("/healthz").status_code == 200


def test_slow_korapay_does_not_freeze_other_visitors(monkeypatch):
    def slow(*a, **k):
        time.sleep(1.5)
        return {"checkout_url": "https://checkout.korapay.com/x"}
    monkeypatch.setattr(korapay, "_call", slow)

    async def run():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as h:
            t = re.search(r'name="csrf" value="([^"]+)"', (await h.get("/product/1")).text).group(1)
            await h.post("/bag/add", data={"csrf": t, "product_id": 1, "size": "M"})
            order = asyncio.create_task(h.post("/checkout", data={
                "csrf": t, "name": "Buyer", "phone": "08012345678", "email": "a@b.co",
                "delivery_method": "collection", "location": "Gate", "payment_method": "online"}))
            start = time.time()
            await asyncio.sleep(0.3)
            await h.get("/search")
            waited = time.time() - start
            await order
            return waited

    assert asyncio.run(run()) < 1.2


@pytest.mark.skipif(POSTGRES, reason="SQLite only")
def test_database_is_configured_to_survive_crashes():
    with engine.connect() as c:
        got = [c.exec_driver_sql(f"PRAGMA {p}").scalar() for p in ("journal_mode", "synchronous", "foreign_keys")]
    assert got == ["wal", 2, 1]


def test_same_checkout_sent_twice_makes_one_order():
    c = TestClient(app)
    csrf = token(c)
    c.post("/bag/add", data={"csrf": csrf, "product_id": 1, "size": "M"})
    form = {"csrf": csrf, "name": "Twice Buyer", "phone": "08033333333", "delivery_method": "collection",
            "location": "Gate", "payment_method": "cash", "checkout_key": "same-key-123"}
    cookies = dict(c.cookies)

    def send(_):  # both requests carry the same, still-full bag
        other = TestClient(app, cookies=cookies)
        return other.post("/checkout", data=form, follow_redirects=False).headers["location"]

    with ThreadPoolExecutor(8) as pool:
        places = set(pool.map(send, range(8)))
    with Session() as s:
        assert len(s.scalars(select(Order).where(Order.phone == "08033333333")).all()) == 1
    assert len(places) == 1


@pytest.mark.skipif(POSTGRES, reason="SQLite only")
def test_backup_download_and_restore():
    a, csrf = admin_client()
    assert TestClient(app).post("/admin/backup", follow_redirects=False).status_code in (303, 403)
    r = a.post("/admin/backup", data={"csrf": csrf})
    assert r.content.startswith(b"SQLite format 3")
    saved = backup("test")
    c = TestClient(app)
    buy(c, "cash", phone="08044444444")
    restore(saved)
    with Session() as s:
        assert not s.scalars(select(Order).where(Order.phone == "08044444444")).all()
    assert c.get("/").status_code == 200


def test_damaged_database_is_refused(tmp_path):
    bad = tmp_path / "bad.db"
    bad.write_bytes(b"SQLite format 3\x00" + b"\x07" * 5000)
    with pytest.raises(Exception):
        check_database(bad)


def test_admin_save_does_not_undo_a_payment_that_just_landed():
    c = TestClient(app)
    buy(c)
    o = last_order()
    a, csrf = admin_client()
    charges[o.payments[0].reference]["status"] = "success"
    a.post(f"/admin/orders/{o.id}/check", data={"csrf": csrf})
    assert last_order().payment_status == "paid"
    a.post(f"/admin/orders/{o.id}", data={"csrf": csrf, "status": "in_production", "was_status": "received",
                                          "payment_status": "pending", "was_payment": "pending"})
    o = last_order()
    assert (o.status, o.payment_status) == ("in_production", "paid")


def test_security_headers_limits_and_pages():
    c = TestClient(app)
    r = c.get("/policies")
    assert r.status_code == 200 and "script-src 'self'" in r.headers["content-security-policy"]
    assert c.post("/checkout", content=b"x" * (2 * 1024 * 1024)).status_code == 413
    assert "/admin" in c.get("/robots.txt").text


def test_admin_session_expires(monkeypatch):
    a, _ = admin_client()
    monkeypatch.setattr(settings, "admin_password", "a-different-password")
    assert a.get("/admin", follow_redirects=False).headers["location"] == "/admin/login"


def test_unexpected_error_shows_safe_page(monkeypatch):
    def boom(*a, **k):
        raise ValueError("secret detail")
    monkeypatch.setattr("app.shop.active_products", boom)
    r = TestClient(app, raise_server_exceptions=False).get("/search")
    assert r.status_code == 500 and "secret detail" not in r.text


def test_backup_holds_orders_and_photos():
    a, csrf = admin_client()
    png = io.BytesIO()
    Image.new("RGB", (40, 40), "#123").save(png, "PNG")
    a.post("/admin/settings", data={"csrf": csrf}, files={"photo_club": ("r.png", png.getvalue(), "image/png")})
    buy(TestClient(app), "cash", phone="08055555555")
    with closing(sqlite3.connect(backup("test"))) as db:
        assert db.execute("select count(*) from orders where phone='08055555555'").fetchone()[0] == 1
        assert db.execute("select count(*) from images").fetchone()[0] >= 1
    name = settings.photo_club
    assert a.get(f"/uploads/{name}").headers["content-type"] == "image/webp"
    assert a.get("/uploads/nope.webp").status_code == 404


def png(colour="#333"):
    out = io.BytesIO()
    Image.new("RGB", (40, 50), colour).save(out, "PNG")
    return ("p.png", out.getvalue(), "image/png")


def test_quick_add_needs_only_team_and_price_and_builds_the_shop():
    a, csrf = admin_client()
    home = {"csrf": csrf, "team": "England", "price": "45000", "season": "24/25", "kit": "Home",
            "available": "on", "active": "on", "customisable": "on", "another": "1"}
    r = a.post("/admin/products/new", data=home, files={"front": png()}, follow_redirects=False)
    assert r.headers["location"] == "/admin/products/new?team=England"
    c = TestClient(app)
    page = c.get("/shop/countries").text
    assert "England" in page and "UEFA" in page and "View jerseys" in page
    first = c.get("/shop/team/england", follow_redirects=False).headers["location"]
    text = c.get(first).text
    assert "England 24/25 Home Jersey" in text and "Away" not in text
    a.post("/admin/products/new", data={**home, "kit": "Away"})
    assert ">Away</a>" in c.get(first).text  # kit tabs
    # replacing only the back photo keeps the front
    pid = int(first.rsplit("/", 1)[1])
    with Session() as s:
        front = s.get(Product, pid).front
    a.post(f"/admin/products/{pid}", data=home, files={"back": png("#911")})
    with Session() as s:
        p = s.get(Product, pid)
    assert p.front == front and p.back and p.back != front and p.category == "national"


def test_one_tap_admin_actions():
    buy(TestClient(app), "cash", phone="08066666666")
    o = last_order()
    a, csrf = admin_client()
    url = f"/admin/orders/{o.id}/quick"
    a.post(url, data={"csrf": csrf, "do": "paid"})
    step = {"csrf": csrf, "do": "batch_closed", "was": "received"}
    a.post(url, data=step)
    a.post(url, data=step)  # double tap moves once
    o = last_order()
    assert (o.payment_status, o.status) == ("paid", "batch_closed")
    a.post("/admin/products/1/quick", data={"csrf": csrf, "price": "81,000"})
    a.post("/admin/products/1/quick", data={"csrf": csrf, "do": "stock"})
    with Session() as s:
        p = s.get(Product, 1)
        assert (p.price, p.available) == (81000, False)
    a.post("/admin/products/1/quick", data={"csrf": csrf, "price": "80000"})
    a.post("/admin/products/1/quick", data={"csrf": csrf, "do": "stock"})
    assert TestClient(app).post(url, data={"do": "paid"}, follow_redirects=False).status_code in (303, 403)


def test_returning_shopper_is_not_asked_twice():
    c = TestClient(app)
    buy(c, "cash", phone="08077777777")
    o = last_order()
    assert o.reference in c.get("/track-order").text
    assert o.items[0].product_id == 1
    csrf = token(c)
    c.post("/bag/add", data={"csrf": csrf, "product_id": 1, "size": "M"})
    assert 'value="08077777777"' in c.get("/bag").text
    assert c.get("/checkout", follow_redirects=False).headers["location"] == "/bag"


def test_lettering_is_saved_and_shown():
    c = TestClient(app)
    csrf = token(c)
    c.post("/bag/add", data={"csrf": csrf, "product_id": 1, "size": "M", "custom_name": "saka", "custom_number": "7",
                             "custom_font": "block"})
    assert "Block lettering" in c.get("/bag").text
    c.post("/checkout", data={"csrf": csrf, "name": "Font Fan", "phone": "08055550001", "location": "Hall",
                              "delivery_method": "collection", "payment_method": "cash"})
    assert last_order().items[0].custom_font == "block"


def test_only_paid_orders_are_shown_and_without_names():
    buy(TestClient(app), "cash", phone="08055550002")
    o = last_order()
    a, csrf = admin_client()
    a.post(f"/admin/orders/{o.id}/quick", data={"csrf": csrf, "do": "paid"})
    page = TestClient(app).get("/").text
    assert "Just ordered" in page and o.name not in page and o.reference not in page


def test_korapay_replaces_hand_checked_transfers(monkeypatch):
    monkeypatch.setattr(settings, "korapay_secret", "")
    monkeypatch.setattr(settings, "bank_account_number", "0123456789")
    assert "transfer" in settings.payment_methods
    monkeypatch.setattr(settings, "korapay_secret", "sk_test")
    assert list(settings.payment_methods) == ["online", "cash"]


def test_every_league_is_listed():
    page = TestClient(app).get("/shop/clubs").text
    for league in ["La Liga", "Premier League", "Serie A", "Bundesliga", "Ligue 1"]:
        assert f"<span>{league}</span></a>" in page


def test_referral_code_discounts_jerseys_once_per_customer():
    security._hits.clear()
    a, csrf = admin_client()
    a.post("/admin/referrals", data={"csrf": csrf, "owner": "Ada", "offer": "percent:10", "once": "once", "code": "ada-10"})
    assert "ADA10" in a.get("/admin/referrals").text
    with Session() as s:
        p = s.scalars(select(Product).where(Product.available.is_(True), Product.active.is_(True))).first()

    def order(code):
        c = TestClient(app)
        t = token(c)
        c.post("/bag/add", data={"csrf": t, "product_id": p.id, "size": p.size_list[0]})
        assert c.get("/referral?code=ada10").json()["discount"] in (p.price // 10, 0)
        return c.post("/checkout", data={"csrf": t, "name": "Ref Friend", "phone": "08055550000", "delivery_method": "collection",
                                         "location": "Gate", "payment_method": "cash", "referral_code": code},
                      follow_redirects=False)

    assert order("WRONG").status_code == 422
    assert order("Ada10").status_code == 303
    with Session() as s:
        o = s.scalars(select(Order).where(Order.phone == "08055550000")).one()
        assert (o.referral_code, o.discount, o.total) == ("ADA10", p.price // 10, p.price - p.price // 10)
    again = order("ada10")
    assert again.status_code == 422 and "already used" in again.text
    cid = re.search(r'action="/admin/referrals/(\d+)"', a.get("/admin/referrals").text).group(1)
    a.post(f"/admin/referrals/{cid}", data={"csrf": csrf})
    assert order("ada10").status_code == 422


def test_news_shows_headlines_and_links_only():
    from app import news
    feed = (b"<rss><channel><item><title>Arsenal win</title><link>https://example.com/a</link><description>BODY TEXT</description>"
            b"<pubDate>Thu, 31 Dec 2026 17:00:00 GMT</pubDate></item><item><title>Bad link</title><link>javascript:alert(1)</link>"
            b"<pubDate>Thu, 31 Dec 2026 17:00:00 GMT</pubDate></item></channel></rss>")
    settings.news_sources = "bbc,sky,espn"
    news._cache["bbc"] = news.parse("bbc", feed)
    with pytest.raises(ValueError):
        news.parse("bbc", b'<!DOCTYPE x [<!ENTITY a "b">]><rss/>')
    c = TestClient(app)
    page = c.get("/news").text
    assert "Arsenal win" in page and "BODY TEXT" not in page and "Bad link" not in page
    assert "Arsenal win" in c.get("/").text
    a, csrf = admin_client()
    a.post("/admin/settings", data={"csrf": csrf})
    assert "Arsenal win" not in c.get("/news").text
    a.post("/admin/settings", data={"csrf": csrf, "news_bbc": "on", "news_sky": "on", "news_espn": "on"})
    news._cache.clear()
