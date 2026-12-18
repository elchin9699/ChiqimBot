import html
import logging
import sqlite3
from datetime import datetime, timedelta, timezone

from telegram import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    ReplyKeyboardMarkup,
    Update,
)
from telegram.constants import ParseMode
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

# ====== SOZLAMALAR ======
TOKEN = "9209687842:AAG-TFklTb6oUkIiKz7txt-kgaptFfvediE"
DB_FILE = "chiqimlar.db"
TZ = timezone(timedelta(hours=5))  # Toshkent vaqti (UTC+5)
# ========================

logging.basicConfig(
    format="%(asctime)s - %(levelname)s - %(message)s", level=logging.INFO
)

# ---------- Menyu tugmalari ----------
BTN_ADD = "➕ Chiqim qo'shish"
BTN_TODAY = "📅 Bugun"
BTN_WEEK = "📆 Hafta"
BTN_MONTH = "🗓 Oy"
BTN_TOTAL = "💰 Umumiy chiqim"
BTN_LIST = "🧾 Oxirgi yozuvlar"
BTN_HELP = "ℹ️ Yordam"

MENU = ReplyKeyboardMarkup(
    [
        [BTN_ADD],
        [BTN_TODAY, BTN_WEEK, BTN_MONTH],
        [BTN_TOTAL, BTN_LIST],
        [BTN_HELP],
    ],
    resize_keyboard=True,
)


# ---------- Ma'lumotlar bazasi ----------
def db():
    return sqlite3.connect(DB_FILE)


def init_db():
    with db() as con:
        con.execute(
            """
            CREATE TABLE IF NOT EXISTS expenses (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                amount REAL NOT NULL,
                note TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
            """
        )


def add_expense(user_id: int, amount: float, note: str):
    now = datetime.now(TZ).strftime("%Y-%m-%d %H:%M:%S")
    with db() as con:
        cur = con.execute(
            "INSERT INTO expenses (user_id, amount, note, created_at) VALUES (?, ?, ?, ?)",
            (user_id, amount, note, now),
        )
        return cur.lastrowid


def get_expenses(user_id: int, start: str):
    with db() as con:
        return con.execute(
            "SELECT id, amount, note, created_at FROM expenses "
            "WHERE user_id = ? AND created_at >= ? ORDER BY created_at",
            (user_id, start),
        ).fetchall()


def get_sum(user_id: int, start: str | None = None):
    """(jami summa, yozuvlar soni) qaytaradi."""
    with db() as con:
        if start:
            return con.execute(
                "SELECT COALESCE(SUM(amount), 0), COUNT(*) FROM expenses "
                "WHERE user_id = ? AND created_at >= ?",
                (user_id, start),
            ).fetchone()
        return con.execute(
            "SELECT COALESCE(SUM(amount), 0), COUNT(*) FROM expenses WHERE user_id = ?",
            (user_id,),
        ).fetchone()


def get_last(user_id: int, limit: int = 10):
    with db() as con:
        return con.execute(
            "SELECT id, amount, note, created_at FROM expenses "
            "WHERE user_id = ? ORDER BY id DESC LIMIT ?",
            (user_id, limit),
        ).fetchall()


def delete_expense(user_id: int, exp_id: int) -> bool:
    with db() as con:
        cur = con.execute(
            "DELETE FROM expenses WHERE id = ? AND user_id = ?", (exp_id, user_id)
        )
        return cur.rowcount > 0


# ---------- Yordamchi funksiyalar ----------
def fmt(n: float) -> str:
    return f"{n:,.0f}".replace(",", " ")


def parse_expense(text: str):
    """'25000 taksi', 'taksi 25000', '15k tushlik' kabi matnlarni tahlil qiladi."""
    words = text.strip().split()
    for i, w in enumerate(words):
        token = w.lower().replace(",", ".")
        mult = 1
        if token.endswith("k"):
            mult = 1000
            token = token[:-1]
        try:
            amount = float(token) * mult
        except ValueError:
            continue
        if amount <= 0:
            return None
        note = " ".join(words[:i] + words[i + 1 :]).strip() or "Boshqa"
        return amount, note
    return None


def period_start(kind: str) -> str:
    now = datetime.now(TZ)
    if kind == "bugun":
        d = now.replace(hour=0, minute=0, second=0, microsecond=0)
    elif kind == "hafta":
        d = (now - timedelta(days=now.weekday())).replace(
            hour=0, minute=0, second=0, microsecond=0
        )
    else:  # oy
        d = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    return d.strftime("%Y-%m-%d %H:%M:%S")


def build_list(user_id: int):
    """Oxirgi yozuvlar matni va har biri uchun o'chirish tugmalarini tayyorlaydi."""
    rows = get_last(user_id)
    if not rows:
        return "Hali yozuv yo'q.", None
    lines = ["🧾 <b>Oxirgi yozuvlar:</b>\n"]
    buttons = []
    for exp_id, amount, note, created in rows:
        lines.append(f"{created[5:16]} | {fmt(amount)} - {html.escape(note)}")
        label = f"🗑 {fmt(amount)} - {note[:15]}"
        buttons.append([InlineKeyboardButton(label, callback_data=f"del:{exp_id}")])
    lines.append("\nO'chirish uchun tugmani bosing 👇")
    return "\n".join(lines), InlineKeyboardMarkup(buttons)


