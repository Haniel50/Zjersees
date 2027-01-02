import re
import secrets
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse, RedirectResponse
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError

from . import catalogue, korapay, news, referrals
from .config import settings
from .db import Batch, Order, OrderItem, Payment, Product, ReferralCode, Review, Session, Write, select
from .images import save_image
from .security import check_csrf, client_ip, rate_limit
from .web import render

router = APIRouter()
MAX_LINES, MAX_QTY = 12, 10


def redirect(url):
    return RedirectResponse(url, status_code=303)


def order_line_name(p) -> str:
    return p.name if p.season in p.name else f"{p.name} {p.season}"


def normal_phone(raw: str) -> str:
    digits = re.sub(r"\D", "", raw)
    if digits.startswith("234"):
        digits = "0" + digits[3:]
    return digits


def active_products(s):
    return s.scalars(select(Product).where(Product.active).order_by(Product.created_at.desc())).all()


def open_batches(s):
    return [b for b in s.scalars(select(Batch).order_by(Batch.closes_at)) if b.state in ("open", "upcoming")]


@router.get("/")
def home(request: Request):
    with Session() as s:
        items = active_products(s)
        batches = open_batches(s)
        ordered = batch_counts(s, batches)
        reviews = s.scalars(select(Review).where(Review.status == "approved").order_by(Review.id.desc()).limit(3)).all()
    with Session() as s:
        referring = bool(s.scalar(select(func.count(ReferralCode.id)).where(ReferralCode.active.is_(True))))
    club = next((x.front for x in items if x.category == "club" and x.front), "")
    return render(request, "home.html", picks=[x for x in items if x.available][:8], batch=next(iter(batches), None),
                  ordered=ordered, reviews=reviews, referring=referring, news=news.headlines(8), league_photo=club)


SECTIONS = {"countries": ("national", catalogue.CONTINENTS), "clubs": ("club", catalogue.LEAGUES)}


def batch_counts(s, batches):
    """Jerseys already paid for in each batch."""
    ids = [b.id for b in batches]
    rows = s.execute(select(OrderItem.batch_id, func.sum(OrderItem.quantity)).join(Order)
                     .where(OrderItem.batch_id.in_(ids), Order.payment_status == "paid", Order.cancelled.is_(False))
                     .group_by(OrderItem.batch_id))
    return dict(rows.all())


def teams_for(category, products):
    """Every team in the catalogue, stocked ones first, grouped later by continent or league."""
    teams = {}
    for p in products:
        if p.category == category:
            d = catalogue.describe(p.team, category, p.league)
            teams.setdefault(d["slug"], {**d, "stocked": True})
    known = catalogue.COUNTRIES if category == "national" else catalogue.CLUBS
    for name in known:
        teams.setdefault(catalogue.slug(name), {**catalogue.describe(name, category), "stocked": False})
    order = list(catalogue.COUNTRIES) + list(catalogue.CLUBS)
    return sorted(teams.values(), key=lambda t: (not t["stocked"],
                                                 order.index(t["name"]) if t["name"] in order else len(order)))


def panels_for(category, group_order, products, g, t):
    """One section of the selection page: its leagues or continents, each with its teams."""
    teams = teams_for(category, products)
    groups = [x for x in group_order if any(team["group"] == x for team in teams)]
    groups += sorted({team["group"] for team in teams} - set(groups))
    preferred = "Europe" if category == "national" else "Premier League"
    stocked = [team["group"] for team in teams if team["stocked"]]
    if stocked and preferred not in stocked:
        preferred = stocked[0]  # open on something that can be bought
    group = g if g in groups else preferred if preferred in groups else groups[0]
    panels = []
    for name in groups:
        shown = [team for team in teams if team["group"] == name]
        at = next((n for n, team in enumerate(shown) if team["slug"] == t), 0)
        panels.append({"name": name, "teams": shown, "at": at, "logo": catalogue.league_key(name),
                       "flag": catalogue.FLAGS.get(catalogue.LEAGUE_FLAGS.get(name, ""), ""),
                       "initials": "".join(w[0] for w in name.split())[:3].upper() if " " in name else name[:3].upper()})
    return {"panels": panels, "group": group}


