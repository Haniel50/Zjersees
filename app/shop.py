import re
import secrets

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse, RedirectResponse
from sqlalchemy.exc import IntegrityError

from . import korapay
from .config import settings
from .db import Batch, Order, OrderItem, Payment, Product, Review, Session, Write, select
from .images import save_image
from .security import check_csrf, client_ip, rate_limit
from .web import render

router = APIRouter()
MAX_LINES, MAX_QTY = 12, 10


def redirect(url):
    return RedirectResponse(url, status_code=303)


def normal_phone(raw: str) -> str:
    digits = re.sub(r"\D", "", raw)
    if digits.startswith("234"):
        digits = "0" + digits[3:]
    return digits


def active_products(s):
    return s.scalars(select(Product).where(Product.active).order_by(Product.created_at.desc())).all()


@router.get("/")
def home(request: Request):
    with Session() as s:
        items = active_products(s)
    picks = [p for p in items if p.featured][:8] or items[:8]
    with Session() as s:
        batch = next(iter(open_batches(s)), None)
        reviews = s.scalars(select(Review).where(Review.status == "approved").order_by(Review.id.desc()).limit(6)).all()
    return render(request, "home.html", picks=picks, batch=batch, reviews=reviews)


def open_batches(s):
    return [b for b in s.scalars(select(Batch).order_by(Batch.closes_at)) if b.state in ("open", "upcoming")]


@router.get("/collections")
def collections(request: Request):
    with Session() as s:
        items = active_products(s)
    return render(request, "collections.html", leagues=sorted({p.league for p in items if p.league}))


@router.get("/group-buys")
def group_buys(request: Request):
    with Session() as s:
        batches = open_batches(s)
    return render(request, "group_buys.html", batches=batches)


@router.get("/group-buys/{bid}")
def batch_page(request: Request, bid: int):
    with Session() as s:
        b = s.get(Batch, bid)
    if not b or b.state == "draft":
        raise HTTPException(404, "Batch not found.")
    return render(request, "batch.html", b=b, items=[i for i in b.items if i.product.active])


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
    return render(request, "product.html", p=p, batch=batch, price=price)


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
    name, number = "", ""
    if p.customisable:
        name = str(form.get("custom_name", "")).strip().upper()[:14]
        number = str(form.get("custom_number", "")).strip()
        if number and not re.fullmatch(r"\d{1,2}", number):
            raise HTTPException(400, "The jersey number must be 0 to 99.")
    bid = str(form.get("batch_id", ""))
    batch = int(bid) if bid.isdecimal() else None
    if batch is not None:
        with Session() as s:
            if batch_price(s, batch, p.id) is None:
                raise HTTPException(400, "That group buy has closed.")
    bag = request.session.get("bag", [])
    if bag and bag[0].get("batch") != batch:
        raise HTTPException(400, "Group-buy jerseys are ordered on their own. Check out or empty your bag first.")
    line = next((i for i in bag if (i["id"], i["size"], i["name"], i["number"]) == (p.id, size, name, number)), None)
    if line:
        line["qty"] = min(MAX_QTY, line["qty"] + 1)
    elif len(bag) >= MAX_LINES:
        raise HTTPException(400, "Your bag is full. Check out before adding more.")
    else:
        bag.append({"id": p.id, "size": size, "name": name, "number": number, "qty": 1, "batch": batch})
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


@router.get("/bag")
def bag_page(request: Request):
    lines, sums, dropped = bag_summary(request)
    return render(request, "bag.html", lines=lines, sums=sums, dropped=dropped)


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


@router.get("/checkout")
def checkout(request: Request):
    lines, sums, dropped = bag_summary(request)
    if not lines or dropped:
        return redirect("/bag")
    return render(request, "checkout.html", lines=lines, sums=sums, errors={},
                  form={}, checkout_key=secrets.token_urlsafe(18))


@router.post("/checkout", dependencies=[Depends(check_csrf)])
async def place_order(request: Request):
    raw = await request.form()
    key = str(raw.get("checkout_key", ""))[:40] or None
    lines, sums, dropped = bag_summary(request)
    if not lines or dropped:
        return redirect("/bag")
    f = {k: str(raw.get(k, "")).strip()[:300] for k in
         ("name", "phone", "email", "delivery_method", "location", "instructions", "payment_method")}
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
    if errors:
        return render(request, "checkout.html", 422, lines=lines, sums=sums, form=f, errors=errors,
                      checkout_key=key)

    rate_limit(f"order:{client_ip(request)}", 200)
    fee = settings.delivery_fee if f["delivery_method"] == "delivery" else 0
    with Write.begin() as s:
        twin = key and s.scalar(select(Order).where(Order.checkout_key == key, Order.phone == phone))
        if twin:  # the same form arrived twice
            request.session["bag"] = []
            return redirect(f"/order/{twin.reference}?t={twin.token}")
        order = Order(
            checkout_key=key,
            reference="ZJ-" + "".join(secrets.choice("23456789ABCDEFGHJKMNPQRSTUVWXYZ") for _ in range(7)),
            token=secrets.token_urlsafe(16), **{**f, "phone": phone},
            subtotal=sums["subtotal"], custom_total=sums["custom"], delivery_fee=fee,
            total=sums["subtotal"] + sums["custom"] + fee,
            items=[OrderItem(product_name=f"{l['product'].name} {l['product'].season}".strip(), size=l["size"],
                             custom_name=l["name"], custom_number=l["number"], quantity=l["qty"],
                             unit_price=l["price"], custom_fee=l["fee"], batch_id=l.get("batch")) for l in lines])
        s.add(order)
    request.session["bag"] = []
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
    return render(request, "track.html", o=None, error="", ref=request.query_params.get("ref", ""))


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
    return render(request, "track.html", o=o, error=error, ref=ref)
