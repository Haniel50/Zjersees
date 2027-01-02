import hmac
import json
import re
import secrets
import time
from datetime import datetime, timedelta
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse, RedirectResponse
from sqlalchemy import func

from . import catalogue, korapay, news, referrals
from .config import settings
from .db import (CATEGORIES, SIZES, STAGES, Batch, BatchItem, Order, OrderItem, Product, ReferralCode, Review, Session, Write, Setting,
                 backup, now, select)
from .images import save_image
from .security import check_csrf, client_ip, rate_limit
from .web import render

router = APIRouter(prefix="/admin")


ADMIN_HOURS = 12


def password_mark() -> str:
    return hmac.new(settings.secret_key.encode(), settings.admin_password.encode(), "sha256").hexdigest()[:16]


def admin(request: Request):
    mark, since = request.session.get("admin"), request.session.get("since", 0)
    if not settings.admin_password or mark != password_mark() or time.time() - since > ADMIN_HOURS * 3600:
        raise HTTPException(303, headers={"Location": "/admin/login"})


guard = [Depends(admin)]
guard_post = [Depends(admin), Depends(check_csrf)]


def redirect(url):
    return RedirectResponse(url, status_code=303)


@router.get("/login")
def login_page(request: Request):
    return render(request, "admin/login.html", error="")


@router.post("/login", dependencies=[Depends(check_csrf)])
async def login(request: Request):
    rate_limit(f"login:{client_ip(request)}", 8)
    form = await request.form()
    user, password = str(form.get("username", "")), str(form.get("password", ""))
    ok = (bool(settings.admin_password)
          & hmac.compare_digest(user.encode(), settings.admin_username.encode())
          & hmac.compare_digest(password.encode(), settings.admin_password.encode()))
    if not ok:
        return render(request, "admin/login.html", 401, error="Wrong username or password.")
    request.session.clear()
    request.session.update(admin=password_mark(), since=time.time())
    return redirect("/admin")


@router.post("/logout", dependencies=guard_post)
def logout(request: Request):
    request.session.clear()
    return redirect("/admin/login")


def product_or_404(s, pid):
    p = s.get(Product, pid)
    if not p:
        raise HTTPException(404, "Product not found.")
    return p


@router.get("/products", dependencies=guard)
def products(request: Request):
    with Session() as s:
        items = s.scalars(select(Product).order_by(Product.id.desc())).all()
    return render(request, "admin/products.html", products=items)


def product_form(request, p, team=""):
    with Session() as s:
        newest = s.scalars(select(Product).order_by(Product.id.desc())).first()
        used = s.scalars(select(Product.team).distinct()).all()
    own = sorted(set(used) - set(catalogue.COUNTRIES) - set(catalogue.CLUBS))
    return render(request, "admin/product_form.html", p=p, SIZES=SIZES, KITS=catalogue.KITS,
                  LEAGUES=catalogue.LEAGUES, countries=list(catalogue.COUNTRIES), clubs=list(catalogue.CLUBS),
                  own=own, last=newest, team=team)


@router.get("/products/new", dependencies=guard)
def new_product(request: Request, team: str = ""):
    return product_form(request, None, team[:80])


@router.get("/products/{pid}", dependencies=guard)
def edit_product(request: Request, pid: int):
    with Session() as s:
        p = product_or_404(s, pid)
    return product_form(request, p)


async def optional_image(form, key):
    upload = form.get(key)
    return await save_image(upload) if getattr(upload, "filename", "") else ""


def set_setting(s, key, value):
    row = s.get(Setting, key)
    if row:
        row.value = value
    else:
        s.add(Setting(key=key, value=value))


