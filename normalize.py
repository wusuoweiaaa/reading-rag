"""把 weread_raw_json 规整成两层数据。

- 根目录 notes.json：给 RAG 用的扁平笔记列表（格式保持不变）
- data/ 目录：给 Notion/前端用的分层数据（books/highlights/thoughts/stats/_meta）

用法:
    uv run python normalize.py
"""

import json
import os
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from data_models import SCHEMA_VERSION, Book, DataMeta, Highlight, ReadingStats, Thought
from jsonio import read_json, write_json_atomic

RAW_DIR = Path(os.getenv("WEREAD_RAW_DIR", "./weread_raw_json"))
STATS_FILE = Path(os.getenv("WEREAD_STATS_FILE", "./weread_stats.json"))
SHELF_FILE = Path(os.getenv("WEREAD_SHELF_FILE", "./weread_shelf.json"))
READINFO_FILE = Path(os.getenv("WEREAD_READINFO_FILE", "./weread_readinfo.json"))
BOOKINFO_FILE = Path(os.getenv("WEREAD_BOOKINFO_FILE", "./weread_bookinfo.json"))
DATA_DIR = Path(os.getenv("WEREAD_DATA_DIR", "./data"))
OUTPUT_FILE = Path(os.getenv("WEREAD_NOTES_FILE", "./notes.json"))

# 北京时间
CST = timezone(timedelta(hours=8))


def ts_to_str(ts: int | None) -> str | None:
    """把 Unix 时间戳转成北京时间字符串。

    Args:
        ts: Unix 时间戳（秒），0 或 None 视为无时间。

    Returns:
        ``YYYY-MM-DD HH:MM`` 字符串；无法转换时返回 None。
    """
    if not ts:
        return None
    try:
        return datetime.fromtimestamp(int(ts), CST).strftime("%Y-%m-%d %H:%M")
    except (TypeError, ValueError, OSError):
        return None


def clean_text(text: str | None) -> str:
    """清理文本：把连续空白合并成一个空格并去掉首尾空白。

    Args:
        text: 原始文本。

    Returns:
        清理后的文本；输入为空时返回空字符串。
    """
    if not text:
        return ""
    return re.sub(r"\s+", " ", text).strip()


def _asset_book_id(data: dict[str, Any]) -> str:
    """从原始 asset 里取 bookId。

    Args:
        data: 原始 asset dict。

    Returns:
        bookId 字符串；取不到返回空字符串。
    """
    return str((data.get("book_meta") or {}).get("book", {}).get("bookId") or "")


def load_raw_assets(raw_dir: Path) -> tuple[list[dict[str, Any]], int]:
    """读取原始 json，并按 bookId 去重。

    同一本书可能因历史命名规则残留多个文件，只保留规范命名（带 _bookId 后缀）
    且最新的一个，避免重复入库。

    Args:
        raw_dir: 存放原始 book json 的目录。

    Returns:
        (asset 列表, 被忽略的重复文件数)
    """
    by_book: dict[str, list[tuple[Path, dict[str, Any]]]] = {}
    for path in sorted(raw_dir.glob("*.json")):
        with path.open(encoding="utf-8") as f:
            data = json.load(f)
        book_id = _asset_book_id(data)
        by_book.setdefault(book_id or str(path), []).append((path, data))

    assets: list[dict[str, Any]] = []
    duplicate_files = 0
    for key, items in by_book.items():
        if len(items) > 1:
            items.sort(
                key=lambda item: (
                    item[0].stem.endswith(f"_{key}"),
                    item[0].stat().st_mtime,
                ),
                reverse=True,
            )
            duplicate_files += len(items) - 1
        assets.append(items[0][1])
    return assets, duplicate_files


