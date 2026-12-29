"""notion_layout 的单元测试（纯函数，不联网）。"""

import io
import json
from datetime import date
from pathlib import Path
from typing import Any

import pytest
from PIL import Image

from notion_layout import (
    BOOKSHELF_HINT,
    DEFAULT_LAYOUT,
    HEATMAP_COLORS,
    NO_CHAPTER,
    book_status,
    book_year,
    bookshelf_summary_text,
    build_book_blocks,
    build_bookshelf_blocks,
    build_stats_blocks,
    bytes_hash,
    content_hash,
    database_properties,
    format_duration,
    group_chapters,
    heatmap_level,
    heatmap_title,
    image_block,
    iso_time,
    load_layout,
    page_cover,
    page_properties,
    progress_bar_rich_text,
    read_time_text,
    render_heatmap_png,
    rich_text,
    year_grid,
    year_name_map,
    year_select_options,
)
from tests.factories import make_book, make_highlight, make_stats, make_thought


def _block_text(block: dict[str, Any]) -> str:
    """取 block 的纯文本内容（测试辅助）。"""
    block_type = block["type"]
    rich = block[block_type].get("rich_text", [])
    return "".join(item["text"]["content"] for item in rich)


def test_rich_text_splits_long_text() -> None:
    """超过 2000 字符的文本会被切成多段。"""
    items = rich_text("a" * 4500)
    assert [len(item["text"]["content"]) for item in items] == [2000, 2000, 500]


def test_rich_text_keeps_empty_string_as_one_segment() -> None:
    """空文本也返回一段，避免 Notion 拒收空 rich_text 数组。"""
    assert rich_text("") == [{"type": "text", "text": {"content": ""}}]


@pytest.mark.parametrize(
    ("seconds", "expected"),
    [
        (7260, "2 小时 1 分钟"),
        (3600, "1 小时"),
        (120, "2 分钟"),
        (10, "不足 1 分钟"),
        (None, "0 分钟"),
    ],
)
def test_format_duration(seconds: int | None, expected: str) -> None:
    """秒数转成中文可读时长。"""
    assert format_duration(seconds) == expected


def test_iso_time_converts_cst() -> None:
    """北京时间字符串转 ISO 8601（带 +08:00）。"""
    assert iso_time("2023-11-15 06:13") == "2023-11-15T06:13:00+08:00"
    assert iso_time("不是时间") is None
    assert iso_time(None) is None


def test_database_properties_use_layout_names() -> None:
    """建库 schema 使用配置里的属性名和类型。"""
    layout = load_layout(None)
    properties = database_properties(layout)
    names = layout["properties"]
    assert properties[names["title"]] == {"title": {}}
    assert properties[names["author"]] == {"rich_text": {}}
    assert properties[names["categories"]]["multi_select"] == {"options": []}
    assert properties[names["progress"]] == {"number": {"format": "number"}}
    assert properties[names["lastNoteTime"]] == {"date": {}}
    assert properties[names["finishReading"]] == {"checkbox": {}}
    assert properties[names["lastReadTime"]] == {"date": {}}


def test_page_properties_maps_book_fields() -> None:
    """book 字段正确映射到 properties，分类去重。"""
    layout = load_layout(None)
    book = make_book(
        categories=["文学", "文学", "技术"],
        reading_progress=77,
        highlight_count=3,
        thought_count=4,
    )

    properties = page_properties(book, layout)

    names = layout["properties"]
    assert properties[names["title"]] == {
        "title": [{"type": "text", "text": {"content": "测试书"}}]
    }
    assert properties[names["author"]]["rich_text"][0]["text"]["content"] == "测试作者"
    assert properties[names["categories"]]["multi_select"] == [
        {"name": "文学"},
        {"name": "技术"},
    ]
    assert properties[names["progress"]] == {"number": 77}
    assert properties[names["highlightCount"]] == {"number": 3}
    assert properties[names["thoughtCount"]] == {"number": 4}
    assert properties[names["lastNoteTime"]] == {
        "date": {"start": "2023-11-15T06:13:00+08:00"}
    }
    assert properties[names["finishReading"]] == {"checkbox": False}
    assert properties[names["lastReadTime"]] == {
        "date": {"start": "2023-11-15T06:13:00+08:00"}
    }


