
import os
import json
import time
import urllib.request
import urllib.parse
import urllib.error

TOKEN = os.getenv("BOT_TOKEN")
API_KEY = os.getenv("OTCFEED_API_KEY")
URL = f"https://api.telegram.org/bot{TOKEN}/"

def send_message(chat_id, text):
    data = json.dumps({
        "chat_id": chat_id,
        "text": text
    }).encode("utf-8")

    req = urllib.request.Request(
        URL + "sendMessage",
        data=data,
        headers={"Content-Type": "application/json"}
    )
    urllib.request.urlopen(req, timeout=20)

def feed_get(path, params=None):
    if not API_KEY:
        raise Exception("مفتاح OTCFEED_API_KEY غير موجود")

    query = "?" + urllib.parse.urlencode(params) if params else ""
    req = urllib.request.Request(
        "https://otcfeed.com" + path + query,
        headers={"Authorization": "Bearer " + API_KEY}
    )

    try:
        with urllib.request.urlopen(req, timeout=20) as response:
            data = json.loads(response.read().decode())
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", errors="replace")
        raise Exception("خطأ API " + str(e.code) + ": " + detail)

    if not data.get("ok"):
        raise Exception(data.get("error", "خطأ غير معروف"))

    return data

def get_market_data():
    data = feed_get("/v1/symbols")

    symbols = [
        s for s in data.get("symbols", [])
        if s.get("symbol", "").startswith("po.")
    ]

    if not symbols:
        raise Exception("لا توجد أزواج OTC متاحة")

    symbol = symbols[0]["symbol"]

    result = feed_get("/v1/candles", {
        "symbol": symbol,
        "tf": "1m",
        "limit": 30
    })

    candles = result.get("candles", [])

    if len(candles) < 20:
        raise Exception("عدد الشموع غير كافٍ للتحليل")

    closes = []

    for candle in candles:
        try:
            closes.append(float(candle["close"]))
        except (KeyError, TypeError, ValueError):
            raise Exception("بيانات الشموع غير مكتملة")

    return symbol, closes

def ema(values, period):
    if len(values) < period:
        return None

    result = sum(values[:period]) / period
    multiplier = 2 / (period + 1)

    for price in values[period:]:
        result = (price - result) * multiplier + result

    return result

def calculate_rsi(values, period=14):
    if len(values) <= period:
        return None

    changes = [
        values[i] - values[i-1]
        for i in range(1, len(values))
    ]

    gains = [max(x, 0) for x in changes[-period:]]
    losses = [max(-x, 0) for x in changes[-period:]]

    avg_gain = sum(gains) / period
    avg_loss = sum(losses) / period

    if avg_loss == 0:
        return 100 if avg_gain > 0 else 50

    rs = avg_gain / avg_loss
    return 100 - (100 / (1 + rs))

def analyze(closes, expiry):
    if expiry == 1:
        fast_period = 5
        slow_period = 9
    else:
        fast_period = 5
        slow_period = 13

    fast = ema(closes, fast_period)
    slow = ema(closes, slow_period)
    rsi = calculate_rsi(closes)

    if fast is None or slow is None or rsi is None:
        return None

    previous_fast = ema(closes[:-1], fast_period)

    if previous_fast is None:
        return None

    if fast > slow and fast > previous_fast and 50 < rsi < 68:
        return "CALL"

    if fast < slow and fast < previous_fast and 32 < rsi < 50:
        return "PUT"

    return None

def make_signal():
    symbol, closes = get_market_data()

    signal_1 = analyze(closes, 1)
    signal_5 = analyze(closes, 5)

    message = (
        "🦅 FALCON OTC IQ\n"
        "━━━━━━━━━━━━━━\n"
        "الزوج: " + symbol + "\n"
        "السعر الأخير: " + str(closes[-1]) + "\n\n"
    )

    if signal_1:
        message += (
            "⏱️ تحليل الدقيقة:\n"
            + ("🟢 CALL شراء" if signal_1 == "CALL" else "🔴 PUT بيع")
            + "\n\n"
        )
    else:
        message += "⏱️ الدقيقة: لا توجد إشارة واضحة\n\n"

    if signal_5:
        message += (
            "⏱️ تحليل 5 دقائق:\n"
            + ("🟢 CALL شراء" if signal_5 == "CALL" else "🔴 PUT بيع")
            + "\n\n"
        )
    else:
        message += "⏱️ 5 دقائق: لا توجد إشارة واضحة\n\n"

    message += (
        "━━━━━━━━━━━━━━\n"
        "📊 تحليل فني تجريبي\n"
        "⚠️ الإشارات غير مضمونة الربح.\n"
        "لا يوجد تنفيذ صفقات تلقائي."
    )

    return message

def test_api():
    symbol, closes = get_market_data()

    return (
        "نجح الاتصال بـ OTCFeed ✅\n"
        "الزوج: " + symbol + "\n"
        "آخر إغلاق: " + str(closes[-1]) + "\n"
        "عدد الشموع: " + str(len(closes))
    )

def main():
    offset = None

    while True:
        try:
            poll = URL + "getUpdates?timeout=30"

            if offset is not None:
                poll += "&offset=" + str(offset)

            with urllib.request.urlopen(poll, timeout=40) as response:
                updates = json.loads(response.read().decode())

            for update in updates.get("result", []):
                offset = update["update_id"] + 1
                message = update.get("message", {})
                chat_id = message.get("chat", {}).get("id")
                command = message.get("text", "").split()[0].split("@")[0] if message.get("text") else ""

                if not chat_id:
                    continue

                                    if command == "/myid":
                    send_message(
                        chat_id,
                        "رقم حسابك في Telegram:\n" + str(chat_id)
                    )

                elif command == "/start":
                                   
                    send_message(
                        chat_id,
                        "أهلاً بك في Falcon OTC IQ 🇮🇶\n"
                        "بوت إشارات OTC تجريبي.\n\n"
                        "/testapi - فحص الاتصال\n"
                        "/signal - تحليل السوق"
                    )

                elif command == "/testapi":
                    try:
                        send_message(chat_id, test_api())
                    except Exception as e:
                        send_message(chat_id, "فشل الاختبار:\n" + str(e))

                elif command == "/signal":
                    try:
                        send_message(chat_id, make_signal())
                    except Exception as e:
                        send_message(chat_id, "تعذر التحليل:\n" + str(e))

                else:
                    send_message(
                        chat_id,
                        "الأوامر:\n/start\n/testapi\n/signal"
                    )

        except Exception:
            time.sleep(5)

if __name__ == "__main__":
    if TOKEN:
        main()