def build_flat_notes(assets: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], int, int]:
    """生成给 RAG 用的扁平笔记（保持 notes.json 原格式不变）。

    Args:
        assets: 原始 book json 内容列表。

    Returns:
        (去重后的笔记列表, 跳过的空文本条数, 去重掉的条数)
    """
    all_notes: list[dict[str, Any]] = []
    skipped = 0
    for data in assets:
        meta = (data.get("book_meta") or {}).get("book") or {}
        book_title = meta.get("title", "未知书名")
        book_author = meta.get("author", "")

        # ---- 1. 划线 ----
        for bookmark in data.get("book_bookmarks") or []:
            text = clean_text(bookmark.get("markText", ""))
            if not text:
                skipped += 1
                continue
            all_notes.append(
                {
                    "id": bookmark.get("bookmarkId", ""),
                    "text": text,  # 只有这个字段会被向量化
                    "type": "划线",
                    "book": book_title,
                    "author": book_author,
                    "chapter": str(bookmark.get("chapterUid", "")),  # 划线只有章节号
                    "created_at": ts_to_str(bookmark.get("createTime")),
                }
            )

        # ---- 2. 长笔记(想法) ----
        for item in data.get("my_independent_notes") or []:
            review = item.get("review") or {}
            my_thought = clean_text(review.get("content", ""))  # 我写的
            original = clean_text(review.get("abstract", ""))  # 被划的原文

            # 拼接策略:有原文就 "想法 + 原文",让短想法也有上下文
            if my_thought and original:
                text = f"【我的想法】{my_thought}\n【原文】{original}"
            elif my_thought:
                text = my_thought
            elif original:
                text = original
            else:
                skipped += 1
                continue

            all_notes.append(
                {
                    "id": review.get("reviewId", ""),
                    "text": text,
                    "type": "笔记",
                    "book": book_title,
                    "author": book_author,
                    "chapter": review.get("chapterName", ""),  # 长笔记有章节名
                    "created_at": ts_to_str(review.get("createTime")),
                }
            )

    # 去重(同一条可能因重复书出现两次)
    seen: set[str] = set()
    unique_notes: list[dict[str, Any]] = []
    for note in all_notes:
        note_id = note["id"]
        if note_id and note_id in seen:
            continue
        seen.add(note_id)
        unique_notes.append(note)
    deduped = len(all_notes) - len(unique_notes)
    return unique_notes, skipped, deduped


def chapter_maps(data: dict[str, Any]) -> tuple[dict[int, str], dict[int, int]]:
    """把 book_chapters 转成 chapterUid 相关映射。

    Args:
        data: 原始 asset dict。

    Returns:
        (chapterUid → 标题, chapterUid → chapterIdx)；没有章节信息时为空 dict。
    """
    titles: dict[int, str] = {}
    indices: dict[int, int] = {}
    for chapter in data.get("book_chapters") or []:
        uid = _uid_key(chapter.get("chapterUid"))
        if uid is None:
            continue
        title = chapter.get("title")
        if title:
            titles[uid] = str(title)
        idx = _uid_key(chapter.get("chapterIdx"))
        if idx is not None:
            indices[uid] = idx
    return titles, indices


def _uid_key(chapter_uid: Any) -> int | None:
    """把原始 chapterUid/chapterIdx 转成 int。

    Args:
        chapter_uid: 原始数据里的值（可能是 int、数字字符串或 None）。

    Returns:
        int；无法转换时返回 None。
    """
    try:
        return int(chapter_uid)
    except (TypeError, ValueError):
        return None


def _chapter_title(titles: dict[int, str], chapter_uid: Any, fallback: str | None) -> str | None:
    """按 chapterUid 查章节标题，查不到时用回退值。

    Args:
        titles: chapterUid → 标题 映射。
        chapter_uid: 原始数据里的章节 UID。
        fallback: 查不到时的回退标题。

    Returns:
        章节标题；都没有时返回 None。
    """
    key = _uid_key(chapter_uid)
    found = titles.get(key) if key is not None else None
    return found or fallback or None


def _chapter_idx(indices: dict[int, int], chapter_uid: Any, fallback: Any) -> int | None:
    """按 chapterUid 查章节序号，原始值优先，缺失时用章节映射补齐。

    Args:
        indices: chapterUid → chapterIdx 映射。
        chapter_uid: 原始数据里的章节 UID。
        fallback: 原始数据里自带的 chapterIdx。

    Returns:
        章节序号；都取不到时返回 None。
    """
    if fallback is not None:
        return _uid_key(fallback)
    key = _uid_key(chapter_uid)
    return indices.get(key) if key is not None else None


