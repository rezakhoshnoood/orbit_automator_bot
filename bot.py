"""Telegram channel daily-post scheduler. Configure secrets in .env; never commit tokens."""
import logging
import os
import sqlite3
from datetime import time
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from dotenv import load_dotenv
from telegram import BotCommand, InlineKeyboardButton, InlineKeyboardMarkup, Update, WebAppInfo
from telegram.ext import (Application, CallbackQueryHandler, CommandHandler, ContextTypes,
                          MessageHandler, filters)

load_dotenv()
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger(__name__)
DB_PATH = os.getenv("DATABASE_PATH", "data/bot.sqlite3")
TOKEN = os.getenv("BOT_TOKEN", "").strip()
ADMIN_IDS = {int(x.strip()) for x in os.getenv("ADMIN_IDS", "").split(",") if x.strip().isdigit()}
TZ_NAME = os.getenv("TIMEZONE", "Asia/Tehran")
MINI_APP_URL = os.getenv("MINI_APP_URL", "").strip()


def db():
    os.makedirs(os.path.dirname(DB_PATH) or ".", exist_ok=True)
    con = sqlite3.connect(DB_PATH)
    con.row_factory = sqlite3.Row
    return con


def setup_db():
    with db() as c:
        c.execute("CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
        c.execute("CREATE TABLE IF NOT EXISTS templates (id INTEGER PRIMARY KEY AUTOINCREMENT, body TEXT NOT NULL)")
        c.execute("CREATE TABLE IF NOT EXISTS targets (id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT NOT NULL, chat_id TEXT NOT NULL UNIQUE)")
        c.execute("""CREATE TABLE IF NOT EXISTS schedules (
            id INTEGER PRIMARY KEY AUTOINCREMENT, template_id INTEGER NOT NULL,
            hhmm TEXT NOT NULL, enabled INTEGER NOT NULL DEFAULT 1, target_id INTEGER,
            FOREIGN KEY(template_id) REFERENCES templates(id) ON DELETE CASCADE,
            FOREIGN KEY(target_id) REFERENCES targets(id) ON DELETE SET NULL)""")
        columns = {row["name"] for row in c.execute("PRAGMA table_info(schedules)")}
        if "target_id" not in columns:
            c.execute("ALTER TABLE schedules ADD COLUMN target_id INTEGER")
        legacy = c.execute("SELECT value FROM settings WHERE key='channel_id'").fetchone()
        if legacy and legacy["value"]:
            c.execute("INSERT OR IGNORE INTO targets(title,chat_id) VALUES('کانال قبلی',?)", (legacy["value"],))
            target = c.execute("SELECT id FROM targets WHERE chat_id=?", (legacy["value"],)).fetchone()
            c.execute("UPDATE schedules SET target_id=? WHERE target_id IS NULL", (target["id"],))
        c.execute("PRAGMA foreign_keys=ON")


def setting(key, default=""):
    with db() as c:
        row = c.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
        return row["value"] if row else default


def put_setting(key, value):
    with db() as c:
        c.execute("INSERT INTO settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, value))


def is_admin(update):
    return bool(update.effective_user and update.effective_user.id in ADMIN_IDS)


def home_markup():
    rows = [
        [InlineKeyboardButton("🎯 مقصدهای ارسال", callback_data="targets"), InlineKeyboardButton("📝 الگوها / پرامپت‌ها", callback_data="templates")],
        [InlineKeyboardButton("⏰ زمان‌بندی‌ها", callback_data="schedules"), InlineKeyboardButton("📋 وضعیت", callback_data="status")],
    ]
    if MINI_APP_URL.startswith("https://"):
        rows.append([InlineKeyboardButton("🚀 مینی‌اپ مدیریت", web_app=WebAppInfo(url=MINI_APP_URL))])
    rows.append([InlineKeyboardButton("ℹ️ راهنما", callback_data="help")])
    return InlineKeyboardMarkup(rows)

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update):
        await update.effective_message.reply_text("این ربات خصوصی است و فقط مدیران مجاز می‌توانند از آن استفاده کنند.")
        return
    context.user_data.clear()
    await update.effective_message.reply_text("سلام! مقصد گروه/کانال، متن الگو و زمان انتشار را از منوی زیر مدیریت کنید.", reply_markup=home_markup())

async def menu(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    if not is_admin(update):
        await q.edit_message_text("دسترسی مجاز نیست.")
        return
    action = q.data
    if action in {"home", "targets", "templates", "schedules", "new_schedule"}:
        context.user_data.pop("awaiting", None)
    if action == "home":
        context.user_data.clear()
        await q.edit_message_text("منوی مدیریت:", reply_markup=home_markup())
    elif action == "targets":
        with db() as c: rows=c.execute("SELECT id,title,chat_id FROM targets ORDER BY id").fetchall()
        text="🎯 مقصدهای ثبت‌شده:\n" + ("\n".join(f"#{r['id']} · {r['title']}" for r in rows) or "هنوز مقصدی ثبت نشده است.")
        buttons=[[InlineKeyboardButton("➕ افزودن گروه/کانال",callback_data="add_target")]]
        buttons += [[InlineKeyboardButton(f"🗑 حذف مقصد #{r['id']}",callback_data=f"deltarget:{r['id']}")] for r in rows]
        buttons += [[InlineKeyboardButton("↩️ منوی اصلی",callback_data="home")]]
        await q.edit_message_text(text,reply_markup=InlineKeyboardMarkup(buttons))
    elif action == "add_target":
        context.user_data["awaiting"]="target"
        await q.edit_message_text("شناسه مقصد را بفرستید: @نام‌کانال عمومی یا شناسه عددی منفی گروه/کانال خصوصی. برای گرفتن شناسه گروه، ربات را به گروه اضافه و /chatid را بزنید. ابتدا ربات را مقصد ادمین کنید.",reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("↩️ بازگشت",callback_data="targets")]]))
    elif action == "channel":
        context.user_data["awaiting"] = "target"
        await q.edit_message_text("شناسه کانال را ارسال کنید (مثلاً @my_channel یا -1001234567890). ابتدا ربات را در کانال ادمین کنید.", reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("↩️ بازگشت", callback_data="targets")]]))
    elif action == "templates":
        with db() as c: rows = c.execute("SELECT id,body FROM templates ORDER BY id").fetchall()
        text = "📝 الگوهای ذخیره‌شده:\n" + ("\n\n".join(f"#{r['id']}: {r['body'][:180]}" for r in rows) if rows else "هنوز الگویی ندارید.")
        buttons = [[InlineKeyboardButton("➕ افزودن الگو", callback_data="add_template")]]
        buttons += [[InlineKeyboardButton(f"🗑 حذف الگوی #{r['id']}", callback_data=f"deltemplate:{r['id']}")] for r in rows]
        buttons += [[InlineKeyboardButton("↩️ بازگشت", callback_data="home")]]
        await q.edit_message_text(text, reply_markup=InlineKeyboardMarkup(buttons))
    elif action == "add_template":
        context.user_data["awaiting"] = "template"
        await q.edit_message_text("متن کامل الگو را در یک پیام ارسال کنید. برای لغو /cancel را بزنید.")
    elif action == "schedules":
        await show_schedules(q)
    elif action == "new_schedule":
        with db() as c: rows=c.execute("SELECT id,title FROM targets ORDER BY id").fetchall()
        if not rows:
            await q.edit_message_text("ابتدا در بخش مقصدهای ارسال، یک گروه یا کانال ثبت کنید.",reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("🎯 افزودن مقصد",callback_data="add_target")],[InlineKeyboardButton("↩️ بازگشت",callback_data="schedules")]])); return
        await q.edit_message_text("مقصد ارسال این زمان‌بندی را انتخاب کنید:",reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton(r["title"],callback_data=f"picktarget:{r['id']}")] for r in rows]+[[InlineKeyboardButton("↩️ بازگشت",callback_data="schedules")]]))
    elif action.startswith("picktarget:"):
        context.user_data["schedule_target"] = int(action.split(":")[1])
        with db() as c: rows=c.execute("SELECT id,body FROM templates ORDER BY id").fetchall()
        if not rows:
            await q.edit_message_text("ابتدا در بخش الگوها/پرامپت‌ها یک متن بسازید.",reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("📝 افزودن الگو",callback_data="add_template")],[InlineKeyboardButton("↩️ بازگشت",callback_data="schedules")]])); return
        await q.edit_message_text("الگوی پیام را انتخاب کنید:",reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton(f"#{r['id']} · {r['body'][:35]}",callback_data=f"picktemplate:{r['id']}")] for r in rows]+[[InlineKeyboardButton("↩️ بازگشت",callback_data="schedules")]]))
    elif action.startswith("picktemplate:"):
        context.user_data["schedule_template"] = int(action.split(":")[1])
        context.user_data["awaiting"] = "schedule_time"
        await q.edit_message_text("ساعت ارسال را به شکل 24 ساعته HH:MM بفرستید؛ مثلاً 09:30.")
    elif action.startswith("deltarget:"):
        target_id=int(action.split(":")[1])
        with db() as c:
            c.execute("DELETE FROM schedules WHERE target_id=?",(target_id,))
            c.execute("DELETE FROM targets WHERE id=?",(target_id,))
        await q.edit_message_text("مقصد و زمان‌بندی‌های وابسته حذف شدند.",reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("🎯 مقصدها",callback_data="targets")],[InlineKeyboardButton("🏠 منوی اصلی",callback_data="home")]]))
    elif action.startswith("deltemplate:"):
        tid = int(action.split(":")[1])
        with db() as c:
            c.execute("DELETE FROM schedules WHERE template_id=?", (tid,)); c.execute("DELETE FROM templates WHERE id=?", (tid,))
        await q.edit_message_text("الگو و زمان‌بندی‌های مرتبط حذف شدند.", reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("الگوها", callback_data="templates")], [InlineKeyboardButton("🏠 منوی اصلی", callback_data="home")]]))
    elif action.startswith("toggle:"):
        sid = int(action.split(":")[1])
        with db() as c: c.execute("UPDATE schedules SET enabled=1-enabled WHERE id=?", (sid,))
        await show_schedules(q)
    elif action.startswith("delschedule:"):
        with db() as c: c.execute("DELETE FROM schedules WHERE id=?", (int(action.split(":")[1]),))
        await show_schedules(q)
    elif action == "status":
        with db() as c:
            targets=c.execute("SELECT COUNT(*) n FROM targets").fetchone()["n"]
            templates=c.execute("SELECT COUNT(*) n FROM templates").fetchone()["n"]
            schedules=c.execute("SELECT COUNT(*) n FROM schedules WHERE enabled=1").fetchone()["n"]
        await q.edit_message_text(f"🎯 مقصدها: {targets}\n📝 الگوها: {templates}\n⏰ زمان‌بندی‌های فعال: {schedules}\nمنطقه زمانی: {TZ_NAME}\nمدیران مجاز: {len(ADMIN_IDS)}", reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("↩️ بازگشت", callback_data="home")]]))
    elif action == "help":
        await q.edit_message_text("راهنمای سریع:\n۱) مقصد گروه/کانال را در «مقصدهای ارسال» اضافه کنید.\n۲) متن آماده را در «الگوها / پرامپت‌ها» ثبت کنید.\n۳) «زمان‌بندی‌ها» را بزنید و مقصد، الگو و ساعت روزانه را انتخاب کنید.\n۴) در گروه خصوصی برای گرفتن شناسه، ربات را اضافه کنید و /chatid بزنید.\n۵) ربات باید در مقصد عضو و مجاز به ارسال باشد.\nبرای تست فوری از /test استفاده کنید.", reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("↩️ بازگشت", callback_data="home")]]))

