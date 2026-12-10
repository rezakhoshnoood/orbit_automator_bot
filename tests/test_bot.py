import asyncio
import sqlite3
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import bot


class FakeBot:
    def __init__(self):
        self.sent = []

    async def send_message(self, **kwargs):
        self.sent.append(kwargs)


class FakeAIClient:
    def __init__(self, *args, **kwargs):
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False

    async def post(self, url, headers, json):
        if not url.endswith("/chat/completions") or headers.get("Authorization") != "Bearer test-secret":
            raise AssertionError("AI request configuration is incorrect")
        return SimpleNamespace(
            raise_for_status=lambda: None,
            json=lambda: {"choices": [{"message": {"content": "خروجی آزمایشی"}}]},
        )


class BotDatabaseTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.old_db = bot.DB_PATH
        bot.DB_PATH = str(Path(self.temp.name) / "bot.sqlite3")
        bot.setup_db()

    def tearDown(self):
        bot.DB_PATH = self.old_db
        self.temp.cleanup()

    def test_legacy_channel_and_schedule_migrate(self):
        legacy_path = str(Path(self.temp.name) / "legacy.sqlite3")
        with sqlite3.connect(legacy_path) as con:
            con.execute("CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
            con.execute("CREATE TABLE templates (id INTEGER PRIMARY KEY AUTOINCREMENT, body TEXT NOT NULL)")
            con.execute("CREATE TABLE schedules (id INTEGER PRIMARY KEY AUTOINCREMENT, template_id INTEGER NOT NULL, hhmm TEXT NOT NULL, enabled INTEGER NOT NULL DEFAULT 1)")
            con.execute("INSERT INTO settings VALUES('channel_id','@old_channel')")
            con.execute("INSERT INTO templates(body) VALUES('hello')")
            con.execute("INSERT INTO schedules(template_id,hhmm) VALUES(1,'09:00')")
        bot.DB_PATH = legacy_path
        bot.setup_db()
        with bot.db() as con:
            target = con.execute("SELECT id,chat_id FROM targets").fetchone()
            schedule = con.execute("SELECT target_id FROM schedules").fetchone()
        self.assertEqual(target["chat_id"], "@old_channel")
        self.assertEqual(schedule["target_id"], target["id"])

    def test_scheduled_message_routes_to_selected_target(self):
        with bot.db() as con:
            template_id = con.execute("INSERT INTO templates(body,kind) VALUES('daily text','text')").lastrowid
            target_id = con.execute("INSERT INTO targets(title,chat_id) VALUES('group','-10055')").lastrowid
            schedule_id = con.execute("INSERT INTO schedules(template_id,hhmm,target_id) VALUES(?,?,?)", (template_id, "09:00", target_id)).lastrowid
        fake = FakeBot()
        asyncio.run(bot.send_scheduled(SimpleNamespace(job=SimpleNamespace(data=schedule_id), bot=fake)))
        self.assertEqual(fake.sent, [{"chat_id": "-10055", "text": "daily text"}])

    def test_prompt_generates_text_through_compatible_api(self):
        with patch.object(bot, "AI_API_KEY", "test-secret"), patch.object(bot.httpx, "AsyncClient", FakeAIClient):
            result = asyncio.run(bot.generate_post("یک متن کوتاه بنویس"))
        self.assertEqual(result, "خروجی آزمایشی")

    def test_prompt_schedule_generates_then_sends(self):
        with bot.db() as con:
            template_id = con.execute("INSERT INTO templates(body,kind) VALUES('یک پیام فارسی بساز','prompt')").lastrowid
            target_id = con.execute("INSERT INTO targets(title,chat_id) VALUES('channel','@demo')").lastrowid
            schedule_id = con.execute("INSERT INTO schedules(template_id,hhmm,target_id) VALUES(?,?,?)", (template_id, "09:00", target_id)).lastrowid
        fake = FakeBot()
        with patch.object(bot, "AI_API_KEY", "test-secret"), patch.object(bot.httpx, "AsyncClient", FakeAIClient):
            asyncio.run(bot.send_scheduled(SimpleNamespace(job=SimpleNamespace(data=schedule_id), bot=fake)))
        self.assertEqual(fake.sent, [{"chat_id": "@demo", "text": "خروجی آزمایشی"}])


if __name__ == "__main__":
    unittest.main()
