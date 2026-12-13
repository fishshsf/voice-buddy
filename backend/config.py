import logging
import os
import sqlite3
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path

import win32crypt

ROOT = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[1]))
MODELS = (
    Path(sys.executable).parent.parent / "models"
    if getattr(sys, "frozen", False)
    else ROOT / "models"
)
HOME = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "XiaoPeng"
LOG = logging.getLogger("xiaopeng")
DEFAULTS = {"listen": False, "speak": True, "screenshots": False, "wake": "小鹏小鹏"}


def setup_log(home=HOME):
    (home / "logs").mkdir(parents=True, exist_ok=True)
    handler = RotatingFileHandler(
        home / "logs" / "assistant.log", maxBytes=1024 * 1024, backupCount=5, encoding="utf-8"
    )
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    LOG.setLevel(logging.INFO)
    LOG.addHandler(handler)
    LOG.propagate = False


class Store:
    def __init__(self, directory=HOME):
        directory.mkdir(parents=True, exist_ok=True)
        self.secret = directory / "model.dpapi"
        self.db = sqlite3.connect(directory / "assistant.sqlite3")
        self.db.execute("CREATE TABLE IF NOT EXISTS settings (k TEXT PRIMARY KEY, v TEXT)")
        self.db.commit()

    def get(self, key, default=""):
        row = self.db.execute("SELECT v FROM settings WHERE k=?", (key,)).fetchone()
        return row[0] if row else default

    def put(self, key, value):
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO settings VALUES (?,?)", (key, str(value)))

    def settings(self):
        return {
            k: self.get(k, v) if isinstance(v, str) else self.get(k, str(v)) == "True"
            for k, v in DEFAULTS.items()
        }

    def save_key(self, value):
        value = value.strip()
        if not value:
            self.secret.unlink(missing_ok=True)
            return
        if len(value) < 12 or not value.isascii() or any(c.isspace() for c in value):
            raise ValueError("密钥格式不正确")
        tmp = self.secret.with_suffix(".tmp")
        tmp.write_bytes(
            win32crypt.CryptProtectData(value.encode(), "XiaoPeng", None, None, None, 1)
        )
        tmp.replace(self.secret)

    def key(self):
        if self.secret.exists():
            try:
                return win32crypt.CryptUnprotectData(self.secret.read_bytes(), None, None, None, 1)[
                    1
                ].decode()
            except Exception:
                LOG.warning("key.decrypt_failed")
        return os.environ.get("DEEPSEEK_API_KEY", "")