@router.get("/shop")
@router.get("/shop/{section}")
def picker(request: Request, section: str = "clubs", g: str = "", t: str = ""):
    if section not in SECTIONS:
        raise HTTPException(404, "Page not found.")
    with Session() as s:
        products = active_products(s)
    # both sections are on the page, so the Clubs / Countries switch never reloads
    sections = [{"key": key, **panels_for(*SECTIONS[key], products, g if key == section else "", t)}
                for key in ("clubs", "countries")]
    return render(request, "picker.html", section=section, sections=sections)


def kit_order(p):
    return catalogue.KITS.index(p.kit) if p.kit in catalogue.KITS else 0


@router.get("/shop/team/{team}")
def team_page(request: Request, team: str):
    with Session() as s:
        found = [p for p in active_products(s) if catalogue.slug(catalogue.canonical(p.team)) == team]
    if not found:
        raise HTTPException(404, "No jerseys for that team yet.")
    found.sort(key=kit_order)
    if len({p.kit for p in found}) == len(found):  # the jersey page's kit tabs reach them all
        return redirect(f"/product/{found[0].id}")
    return render(request, "grid.html", products=found, title=catalogue.canonical(found[0].team))


@router.get("/search")
def search(request: Request, q: str = ""):
    with Session() as s:
        items = active_products(s)
    words = q.lower().split()
    found = [p for p in items
             if all(w in f"{p.name} {p.team} {p.league} {p.season} {p.kit}".lower() for w in words)]
    return render(request, "grid.html", products=found, title="Search", q=q)


@router.get("/collections")
def collections():
    return redirect("/shop")


@router.get("/group-buys")
def group_buys(request: Request):
    with Session() as s:
        batches = open_batches(s)
        ordered = batch_counts(s, batches)
    return render(request, "group_buys.html", batches=batches, ordered=ordered)


@router.get("/group-buys/{bid}")
def batch_page(request: Request, bid: int):
    with Session() as s:
        b = s.get(Batch, bid)
        ordered = batch_counts(s, [b] if b else []).get(bid, 0)
    if not b or b.state == "draft":
        raise HTTPException(404, "Batch not found.")
    return render(request, "batch.html", b=b, ordered=ordered, items=[i for i in b.items if i.product.active])


def batch_price(s, batch_id, product_id):
    """The batch price, or None unless the batch is open right now and includes the product."""
    b = s.get(Batch, batch_id)
    if not b or b.state != "open":
        return None
    return next((i.price for i in b.items if i.product_id == product_id), None)


@router.get("/shop")
def shop(request: Request, q: str = "", category: str = "", team: str = "", league: str = "",
         low: str = "", high: str = "", stock: str = "", sort: str = "featured"):
    with Session() as s:
        items = active_products(s)
    teams = sorted({p.team for p in items})
    leagues = sorted({p.league for p in items if p.league})
    needle = q.strip().lower()
    low_n = int(low) if low.isdecimal() else None
    high_n = int(high) if high.isdecimal() else None
    found = [p for p in items
             if (not needle or needle in f"{p.name} {p.team} {p.league} {p.season}".lower())
             and (not category or p.category == category)
             and (not team or p.team == team)
             and (not league or p.league == league)
             and (low_n is None or p.price >= low_n)
             and (high_n is None or p.price <= high_n)
             and (not stock or p.available)]
    keys = {"price_up": lambda p: p.price, "price_down": lambda p: -p.price,
            "az": lambda p: p.name.lower(), "featured": lambda p: not p.featured}
    if sort in keys:  # "newest" is the query order
        found.sort(key=keys[sort])
    f = dict(q=q, category=category, team=team, league=league, low=low, high=high, stock=stock, sort=sort)
    return render(request, "shop.html", products=found, teams=teams, leagues=leagues, f=f)


