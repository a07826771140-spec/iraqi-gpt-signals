import os
import json
import time
import urllib.request
import urllib.parse
import urllib.error

# Falcon OTC IQ - experimental signals only
# Uses OTCFeed REST candles. Free-plan data is delayed by 15 minutes.
# No auto-trading. No order placement.

TOKEN = os.getenv("BOT_TOKEN")
API_KEY = os.getenv("OTCFEED_API_KEY")
TG_URL = f"https://api.telegram.org/bot{TOKEN}/"
FEED_URL = "https://otcfeed.com"
MAX_PAIRS = 8
MIN_SCORE = 3
REQUEST_TIMEOUT = 20

def telegram(method, payload=None):
    body = json.dumps(payload or {}).encode("utf-8")
    req = urllib.request.Request(
        TG_URL + method,
        data=body,
        headers={"Content-Type": "application/json"}
    )
    with urllib.request.urlopen(req, timeout=REQUEST_TIMEOUT) as response:
        result = json.loads(response.read().decode("utf-8"))
    if not result.get("ok"):
        raise RuntimeError(result.get("description", "Telegram API error"))
    return result

def send_message(chat_id, text):
    telegram("sendMessage", {"chat_id": chat_id, "text": text})

def feed_get(path, params=None):
    if not API_KEY:
        raise RuntimeError("مفتاح OTCFEED_API_KEY غير موجود في إعدادات الاستضافة")
    query = "?" + urllib.parse.urlencode(params or {})
    req = urllib.request.Request(
        FEED_URL + path + query,
        headers={"Authorization": "Bearer " + API_KEY}
    )
    try:
        with urllib.request.urlopen(req, timeout=REQUEST_TIMEOUT) as response:
            data = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"OTCFeed HTTP {exc.code}: {detail[:300]}")
    if not data.get("ok"):
        raise RuntimeError(data.get("error", "خطأ غير معروف من OTCFeed"))
    return data

def get_symbols():
    data = feed_get("/v1/symbols")
    symbols = [
        item for item in data.get("symbols", [])
        if str(item.get("symbol", "")).startswith("po.")
    ]
    # Prefer pairs marked active, but keep the list usable if that field is absent.
    symbols.sort(key=lambda item: bool(item.get("active", True)), reverse=True)
    return symbols[:MAX_PAIRS]

def get_candles(symbol, timeframe):
    data = feed_get("/v1/candles", {
        "symbol": symbol,
        "tf": timeframe,
        "limit": 80
    })
    raw = data.get("candles", [])
    candles = [
        c for c in raw
        if c.get("complete") is True
        and all(k in c for k in ("open", "high", "low", "close", "time"))
    ]
    candles.sort(key=lambda c: int(c["time"]))
    if len(candles) < 30:
        raise RuntimeError(f"شموع مكتملة غير كافية للزوج {symbol} ({timeframe})")
    return candles, data

def ema(values, period):
    if len(values) < period:
        return None
    result = sum(values[:period]) / period
    alpha = 2.0 / (period + 1)
    for value in values[period:]:
        result = alpha * value + (1 - alpha) * result
    return result

def rsi(values, period=14):
    if len(values) < period + 1:
        return None
    changes = [values[i] - values[i - 1] for i in range(1, len(values))]
    recent = changes[-period:]
    gains = sum(max(change, 0) for change in recent) / period
    losses = sum(max(-change, 0) for change in recent) / period
    if losses == 0:
        return 100.0 if gains else 50.0
    strength = gains / losses
    return 100 - (100 / (1 + strength))

def analyze(candles):
    # Only fully closed candles are passed into this function.
    closes = [float(c["close"]) for c in candles]
    opens = [float(c["open"]) for c in candles]
    highs = [float(c["high"]) for c in candles]
    lows = [float(c["low"]) for c in candles]

    fast = ema(closes, 5)
    slow = ema(closes, 13)
    previous_fast = ema(closes[:-1], 5)
    momentum = rsi(closes, 14)
    if None in (fast, slow, previous_fast, momentum):
        return None

    last_open, last_close = opens[-1], closes[-1]
    candle_range = max(highs[-1] - lows[-1], 1e-12)
    body_ratio = abs(last_close - last_open) / candle_range

    call_score = 0
    put_score = 0

    if fast > slow:
        call_score += 1
    elif fast < slow:
        put_score += 1

    if fast > previous_fast:
        call_score += 1
    elif fast < previous_fast:
        put_score += 1

    if 50 < momentum < 68:
        call_score += 1
    elif 32 < momentum < 50:
        put_score += 1

    if last_close > last_open and body_ratio >= 0.35:
        call_score += 1
    elif last_close < last_open and body_ratio >= 0.35:
        put_score += 1

    if call_score >= MIN_SCORE and call_score > put_score:
        return {"direction": "CALL", "score": call_score, "rsi": momentum}
    if put_score >= MIN_SCORE and put_score > call_score:
        return {"direction": "PUT", "score": put_score, "rsi": momentum}
    return None

