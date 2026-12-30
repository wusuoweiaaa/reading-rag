"""测试用的小工厂：构造最小的原始数据，不依赖真实抓取。"""

from typing import Any


def make_bookmark(
    bookmark_id: str = "b_1",
    book_id: str = "1001",
    chapter_uid: int = 10,
    chapter_idx: int = 1,
    mark_text: str = "一条划线",
    create_time: int = 1700000000,
) -> dict[str, Any]:
    """构造一条划线（/book/bookmarklist 的 updated 元素）。"""
    return {
        "bookmarkId": bookmark_id,
        "bookId": book_id,
        "chapterUid": chapter_uid,
        "chapterIdx": chapter_idx,
        "markText": mark_text,
        "range": "1-10",
        "colorStyle": 1,
        "createTime": create_time,
        "type": 1,
    }


def make_review(
    review_id: str = "r_1",
    book_id: str = "1001",
    chapter_uid: int = 10,
    chapter_idx: int = 1,
    content: str = "我的想法",
    abstract: str = "被划的原文",
    create_time: int = 1700000100,
    chapter_name: str = "第1章",
) -> dict[str, Any]:
    """构造一条想法/点评（/review/list/mine 的 reviews 元素）。"""
    return {
        "reviewId": review_id,
        "review": {
            "reviewId": review_id,
            "bookId": book_id,
            "chapterUid": chapter_uid,
            "chapterIdx": chapter_idx,
            "chapterName": chapter_name,
            "chapterTitle": chapter_name,
            "content": content,
            "abstract": abstract,
            "range": "11-20",
            "createTime": create_time,
            "type": 1,
        },
    }


def make_chapter(
    chapter_uid: int = 10, chapter_idx: int = 1, title: str = "第一章 开始"
) -> dict[str, Any]:
    """构造一条章节信息（/book/bookmarklist 的 chapters 元素）。"""
    return {"chapterUid": chapter_uid, "chapterIdx": chapter_idx, "title": title}


def make_notebook_item(
    book_id: str = "1001",
    title: str = "测试书",
    author: str = "测试作者",
    note_count: int = 1,
    review_count: int = 1,
    reading_progress: int = 50,
    marked_status: int = 0,
    sort: int = 1700000000,
) -> dict[str, Any]:
    """构造 /user/notebooks 返回的单本书条目。"""
    return {
        "book": {
            "bookId": book_id,
            "title": title,
            "author": author,
            "translator": "",
            "cover": "https://example.com/cover.jpg",
            "categories": [{"title": "测试分类"}],
            "publishTime": "2020-01-01 00:00:00",
        },
        "reviewCount": review_count,
        "noteCount": note_count,
        "bookmarkCount": 0,
        "readingProgress": reading_progress,
        "markedStatus": marked_status,
        "sort": sort,
    }


