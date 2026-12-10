import os
import sqlite3
import time
import logging
from telegram import InlineKeyboardButton as B, InlineKeyboardMarkup as M, Update
from telegram.ext import (
    Application,
    CommandHandler,
    CallbackQueryHandler,
    MessageHandler,
    ContextTypes,
    filters,
)
import marketapp as ma

logging.basicConfig(level=logging.INFO)
# httpx logida bot tokeni ko'rinib qolmasligi uchun
logging.getLogger("httpx").setLevel(logging.WARNING)

BOT_TOKEN = os.environ["BOT_TOKEN"]
ADMIN_ID = int(os.environ["ADMIN_ID"])
MARKUP = float(os.getenv("MARKUP_PERCENT", "10"))
CARD = os.getenv("CARD_INFO", "Karta: XXXX XXXX XXXX XXXX")

db = sqlite3.connect("rent.db", timeout=15, check_same_thread=False)
db.execute(
    """CREATE TABLE IF NOT EXISTS orders(
 id INTEGER PRIMARY KEY AUTOINCREMENT,
 user_id INT,
 nft TEXT,
 name TEXT,
 price REAL,
 days INT,
 status TEXT,
 ends INT,
 reminded INT DEFAULT 0
)"""
)
# Eski bazada 'reminded' ustuni bo'lmasa, qo'shamiz
if "reminded" not in [r[1] for r in db.execute("PRAGMA table_info(orders)")]:
    db.execute("ALTER TABLE orders ADD COLUMN reminded INT DEFAULT 0")
db.commit()

HOW = (
    "🎁 *Qanday ishlaydi?*\n\n"
    "1️⃣ Giftni tanlang\n"
    "2️⃣ To'lov qiling, chek yuboring\n"
    "3️⃣ Admin tasdiqlaydi\n"
    "4️⃣ fragment.com'da «Connect TON» havolasini yuborasiz\n"
    "5️⃣ Gift profilingizda ko'rinadi\n"
    "6️⃣ Muddat tugagach ulanish uziladi.\n\n"
    "_Ijara NFTga egalik huquqini bermaydi._"
)
TERMS = (
    "📄 *Foydalanish shartlari*\n"
    "• Ijara faqat profilda ko'rsatish uchun.\n"
    "• NFT xizmat hamyonida qoladi.\n"
    "• Tasdiqlangan to'lov qaytarilmaydi (texnik xato bundan mustasno).\n"
    "• Bot parol yoki seed phrase so'ramaydi.\n"
    "• Muddat tugagach ulanish avtomatik uziladi."
)


def menu():
    return M(
        [
            [B("🎁 Giftlar", callback_data="list")],
            [B("📦 Ijaralarim", callback_data="my")],
            [
                B("❓ Qanday ishlaydi?", callback_data="how"),
                B("📄 Shartlar", callback_data="terms"),
            ],
        ]
    )


def deep_find(d, *keys):
    """Kalitni ichki bloklardan ham qidiradi. Kalitlar tartibi muhim."""
    wanted = [k.lower().replace("_", "") for k in keys]
    for want in wanted:
        queue = [d]
        while queue:
            cur = queue.pop(0)
            if isinstance(cur, dict):
                for k, v in cur.items():
                    if k.lower().replace("_", "") == want and v not in (None, "") \
                            and not isinstance(v, (dict, list)):
                        return v
                queue.extend(cur.values())
            elif isinstance(cur, list):
                queue.extend(cur)
    return None


def find_list(d):
    """API javobining istalgan joyidan birinchi 'dict'lar ro'yxatini topadi."""
    queue = [d]
    while queue:
        cur = queue.pop(0)
        if isinstance(cur, list):
            if cur and all(isinstance(x, dict) for x in cur):
                return cur
            queue.extend(cur)
        elif isinstance(cur, dict):
            queue.extend(cur.values())
    return []


