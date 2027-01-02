import os
import re
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import ForeignKey, LargeBinary, create_engine, event, func, inspect, select, text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship, sessionmaker

from . import catalogue
from .config import settings

SIZES = ["XS", "S", "M", "L", "XL", "XXL"]
CATEGORIES = {"club": "Club", "national": "Country"}
STAGES = {
    "received": "Received",
    "batch_closed": "Batch Closed",
    "in_production": "In Production",
    "produced": "Produced",
    "on_the_way": "On Its Way",
    "delivered": "Delivered",
}

settings.data_dir.mkdir(parents=True, exist_ok=True)
DB_PATH = settings.data_dir / "zjerzees.db"
BACKUP_DIR = settings.data_dir / "backups"
KEEP_BACKUPS = 14
POSTGRES = bool(settings.database_url)

if POSTGRES:
    url = "postgresql+psycopg://" + settings.database_url.split("://", 1)[1]
    engine = create_engine(url, pool_pre_ping=True, pool_recycle=240, pool_size=5, max_overflow=5)
else:
    engine = create_engine(f"sqlite:///{DB_PATH}", connect_args={"check_same_thread": False, "timeout": 15})

    @event.listens_for(engine, "connect")
    def _configure(connection, _):
        connection.isolation_level = None  # we issue BEGIN ourselves (below)
        for pragma in ("journal_mode=WAL",   # a crash mid-write rolls back cleanly; readers don't block
                       "synchronous=FULL",   # a committed order is on disk before we say "order placed"
                       "foreign_keys=ON",    # no items or payments pointing at nothing
                       "busy_timeout=15000"):
            connection.execute(f"PRAGMA {pragma}")


@event.listens_for(engine, "begin")
def _begin(connection):
    """Writers queue up, so two requests can't read the same state and both act on it."""
    writing = connection.get_execution_options().get("writing", False)
    if not POSTGRES:
        connection.exec_driver_sql("BEGIN IMMEDIATE" if writing else "BEGIN")
    elif writing:
        connection.exec_driver_sql("SELECT pg_advisory_xact_lock(7001)")


Session = sessionmaker(engine, expire_on_commit=False)  # reading
Write = sessionmaker(engine.execution_options(writing=True), expire_on_commit=False)


def check_database(path):
    with closing(sqlite3.connect(path, timeout=15)) as c:
        result = c.execute("PRAGMA quick_check").fetchone()[0]
    if result != "ok":
        raise RuntimeError(f"Database {path} is damaged ({result}). See 'Restore a backup' in README.md.")


def backup(label="auto") -> Path:
    """A consistent SQLite copy of everything, whichever database is in use."""
    BACKUP_DIR.mkdir(exist_ok=True)
    final = BACKUP_DIR / f"zjerzees-{now():%Y%m%d-%H%M%S-%f}-{label}.db"
    partial = final.with_suffix(".partial")
    try:
        if POSTGRES:
            _export(partial)
        else:
            with closing(sqlite3.connect(DB_PATH, timeout=15)) as source, closing(sqlite3.connect(partial)) as copy:
                source.backup(copy)
        check_database(partial)
        os.replace(partial, final)  # never leaves a half-written backup behind
    finally:
        partial.unlink(missing_ok=True)
    for old in sorted(BACKUP_DIR.glob(f"*-{label}.db"))[:-KEEP_BACKUPS]:
        old.unlink()
    return final


def _export(path):
    target = create_engine(f"sqlite:///{path}")
    Base.metadata.create_all(target)
    snapshot = engine.execution_options(isolation_level="REPEATABLE READ")  # one moment in time
    with snapshot.connect() as source, target.begin() as out:
        for table in Base.metadata.sorted_tables:
            rows = [dict(r._mapping) for r in source.execute(table.select())]
            if rows:
                out.execute(table.insert(), rows)
    target.dispose()


def now():
    return datetime.now(timezone.utc).replace(tzinfo=None)


class Base(DeclarativeBase):
    pass


