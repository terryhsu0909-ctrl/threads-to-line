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

        # 取得所有貼文容器元素
        containers = page.locator('div[data-pressable-container="true"]').all()
        
        for container in containers:
            text = container.inner_text()
            lines = [line.strip() for line in text.split('\n') if line.strip()]
            
            # 確認是目標帳號的貼文區塊
            if len(lines) >= 2 and TARGET_USER in lines[0]:
                content = "\n".join(lines[2:])
                
                # 擷取該貼文區塊內的圖片網址（排除大頭貼與小型系統圖示）
                img_urls = []
                imgs = container.locator('img').all()
                for img in imgs:
                    src = img.get_attribute('src')
                    alt = img.get_attribute('alt') or ""
                    # 大頭貼的 alt 通常包含「大頭貼照」或「profile picture」，藉此過濾掉頭像
                    if src and src.startswith("https://") and "大頭貼" not in alt and "profile picture" not in alt.lower():
                        if src not in img_urls:
                            img_urls.append(src)
                
                browser.close()
                # 只要有文字或有圖片就回傳
                if content or img_urls:
                    return {"text": content, "images": img_urls[:4]}  # LINE 單次最多 5 則訊息（1 文字 + 4 圖片）
                    
        browser.close()
    return None

def send_line_broadcast(post_data):
    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {LINE_TOKEN}"
    }
    messages = []
    
    # 如果有文字，加入文字訊息
    if post_data["text"]:
        messages.append({
            "type": "text",
            "text": post_data["text"]
        })
        
    # 如果有圖片，依序加入圖片訊息（直接顯示圖片本體，非連結）
    for img_url in post_data["images"]:
        messages.append({
            "type": "image",
            "originalContentUrl": img_url,
            "previewImageUrl": img_url
        })

    if not messages:
        return

    payload = {"messages": messages[:5]}
    res = requests.post("https://api.line.me/v2/bot/message/broadcast", headers=headers, data=json.dumps(payload))
    print("LINE API 回應狀態:", res.status_code, res.text)

if __name__ == "__main__":
    latest_post = get_latest_post()
    if not latest_post:
        print("本次未抓取到貼文內容。")
        exit(0)

    # 將文字與圖片網址組合成唯一指紋，用於比對是否已發送過
    current_fingerprint = f"{latest_post['text']}|||{','.join(latest_post['images'])}"

    last_saved = ""
    if os.path.exists(STATE_FILE):
        with open(STATE_FILE, "r", encoding="utf-8") as f:
            last_saved = f.read().strip()

    if current_fingerprint != last_saved:
        print(f"發現新貼文（含 {len(latest_post['images'])} 張圖片），準備發送通知...")
        send_line_broadcast(latest_post)
        with open(STATE_FILE, "w", encoding="utf-8") as f:
            f.write(current_fingerprint)
    else:
        print("貼文無更新。")