# ---------- Buyruqlar va tugmalar ----------
HELP_TEXT = (
    "💰 <b>Chiqimlar boti</b>\n\n"
    "Chiqim qo'shish uchun shunchaki yozing:\n"
    "<code>25000 taksi</code>\n"
    "<code>tushlik 40000</code>\n"
    "<code>15k non</code> (k = ming)\n\n"
    "Pastdagi menyu tugmalaridan ham foydalanishingiz mumkin:\n"
    "• <b>Bugun / Hafta / Oy</b> - davr bo'yicha chiqimlar\n"
    "• <b>Umumiy chiqim</b> - barcha chiqimlar yig'indisi\n"
    "• <b>Oxirgi yozuvlar</b> - ro'yxat va o'chirish"
)


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        HELP_TEXT, parse_mode=ParseMode.HTML, reply_markup=MENU
    )


async def ask_add(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "Summa va izohni yozing, masalan:\n"
        "<code>25000 taksi</code>\n"
        "<code>tushlik 40000</code>",
        parse_mode=ParseMode.HTML,
        reply_markup=MENU,
    )


async def report(update: Update, kind: str, title: str):
    rows = get_expenses(update.effective_user.id, period_start(kind))
    if not rows:
        await update.message.reply_text(f"{title} chiqim yo'q.", reply_markup=MENU)
        return

    total = sum(r[1] for r in rows)
    by_note = {}
    for _, amount, note, _ in rows:
        key = note.lower()
        by_note[key] = by_note.get(key, 0) + amount

    lines = [f"📊 <b>{title} chiqimlar</b>\n"]
    for note, amount in sorted(by_note.items(), key=lambda x: -x[1]):
        lines.append(f"• {html.escape(note.capitalize())}: {fmt(amount)}")
    lines.append(f"\n💵 <b>Jami: {fmt(total)} so'm</b>")
    await update.message.reply_text(
        "\n".join(lines), parse_mode=ParseMode.HTML, reply_markup=MENU
    )


async def bugun(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await report(update, "bugun", "Bugungi")


async def hafta(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await report(update, "hafta", "Haftalik")


async def oy(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await report(update, "oy", "Oylik")


async def jami(update: Update, context: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    periods = [
        ("Bugun", period_start("bugun")),
        ("Shu hafta", period_start("hafta")),
        ("Shu oy", period_start("oy")),
        ("Hammasi", None),
    ]
    lines = ["💰 <b>Umumiy chiqimlar</b>\n"]
    for label, start_dt in periods:
        total, count = get_sum(uid, start_dt)
        lines.append(f"• {label}: <b>{fmt(total)} so'm</b> ({count} ta yozuv)")
    await update.message.reply_text(
        "\n".join(lines), parse_mode=ParseMode.HTML, reply_markup=MENU
    )


async def royxat(update: Update, context: ContextTypes.DEFAULT_TYPE):
    text, markup = build_list(update.effective_user.id)
    await update.message.reply_text(
        text, parse_mode=ParseMode.HTML, reply_markup=markup
    )


# Menyu tugmasi matni -> funksiya
BUTTON_HANDLERS = {
    BTN_ADD: ask_add,
    BTN_TODAY: bugun,
    BTN_WEEK: hafta,
    BTN_MONTH: oy,
    BTN_TOTAL: jami,
    BTN_LIST: royxat,
    BTN_HELP: start,
}


async def handle_text(update: Update, context: ContextTypes.DEFAULT_TYPE):
    text = update.message.text

    # Menyu tugmasi bosilgan bo'lsa
    if text in BUTTON_HANDLERS:
        await BUTTON_HANDLERS[text](update, context)
        return

    # Aks holda - chiqim sifatida yozamiz
    result = parse_expense(text)
    if not result:
        await update.message.reply_text(
            "Summani topa olmadim 🤔\nMasalan: <code>25000 taksi</code>",
            parse_mode=ParseMode.HTML,
            reply_markup=MENU,
        )
        return

    amount, note = result
    exp_id = add_expense(update.effective_user.id, amount, note)
    undo = InlineKeyboardMarkup(
        [[InlineKeyboardButton("↩️ Bekor qilish", callback_data=f"undo:{exp_id}")]]
    )
    await update.message.reply_text(
        f"✅ Yozildi: <b>{fmt(amount)} so'm</b> - {html.escape(note)}",
        parse_mode=ParseMode.HTML,
        reply_markup=undo,
    )


async def on_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    action, _, raw_id = (query.data or "").partition(":")
    if not raw_id.isdigit():
        await query.answer()
        return

    ok = delete_expense(query.from_user.id, int(raw_id))

    if action == "undo":
        await query.answer("Bekor qilindi" if ok else "Yozuv topilmadi")
        if ok:
            await query.edit_message_text("↩️ Yozuv bekor qilindi.")
        else:
            await query.edit_message_reply_markup(reply_markup=None)

    elif action == "del":
        await query.answer("O'chirildi 🗑" if ok else "Yozuv topilmadi")
        text, markup = build_list(query.from_user.id)
        await query.edit_message_text(
            text, parse_mode=ParseMode.HTML, reply_markup=markup
        )

    else:
        await query.answer()


def main():
    init_db()
    app = Application.builder().token(TOKEN).build()

    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("help", start))
    app.add_handler(CommandHandler("bugun", bugun))
    app.add_handler(CommandHandler("hafta", hafta))
    app.add_handler(CommandHandler("oy", oy))
    app.add_handler(CommandHandler("jami", jami))
    app.add_handler(CommandHandler("royxat", royxat))
    app.add_handler(CallbackQueryHandler(on_callback))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_text))

    print("Bot ishga tushdi...")
    app.run_polling()


if __name__ == "__main__":
    main()