def my_rating_from_reviews(reviews: list[dict[str, Any]]) -> int | None:
    """从个人想法/点评里找出「我的评分」，统一成 0-10 分（接口 star 是 1-5 星 → ×2）。

    优先取不挂章节的整本书评；都没标星时返回 None（未评分）。

    Args:
        reviews: 原始 asset 的 my_independent_notes 列表。

    Returns:
        0-10 的评分；未评分返回 None。
    """
    fallback: int | None = None
    for item in reviews:
        review = item.get("review") or {}
        star = review.get("star")
        if not isinstance(star, int) or star <= 0:
            continue
        if review.get("chapterUid"):
            fallback = fallback or star * 2
            continue
        return star * 2
    return fallback


def build_book(
    data: dict[str, Any], shelf_book: dict[str, Any] | None = None
) -> Book:
    """把单本有笔记的书的原始 asset 转成规范化 Book。

    Args:
        data: 原始 asset dict。
        shelf_book: 书架里同一本书的条目（有就用它补读完状态/最近阅读时间）。

    Returns:
        校验过的 Book 模型。
    """
    item = data.get("book_meta") or {}
    book = item.get("book") or {}
    categories = [
        str(category.get("title"))
        for category in book.get("categories") or []
        if category.get("title")
    ]
    bookmarks = data.get("book_bookmarks") or []
    reviews = data.get("my_independent_notes") or []
    chapters = data.get("book_chapters") or []
    sort_ts = item.get("sort")
    reading_progress = item.get("readingProgress")
    finish_reading = (shelf_book or {}).get("finishReading")
    read_update_time = (shelf_book or {}).get("readUpdateTime")
    return Book(
        bookId=str(book.get("bookId") or item.get("bookId") or ""),
        title=book.get("title", "未知书名"),
        author=book.get("author", ""),
        translator=book.get("translator", ""),
        cover=book.get("cover", ""),
        categories=categories,
        publishTime=book.get("publishTime"),
        readingProgress=int(reading_progress) if reading_progress is not None else None,
        markedStatus=int(item.get("markedStatus") or 0),
        noteCount=int(item.get("noteCount") or 0),
        reviewCount=int(item.get("reviewCount") or 0),
        bookmarkCount=int(item.get("bookmarkCount") or 0),
        sort=int(sort_ts or 0),
        lastNoteTime=ts_to_str(sort_ts),
        hasNotes=True,
        inShelf=shelf_book is not None,
        finishReading=int(finish_reading) if finish_reading is not None else None,
        readUpdateTime=int(read_update_time) if read_update_time else None,
        lastReadTime=ts_to_str(read_update_time),
        highlightCount=len(bookmarks),
        thoughtCount=len(reviews),
        chapterCount=len(chapters),
        hasChapters="book_chapters" in data,
        myRating=my_rating_from_reviews(reviews),
    )


def build_shelf_book(
    shelf_book: dict[str, Any], progress: dict[str, Any] | None = None
) -> Book:
    """把书架里「没有笔记」的书转成规范化 Book。

    书架条目没有阅读进度百分比；只有补过 /book/getprogress 的书才有 progress，
    没有时 readingProgress 保持 None（未知），不要写成 0 误导。

    Args:
        shelf_book: weread_shelf.json 里的书架条目。
        progress: 该书 /book/getprogress 的 book 字段（可选）。

    Returns:
        校验过的 Book 模型。
    """
    read_update_time = shelf_book.get("readUpdateTime")
    progress_value = (progress or {}).get("progress")
    category = shelf_book.get("category")
    return Book(
        bookId=str(shelf_book.get("bookId") or ""),
        title=shelf_book.get("title") or "未知书名",
        author=shelf_book.get("author") or "",
        cover=shelf_book.get("cover") or "",
        categories=[str(category)] if category else [],
        readingProgress=int(progress_value) if progress_value is not None else None,
        hasNotes=False,
        inShelf=True,
        finishReading=int(shelf_book.get("finishReading") or 0),
        readUpdateTime=int(read_update_time) if read_update_time else None,
        lastReadTime=ts_to_str(read_update_time),
    )


def apply_finish_progress(book: Book) -> None:
    """读完的书把进度当成 100%（原地修改）。

    微信读书对读完的书 readingProgress 往往只给到 99，直接用就会出现
    「读完但进度 99%」的矛盾。

    Args:
        book: 待修正的 Book。
    """
    if book.finishReading != 1:
        return
    if book.readingProgress is None or book.readingProgress < 100:
        book.readingProgress = 100