@router.get("/product/{pid}")
def product(request: Request, pid: int):
    with Session() as s:
        p = s.get(Product, pid)
    if not p or not p.active:
        raise HTTPException(404, "That jersey isn't available.")
    bid, batch, price = request.query_params.get("batch", ""), None, p.price
    if bid.isdecimal():
        with Session() as s:
            offer = batch_price(s, int(bid), p.id)
            if offer is None:
                raise HTTPException(404, "That group buy is no longer open for this jersey.")
            batch, price = s.get(Batch, int(bid)), offer
    team = catalogue.describe(p.team, p.category, p.league)
    with Session() as s:
        siblings = [x for x in active_products(s)
                    if x.category == p.category and catalogue.slug(catalogue.canonical(x.team)) == team["slug"]]
        kits = {}
        for x in siblings:  # newest first, so each tab opens the newest of that kit
            kits.setdefault(x.kit, x)
        kits[p.kit] = p
        sold = select(OrderItem.order_id).where(OrderItem.product_id == p.id)
        reviews = s.scalars(select(Review).where(Review.status == "approved", Review.order_id.in_(sold))
                            .order_by(Review.id.desc())).all()
    back = f"/shop/{'countries' if p.category == 'national' else 'clubs'}?g={quote(team['group'])}&t={team['slug']}"
    rating = round(sum(r.rating for r in reviews) / len(reviews)) if reviews else 0
    return render(request, "product.html", p=p, batch=batch, price=price, team=team, back=back,
                  kits=sorted(kits.values(), key=kit_order), FONTS=catalogue.FONTS, blank=catalogue.back_of(catalogue.canonical(p.team)), reviews=reviews[:6], count=len(reviews), rating=rating)


@router.post("/bag/add", dependencies=[Depends(check_csrf)])
async def bag_add(request: Request):
    form = await request.form()
    with Session() as s:
        pid = str(form.get("product_id", ""))
        p = s.get(Product, int(pid)) if pid.isdecimal() else None
    if not p or not p.active or not p.available:
        raise HTTPException(400, "That jersey is sold out.")
    size = str(form.get("size", ""))
    if size not in p.size_list:
        raise HTTPException(400, "Choose a size.")
    name, number, font = "", "", ""
    if p.customisable:
        name = str(form.get("custom_name", "")).strip().upper()[:14]
        number = str(form.get("custom_number", "")).strip()
        if number and not re.fullmatch(r"\d{1,2}", number):
            raise HTTPException(400, "The jersey number must be 0 to 99.")
        if name or number:
            font = str(form.get("custom_font", ""))
            font = font if font in catalogue.FONTS else "classic"
    bid = str(form.get("batch_id", ""))
    batch = int(bid) if bid.isdecimal() else None
    if batch is not None:
        with Session() as s:
            if batch_price(s, batch, p.id) is None:
                raise HTTPException(400, "That group buy has closed.")
    bag = request.session.get("bag", [])
    if bag and bag[0].get("batch") != batch:
        raise HTTPException(400, "Group-buy jerseys are ordered on their own. Check out or empty your bag first.")
    line = next((i for i in bag if (i["id"], i["size"], i["name"], i["number"], i.get("font", "")) == (p.id, size, name, number, font)), None)
    if line:
        line["qty"] = min(MAX_QTY, line["qty"] + 1)
    elif len(bag) >= MAX_LINES:
        raise HTTPException(400, "Your bag is full. Check out before adding more.")
    else:
        bag.append({"id": p.id, "size": size, "name": name, "number": number, "font": font, "qty": 1, "batch": batch})
    request.session["bag"] = bag
    count = sum(i["qty"] for i in bag)
    if request.headers.get("x-fetch"):
        return JSONResponse({"count": count})
    return redirect("/bag")