async def save_product(request: Request, pid: int | None):
    """Only team and price are required; everything else has a sensible answer."""
    form = await request.form()
    text = lambda k, n=80: str(form.get(k, "")).strip()[:n]
    price = text("price").replace(",", "")
    team = catalogue.canonical(text("new_team") or ("" if text("team") == "__new" else text("team")))
    sizes = [s for s in SIZES if s in form.getlist("sizes")] or SIZES
    if not (team and price.isdecimal() and int(price) > 0):
        raise HTTPException(400, "Choose a team and enter a price above zero.")
    kit = text("kit") if text("kit") in catalogue.KITS else "Home"
    category = ("national" if team in catalogue.COUNTRIES else "club" if team in catalogue.CLUBS
                else text("category") if text("category") in CATEGORIES else "club")
    league = text("league", 40) or (catalogue.CLUBS[team][0] if team in catalogue.CLUBS else "")
    season = text("season", 20)
    front, back, badge = [await optional_image(form, k) for k in ("front", "back", "team_badge")]
    with Write.begin() as s:
        p = product_or_404(s, pid) if pid else Product()
        old_front, old_back = (p.front, p.back) if pid else ("", "")
        p.name = text("name") or " ".join(x for x in (team, season, kit, "Jersey") if x)
        p.team, p.season, p.kit, p.category, p.league = team, season, kit, category, league
        p.badge, p.description = text("badge", 12), text("description", 1500)
        p.players = text("players", 1000)
        p.price, p.sizes = int(price), ",".join(sizes)
        for flag in ("available", "active", "customisable"):
            setattr(p, flag, flag in form)
        images = [front or old_front, back or old_back]
        p.images = ",".join(images).rstrip(",")
        s.add(p)
        if badge:
            set_setting(s, f"badge:{catalogue.slug(team)}", badge)
            settings.badges[catalogue.slug(team)] = badge
    request.session["flash"] = f"Saved {p.name}."
    if "another" in form:
        return redirect(f"/admin/products/new?team={quote(team)}")
    return redirect("/admin/products")


@router.post("/products/new", dependencies=guard_post)
async def create_product(request: Request):
    return await save_product(request, None)


@router.post("/products/{pid}", dependencies=guard_post)
async def update_product(request: Request, pid: int):
    return await save_product(request, pid)


@router.post("/products/{pid}/quick", dependencies=guard_post)
async def quick_product(request: Request, pid: int):
    """One-tap changes from the list: price, stock, visibility."""
    form = await request.form()
    price = str(form.get("price", "")).replace(",", "").strip()
    with Write.begin() as s:
        p = product_or_404(s, pid)
        if form.get("do") == "stock":
            p.available = not p.available
        elif form.get("do") == "show":
            p.active = not p.active
        elif price.isdecimal() and int(price) > 0:
            p.price = int(price)
        else:
            raise HTTPException(400, "Enter a price above zero.")
    request.session["flash"] = f"Updated {p.name}."
    return redirect("/admin/products")


@router.post("/products/{pid}/delete", dependencies=guard_post)
def delete_product(request: Request, pid: int):
    with Write.begin() as s:
        for item in s.scalars(select(BatchItem).where(BatchItem.product_id == pid)):
            s.delete(item)
        s.flush()
        s.delete(product_or_404(s, pid))
    request.session["flash"] = "Product deleted."
    return redirect("/admin/products")


VIEWS = {"todo": "To do", "unpaid": "Waiting for payment", "done": "Delivered", "all": "All"}


@router.get("", dependencies=guard)
def orders(request: Request, q: str = "", view: str = "todo"):
    view = "all" if q.strip() else view if view in VIEWS else "todo"
    live = Order.cancelled.is_(False)
    wanted = {"todo": [live, Order.status != "delivered"],
              "unpaid": [live, Order.payment_status != "paid"],
              "done": [live, Order.status == "delivered"], "all": []}
    query = select(Order).where(*wanted[view]).order_by(Order.id.desc())
    if q.strip():
        like = f"%{q.strip()}%"
        query = query.where(Order.reference.ilike(like) | Order.name.ilike(like) | Order.phone.ilike(like))
    with Session() as s:
        items = s.scalars(query.limit(200)).all()
        counts = {k: s.scalar(select(func.count(Order.id)).where(*v)) for k, v in wanted.items()}
        revenue = s.scalar(select(func.coalesce(func.sum(Order.total), 0)).where(live, Order.payment_status == "paid"))
    stages = list(STAGES)
    following = dict(zip(stages, stages[1:]))
    return render(request, "admin/orders.html", orders=items, q=q, view=view, VIEWS=VIEWS, counts=counts,
                  revenue=revenue, following=following)


@router.get("/orders", dependencies=guard)
def old_orders():
    return redirect("/admin")


@router.post("/orders/{oid}/quick", dependencies=guard_post)
async def quick_order(request: Request, oid: int):
    """Mark paid, or move one stage on, straight from the list."""
    form = await request.form()
    with Write.begin() as s:
        o = order_or_404(s, oid)
        if form.get("do") == "paid":
            o.payment_status = "paid"
        elif form.get("do") in STAGES and form.get("was") == o.status:  # a double tap moves once
            o.status = str(form["do"])
    request.session["flash"] = f"{o.reference} updated."
    view = str(form.get("view", ""))
    return redirect(f"/admin?view={view}" if view in VIEWS else "/admin")