def test_page_properties_marks_finished_book_and_unknown_progress() -> None:
    """finishReading=1 → 读完勾选；readingProgress=None → 进度留空。"""
    layout = load_layout(None)

    properties = page_properties(
        make_book(finish_reading=1, reading_progress=None, last_read_time=None), layout
    )

    names = layout["properties"]
    assert properties[names["finishReading"]] == {"checkbox": True}
    assert properties[names["progress"]] == {"number": None}
    assert properties[names["lastReadTime"]] == {"date": None}


def test_page_properties_without_last_note_time_has_null_date() -> None:
    """没有最近笔记时间时 date 属性写 None。"""
    layout = load_layout(None)
    properties = page_properties(make_book(last_note_time=None), layout)
    assert properties[layout["properties"]["lastNoteTime"]] == {"date": None}


def test_page_cover_respects_show_cover_flag() -> None:
    """showCover=false 时不生成封面。"""
    layout = load_layout(None)
    assert page_cover(make_book(), layout) == {
        "type": "external",
        "external": {"url": "https://example.com/cover.jpg"},
    }
    layout["showCover"] = False
    assert page_cover(make_book(), layout) is None


def test_page_cover_is_none_without_cover_url() -> None:
    """没有封面 URL 时返回 None。"""
    assert page_cover(make_book(cover=""), load_layout(None)) is None


def test_load_layout_merges_file_over_defaults(tmp_path: Path) -> None:
    """配置文件只覆盖指定字段，其余用默认值补齐。"""
    layout_file = tmp_path / "notion_layout.json"
    layout_file.write_text(
        json.dumps({"showCover": False, "properties": {"title": "名称"}}, ensure_ascii=False),
        encoding="utf-8",
    )

    layout = load_layout(layout_file)

    assert layout["showCover"] is False
    assert layout["properties"]["title"] == "名称"
    assert layout["properties"]["author"] == DEFAULT_LAYOUT["properties"]["author"]


def test_group_chapters_attaches_thoughts_and_collects_leftovers() -> None:
    """同 (chapterUid, range) 的想法挂到划线下面，整本书评归到「未分章」。"""
    highlights = [
        make_highlight(bookmark_id="h_0", chapter_uid=10, chapter_idx=1, text_range="2-4"),
        make_highlight(bookmark_id="h_2", chapter_uid=11, chapter_idx=2, text_range="1-5"),
    ]
    thoughts = [
        make_thought(review_id="t_1", chapter_uid=10, text_range="2-4", content="对应想法"),
        make_thought(
            review_id="t_book",
            chapter_uid=None,
            chapter_idx=None,
            chapter_title=None,
            content="整本书评",
            abstract="",
        ),
    ]

    chapters = group_chapters(highlights, thoughts)

    assert [chapter["chapterUid"] for chapter in chapters] == [10, 11, NO_CHAPTER]
    first = chapters[0]
    assert first["items"][0]["highlight"]["bookmarkId"] == "h_0"
    assert [thought["reviewId"] for thought in first["items"][0]["thoughts"]] == ["t_1"]
    last = chapters[2]
    assert last["items"][0]["highlight"] is None
    assert [thought["reviewId"] for thought in last["items"][0]["thoughts"]] == ["t_book"]


def test_build_book_blocks_summary_for_no_notes_book() -> None:
    """无笔记的书只有一行摘要：未知进度显示「阅读进度未知」，读完显示「已读完」。"""
    unknown = build_book_blocks(
        make_book(
            reading_progress=None,
            has_notes=False,
            highlight_count=0,
            thought_count=0,
        ),
        [],
        [],
        load_layout(None),
    )
    finished = build_book_blocks(
        make_book(
            reading_progress=30,
            finish_reading=1,
            has_notes=False,
            highlight_count=0,
            thought_count=0,
        ),
        [],
        [],
        load_layout(None),
    )

    assert len(unknown) == 1
    assert "阅读进度未知" in _block_text(unknown[0])
    assert "已读完" in _block_text(finished[0])