def to_num(v):
    try:
        return float(str(v).replace(",", "."))
    except (TypeError, ValueError):
        return 0.0


def to_ton(v):
    n = to_num(v)
    # Juda katta son nanoTON deb olinadi (1 TON = 1 000 000 000 nanoTON)
    return n / 1e9 if n >= 1e6 else n


def parse_gift(item):
    addr = deep_find(item, "nft_address", "address")
    if not addr and isinstance(item.get("nft"), str):
        addr = item["nft"]
    if not addr:
        return None

    # Faqat KUNLIK narx olinadi: oddiy "price" sotuv narxi bo'lib chiqishi mumkin
    per_day = to_ton(deep_find(item, "price_per_day", "daily_price", "price_day", "rent_price_per_day"))

    days = to_num(deep_find(item, "min_rent_days", "min_days", "min_duration",
                            "min_rent_duration", "days", "duration_days"))
    if days >= 3600:  # soniyada berilgan bo'lsa
        days = days / 86400
    days = int(days) or 1

    return {
        "addr": str(addr),
        "name": str(deep_find(item, "item_name", "name", "title") or "Gift"),
        "price": round(per_day * days * (1 + MARKUP / 100), 3),  # jami narx
        "days": days,
    }


async def start(u: Update, c: ContextTypes.DEFAULT_TYPE):
    if u.message:
        await u.message.reply_text("Arenda Gift botiga xush kelibsiz!", reply_markup=menu())


async def debug(u: Update, c: ContextTypes.DEFAULT_TYPE):
    """Faqat admin uchun: MarketApp API javobini to'g'ridan-to'g'ri ko'rsatadi."""
    if not u.message or not u.effective_user or u.effective_user.id != ADMIN_ID:
        return
    try:
        data = await ma.gifts_for_rent()
    except Exception as e:
        logging.exception(e)
        return await u.message.reply_text(f"Xato: {type(e).__name__}: {e}")
    text = f"Tur: {type(data).__name__}"
    if isinstance(data, (list, dict)):
        text += f", uzunligi: {len(data)}"
    text += "\n\n" + (str(data)[:3500] or "Bo'sh javob")
    await u.message.reply_text(text)


async def show_list(q, c):
    try:
        data = await ma.gifts_for_rent()
    except Exception as e:
        logging.exception(e)
        return await q.message.reply_text("Giftlarni olishda xato. Birozdan so'ng urinib ko'ring.")

    raw = data
    if isinstance(data, dict):
        raw = data.get("items") or data.get("data") or data.get("gifts") or []
    if isinstance(raw, dict):
        raw = list(raw.values())
    # Kutilgan joyda bo'lmasa, javobning istalgan joyidan ro'yxat qidiramiz
    if not isinstance(raw, list) or not raw:
        raw = find_list(data)
    raw = raw or []

    catalog = [g for g in (parse_gift(i) for i in raw[:15] if isinstance(i, dict)) if g]

    # Narx topilmasa, adminga API javobidan namuna yuboriladi
    if not catalog or any(g["price"] <= 0 for g in catalog):
        sample = str(raw[:1] if raw else data)[:3500]
        logging.warning("MARKETAPP_SAMPLE: %s", sample)
        try:
            await c.bot.send_message(ADMIN_ID, "MARKETAPP_SAMPLE:\n" + sample)
        except Exception as e:
            logging.warning("Adminga sample yuborilmadi: %s", e)

    c.bot_data["catalog"] = catalog
    if not catalog:
        return await q.message.reply_text("Hozircha giftlar topilmadi.")

    kb = [
        [B(f"{g['name']} — {g['price']} TON / {g['days']} kun", callback_data=f"buy:{n}")]
        for n, g in enumerate(catalog)
    ]
    await q.message.reply_text("Giftni tanlang:", reply_markup=M(kb))