class Product(Base):
    __tablename__ = "products"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str]
    team: Mapped[str]
    season: Mapped[str] = mapped_column(default="")
    category: Mapped[str] = mapped_column(default="club")
    league: Mapped[str] = mapped_column(default="")
    price: Mapped[int]  # whole naira
    description: Mapped[str] = mapped_column(default="")
    badge: Mapped[str] = mapped_column(default="")
    sizes: Mapped[str] = mapped_column(default=",".join(SIZES))
    available: Mapped[bool] = mapped_column(default=True)
    active: Mapped[bool] = mapped_column(default=True)
    featured: Mapped[bool] = mapped_column(default=False)
    customisable: Mapped[bool] = mapped_column(default=True)
    images: Mapped[str] = mapped_column(default="")  # "front,back" filenames; front may stand alone
    kit: Mapped[str] = mapped_column(default="Home")
    players: Mapped[str] = mapped_column(default="")  # one "NAME NUMBER" per line, typed by the admin
    created_at: Mapped[datetime] = mapped_column(default=now)

    @property
    def player_list(self):
        pairs = (re.fullmatch(r"(.+?)\s+(\d{1,2})", line.strip()) for line in self.players.splitlines())
        return [(m[1].upper()[:14], m[2]) for m in pairs if m]

    @property
    def image_list(self):
        return [i for i in self.images.split(",") if i]

    @property
    def front(self):
        return self.images.split(",")[0]

    @property
    def back(self):
        return (self.images.split(",") + [""])[1]

    @property
    def size_list(self):
        return [s for s in SIZES if s in self.sizes.split(",")]


class Image(Base):
    """Photos live in the database, so a host that wipes its disk can't lose them."""
    __tablename__ = "images"
    name: Mapped[str] = mapped_column(primary_key=True)
    data: Mapped[bytes] = mapped_column(LargeBinary)


class Batch(Base):
    __tablename__ = "batches"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str]
    image: Mapped[str] = mapped_column(default="")
    opens_at: Mapped[datetime]  # UTC
    closes_at: Mapped[datetime]  # UTC
    delivery_estimate: Mapped[str] = mapped_column(default="")
    status: Mapped[str] = mapped_column(default="draft")  # draft, open, closed
    items: Mapped[list["BatchItem"]] = relationship(lazy="selectin", cascade="all, delete-orphan")

    @property
    def state(self):
        """What shoppers see. The deadline closes a batch even if nobody presses Close."""
        if self.status == "draft":
            return "draft"
        if self.status == "closed" or now() >= self.closes_at:
            return "closed"
        return "upcoming" if now() < self.opens_at else "open"


class BatchItem(Base):
    __tablename__ = "batch_items"
    id: Mapped[int] = mapped_column(primary_key=True)
    batch_id: Mapped[int] = mapped_column(ForeignKey("batches.id"))
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id", ondelete="CASCADE"))
    price: Mapped[int]
    product: Mapped[Product] = relationship(lazy="joined")


class Review(Base):
    __tablename__ = "reviews"
    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id"), unique=True)
    display_name: Mapped[str]
    rating: Mapped[int]
    text: Mapped[str]
    image: Mapped[str] = mapped_column(default="")
    status: Mapped[str] = mapped_column(default="pending")  # pending, approved, rejected
    created_at: Mapped[datetime] = mapped_column(default=now)


class Setting(Base):
    __tablename__ = "settings"
    key: Mapped[str] = mapped_column(primary_key=True)
    value: Mapped[str]


class ReferralCode(Base):
    __tablename__ = "referral_codes"
    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(unique=True, index=True)
    owner: Mapped[str] = mapped_column(default="")  # who shares it
    kind: Mapped[str] = mapped_column(default="percent")  # percent or amount (naira)
    value: Mapped[int]
    once: Mapped[bool] = mapped_column(default=True)  # one order per customer
    active: Mapped[bool] = mapped_column(default=True)
    created_at: Mapped[datetime] = mapped_column(default=now)


class Order(Base):
    __tablename__ = "orders"
    id: Mapped[int] = mapped_column(primary_key=True)
    reference: Mapped[str] = mapped_column(unique=True, index=True)
    token: Mapped[str]  # private link to the confirmation page
    name: Mapped[str]
    phone: Mapped[str]
    email: Mapped[str] = mapped_column(default="")
    delivery_method: Mapped[str]
    location: Mapped[str]
    instructions: Mapped[str] = mapped_column(default="")
    payment_method: Mapped[str]
    checkout_key: Mapped[str | None] = mapped_column(default=None)  # stops double-tap duplicate orders
    payment_status: Mapped[str] = mapped_column(default="pending")
    status: Mapped[str] = mapped_column(default="received")
    cancelled: Mapped[bool] = mapped_column(default=False)
    subtotal: Mapped[int]
    custom_total: Mapped[int]
    delivery_fee: Mapped[int]
    total: Mapped[int]
    referral_code: Mapped[str] = mapped_column(default="")
    discount: Mapped[int] = mapped_column(default=0)
    public_update: Mapped[str] = mapped_column(default="")
    internal_notes: Mapped[str] = mapped_column(default="")
    created_at: Mapped[datetime] = mapped_column(default=now)
    updated_at: Mapped[datetime] = mapped_column(default=now, onupdate=now)
    items: Mapped[list["OrderItem"]] = relationship(lazy="selectin", cascade="all, delete-orphan")
    payments: Mapped[list["Payment"]] = relationship(lazy="selectin", cascade="all, delete-orphan")


