"""export_obsidian 的单元测试（不联网）。"""

import json
from pathlib import Path
from typing import Any

import export_obsidian as exp
from tests.factories import make_book, make_highlight, make_thought


def _write_data_dir(data_dir: Path, **payloads: Any) -> None:
    """把 books/highlights/thoughts 写到临时 data 目录（测试辅助）。"""
    data_dir.mkdir(parents=True, exist_ok=True)
    defaults = {"books": [make_book()], "highlights": [make_highlight()], "thoughts": []}
    defaults.update(payloads)
    for name, payload in defaults.items():
        (data_dir / f"{name}.json").write_text(
            json.dumps(payload, ensure_ascii=False), encoding="utf-8"
        )


def test_yaml_scalar_quotes_strings_and_keeps_numbers() -> None:
    """字符串加双引号，数字/布尔/None 保持 YAML 原生写法。"""
    assert exp.yaml_scalar("一句顶一万句") == '"一句顶一万句"'
    assert exp.yaml_scalar(23) == "23"
    assert exp.yaml_scalar(9.51) == "9.51"
    assert exp.yaml_scalar(None) == "null"
    assert exp.yaml_scalar(True) == "true"


def test_safe_name_strips_illegal_chars() -> None:
    """文件名去掉 Obsidian/系统不允许的字符。"""
    assert exp.safe_name("a/b: c?d") == "ab cd"
    assert exp.safe_name("   ") == "未命名"


def test_file_name_for_appends_book_id_on_conflict() -> None:
    """同名书会补上 bookId 防止互相覆盖。"""
    taken: set[str] = set()

    first = exp.file_name_for(make_book(book_id="1001", title="同名书"), taken)
    second = exp.file_name_for(make_book(book_id="2002", title="同名书"), taken)

    assert first == "同名书"
    assert second == "同名书 (2002)"


def test_frontmatter_has_reading_fields() -> None:
    """frontmatter 含状态/进度/年份/封面/标签等字段。"""
    book = make_book(
        title="一句顶一万句",
        author="刘震云",
        finish_reading=1,
        reading_progress=100,
        categories=["文学-小说"],
        read_seconds=15120,
        rating=9.51,
        my_rating=10,
    )

    text = exp.frontmatter(book)

    assert text.startswith("---\n") and text.endswith("\n---")
    assert '书名: "一句顶一万句"' in text
    assert '作者: "刘震云"' in text
    assert "状态: \"已读\"" in text
    assert "阅读进度: 100" in text
    assert "年份: 2023" in text
    assert "综合评分: 9.51" in text
    assert "我的评分: 10" in text
    assert '阅读时长: "4 小时 12 分钟"' in text
    assert 'tags: ["微信读书", "文学-小说"]' in text


def test_item_markdown_boxes_thought_and_quote_in_callout() -> None:
    """有想法时输出 Obsidian callout，想法在前、划线原文在后。"""
    item = {"highlight": make_highlight(mark_text="一条划线"), "thoughts": [make_thought()]}

    text = exp.item_markdown(item)

    assert text.splitlines() == [
        "> [!note] 想法",
        "> 我的想法",
        ">",
        "> ❝ 一条划线",
    ]


def test_item_markdown_plain_quote_when_no_thought() -> None:
    """只有划线时就是一个普通引用块。"""
    item = {"highlight": make_highlight(mark_text="一条划线"), "thoughts": []}

    assert exp.item_markdown(item) == "> 一条划线"


def test_book_markdown_renders_chapter_headings() -> None:
    """每个有内容的章节一个 ## 标题，下面跟想法框/划线。"""
    text = exp.book_markdown(
        make_book(), [make_highlight()], [make_thought()]
    )

    assert "## 第一章 开始" in text
    assert "> [!note] 想法" in text
    assert "> 我的想法" in text
    assert "> ❝ 一条划线" in text