def test_build_book_blocks_renders_summary_and_chapter_toggle() -> None:
    """页面正文 = 概览段落 + 一个章节 toggle（里面是引用和想法）。"""
    layout = load_layout(None)
    blocks = build_book_blocks(
        make_book(reading_progress=50, highlight_count=1, thought_count=1),
        [make_highlight()],
        [make_thought()],
        layout,
    )

    assert blocks[0]["type"] == "paragraph"
    summary = _block_text(blocks[0])
    assert "测试作者" in summary
    assert "阅读进度 50%" in summary
    assert "划线 1 条 · 想法 1 条" in summary

    toggle = blocks[1]
    assert toggle["type"] == "toggle"
    assert _block_text(toggle) == "第一章 开始"
    children = toggle["toggle"]["children"]
    assert [child["type"] for child in children] == ["quote", "paragraph"]
    assert _block_text(children[0]) == "一条划线"
    assert _block_text(children[1]) == "💭 我的想法"


def test_build_book_blocks_renders_standalone_thought_without_abstract() -> None:
    """没有对应划线、也没有原文的想法：归到「未分章」并只渲染想法段落。"""
    blocks = build_book_blocks(
        make_book(highlight_count=0, thought_count=1),
        [],
        [
            make_thought(
                chapter_uid=None,
                chapter_idx=None,
                chapter_title=None,
                content="整本书评",
                abstract="",
            )
        ],
        load_layout(None),
    )

    toggle = blocks[1]
    assert _block_text(toggle) == "未分章"
    children = toggle["toggle"]["children"]
    assert [child["type"] for child in children] == ["paragraph"]
    assert _block_text(children[0]) == "💭 整本书评"


def test_build_book_blocks_splits_large_chapters() -> None:
    """单章内容超过 chapterChunkSize 时拆成多个 toggle（避开 100 children 限制）。"""
    layout = load_layout(None)
    layout["chapterChunkSize"] = 2
    highlights = [
        make_highlight(bookmark_id="h_1", text_range="1-10"),
        make_highlight(bookmark_id="h_2", mark_text="第二条划线", text_range="11-20"),
    ]
    thoughts = [
        make_thought(review_id="t_1", text_range="1-10"),
        make_thought(review_id="t_2", content="第二个想法", text_range="11-20"),
    ]

    blocks = build_book_blocks(make_book(highlight_count=2, thought_count=2), highlights, thoughts, layout)

    toggles = [block for block in blocks if block["type"] == "toggle"]
    assert [_block_text(toggle) for toggle in toggles] == [
        "第一章 开始 (1/2)",
        "第一章 开始 (2/2)",
    ]
    assert all(len(toggle["toggle"]["children"]) <= 2 for toggle in toggles)


def test_build_book_blocks_appends_timestamps_when_enabled() -> None:
    """showTimestamps=true 时划线和想法带上创建时间。"""
    layout = load_layout(None)
    layout["showTimestamps"] = True

    blocks = build_book_blocks(make_book(), [make_highlight()], [make_thought()], layout)

    children = blocks[1]["toggle"]["children"]
    assert _block_text(children[0]) == "一条划线\n—— 2023-11-15 06:13"
    assert _block_text(children[1]) == "💭 我的想法（2023-11-15 06:15）"


def test_build_stats_blocks_renders_overview_years_and_image() -> None:
    """统计页包含总览、排行、年度时长和热力图图片；区分有笔记的书与书架总数。"""
    books = [make_book(), make_book(book_id="2002", title="无笔记的书", has_notes=False)]
    blocks = build_stats_blocks(make_stats(), books, load_layout(None), "upload_1")

    joined = "\n".join(_block_text(block) for block in blocks if block["type"] != "image")
    assert "累计阅读 2 小时" in joined
    assert "阅读 12 天" in joined
    assert "有笔记的书 1 本" in joined
    assert "书架 2 本" in joined
    assert "读过：3本" in joined
    assert "偏好分类：文学、技术" in joined
    assert "偏好时段：偏好夜间阅读" in joined
    assert "《测试书》 1 小时" in joined
    assert "2025 年：1 小时，6 天" in joined
    images = [block for block in blocks if block["type"] == "image"]
    assert images == [image_block("upload_1")]


