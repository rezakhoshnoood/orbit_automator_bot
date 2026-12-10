import hashlib
import hmac
import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlencode

from fastapi.testclient import TestClient
from miniapp import server


class MiniAppAuthTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db_path = str(Path(self.temp.name) / "miniapp.sqlite3")
        self.token_patch = patch.object(server, "BOT_TOKEN", "test-bot-token")
        self.admin_patch = patch.object(server, "ADMIN_IDS", {12345})
        self.path_patch = patch.object(server, "DB_PATH", self.db_path)
        self.token_patch.start(); self.admin_patch.start(); self.path_patch.start()
        with server.connect() as con:
            con.execute("CREATE TABLE settings (key TEXT PRIMARY KEY,value TEXT NOT NULL)")
            con.execute("CREATE TABLE templates (id INTEGER PRIMARY KEY AUTOINCREMENT,body TEXT NOT NULL,kind TEXT NOT NULL DEFAULT 'text')")
            con.execute("CREATE TABLE targets (id INTEGER PRIMARY KEY AUTOINCREMENT,title TEXT NOT NULL,chat_id TEXT NOT NULL UNIQUE)")
            con.execute("CREATE TABLE schedules (id INTEGER PRIMARY KEY AUTOINCREMENT,template_id INTEGER NOT NULL,hhmm TEXT NOT NULL,enabled INTEGER NOT NULL DEFAULT 1,target_id INTEGER)")
        self.client = TestClient(server.app)

    def tearDown(self):
        self.path_patch.stop(); self.admin_patch.stop(); self.token_patch.stop()
        self.temp.cleanup()

    def signed_init_data(self, user_id=12345):
        fields = {
            "auth_date": str(int(time.time())),
            "user": json.dumps({"id": user_id, "first_name": "Test"}, separators=(",", ":")),
        }
        check = "\n".join(f"{key}={value}" for key, value in sorted(fields.items()))
        secret = hmac.new(b"WebAppData", b"test-bot-token", hashlib.sha256).digest()
        fields["hash"] = hmac.new(secret, check.encode(), hashlib.sha256).hexdigest()
        return urlencode(fields)

    def test_rejects_requests_without_telegram_signature(self):
        self.assertEqual(self.client.get("/api/state").status_code, 401)

    def test_signed_admin_can_create_template(self):
        headers = {"X-Telegram-Init-Data": self.signed_init_data()}
        response = self.client.post("/api/templates", headers=headers, json={"body": "متن آزمایشی"})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(self.client.get("/api/state", headers=headers).json()["templates"][0]["body"], "متن آزمایشی")

    def test_non_admin_is_rejected(self):
        headers = {"X-Telegram-Init-Data": self.signed_init_data(user_id=999)}
        self.assertEqual(self.client.get("/api/state", headers=headers).status_code, 403)


if __name__ == "__main__":
    unittest.main()