async def show_schedules(q):
    with db() as c: rows=c.execute("SELECT s.id,s.hhmm,s.enabled,t.body,COALESCE(g.title,'مقصد حذف‌شده') AS target FROM schedules s JOIN templates t ON t.id=s.template_id LEFT JOIN targets g ON g.id=s.target_id ORDER BY s.hhmm").fetchall()
    txt="⏰ زمان‌بندی‌ها:\n" + ("\n".join(f"#{r['id']} · {r['hhmm']} · {r['target']} · {'فعال' if r['enabled'] else 'متوقف'} · {r['body'][:45]}" for r in rows) or "هنوز زمان‌بندی‌ای ثبت نشده است.")
    kb=[[InlineKeyboardButton(("⏸ " if r['enabled'] else "▶️ ")+f"#{r['id']}",callback_data=f"toggle:{r['id']}"),InlineKeyboardButton("🗑",callback_data=f"delschedule:{r['id']}")] for r in rows]
    kb += [[InlineKeyboardButton("➕ جدید",callback_data="new_schedule")],[InlineKeyboardButton("↩️ بازگشت",callback_data="home")]]
    await q.edit_message_text(txt,reply_markup=InlineKeyboardMarkup(kb))

async def text_input(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update): return
    mode=context.user_data.get("awaiting")
    if not mode: return
    value=update.effective_message.text or ""
    if mode == "target":
        chat_id=value.strip()
        if not chat_id.startswith("@") and not chat_id.lstrip("-").isdigit():
            await update.effective_message.reply_text("شناسه نامعتبر است؛ @نام‌کانال یا شناسه عددی منفی گروه/کانال را بفرستید."); return
        try:
            with db() as c: c.execute("INSERT INTO targets(title,chat_id) VALUES(?,?)",(chat_id,chat_id))
        except sqlite3.IntegrityError:
            await update.effective_message.reply_text("این مقصد قبلاً ثبت شده است."); return
        context.user_data.pop("awaiting",None)
        await update.effective_message.reply_text("مقصد ثبت شد. برای گروه خصوصی، ربات باید عضو گروه باشد.",reply_markup=home_markup())
    elif mode == "channel":
        if not value.startswith("@") and not value.lstrip("-").isdigit():
            await update.effective_message.reply_text("شناسه نامعتبر است؛ @نام‌کانال یا عدد شناسه را بفرستید."); return
        put_setting("channel_id",value.strip()); context.user_data.pop("awaiting",None)
        await update.effective_message.reply_text("کانال ذخیره شد.",reply_markup=home_markup())
    elif mode == "template":
        if not value.strip(): await update.effective_message.reply_text("متن خالی قابل ذخیره نیست."); return
        if len(value) > 4096: await update.effective_message.reply_text("حداکثر طول هر پیام تلگرام ۴۰۹۶ نویسه است؛ متن را کوتاه‌تر کنید."); return
        with db() as c: c.execute("INSERT INTO templates(body) VALUES(?)",(value,))
        context.user_data.pop("awaiting",None)
        await update.effective_message.reply_text("الگو ذخیره شد.",reply_markup=home_markup())
    elif mode == "schedule_time":
        try:
            hh,mm=map(int,value.split(":")); t=time(hh,mm)
        except (ValueError,TypeError):
            await update.effective_message.reply_text("فرمت ساعت باید HH:MM باشد؛ مثلاً 09:30."); return
        tid=context.user_data.get("schedule_template")
        target_id=context.user_data.get("schedule_target")
        if not tid or not target_id:
            context.user_data.clear()
            await update.effective_message.reply_text("اطلاعات زمان‌بندی ناقص بود؛ دوباره از منو شروع کنید.",reply_markup=home_markup()); return
        with db() as c:
            cur=c.execute("INSERT INTO schedules(template_id,hhmm,target_id) VALUES(?,?,?)",(tid,t.strftime("%H:%M"),target_id))
            sid=cur.lastrowid
        tz=ZoneInfo(TZ_NAME)
        context.job_queue.run_daily(send_scheduled,time=time(t.hour,t.minute,tzinfo=tz),data=sid,name=f"schedule-{sid}")
        context.user_data.pop("awaiting",None); context.user_data.pop("schedule_template",None); context.user_data.pop("schedule_target",None)
        await update.effective_message.reply_text(f"زمان‌بندی روزانه برای {t.strftime('%H:%M')} ثبت شد.",reply_markup=home_markup())

