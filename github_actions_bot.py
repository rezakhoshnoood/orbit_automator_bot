"""Send due daily channel posts from GitHub Actions; no long-running server required."""
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent
CONFIG = ROOT / "schedule.json"
STATE = ROOT / "delivery_state.json"


def send_message(token: str, chat_id: str, text: str) -> None:
    payload = urllib.parse.urlencode({"chat_id": chat_id, "text": text}).encode()
    req = urllib.request.Request(
        f"https://api.telegram.org/bot{token}/sendMessage",
        data=payload,
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as response:
            result = json.loads(response.read())
    except urllib.error.HTTPError as exc:
        # Do not print the request URL: it contains the bot token.
        message = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"Telegram API HTTP {exc.code}: {message[:500]}") from None
    if not result.get("ok"):
        raise RuntimeError(f"Telegram API rejected a message: {result.get('description', 'unknown error')}")


def main() -> int:
    token = os.environ.get("BOT_TOKEN", "").strip()
    chat_id = os.environ.get("CHANNEL_ID", "").strip()
    if not token or not chat_id:
        print("Set BOT_TOKEN and CHANNEL_ID in GitHub Actions repository secrets.", file=sys.stderr)
        return 2
    config = json.loads(CONFIG.read_text(encoding="utf-8"))
    tz = ZoneInfo(config.get("timezone", "Asia/Tehran"))
    now = datetime.now(tz)
    today = now.date().isoformat()
    current_time = now.strftime("%H:%M")
    state = json.loads(STATE.read_text(encoding="utf-8")) if STATE.exists() else {}
    failures = 0
    for post in config.get("posts", []):
        post_id = str(post.get("id", "")).strip()
        send_at = str(post.get("time", ""))
        text = str(post.get("text", ""))
        if not post.get("enabled", True) or not post_id:
            continue
        try:
            datetime.strptime(send_at, "%H:%M")
        except ValueError:
            print(f"Skipping post {post_id}: time must be HH:MM.", file=sys.stderr)
            failures += 1
            continue
        if not text.strip() or len(text) > 4096:
            print(f"Skipping post {post_id}: text must contain 1–4096 characters.", file=sys.stderr)
            failures += 1
            continue
        # Runs every five minutes. If Actions starts late, send once later that day.
        if send_at > current_time or state.get(post_id) == today:
            continue
        try:
            send_message(token, chat_id, text)
            state[post_id] = today
            STATE.write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            print(f"Sent post {post_id} for {today} at local time {current_time} ({tz.key}).")
        except Exception as exc:
            failures += 1
            print(f"Delivery failed for post {post_id}: {exc}", file=sys.stderr)
    if failures:
        print(f"{failures} post(s) failed or had invalid configuration.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
