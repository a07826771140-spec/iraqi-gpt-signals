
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

def test_api():
    if not API_KEY:
        return "مفتاح OTCFEED_API_KEY غير موجود."

    data = feed_get("/v1/symbols")
    symbols = [
        s for s in data.get("symbols", [])
        if s.get("symbol", "").startswith("po.")
    ]

    if not symbols:
        return "لم أجد أزواج Pocket Option."

    symbol = symbols[0]["symbol"]

    result = feed_get("/v1/candles", {
        "symbol": symbol,
        "tf": "1m",
        "limit": 5
    })

    candles = result.get("candles", [])

    if not candles:
        return "الاتصال نجح لكن لا توجد شموع لهذا الزوج."

    last = candles[-1]
    payout = result.get("payout", {})
    payout_text = payout.get("value", "غير متوفر") if isinstance(payout, dict) else "غير متوفر"

    candle_time = time.strftime(
        "%Y-%m-%d %H:%M UTC",
        time.gmtime(last["time"])
    )

    return (
        "نجح الاتصال بـ OTCFeed ✅\n"
        "زوج الاختبار: " + symbol + "\n"
        "آخر سعر إغلاق: " + str(last["close"]) + "\n"
        "العائد المعروض: " + str(payout_text) + "%\n"
        "وقت الشمعة: " + candle_time + "\n"
        "عدد الشموع المستلمة: " + str(len(candles)) + "\n\n"
        "هذا اختبار بيانات فقط، وليس إشارة دخول."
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
                command = message.get("text", "").split()[0] if message.get("text") else ""

                if not chat_id:
                    continue

                if command == "/start":
                    send_message(
                        chat_id,
                        "أهلاً بك في Falcon OTC IQ 🇮🇶\n"
                        "بوت إشارات تجريبي بدون تداول آلي.\n"
                        "اكتب /testapi لفحص بيانات السوق.\n"
                        "اكتب /signal لفحص حالة الإشارات."
                    )

                elif command == "/testapi":
                    try:
                        send_message(chat_id, test_api())
                    except Exception as e:
                        send_message(chat_id, "فشل الاختبار:\n" + str(e))

                elif command == "/signal":
                    send_message(
                        chat_id,
                        "لا توجد إشارة دخول موثوقة حالياً.\n"
                        "اكتب /testapi لفحص الاتصال أولاً."
                    )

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