async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update):
        await update.effective_message.reply_text("این ربات خصوصی است و فقط مدیران مجاز می‌توانند از آن استفاده کنند.")
        return
    await update.effective_message.reply_text(
        "راهنمای فرمان‌ها:\n"
        "/start یا /menu — نمایش منوی مدیریت\n"
        "/test — ارسال فوری اولین الگو به اولین مقصد\n"
        "/chatid — گرفتن شناسه گروهی که بات در آن است\n"
        "/cancel — لغو ورودی در حال انجام\n"
        "/help — نمایش همین راهنما\n\n"
        "برای افزودن مقصد، متن الگو و زمان‌بندی از دکمه‌های منوی اصلی استفاده کنید.",
        reply_markup=home_markup(),
    )

async def cancel(update, context):
    context.user_data.clear(); await update.effective_message.reply_text("لغو شد.",reply_markup=home_markup())

async def send_scheduled(context: ContextTypes.DEFAULT_TYPE):
    sid=context.job.data
    with db() as c:
        row=c.execute("SELECT s.enabled,t.body,COALESCE(g.chat_id,?) AS chat_id FROM schedules s JOIN templates t ON t.id=s.template_id LEFT JOIN targets g ON g.id=s.target_id WHERE s.id=?",(setting("channel_id"),sid)).fetchone()
    if row and row["enabled"] and row["chat_id"]:
        try: await context.bot.send_message(chat_id=row["chat_id"],text=row["body"])
        except Exception: log.exception("Scheduled delivery failed for schedule %s",sid)