def apply_readinfo(book: Book, info: dict[str, Any] | None) -> None:
    """把单本阅读时长信息补到 Book 上（原地修改）。

    只回填缺失的进度/最近阅读时间，不覆盖 /user/notebooks 与书架里的值。

    Args:
        book: 待补充的 Book。
        info: weread_readinfo.json 里的单本记录；没有时传 None。
    """
    if not info:
        return
    reading_time = info.get("readingTime")
    if reading_time is not None:
        book.readSeconds = int(reading_time)
    read_day = info.get("totalReadDay")
    if read_day is not None:
        book.readDays = int(read_day)
    if book.readingProgress is None:
        info_progress = info.get("readingProgress")
        if info_progress is not None:
            book.readingProgress = int(info_progress)
        elif book.inShelf:
            # readinfo 能返回这本书但没有进度 → 书架里从未打开过，按 0% 算（想读）
            book.readingProgress = 0
    last_reading_date = info.get("lastReadingDate")
    if book.readUpdateTime is None and last_reading_date:
        book.readUpdateTime = int(last_reading_date)
        book.lastReadTime = ts_to_str(last_reading_date)
    if book.readStartTime is None and info.get("beginReadingDate"):
        book.readStartTime = ts_to_str(info.get("beginReadingDate"))


def apply_bookinfo(book: Book, info: dict[str, Any] | None) -> None:
    """把 /book/info 的简介与综合评分补到 Book 上（原地修改）。

    Args:
        book: 待补充的 Book。
        info: weread_bookinfo.json 里的单本记录；没有时传 None。
    """
    if not info:
        return
    if book.intro is None and info.get("intro"):
        book.intro = str(info["intro"])
    if book.rating is None and info.get("rating") is not None:
        # 接口的 newRating 是 0-1000（推荐值），展示用 0-10 分
        book.rating = round(int(info["rating"]) / 100, 2)


def build_books(
    assets: list[dict[str, Any]],
    shelf_raw: dict[str, Any] | None,
    readinfo_raw: dict[str, Any] | None = None,
    bookinfo_raw: dict[str, Any] | None = None,
) -> list[Book]:
    """合并有笔记的书和书架书（按 bookId 去重，有笔记的数据优先）。

    Args:
        assets: 原始 book json 内容列表（有笔记的书）。
        shelf_raw: weread_shelf.json 内容（可能没有）。
        readinfo_raw: weread_readinfo.json 内容（可能没有，没有就不补时长）。
        bookinfo_raw: weread_bookinfo.json 内容（可能没有，没有就不补简介/评分）。

    Returns:
        Book 列表：先是有笔记的书，再是按最近阅读时间倒序的无笔记书架书。
    """
    shelf_books = (shelf_raw or {}).get("books") or []
    progress_by_book = (shelf_raw or {}).get("progress") or {}
    readinfo_by_book = (readinfo_raw or {}).get("books") or {}
    bookinfo_by_book = (bookinfo_raw or {}).get("books") or {}
    shelf_by_id: dict[str, dict[str, Any]] = {}
    for shelf_book in shelf_books:
        book_id = str(shelf_book.get("bookId") or "")
        if book_id:
            shelf_by_id[book_id] = shelf_book

    books: list[Book] = []
    notebook_ids: set[str] = set()
    for asset in assets:
        book_id = _asset_book_id(asset)
        notebook_ids.add(book_id)
        notebook_book = build_book(asset, shelf_by_id.get(book_id))
        apply_readinfo(notebook_book, readinfo_by_book.get(book_id))
        apply_bookinfo(notebook_book, bookinfo_by_book.get(book_id))
        apply_finish_progress(notebook_book)
        books.append(notebook_book)

    shelf_only: list[Book] = []
    for book_id, shelf_book in shelf_by_id.items():
        if book_id in notebook_ids:
            continue
        shelf_only_book = build_shelf_book(shelf_book, progress_by_book.get(book_id))
        apply_readinfo(shelf_only_book, readinfo_by_book.get(book_id))
        apply_bookinfo(shelf_only_book, bookinfo_by_book.get(book_id))
        apply_finish_progress(shelf_only_book)
        shelf_only.append(shelf_only_book)
    shelf_only.sort(key=lambda book: book.readUpdateTime or 0, reverse=True)
    books.extend(shelf_only)
    return books