def order_or_404(s, oid):
    o = s.get(Order, oid)
    if not o:
        raise HTTPException(404, "Order not found.")
    return o


@router.get("/orders/{oid}", dependencies=guard)
def order_detail(request: Request, oid: int):
    with Session() as s:
        o = order_or_404(s, oid)
    return render(request, "admin/order.html", o=o)


@router.post("/orders/{oid}", dependencies=guard_post)
async def update_order(request: Request, oid: int):
    form = await request.form()
    with Write.begin() as s:
        o = order_or_404(s, oid)
        # only apply what the admin actually changed from what the page showed
        if form.get("status") in STAGES and form.get("status") != form.get("was_status"):
            o.status = str(form["status"])
        if form.get("payment_status") in ("pending", "paid") and form.get("payment_status") != form.get("was_payment"):
            o.payment_status = str(form["payment_status"])
        o.cancelled = "cancelled" in form
        o.public_update = str(form.get("public_update", "")).strip()[:300]
        o.internal_notes = str(form.get("internal_notes", "")).strip()[:2000]
    request.session["flash"] = "Order updated."
    return redirect(f"/admin/orders/{oid}")


@router.post("/orders/{oid}/check", dependencies=guard_post)
def check_payment(request: Request, oid: int):
    with Session() as s:
        refs = [p.reference for p in order_or_404(s, oid).payments]
    failed = False
    for ref in refs:
        try:
            korapay.confirm(ref)
        except korapay.KorapayError:
            failed = True
    with Session() as s:
        paid = order_or_404(s, oid).payment_status == "paid"
    request.session["flash"] = ("Korapay confirms this order is paid." if paid else
                                "Some attempts couldn't be checked. Try again." if failed else
                                "Korapay doesn't show a completed payment.")
    return redirect(f"/admin/orders/{oid}")


# ---------- group buys ----------
def batch_or_404(s, bid):
    b = s.get(Batch, bid)
    if not b:
        raise HTTPException(404, "Batch not found.")
    return b


def batch_orders(s, bid):
    ids = select(OrderItem.order_id).where(OrderItem.batch_id == bid)
    return s.scalars(select(Order).where(Order.id.in_(ids)).order_by(Order.id.desc())).all()


@router.get("/batches", dependencies=guard)
def batches(request: Request):
    with Session() as s:
        items = s.scalars(select(Batch).order_by(Batch.id.desc())).all()
    return render(request, "admin/batches.html", batches=items)


def batch_form(request, b):
    with Session() as s:
        items = s.scalars(select(Product).order_by(Product.team)).all()
        orders = batch_orders(s, b.id) if b else []
    prices = {i.product_id: i.price for i in b.items} if b else {}
    return render(request, "admin/batch_form.html", b=b, products=items, prices=prices, orders=orders)


@router.get("/batches/new", dependencies=guard)
def new_batch(request: Request):
    return batch_form(request, None)


@router.get("/batches/{bid}", dependencies=guard)
def edit_batch(request: Request, bid: int):
    with Session() as s:
        b = batch_or_404(s, bid)
    return batch_form(request, b)


async def save_batch(request: Request, bid: int | None):
    form = await request.form()
    name = str(form.get("name", "")).strip()[:80]
    try:  # the form is in Nigerian time; the database is in UTC
        opens, closes = (datetime.fromisoformat(str(form.get(k, ""))) - timedelta(hours=1)
                         for k in ("opens_at", "closes_at"))
    except ValueError:
        raise HTTPException(400, "Enter the opening and closing date and time.")
    if not name or closes <= opens:
        raise HTTPException(400, "Give the batch a name and a closing time after the opening time.")
    image = await optional_image(form, "photo")
    with Write.begin() as s:
        b = batch_or_404(s, bid) if bid else Batch()
        b.name, b.opens_at, b.closes_at = name, opens, closes
        b.delivery_estimate = str(form.get("delivery_estimate", "")).strip()[:60]
        b.image = image or b.image or ""
        chosen = []
        for p in s.scalars(select(Product)):
            if str(p.id) in form.getlist("products"):
                price = str(form.get(f"price_{p.id}", "")).replace(",", "").strip() or str(p.price)
                if not price.isdecimal() or int(price) <= 0:
                    raise HTTPException(400, f"Check the batch price for {p.name}.")
                chosen.append(BatchItem(product_id=p.id, price=int(price)))
        b.items = chosen
        s.add(b)
        s.flush()
        saved = b.id
    request.session["flash"] = "Batch saved."
    return redirect(f"/admin/batches/{saved}")