async def chat_id_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update):
        await update.effective_message.reply_text("فقط مدیر مجاز است.")
        return
    await update.effective_message.reply_text(f"شناسه این گروه/گفتگو:\n{update.effective_chat.id}\nاین عدد را در منوی مقصدهای ارسال ثبت کنید.")

async def test_send(update, context):
    if not is_admin(update): return
    with db() as c:
        target=c.execute("SELECT chat_id FROM targets ORDER BY id LIMIT 1").fetchone()
        row=c.execute("SELECT body FROM templates ORDER BY id LIMIT 1").fetchone()
    if not target: await update.effective_message.reply_text("ابتدا از منوی مقصدها گروه یا کانال اضافه کنید."); return
    if not row: await update.effective_message.reply_text("ابتدا یک الگو بسازید."); return
    try:
        await context.bot.send_message(chat_id=target["chat_id"],text=row["body"])
        await update.effective_message.reply_text("✅ پیام آزمایشی ارسال شد.")
    except Exception as e:
        log.exception("Test send failed")
        await update.effective_message.reply_text(f"ارسال ناموفق بود: {str(e)[:250]}\nمجوز ادمین و شناسه کانال را بررسی کنید.")

async def sync_schedule_jobs(context: ContextTypes.DEFAULT_TYPE):
    """Reconcile jobs with SQLite so Mini App changes take effect without restarting the bot."""
    with db() as c:
        rows = c.execute("SELECT id,hhmm FROM schedules WHERE enabled=1").fetchall()
    active = {int(row["id"]): row["hhmm"] for row in rows}
    queue = context.job_queue
    for job in queue.jobs():
        if job.name and job.name.startswith("schedule-"):
            try: sid = int(job.name.split("-", 1)[1])
            except ValueError: continue
            if sid not in active:
                job.schedule_removal()
    try: tz = ZoneInfo(TZ_NAME)
    except ZoneInfoNotFoundError: log.error("Unknown TIMEZONE: %s", TZ_NAME); return
    for sid, hhmm in active.items():
        if queue.get_jobs_by_name(f"schedule-{sid}"): continue
        h, m = map(int, hhmm.split(":"))
        queue.run_daily(send_scheduled, time=time(h, m, tzinfo=tz), data=sid, name=f"schedule-{sid}")

