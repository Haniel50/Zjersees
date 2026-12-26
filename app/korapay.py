import hashlib
import hmac
import json
from decimal import Decimal, InvalidOperation

import httpx

from .config import settings
from .db import Order, Payment, Session, Write, select


class KorapayError(Exception):
    pass


def _call(method, path, **kw):
    try:
        r = httpx.request(method, settings.korapay_api + path, timeout=20,
                          headers={"Authorization": f"Bearer {settings.korapay_secret}"}, **kw)
        body = r.json()
        if r.status_code >= 300 or not body.get("status"):
            raise KorapayError(body.get("message", f"HTTP {r.status_code}"))
        return body["data"]
    except (httpx.HTTPError, ValueError, KeyError) as e:
        raise KorapayError(str(e)) from e


def start_checkout(order: Order) -> str:
    with Write.begin() as s:
        n = len(s.get(Order, order.id).payments) + 1
        ref = f"{order.reference}-{n}"
        s.add(Payment(order_id=order.id, reference=ref))
    data = _call("POST", "/charges/initialize", json={
        "reference": ref,
        "amount": order.total,
        "currency": "NGN",
        "customer": {"name": order.name, "email": order.email},
        "redirect_url": f"{settings.base_url}/pay/return/{order.reference}/{order.token}",
        "notification_url": f"{settings.base_url}/webhooks/korapay",
        "narration": f"Zee's Stores order {order.reference}",
    })
    return data["checkout_url"]


def confirm(payment_ref: str) -> None:
    """Ask Korapay what happened. Only this answer can mark an order paid."""
    data = _call("GET", f"/charges/{payment_ref}")
    with Write.begin() as s:
        payment = s.scalar(select(Payment).where(Payment.reference == payment_ref))
        if not payment:
            return
        order = s.get(Order, payment.order_id)
        status = str(data.get("status", "")).lower()
        payment.status = status or payment.status
        if status != "success":
            return
        try:
            amount = Decimal(str(data.get("amount")))
        except InvalidOperation:
            return
        if data.get("currency") == "NGN" and amount >= order.total:
            order.payment_status = "paid"
        else:
            order.internal_notes += f"\nCHECK PAYMENT {payment_ref}: received {data.get('currency')} {amount}."


def _js_number(text):
    value = float(text)
    return int(value) if value.is_integer() else value


def valid_signature(raw: bytes, signature: str):
    """Korapay signs only the `data` object, serialised like JSON.stringify."""
    try:
        data = json.loads(raw, parse_float=_js_number)["data"]
    except (ValueError, KeyError, TypeError):
        return None
    message = json.dumps(data, separators=(",", ":"), ensure_ascii=False).encode()
    expected = hmac.new(settings.korapay_secret.encode(), message, hashlib.sha256).hexdigest()
    if settings.korapay_secret and hmac.compare_digest(expected.encode(), signature.encode()):
        return data
    return None
