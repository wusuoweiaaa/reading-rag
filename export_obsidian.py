"""把 data/ 的分层数据导出成 Obsidian 笔记（每本书一个 .md + 一个书架索引）。

用法:
    uv run python export_obsidian.py --vault /path/to/vault [--folder 微信读书]

设计要点:
- 幂等：内容没变的文件不重写（对比现有内容），并在 `_export_manifest.json` 记下写过哪些文件
- 只写 data/ 里的数据，不动 vault 里的其它笔记
- 封面用远程 URL，不下载图片
"""

import argparse
import json
import re
from pathlib import Path
from typing import Any

from jsonio import read_json, write_json_atomic
from notion_layout import (
    book_status,
    book_year,
    format_duration,
    group_chapters,
)

DATA_DIR = Path("data")
MANIFEST_NAME = "_export_manifest.json"
BOOKS_SUBDIR = "书籍"
BOOKSHELF_NAME = "书架"
STYLE_NAME = "wechat-books.css"
ILLEGAL_CHARS = re.compile(r'[\\/:*?"<>|#^\[\]\n\r\t]')


def has_notes(book: dict[str, Any]) -> bool:
    """这本书是否有笔记（划线或想法）；没有的就不同步。

    Args:
        book: data/books.json 里的一条记录。

    Returns:
        True 表示有笔记。
    """
    if book.get("hasNotes"):
        return True
    return (book.get("highlightCount") or 0) > 0 or (book.get("thoughtCount") or 0) > 0


def yaml_scalar(value: Any) -> str:
    """把值写成 YAML 标量：字符串统一用双引号（json.dumps 的输出是合法 YAML）。

    Args:
        value: 字符串/数字/布尔/None。

    Returns:
        YAML 标量文本。
    """
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return str(value)
    return json.dumps(str(value), ensure_ascii=False)


def yaml_list(values: list[str]) -> str:
    """把字符串列表写成 YAML 行内列表。

    Args:
        values: 字符串列表。

    Returns:
        形如 ``["a", "b"]`` 的文本。
    """
    quoted = [yaml_scalar(value) for value in values]
    return "[" + ", ".join(quoted) + "]"


def safe_name(title: str, max_length: int = 80) -> str:
    """把书名转成安全的文件名（去掉 Obsidian/系统不允许的字符）。

    Args:
        title: 书名。
        max_length: 最大字符数。

    Returns:
        可用作文件名的字符串。
    """
    cleaned = ILLEGAL_CHARS.sub("", title).strip()
    cleaned = re.sub(r"\s+", " ", cleaned)
    if not cleaned:
        cleaned = "未命名"
    return cleaned[:max_length].strip()


def file_name_for(book: dict[str, Any], taken: set[str]) -> str:
    """给一本书算出不重名的文件名（重名时补 bookId 后缀）。

    Args:
        book: data/books.json 里的一条记录。
        taken: 已经被占用的文件名集合（不区分大小写），会被原地更新。

    Returns:
        文件名（不含 .md）。
    """
    base = safe_name(str(book.get("title") or "未命名"))
    candidate = base
    if candidate.lower() in taken:
        candidate = f"{base} ({book.get('bookId')})"
    taken.add(candidate.lower())
    return candidate


def read_time_value(book: dict[str, Any]) -> str | None:
    """阅读时长文本；没拓到阅读时长时返回 None（写 null，不写「0 分钟」）。

    Args:
        book: data/books.json 里的一条记录。

    Returns:
        时长文本或 None。
    """
    seconds = book.get("readSeconds")
    if seconds is None:
        return None
    return format_duration(seconds)


