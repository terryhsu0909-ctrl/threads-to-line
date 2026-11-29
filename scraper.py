import os
import re
import json
import requests
from playwright.sync_api import sync_playwright

TARGET_USER = "0322yiannnn"
LINE_TOKEN = os.environ["LINE_TOKEN"]
STATE_FILE = "last_post.txt"

def clean_lines(raw_text, skip_user=None):
    lines = [line.strip() for line in raw_text.split('\n') if line.strip()]
    cleaned = []
    for line in lines:
        if skip_user and line == skip_user:
            continue
        if re.fullmatch(r"[\d,.]+[KkMm萬]?", line) or line in ["讚", "回覆", "轉發", "分享", "Like", "Reply", "Repost", "Share", "已釘選", "Pinned"]:
            continue
        if line.startswith("回覆") or line.startswith("Replying to"):
            continue
        cleaned.append(line)
    # 排除時間戳記（通常在帳號名下一行，如 1小時、30分鐘、2天、1h、30m）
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

def get_latest_items():
    results = []
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(
            user_agent="Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/128.0.0.0 Safari/537.36"
        )
        page = context.new_page()

        # --- 任務 A：抓取主頁原創貼文 ---
        page.goto(f"https://www.threads.net/@{TARGET_USER}", wait_until="networkidle", timeout=60000)
        page.wait_for_timeout(4000)
        for container in page.locator('div[data-pressable-container="true"]').all():
            text = container.inner_text()
            lines = [line.strip() for line in text.split('\n') if line.strip()]
            if len(lines) < 2 or "轉發" in lines[0] or "Reposted" in lines[0]:
                continue
            if any(line.startswith("回覆") or line.startswith("Replying to") for line in lines[:3]):
                continue

            post_id = None
            for link in container.locator('a[href*="/post/"]').all():
                href = link.get_attribute('href') or ""
                match = re.search(rf"/@{re.escape(TARGET_USER)}/post/([A-Za-z0-9_-]+)", href)
                if match:
                    post_id = match.group(1)
                    break
            if not post_id:
                continue

            content = clean_lines(text, skip_user=TARGET_USER)
            imgs = extract_images(container)
            if content or imgs:
                formatted_text = f"📢 @{TARGET_USER} 發布新貼文：\n\n{content}".strip()
                results.append({"id": post_id, "text": formatted_text, "images": imgs[:4]})
                break  # 只取最新 1 篇原創貼文

        # --- 任務 B：抓取最新留言（含被留言的原貼文與作者帳號） ---
        page.goto(f"https://www.threads.net/@{TARGET_USER}/replies", wait_until="networkidle", timeout=60000)
        page.wait_for_timeout(4000)
        containers = page.locator('div[data-pressable-container="true"]').all()
        
        for i, container in enumerate(containers):
            text = container.inner_text()
            lines = [line.strip() for line in text.split('\n') if line.strip()]
            if not lines or lines[0] != TARGET_USER:
                continue

            # 找出目標帳號這則留言的 ID
            reply_id = None
            for link in container.locator('a[href*="/post/"]').all():
                href = link.get_attribute('href') or ""
                match = re.search(rf"/@{re.escape(TARGET_USER)}/post/([A-Za-z0-9_-]+)", href)
                if match:
                    reply_id = match.group(1)
                    break
            if not reply_id:
                continue

            reply_content = clean_lines(text, skip_user=TARGET_USER)
            reply_imgs = extract_images(container)

            # 尋找緊鄰在上方（索引 i - 1）的「被留言原貼文」區塊
            parent_author = "未知帳號"
            parent_content = ""
            parent_imgs = []
            if i > 0:
                prev_container = containers[i - 1]
                prev_text = prev_container.inner_text()
                prev_lines = [line.strip() for line in prev_text.split('\n') if line.strip()]
                if prev_lines:
                    parent_author = prev_lines[0]
                    parent_content = clean_lines(prev_text, skip_user=parent_author)
                    parent_imgs = extract_images(prev_container)

            # 組合雙向標註格式
            msg_parts = [f"💬 @{TARGET_USER} 回覆了 @{parent_author} 的貼文："]
            if reply_content:
                msg_parts.append(f"\n【@{TARGET_USER} 留言】\n{reply_content}")
            if parent_content:
                msg_parts.append(f"\n────────────\n【原貼文｜@{parent_author}】\n{parent_content}")

            combined_imgs = (reply_imgs + parent_imgs)[:4]
            results.append({
                "id": f"reply_{reply_id}",
                "text": "\n".join(msg_parts).strip(),
                "images": combined_imgs
            })
            break  # 只取最新 1 則回覆

        browser.close()
    return results

def send_line_broadcast(post_data):
    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {LINE_TOKEN}"
    }
    messages = []
    if post_data["text"]:
        messages.append({"type": "text", "text": post_data["text"]})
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
        print("本次未抓取到任何新貼文或留言。")
        exit(0)

    saved_ids = []
    if os.path.exists(STATE_FILE):
        with open(STATE_FILE, "r", encoding="utf-8") as f:
            saved_ids = [line.strip() for line in f.readlines() if line.strip()]

    updated = False
    for item in items:
        if item["id"] not in saved_ids:
            print(f"發現新動態（ID: {item['id']}），發送通知...")
            send_line_broadcast(item)
            saved_ids.insert(0, item["id"])
            updated = True
        else:
            print(f"動態無更新（ID: {item['id']} 已發送過）。")

    if updated:
        with open(STATE_FILE, "w", encoding="utf-8") as f:
            f.write("\n".join(saved_ids[:40]))
