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
