from datetime import timedelta
from pathlib import Path

from fastapi.templating import Jinja2Templates

from .config import settings
from .catalogue import FONTS
from .db import CATEGORIES, STAGES, Batch, Order, OrderItem, Product, Session, now, select
from .security import csrf_token

templates = Jinja2Templates(directory=str(Path(__file__).parent / "templates"))
templates.env.filters["naira"] = lambda v: f"₦{v:,}"
templates.env.filters["lagos"] = lambda d: (d + timedelta(hours=1)).strftime("%d %b %Y, %H:%M")
templates.env.filters["iso"] = lambda d: d.isoformat() + "Z"
templates.env.filters["local_input"] = lambda d: (d + timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M")
templates.env.filters["wa"] = lambda phone: "https://wa.me/234" + phone.lstrip("0")
STATIC = Path(__file__).parent / "static"
VERSION = str(int(max(f.stat().st_mtime for f in STATIC.rglob("*") if f.is_file())))  # new file, new address
templates.env.filters["ago"] = lambda d: ago(d)
templates.env.globals.update(settings=settings, STAGES=STAGES, CATEGORIES=CATEGORIES, VERSION=VERSION,
                             font_name=lambda key: FONTS.get(key, ("",))[0])


def ago(then):
    minutes = max(1, int((now() - then).total_seconds() // 60))
    for size, word in ((1440, "day"), (60, "hour"), (1, "minute")):
        if minutes >= size:
            n = minutes // size
            return f"{n} {word}{'s' if n > 1 else ''} ago"


def recent_orders(s):
    """Real paid orders only, and nothing that says who bought."""
    rows = s.execute(select(Product.id, Product.name, Order.created_at)
                     .join(OrderItem, OrderItem.product_id == Product.id).join(Order, Order.id == OrderItem.order_id)
                     .where(Order.payment_status == "paid", Order.cancelled.is_(False), Product.active)
                     .order_by(Order.created_at.desc()).limit(6))
    return [{"id": pid, "name": name, "ago": ago(at)} for pid, name, at in rows]


def render(request, name, status_code=200, **ctx):
    bag = request.session.get("bag", [])
    if not request.url.path.startswith("/admin"):  # the header links group buys only while one is running
        with Session() as s:
            ctx["has_batch"] = any(b.state in ("open", "upcoming") for b in s.scalars(select(Batch)))
            private = request.url.path.startswith(("/bag", "/checkout", "/order", "/track-order"))
            ctx["recent"] = [] if private else recent_orders(s)
    ctx.update(csrf=csrf_token(request), bag_count=sum(i["qty"] for i in bag),
               flash=request.session.pop("flash", None))
    return templates.TemplateResponse(request, name, ctx, status_code=status_code)
