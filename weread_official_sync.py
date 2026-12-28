import os
import argparse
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
DUPLICATE_DIR = "./weread_raw_json/_duplicates"  # 历史重复文件备份到这里
NOTEBOOK_PAGE_SIZE = 200  # 笔记本列表每页条数
SKILL_VERSION = "1.0.3"   # 网关要求上报的 skill 版本
REQUEST_INTERVAL = 1.0   # 每次请求间隔(秒),防风控
REQUEST_TIMEOUT = 30     # 单次请求超时(秒)

os.makedirs(SAVE_DIR, exist_ok=True)


def call_gateway(api_name, params=None):
    """调用微信读书网关。出错返回 None。"""
    payload = {"api_name": api_name, "skill_version": SKILL_VERSION}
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
    """拉取某本书的全部个人长笔记,返回 (reviews, synckey)。
    注意:这个接口的 hasMore 不可信、synckey 不能翻页,
    所以直接用大 count 一次拉全。
    (整个同步流程中只调用这里一次,不要在外面重复请求同一接口)"""
    data = call_gateway("/review/list/mine", {
        "bookid": book_id,    # ← 必须小写
        "count": 1000         # 远大于任何一本书的笔记数,一次拉全
    })
    if not data:
        return [], None
    reviews = data.get("reviews", [])
    # 校验:实际拿到的 和 服务器说的总数 对不对得上
    total = data.get("totalCount", len(reviews))
    if len(reviews) < total:
        print(f"   ⚠️ 长笔记可能未拉全:{len(reviews)}/{total} 条,需把 count 调更大")
    return reviews, data.get("synckey")


def fetch_notebooks():
    """翻页拉取所有有笔记的书(/user/notebooks 用 lastSort 翻页,不能只拉一页)。"""
    all_books = []
    last_sort = None
    while True:
        params = {"count": NOTEBOOK_PAGE_SIZE}
        if last_sort is not None:
            params["lastSort"] = last_sort
        data = call_gateway("/user/notebooks", params)
        if not data:
            break
        batch = data.get("books", [])
        all_books.extend(batch)
        if not data.get("hasMore") or not batch:
            break
        last_sort = batch[-1].get("sort")
        if last_sort is None:
            break
        time.sleep(REQUEST_INTERVAL)
    return all_books


def book_fingerprint(item):
    """用笔记本概览里的「数量 + 进度 + 最近笔记时间」做指纹，判断一本书是否有变化。
    - noteCount:        划线数（新增/删除划线会变）
    - reviewCount:      想法/点评数（新增想法会变）
    - bookmarkCount:    书签数
    - readingProgress:  阅读进度（新增阅读会变）
    - markedStatus:     读完/在读状态
    - sort:             最近笔记时间（编辑笔记通常会刷新它）
    - title:            书名（改名后文件也要跟着改）
    """
    book = item.get("book", {})
    return {
        "title": book.get("title"),
        "reviewCount": item.get("reviewCount"),
        "noteCount": item.get("noteCount"),
        "bookmarkCount": item.get("bookmarkCount"),
        "readingProgress": item.get("readingProgress"),
        "markedStatus": item.get("markedStatus"),
        "sort": item.get("sort"),
    }


def is_local_complete(file_path, item):
    """本地文件是否完整:文件里实际条数要和笔记本概览里的数量对得上。
    （以前用 count=100 拉过,会被截断；或某次超时返回空,都会在这里被查出来重新拉）"""
    try:
        with open(file_path, encoding="utf-8") as f:
            data = json.load(f)
    except Exception:
        return False
    meta = data.get("book_meta") or {}
    note_count = item.get("noteCount")
    review_count = item.get("reviewCount")
    if note_count is not None and len(data.get("book_bookmarks", [])) != note_count:
        return False
    if review_count is not None and len(data.get("my_independent_notes", [])) != review_count:
        return False
    # 保存的元信息也要是最新的（书名/进度等）
    return meta.get("readingProgress") == item.get("readingProgress") and \
        meta.get("sort") == item.get("sort")


def raw_filename(title, book_id):
    """统一文件名:{安全书名}_{bookId}.json(bookId 唯一,防重名/改名)。"""
    return f"{safe_filename(title)}_{book_id}.json"


def _read_bookid(path):
    """从已保存的 json 里读 bookId,读不出来返回 None。"""
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except Exception:
        return None
    if not isinstance(data, dict):
        return None
    bid = (data.get("book_meta") or {}).get("book", {}).get("bookId")
    return str(bid) if bid else None


def cleanup_duplicate_files():
    """按 bookId 去重:同一本书只保留一个文件,多余的移到 _duplicates/ 备份。"""
    groups = {}
    for fn in sorted(os.listdir(SAVE_DIR)):
        p = os.path.join(SAVE_DIR, fn)
        if not fn.endswith(".json") or not os.path.isfile(p):
            continue
        bid = _read_bookid(p)
        if bid:
            groups.setdefault(bid, []).append(p)

    moved = 0
    for bid, paths in groups.items():
        if len(paths) <= 1:
            continue
        # 优先保留带 _bookId 后缀的(新命名规范),同规范时保留最新的
        paths.sort(
            key=lambda p: (
                os.path.basename(p)[:-5].endswith(f"_{bid}"),
                os.path.getmtime(p),
            ),
            reverse=True,
        )
        os.makedirs(DUPLICATE_DIR, exist_ok=True)
        for p in paths[1:]:
            dst = os.path.join(DUPLICATE_DIR, os.path.basename(p))
            os.replace(p, dst)
            moved += 1
            print(f"   🧹 重复文件已备份: {os.path.basename(p)} → {DUPLICATE_DIR}/")
    if moved:
        print(f"🧹 共清理 {moved} 个重复 json 文件\n")
    return moved