@router.post("/batches/new", dependencies=guard_post)
async def create_batch(request: Request):
    return await save_batch(request, None)


@router.post("/batches/{bid}", dependencies=guard_post)
async def update_batch(request: Request, bid: int):
    return await save_batch(request, bid)


@router.post("/batches/{bid}/status", dependencies=guard_post)
async def batch_status(request: Request, bid: int):
    status = str((await request.form()).get("status", ""))
    with Write.begin() as s:
        b = batch_or_404(s, bid)
        if status == "open" and (b.closes_at <= now() or not b.items):
            raise HTTPException(400, "Add jerseys and a future closing time before opening.")
        if status in ("open", "closed"):
            b.status = status
    return redirect(f"/admin/batches/{bid}")


@router.post("/batches/{bid}/stage", dependencies=guard_post)
async def batch_stage(request: Request, bid: int):
    """Move every paid order in a batch to the same tracking stage."""
    form = await request.form()
    stage = str(form.get("status", ""))
    if stage not in STAGES:
        raise HTTPException(400, "Choose a stage.")
    with Write.begin() as s:
        batch_or_404(s, bid)
        moved = [o for o in batch_orders(s, bid) if o.payment_status == "paid" and not o.cancelled]
        for o in moved:
            o.status = stage
    request.session["flash"] = f"{len(moved)} paid order(s) moved to {STAGES[stage]}."
    return redirect(f"/admin/batches/{bid}")


# ---------- reviews ----------
@router.get("/reviews", dependencies=guard)
def reviews(request: Request):
    with Session() as s:
        items = s.scalars(select(Review).order_by(Review.id.desc())).all()
    return render(request, "admin/reviews.html", reviews=items)


@router.post("/reviews/{rid}", dependencies=guard_post)
async def moderate(request: Request, rid: int):
    status = str((await request.form()).get("status", ""))
    with Write.begin() as s:
        r = s.get(Review, rid)
        if r and status in ("approved", "rejected"):
            r.status = status
    return redirect("/admin/reviews")


# ---------- backup ----------
@router.post("/backup", dependencies=guard_post)
def download_backup(request: Request):
    path = backup("download")
    return FileResponse(path, filename=path.name, media_type="application/octet-stream",
                        headers={"Cache-Control": "no-store"})


# ---------- referral codes ----------
PERCENTS, AMOUNTS = (5, 10, 15, 20, 25, 30), (500, 1000, 1500, 2000, 2500, 3000, 5000)
OFFERS = {**{f"percent:{n}": f"{n}% off jerseys" for n in PERCENTS},
          **{f"amount:{n}": f"₦{n:,} off" for n in AMOUNTS}}


@router.get("/referrals", dependencies=guard)
def referral_page(request: Request):
    live = [Order.referral_code != "", Order.cancelled.is_(False)]
    with Session() as s:
        codes = s.scalars(select(ReferralCode).order_by(ReferralCode.id.desc())).all()
        paid = {code: (count, total, off) for code, count, total, off in s.execute(
            select(Order.referral_code, func.count(Order.id), func.sum(Order.total), func.sum(Order.discount))
            .where(*live, Order.payment_status == "paid").group_by(Order.referral_code))}
        used = dict(s.execute(select(Order.referral_code, func.count(Order.id)).where(*live)
                              .group_by(Order.referral_code)).all())
    base = str(request.base_url).rstrip("/").replace("http://", "https://")
    return render(request, "admin/referrals.html", codes=codes, paid=paid, used=used, OFFERS=OFFERS, base=base)


@router.post("/referrals", dependencies=guard_post)
async def create_referral(request: Request):
    form = await request.form()
    offer = str(form.get("offer", ""))
    if offer not in OFFERS:
        raise HTTPException(400, "Choose the discount.")
    kind, value = offer.split(":")
    owner = str(form.get("owner", "")).strip()[:60]
    with Write.begin() as s:
        code = referrals.clean(str(form.get("code", "")))
        if not code:  # build one from the person's name
            stem = referrals.clean(owner.split()[0] if owner else "ZEE")[:8] or "ZEE"
            code = stem + "".join(secrets.choice("23456789") for _ in range(3))
        if s.scalar(select(ReferralCode.id).where(ReferralCode.code == code)):
            raise HTTPException(400, "That code already exists. Choose another.")
        s.add(ReferralCode(code=code, owner=owner, kind=kind, value=int(value), once=form.get("once") != "many"))
    request.session["flash"] = f"Code {code} is ready to share."
    return redirect("/admin/referrals")


