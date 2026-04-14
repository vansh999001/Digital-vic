import sqlite3, qrcode, random, threading, os
from io import BytesIO
from datetime import datetime
from flask import Flask
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import Application, CommandHandler, CallbackQueryHandler, MessageHandler, filters, ContextTypes

# ===== CONFIG =====
BOT_TOKEN = "8772949380:AAGpbxGdOqmwyvkFvFA7ZBt3zPNFR3uhLFE"
OWNER_ID = 8530173618
ADMIN_UPI = "vanshx44@airtel"
ADMIN_NAME = "TITANX"

# ===== DB =====
conn = sqlite3.connect("escrow.db", check_same_thread=False)
conn.execute("CREATE TABLE IF NOT EXISTS deals (did TEXT, buyer INT, seller INT, amount REAL, status TEXT)")
conn.execute("CREATE TABLE IF NOT EXISTS wallet (uid INT, balance REAL)")
conn.commit()

# ===== WALLET =====
def get_bal(uid):
    r = conn.execute("SELECT balance FROM wallet WHERE uid=?", (uid,)).fetchone()
    return r[0] if r else 0

def add_bal(uid, amt):
    if conn.execute("SELECT * FROM wallet WHERE uid=?", (uid,)).fetchone():
        conn.execute("UPDATE wallet SET balance=balance+? WHERE uid=?", (amt, uid))
    else:
        conn.execute("INSERT INTO wallet VALUES (?,?)", (uid, amt))
    conn.commit()

def cut_bal(uid, amt):
    conn.execute("UPDATE wallet SET balance=balance-? WHERE uid=?", (amt, uid))
    conn.commit()

# ===== QR (EXACT AMOUNT) =====
def make_qr(amount):
    upi_url = f"upi://pay?pa={ADMIN_UPI}&pn={ADMIN_NAME}&am={amount}&cu=INR"
    qr = qrcode.make(upi_url)
    bio = BytesIO()
    qr.save(bio, 'PNG')
    bio.seek(0)
    return bio

# ===== BOT =====
app = Application.builder().token(BOT_TOKEN).build()

# ===== START =====
async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    kb = [
        [InlineKeyboardButton("➕ Create Deal", callback_data="create")],
        [InlineKeyboardButton("💰 Wallet", callback_data="wallet")]
    ]
    await update.message.reply_text("🔥 ESCROW BOT READY", reply_markup=InlineKeyboardMarkup(kb))

