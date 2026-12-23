import os
import json
import time
import urllib.request
import urllib.parse
import urllib.error
from datetime import datetime, timezone

TOKEN = os.getenv("BOT_TOKEN")
API_KEY = os.getenv("OTCFEED_API_KEY")
ADMIN_ID = 6911950362

TG_URL = f"https://api.telegram.org/bot{TOKEN}/"
FEED_URL = "https://otcfeed.com"

MAX_PAIRS = 8
MIN_SCORE = 4
MAX_DATA_AGE = 120
TIMEOUT = 8
DB_FILE = "falcon_data.json"

# أضف بيانات الاستلام بعد تجهيزها. لا تضع مفاتيح سرية أو كلمات مرور هنا.
PAYMENT_DETAILS = {
    "رافدين ماستر": "بيانات الاستلام قيد الإعداد. لا تحوّل قبل إعلانها داخل البوت.",
    "Binance (USDT)": "عنوان USDT والشبكة سيُضافان لاحقاً. لا تحوّل قبل إعلان العنوان والشبكة.",
    "OKX (USDT)": "عنوان USDT والشبكة سيُضافان لاحقاً. لا تحوّل قبل إعلان العنوان والشبكة."
}

PLANS = {
    "week": {"name": "أسبوع", "days": 7, "price": "$15"},
    "month": {"name": "شهر", "days": 30, "price": "$40"},
    "three": {"name": "3 أشهر", "days": 90, "price": "$100"}
}

def load_db():
    try:
        with open(DB_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, dict):
            raise ValueError("Invalid database")
    except (FileNotFoundError, json.JSONDecodeError, ValueError):
        data = {}
    data.setdefault("users", {})
    data.setdefault("pending", {})
    return data

DB = load_db()

def save_db():
    temp = DB_FILE + ".tmp"
    with open(temp, "w", encoding="utf-8") as f:
        json.dump(DB, f, ensure_ascii=False, indent=2)
    os.replace(temp, DB_FILE)

def telegram(method, payload=None):
    data = json.dumps(payload or {}).encode()
    req = urllib.request.Request(
        TG_URL + method,
        data=data,
        headers={"Content-Type": "application/json"}
    )
    with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
        result = json.loads(r.read().decode())
    if not result.get("ok"):
        raise RuntimeError(result.get("description", "Telegram error"))
    return result

def send_message(chat_id, message):
    telegram("sendMessage", {"chat_id": chat_id, "text": message})

def send_photo(chat_id, direction):
    filename = "falcon_call.jpg" if direction == "CALL" else "falcon_put.jpg"
    if not os.path.exists(filename):
        raise RuntimeError("ملف صورة الإشارة غير موجود: " + filename)

    boundary = "----FalconBoundary123456"
    with open(filename, "rb") as f:
        photo = f.read()

    body = (
        f"--{boundary}\r\n"
        f'Content-Disposition: form-data; name="chat_id"\r\n\r\n'
        f"{chat_id}\r\n"
        f"--{boundary}\r\n"
        f'Content-Disposition: form-data; name="photo"; filename="{filename}"\r\n'
        f"Content-Type: image/jpeg\r\n\r\n"
    ).encode() + photo + f"\r\n--{boundary}--\r\n".encode()

    req = urllib.request.Request(
        TG_URL + "sendPhoto",
        data=body,
        headers={"Content-Type": f"multipart/form-data; boundary={boundary}"}
    )
    with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
        result = json.loads(r.read().decode())
    if not result.get("ok"):
        raise RuntimeError("فشل إرسال الصورة")

def feed_get(path, params=None):
    query = "?" + urllib.parse.urlencode(params or {})
    req = urllib.request.Request(
        FEED_URL + path + query,
        headers={"Authorization": "Bearer " + API_KEY}
    )
    with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
        data = json.loads(r.read().decode())
    if not data.get("ok"):
        raise RuntimeError(data.get("error", "OTCFeed error"))
    return data