class OrderItem(Base):
    __tablename__ = "order_items"
    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id"))
    product_name: Mapped[str]  # snapshot, so later product edits don't rewrite history
    size: Mapped[str]
    custom_name: Mapped[str] = mapped_column(default="")
    custom_number: Mapped[str] = mapped_column(default="")
    custom_font: Mapped[str] = mapped_column(default="")
    quantity: Mapped[int]
    unit_price: Mapped[int]
    custom_fee: Mapped[int] = mapped_column(default=0)
    batch_id: Mapped[int | None] = mapped_column(default=None)
    product_id: Mapped[int | None] = mapped_column(default=None)

    @property
    def line_total(self):
        return (self.unit_price + self.custom_fee) * self.quantity


class Payment(Base):
    """One row per Korapay checkout attempt."""
    __tablename__ = "payments"
    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id"))
    reference: Mapped[str] = mapped_column(unique=True)
    status: Mapped[str] = mapped_column(default="pending")
    created_at: Mapped[datetime] = mapped_column(default=now)


NEW_COLUMNS = [("order_items", "batch_id", "INTEGER"), ("order_items", "product_id", "INTEGER"),
               ("orders", "checkout_key", "VARCHAR"), ("order_items", "custom_font", "VARCHAR NOT NULL DEFAULT ''"), ("products", "players", "VARCHAR NOT NULL DEFAULT ''"), ("orders", "referral_code", "VARCHAR NOT NULL DEFAULT ''"),
               ("orders", "discount", "INTEGER NOT NULL DEFAULT 0"), ("products", "kit", "VARCHAR NOT NULL DEFAULT 'Home'")]


def _missing_columns():
    have = inspect(engine)
    return [(table, column, kind) for table, column, kind in NEW_COLUMNS
            if have.has_table(table) and column not in [c["name"] for c in have.get_columns(table)]]


def _tidy_products(s):
    """Run once, when products gain a kit: sort old entries into the Country / Club structure."""
    for p in s.scalars(select(Product)):
        words = f"{p.name} {p.season}".lower()
        year = re.fullmatch(r"(19|20)\d\d", p.season.strip())
        p.kit = ("Retro" if p.category == "retro" or "retro" in words or (year and int(p.season) < 2020)
                 else "Away" if "away" in words else "Third" if "third" in words else "Home")
        if p.team.strip().lower() in ("", "club", "country", "nation", "national"):
            p.team = catalogue.find_in(p.name) or p.name
        p.team = catalogue.canonical(p.team)
        if p.category not in CATEGORIES or p.team in catalogue.COUNTRIES:
            p.category = "national" if p.team in catalogue.COUNTRIES else "club"


def init_db():
    if not POSTGRES and DB_PATH.exists() and DB_PATH.stat().st_size:
        check_database(DB_PATH)  # refuse to run on a damaged file rather than make it worse
        if _missing_columns():
            backup("before-upgrade")
    Base.metadata.create_all(engine)
    with Write.begin() as s:  # all or nothing
        connection = s.connection()
        have = inspect(connection)  # looked at under the write lock, so two starts can't both upgrade
        upgrades = [(t, c, k) for t, c, k in NEW_COLUMNS if c not in [x["name"] for x in have.get_columns(t)]]
        for table, column, kind in upgrades:
            s.execute(text(f"ALTER TABLE {table} ADD COLUMN {column} {kind}"))
        s.execute(text("CREATE UNIQUE INDEX IF NOT EXISTS one_order_per_checkout ON orders (checkout_key)"))
        if any(c == "kit" for _, c, _ in upgrades):
            _tidy_products(s)
    with Session() as s:
        settings.apply({row.key: row.value for row in s.scalars(select(Setting))})
    if not settings.seed_demo:
        return
    with Write.begin() as s:
        if s.scalar(select(func.count(Product.id))):
            return
        demo = [("Real Madrid", "club", "La Liga", 80000), ("Liverpool", "club", "Premier League", 85000),
                ("Barcelona", "club", "La Liga", 85000), ("Arsenal", "club", "Premier League", 80000),
                ("Nigeria", "national", "", 75000), ("France", "national", "", 75000)]
        for team, cat, league, price in demo:
            s.add(Product(name=f"{team} 24/25 Home Jersey (sample)", team=team, season="24/25", category=cat,
                          league=league, price=price))