def bag_summary(request: Request):
    """Prices always come from the database, never from the browser."""
    bag, lines, keep = request.session.get("bag", []), [], []
    with Session() as s:
        for i in bag:
            p = s.get(Product, i["id"])
            if not p or not p.active or not p.available or i["size"] not in p.size_list:
                continue
            price = p.price if i.get("batch") is None else batch_price(s, i["batch"], p.id)
            if price is None:
                continue
            fee = settings.custom_fee if (i["name"] or i["number"]) else 0
            lines.append({**i, "product": p, "price": price, "fee": fee, "total": (price + fee) * i["qty"]})
            keep.append(i)
    dropped = len(keep) != len(bag)
    request.session["bag"] = keep
    sums = {"subtotal": sum(l["price"] * l["qty"] for l in lines),
            "custom": sum(l["fee"] * l["qty"] for l in lines)}
    return lines, sums, dropped


def bag_view(request, status=200, form=None, errors=None, checkout_key=None):
    lines, sums, dropped = bag_summary(request)
    form = form if form is not None else request.session.get("me", {})
    code = referrals.clean(form.get("referral_code") or request.session.get("ref", ""))
    with Session() as s:
        discount = referrals.check(s, code, sums["subtotal"])[1] if code else 0
    return render(request, "bag.html", status, lines=lines, sums=sums, dropped=dropped, errors=errors or {},
                  form=form, code=code, discount=discount,
                  checkout_key=checkout_key or secrets.token_urlsafe(18))


@router.get("/bag")
def bag_page(request: Request):
    return bag_view(request)


@router.post("/bag/update", dependencies=[Depends(check_csrf)])
async def bag_update(request: Request):
    form = await request.form()
    bag = request.session.get("bag", [])
    index, qty = str(form.get("index", "")), str(form.get("qty", ""))
    if index.isdecimal() and int(index) < len(bag) and qty.isdecimal():
        if int(qty) == 0:
            bag.pop(int(index))
        else:
            bag[int(index)]["qty"] = min(MAX_QTY, int(qty))
    request.session["bag"] = bag
    return redirect("/bag")


@router.get("/news")
def news_page(request: Request):
    items = news.headlines()
    titles = " ".join(x["title"] for x in items).lower()
    clubs = sorted(c for c in catalogue.CLUBS if c.lower() in titles)
    return render(request, "news.html", items=items, groups=news.grouped(items), clubs=clubs, checked=news.checked_at, on=bool(news.chosen()))


@router.get("/referral")
def referral_preview(request: Request, code: str = ""):
    """Shows the saving before the order is placed."""
    rate_limit(f"referral:{client_ip(request)}", 40)
    sums = bag_summary(request)[1]
    with Session() as s:
        row, discount, problem = referrals.check(s, code, sums["subtotal"])
    if row:
        request.session["ref"] = row.code
    return {"ok": bool(row), "discount": discount, "message": problem}


@router.get("/r/{code}")
def referral_link(request: Request, code: str):
    """A shared link fills the code in for the friend."""
    request.session["ref"] = referrals.clean(code)
    return redirect("/shop")


@router.get("/checkout")
def checkout():
    return redirect("/bag")


def remember(request: Request, order: Order):
    """So a returning shopper doesn't type it all again (kept in their own signed cookie)."""
    request.session["bag"] = []
    request.session.pop("ref", None)
    request.session["me"] = {k: getattr(order, k) for k in
                             ("name", "phone", "email", "delivery_method", "location", "payment_method")}
    mine = [m for m in request.session.get("orders", []) if m[0] != order.reference]
    request.session["orders"] = [[order.reference, order.token], *mine][:5]


