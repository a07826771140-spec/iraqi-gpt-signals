import os
import json
import time
import urllib.request
import urllib.parse
import urllib.error

TOKEN = os.getenv("BOT_TOKEN")
API_KEY = os.getenv("OTCFEED_API_KEY")

TG_URL = f"https://api.telegram.org/bot{TOKEN}/"
FEED_URL = "https://otcfeed.com"

MAX_PAIRS = 8
MIN_SCORE = 4
MAX_DATA_AGE = 120
TIMEOUT = 8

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
    telegram("sendMessage", {
        "chat_id": chat_id,
        "text": message
    })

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
    symbols.sort(
        key=lambda x: bool(x.get("active", True)),
        reverse=True
    )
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
    changes = [
        values[i] - values[i - 1]
        for i in range(1, len(values))
    ]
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
        return (
            "الاتصال موجود، لكن البيانات قديمة أو غير مكتملة.\n"
            "لن نرسل إشارة من بيانات قديمة."
        )

    return (
        "اتصال OTCFeed ناجح ✅\n"
        "تحليل الدقيقة: جاهز\n"
        "آخر شمعة حديثة ومكتملة.\n"
        "هذا اختبار بيانات وليس توصية تداول."
    )

def main():
    if not TOKEN or not API_KEY:
        raise RuntimeError("تحقق من متغيرات البيئة")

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
                message = update.get("message", {})
                chat_id = message.get("chat", {}).get("id")
                text = message.get("text", "")

                if not chat_id:
                    continue

                command = text.split()[0].split("@")[0].lower() if text else ""

                try:
                    if command in ("/start", "/help"):
                        send_message(
                            chat_id,
                            "🦅 FALCON OTC IQ\n"
                            "/signal - تحليل الدقيقة\n"
                            "/testapi - فحص البيانات\n"
                            "/myid - رقم حسابك"
                        )

                    elif command == "/myid":
                        send_message(chat_id, str(chat_id))

                    elif command == "/testapi":
                        send_message(chat_id, test_api())

                    elif command == "/signal":
                        result = scan()
                        if result:
                            send_photo(chat_id, result[0])

                except Exception as exc:
                    if command == "/testapi":
                        send_message(chat_id, "خطأ: " + str(exc)[:400])

        except Exception:
            time.sleep(5)

if __name__ == "__main__":
    main()