def build_highlights(assets: list[dict[str, Any]]) -> list[Highlight]:
    """生成规范化的划线列表（章节标题来自 book_chapters）。

    Args:
        assets: 原始 book json 内容列表。

    Returns:
        校验过的 Highlight 列表。
    """
    highlights: list[Highlight] = []
    for data in assets:
        book = (data.get("book_meta") or {}).get("book") or {}
        book_id = str(book.get("bookId") or "")
        book_title = book.get("title", "未知书名")
        titles, indices = chapter_maps(data)
        for bookmark in data.get("book_bookmarks") or []:
            chapter_uid = bookmark.get("chapterUid")
            highlights.append(
                Highlight(
                    bookmarkId=str(bookmark.get("bookmarkId") or ""),
                    bookId=book_id,
                    book=book_title,
                    chapterUid=chapter_uid,
                    chapterIdx=_chapter_idx(indices, chapter_uid, bookmark.get("chapterIdx")),
                    chapterTitle=_chapter_title(titles, chapter_uid, None),
                    markText=bookmark.get("markText", ""),
                    range=bookmark.get("range", ""),
                    colorStyle=bookmark.get("colorStyle"),
                    createTime=bookmark.get("createTime"),
                    createdAt=ts_to_str(bookmark.get("createTime")),
                )
            )
    return highlights


def build_thoughts(assets: list[dict[str, Any]]) -> list[Thought]:
    """生成规范化的想法列表（章节标题优先查 book_chapters，回退 review 自带的章节名）。

    Args:
        assets: 原始 book json 内容列表。

    Returns:
        校验过的 Thought 列表。
    """
    thoughts: list[Thought] = []
    for data in assets:
        book = (data.get("book_meta") or {}).get("book") or {}
        book_id = str(book.get("bookId") or "")
        book_title = book.get("title", "未知书名")
        titles, indices = chapter_maps(data)
        for item in data.get("my_independent_notes") or []:
            review = item.get("review") or {}
            chapter_uid = review.get("chapterUid")
            fallback = review.get("chapterTitle") or review.get("chapterName") or None
            thoughts.append(
                Thought(
                    reviewId=str(review.get("reviewId") or item.get("reviewId") or ""),
                    bookId=book_id,
                    book=book_title,
                    chapterUid=chapter_uid,
                    chapterIdx=_chapter_idx(indices, chapter_uid, review.get("chapterIdx")),
                    chapterTitle=_chapter_title(titles, chapter_uid, fallback),
                    content=review.get("content") or "",
                    abstract=review.get("abstract") or "",
                    range=review.get("range") or "",
                    type=review.get("type"),
                    star=review.get("star"),
                    isFinish=review.get("isFinish"),
                    createTime=review.get("createTime"),
                    createdAt=ts_to_str(review.get("createTime")),
                )
            )
    return thoughts


def _daily_seconds(times: Any) -> dict[str, int]:
    """把 {时间戳: 秒} 的分桶数据转成 {'YYYY-MM-DD': 秒}（北京时间）。

    Args:
        times: 接口返回的分桶 dict，key 为分桶起始时间戳，value 为秒数。

    Returns:
        日期 → 秒数；非法条目会被跳过。
    """
    daily: dict[str, int] = {}
    if not isinstance(times, dict):
        return daily
    for raw_ts, raw_seconds in times.items():
        try:
            day = datetime.fromtimestamp(int(raw_ts), CST).strftime("%Y-%m-%d")
            seconds = int(raw_seconds)
        except (TypeError, ValueError, OSError):
            continue
        if seconds > 0:
            daily[day] = daily.get(day, 0) + seconds
    return daily


def build_stats(
    stats_raw: dict[str, Any] | None, generated_at: datetime | None = None
) -> ReadingStats | None:
    """把原始阅读统计（weread_stats.json）归一化。

    每日时长优先取 annually 回包的 dailyReadTimes（日级），
    再用 monthly 回包的 readTimes（monthly 按天分桶）补齐当月。

    Args:
        stats_raw: weread_stats.json 的内容。
        generated_at: 生成时间，默认取当前北京时间。

    Returns:
        归一化后的 ReadingStats；没有原始统计时返回 None。
    """
    if not stats_raw:
        return None
    by_year_raw = stats_raw.get("by_year") or {}
    by_year = {
        str(year): data
        for year, data in by_year_raw.items()
        if isinstance(data, dict)
    }

    daily: dict[str, int] = {}
    for year_data in by_year.values():
        daily.update(_daily_seconds(year_data.get("dailyReadTimes")))
    monthly = stats_raw.get("monthly")
    if isinstance(monthly, dict):
        daily.update(_daily_seconds(monthly.get("readTimes")))

    overall = stats_raw.get("overall")
    generated = (generated_at or datetime.now(CST)).strftime("%Y-%m-%d %H:%M:%S")
    return ReadingStats(
        generatedAt=generated,
        fetchedAt=int(stats_raw.get("fetched_at") or 0),
        overall=overall if isinstance(overall, dict) else {},
        monthly=monthly if isinstance(monthly, dict) else None,
        byYear=by_year,
        dailyReadSeconds=dict(sorted(daily.items())),
    )


