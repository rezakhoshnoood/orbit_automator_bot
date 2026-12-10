"""Telegram Mini App API with Telegram initData verification."""
import hashlib
import hmac
import json
import os
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import parse_qsl
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()
ADMIN_IDS = {int(x) for x in os.getenv("ADMIN_IDS", "").split(",") if x.strip().isdigit()}
DB_PATH = os.getenv("DATABASE_PATH", "data/bot.sqlite3")
TIMEZONE = os.getenv("TIMEZONE", "Asia/Tehran")
ROOT = Path(__file__).parent
app = FastAPI(title="Orbit Telegram Mini App")
app.mount("/static", StaticFiles(directory=ROOT / "static"), name="static")


@contextmanager
def connect():
    os.makedirs(os.path.dirname(DB_PATH) or ".", exist_ok=True)
    con = sqlite3.connect(DB_PATH, timeout=15)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys=ON")
    try:
        yield con
        con.commit()
    except Exception:
        con.rollback()
        raise
    finally:
        con.close()


def verify_init_data(raw: str):
    if not BOT_TOKEN or not raw:
        raise HTTPException(401, "مینی‌اپ را از داخل تلگرام باز کنید.")
    try:
        values = dict(parse_qsl(raw, keep_blank_values=True, strict_parsing=True))
        supplied_hash = values.pop("hash")
        auth_date = int(values["auth_date"])
        user = json.loads(values["user"])
    except (ValueError, KeyError, TypeError, json.JSONDecodeError):
        raise HTTPException(401, "اطلاعات ورود تلگرام معتبر نیست.")
    check = "\n".join(f"{k}={v}" for k, v in sorted(values.items()))
    secret = hmac.new(b"WebAppData", BOT_TOKEN.encode(), hashlib.sha256).digest()
    expected = hmac.new(secret, check.encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, supplied_hash) or time.time() - auth_date > 86400 or auth_date > time.time() + 60:
        raise HTTPException(401, "نشست تلگرام نامعتبر یا منقضی شده است؛ مینی‌اپ را دوباره باز کنید.")
    if int(user.get("id", 0)) not in ADMIN_IDS:
        raise HTTPException(403, "این حساب اجازه مدیریت بات را ندارد.")
    return user


def admin(x_telegram_init_data: str = Header(default="")):
    return verify_init_data(x_telegram_init_data)


class Body(BaseModel):
    body: str

class Channel(BaseModel):
    channel_id: str

class Schedule(BaseModel):
    template_id: int
    hhmm: str

class Toggle(BaseModel):
    enabled: bool


@app.get("/")
def index():
    return FileResponse(ROOT / "static" / "index.html")

@app.get("/api/state")
def state(_user=Depends(admin)):
    with connect() as c:
        channel = c.execute("SELECT value FROM settings WHERE key='channel_id'").fetchone()
        templates = c.execute("SELECT id,body FROM templates ORDER BY id DESC").fetchall()
        schedules = c.execute("SELECT s.id,s.template_id,s.hhmm,s.enabled,t.body FROM schedules s JOIN templates t ON t.id=s.template_id ORDER BY s.hhmm").fetchall()
    return {"channel_id": channel["value"] if channel else "", "timezone": TIMEZONE,
            "templates": [dict(x) for x in templates], "schedules": [dict(x) for x in schedules]}

@app.put("/api/channel")
def set_channel(data: Channel, _user=Depends(admin)):
    value = data.channel_id.strip()
    if not (value.startswith("@") or value.lstrip("-").isdigit()):
        raise HTTPException(400, "شناسه کانال باید @نام‌کانال یا شناسه عددی باشد.")
    with connect() as c:
        c.execute("INSERT INTO settings(key,value) VALUES('channel_id',?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (value,))
    return {"ok": True}

@app.post("/api/templates")
def add_template(data: Body, _user=Depends(admin)):
    text = data.body.strip()
    if not text or len(text) > 4096:
        raise HTTPException(400, "متن الگو باید بین ۱ تا ۴۰۹۶ نویسه باشد.")
    with connect() as c:
        cur = c.execute("INSERT INTO templates(body) VALUES(?)", (text,))
    return {"id": cur.lastrowid}

@app.delete("/api/templates/{template_id}")
def delete_template(template_id: int, _user=Depends(admin)):
    with connect() as c:
        c.execute("DELETE FROM schedules WHERE template_id=?", (template_id,))
        cur = c.execute("DELETE FROM templates WHERE id=?", (template_id,))
        if not cur.rowcount: raise HTTPException(404, "الگو پیدا نشد.")
    return {"ok": True}

@app.post("/api/schedules")
def add_schedule(data: Schedule, _user=Depends(admin)):
    try:
        hh, mm = map(int, data.hhmm.split(":"))
        if not (0 <= hh <= 23 and 0 <= mm <= 59): raise ValueError
        ZoneInfo(TIMEZONE)
    except (ValueError, ZoneInfoNotFoundError):
        raise HTTPException(400, "ساعت باید در قالب HH:MM باشد و منطقه زمانی معتبر باشد.")
    with connect() as c:
        if not c.execute("SELECT 1 FROM templates WHERE id=?", (data.template_id,)).fetchone():
            raise HTTPException(404, "الگو پیدا نشد.")
        cur = c.execute("INSERT INTO schedules(template_id,hhmm) VALUES(?,?)", (data.template_id, f"{hh:02}:{mm:02}"))
    return {"id": cur.lastrowid}

@app.patch("/api/schedules/{schedule_id}")
def toggle_schedule(schedule_id: int, data: Toggle, _user=Depends(admin)):
    with connect() as c:
        cur = c.execute("UPDATE schedules SET enabled=? WHERE id=?", (int(data.enabled), schedule_id))
        if not cur.rowcount: raise HTTPException(404, "زمان‌بندی پیدا نشد.")
    return {"ok": True}

@app.delete("/api/schedules/{schedule_id}")
def delete_schedule(schedule_id: int, _user=Depends(admin)):
    with connect() as c:
        cur = c.execute("DELETE FROM schedules WHERE id=?", (schedule_id,))
        if not cur.rowcount: raise HTTPException(404, "زمان‌بندی پیدا نشد.")
    return {"ok": True}
