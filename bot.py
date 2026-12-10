import os, sqlite3, time, logging
from telegram import InlineKeyboardButton as B, InlineKeyboardMarkup as M, Update
from telegram.ext import (Application, CommandHandler, CallbackQueryHandler,
                          MessageHandler, ContextTypes, filters)
import marketapp as ma

logging.basicConfig(level=logging.INFO)
BOT_TOKEN = os.environ["BOT_TOKEN"]
ADMIN_ID = int(os.environ["ADMIN_ID"])
MARKUP = float(os.getenv("MARKUP_PERCENT", "10"))
CARD = os.getenv("CARD_INFO", "Karta: XXXX XXXX XXXX XXXX")

db = sqlite3.connect("rent.db", check_same_thread=False)
db.execute("""CREATE TABLE IF NOT EXISTS orders(
 id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INT, nft TEXT, name TEXT,
 price REAL, days INT, status TEXT, ends INT)""")
db.commit()

HOW = ("🎁 *Qanday ishlaydi?*\n\n1️⃣ Giftni tanlang\n2️⃣ To'lov qiling, chek yuboring\n"
       "3️⃣ Admin tasdiqlaydi\n4️⃣ fragment.com'da «Connect TON» havolasini yuborasiz\n"
       "5️⃣ Gift profilingizda ko'rinadi\n6️⃣ Muddat tugagach ulanish uziladi.\n\n"
       "_Ijara NFTga egalik huquqini bermaydi._")
TERMS = ("📄 *Foydalanish shartlari*\n• Ijara faqat profilda ko'rsatish uchun.\n"
         "• NFT xizmat hamyonida qoladi.\n• Tasdiqlangan to'lov qaytarilmaydi "
         "(texnik xato bundan mustasno).\n• Bot parol yoki seed phrase so'ramaydi.\n"
         "• Muddat tugagach ulanish avtomatik uziladi.")


def menu():
    return M([[B("🎁 Giftlar", callback_data="list")],
              [B("📦 Ijaralarim", callback_data="my")],
              [B("❓ Qanday ishlaydi?", callback_data="how"),
               B("📄 Shartlar", callback_data="terms")]])


def pick(d, *keys, default=None):
    """Aniq kalit nomlari bo'yicha birinchi mavjud qiymatni qaytaradi."""
    if isinstance(d, dict):
        for k in keys:
            if d.get(k) is not None:
                return d[k]
    return default


def find(d, *hints, default=None):
    """Kalit nomida hint so'zi bor birinchi qiymatni qaytaradi (masalan 'priceTon' ham topiladi)."""
    if isinstance(d, dict):
        for k, v in d.items():
            if v is not None and any(h in k.lower() for h in hints):
                return v
    return default


def to_num(v):
    try:
        return float(str(v).replace(",", "."))
    except (TypeError, ValueError):
        return 0.0


def with_markup(raw):
    return round(to_num(raw) * (1 + MARKUP / 100), 3)


async def start(u: Update, c: ContextTypes.DEFAULT_TYPE):
    await u.message.reply_text("Arenda Gift botiga xush kelibsiz!", reply_markup=menu())


async def show_list(q, c):
    try:
        data = await ma.gifts_for_rent()
    except Exception as e:
        logging.exception(e)
        return await q.message.reply_text(f"Marketapp xatosi: {e}")

    raw = (pick(data, "items", "data", "gifts") if isinstance(data, dict) else data) or []
    if isinstance(raw, dict):
        raw = list(raw.values())

    # Tahlil uchun: Railway logida birinchi giftning haqiqiy maydonlari ko'rinadi
    logging.info("MARKETAPP_SAMPLE: %s", str(raw[:1])[:1000])
        await c.bot.send_message(ADMIN_ID, str(raw[:1])[:3500])
    catalog = []
    for i in raw[:15]:
        if not isinstance(i, dict):
            continue
        addr = pick(i, "address", "nft_address", "nft", "id") or find(i, "address", "addr")
        if not addr:
            continue
        catalog.append({
            "addr": str(addr),
            "name": str(pick(i, "name", "title") or find(i, "name", "title") or "Gift"),
            "price": with_markup(pick(i, "price_ton", "price") or find(i, "price", "ton")),
            "days": int(to_num(pick(i, "days", "duration_days") or find(i, "day", "duration") or 7)),
        })

    # callback_data 64 bayt cheklovi bor, shuning uchun manzil emas, indeks yuboramiz
    c.bot_data["catalog"] = catalog
    if not catalog:
        return await q.message.reply_text(f"Giftlar topilmadi. Javob: {str(data)[:300]}")

    kb = [[B(f"{g['name']} — {g['price']} TON", callback_data=f"buy:{n}")]
          for n, g in enumerate(catalog)]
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
        (q.from_user.id, g["addr"], g["name"], g["price"], g["days"], "waiting_payment"))
    db.commit()
    await q.message.reply_text(
        f"Buyurtma #{cur.lastrowid}\n{g['name']} — {g['price']} TON, {g['days']} kun\n\n"
        f"{CARD}\n\nTo'lovdan so'ng chek rasmini shu yerga yuboring.")