def test_build_stats_blocks_without_stats_shows_placeholder() -> None:
    """没有统计数据时只放一条提示。"""
    blocks = build_stats_blocks(None, [], load_layout(None), None)

    assert len(blocks) == 1
    assert "暂无阅读统计" in _block_text(blocks[0])


@pytest.mark.parametrize(
    ("seconds", "expected"),
    [(0, 0), (899, 1), (900, 2), (1799, 2), (1800, 3), (3599, 3), (3600, 4)],
)
def test_heatmap_level_thresholds(seconds: int, expected: int) -> None:
    """热力图等级按 15/30/60 分钟分段。"""
    assert heatmap_level(seconds) == expected


def test_year_grid_aligns_weeks_and_skips_outside_and_future_days() -> None:
    """按周一列对齐；年份外和 today 之后的格子为 None；等级正确。"""
    daily = {"2024-12-31": 500, "2025-01-01": 4000, "2025-01-02": 100}

    grid = year_grid(daily, 2025, today=date(2025, 1, 10))

    assert len(grid) == 53
    assert all(len(column) == 7 for column in grid)
    # 2025-01-01 是周三：第一列周一是 2024-12-30，周一/周二不属于 2025
    assert grid[0][0] is None
    assert grid[0][1] is None
    assert grid[0][2] == 4
    assert grid[0][3] == 1
    # 2025-01-10 之后的周六（01-11）不画
    assert grid[1][5] is None


def test_heatmap_title_formats_total_hours() -> None:
    """标题按年份汇总小时数；不足 0.1 小时显示分钟。"""
    assert (
        heatmap_title({"2025-01-01": 3600, "2025-01-02": 1800}, 2025)
        == "2025: 1.5 hours"
    )
    assert (
        heatmap_title({"2025-01-01": 5 * 3600, "2024-12-31": 9999}, 2025)
        == "2025: 5 hours"
    )
    assert heatmap_title({"2025-01-01": 120}, 2025) == "2025: 2 min"
    assert heatmap_title({}, 2025) == "2025: 0 min"


def test_render_heatmap_png_has_palette_colors_and_is_stable() -> None:
    """渲染出的 PNG 包含各等级颜色，且同输入结果稳定。"""
    daily = {"2025-01-01": 4000, "2025-01-02": 600}

    png = render_heatmap_png(daily, 2025, date(2025, 1, 10))

    assert png.startswith(b"\x89PNG\r\n\x1a\n")
    image = Image.open(io.BytesIO(png)).convert("RGB")
    assert image.width > 400
    assert image.height > 100
    colors = {color for _, color in image.getcolors(maxcolors=1_000_000)}
    assert HEATMAP_COLORS[4] in colors  # 2025-01-01 >= 60 分钟
    assert HEATMAP_COLORS[1] in colors  # 2025-01-02 < 15 分钟
    assert HEATMAP_COLORS[0] in colors  # 无阅读的空白格
    assert bytes_hash(png) == bytes_hash(
        render_heatmap_png(daily, 2025, date(2025, 1, 10))
    )


def test_content_hash_changes_with_content() -> None:
    """内容变化时 hash 也会变。"""
    assert content_hash({"a": 1}) != content_hash({"a": 2})
    assert bytes_hash(b"a") != bytes_hash(b"b")


def test_database_properties_declare_bookshelf_columns() -> None:
    """状态/年份/阅读时长/封面 四列的类型和选项。"""
    layout = load_layout(None)
    names = layout["properties"]
    properties = database_properties(layout)

    assert properties[names["cover"]] == {"files": {}}
    assert properties[names["status"]] == {
        "select": {"options": [{"name": "已读"}, {"name": "在读"}, {"name": "想读"}]}
    }
    assert properties[names["year"]] == {"select": {"options": []}}
    assert properties[names["progressBar"]] == {"rich_text": {}}
    assert properties[names["readTime"]] == {"rich_text": {}}


def test_book_status_infers_done_reading_want_and_unknown() -> None:
    """状态推断：读完=已读，有进度=在读，在书架且进度 0=想读，进度未知留空。"""
    assert book_status(make_book(finish_reading=1, reading_progress=100)) == "已读"
    assert book_status(make_book(finish_reading=0, reading_progress=8)) == "在读"
    assert book_status(make_book(finish_reading=0, reading_progress=0)) == "想读"
    assert (
        book_status(make_book(finish_reading=0, reading_progress=None, has_notes=False, in_shelf=False))
        is None
    )
    assert book_status(make_book(finish_reading=0, reading_progress=0, in_shelf=False)) is None