def frontmatter(book: dict[str, Any]) -> str:
    """生成每本书笔记开头的 YAML frontmatter。

    Args:
        book: data/books.json 里的一条记录。

    Returns:
        ``---`` 包围的 frontmatter 文本。
    """
    tags = ["微信读书"] + [
        re.sub(r"\s+", "-", str(category)) for category in book.get("categories") or []
    ]
    lines = [
        "---",
        f"书名: {yaml_scalar(book.get('title'))}",
        f"作者: {yaml_scalar(book.get('author'))}",
        f"状态: {yaml_scalar(book_status(book))}",
        f"阅读进度: {yaml_scalar(book.get('readingProgress'))}",
        f"年份: {yaml_scalar(book_year(book))}",
        f"综合评分: {yaml_scalar(book.get('rating'))}",
        f"我的评分: {yaml_scalar(book.get('myRating'))}",
        f"阅读时长: {yaml_scalar(read_time_value(book))}",
        f"阅读天数: {yaml_scalar(book.get('readDays'))}",
        f"开始阅读: {yaml_scalar(book.get('readStartTime'))}",
        f"最后阅读: {yaml_scalar(book.get('lastReadTime'))}",
        f"划线数: {yaml_scalar(book.get('highlightCount', 0))}",
        f"想法数: {yaml_scalar(book.get('thoughtCount', 0))}",
        f"封面: {yaml_scalar(book.get('cover'))}",
        f"bookId: {yaml_scalar(book.get('bookId'))}",
        f"tags: {yaml_list(tags)}",
        "---",
    ]
    return "\n".join(lines)


def item_markdown(item: dict[str, Any]) -> str:
    """把一个条目（划线 + 想法）渲染成 Markdown。

    有想法时用 Obsidian callout 把想法和划线框在一起；纯划线用普通引用块。

    Args:
        item: group_chapters 返回的 item。

    Returns:
        Markdown 片段（不含结尾空行）。
    """
    highlight = item["highlight"]
    thoughts = item["thoughts"]
    quote_text = ""
    if highlight is not None:
        quote_text = str(highlight.get("markText") or "")
    else:
        for thought in thoughts:
            if thought.get("abstract"):
                quote_text = str(thought["abstract"])
                break

    contents = [str(t.get("content") or "") for t in thoughts if t.get("content")]
    if not contents:
        return f"> {quote_text}" if quote_text else ""

    lines = ["> [!note] 想法"]
    for content in contents:
        lines.append(f"> {content}")
    if quote_text:
        lines.append(">")
        lines.append(f"> ❝ {quote_text}")
    return "\n".join(lines)


def book_markdown(
    book: dict[str, Any],
    highlights: list[dict[str, Any]],
    thoughts: list[dict[str, Any]],
) -> str:
    """生成一本书的完整 Markdown（frontmatter + 章节 + 想法/划线）。

    Args:
        book: data/books.json 里的一条记录。
        highlights: 这本书的划线列表。
        thoughts: 这本书的想法列表。

    Returns:
        文件内容。
    """
    parts = [frontmatter(book), ""]
    for chapter in group_chapters(highlights, thoughts):
        item_blocks = [item_markdown(item) for item in chapter["items"]]
        item_blocks = [block for block in item_blocks if block]
        if not item_blocks:
            continue
        title = chapter.get("title") or "未分章"
        parts.append(f"## {title}")
        parts.append("")
        for block in item_blocks:
            parts.append(block)
            parts.append("")
    return "\n".join(parts).rstrip() + "\n"