async def buy(q, c, idx):
    catalog = c.bot_data.get("catalog", [])
    if idx < 0 or idx >= len(catalog):
        return await q.message.reply_text("Katalog yangilangan, «Giftlar»ni qayta oching.")
    g = catalog[idx]
    if g["price"] <= 0:
        return await q.message.reply_text("Bu gift narxi aniqlanmadi, buyurtma berilmaydi.")
    cur = db.execute(
        "INSERT INTO orders(user_id,nft,name,price,days,status) VALUES(?,?,?,?,?,?)",
        (q.from_user.id, g["addr"], g["name"], g["price"], g["days"], "waiting_payment"),
    )
    db.commit()
    await q.message.reply_text(
        f"Buyurtma #{cur.lastrowid}\n{g['name']} — {g['price']} TON, {g['days']} kun\n\n"
        f"{CARD}\n\nTo'lovdan so'ng chek rasmini shu yerga yuboring."
    )


def move_status(oid, old, new):
    """Holatni faqat kutilgan holatdan o'zgartiradi (ikki marta bosishdan himoya)."""
    cur = db.execute("UPDATE orders SET status=? WHERE id=? AND status=?", (new, oid, old))
    db.commit()
    return cur.rowcount == 1


async def approve(oid, c):
    """Chek tasdiqlandi: tranzaksiya adminga yuboriladi."""
    if not move_status(oid, "paid_check", "preparing"):
        return await c.bot.send_message(ADMIN_ID, f"#{oid} allaqachon ko'rib chiqilgan.")
    nft = db.execute("SELECT nft FROM orders WHERE id=?", (oid,)).fetchone()[0]
    try:
        tx = await ma.pay_tx(nft)
    except Exception as e:
        logging.exception(e)
        move_status(oid, "preparing", "paid_check")
        return await c.bot.send_message(ADMIN_ID, f"#{oid} tranzaksiya olishda xato: {e}")
    move_status(oid, "preparing", "waiting_wallet")
    await c.bot.send_message(
        ADMIN_ID,
        f"#{oid} uchun tranzaksiya (hamyonda tasdiqlang):\n{str(tx)[:3000]}",
        reply_markup=M([[B("💎 Hamyonda to'ladim", callback_data=f"paid:{oid}")]]),
    )


async def wallet_paid(oid, c):
    """Admin hamyonda to'laganidan keyin mijozga xabar boradi."""
    if not move_status(oid, "waiting_wallet", "waiting_link"):
        return await c.bot.send_message(ADMIN_ID, f"#{oid} allaqachon ko'rib chiqilgan.")
    uid = db.execute("SELECT user_id FROM orders WHERE id=?", (oid,)).fetchone()[0]
    await c.bot.send_message(
        uid, "✅ To'lov tasdiqlandi. fragment.com → «Connect TON» havolasini shu yerga yuboring."
    )


async def buttons(u: Update, c: ContextTypes.DEFAULT_TYPE):
    q = u.callback_query
    if not q:
        return
    await q.answer()
    d = q.data or ""

    if d == "how":
        await q.message.reply_text(HOW, parse_mode="Markdown")
    elif d == "terms":
        await q.message.reply_text(TERMS, parse_mode="Markdown")
    elif d == "list":
        await show_list(q, c)
    elif d.startswith("buy:"):
        try:
            await buy(q, c, int(d[4:]))
        except ValueError:
            await q.message.reply_text("Noto'g'ri tanlov.")
    elif d.startswith("ok:") and q.from_user.id == ADMIN_ID:
        await approve(int(d[3:]), c)
    elif d.startswith("paid:") and q.from_user.id == ADMIN_ID:
        await wallet_paid(int(d[5:]), c)
    elif d == "my":
        rows = db.execute(
            "SELECT id,name,status,ends FROM orders WHERE user_id=? ORDER BY id DESC LIMIT 20",
            (q.from_user.id,),
        ).fetchall()
        txt = (
            "\n".join(
                f"#{r[0]} {r[1]} — {r[2]}"
                + (f" (tugaydi: {time.strftime('%d.%m %H:%M', time.localtime(r[3]))})" if r[3] else "")
                for r in rows
            )
            or "Ijaralar yo'q."
        )
        await q.message.reply_text(txt)


