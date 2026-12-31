"""Referral codes: a discount on the jerseys, never on lettering or delivery."""
import re

from sqlalchemy import func, select

from .db import Order, ReferralCode


def clean(code: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", code.upper())[:20]


def check(s, code: str, jerseys: int, phone: str = ""):
    """(row, discount, problem). The amount always comes from the database."""
    row = s.scalar(select(ReferralCode).where(ReferralCode.code == clean(code)))
    if not row or not row.active:
        return None, 0, "That code isn't valid."
    if row.once and phone and s.scalar(select(func.count(Order.id)).where(
            Order.referral_code == row.code, Order.phone == phone, Order.cancelled.is_(False))):
        return None, 0, "You have already used this code."
    off = jerseys * row.value // 100 if row.kind == "percent" else row.value
    return row, min(off, jerseys), ""
