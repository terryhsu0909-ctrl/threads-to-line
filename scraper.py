import os
import re
import json
import hashlib
import requests
from playwright.sync_api import sync_playwright

TARGET_USER = "0322yiannnn"
LINE_TOKEN = os.environ["LINE_TOKEN"]
STATE_FILE = "last_post.txt"

def clean_text(raw_text, username):
    lines = [line.strip() for line in raw_text.split('\n') if line.strip()]
    cleaned = []
    for line in lines:
        # 排除帳號名稱本身
        if line == username:
            continue
        # 排除系統 UI 文字與純互動數字
        if re.fullmatch(r"[\d,.]+[KkMm萬]?", line) or line in [
            "讚", "回覆", "轉發", "分享", "Like", "Reply", "Repost", "Share", "已釘選", "Pinned"
        ]:
            continue
        if line.startswith("回覆") or line.startswith("Replying to"):
            continue
        cleaned.append(line)

    # 排除最上方的相對時間戳記（如 1小時、30分鐘、2天、1h、30m）
    if cleaned and re.fullmatch(r"\d+\s*(秒|分鐘|小時|天|週|s|m|h|d|w)", cleaned[0]):
        cleaned = cleaned[1:]

    return "\n".join(cleaned).strip()

def extract_images(container):
    img_urls = []
    for img in container.locator('img').all():
        src = img.get_attribute('src')
        alt = img.get_attribute('alt') or ""
        if src and src.startswith("https://") and "大頭貼" not in alt and "profile picture" not in alt.lower():
            if src not in img_urls:
                img_urls.append(src)
    return img_urls

def scrape_page(page, url):
    page.goto(url, wait_until="networkidle", timeout=60000)
    page.wait_for_timeout(4000)
    containers = page.locator('div[data-pressable-container="true"]').all()

    for container in containers:
        text = container.inner_text()
        lines = [line.strip() for line in text.split('\n') if line.strip()]
        if len(lines) < 2:
            continue

        # 1. 跳過「已釘選（置頂）」的舊貼文，確保抓到真正最新發布的內容
        if "已釘選" in lines[:3] or "Pinned" in lines[:3]:
            continue

        # 2. 排除純轉發別人文章（Repost）
        if "轉發" in lines[0] or "Reposted" in lines[0]:
            continue

        # 3. 確認該區塊屬於目標帳號，並抓取永久固定的貼文 ID
        post_id = None
        for link in container.locator('a[href*="/post/"]').all():
            href = link.get_attribute('href') or ""
            match = re.search(rf"/@{re.escape(TARGET_USER)}/post/([A-Za-z0-9_-]+)", href)
            if match:
                post_id = match.group(1)
                break

        if not post_id:
            continue

        content = clean_text(text, TARGET_USER)
        imgs = extract_images(container)

        if content or imgs:
            # 產生純文字雜湊碼作為第二道去重防線
            text_hash = hashlib.md5(content.encode("utf-8")).hexdigest()[:12]
            return {
                "id": post_id,
                "hash": text_hash,
                "text": content,
                "images": imgs[:4]
            }
    return None

def get_latest_items():
    results = []
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(
            user_agent="Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/128.0.0.0 Safari/537.36"
        )
        page = context.new_page()

        # 抓取主頁最新一則（非置頂）貼文
        main_post = scrape_page(page, f"https://www.threads.net/@{TARGET_USER}")
        if main_post:
            results.append(main_post)

        # 抓取回覆頁最新一則（非置頂）內容
        reply_post = scrape_page(page, f"https://www.threads.net/@{TARGET_USER}/replies")
        if reply_post and all(r["id"] != reply_post["id"] for r in results):
            results.append(reply_post)

        browser.close()
    return results

def send_line_broadcast(post_data):
    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {LINE_TOKEN}"
    }
    messages = []
    # 直接傳送純文字，不加任何額外標註
    if post_data["text"]:
        messages.append({
            "type": "text",
            "text": post_data["text"]
        })
    # 直接傳送圖片本體（最多 4 張）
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
    items = get_latest_items()
    if not items:
        print("本次未抓取到任何內容。")
        exit(0)

    saved_records = []
    if os.path.exists(STATE_FILE):
        with open(STATE_FILE, "r", encoding="utf-8") as f:
            saved_records = [line.strip() for line in f.readlines() if line.strip()]

    updated = False
    for item in items:
        # 只要貼文 ID 或內容指紋任一項已存在紀錄中，就不再重複發送
        is_duplicate = any(
            item["id"] in rec or (item["text"] and item["hash"] in rec)
            for rec in saved_records
        )
        if not is_duplicate:
            print(f"發現新內容（ID: {item['id']}），直接轉發至 LINE...")
            send_line_broadcast(item)
            saved_records.insert(0, f"{item['id']}|{item['hash']}")
            updated = True
        else:
            print(f"內容無更新（ID: {item['id']} 已發送過）。")

    if updated:
        with open(STATE_FILE, "w", encoding="utf-8") as f:
            f.write("\n".join(saved_records[:40]))
