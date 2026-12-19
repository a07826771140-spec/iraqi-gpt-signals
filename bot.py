import os
import json
import time
import urllib.request

TOKEN = os.getenv("BOT_TOKEN")
URL = f"https://api.telegram.org/bot{TOKEN}/"

def send_message(chat_id, text):
    data = json.dumps({
        "chat_id": chat_id,
        "text": text
    }).encode()

    req = urllib.request.Request(
        URL + "sendMessage",
        data=data,
        headers={"Content-Type": "application/json"}
    )
    urllib.request.urlopen(req)

def main():
    offset = None

    while True:
        try:
            url = URL + "getUpdates?timeout=30"
            if offset is not None:
                url += f"&offset={offset}"

            with urllib.request.urlopen(url) as response:
                updates = json.loads(response.read())

            for update in updates["result"]:
                offset = update["update_id"] + 1
                message = update.get("message", {})
                chat_id = message.get("chat", {}).get("id")
                command = message.get("text", "")

                if not chat_id:
                    continue

                if command == "/start":
                    send_message(
                        chat_id,
                        "اهلاً بك في Iraqi GPT Signals 🇮🇶\n"
                        "هذا بوت إشارات تجريبي.\n"
                        "اكتب /signal لطلب إشارة."
                    )

                elif command == "/signal":
                    send_message(
                        chat_id,
                        "WAIT ⏳\n"
                        "لا توجد بيانات سوق مباشرة حالياً.\n"
                        "لا تدخل صفقة بدون تحليل موثوق."
                    )

                else:
                    send_message(
                        chat_id,
                        "الأوامر المتاحة:\n/start\n/signal"
                    )

        except Exception:
            time.sleep(5)

if __name__ == "__main__":
    if TOKEN:
        main()