def test_export_writes_files_and_is_idempotent(tmp_path: Path) -> None:
    """第一次写文件，第二次内容没变就跳过；书架索引也生成。"""
    vault = tmp_path / "vault"
    data_dir = tmp_path / "data"
    _write_data_dir(data_dir)

    first = exp.export(vault, "微信读书", data_dir)
    second = exp.export(vault, "微信读书", data_dir)

    assert first["written"] == 3  # 一本书 + 书架.md + CSS 片段
    assert second["written"] == 0
    assert second["skipped"] == 3
    assert (vault / "微信读书" / "书架.md").exists()
    book_files = list((vault / "微信读书" / "书籍").glob("*.md"))
    assert [path.name for path in book_files] == ["测试书.md"]


def test_export_skips_books_without_notes(tmp_path: Path) -> None:
    """默认只导有笔记的书；--all（include_empty）才把没笔记的也导出来。"""
    vault = tmp_path / "vault"
    data_dir = tmp_path / "data"
    _write_data_dir(
        data_dir,
        books=[
            make_book(book_id="1001", title="有笔记"),
            make_book(
                book_id="2002",
                title="没笔记",
                has_notes=False,
                highlight_count=0,
                thought_count=0,
            ),
        ],
        highlights=[],
    )

    exp.export(vault, "微信读书", data_dir)
    names = sorted(path.name for path in (vault / "微信读书" / "书籍").glob("*.md"))
    assert names == ["有笔记.md"]

    exp.export(vault, "微信读书", data_dir, include_empty=True)
    names = sorted(path.name for path in (vault / "微信读书" / "书籍").glob("*.md"))
    assert names == ["有笔记.md", "没笔记.md"]


def test_bookshelf_markdown_is_card_dashboard() -> None:
    """书架页是 DataviewJS 卡片墙：含状态切换按钮和进度条骨架。"""
    text = exp.bookshelf_markdown([make_book()], "微信读书")

    assert "```dataviewjs" in text
    assert 'const tabs = ["全部", "已读", "在读", "想读"]' in text
    assert "wb-card" in text
    assert "wb-bar-fill" in text


def test_bookshelf_markdown_sorts_by_last_read() -> None:
    """卡片墙按「最后阅读」倒序：frontmatter 里是字符串，要手动解析成毫秒。"""
    text = exp.bookshelf_markdown([make_book()], "微信读书")

    assert "function readMillis(page)" in text
    assert 'Date.parse(String(raw).replace(" ", "T"))' in text
    assert "const diff = readMillis(b) - readMillis(a);" in text


def test_export_writes_css_snippet_even_without_obsidian_dir(tmp_path: Path) -> None:
    """vault 还是空仓库（没有 .obsidian）时也写入卡片墙样式，这样仓库能带上样式。"""
    vault = tmp_path / "vault"
    data_dir = tmp_path / "data"
    _write_data_dir(data_dir)

    exp.export(vault, "微信读书", data_dir)

    snippet = vault / ".obsidian" / "snippets" / exp.STYLE_NAME
    assert snippet.exists()
    assert ".wb-card" in snippet.read_text(encoding="utf-8")


def test_export_removes_stale_files_from_manifest(tmp_path: Path) -> None:
    """上次导出过、这次数据里没有的书，文件会被删掉。"""
    vault = tmp_path / "vault"
    data_dir = tmp_path / "data"
    _write_data_dir(
        data_dir,
        books=[make_book(book_id="1001", title="甲书"), make_book(book_id="2002", title="乙书")],
        highlights=[],
    )
    exp.export(vault, "微信读书", data_dir)
    _write_data_dir(data_dir, books=[make_book(book_id="1001", title="甲书")], highlights=[])

    result = exp.export(vault, "微信读书", data_dir)

    assert result["removed"] == 1
    names = sorted(path.name for path in (vault / "微信读书" / "书籍").glob("*.md"))
    assert names == ["甲书.md"]