def bookshelf_markdown(books: list[dict[str, Any]], folder: str) -> str:
    """生成书架页：DataviewJS 卡片墙（封面/标题/状态/进度条/时长 + 状态切换）。

    需要 Obsidian 装了 Dataview 插件并开启「Enable JavaScript Queries」；
    卡片样式由导出的 CSS 片段（设置 → 外观 → CSS 代码片段）提供。

    Args:
        books: 要展示的书（已过滤）。
        folder: vault 里的子目录名。

    Returns:
        书架页 Markdown 内容。
    """
    source = f"{folder}/{BOOKS_SUBDIR}"
    return f'''# 书架

共 {len(books)} 本有笔记的书（自动导出，勿手改）。

```dataviewjs
const source = '"{source}"';
const tabs = ["全部", "已读", "在读", "想读"];
// frontmatter 里「最后阅读」是 "2024-05-18 01:29" 这样的字符串，Dataview 不一定
// 当日期解析，所以这里手动转成毫秒再比较；没有记录（null）的排在最后。
function readMillis(page) {{
  const raw = page["最后阅读"];
  if (!raw) return 0;
  if (typeof raw.toMillis === "function") return raw.toMillis();
  const millis = Date.parse(String(raw).replace(" ", "T"));
  return Number.isNaN(millis) ? 0 : millis;
}}

const all = dv.pages(source).array().sort((a, b) => {{
  const diff = readMillis(b) - readMillis(a);
  if (diff !== 0) return diff;
  return String(a["书名"] ?? "").localeCompare(String(b["书名"] ?? ""));
}});
let current = tabs[0];

const root = dv.el("div", "", {{ cls: "wb-wrap" }});
const tabBar = root.createDiv({{ cls: "wb-tabs" }});
const grid = root.createDiv({{ cls: "wb-grid" }});

function draw() {{
  grid.empty();
  const list = current === "全部" ? all : all.filter((p) => p.状态 === current);
  if (!list.length) {{
    grid.createDiv({{ cls: "wb-empty", text: "这里还没有书" }});
    return;
  }}
  for (const p of list) {{
    const card = grid.createDiv({{ cls: "wb-card" }});
    const cover = p.封面 ? String(p.封面) : "";
    if (cover) card.createEl("img", {{ attr: {{ src: cover }}, cls: "wb-cover" }});
    card.createEl("a", {{
      text: String(p.书名 ?? p.file.name),
      cls: "wb-title internal-link",
      href: p.file.path,
    }});
    card.createDiv({{ cls: "wb-pill wb-pill-" + String(p.状态 ?? ""), text: String(p.状态 ?? "") }});
    const pct = Number(p.阅读进度 ?? 0);
    const row = card.createDiv({{ cls: "wb-progress" }});
    row.createSpan({{ cls: "wb-pct", text: `${{pct}}%` }});
    const bar = row.createDiv({{ cls: "wb-bar" }});
    const fill = bar.createDiv({{ cls: "wb-bar-fill" }});
    fill.style.width = `${{pct}}%`;
    const meta = [p.阅读时长, p.综合评分 ? `★ ${{p.综合评分}}` : null]
      .filter(Boolean)
      .join(" ｜ ");
    if (meta) card.createDiv({{ cls: "wb-meta", text: meta }});
  }}
}}

for (const name of tabs) {{
  const btn = tabBar.createEl("button", {{ text: name, cls: "wb-tab" }});
  if (name === current) btn.addClass("is-active");
  btn.onclick = () => {{
    current = name;
    for (const other of tabBar.querySelectorAll(".wb-tab")) other.removeClass("is-active");
    btn.addClass("is-active");
    draw();
  }};
}}

draw();
```
'''


def style_snippet() -> str:
    """书架卡片墙的 CSS 片段内容（写进 vault 的 .obsidian/snippets/）。

    Returns:
        CSS 文本。
    """
    return """.wb-wrap { --wb-border: #e5e5e5; --wb-radius: 8px; }
.wb-tabs { display: flex; gap: 6px; margin: 8px 0 14px; }
.wb-tab {
  border: 1px solid var(--wb-border); background: transparent; color: inherit;
  border-radius: 999px; padding: 3px 12px; cursor: pointer; font-size: 13px;
}
.wb-tab.is-active { background: var(--background-modifier-hover); font-weight: 600; }
.wb-grid {
  display: grid; gap: 14px;
  grid-template-columns: repeat(auto-fill, minmax(150px, 1fr));
}
.wb-card {
  border: 1px solid var(--wb-border); border-radius: var(--wb-radius);
  padding: 10px; display: flex; flex-direction: column; gap: 6px;
  transition: box-shadow 0.15s ease;
}
.wb-card:hover { box-shadow: 0 2px 10px rgba(0, 0, 0, 0.12); }
.wb-cover {
  width: 100%; height: 180px; object-fit: cover;
  border-radius: 4px; background: var(--background-secondary);
}
.wb-title { font-weight: 600; font-size: 14px; line-height: 1.3; }
.wb-pill {
  align-self: flex-start; font-size: 11px; border-radius: 999px; padding: 1px 8px;
  background: var(--background-secondary);
}
.wb-pill-已读 { background: #d9efd9; color: #1c6734; }
.wb-pill-在读 { background: #d6e7f5; color: #1a5b8a; }
.wb-pill-想读 { background: #e7e7e7; color: #5a5a5a; }
.wb-progress { display: flex; align-items: center; gap: 6px; }
.wb-pct { font-size: 12px; color: var(--text-muted); min-width: 34px; }
.wb-bar { flex: 1; height: 6px; border-radius: 999px; background: var(--background-secondary); overflow: hidden; }
.wb-bar-fill { height: 100%; background: #2b7a4b; border-radius: 999px; }
.wb-meta { font-size: 12px; color: var(--text-muted); }
.wb-empty { color: var(--text-muted); font-size: 13px; }
"""