def make_asset(
    book_id: str = "1001",
    title: str = "测试书",
    bookmarks: list[dict[str, Any]] | None = None,
    reviews: list[dict[str, Any]] | None = None,
    chapters: list[dict[str, Any]] | None = None,
    with_chapters: bool = True,
    item: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """构造一份原始 book asset（同步脚本保存的 json 结构）。"""
    if bookmarks is None:
        bookmarks = [make_bookmark(book_id=book_id)]
    if reviews is None:
        reviews = [make_review(book_id=book_id)]
    if item is None:
        item = make_notebook_item(
            book_id=book_id,
            title=title,
            note_count=len(bookmarks),
            review_count=len(reviews),
        )
    asset: dict[str, Any] = {
        "book_meta": item,
        "book_bookmarks": bookmarks,
        "my_independent_notes": reviews,
    }
    if with_chapters:
        asset["book_chapters"] = chapters if chapters is not None else [make_chapter()]
    return asset


def make_readinfo(
    reading_time: int | None = 8901,
    total_read_day: int | None = 3,
    reading_progress: int | None = 8,
    last_reading_date: int | None = 1798473600,
) -> dict[str, Any]:
    """构造 /book/readinfo 的汇总记录（weread_readinfo.json 的单本值）。"""
    return {
        "readingTime": reading_time,
        "totalReadDay": total_read_day,
        "readingProgress": reading_progress,
        "lastReadingDate": last_reading_date,
        "beginReadingDate": 1747328990,
    }


def make_bookinfo(
    intro: str = "一本书的简介",
    rating: int | None = 951,
) -> dict[str, Any]:
    """构造 /book/info 的汇总记录（weread_bookinfo.json 的单本值）。

    rating 是接口口径（0-1000），normalize 时会 ÷100 转 0-10 分。
    """
    return {
        "intro": intro,
        "rating": rating,
        "ratingCount": 120,
        "isbn": "9787530869581",
        "publisher": "测试出版社",
        "wordCount": 120000,
    }


def make_stats_raw() -> dict[str, Any]:
    """构造 weread_stats.json 内容（时间戳对应北京时间 2025-01-01/02、2026-01-01）。"""
    return {
        "fetched_at": 1766937600,
        "overall": {"totalReadTime": 36000, "readDays": 10, "registTime": 1704067200},
        "monthly": {"totalReadTime": 600, "readTimes": {"1767225600": 300}},
        "by_year": {
            "2025": {
                "totalReadTime": 35400,
                "dailyReadTimes": {"1735689600": 1800, "1735776000": 600},
            }
        },
    }


def make_book(
    book_id: str = "1001",
    title: str = "测试书",
    author: str = "测试作者",
    categories: list[str] | None = None,
    reading_progress: int | None = 50,
    highlight_count: int = 1,
    thought_count: int = 1,
    last_note_time: str | None = "2023-11-15 06:13",
    cover: str = "https://example.com/cover.jpg",
    has_notes: bool = True,
    in_shelf: bool = True,
    finish_reading: int = 0,
    last_read_time: str | None = "2023-11-15 06:13",
    read_seconds: int | None = None,
    read_days: int | None = None,
    read_start_time: str | None = None,
    intro: str | None = None,
    rating: int | None = None,
    my_rating: int | None = None,
) -> dict[str, Any]:
    """构造 data/books.json 里的一条记录。"""
    return {
        "bookId": book_id,
        "title": title,
        "author": author,
        "translator": "",
        "cover": cover,
        "categories": categories if categories is not None else ["测试分类"],
        "publishTime": "2020-01-01 00:00:00",
        "readingProgress": reading_progress,
        "markedStatus": 2,
        "noteCount": highlight_count,
        "reviewCount": thought_count,
        "bookmarkCount": 0,
        "sort": 1700000000,
        "lastNoteTime": last_note_time,
        "hasNotes": has_notes,
        "inShelf": in_shelf,
        "finishReading": finish_reading,
        "readUpdateTime": 1700000000,
        "lastReadTime": last_read_time,
        "readSeconds": read_seconds,
        "readDays": read_days,
        "readStartTime": read_start_time,
        "intro": intro,
        "rating": rating,
        "myRating": my_rating,
        "highlightCount": highlight_count,
        "thoughtCount": thought_count,
        "chapterCount": 1,
        "hasChapters": True,
    }


def make_shelf_book(
    book_id: str = "2002",
    title: str = "无笔记的书",
    author: str = "书架作者",
    finish_reading: int = 0,
    read_update_time: int = 1700000500,
    category: str | None = None,
) -> dict[str, Any]:
    """构造 weread_shelf.json 里的书架条目。"""
    return {
        "bookId": book_id,
        "title": title,
        "author": author,
        "cover": "https://example.com/shelf.jpg",
        "category": category,
        "readUpdateTime": read_update_time,
        "finishReading": finish_reading,
        "updateTime": 1700000000,
        "secret": 0,
        "isTop": 0,
    }


def make_highlight(
    bookmark_id: str = "h_1",
    book_id: str = "1001",
    book: str = "测试书",
    chapter_uid: int | None = 10,
    chapter_idx: int | None = 1,
    chapter_title: str | None = "第一章 开始",
    mark_text: str = "一条划线",
    text_range: str = "1-10",
    created_at: str | None = "2023-11-15 06:13",
) -> dict[str, Any]:
    """构造 data/highlights.json 里的一条记录。"""
    return {
        "bookmarkId": bookmark_id,
        "bookId": book_id,
        "book": book,
        "chapterUid": chapter_uid,
        "chapterIdx": chapter_idx,
        "chapterTitle": chapter_title,
        "markText": mark_text,
        "range": text_range,
        "colorStyle": 1,
        "createTime": 1700000000,
        "createdAt": created_at,
    }


def make_thought(
    review_id: str = "t_1",
    book_id: str = "1001",
    book: str = "测试书",
    chapter_uid: int | None = 10,
    chapter_idx: int | None = 1,
    chapter_title: str | None = "第一章 开始",
    content: str = "我的想法",
    abstract: str = "被划的原文",
    text_range: str = "1-10",
    created_at: str | None = "2023-11-15 06:15",
) -> dict[str, Any]:
    """构造 data/thoughts.json 里的一条记录。"""
    return {
        "reviewId": review_id,
        "bookId": book_id,
        "book": book,
        "chapterUid": chapter_uid,
        "chapterIdx": chapter_idx,
        "chapterTitle": chapter_title,
        "content": content,
        "abstract": abstract,
        "range": text_range,
        "type": 1,
        "star": None,
        "isFinish": None,
        "createTime": 1700000000,
        "createdAt": created_at,
    }


def make_stats() -> dict[str, Any]:
    """构造 data/stats.json 内容（normalize 之后的归一化结构）。"""
    return {
        "generatedAt": "2026-01-01 00:00:00",
        "fetchedAt": 1766937600,
        "overall": {
            "totalReadTime": 7200,
            "readDays": 12,
            "dayAverageReadTime": 600,
            "readStat": [{"stat": "读过", "counts": "3本"}],
            "preferCategory": [
                {"categoryTitle": "文学", "val": 100},
                {"categoryTitle": "技术", "val": 50},
            ],
            "preferTimeWord": "偏好夜间阅读",
            "readLongest": [{"book": {"title": "测试书"}, "readTime": 3600}],
        },
        "monthly": None,
        "byYear": {"2025": {"totalReadTime": 3600, "readDays": 6}},
        "dailyReadSeconds": {"2025-01-01": 1800, "2025-01-02": 60},
    }