def scan_market():
    symbols = get_symbols()
    if not symbols:
        raise RuntimeError("ما حصلت أزواج Pocket Option OTC حالياً")

    found = {"1m": [], "5m": []}
    errors = []
    checked = 0

    for item in symbols:
        symbol = item["symbol"]
        for timeframe in ("1m", "5m"):
            try:
                candles, response = get_candles(symbol, timeframe)
                checked += 1
                result = analyze(candles)
                if result:
                    payout = response.get("payout")
                    payout_value = None
                    if isinstance(payout, dict):
                        payout_value = payout.get("value")
                    elif isinstance(payout, (int, float)):
                        payout_value = payout
                    found[timeframe].append({
                        "symbol": symbol,
                        "direction": result["direction"],
                        "score": result["score"],
                        "rsi": result["rsi"],
                        "price": float(candles[-1]["close"]),
                        "time": int(candles[-1]["time"]),
                        "payout": payout_value
                    })
            except Exception as exc:
                errors.append(f"{symbol} {timeframe}: {str(exc)[:100]}")

    for timeframe in found:
        found[timeframe].sort(
            key=lambda signal: (signal["score"], signal["payout"] or 0),
            reverse=True
        )
    return found, checked, len(symbols), errors

def format_scan():
    found, checked, pair_count, errors = scan_market()
    lines = [
        "🦅 FALCON OTC IQ",
        "━━━━━━━━━━━━━━━━",
        "فحص تجريبي لبيانات OTCFeed المجانية",
        "⚠️ البيانات المجانية متأخرة 15 دقيقة؛ هذه ليست إشارات مباشرة.",
        f"الأزواج المفحوصة: {pair_count} | طلبات الشموع الناجحة: {checked}",
        ""
    ]

    for timeframe, title in (("1m", "⏱️ تحليل الدقيقة"), ("5m", "⏱️ تحليل 5 دقائق")):
        lines.append(title)
        candidates = found[timeframe][:3]
        if not candidates:
            lines.append("لا توجد فرصة اجتازت شروط الفلترة.")
        else:
            for signal in candidates:
                direction = "🟢 CALL / شراء" if signal["direction"] == "CALL" else "🔴 PUT / بيع"
                payout_text = f" | العائد المعروض: {signal['payout']}%" if signal["payout"] is not None else ""
                lines.append(
                    f"{signal['symbol']} — {direction}\n"
                    f"قوة الشروط: {signal['score']}/4 | RSI: {signal['rsi']:.1f}"
                    f"{payout_text}"
                )
        lines.append("")

    lines.extend([
        "━━━━━━━━━━━━━━━━",
        "هذه نتائج اختبار فني وليست توصية تداول.",
        "لا يوجد تنفيذ صفقات تلقائي، ولا يوجد ضمان للربح."
    ])
    if errors:
        lines.append(f"\nملاحظة: تعذر فحص {len(errors)} طلب/طلبات؛ استخدم /testapi للتأكد.")
    return "\n".join(lines)

def test_api():
    symbols = get_symbols()
    if not symbols:
        raise RuntimeError("اتصال ناجح لكن لا توجد أزواج Pocket Option OTC متاحة")
    symbol = symbols[0]["symbol"]
    candles, response = get_candles(symbol, "1m")
    return (
        "نجح الاتصال بـ OTCFeed ✅\n"
        f"زوج الاختبار: {symbol}\n"
        f"شموع الدقيقة المكتملة: {len(candles)}\n"
        f"آخر إغلاق: {candles[-1]['close']}\n"
        "نوع البيانات: مجانية ومتأخرة 15 دقيقة\n"
        "هذا اختبار بيانات، وليس إشارة تداول."
    )

def help_text():
    return (
        "🦅 Falcon OTC IQ\n\n"
        "/testapi - فحص الاتصال والبيانات\n"
        "/scan - فحص أفضل فرص OTC للدقيقة و5 دقائق\n"
        "/signal - نفس أمر الفحص\n"
        "/myid - عرض رقم حساب Telegram\n\n"
        "ملاحظة: النسخة الحالية للاختبار فقط، وبيانات الخطة المجانية متأخرة 15 دقيقة."
    )

def main():
    if not TOKEN:
        raise RuntimeError("BOT_TOKEN غير موجود في متغيرات الاستضافة")
    if not API_KEY:
        raise RuntimeError("OTCFEED_API_KEY غير موجود في متغيرات الاستضافة")

    offset = None
    while True:
        try:
            params = {"timeout": 30}
            if offset is not None:
                params["offset"] = offset
            poll_url = TG_URL + "getUpdates?" + urllib.parse.urlencode(params)
            req = urllib.request.Request(poll_url)
            with urllib.request.urlopen(req, timeout=40) as response:
                updates = json.loads(response.read().decode("utf-8"))

            for update in updates.get("result", []):
                offset = update["update_id"] + 1
                message = update.get("message", {})
                chat_id = message.get("chat", {}).get("id")
                text = message.get("text", "")
                command = text.split()[0].split("@")[0].lower() if text else ""
                if not chat_id:
                    continue

                try:
                    if command in ("/start", "/help"):
                        send_message(chat_id, help_text())
                    elif command == "/myid":
                        send_message(chat_id, f"رقم حسابك في Telegram:\n{chat_id}")
                    elif command == "/testapi":
                        send_message(chat_id, test_api())
                    elif command in ("/scan", "/signal"):
                        send_message(chat_id, "⏳ دا أفحص أزواج OTC... انتظر شوي.")
                        send_message(chat_id, format_scan())
                    else:
                        send_message(chat_id, help_text())
                except Exception as exc:
                    send_message(chat_id, "صار خطأ أثناء الطلب:\n" + str(exc)[:700])

        except Exception:
            time.sleep(5)

if __name__ == "__main__":
    main()