@router.post("/checkout", dependencies=[Depends(check_csrf)])
async def place_order(request: Request):
    raw = await request.form()
    key = str(raw.get("checkout_key", ""))[:40] or None
    lines, sums, dropped = bag_summary(request)
    if not lines or dropped:
        return redirect("/bag")
    f = {k: str(raw.get(k, "")).strip()[:300] for k in
         ("name", "phone", "email", "delivery_method", "location", "instructions", "payment_method")}
    code = referrals.clean(str(raw.get("referral_code", "")))
    errors = {}
    if len(f["name"]) < 3:
        errors["name"] = "Enter your full name."
    phone = normal_phone(f["phone"])
    if not re.fullmatch(r"0\d{10}", phone):
        errors["phone"] = "Enter an 11-digit Nigerian number, such as 08012345678."
    if f["email"] and not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", f["email"]):
        errors["email"] = "That email doesn't look right."
    if f["payment_method"] not in settings.payment_methods:
        errors["payment_method"] = "Choose how you'll pay."
    elif f["payment_method"] == "online" and not f["email"]:
        errors["email"] = "Online payment needs an email for your receipt."
    if f["delivery_method"] not in ("delivery", "collection"):
        errors["delivery_method"] = "Choose delivery or collection."
    if not f["location"]:
        errors["location"] = "Enter your hall or collection point."
    if code:
        with Session() as s:  # a repeat of the same form is handled below, not refused as "used"
            repeat = key and s.scalar(select(Order.id).where(Order.checkout_key == key, Order.phone == phone))
            problem = "" if repeat else referrals.check(s, code, sums["subtotal"], phone)[2]
        if problem:
            errors["referral_code"] = problem
    if errors:
        return bag_view(request, 422, {**f, "referral_code": code}, errors, key)

    rate_limit(f"order:{client_ip(request)}", 200)
    fee = settings.delivery_fee if f["delivery_method"] == "delivery" else 0
    with Write.begin() as s:
        twin = key and s.scalar(select(Order).where(Order.checkout_key == key, Order.phone == phone))
        if twin:  # the same form arrived twice
            remember(request, twin)
            return redirect(f"/order/{twin.reference}?t={twin.token}")
        discount = 0
        if code:  # checked again under the write lock, so two orders can't both claim a one-time code
            row, discount, problem = referrals.check(s, code, sums["subtotal"], phone)
            code = row.code if row else ""
            if problem:
                raise HTTPException(409, problem)
        order = Order(
            referral_code=code, discount=discount,
            checkout_key=key,
            reference="ZJ-" + "".join(secrets.choice("23456789ABCDEFGHJKMNPQRSTUVWXYZ") for _ in range(7)),
            token=secrets.token_urlsafe(16), **{**f, "phone": phone},
            subtotal=sums["subtotal"], custom_total=sums["custom"], delivery_fee=fee,
            total=sums["subtotal"] + sums["custom"] + fee - discount,
            items=[OrderItem(product_name=order_line_name(l["product"]), size=l["size"],
                             custom_name=l["name"], custom_number=l["number"], custom_font=l.get("font", ""), quantity=l["qty"], product_id=l["id"],
                             unit_price=l["price"], custom_fee=l["fee"], batch_id=l.get("batch")) for l in lines])
        s.add(order)
    remember(request, order)
    if f["payment_method"] == "online":
        try:
            return redirect(await run_in_threadpool(korapay.start_checkout, order))
        except korapay.KorapayError:
            request.session["flash"] = "Your order is saved, but we couldn't open Korapay. Try Pay now again."
    return redirect(f"/order/{order.reference}?t={order.token}")


def private_order(reference: str, token: str) -> Order:
    with Session() as s:
        order = s.scalar(select(Order).where(Order.reference == reference))
    if not order or not secrets.compare_digest(order.token.encode(), token.encode()):
        raise HTTPException(404, "Order not found.")
    return order


@router.get("/pay/return/{reference}/{token}")
def pay_return(reference: str, token: str):
    """Korapay sends the shopper here and may add its own query string."""
    private_order(reference, token)
    return redirect(f"/order/{reference}?t={token}")


@router.get("/order/{reference}")
def order_page(request: Request, reference: str, t: str = ""):
    order = private_order(reference, t)
    if order.payment_status != "paid" and order.payments:
        try:
            korapay.confirm(order.payments[-1].reference)
        except korapay.KorapayError:
            pass
        order = private_order(reference, t)
    with Session() as s:
        review = s.scalar(select(Review).where(Review.order_id == order.id))
    return render(request, "order.html", o=order, review=review)