async def post_init(app: Application):
    await app.bot.set_my_commands([
        BotCommand("start", "شروع و نمایش منوی بات"),
        BotCommand("menu", "باز کردن منوی مدیریت"),
        BotCommand("test", "ارسال آزمایشی اولین الگو"),
        BotCommand("cancel", "لغو عملیات جاری"),
        BotCommand("help", "راهنما و فهرست فرمان‌ها"),
        BotCommand("chatid", "نمایش شناسه گروه/گفتگوی فعلی"),
    ])
    try: ZoneInfo(TZ_NAME)
    except ZoneInfoNotFoundError: raise RuntimeError(f"Unknown TIMEZONE: {TZ_NAME}")
    await sync_schedule_jobs(type("JobContext", (), {"job_queue": app.job_queue})())
    app.job_queue.run_repeating(sync_schedule_jobs, interval=30, first=30, name="schedule-sync")

def main():
    if not TOKEN: raise SystemExit("BOT_TOKEN is required in .env")
    if not ADMIN_IDS: raise SystemExit("Set ADMIN_IDS to your Telegram numeric user ID(s) in .env")
    setup_db()
    app=Application.builder().token(TOKEN).post_init(post_init).build()
    app.add_handler(CommandHandler("start",start)); app.add_handler(CommandHandler("menu",start))
    app.add_handler(CommandHandler("cancel",cancel)); app.add_handler(CommandHandler("test",test_send))
    app.add_handler(CommandHandler("help",help_command)); app.add_handler(CommandHandler("chatid",chat_id_command))
    app.add_handler(CallbackQueryHandler(menu)); app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND,text_input))
    app.run_polling(allowed_updates=Update.ALL_TYPES)

if __name__ == "__main__": main()
