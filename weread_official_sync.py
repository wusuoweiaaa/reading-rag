"""微信读书同步：拉取划线/想法/阅读统计，保存到本地 JSON。

用法:
    uv run python weread_official_sync.py [--force] [--stale-days N] [--book 名称]
"""

import argparse
import json
import os
import time
from pathlib import Path
from typing import Any

import requests
from dotenv import load_dotenv

from jsonio import read_json, write_json_atomic

load_dotenv()


# ============ 配置 ============
# 1. 填入你官方生成的微信读书 API Key 改为了从虚拟环境获取
WEREAD_API_KEY = os.getenv("WEREAD_API_KEY")
GATEWAY_URL = "https://i.weread.qq.com/api/agent/gateway"
HEADERS = {
    "Authorization": f"Bearer {WEREAD_API_KEY}",
    "Content-Type": "application/json",
}
SAVE_DIR = Path(os.getenv("WEREAD_RAW_DIR", "./weread_raw_json"))
SYNCKEY_FILE = Path(os.getenv("WEREAD_SYNCKEY_FILE", "./weread_synckeys.json"))
STATS_FILE = Path(os.getenv("WEREAD_STATS_FILE", "./weread_stats.json"))
SHELF_FILE = Path(os.getenv("WEREAD_SHELF_FILE", "./weread_shelf.json"))
READINFO_FILE = Path(os.getenv("WEREAD_READINFO_FILE", "./weread_readinfo.json"))
BOOKINFO_FILE = Path(os.getenv("WEREAD_BOOKINFO_FILE", "./weread_bookinfo.json"))
DUPLICATE_DIR = SAVE_DIR / "_duplicates"  # 历史重复文件备份到这里
NOTEBOOK_PAGE_SIZE = 200  # 笔记本列表每页条数
SKILL_VERSION = "1.0.3"   # 网关要求上报的 skill 版本
REQUEST_INTERVAL = 1.0    # 每次请求间隔(秒),防风控
REQUEST_TIMEOUT = 30      # 单次请求超时(秒)
MAX_STATS_YEARS = 5       # 阅读统计最多回溯几年

SAVE_DIR.mkdir(parents=True, exist_ok=True)

# 判断一本书是否有变化时比较的字段
FINGERPRINT_KEYS = (
    "title",
    "reviewCount",
    "noteCount",
    "bookmarkCount",
    "readingProgress",
    "markedStatus",
    "sort",
)


def _stamp() -> str:
    """当前时间 HH:MM:SS，给日志打时间点用。

    Returns:
        时间字符串。
    """
    return time.strftime("%H:%M:%S")


def call_gateway(
    api_name: str, params: dict[str, Any] | None = None
) -> dict[str, Any] | None:
    """调用微信读书网关。

    Args:
        api_name: 网关接口名，例如 ``/user/notebooks``。
        params: 业务参数，会平铺到请求 body 顶层。

    Returns:
        成功时返回回包 dict；HTTP 非 200、超时、异常或 ``errcode`` 非 0 时返回 None。
    """
    payload: dict[str, Any] = {"api_name": api_name, "skill_version": SKILL_VERSION}
    if params:
        payload.update(params)
    try:
        resp = requests.post(
            GATEWAY_URL, json=payload, headers=HEADERS, timeout=REQUEST_TIMEOUT
        )
    except requests.exceptions.Timeout:
        print(f"   ❌ 请求超时 [{api_name}](数据可能太大)")
        return None
    except requests.RequestException as exc:
        print(f"   ❌ 请求异常 [{api_name}]: {exc}")
        return None

    if resp.status_code != 200:
        print(f"   ⚠️ 请求失败 [{api_name}]: {resp.status_code} - {resp.text[:200]}")
        return None

    try:
        data = resp.json()
    except ValueError as exc:
        print(f"   ❌ 回包不是合法 JSON [{api_name}]: {exc}")
        return None

    # 网关即使 200 也可能在 body 里报 errcode
    if isinstance(data, dict) and data.get("errcode", 0) != 0:
        print(f"   ⚠️ 接口 [{api_name}] 返回错误: {data.get('errmsg')}")
        return None
    return data