def get_symbols():
    data = feed_get("/v1/symbols")
    symbols = [
        x for x in data.get("symbols", [])
        if str(x.get("symbol", "")).startswith("po.")
    ]
    symbols.sort(key=lambda x: bool(x.get("active", True)), reverse=True)
    return symbols[:MAX_PAIRS]

def get_candles(symbol):
    data = feed_get("/v1/candles", {
        "symbol": symbol,
        "tf": "1m",
        "limit": 80
    })
    candles = [
        c for c in data.get("candles", [])
        if c.get("complete") is True
        and all(k in c for k in ("open", "high", "low", "close", "time"))
    ]
    candles.sort(key=lambda c: int(c["time"]))
    if len(candles) < 30:
        return None

    timestamp = int(candles[-1]["time"])
    if timestamp > 100000000000:
        timestamp //= 1000
    age = time.time() - timestamp
    if age < -10 or age > MAX_DATA_AGE:
        return None
    return candles

def ema(values, period):
    result = sum(values[:period]) / period
    alpha = 2 / (period + 1)
    for value in values[period:]:
        result = alpha * value + (1 - alpha) * result
    return result

def rsi(values, period=14):
    changes = [values[i] - values[i - 1] for i in range(1, len(values))]
    recent = changes[-period:]
    gains = sum(max(x, 0) for x in recent) / period
    losses = sum(max(-x, 0) for x in recent) / period
    if losses == 0:
        return 100 if gains else 50
    return 100 - (100 / (1 + gains / losses))

def analyze(candles):
    closes = [float(c["close"]) for c in candles]
    opens = [float(c["open"]) for c in candles]
    highs = [float(c["high"]) for c in candles]
    lows = [float(c["low"]) for c in candles]

    fast = ema(closes, 5)
    slow = ema(closes, 13)
    previous = ema(closes[:-1], 5)
    momentum = rsi(closes)

    call = 0
    put = 0
    if fast > slow:
        call += 1
    elif fast < slow:
        put += 1
    if fast > previous:
        call += 1
    elif fast < previous:
        put += 1
    if 50 < momentum < 68:
        call += 1
    elif 32 < momentum < 50:
        put += 1

    candle_range = max(highs[-1] - lows[-1], 1e-12)
    body = abs(closes[-1] - opens[-1]) / candle_range
    if closes[-1] > opens[-1] and body >= 0.35:
        call += 1
    elif closes[-1] < opens[-1] and body >= 0.35:
        put += 1

    if call >= MIN_SCORE and call > put:
        return "CALL", call
    if put >= MIN_SCORE and put > call:
        return "PUT", put
    return None

def scan():
    symbols = get_symbols()
    best = None
    for item in symbols:
        try:
            candles = get_candles(item["symbol"])
            if not candles:
                continue
            result = analyze(candles)
            if result:
                direction, score = result
                if best is None or score > best[1]:
                    best = (direction, score)
        except Exception:
            continue
    return best

def test_api():
    symbols = get_symbols()
    if not symbols:
        return "ما حصلت أزواج OTC."
    candles = get_candles(symbols[0]["symbol"])
    if not candles:
        return "الاتصال موجود، لكن البيانات قديمة أو غير مكتملة. لن نرسل إشارة من بيانات قديمة."
    return "اتصال OTCFeed ناجح ✅\nتحليل الدقيقة جاهز.\nهذا اختبار بيانات وليس توصية تداول."

def is_admin(user_id):
    return str(user_id) == str(ADMIN_ID)

def active_until(user_id):
    record = DB["users"].get(str(user_id), {})
    return int(record.get("expires", 0))

def has_access(user_id):
    if is_admin(user_id):
        return True
    return active_until(user_id) > int(time.time())

def plans_text():
    return (
        "🦅 FALCON OTC IQ — باقات الاشتراك\n\n"
        "أسبوع: $15 — /buy_week\n"
        "شهر: $40 — /buy_month\n"
        "3 أشهر: $100 — /buy_3months\n\n"
        "بعد اختيار الباقة اتبع تعليمات الدفع وأرسل صورة الإيصال.\n"
        "التفعيل يتم بعد مراجعة الدفع يدوياً."
    )