async def receipt(u: Update, c: ContextTypes.DEFAULT_TYPE):
    """Mijoz chek yuboradi, adminga ketadi."""
    if not u.message or not u.effective_user:
        return
    row = db.execute(
        "SELECT id,name,price FROM orders WHERE user_id=? AND status='waiting_payment' ORDER BY id DESC",
        (u.effective_user.id,),
    ).fetchone()
    if not row:
        return
    await u.message.forward(ADMIN_ID)
    await c.bot.send_message(
        ADMIN_ID,
        f"Buyurtma #{row[0]}: {row[1]} — {row[2]} TON",
        reply_markup=M([[B("✅ To'lov keldi", callback_data=f"ok:{row[0]}")]]),
    )
    move_status(row[0], "waiting_payment", "paid_check")
    await u.message.reply_text("Chek qabul qilindi, admin tasdiqlashini kuting.")


async def link(u: Update, c: ContextTypes.DEFAULT_TYPE):
    """Mijoz Fragment havolasini yuboradi, gift ulanadi."""
    if not u.message or not u.effective_user:
        return
    t = (u.message.text or "").strip()
    if not any(x in t for x in ("fragment.com", "tc://", "ton-connect")):
        return
    row = db.execute(
        "SELECT id,nft,days FROM orders WHERE user_id=? AND status='waiting_link' ORDER BY id DESC",
        (u.effective_user.id,),
    ).fetchone()
    if not row:
        return
    try:
        await ma.connect_tonconnect(row[1], t)
    except Exception as e:
        logging.exception(e)
        return await u.message.reply_text("Ulashda xato. Yangi havola yuboring.")
    ends = int(time.time()) + row[2] * 86400
    db.execute(
        "UPDATE orders SET status='active', ends=?, reminded=0 WHERE id=?", (ends, row[0])
    )
    db.commit()
    await u.message.reply_text("🎉 Gift profilingizga ulandi! «Ijaralarim»da vaqtni ko'rasiz.")


async def checker(c: ContextTypes.DEFAULT_TYPE):
    """Har soatda: 24 soatlik eslatma va muddat tugashini belgilash."""
    now = int(time.time())
    rows = db.execute(
        "SELECT id,user_id,name,ends,reminded FROM orders WHERE status='active'"
    ).fetchall()
    for oid, uid, name, ends, reminded in rows:
        if not ends:
            continue
        left = ends - now
        if left <= 0:
            db.execute("UPDATE orders SET status='finished' WHERE id=?", (oid,))
            text = f"⌛ {name} ijarasi tugadi."
        elif left <= 86400 and not reminded:
            db.execute("UPDATE orders SET reminded=1 WHERE id=?", (oid,))
            text = f"⏰ {name} ijarasi 24 soatdan kam qoldi."
        else:
            continue
        db.commit()
        try:
            await c.bot.send_message(uid, text)
        except Exception as e:
            logging.warning("Xabar yuborilmadi (%s): %s", uid, e)


async def on_error(u, c: ContextTypes.DEFAULT_TYPE):
    """Kutilmagan xatolarni Railway loglariga yozadi."""
    logging.error("Handler xatosi:", exc_info=c.error)


def main():
    app = Application.builder().token(BOT_TOKEN).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("debug", debug))
    app.add_handler(CallbackQueryHandler(buttons))
    app.add_handler(MessageHandler(filters.PHOTO, receipt))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, link))
    app.add_error_handler(on_error)
    if app.job_queue:
        app.job_queue.run_repeating(checker, interval=3600, first=30)
    else:
        logging.warning("JobQueue mavjud emas: 'python-telegram-bot[job-queue]' o'rnating.")
    app.run_polling()


if __name__ == "__main__":
    main()