def load_synckeys() -> dict[str, Any]:
    """读取上次保存的 synckey（增量游标）。

    Returns:
        游标 dict；文件不存在或损坏时返回空 dict。
    """
    try:
        with SYNCKEY_FILE.open(encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def save_synckeys(synckeys: dict[str, Any]) -> None:
    """保存 synckey（增量游标）到本地文件。

    Args:
        synckeys: 以 bookId 为 key 的游标 dict。
    """
    write_json_atomic(SYNCKEY_FILE, synckeys, indent=2)


def safe_filename(title: str, max_bytes: int = 180) -> str:
    """把书名转成合法文件名：替换非法字符并按字节截断。

    Args:
        title: 原始书名。
        max_bytes: 截断前的最大 UTF-8 字节数。

    Returns:
        可用于文件名的字符串。
    """
    for ch in ["/", " ", ":", "?", "|", "\\", "*", '"', "<", ">", "【", "】", "（", "）"]:
        title = title.replace(ch, "_")
    # 按字节截断(中文每字3字节,留余量给 bookId 和 .json)
    encoded = title.encode("utf-8")
    if len(encoded) > max_bytes:
        title = encoded[:max_bytes].decode("utf-8", errors="ignore")
    return title


def fetch_all_reviews(book_id: str) -> tuple[list[dict[str, Any]], int | None]:
    """拉取某本书的全部个人长笔记。

    注意：这个接口的 hasMore 不可信、synckey 不能翻页，所以直接用大 count 一次拉全；
    整个同步流程中只调用这里一次，不要在外面重复请求同一接口。

    Args:
        book_id: 书籍 ID。

    Returns:
        (reviews 列表, 回包中的 synckey)
    """
    data = call_gateway(
        "/review/list/mine",
        {"bookid": book_id, "count": 1000},  # bookid 必须小写
    )
    if not data:
        return [], None
    reviews = data.get("reviews", [])
    total = data.get("totalCount", len(reviews))
    if len(reviews) < total:
        print(f"   ⚠️ 长笔记可能未拉全:{len(reviews)}/{total} 条,需把 count 调更大")
    return reviews, data.get("synckey")


def fetch_notebooks() -> list[dict[str, Any]]:
    """翻页拉取所有有笔记的书。

    /user/notebooks 用 lastSort 游标翻页，不能只拉一页。

    Returns:
        /user/notebooks 返回的 books 条目列表。
    """
    all_books: list[dict[str, Any]] = []
    last_sort: int | None = None
    while True:
        params: dict[str, Any] = {"count": NOTEBOOK_PAGE_SIZE}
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


def fetch_shelf() -> list[dict[str, Any]] | None:
    """抓取书架上的电子书列表（/shelf/sync，一次返回全部）。

    Returns:
        书架 books 数组；接口失败返回 None。
    """
    data = call_gateway("/shelf/sync")
    if not data:
        return None
    return data.get("books", [])


def fetch_progress(book_id: str) -> dict[str, Any] | None:
    """抓取某本书的阅读进度（/book/getprogress）。

    注意：progress 是 0-100 的整数，1 表示 1%，只有 100 才代表读完。

    Args:
        book_id: 书籍 ID。

    Returns:
        进度 dict（progress/updateTime/recordReadingTime/finishTime/isStartReading）；
        失败返回 None。
    """
    data = call_gateway("/book/getprogress", {"bookId": book_id})
    if not data:
        return None
    return data.get("book") or {}


def sync_shelf(notebook_ids: set[str]) -> dict[str, Any] | None:
    """抓书架，并给「读完但没笔记」的书补阅读进度。

    有笔记的书用 /user/notebooks 里的 readingProgress 就够了；书架书本身没有进度字段，
    只对 finishReading=1 的书逐本调 /book/getprogress；上次已补过且书目信息没变的直接复用缓存。

    Args:
        notebook_ids: 有笔记的 bookId 集合。

    Returns:
        {"fetched_at", "books", "progress"}；书架接口失败返回 None。
    """
    previous = read_json(SHELF_FILE)
    if not isinstance(previous, dict):
        previous = {}
    previous_progress = previous.get("progress") or {}
    previous_books = {
        str(book.get("bookId") or ""): book for book in previous.get("books") or []
    }

    print(f"\n📚 抓取书架... [{_stamp()}]")
    shelf_books = fetch_shelf()
    if shelf_books is None:
        print("   ⚠️ 书架接口失败，跳过")
        return None
    time.sleep(REQUEST_INTERVAL)

    progress: dict[str, dict[str, Any]] = {}
    fetched = 0
    for shelf_book in shelf_books:
        book_id = str(shelf_book.get("bookId") or "")
        if not book_id or book_id in notebook_ids:
            continue
        if shelf_book.get("finishReading") != 1:
            continue
        cached = previous_progress.get(book_id)
        cached_book = previous_books.get(book_id) or {}
        unchanged = (
            cached
            and cached_book.get("readUpdateTime") == shelf_book.get("readUpdateTime")
        )
        if unchanged:
            progress[book_id] = cached
            continue
        payload = fetch_progress(book_id)
        time.sleep(REQUEST_INTERVAL)
        if payload:
            progress[book_id] = payload
            fetched += 1

    print(
        f"   ✓ 书架 {len(shelf_books)} 本,读完且无笔记补进度 {fetched} 本"
        f"(缓存 {len(progress) - fetched} 本)"
    )
    return {"fetched_at": int(time.time()), "books": shelf_books, "progress": progress}


def fetch_bookinfo(book_id: str) -> dict[str, Any] | None:
    """抓书籍详情（/book/info）：只留简介和评分这几个几乎不变的字段。

    Args:
        book_id: 书籍 ID。

    Returns:
        详情 dict；接口失败返回 None。
    """
    data = call_gateway("/book/info", {"bookId": book_id})
    if not data:
        return None
    return {
        "intro": data.get("intro") or "",
        "rating": data.get("newRating"),
        "ratingCount": data.get("newRatingCount"),
        "isbn": data.get("isbn"),
        "publisher": data.get("publisher"),
        "wordCount": data.get("wordCount"),
    }


def sync_bookinfo(
    notebook_items: list[dict[str, Any]], shelf_books: list[dict[str, Any]]
) -> dict[str, Any]:
    """抓书名简介/评分；抓过一次就缓存（这些字段几乎不变，不需要天天重拉）。

    Args:
        notebook_items: /user/notebooks 返回的条目列表。
        shelf_books: /shelf/sync 返回的书架条目列表。

    Returns:
        {"fetched_at", "books": {bookId: {intro, rating, ...}}}。
    """
    previous = read_json(BOOKINFO_FILE)
    if not isinstance(previous, dict):
        previous = {}
    previous_books = previous.get("books") or {}

    book_ids: list[str] = []
    for item in notebook_items:
        book_id = str((item.get("book") or {}).get("bookId") or "")
        if book_id:
            book_ids.append(book_id)
    notebook_ids = set(book_ids)
    for shelf_book in shelf_books:
        book_id = str(shelf_book.get("bookId") or "")
        if book_id and book_id not in notebook_ids:
            book_ids.append(book_id)

    print(f"\n📖 抓取书籍简介与评分... [{_stamp()}]")
    fetched_count = 0
    cached_count = 0
    result_books: dict[str, Any] = {}
    total = len(book_ids)
    for index, book_id in enumerate(book_ids, start=1):
        cached = previous_books.get(book_id)
        if cached:
            result_books[book_id] = cached
            cached_count += 1
            continue
        info = fetch_bookinfo(book_id)
        time.sleep(REQUEST_INTERVAL)
        if info is None:
            continue
        info["fetched_at"] = int(time.time())
        result_books[book_id] = info
        fetched_count += 1
        if fetched_count % 25 == 0:
            print(f"   … 已抓 {fetched_count} 本 (第 {index}/{total} 本)")

    print(f"   ✓ 读取 {fetched_count} 本, 缓存复用 {cached_count} 本")
    return {"fetched_at": int(time.time()), "books": result_books}


def fetch_readinfo(book_id: str) -> dict[str, Any] | None:
    """抓取单本书的阅读时长信息（/book/readinfo）。

    回包里时长在 readingTime（秒）、逐日明细在 readDetail；这里只留书架卡片需要
    的汇总字段，不保存逐日明细，避免缓存文件过大。

    Args:
        book_id: 书籍 ID。

    Returns:
        汇总 dict；接口失败返回 None。
    """
    data = call_gateway("/book/readinfo", {"bookId": book_id})
    if not data:
        return None
    detail = data.get("readDetail") or {}
    reading_time = data.get("readingTime")
    if reading_time is None:
        reading_time = detail.get("totalReadingTime")
    read_day = data.get("totalReadDay")
    if read_day is None:
        read_day = detail.get("totalReadDay")
    progress = data.get("readingProgress")
    return {
        "readingTime": int(reading_time or 0),
        "totalReadDay": int(read_day or 0),
        "readingProgress": int(progress) if progress is not None else None,
        "lastReadingDate": detail.get("lastReadingDate"),
        "beginReadingDate": detail.get("beginReadingDate"),
    }


def readinfo_stamp(
    notebook_item: dict[str, Any] | None, shelf_book: dict[str, Any] | None
) -> str:
    """构造单本时长的缓存新鲜度标记。

    进度或最近阅读时间变了就必须重拉；不变时直接复用上次缓存，避免每天几百次请求。

    Args:
        notebook_item: 笔记本概览里的同一本书（可能没有）。
        shelf_book: 书架里的同一本书（可能没有）。

    Returns:
        标记字符串。
    """
    progress = (notebook_item or {}).get("readingProgress")
    read_update_time = (shelf_book or {}).get("readUpdateTime")
    finish_reading = (shelf_book or {}).get("finishReading")
    return f"{progress}|{read_update_time}|{finish_reading}"


def sync_readinfo(
    notebook_items: list[dict[str, Any]], shelf_books: list[dict[str, Any]]
) -> dict[str, Any]:
    """给每本书补单本阅读时长；首次全量约每本 1 秒，之后只增量重拉变化的书。

    Args:
        notebook_items: /user/notebooks 返回的条目列表。
        shelf_books: /shelf/sync 返回的书架条目列表。

    Returns:
        {"fetched_at", "books": {bookId: {readingTime, totalReadDay, ...}}}。
    """
    previous = read_json(READINFO_FILE)
    if not isinstance(previous, dict):
        previous = {}
    previous_books = previous.get("books") or {}

    notebook_by_id: dict[str, dict[str, Any]] = {}
    for item in notebook_items:
        book_id = str((item.get("book") or {}).get("bookId") or "")
        if book_id:
            notebook_by_id[book_id] = item
    shelf_by_id: dict[str, dict[str, Any]] = {}
    for shelf_book in shelf_books:
        book_id = str(shelf_book.get("bookId") or "")
        if book_id:
            shelf_by_id[book_id] = shelf_book

    print(f"\n⏱️ 抓取单本阅读时长... [{_stamp()}]")
    fetched_count = 0
    cached_count = 0
    result_books: dict[str, Any] = {}
    all_ids = list(notebook_by_id) + [
        book_id for book_id in shelf_by_id if book_id not in notebook_by_id
    ]
    total = len(all_ids)
    for index, book_id in enumerate(all_ids, start=1):
        stamp = readinfo_stamp(notebook_by_id.get(book_id), shelf_by_id.get(book_id))
        cached = previous_books.get(book_id)
        if cached and cached.get("stamp") == stamp:
            result_books[book_id] = cached
            cached_count += 1
            continue
        info = fetch_readinfo(book_id)
        time.sleep(REQUEST_INTERVAL)
        if info is None:
            continue
        info["stamp"] = stamp
        info["fetched_at"] = int(time.time())
        result_books[book_id] = info
        fetched_count += 1
        if fetched_count % 25 == 0:
            print(f"   … 已抓 {fetched_count} 本 (第 {index}/{total} 本)")

    print(f"   ✓ 读取 {fetched_count} 本, 缓存复用 {cached_count} 本")
    return {"fetched_at": int(time.time()), "books": result_books}


def fetch_readdata(mode: str, base_time: int = 0) -> dict[str, Any] | None:
    """调用 /readdata/detail 获取某个固定周期的阅读统计。

    Args:
        mode: weekly / monthly / annually / overall。
        base_time: 基准时间戳，0 表示当前周期。

    Returns:
        回包 dict；失败返回 None。
    """
    params: dict[str, Any] = {"mode": mode}
    if base_time:
        params["baseTime"] = base_time
    return call_gateway("/readdata/detail", params)


def stats_years(overall: dict[str, Any], current_year: int) -> list[int]:
    """计算需要抓取 annual 统计的年份列表（最多回溯 MAX_STATS_YEARS 年）。

    Args:
        overall: overall 模式的阅读统计回包（用 registTime 判断注册年份）。
        current_year: 当前年份。

    Returns:
        升序年份列表。
    """
    regist_time = overall.get("registTime") or 0
    try:
        regist_year = time.localtime(int(regist_time)).tm_year
    except (TypeError, ValueError, OSError):
        regist_year = current_year
    start_year = max(regist_year, current_year - MAX_STATS_YEARS + 1)
    return list(range(start_year, current_year + 1))


def fetch_reading_stats(
    current_year: int | None = None, fetched_at: int | None = None
) -> dict[str, Any]:
    """抓取阅读统计：overall + 每年 annually（含日级热力图数据）+ 当前 monthly。

    Args:
        current_year: 当前年份，默认取系统时间（测试时传固定值）。
        fetched_at: 抓取时间戳，默认取系统时间（测试时传固定值）。

    Returns:
        原始统计 dict：{fetched_at, overall, monthly, by_year}。
    """
    year = current_year or time.localtime().tm_year
    overall = fetch_readdata("overall")
    time.sleep(REQUEST_INTERVAL)

    by_year: dict[str, dict[str, Any]] = {}
    if overall:
        for target_year in stats_years(overall, year):
            jan_first = int(time.mktime((target_year, 1, 1, 0, 0, 0, 0, 0, -1)))
            year_data = fetch_readdata("annually", jan_first)
            time.sleep(REQUEST_INTERVAL)
            if year_data:
                by_year[str(target_year)] = year_data

    monthly = fetch_readdata("monthly")
    return {
        "fetched_at": fetched_at if fetched_at is not None else int(time.time()),
        "overall": overall,
        "monthly": monthly,
        "by_year": by_year,
    }


def book_fingerprint(item: dict[str, Any]) -> dict[str, Any]:
    """用笔记本概览里的「数量 + 进度 + 最近笔记时间」做指纹，判断一本书是否有变化。

    Args:
        item: /user/notebooks 返回的单本书条目。

    Returns:
        指纹 dict，字段含义：
            title: 书名（改名后文件也要跟着改）
            reviewCount: 想法/点评数
            noteCount: 划线数
            bookmarkCount: 书签数
            readingProgress: 阅读进度
            markedStatus: 读完/在读状态
            sort: 最近笔记时间（编辑笔记通常会刷新它）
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


def check_local_file(path: Path, item: dict[str, Any]) -> tuple[bool, bool]:
    """检查已保存的原始文件是否完整、是否带章节信息。

    完整 = 文件里的划线条数/想法条数与笔记本概览一致，且保存的 readingProgress/sort
    与最新概览一致（以前用 count=100 截断过的旧文件会被查出来重新拉）。

    Args:
        path: 原始 json 文件路径。
        item: /user/notebooks 返回的单本书条目。

    Returns:
        (是否完整, 是否含 book_chapters 章节信息)
    """
    try:
        with path.open(encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, json.JSONDecodeError):
        return False, False
    if not isinstance(data, dict):
        return False, False

    meta = data.get("book_meta") or {}
    note_count = item.get("noteCount")
    review_count = item.get("reviewCount")
    if note_count is not None and len(data.get("book_bookmarks", [])) != note_count:
        return False, False
    if review_count is not None and len(data.get("my_independent_notes", [])) != review_count:
        return False, False
    if meta.get("readingProgress") != item.get("readingProgress"):
        return False, False
    if meta.get("sort") != item.get("sort"):
        return False, False
    return True, "book_chapters" in data


def raw_filename(title: str, book_id: str) -> str:
    """统一原始数据文件名：{安全书名}_{bookId}.json（bookId 唯一，防重名/改名）。

    Args:
        title: 书名。
        book_id: 书籍 ID。

    Returns:
        文件名（不含目录）。
    """
    return f"{safe_filename(title)}_{book_id}.json"


def _read_bookid(path: Path) -> str | None:
    """从已保存的 json 里读 bookId。

    Args:
        path: 原始 json 文件路径。

    Returns:
        bookId 字符串；读不出来返回 None。
    """
    try:
        with path.open(encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, json.JSONDecodeError):
        return None
    if not isinstance(data, dict):
        return None
    book_id = (data.get("book_meta") or {}).get("book", {}).get("bookId")
    return str(book_id) if book_id else None


def cleanup_duplicate_files() -> int:
    """按 bookId 去重：同一本书只保留一个文件，多余的移到 _duplicates/ 备份。

    保留优先级：文件名带 _{bookId} 后缀（规范命名）优先，其次修改时间新的优先。

    Returns:
        被移动到备份目录的文件数。
    """
    groups: dict[str, list[Path]] = {}
    for path in sorted(SAVE_DIR.glob("*.json")):
        book_id = _read_bookid(path)
        if book_id:
            groups.setdefault(book_id, []).append(path)

    moved = 0
    for book_id, paths in groups.items():
        if len(paths) <= 1:
            continue
        paths.sort(
            key=lambda p: (p.stem.endswith(f"_{book_id}"), p.stat().st_mtime),
            reverse=True,
        )
        DUPLICATE_DIR.mkdir(parents=True, exist_ok=True)
        for path in paths[1:]:
            path.replace(DUPLICATE_DIR / path.name)
            moved += 1
            print(f"   🧹 重复文件已备份: {path.name} → {DUPLICATE_DIR}/")
    if moved:
        print(f"🧹 共清理 {moved} 个重复 json 文件\n")
    return moved


def needs_sync(
    item: dict[str, Any],
    file_path: Path,
    prev: dict[str, Any],
    force: bool = False,
    stale_days: int = 7,
) -> str | None:
    """判断一本书是否需要重新拉取；需要时返回原因字符串，不需要返回 None。

    变化信号（按成本从低到高）：
        1. --force 强制
        2. 本地文件不存在 / 无指纹记录
        3. 概览指纹变化（数量、进度、最近笔记时间等）
        4. 本地文件不完整（条数对不上概览）或缺少章节信息
        5. 距上次同步超过 stale_days 天（兜底，防「只改内容不改数量」漏检）

    Args:
        item: /user/notebooks 返回的单本书条目。
        file_path: 本地原始 json 文件路径。
        prev: synckeys 里这本书上次的记录。
        force: 是否忽略变化判定强制刷新。
        stale_days: 超过多少天强制刷新，0 表示关闭。

    Returns:
        需要同步时返回原因字符串；不需要时返回 None。
    """
    if force:
        return "强制刷新"
    if not file_path.exists():
        return "本地无文件"
    if not prev.get("fingerprint"):
        return "无指纹记录"

    new_fingerprint = book_fingerprint(item)
    old_fingerprint = prev.get("fingerprint") or {}
    if old_fingerprint != new_fingerprint:
        changed_keys = [
            key
            for key in FINGERPRINT_KEYS
            if old_fingerprint.get(key) != new_fingerprint.get(key)
        ]
        return f"有变化: {', '.join(changed_keys) or '未知字段'}"

    complete, has_chapters = check_local_file(file_path, item)
    if not complete:
        return "本地文件不完整"
    if not has_chapters:
        return "缺少章节信息"

    last_sync = prev.get("last_sync") or 0
    if stale_days and time.time() - last_sync > stale_days * 86400:
        return f"距上次同步超过 {stale_days} 天"
    return None


def sync_all_notes(
    force: bool = False, stale_days: int = 7, only_books: list[str] | None = None
) -> None:
    """同步所有有笔记的书，并抓取阅读统计。

    Args:
        force: 忽略变化判定，强制重新拉取所有书。
        stale_days: 距上次同步超过该天数则强制刷新；0 表示关闭兜底刷新。
        only_books: 只同步书名或 bookId 匹配这些关键字的书。
    """
    # 先清理历史遗留的重复文件(旧命名 {书名}.json 等)
    cleanup_duplicate_files()

    print(f"🔄 获取有笔记的书籍列表... [{_stamp()}]")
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
        if only_books and not any(key in book_id or key in title for key in only_books):
            continue

        file_path = SAVE_DIR / raw_filename(title, book_id)
        prev = synckeys.get(book_id, {})

        reason = needs_sync(item, file_path, prev, force=force, stale_days=stale_days)
        if reason is None:
            skipped_books += 1
            print(f"⏭️  《{title}》 未变化,跳过")
            continue

        print(f"📖 《{title}》 ({reason})")
        fingerprint = book_fingerprint(item)

        # --- 划线 + 章节 (bookmarklist) ---
        bm_data = call_gateway("/book/bookmarklist", {"bookId": book_id})
        time.sleep(REQUEST_INTERVAL)
        bookmarks = bm_data.get("updated", []) if bm_data else []
        chapters = bm_data.get("chapters", []) if bm_data else []

        # --- 个人长篇笔记 (review/list/mine,只在这里请求一次) ---
        reviews, review_synckey = fetch_all_reviews(book_id)
        time.sleep(REQUEST_INTERVAL)

        # --- 记录游标 + 指纹(供下次判断是否需要重新拉) ---
        synckeys[book_id] = {
            "title": title,
            "bookmark_synckey": bm_data.get("synckey") if bm_data else None,
            "review_synckey": review_synckey,
            "fingerprint": fingerprint,
            "last_sync": int(time.time()),
        }

        # --- 打包保存(统一命名 {书名}_{bookId}.json) ---
        asset = {
            "book_meta": item,
            "book_chapters": chapters,
            "book_bookmarks": bookmarks,
            "my_independent_notes": reviews,
        }
        write_json_atomic(file_path, asset, indent=4)
        updated_books += 1

        # --- 可见性:实际抓到多少条,空数据会报警 ---
        print(
            f"   ✓ 划线 {len(bookmarks)} 条,章节 {len(chapters)} 个,"
            f"长笔记 {len(reviews)} 条"
        )
        if len(bookmarks) == 0 and len(reviews) == 0:
            print("   ⚠️ 警告:两类都为空,请检查该书是否真有笔记")

    # 兜底:书名变化/旧命名残留 → 同一本书只留最新的那一份
    cleanup_duplicate_files()
    save_synckeys(synckeys)

    notebook_ids = {
        str((item.get("book") or {}).get("bookId") or "")
        for item in books
        if (item.get("book") or {}).get("bookId")
    }
    shelf = sync_shelf(notebook_ids)
    if shelf is not None:
        write_json_atomic(SHELF_FILE, shelf, indent=2)

    if only_books:
        print("\n⏱️ --book 模式，跳过单本阅读时长与书籍详情抓取")
    else:
        shelf_books = (shelf or {}).get("books") or []
        readinfo = sync_readinfo(books, shelf_books)
        write_json_atomic(READINFO_FILE, readinfo, indent=2)
        bookinfo = sync_bookinfo(books, shelf_books)
        write_json_atomic(BOOKINFO_FILE, bookinfo, indent=2)

    print(f"\n📊 抓取阅读统计... [{_stamp()}]")
    stats = fetch_reading_stats()
    write_json_atomic(STATS_FILE, stats, indent=2)
    overall = stats.get("overall") or {}
    if overall:
        print(
            f"   ✓ 累计阅读 {overall.get('totalReadTime', 0)} 秒,"
            f"覆盖 {len(stats.get('by_year', {}))} 个年份"
        )
    else:
        print("   ⚠️ 阅读统计为空,请检查 /readdata/detail 返回")

    print(f"\n🎉 同步完成: 更新 {updated_books} 本,跳过 {skipped_books} 本(未变化) [{_stamp()}]")
    print(f"   原始数据 {SAVE_DIR}/,游标 {SYNCKEY_FILE},统计 {STATS_FILE},书架 {SHELF_FILE}")
    print(f"   单本时长 {READINFO_FILE}")
    print(f"   书籍详情 {BOOKINFO_FILE}")


def main() -> None:
    """命令行入口。"""
    parser = argparse.ArgumentParser(description="同步微信读书笔记到本地 json")
    parser.add_argument("--force", action="store_true", help="忽略变化判定,强制重新拉取所有书")
    parser.add_argument(
        "--stale-days",
        type=int,
        default=7,
        help="距上次同步超过 N 天就强制刷新一次(防纯编辑漏检,0=关闭)",
    )
    parser.add_argument(
        "--book",
        action="append",
        default=None,
        help="只同步指定书(书名片段或 bookId,可多次传)",
    )
    args = parser.parse_args()
    sync_all_notes(force=args.force, stale_days=args.stale_days, only_books=args.book)


if __name__ == "__main__":
    main()