def write_if_changed(path: Path, content: str) -> bool:
    """内容变了才写文件（幂等导出）。

    Args:
        path: 目标文件。
        content: 期望内容。

    Returns:
        True 表示真的写了，False 表示内容一致跳过。
    """
    if path.exists() and path.read_text(encoding="utf-8") == content:
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    return True


def export(
    vault_dir: Path,
    folder: str,
    data_dir: Path,
    include_empty: bool = False,
) -> dict[str, int]:
    """把 data/ 导出到 Obsidian vault（默认只导有笔记的书）。

    Args:
        vault_dir: Obsidian vault 根目录。
        folder: vault 里的子目录名。
        data_dir: 分层数据目录（含 books/highlights/thoughts.json）。
        include_empty: True 时连没笔记的书一起导（默认跳过）。

    Returns:
        统计：{"written": n, "skipped": n, "removed": n}。
    """
    books = read_json(data_dir / "books.json") or []
    highlights = read_json(data_dir / "highlights.json") or []
    thoughts = read_json(data_dir / "thoughts.json") or []

    if not include_empty:
        books = [book for book in books if has_notes(book)]

    highlights_by_book: dict[str, list[dict[str, Any]]] = {}
    for highlight in highlights:
        highlights_by_book.setdefault(str(highlight.get("bookId") or ""), []).append(highlight)
    thoughts_by_book: dict[str, list[dict[str, Any]]] = {}
    for thought in thoughts:
        thoughts_by_book.setdefault(str(thought.get("bookId") or ""), []).append(thought)

    root = vault_dir / folder
    manifest_path = root / MANIFEST_NAME
    previous = read_json(manifest_path) or {}
    previous_files: dict[str, str] = dict(previous.get("files") or {})

    taken: set[str] = set()
    written = 0
    skipped = 0
    current_files: dict[str, str] = {}
    for book in books:
        book_id = str(book.get("bookId") or "")
        name = file_name_for(book, taken)
        relative = f"{BOOKS_SUBDIR}/{name}.md"
        current_files[relative] = book_id
        content = book_markdown(
            book,
            highlights_by_book.get(book_id, []),
            thoughts_by_book.get(book_id, []),
        )
        if write_if_changed(root / relative, content):
            written += 1
        else:
            skipped += 1

    bookshelf = bookshelf_markdown(books, folder)
    if write_if_changed(root / f"{BOOKSHELF_NAME}.md", bookshelf):
        written += 1
    else:
        skipped += 1

    # 卡片墙样式：写进 vault 的 CSS 片段目录（目录不存在就建；需在设置里启用一次）
    snippets_dir = vault_dir / ".obsidian" / "snippets"
    if write_if_changed(snippets_dir / STYLE_NAME, style_snippet()):
        written += 1
    else:
        skipped += 1

    # 清掉上次导出过、这次不存在的文件（书被删了/改名了）
    removed = 0
    for relative in set(previous_files) - set(current_files):
        stale = root / relative
        if stale.exists():
            stale.unlink()
            removed += 1

    write_json_atomic(
        manifest_path, {"folder": folder, "files": current_files}, indent=2
    )
    print(f"📒 Obsidian 导出: 写入 {written} 个, 跳过 {skipped} 个, 删除 {removed} 个")
    print(f"   目录: {root}")
    return {"written": written, "skipped": skipped, "removed": removed}


def main() -> None:
    """命令行入口。"""
    parser = argparse.ArgumentParser(description="把 data/ 导出成 Obsidian 笔记")
    parser.add_argument("--vault", required=True, help="Obsidian vault 根目录")
    parser.add_argument("--folder", default="微信读书", help="vault 内的子目录名")
    parser.add_argument("--data-dir", default=str(DATA_DIR), help="分层数据目录")
    parser.add_argument("--all", action="store_true", help="连没笔记的书一起导出")
    args = parser.parse_args()
    export(Path(args.vault), args.folder, Path(args.data_dir), include_empty=args.all)


if __name__ == "__main__":
    main()