def normalize() -> None:
    """读取原始 json，生成 notes.json 和 data/ 下的分层数据。"""
    print(f"📂 开始规整原始数据... [{datetime.now(CST).strftime('%H:%M:%S')}]\n")
    assets, duplicate_files = load_raw_assets(RAW_DIR)
    flat_notes, skipped, deduped = build_flat_notes(assets)
    write_json_atomic(OUTPUT_FILE, flat_notes, indent=2)

    shelf_raw = read_json(SHELF_FILE)
    readinfo_raw = read_json(READINFO_FILE)
    bookinfo_raw = read_json(BOOKINFO_FILE)
    books = build_books(
        assets,
        shelf_raw if isinstance(shelf_raw, dict) else None,
        readinfo_raw if isinstance(readinfo_raw, dict) else None,
        bookinfo_raw if isinstance(bookinfo_raw, dict) else None,
    )
    highlights = build_highlights(assets)
    thoughts = build_thoughts(assets)
    stats_raw = read_json(STATS_FILE)
    stats = build_stats(stats_raw if isinstance(stats_raw, dict) else None)

    books_with_notes = sum(1 for book in books if book.hasNotes)
    generated_at = datetime.now(CST)
    meta = DataMeta(
        schemaVersion=SCHEMA_VERSION,
        generatedAt=generated_at.strftime("%Y-%m-%d %H:%M:%S"),
        counts={
            "books": len(books),
            "booksWithNotes": books_with_notes,
            "highlights": len(highlights),
            "thoughts": len(thoughts),
            "statsYears": len(stats.byYear) if stats else 0,
        },
        sources={
            "rawDir": str(RAW_DIR),
            "shelfFile": str(SHELF_FILE),
            "statsFile": str(STATS_FILE),
            "readinfoFile": str(READINFO_FILE),
            "bookinfoFile": str(BOOKINFO_FILE),
        },
    )

    write_json_atomic(
        DATA_DIR / "books.json", [book.model_dump() for book in books], indent=2
    )
    write_json_atomic(
        DATA_DIR / "highlights.json",
        [highlight.model_dump() for highlight in highlights],
        indent=2,
    )
    write_json_atomic(
        DATA_DIR / "thoughts.json",
        [thought.model_dump() for thought in thoughts],
        indent=2,
    )
    if stats:
        write_json_atomic(DATA_DIR / "stats.json", stats.model_dump(), indent=2)
    else:
        print(f"⚠️ 未找到阅读统计 {STATS_FILE}，跳过 data/stats.json（先运行一次同步）")
    write_json_atomic(DATA_DIR / "_meta.json", meta.model_dump(), indent=2)

    bookmark_total = sum(1 for note in flat_notes if note["type"] == "划线")
    review_total = sum(1 for note in flat_notes if note["type"] == "笔记")
    print(f"✅ 规整完成! [{datetime.now(CST).strftime('%H:%M:%S')}]")
    print(f"   划线: {bookmark_total} 条")
    print(f"   笔记: {review_total} 条")
    print(f"   跳过(空文本): {skipped} 条")
    print(f"   重复文件(已忽略): {duplicate_files} 个")
    print(f"   去重: {deduped} 条")
    print(f"   扁平笔记: {OUTPUT_FILE}")
    print(
        f"   分层数据: {DATA_DIR}/ (books {len(books)} 本, "
        f"其中无笔记 {len(books) - books_with_notes} 本, "
        f"highlights {len(highlights)} 条, thoughts {len(thoughts)} 条)"
    )


if __name__ == "__main__":
    normalize()