def needs_sync(item, file_path, prev, force=False, stale_days=7):
    """判断一本书是否需要重新拉取;需要时返回原因字符串,不需要返回 None。

    变化信号（按成本从低到高）:
      1. 概览指纹变化:noteCount/reviewCount/readingProgress/markedStatus/sort 任一变化
      2. 本地文件缺失或不完整（条数对不上概览的数量）
      3. 距上次同步超过 stale_days 天 → 兜底刷新（防「只改内容不改数量」漏检）
      4. --force 强制 / --book 指定
    """
    if force:
        return "强制刷新"
    if not os.path.exists(file_path):
        return "本地无文件"
    if not prev.get("fingerprint"):
        return "无指纹记录"
    if prev.get("fingerprint") != book_fingerprint(item):
        # 细分一下是什么变了,方便排查
        old = prev.get("fingerprint") or {}
        diff = [
            k for k in ("title", "noteCount", "reviewCount", "readingProgress", "markedStatus", "sort")
            if old.get(k) != book_fingerprint(item).get(k)
        ]
        return f"有变化: {', '.join(diff) or 'bookmarkCount'}"
    if not is_local_complete(file_path, item):
        return "本地文件不完整"
    last = prev.get("last_sync") or 0
    if stale_days and time.time() - last > stale_days * 86400:
        return f"距上次同步超过 {stale_days} 天"
    return None


def sync_all_notes(force=False, stale_days=7, only_books=None):
    # 先清理历史遗留的重复文件(旧命名 {书名}.json 等)
    cleanup_duplicate_files()

    print("🔄 获取有笔记的书籍列表...")
    books = fetch_notebooks()
    if not books:
        print("❌ 未能获取书籍列表,请检查 API Key 是否正确。")
        return

    print(f"📚 共 {len(books)} 本有笔记的书,开始同步...\n")

    synckeys = load_synckeys()
    skipped_books = 0
    updated_books = 0

    for item in books:
        book = item.get("book", {})
        book_id = str(book.get("bookId", ""))
        title = book.get("title", "未知书名")
        if not book_id:
            continue
        # --book 只同步指定的书（书名片段或 bookId 匹配）
        if only_books and not any(k in book_id or k in title for k in only_books):
            continue

        file_path = os.path.join(SAVE_DIR, raw_filename(title, book_id))
        prev = synckeys.get(book_id, {})

        reason = needs_sync(item, file_path, prev, force=force, stale_days=stale_days)
        if reason is None:
            skipped_books += 1
            print(f"⏭️  《{title}》 未变化,跳过")
            continue

        print(f"📖 《{title}》 ({reason})")
        fp = book_fingerprint(item)

        # --- 划线 (bookmarklist) ---
        bm_data = call_gateway("/book/bookmarklist", {"bookId": book_id})
        time.sleep(REQUEST_INTERVAL)
        bookmarks = bm_data.get("updated", []) if bm_data else []

        # --- 个人长篇笔记 (review/list/mine,只在这里请求一次) ---
        reviews, review_synckey = fetch_all_reviews(book_id)
        time.sleep(REQUEST_INTERVAL)

        # --- 记录游标 + 指纹(供下次判断是否需要重新拉) ---
        synckeys[book_id] = {
            "title": title,
            "bookmark_synckey": bm_data.get("synckey") if bm_data else None,
            "review_synckey": review_synckey,
            "fingerprint": fp,
            "last_sync": int(time.time()),
        }

        # --- 打包保存(统一命名 {书名}_{bookId}.json) ---
        asset = {
            "book_meta": item,
            "book_bookmarks": bookmarks,
            "my_independent_notes": reviews
        }
        with open(file_path, "w", encoding="utf-8") as f:
            json.dump(asset, f, ensure_ascii=False, indent=4)
        updated_books += 1

        # --- 可见性:实际抓到多少条,空数据会报警 ---
        print(f"   ✓ 划线 {len(bookmarks)} 条,长笔记 {len(reviews)} 条")
        if len(bookmarks) == 0 and len(reviews) == 0:
            print(f"   ⚠️ 警告:两类都为空,请检查该书是否真有笔记")

    # 兜底:书名变化/旧命名残留 → 同一本书只留最新的那一份
    cleanup_duplicate_files()

    save_synckeys(synckeys)
    print(f"\n🎉 同步完成: 更新 {updated_books} 本,跳过 {skipped_books} 本(未变化)")
    print(f"   文件在 {SAVE_DIR}/,游标已存到 {SYNCKEY_FILE}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="同步微信读书笔记到本地 json")
    parser.add_argument("--force", action="store_true", help="忽略变化判定,强制重新拉取所有书")
    parser.add_argument("--stale-days", type=int, default=7,
                        help="距上次同步超过 N 天就强制刷新一次(防纯编辑漏检,0=关闭)")
    parser.add_argument("--book", action="append", default=None,
                        help="只同步指定书(书名片段或 bookId,可多次传)")
    args = parser.parse_args()
    sync_all_notes(force=args.force, stale_days=args.stale_days, only_books=args.book)