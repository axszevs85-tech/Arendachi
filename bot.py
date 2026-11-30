import os, sqlite3, time, logging
from telegram import InlineKeyboardButton as B, InlineKeyboardMarkup as M, Update
from telegram.ext import (Application, CommandHandler, CallbackQueryHandler,
                          MessageHandler, ContextTypes, filters)
import marketapp as ma

logging.basicConfig(level=logging.INFO)
BOT_TOKEN = os.environ["BOT_TOKEN"]
ADMIN_ID = int(os.environ["ADMIN_ID"])
MARKUP = float(os.getenv("MARKUP_PERCENT", "10"))  # ustama %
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


async def start(u: Update, c: ContextTypes.DEFAULT_TYPE):
    await u.message.reply_text("Arenda Gift botiga xush kelibsiz!", reply_markup=menu())


async def buttons(u: Update, c: ContextTypes.DEFAULT_TYPE):
    q = u.callback_query
    await q.answer()
    d = q.data
    if d == "how":
        await q.message.reply_text(HOW, parse_mode="Markdown")
    elif d == "terms":
        await q.message.reply_text(TERMS, parse_mode="Markdown")
    elif d == "list":
        data = await ma.gifts_for_rent()
        items = (data.get("items") or data.get("data") or [])[:10]
        c.bot_data["catalog"] = {i["address"]: i for i in items}
        kb = []
        for i in items:
            p = round(float(i.get("price_ton", 0)) * (1 + MARKUP / 100), 3)
            kb.append([B(f'{i.get("name","Gift")} — {p} TON', callback_data=f'buy:{i["address"]}')])
        await q.message.reply_text("Giftni tanlang:", reply_markup=M(kb or [[B("Bo'sh", callback_data="list")]]))
    elif d.startswith("buy:"):
        addr = d[4:]
        i = c.bot_data.get("catalog", {}).get(addr)
        if not i:
            return await q.message.reply_text("Katalog yangilandi, qayta oching.")
        price = round(float(i.get("price_ton", 0)) * (1 + MARKUP / 100), 3)
        days = int(i.get("days", 7))
        cur = db.execute("INSERT INTO orders(user_id,nft,name,price,days,status) VALUES(?,?,?,?,?,?)",
                         (q.from_user.id, addr, i.get("name", "Gift"), price, days, "waiting_payment"))
        db.commit()
        await q.message.reply_text(
            f"Buyurtma #{cur.lastrowid}\n{i.get('name')} — {price} TON, {days} kun\n\n"
            f"{CARD}\nTo'lovdan so'ng chek rasmini shu yerga yuboring.")
    elif d.startswith("ok:") and q.from_user.id == ADMIN_ID:
        await approve(int(d[3:]), c)
    elif d == "my":
        rows = db.execute("SELECT id,name,status,ends FROM orders WHERE user_id=?", (q.from_user.id,)).fetchall()
        txt = "\n".join(f"#{r[0]} {r[1]} — {r[2]}" + (f" (tugaydi: {time.strftime('%d.%m %H:%M', time.localtime(r[3]))})" if r[3] else "")
                        for r in rows) or "Ijaralar yo'q."
        await q.message.reply_text(txt)


async def receipt(u: Update, c: ContextTypes.DEFAULT_TYPE):
    """Mijoz chek yuboradi -> adminga ketadi."""
    row = db.execute("SELECT id,name,price FROM orders WHERE user_id=? AND status='waiting_payment' ORDER BY id DESC",
                     (u.effective_user.id,)).fetchone()
    if not row:
        return
    db.execute("UPDATE orders SET status='paid_check' WHERE id=?", (row[0],)); db.commit()
    await u.message.forward(ADMIN_ID)
    await c.bot.send_message(ADMIN_ID, f"Buyurtma #{row[0]}: {row[1]} — {row[2]} TON",
                             reply_markup=M([[B("✅ To'lov keldi", callback_data=f"ok:{row[0]}")]]))
    await u.message.reply_text("Chek qabul qilindi, admin tasdiqlashini kuting.")


async def approve(oid, c):
    o = db.execute("SELECT user_id,nft FROM orders WHERE id=?", (oid,)).fetchone()
    tx = await ma.pay_tx(o[1])
    # TODO (MUHIM): `tx` ni TON hamyoningiz bilan imzolab yuborish kerak.
    # Variant A: tonsdk/pytoniq bilan MNEMONIC orqali avtomatik imzolash.
    # Variant B (xavfsizroq): admin tx'ni o'z hamyonida qo'lda tasdiqlaydi.
    # Marketapp /pay/ javob formatini hujjatdan tekshirib yozing.
    await c.bot.send_message(ADMIN_ID, f"#{oid} uchun to'lov tranzaksiyasi (hamyonda tasdiqlang):\n{tx}")
    db.execute("UPDATE orders SET status='waiting_link' WHERE id=?", (oid,)); db.commit()
    await c.bot.send_message(o[0], "✅ To'lov tasdiqlandi. fragment.com → «Connect TON» havolasini shu yerga yuboring.")


async def link(u: Update, c: ContextTypes.DEFAULT_TYPE):
    """Mijoz Fragment havolasini yuboradi -> gift ulanadi."""
    t = u.message.text or ""
    if "fragment.com" not in t and "tc://" not in t and "ton-connect" not in t:
        return
    row = db.execute("SELECT id,nft,days FROM orders WHERE user_id=? AND status='waiting_link' ORDER BY id DESC",
                     (u.effective_user.id,)).fetchone()
    if not row:
        return
    try:
        await ma.connect_tonconnect(row[1], t.strip())
    except Exception as e:
        logging.exception(e)
        return await u.message.reply_text("Ulashda xato. Yangi havola yuboring.")
    ends = int(time.time()) + row[2] * 86400
    db.execute("UPDATE orders SET status='active', ends=? WHERE id=?", (ends, row[0])); db.commit()
    await u.message.reply_text("🎉 Gift profilingizga ulandi! «Ijaralarim»da vaqtni ko'rasiz.")


async def checker(c: ContextTypes.DEFAULT_TYPE):
    """Har soatda: eslatma va muddat tugashini belgilash."""
    now = int(time.time())
    for oid, uid, name, ends in db.execute("SELECT id,user_id,name,ends FROM orders WHERE status='active'").fetchall():
        if ends - now <= 0:
            db.execute("UPDATE orders SET status='finished' WHERE id=?", (oid,))
            await c.bot.send_message(uid, f"⌛ {name} ijarasi tugadi, ulanish uzildi.")
        elif 0 < ends - now <= 86400:
            await c.bot.send_message(uid, f"⏰ {name} ijarasi 24 soatdan kam qoldi.")
    db.commit()
    # NOTE: uzishni Marketapp o'zi bajaradi; /v1/rent/my-rented/ bilan holatni solishtirish mumkin.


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
                               