def test_book_status_falls_back_when_progress_unknown() -> None:
    """进度未知时：有阅读时长或记过笔记算在读，在书架算想读，都没有才留空。"""
    assert book_status(make_book(reading_progress=None, read_seconds=300)) == "在读"
    assert book_status(make_book(reading_progress=None, has_notes=True)) == "在读"
    assert (
        book_status(make_book(reading_progress=None, has_notes=False, in_shelf=True))
        == "想读"
    )
    assert (
        book_status(
            make_book(reading_progress=None, has_notes=False, in_shelf=False, read_seconds=0)
        )
        is None
    )


def test_book_year_prefers_last_read_time_then_note_time() -> None:
    """年份优先取最近阅读时间，没有就回退最近笔记时间，都没有则为空。"""
    assert (
        book_year(
            make_book(last_read_time="2025-03-02 10:00", last_note_time="2023-01-01 00:00")
        )
        == 2025
    )
    assert book_year(make_book(last_read_time=None, last_note_time="2023-11-15 06:13")) == 2023
    assert book_year(make_book(last_read_time=None, last_note_time=None)) is None


def test_progress_bar_rich_text_fills_green_and_grays_the_rest() -> None:
    """65% → 百分数在前 + 8 格绿 + 4 格灰（总宽 12 格）。"""
    segments = progress_bar_rich_text(make_book(reading_progress=65))

    assert [seg["text"]["content"] for seg in segments] == ["65% ", "━━━━━━━━", "────"]
    assert segments[1]["annotations"] == {"color": "green"}
    assert segments[2]["annotations"] == {"color": "gray"}
    assert segments[0].get("annotations") is None


def test_progress_bar_rich_text_handles_zero_and_full() -> None:
    """0% 只有灰格，100% 只有绿格，未知进度返回空文本。"""
    zero_segments = progress_bar_rich_text(make_book(reading_progress=0))
    full_segments = progress_bar_rich_text(make_book(reading_progress=100))
    unknown_segments = progress_bar_rich_text(make_book(reading_progress=None))

    assert [seg["text"]["content"] for seg in zero_segments] == ["0% ", "─" * 12]
    assert [seg["text"]["content"] for seg in full_segments] == ["100% ", "━" * 12]
    assert unknown_segments == rich_text("")


def test_read_time_text_formats_seconds_and_skips_missing() -> None:
    """单本时长格式化；没有数据或 0 秒时留空，不显示「0 分钟」干扰阅读。"""
    assert read_time_text(make_book(read_seconds=8901)) == "2 小时 28 分钟"
    assert read_time_text(make_book(read_seconds=0)) == ""
    assert read_time_text(make_book(read_seconds=None)) == ""


def test_page_properties_include_bookshelf_columns() -> None:
    """页面属性包含 封面(files)/状态/年份/阅读时长。"""
    layout = load_layout(None)
    names = layout["properties"]

    properties = page_properties(make_book(read_seconds=8901), layout)

    assert properties[names["cover"]] == {
        "files": [
            {
                "type": "external",
                "name": "封面",
                "external": {"url": "https://example.com/cover.jpg"},
            }
        ]
    }
    assert properties[names["status"]] == {"select": {"name": "在读"}}
    assert properties[names["year"]] == {"select": {"name": "2023"}}
    bar_text = "".join(
        seg["text"]["content"] for seg in properties[names["progressBar"]]["rich_text"]
    )
    assert bar_text == "50% ━━━━━━──────"
    assert properties[names["readTime"]]["rich_text"][0]["text"]["content"] == (
        "2 小时 28 分钟"
    )


def test_page_properties_leave_status_and_year_empty_when_unknown() -> None:
    """进度和两个时间都未知时，状态/年份写 None（清空而不是瞎猜）。"""
    layout = load_layout(None)
    names = layout["properties"]

    properties = page_properties(
        make_book(
            reading_progress=None,
            last_read_time=None,
            last_note_time=None,
            has_notes=False,
            in_shelf=False,
        ),
        layout,
    )

    assert properties[names["status"]] == {"select": None}
    assert properties[names["year"]] == {"select": None}


