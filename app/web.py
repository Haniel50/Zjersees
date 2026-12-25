from datetime import timedelta
from pathlib import Path

from fastapi.templating import Jinja2Templates

from .config import settings
from .db import CATEGORIES, STAGES
from .security import csrf_token

templates = Jinja2Templates(directory=str(Path(__file__).parent / "templates"))
templates.env.filters["naira"] = lambda v: f"₦{v:,}"
templates.env.filters["lagos"] = lambda d: (d + timedelta(hours=1)).strftime("%d %b %Y, %H:%M")
templates.env.filters["iso"] = lambda d: d.isoformat() + "Z"
templates.env.filters["local_input"] = lambda d: (d + timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M")
templates.env.globals.update(settings=settings, STAGES=STAGES, CATEGORIES=CATEGORIES)


def render(request, name, status_code=200, **ctx):
    bag = request.session.get("bag", [])
    ctx.update(csrf=csrf_token(request), bag_count=sum(i["qty"] for i in bag),
               flash=request.session.pop("flash", None))
    return templates.TemplateResponse(request, name, ctx, status_code=status_code)
