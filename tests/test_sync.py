"""weread_official_sync 的单元测试（不联网）。"""

import json
import os
from pathlib import Path
from typing import Any

import weread_official_sync as sync
from tests.factories import make_asset, make_notebook_item, make_shelf_book

FIXED_NOW = 1_766_937_600


def _write_asset(path: Path, asset: dict[str, Any]) -> None:
    """把 asset 写到指定路径（测试辅助）。

    Args:
        path: 目标路径。
        asset: 原始 book asset。
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(asset, ensure_ascii=False), encoding="utf-8")


def _prev_for(item: dict[str, Any], last_sync: int = FIXED_NOW) -> dict[str, Any]:
    """构造 synckeys 里上次同步的记录（测试辅助）。

    Args:
        item: 笔记本概览条目。
        last_sync: 上次同步时间戳。

    Returns:
        synckeys 的单本书记录。
    """
    return {"fingerprint": sync.book_fingerprint(item), "last_sync": last_sync}


def _make_local_book(tmp_path: Path, item: dict[str, Any], **asset_kwargs: Any) -> Path:
    """在临时目录写一份本地原始文件（测试辅助）。

    Args:
        tmp_path: 临时目录。
        item: 笔记本概览条目。
        **asset_kwargs: 传给 make_asset 的参数。

    Returns:
        写好的文件路径。
    """
    book_id = item["book"]["bookId"]
    title = item["book"]["title"]
    path = tmp_path / sync.raw_filename(title, book_id)
    _write_asset(path, make_asset(item=item, **asset_kwargs))
    return path


def test_safe_filename_replaces_illegal_chars() -> None:
    """非法字符会被替换成下划线。"""
    assert sync.safe_filename("a/b: c?") == "a_b__c_"


def test_raw_filename_appends_book_id() -> None:
    """原始文件名统一为 {书名}_{bookId}.json。"""
    assert sync.raw_filename("百年孤独", "935536") == "百年孤独_935536.json"


def test_book_fingerprint_changes_when_note_count_changes() -> None:
    """划线数变化会体现在指纹里。"""
    before = sync.book_fingerprint(make_notebook_item(note_count=3))
    after = sync.book_fingerprint(make_notebook_item(note_count=4))
    assert before != after
    assert after["noteCount"] == 4


def test_needs_sync_when_force() -> None:
    """--force 时无条件返回强制刷新。"""
    item = make_notebook_item()
    assert sync.needs_sync(item, Path("/nonexistent.json"), {}, force=True) == "强制刷新"


def test_needs_sync_when_file_missing(tmp_path: Path) -> None:
    """本地文件不存在时返回本地无文件。"""
    item = make_notebook_item()
    assert sync.needs_sync(item, tmp_path / "missing.json", {}) == "本地无文件"


def test_needs_sync_when_no_fingerprint(tmp_path: Path) -> None:
    """没有指纹记录（旧版本写的数据）时返回无指纹记录。"""
    item = make_notebook_item()
    file_path = _make_local_book(tmp_path, item)
    assert sync.needs_sync(item, file_path, {}) == "无指纹记录"


def test_needs_sync_reports_changed_field(tmp_path: Path) -> None:
    """指纹变化时返回具体变化的字段名。"""
    item = make_notebook_item()
    file_path = _make_local_book(tmp_path, item)
    old_item = make_notebook_item(note_count=99)
    prev = {"fingerprint": sync.book_fingerprint(old_item), "last_sync": FIXED_NOW}
    assert sync.needs_sync(item, file_path, prev) == "有变化: noteCount"


def test_needs_sync_returns_none_when_unchanged(
    tmp_path: Path, monkeypatch: Any
) -> None:
    """指纹一致、文件完整、未超期时返回 None（跳过）。"""
    monkeypatch.setattr(sync.time, "time", lambda: FIXED_NOW)
    item = make_notebook_item()
    file_path = _make_local_book(tmp_path, item)
    assert sync.needs_sync(item, file_path, _prev_for(item)) is None


def test_needs_sync_when_local_file_incomplete(
    tmp_path: Path, monkeypatch: Any
) -> None:
    """文件里的划线条数和概览对不上时判定不完整。"""
    monkeypatch.setattr(sync.time, "time", lambda: FIXED_NOW)
    item = make_notebook_item(note_count=2)
    file_path = _make_local_book(tmp_path, item)
    assert sync.needs_sync(item, file_path, _prev_for(item)) == "本地文件不完整"


def test_needs_sync_when_chapters_missing(tmp_path: Path, monkeypatch: Any) -> None:
    """旧文件缺少 book_chapters 时要求重拉。"""
    monkeypatch.setattr(sync.time, "time", lambda: FIXED_NOW)
    item = make_notebook_item()
    file_path = _make_local_book(tmp_path, item, with_chapters=False)
    assert sync.needs_sync(item, file_path, _prev_for(item)) == "缺少章节信息"


def test_needs_sync_when_stale(tmp_path: Path, monkeypatch: Any) -> None:
    """超过 stale_days 天未同步时兜底刷新。"""
    monkeypatch.setattr(sync.time, "time", lambda: FIXED_NOW)
    item = make_notebook_item()
    file_path = _make_local_book(tmp_path, item)
    prev = _prev_for(item, last_sync=FIXED_NOW - 8 * 86400)
    assert sync.needs_sync(item, file_path, prev) == "距上次同步超过 7 天"


def test_cleanup_duplicate_files_keeps_canonical_even_if_legacy_newer(
    tmp_path: Path, monkeypatch: Any
) -> None:
    """同一本书的两个文件里，规范命名优先于修改时间。"""
    raw_dir = tmp_path / "raw"
    raw_dir.mkdir()
    dup_dir = raw_dir / "_duplicates"
    monkeypatch.setattr(sync, "SAVE_DIR", raw_dir)
    monkeypatch.setattr(sync, "DUPLICATE_DIR", dup_dir)

    legacy = raw_dir / "测试书.json"
    canonical = raw_dir / "测试书_1001.json"
    _write_asset(legacy, make_asset())
    _write_asset(canonical, make_asset())
    os.utime(legacy, (FIXED_NOW + 100, FIXED_NOW + 100))
    os.utime(canonical, (FIXED_NOW, FIXED_NOW))

    moved = sync.cleanup_duplicate_files()

    assert moved == 1
    assert canonical.exists()
    assert not legacy.exists()
    assert (dup_dir / "测试书.json").exists()


def test_cleanup_duplicate_files_keeps_newest_canonical(
    tmp_path: Path, monkeypatch: Any
) -> None:
    """书名改名后同一 bookId 的两个规范文件，保留最新的一个。"""
    raw_dir = tmp_path / "raw"
    raw_dir.mkdir()
    dup_dir = raw_dir / "_duplicates"
    monkeypatch.setattr(sync, "SAVE_DIR", raw_dir)
    monkeypatch.setattr(sync, "DUPLICATE_DIR", dup_dir)

    old_name = raw_dir / "旧书名_1001.json"
    new_name = raw_dir / "新书名_1001.json"
    _write_asset(old_name, make_asset())
    _write_asset(new_name, make_asset())
    os.utime(old_name, (FIXED_NOW, FIXED_NOW))
    os.utime(new_name, (FIXED_NOW + 100, FIXED_NOW + 100))

    moved = sync.cleanup_duplicate_files()

    assert moved == 1
    assert new_name.exists()
    assert not old_name.exists()
    assert (dup_dir / "旧书名_1001.json").exists()


def test_fetch_notebooks_paginates_with_last_sort(monkeypatch: Any) -> None:
    """笔记本列表会用 lastSort 翻页直到 hasMore 为 0。"""
    calls: list[dict[str, Any]] = []

    def fake_call(api_name: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        payload = dict(params or {})
        calls.append(payload)
        if "lastSort" not in payload:
            return {"books": [{"sort": 100, "book": {"bookId": "1"}}], "hasMore": 1}
        return {"books": [{"sort": 50, "book": {"bookId": "2"}}], "hasMore": 0}

    monkeypatch.setattr(sync, "call_gateway", fake_call)
    monkeypatch.setattr(sync.time, "sleep", lambda _: None)

    books = sync.fetch_notebooks()

    assert [item["book"]["bookId"] for item in books] == ["1", "2"]
    assert calls[1]["lastSort"] == 100


def test_fetch_all_reviews_calls_api_once(monkeypatch: Any) -> None:
    """长笔记接口只调用一次（防止重复拉取）。"""
    called: list[str] = []

    def fake_call(api_name: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        called.append(api_name)
        return {"reviews": [{"reviewId": "r1"}], "totalCount": 1, "synckey": 7}

    monkeypatch.setattr(sync, "call_gateway", fake_call)

    reviews, synckey = sync.fetch_all_reviews("1001")

    assert len(reviews) == 1
    assert synckey == 7
    assert called == ["/review/list/mine"]


def test_fetch_reading_stats_collects_overall_years_and_monthly(monkeypatch: Any) -> None:
    """阅读统计按 overall → 各年 annually → monthly 顺序抓取并汇总。"""
    modes: list[str] = []

    def fake_call(api_name: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        assert api_name == "/readdata/detail"
        mode = (params or {}).get("mode", "")
        modes.append(mode)
        if mode == "overall":
            return {"registTime": 1_704_067_200, "totalReadTime": 100}  # 2024 年注册
        if mode == "annually":
            return {"totalReadTime": 50}
        return {"totalReadTime": 10}

    monkeypatch.setattr(sync, "call_gateway", fake_call)
    monkeypatch.setattr(sync.time, "sleep", lambda _: None)

    stats = sync.fetch_reading_stats(current_year=2026, fetched_at=FIXED_NOW)

    assert stats["fetched_at"] == FIXED_NOW
    assert stats["overall"]["totalReadTime"] == 100
    assert sorted(stats["by_year"]) == ["2024", "2025", "2026"]
    assert modes == ["overall", "annually", "annually", "annually", "monthly"]


def test_stats_years_limited_to_recent_years() -> None:
    """注册很早时也只回溯最近 MAX_STATS_YEARS 年。"""
    years = sync.stats_years({"registTime": 1_420_070_400}, current_year=2026)  # 2015 年注册
    assert years == [2022, 2023, 2024, 2025, 2026]


def test_fetch_shelf_returns_books(monkeypatch: Any) -> None:
    """fetch_shelf 调 /shelf/sync 并返回 books 数组。"""
    called: list[str] = []

    def fake_call(api_name: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        called.append(api_name)
        return {"books": [make_shelf_book()], "albums": []}

    monkeypatch.setattr(sync, "call_gateway", fake_call)

    shelf_books = sync.fetch_shelf()

    assert called == ["/shelf/sync"]
    assert [book["bookId"] for book in shelf_books or []] == ["2002"]


def test_fetch_progress_returns_book_field(monkeypatch: Any) -> None:
    """fetch_progress 调 /book/getprogress 并返回 book 字段。"""
    calls: list[dict[str, Any]] = []

    def fake_call(api_name: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        calls.append({"api_name": api_name, "params": dict(params or {})})
        return {"book": {"progress": 100, "finishTime": 1700000500}}

    monkeypatch.setattr(sync, "call_gateway", fake_call)

    progress = sync.fetch_progress("2002")

    assert progress == {"progress": 100, "finishTime": 1700000500}
    assert calls == [{"api_name": "/book/getprogress", "params": {"bookId": "2002"}}]


def test_sync_shelf_backfills_only_finished_books_without_notes(
    tmp_path: Path, monkeypatch: Any
) -> None:
    """只给「读完且无笔记」的书补进度；有笔记的、没读完的书都不调 getprogress。"""
    shelf_file = tmp_path / "weread_shelf.json"
    monkeypatch.setattr(sync, "SHELF_FILE", shelf_file)
    monkeypatch.setattr(sync.time, "sleep", lambda _: None)
    progress_calls: list[str] = []

    def fake_call(api_name: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        if api_name == "/shelf/sync":
            return {
                "books": [
                    make_shelf_book(book_id="1001", finish_reading=1),  # 有笔记
                    make_shelf_book(book_id="2002", finish_reading=1),  # 读完且无笔记 → 补
                    make_shelf_book(book_id="3003", finish_reading=0),  # 没读完 → 不补
                ]
            }
        progress_calls.append(str((params or {}).get("bookId")))
        return {"book": {"progress": 100}}

    monkeypatch.setattr(sync, "call_gateway", fake_call)

    result = sync.sync_shelf({"1001"})

    assert result is not None
    assert len(result["books"]) == 3
    assert sorted(result["progress"]) == ["2002"]
    assert progress_calls == ["2002"]


def test_sync_shelf_reuses_cached_progress_when_unchanged(
    tmp_path: Path, monkeypatch: Any
) -> None:
    """上次补过且 readUpdateTime 没变的书直接复用缓存，不再请求 getprogress。"""
    shelf_file = tmp_path / "weread_shelf.json"
    shelf_book = make_shelf_book(book_id="2002", finish_reading=1, read_update_time=1700000500)
    shelf_file.write_text(
        json.dumps(
            {
                "fetched_at": 1,
                "books": [shelf_book],
                "progress": {"2002": {"progress": 100}},
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(sync, "SHELF_FILE", shelf_file)
    monkeypatch.setattr(sync.time, "sleep", lambda _: None)

    def fake_call(api_name: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        if api_name == "/shelf/sync":
            return {"books": [shelf_book]}
        raise AssertionError("命中缓存时不应该再调 /book/getprogress")

    monkeypatch.setattr(sync, "call_gateway", fake_call)

    result = sync.sync_shelf(set())

    assert result is not None
    assert result["progress"] == {"2002": {"progress": 100}}


def test_fetch_readinfo_maps_summary_fields(monkeypatch: Any) -> None:
    """fetch_readinfo 只留汇总字段（时长/天数/进度/最近阅读时间），不存逐日明细。"""
    calls: list[dict[str, Any]] = []

    def fake_call(api_name: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        calls.append({"api_name": api_name, "params": dict(params or {})})
        return {
            "readingTime": 8901,
            "totalReadDay": 3,
            "readingProgress": 8,
            "readDetail": {
                "lastReadingDate": 1798473600,
                "beginReadingDate": 1747328990,
                "data": [{"readDate": 1798300800, "readTime": 7199}],
            },
        }

    monkeypatch.setattr(sync, "call_gateway", fake_call)

    info = sync.fetch_readinfo("3300075272")

    assert info == {
        "readingTime": 8901,
        "totalReadDay": 3,
        "readingProgress": 8,
        "lastReadingDate": 1798473600,
        "beginReadingDate": 1747328990,
    }
    assert calls == [
        {"api_name": "/book/readinfo", "params": {"bookId": "3300075272"}}
    ]


def test_fetch_readinfo_falls_back_to_read_detail_totals(monkeypatch: Any) -> None:
    """顶层没有时长/天数时回退读 readDetail 里的合计值。"""

    def fake_call(api_name: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        return {
            "readDetail": {
                "totalReadingTime": 600,
                "totalReadDay": 2,
                "lastReadingDate": 1798473600,
            }
        }

    monkeypatch.setattr(sync, "call_gateway", fake_call)

    info = sync.fetch_readinfo("1001")

    assert info["readingTime"] == 600
    assert info["totalReadDay"] == 2
    assert info["readingProgress"] is None


def test_sync_readinfo_reuses_cache_when_stamp_unchanged(
    tmp_path: Path, monkeypatch: Any
) -> None:
    """第二次跑时进度/最近阅读时间没变 → 全部命中缓存，不发请求。"""
    readinfo_file = tmp_path / "weread_readinfo.json"
    monkeypatch.setattr(sync, "READINFO_FILE", readinfo_file)
    monkeypatch.setattr(sync.time, "sleep", lambda _: None)
    calls: list[str] = []

    def fake_call(api_name: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        calls.append(str((params or {}).get("bookId")))
        return {"readingTime": 100, "totalReadDay": 1, "readingProgress": 5, "readDetail": {}}

    monkeypatch.setattr(sync, "call_gateway", fake_call)
    items = [make_notebook_item(book_id="1001")]
    shelf_books = [make_shelf_book(book_id="2002")]

    first = sync.sync_readinfo(items, shelf_books)
    readinfo_file.write_text(json.dumps(first, ensure_ascii=False), encoding="utf-8")
    first_calls = list(calls)
    calls.clear()
    second = sync.sync_readinfo(items, shelf_books)

    assert sorted(first["books"]) == ["1001", "2002"]
    assert first_calls == ["1001", "2002"]
    assert calls == []
    assert sorted(second["books"]) == ["1001", "2002"]


def test_sync_readinfo_refetches_when_read_time_changes(
    tmp_path: Path, monkeypatch: Any
) -> None:
    """最近阅读时间变化时只重拉那一本，其它继续用缓存。"""
    readinfo_file = tmp_path / "weread_readinfo.json"
    monkeypatch.setattr(sync, "READINFO_FILE", readinfo_file)
    monkeypatch.setattr(sync.time, "sleep", lambda _: None)
    calls: list[str] = []

    def fake_call(api_name: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        calls.append(str((params or {}).get("bookId")))
        return {"readingTime": 100, "totalReadDay": 1, "readingProgress": 5, "readDetail": {}}

    monkeypatch.setattr(sync, "call_gateway", fake_call)
    items = [make_notebook_item(book_id="1001")]
    shelf_books = [make_shelf_book(book_id="2002", read_update_time=1700000500)]
    first = sync.sync_readinfo(items, shelf_books)
    readinfo_file.write_text(json.dumps(first, ensure_ascii=False), encoding="utf-8")
    calls.clear()
    shelf_books[0]["readUpdateTime"] = 1700009999

    second = sync.sync_readinfo(items, shelf_books)

    assert calls == ["2002"]
    assert second["books"]["2002"]["stamp"] == sync.readinfo_stamp(
        None, shelf_books[0]
    )


def test_fetch_bookinfo_maps_intro_and_rating(monkeypatch: Any) -> None:
    """fetch_bookinfo 只留简介/评分等几个几乎不变的字段。"""

    def fake_call(api_name: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        assert api_name == "/book/info"
        assert params == {"bookId": "1001"}
        return {
            "intro": "简介正文",
            "newRating": 951,
            "newRatingCount": 120,
            "isbn": "978",
            "publisher": "出版社",
            "wordCount": 120000,
            "title": "测试书",
        }

    monkeypatch.setattr(sync, "call_gateway", fake_call)

    info = sync.fetch_bookinfo("1001")

    assert info == {
        "intro": "简介正文",
        "rating": 951,
        "ratingCount": 120,
        "isbn": "978",
        "publisher": "出版社",
        "wordCount": 120000,
    }


def test_sync_bookinfo_caches_forever(tmp_path: Path, monkeypatch: Any) -> None:
    """简介/评分抓过一次就缓存，第二次一个请求也不发。"""
    bookinfo_file = tmp_path / "weread_bookinfo.json"
    monkeypatch.setattr(sync, "BOOKINFO_FILE", bookinfo_file)
    monkeypatch.setattr(sync.time, "sleep", lambda _: None)
    calls: list[str] = []

    def fake_call(api_name: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        calls.append(str((params or {}).get("bookId")))
        return {"intro": "简介", "newRating": 900}

    monkeypatch.setattr(sync, "call_gateway", fake_call)
    items = [make_notebook_item(book_id="1001")]
    shelf_books = [make_shelf_book(book_id="2002")]

    first = sync.sync_bookinfo(items, shelf_books)
    bookinfo_file.write_text(json.dumps(first, ensure_ascii=False), encoding="utf-8")
    calls.clear()
    second = sync.sync_bookinfo(items, shelf_books)

    assert sorted(first["books"]) == ["1001", "2002"]
    assert calls == []
    assert sorted(second["books"]) == ["1001", "2002"]