def test_page_properties_cover_files_empty_without_cover() -> None:
    """没有封面 URL 时 files 属性写空列表。"""
    layout = load_layout(None)
    properties = page_properties(make_book(cover=""), layout)
    assert properties[layout["properties"]["cover"]] == {"files": []}


def test_bookshelf_summary_text_counts_books() -> None:
    """概览行：累计时长 ｜ 书架 ｜ 读完 ｜ 有笔记。"""
    books = [
        make_book(book_id="1", finish_reading=1),  # 在书架、已读完
        make_book(book_id="2", finish_reading=0, has_notes=False, in_shelf=True),
        make_book(book_id="3", has_notes=True, in_shelf=False),
    ]

    text = bookshelf_summary_text(make_stats(), books)

    assert text == "累计阅读 2 小时 ｜ 书架 2 本 ｜ 读完 1 本 ｜ 有笔记 2 本"


def test_year_select_options_are_descending() -> None:
    """年份选项倒序且带数量（分组标题直接显示选项名）。"""
    books = [
        make_book(book_id="1", last_read_time="2024-05-01 10:00"),
        make_book(book_id="2", last_read_time="2026-01-02 10:00"),
        make_book(book_id="3", last_read_time="2025-03-03 10:00"),
        make_book(book_id="4", last_read_time="2025-06-06 10:00"),
        make_book(book_id="5", last_read_time=None, last_note_time=None),
    ]

    assert year_select_options(books) == [
        {"name": "2026 · 1 本"},
        {"name": "2025 · 2 本"},
        {"name": "2024 · 1 本"},
        {"name": "其他年份 · 1 本"},
    ]


def test_year_name_map_marks_books_without_year_as_other() -> None:
    """没有年份的书映射到「其他年份 · N 本」，避免 Notion 显示成空分组。"""
    books = [
        make_book(book_id="1", last_read_time="2025-03-03 10:00"),
        make_book(book_id="2", last_read_time=None, last_note_time=None),
    ]

    assert year_name_map(books) == {2025: "2025 · 1 本", None: "其他年份 · 1 本"}


def test_page_properties_uses_other_year_option_for_unknown_year() -> None:
    """无年份的书写入「其他年份 · N 本」而不是空值。"""
    layout = load_layout(None)
    book = make_book(last_read_time=None, last_note_time=None)

    properties = page_properties(book, layout, {None: "其他年份 · 1 本"})

    assert properties[layout["properties"]["year"]] == {
        "select": {"name": "其他年份 · 1 本"}
    }


def test_year_name_map_matches_select_options() -> None:
    """year_name_map 的值必须与选项名一致，否则写入时 Notion 会不匹配。"""
    books = [
        make_book(book_id="1", last_read_time="2025-03-03 10:00"),
        make_book(book_id="2", last_read_time="2025-06-06 10:00"),
    ]

    assert year_name_map(books) == {2025: "2025 · 2 本"}
    option_names = [option["name"] for option in year_select_options(books)]
    assert option_names == ["2025 · 2 本"]


def test_page_properties_use_year_name_map_when_given() -> None:
    """传了 year_names 时，年份 select 值写成带数量的选项名。"""
    layout = load_layout(None)
    book = make_book(last_read_time="2025-03-03 10:00")

    properties = page_properties(book, layout, {2025: "2025 · 2 本"})

    assert properties[layout["properties"]["year"]] == {
        "select": {"name": "2025 · 2 本"}
    }


def test_build_bookshelf_blocks_order_and_hint() -> None:
    """书架页固定 4 个 block：热力图 → 概览 → 「书架」标题 → linked view 提示。"""
    blocks = build_bookshelf_blocks(make_stats(), [make_book()], "upload_9")

    assert [block["type"] for block in blocks] == [
        "image",
        "paragraph",
        "heading_2",
        "paragraph",
    ]
    assert blocks[0] == image_block("upload_9")
    assert _block_text(blocks[2]) == "书架"
    assert _block_text(blocks[3]) == BOOKSHELF_HINT