async def buttons(u: Update, c: ContextTypes.DEFAULT_TYPE):
    q = u.callback_query
    await q.answer()
    d = q.data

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
    elif d == "my":
        rows = db.execute("SELECT id,name,status,ends FROM orders WHERE user_id=?",
                          (q.from_user.id,)).fetchall()
        txt = "\n".join(
            f"#{r[0]} {r[1]} — {r[2]}"
            + (f" (tugaydi: {time.strftime('%d.%m %H:%M', time.localtime(r[3]))})" if r[3] else "")
            for r in rows) or "Ijaralar yo'q."
        await q.message.reply_text(txt)


async def receipt(u: Update, c: ContextTypes.DEFAULT_TYPE):
    """Mijoz chek yuboradi, adminga ketadi."""
    row = db.execute(
        "SELECT id,name,price FROM orders WHERE user_id=? AND status='waiting_payment' ORDER BY id DESC",
        (u.effective_user.id,)).fetchone()
    if not row:
        return
    db.execute("UPDATE orders SET status='paid_check' WHERE id=?", (row[0],))
    db.commit()
    await u.message.forward(ADMIN_ID)
    await c.bot.send_message(
        ADMIN_ID, f"Buyurtma #{row[0]}: {row[1]} — {row[2]} TON",
        reply_markup=M([[B("✅ To'lov keldi", callback_data=f"ok:{row[0]}")]]))
    await u.message.reply_text("Chek qabul qilindi, admin tasdiqlashini kuting.")


async def approve(oid, c):
    o = db.execute("SELECT user_id,nft FROM orders WHERE id=?", (oid,)).fetchone()
    if not o:
        return
    try:
        tx = await ma.pay_tx(o[1])
    except Exception as e:
        logging.exception(e)
        return await c.bot.send_message(ADMIN_ID, f"#{oid} tranzaksiya olishda xato: {e}")
    # Tranzaksiyani admin hamyonda o'zi tasdiqlaydi (avtomatik imzolash xavfli)
    await c.bot.send_message(
        ADMIN_ID, f"#{oid} uchun to'lov tranzaksiyasi (hamyonda tasdiqlang):\n{str(tx)[:3000]}")
    db.execute("UPDATE orders SET status='waiting_link' WHERE id=?", (oid,))
    db.commit()
    await c.bot.send_message(
        o[0], "✅ To'lov tasdiqlandi. fragment.com → «Connect TON» havolasini shu yerga yuboring.")


async def link(u: Update, c: ContextTypes.DEFAULT_TYPE):
    """Mijoz Fragment havolasini yuboradi, gift ulanadi."""
    t = (u.message.text or "").strip()
    if not any(x in t for x in ("fragment.com", "tc://", "ton-connect")):
        return
    row = db.execute(
        "SELECT id,nft,days FROM orders WHERE user_id=? AND status='waiting_link' ORDER BY id DESC",
        (u.effective_user.id,)).fetchone()
    if not row:
        return
    try:
        await ma.connect_tonconnect(row[1], t)
    except Exception as e:
        logging.exception(e)
        return await u.message.reply_text("Ulashda xato. Yangi havola yuboring.")
    ends = int(time.time()) + row[2] * 86400
    db.execute("UPDATE orders SET status='active', ends=? WHERE id=?", (ends, row[0]))
    db.commit()
    await u.message.reply_text("🎉 Gift profilingizga ulandi! «Ijaralarim»da vaqtni ko'rasiz.")


async def checker(c: ContextTypes.DEFAULT_TYPE):
    """Har soatda: eslatma va muddat tugashini belgilash."""
    now = int(time.time())
    rows = db.execute(
        "SELECT id,user_id,name,ends FROM orders WHERE status='active'").fetchall()
    for oid, uid, name, ends in rows:
        if ends - now <= 0:
            db.execute("UPDATE orders SET status='finished' WHERE id=?", (oid,))
            await c.bot.send_message(uid, f"⌛ {name} ijarasi tugadi, ulanish uzildi.")
        elif ends - now <= 86400:
            await c.bot.send_message(uid, f"⏰ {name} ijarasi 24 soatdan kam qoldi.")
    db.commit()


def main():
    app = Application.builder().token(BOT_TOKEN).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CallbackQueryHandler(buttons))
    app.add_handler(MessageHandler(filters.PHOTO, receipt))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, link))
    app.job_queue.run_repeating(checker, interval=3600, first=30)
    app.run_polling()


if __name__ == "__main__":
    main()
                                    
