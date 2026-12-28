import os
import json
import time
import requests
from dotenv import load_dotenv
load_dotenv()


# ============ 配置 ============
# 1. 填入你官方生成的微信读书 API Key 改为了从虚拟环境获取
WEREAD_API_KEY = os.getenv("WEREAD_API_KEY")
GATEWAY_URL = "https://i.weread.qq.com/api/agent/gateway"
HEADERS = {
    "Authorization": f"Bearer {WEREAD_API_KEY}",
    "Content-Type": "application/json"
}
SAVE_DIR = "./weread_raw_json"
SYNCKEY_FILE = "./weread_synckeys.json"  # 存每本书的同步游标,用于增量
REQUEST_INTERVAL = 1.0   # 每次请求间隔(秒),防风控
REQUEST_TIMEOUT = 30     # 单次请求超时(秒)

os.makedirs(SAVE_DIR, exist_ok=True)


def call_gateway(api_name, params=None):
    """调用微信读书网关。出错返回 None。"""
    payload = {"api_name": api_name}
    if params:
        payload.update(params)
    try:
        resp = requests.post(GATEWAY_URL, json=payload,
                             headers=HEADERS, timeout=REQUEST_TIMEOUT)
        if resp.status_code == 200:
            data = resp.json()
            # 网关即使 200 也可能在 body 里报 errcode
            if isinstance(data, dict) and data.get("errcode", 0) != 0:
                print(f"   ⚠️ 接口 [{api_name}] 返回错误: {data.get('errmsg')}")
                return None
            return data
        else:
            print(f"   ⚠️ 请求失败 [{api_name}]: {resp.status_code} - {resp.text[:200]}")
            return None
    except requests.exceptions.Timeout:
        print(f"   ❌ 请求超时 [{api_name}](数据可能太大)")
        return None
    except Exception as e:
        print(f"   ❌ 请求异常 [{api_name}]: {e}")
        return None


def load_synckeys():
    """读取上次保存的 synckey(增量游标)"""
    if os.path.exists(SYNCKEY_FILE):
        with open(SYNCKEY_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    return {}


def save_synckeys(synckeys):
    with open(SYNCKEY_FILE, "w", encoding="utf-8") as f:
        json.dump(synckeys, f, ensure_ascii=False, indent=2)


def safe_filename(title, max_bytes=180):
    for ch in ['/', ' ', ':', '?', '|', '\\', '*', '"', '<', '>', '【', '】', '（', '）']:
        title = title.replace(ch, "_")
    # 按字节截断(中文每字3字节,留余量给 bookId 和 .json)
    encoded = title.encode("utf-8")
    if len(encoded) > max_bytes:
        title = encoded[:max_bytes].decode("utf-8", errors="ignore")
    return title


# def fetch_all_reviews(book_id):
#     """翻页拉取某本书的全部个人长笔记(注意参数是小写 bookid)"""
#     all_reviews = []
#     synckey = 0
#     while True:
#         data = call_gateway("/review/list/mine", {
#             "bookid": book_id,      # ← 小写
#             "count": 1000, # 100条过于小了
#             "synckey": synckey
#         })
#         time.sleep(REQUEST_INTERVAL)
#         if not data:
#             break
#         batch = data.get("reviews", [])
#         all_reviews.extend(batch)
#         # 没有更多了就停
#         if not data.get("hasMore") or not batch:
#             break
#         synckey = data.get("synckey", 0)
#         if synckey == 0:   # 拿不到新游标,防死循环
#             break
#     return all_reviews

def fetch_all_reviews(book_id):
    """拉取某本书的全部个人长笔记。
    注意:这个接口的 hasMore 不可信、synckey 不能翻页,
    所以直接用大 count 一次拉全。"""
    data = call_gateway("/review/list/mine", {
        "bookid": book_id,    # ← 必须小写
        "count": 1000         # 远大于任何一本书的笔记数,一次拉全
    })
    if not data:
        return []
    reviews = data.get("reviews", [])
    # 校验:实际拿到的 和 服务器说的总数 对不对得上
    total = data.get("totalCount", len(reviews))
    if len(reviews) < total:
        print(f"   ⚠️ 长笔记可能未拉全:{len(reviews)}/{total} 条,需把 count 调更大")
    return reviews


def sync_all_notes():
    print("🔄 获取有笔记的书籍列表...")
    # 注意:notebooks 默认每页 20,要拉全得翻页;这里先拉一大页
    notebook_data = call_gateway("/user/notebooks", {"count": 200})

    if not notebook_data or "books" not in notebook_data:
        print("❌ 未能获取书籍列表,请检查 API Key 是否正确。")
        return

    books = notebook_data.get("books", [])
    total = notebook_data.get("totalBookCount", len(books))
    print(f"📚 共 {total} 本有笔记的书,本次返回 {len(books)} 本,开始同步...\n")

    synckeys = load_synckeys()

    for item in books:
        book = item.get("book", {})
        book_id = str(book.get("bookId", ""))
        title = book.get("title", "未知书名")
        if not book_id:
            continue

        print(f"📖 《{title}》")

        # --- 划线 (bookmarklist) ---
        bm_data = call_gateway("/book/bookmarklist", {"bookId": book_id})
        time.sleep(REQUEST_INTERVAL)
        bookmarks = bm_data.get("updated", []) if bm_data else []

        # --- 个人长篇笔记 (review/list/mine,注意参数是小写 bookid!) ---
        review_data = call_gateway("/review/list/mine", {
            "bookid": book_id,   # ← 必须小写
            "count": 100
        })
        time.sleep(REQUEST_INTERVAL)
        # reviews = review_data.get("reviews", []) if review_data else []
        reviews = fetch_all_reviews(book_id)

        # --- 记录该书的 synckey(供以后做真增量用) ---
        if bm_data and "synckey" in bm_data:
            synckeys[book_id] = {
                "title": title,
                "bookmark_synckey": bm_data.get("synckey"),
                "review_synckey": review_data.get("synckey") if review_data else None,
                "last_sync": int(time.time())
            }

        # --- 打包保存 ---
        asset = {
            "book_meta": item,
            "book_bookmarks": bookmarks,
            "my_independent_notes": reviews
        }
        # file_path = os.path.join(SAVE_DIR, f"{safe_filename(title)}.json")
        file_path = os.path.join(SAVE_DIR, f"{safe_filename(title)}_{book_id}.json")
        with open(file_path, "w", encoding="utf-8") as f:
            json.dump(asset, f, ensure_ascii=False, indent=4)

        # --- 可见性:实际抓到多少条,空数据会报警 ---
        print(f"   ✓ 划线 {len(bookmarks)} 条,长笔记 {len(reviews)} 条")
        if len(bookmarks) == 0 and len(reviews) == 0:
            print(f"   ⚠️ 警告:两类都为空,请检查该书是否真有笔记")

    save_synckeys(synckeys)
    print(f"\n🎉 同步完成,文件在 {SAVE_DIR}/,游标已存到 {SYNCKEY_FILE}")


if __name__ == "__main__":
    sync_all_notes()
