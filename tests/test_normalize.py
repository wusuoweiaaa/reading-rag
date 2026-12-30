"""normalize 的单元测试（不联网）。"""

import json
import os
from datetime import datetime
from pathlib import Path
from typing import Any

import normalize as norm
from data_models import SCHEMA_VERSION, Book, DataMeta, Highlight, ReadingStats, Thought
from tests.factories import (
    make_asset,
    make_bookinfo,
    make_bookmark,
    make_chapter,
    make_notebook_item,
    make_readinfo,
    make_review,
    make_shelf_book,
    make_stats_raw,
)

FIXED_NOW = 1_766_937_600


def _write_json(path: Path, data: Any) -> None:
    """把数据写成 json 文件（测试辅助）。

    Args:
        path: 目标路径。
        data: 要写入的数据。
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


def test_load_raw_assets_prefers_canonical_file(tmp_path: Path) -> None:
    """同一 bookId 的多个文件只取规范命名且最新的一个。"""
    raw_dir = tmp_path / "raw"
    raw_dir.mkdir()
    legacy = raw_dir / "测试书.json"
    canonical = raw_dir / "测试书_1001.json"
    _write_json(legacy, make_asset(bookmarks=[make_bookmark(mark_text="旧内容")]))
    _write_json(canonical, make_asset(bookmarks=[make_bookmark(mark_text="新内容")]))
    os.utime(legacy, (FIXED_NOW + 100, FIXED_NOW + 100))

    assets, duplicate_files = norm.load_raw_assets(raw_dir)

    assert len(assets) == 1
    assert duplicate_files == 1
    assert assets[0]["book_bookmarks"][0]["markText"] == "新内容"


def test_build_flat_notes_keeps_existing_format() -> None:
    """notes.json 的字段和文本拼接格式保持旧版不变。"""
    asset = make_asset(
        bookmarks=[make_bookmark(mark_text="  原文\n内容 ")],
        reviews=[make_review(content="想法", abstract="原文")],
    )

    notes, skipped, deduped = norm.build_flat_notes([asset])

    assert skipped == 0
    assert deduped == 0
    assert notes[0] == {
        "id": "b_1",
        "text": "原文 内容",
        "type": "划线",
        "book": "测试书",
        "author": "测试作者",
        "chapter": "10",
        "created_at": "2023-11-15 06:13",
    }
    assert notes[1] == {
        "id": "r_1",
        "text": "【我的想法】想法\n【原文】原文",
        "type": "笔记",
        "book": "测试书",
        "author": "测试作者",
        "chapter": "第1章",
        "created_at": "2023-11-15 06:15",
    }


def test_build_flat_notes_skips_empty_text() -> None:
    """空文本的划线和笔记会被跳过。"""
    asset = make_asset(
        bookmarks=[make_bookmark(mark_text="   ")],
        reviews=[make_review(content="", abstract="")],
    )

    notes, skipped, _ = norm.build_flat_notes([asset])

    assert notes == []
    assert skipped == 2


def test_build_flat_notes_dedupes_by_id() -> None:
    """同一 id 出现两次时只保留第一条。"""
    asset = make_asset()
    notes, _, deduped = norm.build_flat_notes([asset, asset])

    assert len(notes) == 2
    assert deduped == 2


def test_build_highlights_maps_chapter_title() -> None:
    """划线的章节标题从 book_chapters 映射。"""
    asset = make_asset(chapters=[make_chapter(chapter_uid=10, chapter_idx=1, title="第一章 开始")])

    highlights = norm.build_highlights([asset])

    assert len(highlights) == 1
    highlight = highlights[0]
    assert highlight.chapterTitle == "第一章 开始"
    assert highlight.chapterIdx == 1
    assert highlight.createdAt == "2023-11-15 06:13"


def test_build_highlights_without_chapters_has_no_title() -> None:
    """没有 book_chapters 时章节标题为 None，而不是报错。"""
    asset = make_asset(with_chapters=False)

    highlights = norm.build_highlights([asset])

    assert highlights[0].chapterTitle is None


def test_build_highlights_fills_chapter_idx_from_chapters() -> None:
    """划线自身没有 chapterIdx 时，用 book_chapters 的 chapterUid → chapterIdx 补齐。"""
    bookmark = make_bookmark()
    bookmark.pop("chapterIdx")
    asset = make_asset(
        bookmarks=[bookmark],
        chapters=[make_chapter(chapter_uid=10, chapter_idx=7, title="第一章")],
    )

    highlights = norm.build_highlights([asset])

    assert highlights[0].chapterIdx == 7


def test_build_thoughts_falls_back_to_review_chapter_title() -> None:
    """章节映射里查不到时回退 review 自带的 chapterTitle。"""
    asset = make_asset(chapters=[make_chapter(chapter_uid=999, title="其他章节")])

    thoughts = norm.build_thoughts([asset])

    assert thoughts[0].chapterTitle == "第1章"


def test_build_book_maps_metadata_and_counts() -> None:
    """Book 聚合了元信息、进度和本地条数。"""
    item = make_notebook_item(
        reading_progress=77, marked_status=1, note_count=1, review_count=1, sort=1700000000
    )
    asset = make_asset(item=item)

    book = norm.build_book(asset)

    assert book.bookId == "1001"
    assert book.title == "测试书"
    assert book.author == "测试作者"
    assert book.categories == ["测试分类"]
    assert book.readingProgress == 77
    assert book.markedStatus == 1
    assert book.highlightCount == 1
    assert book.thoughtCount == 1
    assert book.chapterCount == 1
    assert book.hasChapters is True
    assert book.lastNoteTime == "2023-11-15 06:13"


def test_build_book_marks_has_notes_and_shelf_metadata() -> None:
    """有笔记的书默认 hasNotes=True；传入书架条目时补上读完状态/最近阅读时间。"""
    item = make_notebook_item(note_count=1, review_count=1)
    asset = make_asset(item=item)
    shelf_book = make_shelf_book(book_id="1001", finish_reading=1, read_update_time=1700000500)

    book = norm.build_book(asset, shelf_book)

    assert book.hasNotes is True
    assert book.inShelf is True
    assert book.finishReading == 1
    assert book.readUpdateTime == 1700000500
    assert book.lastReadTime == "2023-11-15 06:21"


def test_build_shelf_book_uses_backfilled_progress() -> None:
    """补过进度的无笔记书带上 readingProgress，默认无笔记/在书架。"""
    shelf_book = make_shelf_book(book_id="2002", finish_reading=1, category="文学")

    book = norm.build_shelf_book(shelf_book, {"progress": 42})

    assert book.bookId == "2002"
    assert book.title == "无笔记的书"
    assert book.readingProgress == 42
    assert book.categories == ["文学"]
    assert book.hasNotes is False
    assert book.inShelf is True
    assert book.finishReading == 1
    assert book.highlightCount == 0
    assert book.thoughtCount == 0


def test_build_shelf_book_without_progress_leaves_progress_none() -> None:
    """没补进度的无笔记书 readingProgress 是 None（未知，不是 0）。"""
    book = norm.build_shelf_book(make_shelf_book(book_id="2002", read_update_time=0), None)
    assert book.readingProgress is None
    assert book.readUpdateTime is None
    assert book.lastReadTime is None


def test_build_books_merges_dedupes_and_sorts_shelf_only_books() -> None:
    """有笔记的书优先；无笔记的书按最近阅读时间倒序追加；进度按 bookId 挂上。"""
    assets = [make_asset(book_id="1001")]
    shelf_raw = {
        "books": [
            make_shelf_book(book_id="1001", finish_reading=1),
            make_shelf_book(book_id="2002", read_update_time=1700000500),
            make_shelf_book(book_id="2003", read_update_time=1800000000),
        ],
        "progress": {"2002": {"progress": 30}},
    }

    books = norm.build_books(assets, shelf_raw)

    assert [book.bookId for book in books] == ["1001", "2003", "2002"]
    assert books[0].hasNotes is True
    assert books[0].finishReading == 1
    assert books[1].hasNotes is False
    assert books[1].readingProgress is None
    assert books[2].readingProgress == 30


def test_build_books_without_shelf_keeps_notebook_books_only() -> None:
    """没有 weread_shelf.json 时行为退回旧版：只有有笔记的书，inShelf=False。"""
    books = norm.build_books([make_asset(book_id="1001")], None)

    assert [book.bookId for book in books] == ["1001"]
    assert books[0].inShelf is False
    assert books[0].finishReading is None


def test_build_stats_normalizes_daily_seconds() -> None:
    """每日秒数从各年 dailyReadTimes 与当月 readTimes 汇总（北京日期）。"""
    stats = norm.build_stats(
        make_stats_raw(), generated_at=datetime(2026, 1, 1, tzinfo=norm.CST)
    )

    assert stats is not None
    assert stats.generatedAt == "2026-01-01 00:00:00"
    assert stats.fetchedAt == 1766937600
    assert stats.dailyReadSeconds == {
        "2025-01-01": 1800,
        "2025-01-02": 600,
        "2026-01-01": 300,
    }
    assert set(stats.byYear) == {"2025"}


def test_build_stats_returns_none_without_raw() -> None:
    """没有原始统计时返回 None。"""
    assert norm.build_stats(None) is None


def test_build_stats_skips_invalid_bucket_values() -> None:
    """时间戳/秒数不合法的分桶条目会被跳过，0 秒不记录。"""
    raw = {
        "fetched_at": 0,
        "overall": {},
        "by_year": {
            "2025": {
                "dailyReadTimes": {
                    "bad": 100,
                    "1735689600": "oops",
                    "1735776000": 0,
                }
            }
        },
    }

    stats = norm.build_stats(raw)

    assert stats is not None
    assert stats.dailyReadSeconds == {}


def test_normalize_writes_layered_files_and_notes(
    tmp_path: Path, monkeypatch: Any
) -> None:
    """normalize() 一次产出 notes.json + data/ 下 5 个文件且能通过模型校验。"""
    raw_dir = tmp_path / "raw"
    raw_dir.mkdir()
    _write_json(raw_dir / "测试书_1001.json", make_asset())
    _write_json(raw_dir / "测试书.json", make_asset())  # 历史重复文件
    stats_file = tmp_path / "stats.json"
    _write_json(stats_file, make_stats_raw())
    data_dir = tmp_path / "data"
    notes_file = tmp_path / "notes.json"

    monkeypatch.setattr(norm, "RAW_DIR", raw_dir)
    monkeypatch.setattr(norm, "STATS_FILE", stats_file)
    monkeypatch.setattr(norm, "SHELF_FILE", tmp_path / "missing_shelf.json")
    monkeypatch.setattr(norm, "READINFO_FILE", tmp_path / "missing_readinfo.json")
    monkeypatch.setattr(norm, "DATA_DIR", data_dir)
    monkeypatch.setattr(norm, "OUTPUT_FILE", notes_file)

    norm.normalize()

    books = [Book(**item) for item in json.loads((data_dir / "books.json").read_text("utf-8"))]
    highlights = [
        Highlight(**item) for item in json.loads((data_dir / "highlights.json").read_text("utf-8"))
    ]
    thoughts = [
        Thought(**item) for item in json.loads((data_dir / "thoughts.json").read_text("utf-8"))
    ]
    stats = ReadingStats(**json.loads((data_dir / "stats.json").read_text("utf-8")))
    meta = DataMeta(**json.loads((data_dir / "_meta.json").read_text("utf-8")))
    notes = json.loads(notes_file.read_text("utf-8"))

    assert len(books) == 1
    assert len(highlights) == 1
    assert highlights[0].chapterTitle == "第一章 开始"
    assert len(thoughts) == 1
    assert stats.dailyReadSeconds["2025-01-01"] == 1800
    assert meta.schemaVersion == SCHEMA_VERSION
    assert meta.counts == {
        "books": 1,
        "booksWithNotes": 1,
        "highlights": 1,
        "thoughts": 1,
        "statsYears": 1,
    }
    assert len(notes) == 2
    assert notes[0]["type"] == "划线"
    assert not list(data_dir.glob("*.tmp"))
    assert not list(tmp_path.glob("*.tmp"))


def test_normalize_skips_stats_when_raw_stats_missing(
    tmp_path: Path, monkeypatch: Any
) -> None:
    """没有 weread_stats.json 时不写 stats.json，_meta 里 statsYears 为 0。"""
    raw_dir = tmp_path / "raw"
    raw_dir.mkdir()
    _write_json(raw_dir / "测试书_1001.json", make_asset())
    data_dir = tmp_path / "data"

    monkeypatch.setattr(norm, "RAW_DIR", raw_dir)
    monkeypatch.setattr(norm, "STATS_FILE", tmp_path / "missing_stats.json")
    monkeypatch.setattr(norm, "SHELF_FILE", tmp_path / "missing_shelf.json")
    monkeypatch.setattr(norm, "READINFO_FILE", tmp_path / "missing_readinfo.json")
    monkeypatch.setattr(norm, "DATA_DIR", data_dir)
    monkeypatch.setattr(norm, "OUTPUT_FILE", tmp_path / "notes.json")

    norm.normalize()

    meta = DataMeta(**json.loads((data_dir / "_meta.json").read_text("utf-8")))
    assert not (data_dir / "stats.json").exists()
    assert meta.counts["statsYears"] == 0


def test_build_books_applies_readinfo_to_shelf_only_books() -> None:
    """readinfo 给无笔记书架书补上时长、天数和进度/最近阅读时间。"""
    shelf_raw = {"books": [make_shelf_book(book_id="2002", read_update_time=0)]}
    readinfo_raw = {
        "books": {
            "2002": make_readinfo(
                reading_time=8901,
                total_read_day=3,
                reading_progress=8,
                last_reading_date=1798473600,
            )
        }
    }

    books = norm.build_books([], shelf_raw, readinfo_raw)

    book = books[0]
    assert book.readSeconds == 8901
    assert book.readDays == 3
    assert book.readingProgress == 8
    assert book.readUpdateTime == 1798473600
    assert book.lastReadTime is not None


def test_build_books_rounds_finished_book_progress_to_100() -> None:
    """读完的书（finishReading=1）即使微信读书只给 99%，也按 100% 算。"""
    shelf_raw = {"books": [make_shelf_book(book_id="2002", finish_reading=1)]}
    readinfo_raw = {"books": {"2002": make_readinfo(reading_progress=99)}}

    books = norm.build_books([], shelf_raw, readinfo_raw)

    assert books[0].finishReading == 1
    assert books[0].readingProgress == 100


def test_build_books_marks_finished_book_100_even_without_any_progress() -> None:
    """读完但接口没给进度的书也按 100%，避免显示成未知/0%。"""
    shelf_raw = {"books": [make_shelf_book(book_id="2002", finish_reading=1)]}

    books = norm.build_books([], shelf_raw, None)

    assert books[0].readingProgress == 100


def test_build_books_keeps_unfinished_progress_untouched() -> None:
    """没读完的书进度不变。"""
    shelf_raw = {"books": [make_shelf_book(book_id="2002", finish_reading=0)]}
    readinfo_raw = {"books": {"2002": make_readinfo(reading_progress=99)}}

    books = norm.build_books([], shelf_raw, readinfo_raw)

    assert books[0].readingProgress == 99


def test_build_books_treats_missing_readinfo_progress_as_zero_for_shelf() -> None:
    """书架里的书 readinfo 没给进度 → 视为从未打开（0%，状态变「想读」）。"""
    shelf_raw = {"books": [make_shelf_book(book_id="2002", read_update_time=0)]}
    readinfo_raw = {"books": {"2002": make_readinfo(reading_progress=None)}}

    books = norm.build_books([], shelf_raw, readinfo_raw)

    assert books[0].readingProgress == 0
    assert books[0].readSeconds == 8901


def test_build_books_keeps_unknown_progress_for_non_shelf_books() -> None:
    """不在书架里的书即使 readinfo 没给进度，也保持 None（不当成 0%）。"""
    item = make_notebook_item(book_id="1001", reading_progress=None)
    assets = [make_asset(book_id="1001", item=item)]
    readinfo_raw = {"books": {"1001": make_readinfo(reading_progress=None)}}

    books = norm.build_books(assets, None, readinfo_raw)

    assert books[0].inShelf is False
    assert books[0].readingProgress is None


def test_build_books_keeps_notebook_progress_over_readinfo() -> None:
    """有笔记的书用 /user/notebooks 的进度（权威值），不被 readinfo 覆盖。"""
    assets = [make_asset(book_id="1001")]  # 概览里的 readingProgress 是 50
    shelf_raw = {"books": [make_shelf_book(book_id="1001")]}
    readinfo_raw = {"books": {"1001": make_readinfo(reading_progress=8)}}

    books = norm.build_books(assets, shelf_raw, readinfo_raw)

    assert books[0].readingProgress == 50
    assert books[0].readSeconds == 8901


def test_build_books_maps_bookinfo_intro_and_rating() -> None:
    """/book/info 的简介与综合评分会被合入 Book。"""
    shelf_raw = {"books": [make_shelf_book(book_id="2002")]}
    bookinfo_raw = {
        "books": {"2002": make_bookinfo(intro="一本很有名的书", rating=951)}
    }

    books = norm.build_books([], shelf_raw, None, bookinfo_raw)

    assert books[0].intro == "一本很有名的书"
    assert books[0].rating == 9.51


def test_build_books_maps_missing_bookinfo_to_none() -> None:
    """没有抓过 /book/info 时简介/评分为 None（不当成空字符串）。"""
    books = norm.build_books([], {"books": [make_shelf_book(book_id="2002")]})

    assert books[0].intro is None
    assert books[0].rating is None


def test_apply_readinfo_sets_read_start_time() -> None:
    """readinfo 的 beginReadingDate 会成为 readStartTime。"""
    book = norm.build_shelf_book(make_shelf_book(book_id="2002"), None)

    norm.apply_readinfo(book, make_readinfo())

    assert book.readStartTime == norm.ts_to_str(1747328990)


def test_my_rating_prefers_book_level_review() -> None:
    """我的评分优先取整本书评的 star，并统一成 0-10 分（3 星 → 6）。"""
    chapter_review = make_review(review_id="r_1")
    chapter_review["review"]["star"] = 3
    book_review = make_review(review_id="r_2", chapter_uid=0)
    book_review["review"]["star"] = 5

    assert norm.my_rating_from_reviews([chapter_review, book_review]) == 10
    assert norm.my_rating_from_reviews([chapter_review]) == 6
    assert norm.my_rating_from_reviews([make_review()]) is None