def start_purchase(user_id, plan_key):
    plan = PLANS[plan_key]
    DB["pending"][str(user_id)] = {
        "plan": plan_key,
        "created": int(time.time()),
        "status": "awaiting_receipt"
    }
    save_db()
    methods = "\n".join(
        f"• {name}: {details}" for name, details in PAYMENT_DETAILS.items()
    )
    send_message(
        user_id,
        f"طلب اشتراك: {plan['name']} — {plan['price']}\n\n"
        "طرق الدفع المتاحة:\n" + methods +
        "\n\nتنبيه: معلومات الاستلام لم تُضف بعد؛ لا تحوّل أي مبلغ حالياً. "
        "بعد تجهيز بيانات الاستلام سنعلنها هنا. يمكنك إرسال استفسار للإدارة."
    )

def approve_user(admin_chat, target_id):
    key = str(target_id)
    pending = DB["pending"].get(key)
    if not pending:
        send_message(admin_chat, "ماكو طلب اشتراك معلّق لهذا المستخدم.")
        return
    plan_key = pending.get("plan")
    if plan_key not in PLANS:
        send_message(admin_chat, "الباقة غير صحيحة.")
        return
    now = int(time.time())
    old_expiry = active_until(target_id)
    start = max(now, old_expiry)
    expiry = start + PLANS[plan_key]["days"] * 86400
    DB["users"][key] = {"expires": expiry, "plan": plan_key}
    del DB["pending"][key]
    save_db()
    date_text = datetime.fromtimestamp(expiry, timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    send_message(target_id, f"تم تفعيل اشتراكك في FALCON OTC IQ 🦅\nينتهي الاشتراك: {date_text}")
    send_message(admin_chat, f"تم تفعيل المستخدم {key} بنجاح.\nينتهي: {date_text}")

def reject_user(admin_chat, target_id):
    key = str(target_id)
    if key in DB["pending"]:
        del DB["pending"][key]
        save_db()
        send_message(target_id, "تم رفض طلب الاشتراك. إذا تعتقد أن هناك خطأ، تواصل مع الإدارة.")
        send_message(admin_chat, f"تم رفض طلب المستخدم {key}.")
    else:
        send_message(admin_chat, "ماكو طلب معلّق لهذا المستخدم.")

def admin_users(chat_id):
    now = int(time.time())
    lines = ["👥 المشتركون:"]
    count = 0
    for uid, record in DB["users"].items():
        expiry = int(record.get("expires", 0))
        if expiry > now:
            date_text = datetime.fromtimestamp(expiry, timezone.utc).strftime("%Y-%m-%d")
            lines.append(f"{uid} — ينتهي {date_text}")
            count += 1
    lines.append(f"\nالعدد الفعّال: {count}")
    send_message(chat_id, "\n".join(lines))

def handle_message(message):
    chat_id = message.get("chat", {}).get("id")
    user_id = message.get("from", {}).get("id")
    if not chat_id or not user_id:
        return

    text = message.get("text", "") or ""
    command = text.split()[0].split("@")[0].lower() if text else ""

    if command in ("/start", "/help"):
        send_message(
            chat_id,
            "🦅 FALCON OTC IQ\n"
            "إشارات OTC فقط — لا يوجد تداول تلقائي.\n\n"
            "/plans — عرض الاشتراكات\n"
            "/signal — طلب إشارة (للمشتركين)\n"
            "/myid — رقم حساب تيليغرام"
        )
        return

    if command == "/myid":
        send_message(chat_id, str(user_id))
        return

    if command == "/plans":
        send_message(chat_id, plans_text())
        return

    if command == "/buy_week":
        start_purchase(user_id, "week")
        return
    if command == "/buy_month":
        start_purchase(user_id, "month")
        return
    if command == "/buy_3months":
        start_purchase(user_id, "three")
        return

    if is_admin(user_id):
        parts = text.split()
        if command == "/approve" and len(parts) == 2 and parts[1].isdigit():
            approve_user(chat_id, parts[1])
            return
        if command == "/reject" and len(parts) == 2 and parts[1].isdigit():
            reject_user(chat_id, parts[1])
            return
        if command == "/users":
            admin_users(chat_id)
            return
        if command == "/pending":
            pending_ids = list(DB["pending"].keys())
            send_message(chat_id, "الطلبات المعلّقة:\n" + ("\n".join(pending_ids) if pending_ids else "لا توجد طلبات."))
            return

    if message.get("photo") or message.get("document"):
        pending = DB["pending"].get(str(user_id))
        if pending and pending.get("status") == "awaiting_receipt":
            plan = PLANS.get(pending.get("plan"), {})
            caption = (
                "طلب اشتراك جديد 🦅\n"
                f"المستخدم: {user_id}\n"
                f"الباقة: {plan.get('name', 'غير معروفة')} ({plan.get('price', '')})\n\n"
                f"للموافقة: /approve {user_id}\n"
                f"للرفض: /reject {user_id}"
            )
            telegram("forwardMessage", {
                "chat_id": ADMIN_ID,
                "from_chat_id": chat_id,
                "message_id": message["message_id"]
            })
            send_message(ADMIN_ID, caption)
            pending["status"] = "receipt_sent"
            save_db()
            send_message(chat_id, "وصل الإيصال للإدارة. سيتم التحقق والتفعيل بعد التأكد من وصول المبلغ.")
        else:
            send_message(chat_id, "حتى ترسل إيصال، اختار باقة أولاً من /plans.")
        return

    if command == "/signal":
        if not has_access(user_id):
            send_message(chat_id, "اشتراكك غير فعّال حالياً.\n\n" + plans_text())
            return
        try:
            result = scan()
            if result:
                send_photo(chat_id, result[0])
        except Exception as exc:
            # لا نرسل تفاصيل أخطاء الخدمة للمستخدمين العاديين.
            if is_admin(user_id):
                send_message(chat_id, "خطأ أثناء التحليل: " + str(exc)[:300])
        return

    if command == "/testapi":
        if not is_admin(user_id):
            send_message(chat_id, "هذا الأمر متاح للإدارة فقط.")
            return
        try:
            send_message(chat_id, test_api())
        except Exception as exc:
            send_message(chat_id, "خطأ: " + str(exc)[:300])
        return

    if is_admin(user_id) and command == "/stopuser":
        parts = text.split()
        if len(parts) == 2 and parts[1].isdigit():
            DB["users"].pop(parts[1], None)
            save_db()
            send_message(chat_id, "تم إيقاف اشتراك المستخدم إذا كان موجوداً.")
        else:
            send_message(chat_id, "استخدم: /stopuser USER_ID")
        return

def main():
    if not TOKEN:
        raise RuntimeError("BOT_TOKEN غير مضبوط")
    if not API_KEY:
        raise RuntimeError("OTCFEED_API_KEY غير مضبوط")

    offset = None
    while True:
        try:
            params = {"timeout": 30}
            if offset is not None:
                params["offset"] = offset
            url = TG_URL + "getUpdates?" + urllib.parse.urlencode(params)
            req = urllib.request.Request(url)
            with urllib.request.urlopen(req, timeout=40) as r:
                updates = json.loads(r.read().decode())

            for update in updates.get("result", []):
                offset = update["update_id"] + 1
                message = update.get("message")
                if message:
                    try:
                        handle_message(message)
                    except Exception as exc:
                        uid = message.get("from", {}).get("id")
                        if uid and is_admin(uid):
                            send_message(uid, "حدث خطأ: " + str(exc)[:300])
        except Exception:
            time.sleep(5)

if __name__ == "__main__":
    main()
