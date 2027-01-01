import json
import os
import secrets
from pathlib import Path


class Settings:
    def __init__(self):
        env = os.environ.get
        self.base_url = (env("BASE_URL") or env("RENDER_EXTERNAL_URL") or "http://localhost:8000").rstrip("/")
        self.data_dir = Path(env("DATA_DIR", "data"))
        # Postgres (e.g. Neon) when set; otherwise a SQLite file in data_dir
        self.database_url = env("DATABASE_URL", "").strip()
        if env("RENDER") and not self.database_url and not env("DATA_DIR"):
            raise RuntimeError("Set DATABASE_URL. Without it, Render erases every order on restart.")
        self.secret_key = env("SECRET_KEY") or secrets.token_hex(32)
        self.admin_username = env("ADMIN_USERNAME", "admin")
        self.admin_password = env("ADMIN_PASSWORD", "")
        if len(self.admin_password) < 10:
            self.admin_password = ""  # empty = admin login disabled
        self.korapay_secret = env("KORAPAY_SECRET_KEY", "")
        self.korapay_api = env("KORAPAY_API", "https://api.korapay.com/merchant/api/v1")
        self.bank_name = env("BANK_NAME", "")
        self.bank_account_name = env("BANK_ACCOUNT_NAME", "")
        self.bank_account_number = env("BANK_ACCOUNT_NUMBER", "")
        self.delivery_fee = int(env("DELIVERY_FEE", "0"))
        self.custom_fee = int(env("CUSTOM_FEE", "0"))
        self.instagram = env("INSTAGRAM_URL", "")
        self.tiktok = env("TIKTOK_URL", "")
        self.snapchat = env("SNAPCHAT_URL", "")
        self.telegram = env("TELEGRAM_URL", "")
        self.places = ""
        self.news_sources = "bbc,sky,espn"
        self.contact = env("CONTACT_PHONE", "")
        self.seed_demo = env("SEED_DEMO", "") == "1"

        self.size_chart = {}
        self.badges = {}  # team slug -> uploaded badge filename
        self.policy = ""
        for key in self.PHOTOS:
            setattr(self, key, "")

    MONEY = ("delivery_fee", "custom_fee")
    TEXT = ("bank_name", "bank_account_name", "bank_account_number", "contact")
    LONG = ("policy", "places", "news_sources")
    LINKS = ("instagram", "snapchat", "telegram", "tiktok")
    PROFILE = {"instagram": "https://instagram.com/", "snapchat": "https://www.snapchat.com/add/",
               "telegram": "https://t.me/", "tiktok": "https://www.tiktok.com/@"}
    PHOTOS = ("home_hero", "photo_club", "photo_national", "photo_retro", "photo_league")

    def apply(self, saved: dict):
        """Values saved in Admin > Settings override the environment."""
        for key, value in saved.items():
            if key in self.MONEY:
                setattr(self, key, int(value))
            elif key in self.TEXT + self.LINKS + self.PHOTOS + self.LONG:
                setattr(self, key, value)
            elif key.startswith("badge:"):
                self.badges[key[6:]] = value
            elif key == "size_chart":
                self.size_chart = json.loads(value)

    @property
    def payment_methods(self):
        methods = {}
        if self.korapay_secret:
            methods["online"] = "Card or bank transfer (confirms itself)"
        elif self.bank_account_number:  # checking transfers by hand is only needed without Korapay
            methods["transfer"] = "Bank transfer"
        methods["cash"] = "Cash, confirmed by an agent"
        return methods


settings = Settings()