@router.post("/order/{reference}/review", dependencies=[Depends(check_csrf)])
async def add_review(request: Request, reference: str):
    form = await request.form()
    token = str(form.get("t", ""))
    order = private_order(reference, token)
    back = f"/order/{reference}?t={token}"
    if order.status != "delivered" or order.cancelled:
        raise HTTPException(400, "You can review once your order is delivered.")
    rate_limit(f"review:{client_ip(request)}", 60)
    name, body = str(form.get("display_name", "")).strip()[:40], str(form.get("text", "")).strip()[:600]
    rating = str(form.get("rating", ""))
    if not (name and body and rating in ("1", "2", "3", "4", "5")):
        raise HTTPException(400, "Add your name, a rating and a few words.")
    with Session() as s:
        if s.scalar(select(Review.id).where(Review.order_id == order.id)):
            return redirect(back)
    photo = form.get("photo")
    image = await save_image(photo) if getattr(photo, "filename", "") else ""
    try:
        with Write.begin() as s:
            s.add(Review(order_id=order.id, display_name=name, rating=int(rating), text=body, image=image))
    except IntegrityError:  # sent twice at once
        return redirect(back)
    request.session["flash"] = "Thank you. Your review will show once it's approved."
    return redirect(back)


@router.post("/order/{reference}/pay", dependencies=[Depends(check_csrf)])
async def pay_again(request: Request, reference: str):
    form = await request.form()
    token = str(form.get("t", ""))
    order = private_order(reference, token)
    back = f"/order/{reference}?t={token}"
    if order.payment_method != "online" or order.cancelled or not settings.korapay_secret:
        return redirect(back)
    with Session() as s:
        closed = any((b := s.get(Batch, i.batch_id)) and b.state != "open" for i in order.items if i.batch_id)
    if closed and order.payment_status != "paid":
        request.session["flash"] = "This group buy has closed, so it can no longer be paid for. Contact us."
        return redirect(back)
    rate_limit(f"pay:{order.reference}", 6)
    try:
        for attempt in order.payments:  # never charge twice for a payment that already landed
            try:
                await run_in_threadpool(korapay.confirm, attempt.reference)
            except korapay.KorapayError:
                pass
        order = private_order(reference, token)
        if order.payment_status == "paid":
            return redirect(back)
        return redirect(await run_in_threadpool(korapay.start_checkout, order))
    except korapay.KorapayError:
        request.session["flash"] = "We couldn't open Korapay. Please try again shortly."
        return redirect(back)


@router.post("/webhooks/korapay")
async def korapay_webhook(request: Request):
    data = korapay.valid_signature(await request.body(), request.headers.get("x-korapay-signature", ""))
    if data is None:
        raise HTTPException(401, "Bad signature")
    with Session() as s:
        refs = [str(data.get(k, "")) for k in ("payment_reference", "reference")]
        known = s.scalar(select(Payment.reference).where(Payment.reference.in_(refs)))
    if known:
        try:
            await run_in_threadpool(korapay.confirm, known)
        except korapay.KorapayError:
            raise HTTPException(503, "Try again")  # Korapay retries
    return {"ok": True}


@router.get("/policies")
def policies(request: Request):
    return render(request, "policies.html")


@router.get("/track-order")
def track(request: Request):
    return render(request, "track.html", o=None, error="", ref=request.query_params.get("ref", ""),
                  mine=request.session.get("orders", []))


@router.post("/track-order", dependencies=[Depends(check_csrf)])
async def track_lookup(request: Request):
    form = await request.form()
    ref = str(form.get("reference", "")).strip().upper()[:20]
    phone = normal_phone(str(form.get("phone", "")))
    rate_limit(f"track-ip:{client_ip(request)}", 200)
    rate_limit(f"track-ref:{ref}", 10)
    with Session() as s:
        o = s.scalar(select(Order).where(Order.reference == ref, Order.phone == phone))
    error = "" if o else "No order matches that reference and phone number."
    return render(request, "track.html", o=o, error=error, ref=ref, mine=[])