# ===== BUTTON =====
async def button(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    data = q.data
    uid = q.from_user.id

    # CREATE DEAL
    if data == "create":
        context.user_data["deal"] = True
        await q.message.reply_text("Send: seller_id amount")

    # WALLET
    elif data == "wallet":
        bal = get_bal(uid)
        await q.message.reply_text(f"💰 Balance: ₹{bal}")

    # ACCEPT DEAL
    elif data.startswith("accept_"):
        did = data.split("_")[1]
        conn.execute("UPDATE deals SET status='waiting_pay' WHERE did=?", (did,))
        conn.commit()

        d = conn.execute("SELECT * FROM deals WHERE did=?", (did,)).fetchone()

        kb = [
            [InlineKeyboardButton("💳 Pay QR", callback_data=f"payqr_{did}")],
            [InlineKeyboardButton("💰 Wallet Pay", callback_data=f"paywallet_{did}")]
        ]

        await context.bot.send_message(d[1], "Choose Payment Method", reply_markup=InlineKeyboardMarkup(kb))

    # QR PAYMENT
    elif data.startswith("payqr_"):
        did = data.split("_")[1]
        d = conn.execute("SELECT * FROM deals WHERE did=?", (did,)).fetchone()

        qr = make_qr(d[3])  # EXACT AMOUNT

        await q.message.reply_photo(
            qr,
            caption=f"""
💳 PAYMENT QR

Deal ID: {did}
Amount: ₹{d[3]}

⚠️ Exact amount hi bheje
"""
        )

        context.user_data["paid"] = did

    # WALLET PAYMENT
    elif data.startswith("paywallet_"):
        did = data.split("_")[1]
        d = conn.execute("SELECT * FROM deals WHERE did=?", (did,)).fetchone()

        if get_bal(uid) < d[3]:
            return await q.message.reply_text("❌ Not enough balance")

        cut_bal(uid, d[3])
        conn.execute("UPDATE deals SET status='verified' WHERE did=?", (did,))
        conn.commit()

        await context.bot.send_message(d[2], "💰 Payment received! Deliver now")

    # OWNER VERIFY
    elif data.startswith("acc_"):
        if uid != OWNER_ID:
            return

        did = data.split("_")[1]
        d = conn.execute("SELECT * FROM deals WHERE did=?", (did,)).fetchone()

        conn.execute("UPDATE deals SET status='verified' WHERE did=?", (did,))
        conn.commit()

        # Buyer notify
        await context.bot.send_message(d[1], f"✅ Payment Verified ₹{d[3]}")

        # Seller notify
        kb = [[InlineKeyboardButton("📦 Delivered", callback_data=f"delivered_{did}")]]
        await context.bot.send_message(d[2], f"💰 Buyer Paid ₹{d[3]}\nDeliver now", reply_markup=InlineKeyboardMarkup(kb))

    # DELIVERED
    elif data.startswith("delivered_"):
        did = data.split("_")[1]
        conn.execute("UPDATE deals SET status='delivered' WHERE did=?", (did,))
        conn.commit()

        d = conn.execute("SELECT * FROM deals WHERE did=?", (did,)).fetchone()

        kb = [[InlineKeyboardButton("✅ Release", callback_data=f"release_{did}")]]
        await context.bot.send_message(d[1], "Confirm delivery", reply_markup=InlineKeyboardMarkup(kb))

    # RELEASE
    elif data.startswith("release_"):
        did = data.split("_")[1]
        d = conn.execute("SELECT * FROM deals WHERE did=?", (did,)).fetchone()

        add_bal(d[2], d[3])
        conn.execute("UPDATE deals SET status='done' WHERE did=?", (did,))
        conn.commit()

        await context.bot.send_message(d[2], "💰 Money added to wallet")
        await context.bot.send_message(d[1], "✅ Deal completed")

# ===== MESSAGE =====
async def msg(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if context.user_data.get("deal"):
        uid = update.effective_user.id
        sid, amt = update.message.text.split()

        did = f"D{int(datetime.now().timestamp())}{random.randint(10,99)}"

        conn.execute("INSERT INTO deals VALUES (?,?,?,?,?)",
                     (did, uid, int(sid), float(amt), "pending"))
        conn.commit()

        kb = [[InlineKeyboardButton("Accept Deal", callback_data=f"accept_{did}")]]
        await context.bot.send_message(int(sid), f"New Deal {did}", reply_markup=InlineKeyboardMarkup(kb))

        await update.message.reply_text("Deal Created ✅")
        context.user_data["deal"] = False

# ===== PHOTO =====
async def photo(update: Update, context: ContextTypes.DEFAULT_TYPE):
    did = context.user_data.get("paid")
    if not did:
        return

    file = await update.message.photo[-1].get_file()
    img = await file.download_as_bytearray()

    kb = [[InlineKeyboardButton("✅ Accept", callback_data=f"acc_{did}")]]

    await context.bot.send_photo(OWNER_ID, img, caption=f"Payment SS\nDeal {did}", reply_markup=InlineKeyboardMarkup(kb))
    await update.message.reply_text("⏳ Waiting for verification")

# ===== HANDLERS =====
app.add_handler(CommandHandler("start", start))
app.add_handler(CallbackQueryHandler(button))
app.add_handler(MessageHandler(filters.TEXT, msg))
app.add_handler(MessageHandler(filters.PHOTO, photo))

# ===== KEEP ALIVE =====
flask_app = Flask(__name__)

@flask_app.route("/")
def home():
    return "Running"

def run():
    flask_app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 10000)))

threading.Thread(target=run).start()

print("BOT RUNNING...")
app.run_polling()