@router.post("/referrals/{cid}", dependencies=guard_post)
def toggle_referral(request: Request, cid: int):
    with Write.begin() as s:
        row = s.get(ReferralCode, cid)
        if not row:
            raise HTTPException(404, "Code not found.")
        row.active = not row.active
        request.session["flash"] = f"{row.code} is {'on' if row.active else 'off'}."
    return redirect("/admin/referrals")


# ---------- logos ----------
def logo_slots(s):
    """Every league and club that can carry a logo, as (heading, [(key, name)])."""
    leagues = [(catalogue.league_key(n), n) for n in catalogue.LEAGUES if n != "Other"]
    clubs = {catalogue.slug(n): n for n in catalogue.CLUBS}
    for p in s.scalars(select(Product).where(Product.category == "club")):
        clubs.setdefault(catalogue.slug(p.team), p.team)
    return [("Leagues", leagues), ("Clubs", list(clubs.items()))]


@router.get("/logos", dependencies=guard)
def logos_page(request: Request):
    with Session() as s:
        slots = logo_slots(s)
    return render(request, "admin/logos.html", slots=slots)


@router.post("/logos", dependencies=guard_post)
async def save_logos(request: Request):
    form = await request.form()
    with Session() as s:
        keys = {key: name for _, rows in logo_slots(s) for key, name in rows}
    by_file = {catalogue.slug(name): key for key, name in keys.items()}
    new, unknown = {}, []
    for upload in form.getlist("bulk"):
        filename = getattr(upload, "filename", "")
        if filename:
            key = by_file.get(catalogue.slug(filename.rsplit(".", 1)[0]))
            if key:
                new[key] = await save_image(upload)
            else:
                unknown.append(filename)
    for key in keys:
        upload = form.get(f"logo:{key}")
        if getattr(upload, "filename", ""):
            new[key] = await save_image(upload)
        elif f"remove:{key}" in form:
            new[key] = ""
    with Write.begin() as s:
        for key, value in new.items():
            set_setting(s, f"badge:{key}", value)
    settings.badges.update(new)
    note = f"Updated {len(new)} logo{'s' if len(new) != 1 else ''}."
    if unknown:
        note += " Not matched to a league or club: " + ", ".join(unknown[:10])
    request.session["flash"] = note
    return redirect("/admin/logos")


# ---------- settings ----------
@router.get("/settings", dependencies=guard)
def settings_page(request: Request):
    return render(request, "admin/settings.html", SIZES=SIZES)


@router.post("/settings", dependencies=guard_post)
async def save_settings(request: Request):
    form = await request.form()
    values = {}
    for key in settings.MONEY:
        value = str(form.get(key, "")).replace(",", "").strip() or "0"
        if not re.fullmatch(r"\d{1,7}", value):
            raise HTTPException(400, "Fees must be whole naira amounts.")
        values[key] = value
    for key in settings.TEXT + settings.LINKS:
        values[key] = str(form.get(key, "")).strip()[:120]
        if key in settings.LINKS and values[key] and not values[key].startswith("https://"):
            if not re.fullmatch(r"@?[A-Za-z0-9_.-]{1,40}", values[key]):
                raise HTTPException(400, "Enter a username, or a link that starts with https://")
            values[key] = settings.PROFILE[key] + values[key].lstrip("@")
    chart = {size: {m: str(form.get(f"{m}_{size}", "")).strip()[:12] for m in ("chest", "waist", "length")} for size in SIZES}
    values["size_chart"] = json.dumps(chart)
    values["policy"] = str(form.get("policy", "")).strip()[:4000]
    values["places"] = "\n".join(x.strip()[:80] for x in str(form.get("places", "")).splitlines() if x.strip())[:2000]
    values["news_sources"] = ",".join(k for k in news.SOURCES if f"news_{k}" in form)
    for key in settings.PHOTOS:
        photo = form.get(key)
        if getattr(photo, "filename", ""):
            values[key] = await save_image(photo)
        elif f"remove_{key}" in form:
            values[key] = ""
    with Write.begin() as s:
        for key, value in values.items():
            s.merge(Setting(key=key, value=value))
    settings.apply(values)
    request.session["flash"] = "Settings saved."
    return redirect("/admin/settings")
