import os
import json
import requests
from playwright.sync_api import sync_playwright

TARGET_USER = "0322yiannnn"
LINE_TOKEN = os.environ["LINE_TOKEN"]
STATE_FILE = "last_post.txt"

def get_latest_post():
    url = f"https://www.threads.net/@{TARGET_USER}"
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(
            user_agent="Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/128.0.0.0 Safari/537.36"
        )
        page = context.new_page()
        page.goto(url, wait_until="networkidle", timeout=60000)
        page.wait_for_timeout(5000)

        # 擷取頁面上貼文區塊的文字內容
        posts = page.locator('div[data-pressable-container="true"]').all_inner_texts()
        browser.close()

        for text in posts:
            lines = [line.strip() for line in text.split('\n') if line.strip()]
            # 過濾掉單純只有帳號名稱或時間戳記的區塊，抓取實質貼文內容
            if len(lines) >= 2 and TARGET_USER in lines[0]:
                # 排除帳號名與時間（通常前兩行是帳號與發布時間），組合剩餘內文
                content = "\n".join(lines[2:])
                if content:
                    return content
    return None

def send_line_broadcast(message):
    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {LINE_TOKEN}"
    }
    payload = {
        "messages": [
            {
                "type": "text",
                "text": message
            }
        ]
    }
    res = requests.post("https://api.line.me/v2/bot/message/broadcast", headers=headers, data=json.dumps(payload))
    print("LINE API 回應狀態:", res.status_code, res.text)

if __name__ == "__main__":
    latest_text = get_latest_post()
    if not latest_text:
        print("本次未抓取到貼文內容，可能是網頁載入逾時或無公開貼文。")
        exit(0)

    last_saved = ""
    if os.path.exists(STATE_FILE):
        with open(STATE_FILE, "r", encoding="utf-8") as f:
            last_saved = f.read().strip()

    if latest_text != last_saved:
        print("發現新貼文，準備發送通知...")
        send_line_broadcast(latest_text)
        with open(STATE_FILE, "w", encoding="utf-8") as f:
            f.write(latest_text)
    else:
        print("貼文無更新。")
