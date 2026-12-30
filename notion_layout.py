"""Notion 页面布局与渲染（纯函数，方便测试）。

- 书籍 Database 的属性 schema 与页面 properties
- 书页面正文：按章 Toggle 的划线/想法
- 阅读统计页：概览 + 年度时长 + GitHub 风格日历热力图 PNG（Pillow 绘制）

改页面结构只需改 notion_layout.json（或 DEFAULT_LAYOUT），不用动发布逻辑。
"""

import hashlib
import io
import json
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFont

RICH_TEXT_LIMIT = 2000
INTRO_LIMIT = 1900  # 简介写进 rich_text 属性，留点余量给省略号
CST = timezone(timedelta(hours=8))
NO_CHAPTER = "no-chapter"

# 书架卡片用的状态标签（select 选项）
STATUS_DONE = "已读"
STATUS_READING = "在读"
STATUS_WANT = "想读"
STATUS_OPTIONS = (STATUS_DONE, STATUS_READING, STATUS_WANT)

# 没有最近阅读/笔记时间的书归到这个选项（Notion 默认会把空值显示成「无年份」）
YEAR_OTHER = "其他年份"

# 年份选项的序号前缀：Notion 分组按选项名字母序排，加序号后字母序 = 年份倒序
YEAR_RANK_SYMBOLS = "①②③④⑤⑥⑦⑧⑨⑩⑪⑫⑬⑭⑮⑯⑰⑱⑲⑳"

# 热力图配色：GitHub 绿，等级 0-4（无阅读 / <15 分钟 / <30 分钟 / <60 分钟 / >=60 分钟）
HEATMAP_COLORS: list[tuple[int, int, int]] = [
    (235, 237, 240),
    (155, 233, 168),
    (64, 196, 99),
    (48, 161, 78),
    (33, 110, 57),
]
HEATMAP_CELL = 12
HEATMAP_GAP = 3
HEATMAP_RADIUS = 2
HEATMAP_PADDING = 16
MONTH_LABELS = (
    "Jan", "Feb", "Mar", "Apr", "May", "Jun",
    "Jul", "Aug", "Sep", "Oct", "Nov", "Dec",
)

DEFAULT_LAYOUT: dict[str, Any] = {
    "databaseTitle": "微信读书笔记",
    "statsPageTitle": "阅读统计",
    "bookshelfPageTitle": "书架",
    "properties": {
        "title": "书名",
        "author": "作者",
        "categories": "分类",
        "cover": "封面",
        "status": "状态",
        "year": "年份",
        "readTime": "阅读时长",
        "intro": "简介",
        "rating": "综合评分",
        "myRating": "我的评分",
        "progress": "阅读进度",
        "highlightCount": "划线数",
        "thoughtCount": "想法数",
        "lastNoteTime": "最近笔记时间",
        "finishReading": "读完",
        "lastReadTime": "最近阅读时间",
        "readStartTime": "开始阅读时间",
    },
    "showCover": True,
    "showTimestamps": False,
    "chapterChunkSize": 90,
}

# 书架页提示：linked view 只能手动插（Notion API 不能建视图）
BOOKSHELF_HINT = (
    "在下面插入 linked view：输入 /linked view of database → 选「微信读书笔记」→ "
    "Gallery、卡片预览选「页面封面」、分组选「年份」（降序）。插完可删掉这行。"
)


def load_layout(path: Path | None = None) -> dict[str, Any]:
    """读取布局配置；文件不存在时用默认值，缺的字段用默认值补齐。

    Args:
        path: notion_layout.json 路径；None 表示只用默认值。

    Returns:
        布局配置 dict。
    """
    layout = dict(DEFAULT_LAYOUT)
    layout["properties"] = dict(DEFAULT_LAYOUT["properties"])
    if path is None or not path.exists():
        return layout
    loaded = json.loads(path.read_text(encoding="utf-8"))
    for key, value in loaded.items():
        if key == "properties" and isinstance(value, dict):
            layout["properties"].update(value)
        else:
            layout[key] = value
    return layout


def content_hash(data: Any) -> str:
    """对可 JSON 序列化的内容算 sha256（判断 properties/blocks 是否变化）。

    Args:
        data: 任意可 json 序列化的数据。

    Returns:
        十六进制 sha256 字符串。
    """
    payload = json.dumps(data, ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def bytes_hash(data: bytes) -> str:
    """对字节内容算 sha256（判断热力图 PNG 是否变化）。

    Args:
        data: 原始字节。

    Returns:
        十六进制 sha256 字符串。
    """
    return hashlib.sha256(data).hexdigest()


def rich_text(text: str) -> list[dict[str, Any]]:
    """把文本切成 Notion rich_text 数组（每段不超过 2000 字符）。

    Args:
        text: 原始文本。

    Returns:
        Notion rich_text 数组。
    """
    chunks = [text[i : i + RICH_TEXT_LIMIT] for i in range(0, len(text), RICH_TEXT_LIMIT)]
    if not chunks:
        chunks = [""]
    return [{"type": "text", "text": {"content": chunk}} for chunk in chunks]


def _text_block(block_type: str, text: str) -> dict[str, Any]:
    """构造一个纯文本 block（paragraph / quote / heading_2 / bulleted_list_item 等）。

    Args:
        block_type: block 类型名。
        text: 文本内容。

    Returns:
        Notion block 对象。
    """
    return {
        "object": "block",
        "type": block_type,
        block_type: {"rich_text": rich_text(text)},
    }


def _heading_block(
    text: str, children: list[dict[str, Any]] | None = None
) -> dict[str, Any]:
    """构造一级标题级 block（heading_2，字号大且加粗）。

    传了 children 就是「可折叠标题」（Notion 的 toggleable heading），
    不传就是普通标题（内容直接展开在下面）。

    Args:
        text: 标题文本。
        children: 可选的子 block 列表。

    Returns:
        Notion heading_2 block 对象。
    """
    payload: dict[str, Any] = {"rich_text": rich_text(text)}
    if children is not None:
        payload["is_toggleable"] = True
        payload["children"] = children
    return {"object": "block", "type": "heading_2", "heading_2": payload}


def _callout_block(
    text: str, children: list[dict[str, Any]], emoji: str = "💭"
) -> dict[str, Any]:
    """构造 callout block（带底色和图标的框，用于把想法和它对应划线框在一起）。

    Args:
        text: 框内第一行文本（想法正文）。
        children: 框内的子 block（通常是划线 quote）。
        emoji: 图标 emoji。

    Returns:
        Notion callout block 对象。
    """
    return {
        "object": "block",
        "type": "callout",
        "callout": {
            "rich_text": rich_text(text),
            "icon": {"type": "emoji", "emoji": emoji},
            "children": children,
        },
    }


def table_of_contents_block() -> dict[str, Any]:
    """构造目录 block（Notion 会自动按页面标题生成可点击的跳转目录）。

    Returns:
        Notion table_of_contents block 对象。
    """
    return {
        "object": "block",
        "type": "table_of_contents",
        "table_of_contents": {"color": "default"},
    }


def image_block(file_upload_id: str) -> dict[str, Any]:
    """构造引用已上传文件的 image block。

    Args:
        file_upload_id: Notion file upload id。

    Returns:
        Notion image block 对象。
    """
    return {
        "object": "block",
        "type": "image",
        "image": {"type": "file_upload", "file_upload": {"id": file_upload_id}},
    }


def iso_time(text: str | None) -> str | None:
    """把北京时间 ``YYYY-MM-DD HH:MM`` 转成 Notion date 需要的 ISO 8601。

    Args:
        text: 数据里的时间字符串。

    Returns:
        ISO 8601 字符串（+08:00）；为空或格式不对时返回 None。
    """
    if not text:
        return None
    try:
        parsed = datetime.strptime(text, "%Y-%m-%d %H:%M").replace(tzinfo=CST)
    except ValueError:
        return None
    return parsed.isoformat()


def format_duration(seconds: float | None) -> str:
    """把秒数转成中文可读时长。

    Args:
        seconds: 秒数。

    Returns:
        ``x 小时 y 分钟`` 形式的字符串。
    """
    total = int(seconds or 0)
    if total <= 0:
        return "0 分钟"
    hours, remainder = divmod(total, 3600)
    minutes = remainder // 60
    if hours and minutes:
        return f"{hours} 小时 {minutes} 分钟"
    if hours:
        return f"{hours} 小时"
    if minutes:
        return f"{minutes} 分钟"
    return "不足 1 分钟"


def book_status(book: dict[str, Any]) -> str:
    """按读完状态和阅读进度推断书架卡片用的状态标签。

    已读完 → 已读；进度 > 0 → 在读；进度 0 → 想读。
    进度未知时按旁证兜底：有阅读时长或记过笔记 → 在读，其余（包括什么都没有）→ 想读。

    Args:
        book: data/books.json 里的一条记录。

    Returns:
        状态字符串。
    """
    if book.get("finishReading") == 1:
        return STATUS_DONE
    progress = book.get("readingProgress")
    if progress is not None:
        if progress > 0:
            return STATUS_READING
        return STATUS_WANT
    # 进度未知的兜底：读过（有时长）或记过笔记就是「在读」，不然就归想读
    if (book.get("readSeconds") or 0) > 0 or book.get("hasNotes"):
        return STATUS_READING
    return STATUS_WANT


def book_year(book: dict[str, Any]) -> int | None:
    """取分组用的年份：优先最近阅读时间，其次最近笔记时间。

    Args:
        book: data/books.json 里的一条记录。

    Returns:
        四位数年份（写进 Notion 时会转成 select 选项名）；两个时间都没有时返回 None。
    """
    for key in ("lastReadTime", "lastNoteTime"):
        text = book.get(key)
        if not text:
            continue
        try:
            return int(text[:4])
        except ValueError:
            continue
    return None


def read_time_text(book: dict[str, Any]) -> str:
    """把单本阅读秒数格式化成卡片文本（没读过或无数据时留空）。

    Args:
        book: data/books.json 里的一条记录。

    Returns:
        例如「2 小时 28 分钟」；无时长时返回空字符串。
    """
    seconds = book.get("readSeconds")
    if not seconds:
        return ""
    return format_duration(seconds)


def intro_text(book: dict[str, Any]) -> str:
    """书籍简介（Notion rich_text 属性上限 2000 字，超长截断加省略号）。

    Args:
        book: data/books.json 里的一条记录。

    Returns:
        简介文本；没有简介时返回空字符串。
    """
    intro = (book.get("intro") or "").strip()
    if len(intro) <= INTRO_LIMIT:
        return intro
    return intro[: INTRO_LIMIT - 1] + "…"


def progress_fraction(book: dict[str, Any]) -> float | None:
    """阅读进度转成 0~1 的小数（Notion 的百分比格式会自动×100 显示）。

    Args:
        book: data/books.json 里的一条记录。

    Returns:
        0~1 的小数；进度未知时返回 None。
    """
    progress = book.get("readingProgress")
    if progress is None:
        return None
    return round(max(0, min(100, int(progress))) / 100, 4)


def year_counts(books: list[dict[str, Any]]) -> dict[int, int]:
    """统计每个年份的书本数。

    Args:
        books: data/books.json 的内容。

    Returns:
        {年份: 本数}。
    """
    counts: dict[int, int] = {}
    for book in books:
        year = book_year(book)
        if not year:
            continue
        counts[year] = counts.get(year, 0) + 1
    return counts


def year_rank_symbol(rank: int) -> str:
    """序号转成 ①②③… 前缀；超过 20 个（不太可能）就用数字。

    Args:
        rank: 从 0 开始的序号（0 = 最新年份）。

    Returns:
        前缀字符串。
    """
    if rank < len(YEAR_RANK_SYMBOLS):
        return YEAR_RANK_SYMBOLS[rank]
    return f"{rank + 1}."


def year_option_name(year: int, count: int, rank: int = 0) -> str:
    """年份选项名（Notion 分组标题直接显示它）：``① 2026 · 87 本``。

    带序号是为了让按名字排序 = 年份倒序（Notion 分组顺序不认选项顺序）。

    Args:
        year: 四位数年份。
        count: 该年份的书本数。
        rank: 倒序序号，0 表示最新年份。

    Returns:
        写成 select 选项名的字符串。
    """
    return f"{year_rank_symbol(rank)} {year} · {count} 本"


def year_name_map(books: list[dict[str, Any]]) -> dict[int | None, str]:
    """{年份: 选项名}，供 page_properties 写 select 值用（与选项名必须一致）。

    没有年份的书用 None 作 key，对应「其他年份 · N 本」选项。

    Args:
        books: data/books.json 的内容。

    Returns:
        年份 → 选项名。
    """
    counts = year_counts(books)
    other_count = sum(1 for book in books if not book_year(book))
    years = sorted(counts, reverse=True)
    mapping: dict[int | None, str] = {
        year: year_option_name(year, counts[year], rank)
        for rank, year in enumerate(years)
    }
    if other_count:
        mapping[None] = year_other_option_name(other_count, len(years))
    return mapping


def year_other_option_name(count: int, rank: int = 0) -> str:
    """没有年份的书对应的选项名：``⑨ 其他年份 · 35 本``。

    Args:
        count: 没有年份的书本数。
        rank: 倒序序号（排在所有年份之后）。

    Returns:
        选项名。
    """
    return f"{year_rank_symbol(rank)} {YEAR_OTHER} · {count} 本"


def year_select_options(books: list[dict[str, Any]]) -> list[dict[str, str]]:
    """年份 select 的选项列表：年份倒序 + 名称带数量，最后是「其他年份」。

    Args:
        books: data/books.json 的内容。

    Returns:
        选项列表，如 ``[{"name": "2026 · 87 本"}, ..., {"name": "其他年份 · 35 本"}]``。
    """
    counts = year_counts(books)
    years = sorted(counts, reverse=True)
    options = [
        {"name": year_option_name(year, counts[year], rank)}
        for rank, year in enumerate(years)
    ]
    other_count = sum(1 for book in books if not book_year(book))
    if other_count:
        options.append({"name": year_other_option_name(other_count, len(years))})
    return options


def database_properties(layout: dict[str, Any]) -> dict[str, Any]:
    """生成 Notion Database 的属性 schema（notion_setup 建库用）。

    Args:
        layout: 布局配置。

    Returns:
        Notion database properties schema。
    """
    names = layout["properties"]
    return {
        names["title"]: {"title": {}},
        names["author"]: {"rich_text": {}},
        names["categories"]: {"multi_select": {"options": []}},
        # files 属性：Table 视图里当缩略图列用（页面封面只管 Gallery 卡片）
        names["cover"]: {"files": {}},
        names["status"]: {
            "select": {"options": [{"name": name} for name in STATUS_OPTIONS]}
        },
        # 年份用 select 而不是 number：Notion 只允许 select/文本/日期等类型做分组
        names["year"]: {"select": {"options": []}},
        names["readTime"]: {"rich_text": {}},
        names["intro"]: {"rich_text": {}},
        names["rating"]: {"number": {"format": "number"}},
        names["myRating"]: {"number": {"format": "number"}},
        names["readStartTime"]: {"date": {}},
        # 百分比格式：写入 0~1，Notion 显示 65%；配合「显示为：条形」就是原生进度条
        names["progress"]: {"number": {"format": "percent"}},
        names["highlightCount"]: {"number": {"format": "number"}},
        names["thoughtCount"]: {"number": {"format": "number"}},
        names["lastNoteTime"]: {"date": {}},
        names["finishReading"]: {"checkbox": {}},
        names["lastReadTime"]: {"date": {}},
    }


def page_properties(
    book: dict[str, Any],
    layout: dict[str, Any],
    year_names: dict[int | None, str] | None = None,
) -> dict[str, Any]:
    """把一本 book 转成 Notion page properties。

    「读完」用书架口径的 finishReading（1=读完），不要用 notebook 的 markedStatus
    （实测取值 1-4 且与阅读进度不自洽）；没有笔记的书 readingProgress 可能是 None（未知）。

    Args:
        book: data/books.json 里的一条记录。
        layout: 布局配置。
        year_names: {年份: 选项名}（无年份的 key 为 None）；传了就用它写 年份 的 select 值。

    Returns:
        Notion page properties。
    """
    names = layout["properties"]
    category_names = list(dict.fromkeys(book.get("categories") or []))
    status = book_status(book)
    year = book_year(book)
    if year_names is not None:
        year_text = year_names.get(year)
    else:
        year_text = str(year) if year else None
    cover_url = book.get("cover") or ""
    cover_files: list[dict[str, Any]] = []
    if cover_url:
        cover_files = [
            {"type": "external", "name": "封面", "external": {"url": cover_url}}
        ]
    properties: dict[str, Any] = {
        names["title"]: {"title": rich_text(book.get("title") or "未知书名")},
        names["author"]: {"rich_text": rich_text(book.get("author") or "")},
        names["categories"]: {
            "multi_select": [{"name": name} for name in category_names]
        },
        names["cover"]: {"files": cover_files},
        names["status"]: {"select": {"name": status}},
        names["year"]: {"select": {"name": year_text} if year_text else None},
        names["readTime"]: {"rich_text": rich_text(read_time_text(book))},
        names["intro"]: {"rich_text": rich_text(intro_text(book))},
        names["rating"]: {"number": book.get("rating")},
        names["myRating"]: {"number": book.get("myRating")},
        names["readStartTime"]: {"date": None},
        names["progress"]: {"number": progress_fraction(book)},
        names["highlightCount"]: {"number": book.get("highlightCount", 0)},
        names["thoughtCount"]: {"number": book.get("thoughtCount", 0)},
        names["lastNoteTime"]: {"date": None},
        names["finishReading"]: {"checkbox": book.get("finishReading") == 1},
        names["lastReadTime"]: {"date": None},
    }
    note_time = iso_time(book.get("lastNoteTime"))
    if note_time:
        properties[names["lastNoteTime"]] = {"date": {"start": note_time}}
    read_time = iso_time(book.get("lastReadTime"))
    if read_time:
        properties[names["lastReadTime"]] = {"date": {"start": read_time}}
    start_time = iso_time(book.get("readStartTime"))
    if start_time:
        properties[names["readStartTime"]] = {"date": {"start": start_time}}
    return properties


def page_cover(book: dict[str, Any], layout: dict[str, Any]) -> dict[str, Any] | None:
    """生成书页面的封面（Notion external cover）。

    Args:
        book: data/books.json 里的一条记录。
        layout: 布局配置。

    Returns:
        cover 对象；不显示封面或没有封面 URL 时返回 None。
    """
    if not layout.get("showCover", True):
        return None
    cover_url = book.get("cover")
    if not cover_url:
        return None
    return {"type": "external", "external": {"url": cover_url}}


def _chapter_key(chapter_uid: Any) -> Any:
    """章节分组 key：没有章节（None/0/空串）归到同一组。

    Args:
        chapter_uid: 原始 chapterUid。

    Returns:
        分组 key（原值或 NO_CHAPTER）。
    """
    return chapter_uid if chapter_uid not in (None, 0, "") else NO_CHAPTER


def _chapter_entry(
    chapters: dict[Any, dict[str, Any]],
    chapter_uid: Any,
    chapter_idx: Any,
    title: str | None,
) -> dict[str, Any]:
    """取出或创建章节分组。

    Args:
        chapters: 章节分组 dict（原地修改）。
        chapter_uid: 分组 key。
        chapter_idx: 章节序号。
        title: 章节标题。

    Returns:
        章节分组 dict。
    """
    entry = chapters.get(chapter_uid)
    if entry is None:
        entry = {
            "chapterUid": chapter_uid,
            "chapterIdx": chapter_idx if isinstance(chapter_idx, int) else None,
            "title": title,
            "items": [],
        }
        chapters[chapter_uid] = entry
        return entry
    if entry["chapterIdx"] is None and isinstance(chapter_idx, int):
        entry["chapterIdx"] = chapter_idx
    if not entry["title"] and title:
        entry["title"] = title
    return entry


def _chapter_sort_key(chapter: dict[str, Any]) -> tuple[int, str]:
    """章节排序 key：有 chapterIdx 的按序号排，没有的排最后。

    Args:
        chapter: 章节分组 dict。

    Returns:
        排序用的 tuple。
    """
    idx = chapter.get("chapterIdx")
    chapter_idx = idx if isinstance(idx, int) else 10**9
    return (chapter_idx, str(chapter.get("chapterUid")))


def group_chapters(
    highlights: list[dict[str, Any]], thoughts: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """按章节归组划线和想法。

    想法优先挂在同 ``(chapterUid, range)`` 的划线下面；挂不上的（例如整本书评）
    作为独立条目。返回按 chapterIdx 排序的章节列表。

    Args:
        highlights: 这本书的划线列表。
        thoughts: 这本书的想法列表。

    Returns:
        [{"chapterUid", "chapterIdx", "title", "items": [{"highlight", "thoughts"}]}]
    """
    thoughts_by_key: dict[tuple[Any, str], list[dict[str, Any]]] = {}
    for thought in thoughts:
        key = (_chapter_key(thought.get("chapterUid")), thought.get("range") or "")
        thoughts_by_key.setdefault(key, []).append(thought)

    chapters: dict[Any, dict[str, Any]] = {}
    for highlight in highlights:
        uid = _chapter_key(highlight.get("chapterUid"))
        chapter = _chapter_entry(
            chapters, uid, highlight.get("chapterIdx"), highlight.get("chapterTitle")
        )
        key = (uid, highlight.get("range") or "")
        matched = thoughts_by_key.pop(key, [])
        chapter["items"].append({"highlight": highlight, "thoughts": matched})

    for (uid, _range), leftovers in thoughts_by_key.items():
        for thought in leftovers:
            chapter = _chapter_entry(
                chapters, uid, thought.get("chapterIdx"), thought.get("chapterTitle")
            )
            chapter["items"].append({"highlight": None, "thoughts": [thought]})

    return sorted(chapters.values(), key=_chapter_sort_key)


def _highlight_text(highlight: dict[str, Any], layout: dict[str, Any]) -> str:
    """划线的展示文本（可选带时间）。

    Args:
        highlight: 划线记录。
        layout: 布局配置。

    Returns:
        展示文本。
    """
    text = highlight.get("markText") or ""
    if layout.get("showTimestamps") and highlight.get("createdAt"):
        text = f"{text}\n—— {highlight['createdAt']}"
    return text


def _thought_text(
    thought: dict[str, Any], layout: dict[str, Any], with_emoji: bool = True
) -> str:
    """想法的展示文本（可选带时间、可选带 💭 前缀）。

    callout 已经有 💭 图标了，里面用 with_emoji=False 避免两个图标叠一起。

    Args:
        thought: 想法记录。
        layout: 布局配置。
        with_emoji: 是否在开头加 💭。

    Returns:
        展示文本。
    """
    content = thought.get("content") or ""
    text = content if content else "（无正文）"
    if with_emoji:
        text = f"💭 {text}"
    if layout.get("showTimestamps") and thought.get("createdAt"):
        suffix = f"（{thought['createdAt']}）" if with_emoji else f" ｜ {thought['createdAt']}"
        text = f"{text}{suffix}"
    return text


def _chapter_item_blocks(item: dict[str, Any], layout: dict[str, Any]) -> list[dict[str, Any]]:
    """把一个条目（划线 + 挂在下面的想法）渲染成 blocks。

    有想法时用 callout 把「想法 + 对应划线」框在一起；只有划线时还是普通 quote。

    Args:
        item: group_chapters 返回的 item。
        layout: 布局配置。

    Returns:
        block 列表。
    """
    highlight = item["highlight"]
    thoughts = item["thoughts"]
    quote_text = ""
    if highlight is not None:
        quote_text = _highlight_text(highlight, layout)
    else:
        # 没有对应划线：用第一条想法自带的原文当引用
        for thought in thoughts:
            if thought.get("abstract"):
                quote_text = str(thought["abstract"])
                break

    with_content = [thought for thought in thoughts if thought.get("content")]
    if not with_content:
        if not quote_text:
            return []
        return [_text_block("quote", quote_text)]

    quote_children = [_text_block("quote", quote_text)] if quote_text else []
    # 多余的想法也排在划线之上：先看完自己的想法，再看原文
    extra_blocks = [
        _text_block("paragraph", _thought_text(thought, layout, with_emoji=False))
        for thought in with_content[1:]
    ]
    return [
        _callout_block(
            _thought_text(with_content[0], layout, with_emoji=False),
            extra_blocks + quote_children,
        )
    ]


def build_book_blocks(
    book: dict[str, Any],
    highlights: list[dict[str, Any]],
    thoughts: list[dict[str, Any]],
    layout: dict[str, Any],
) -> list[dict[str, Any]]:
    """把一本书渲染成页面正文 blocks（概览 + 目录 + 每章 heading_2）。

    章节标题用 heading_2（字号大且加粗）+ 可折叠；**第一章默认展开**（不用折叠标题）；
    顶部放 table_of_contents block，Notion 会自动生成可点击的章节跳转。
    单章内容超过 ``chapterChunkSize`` 个 block 时拆成多个标题：这是为了不超过
    Notion 每个 block 100 个 children 的限制。

    Args:
        book: data/books.json 里的一条记录。
        highlights: 这本书的划线列表。
        thoughts: 这本书的想法列表。
        layout: 布局配置。

    Returns:
        Notion block 列表（顶层）。
    """
    progress = book.get("readingProgress")
    progress_text = f"阅读进度 {progress}%" if progress is not None else "阅读进度未知"
    read_state = "已读完" if book.get("finishReading") == 1 else progress_text
    summary = (
        f"{book.get('author') or '未知作者'} ｜ {read_state} ｜ "
        f"划线 {book.get('highlightCount', 0)} 条 · 想法 {book.get('thoughtCount', 0)} 条"
    )
    blocks: list[dict[str, Any]] = [_text_block("paragraph", summary)]
    chapter_blocks = _chapter_blocks(highlights, thoughts, layout)
    if not chapter_blocks:
        return blocks
    blocks.append(table_of_contents_block())
    blocks.extend(chapter_blocks)
    return blocks


def _chapter_blocks(
    highlights: list[dict[str, Any]],
    thoughts: list[dict[str, Any]],
    layout: dict[str, Any],
) -> list[dict[str, Any]]:
    """渲染所有章节的 blocks（第一章展开，其余章节是折叠标题 + 分块）。"""
    chunk_size = max(1, int(layout.get("chapterChunkSize", 90)))
    blocks: list[dict[str, Any]] = []
    rendered_chapters = 0
    for chapter in group_chapters(highlights, thoughts):
        item_blocks: list[dict[str, Any]] = []
        for item in chapter["items"]:
            item_blocks.extend(_chapter_item_blocks(item, layout))
        if not item_blocks:
            continue
        uid = chapter.get("chapterUid")
        title = chapter.get("title") or ("未分章" if uid == NO_CHAPTER else f"章节 {uid}")
        chunks = [
            item_blocks[start : start + chunk_size]
            for start in range(0, len(item_blocks), chunk_size)
        ]
        is_first_chapter = rendered_chapters == 0
        for index, chunk in enumerate(chunks, start=1):
            chunk_title = title if len(chunks) == 1 else f"{title} ({index}/{len(chunks)})"
            expanded = is_first_chapter and index == 1
            if expanded:
                # 第一章默认展开：普通 heading_2，内容直接跟在后面
                blocks.append(_heading_block(chunk_title))
                blocks.extend(chunk)
            else:
                blocks.append(_heading_block(chunk_title, chunk))
        rendered_chapters += 1
    return blocks


def build_stats_blocks(
    stats: dict[str, Any] | None,
    books: list[dict[str, Any]],
    layout: dict[str, Any],
    heatmap_upload_id: str | None,
) -> list[dict[str, Any]]:
    """把阅读统计渲染成页面 blocks（概览 + 读得最多的书 + 年度 + 热力图）。

    注意：接口里的时长字段单位都是秒，展示时用 format_duration 转换。

    Args:
        stats: data/stats.json 的内容。
        books: data/books.json 内容（用于展示有笔记的书数）。
        layout: 布局配置。
        heatmap_upload_id: 已上传的热力图 file upload id；None 时不放图片。

    Returns:
        Notion block 列表。
    """
    if not stats:
        return [_text_block("paragraph", "暂无阅读统计，请先运行同步和 normalize.py")]
    overall = stats.get("overall") or {}
    blocks: list[dict[str, Any]] = [_text_block("heading_2", "阅读总览")]

    books_with_notes = sum(1 for book in books if book.get("hasNotes", True))
    overview_parts = [
        f"累计阅读 {format_duration(overall.get('totalReadTime'))}",
        f"阅读 {overall.get('readDays', 0)} 天",
        f"有笔记的书 {books_with_notes} 本",
        f"书架 {len(books)} 本",
    ]
    if overall.get("dayAverageReadTime"):
        overview_parts.append(f"日均 {format_duration(overall.get('dayAverageReadTime'))}")
    blocks.append(_text_block("paragraph", " ｜ ".join(overview_parts)))

    stat_parts = [
        f"{item.get('stat')}：{item.get('counts')}"
        for item in overall.get("readStat") or []
        if item.get("stat") and item.get("counts")
    ]
    if stat_parts:
        blocks.append(_text_block("paragraph", " ｜ ".join(stat_parts)))

    categories = sorted(
        overall.get("preferCategory") or [],
        key=lambda item: item.get("val") or 0,
        reverse=True,
    )
    category_names = [
        str(item.get("categoryTitle"))
        for item in categories[:3]
        if item.get("categoryTitle")
    ]
    if category_names:
        blocks.append(_text_block("paragraph", f"偏好分类：{'、'.join(category_names)}"))
    if overall.get("preferTimeWord"):
        blocks.append(_text_block("paragraph", f"偏好时段：{overall['preferTimeWord']}"))

    longest = overall.get("readLongest") or []
    if longest:
        blocks.append(_text_block("heading_2", "读得最多的书"))
        for item in longest[:5]:
            title = (item.get("book") or {}).get("title") or (
                item.get("albumInfo") or {}
            ).get("name") or "未知"
            blocks.append(
                _text_block(
                    "bulleted_list_item",
                    f"《{title}》 {format_duration(item.get('readTime'))}",
                )
            )

    by_year = stats.get("byYear") or {}
    if by_year:
        blocks.append(_text_block("heading_2", "年度阅读时长"))
        for year in sorted(by_year):
            year_data = by_year[year]
            blocks.append(
                _text_block(
                    "bulleted_list_item",
                    f"{year} 年：{format_duration(year_data.get('totalReadTime'))}，"
                    f"{year_data.get('readDays', 0)} 天",
                )
            )

    blocks.append(_text_block("heading_2", "阅读热力图"))
    if heatmap_upload_id:
        blocks.append(image_block(heatmap_upload_id))
    else:
        blocks.append(_text_block("paragraph", "（热力图未生成）"))
    return blocks


def bookshelf_summary_text(
    stats: dict[str, Any] | None, books: list[dict[str, Any]]
) -> str:
    """书架页顶部那行概览：累计时长 ｜ 书架本数 ｜ 读完本数 ｜ 有笔记本数。

    Args:
        stats: data/stats.json 内容（可缺）。
        books: data/books.json 的内容。

    Returns:
        一行概览文本。
    """
    overall = (stats or {}).get("overall") or {}
    shelf_total = sum(1 for book in books if book.get("inShelf"))
    finished = sum(1 for book in books if book.get("finishReading") == 1)
    with_notes = sum(1 for book in books if book.get("hasNotes"))
    return (
        f"累计阅读 {format_duration(overall.get('totalReadTime'))} ｜ "
        f"书架 {shelf_total} 本 ｜ 读完 {finished} 本 ｜ 有笔记 {with_notes} 本"
    )


def build_bookshelf_blocks(
    stats: dict[str, Any] | None,
    books: list[dict[str, Any]],
    heatmap_upload_id: str,
) -> list[dict[str, Any]]:
    """书架页正文：热力图 + 概览 + 「书架」标题 + 插入 linked view 的提示。

    固定 4 个 block（不拆不合并），发布时可以按位置原地更新，从而不影响
    用户手动插在下面的 linked view 和顺序。

    Args:
        stats: data/stats.json 内容（可缺）。
        books: data/books.json 的内容。
        heatmap_upload_id: 已上传的热力图 file upload id。

    Returns:
        Notion block 列表（固定 4 个）。
    """
    return [
        image_block(heatmap_upload_id),
        _text_block("paragraph", bookshelf_summary_text(stats, books)),
        _text_block("heading_2", "书架"),
        _text_block("paragraph", BOOKSHELF_HINT),
    ]


def heatmap_level(seconds: int) -> int:
    """秒数 → 热力图等级 0-4。

    Args:
        seconds: 当天阅读秒数。

    Returns:
        等级：0=无阅读，1=<15分钟，2=<30分钟，3=<60分钟，4=>=60分钟。
    """
    if seconds <= 0:
        return 0
    if seconds < 900:
        return 1
    if seconds < 1800:
        return 2
    if seconds < 3600:
        return 3
    return 4


def year_grid(
    daily: dict[str, int], year: int, today: date | None = None
) -> list[list[int | None]]:
    """生成某年 GitHub 风格热力图矩阵（列=周，行=周一..周日）。

    不属于该年的格子、以及 today 之后的未来格子返回 None（不绘制）。

    Args:
        daily: {"YYYY-MM-DD": 秒数}。
        year: 自然年。
        today: 当前日期，None 表示不限制未来。

    Returns:
        weeks × 7 的等级矩阵，元素为 0-4 或 None。
    """
    first_day = date(year, 1, 1)
    last_day = date(year, 12, 31)
    start_monday = first_day - timedelta(days=first_day.weekday())
    total_days = (last_day - start_monday).days + 1
    weeks = (total_days + 6) // 7
    grid: list[list[int | None]] = []
    for week in range(weeks):
        column: list[int | None] = []
        for weekday in range(7):
            day = start_monday + timedelta(weeks=week, days=weekday)
            if day < first_day or day > last_day or (today is not None and day > today):
                column.append(None)
            else:
                column.append(heatmap_level(daily.get(day.isoformat(), 0)))
        grid.append(column)
    return grid


def _hours_text(seconds: int) -> str:
    """秒数 → GitHub 风格时长文案（如 1.5 hours / 42 hours / 2 min）。

    Args:
        seconds: 秒数。

    Returns:
        时长文案。
    """
    hours = seconds / 3600
    if hours >= 0.1:
        text = f"{hours:.1f}".rstrip("0").rstrip(".")
        return "1 hour" if text == "1" else f"{text} hours"
    return f"{round(seconds / 60)} min"


def heatmap_title(daily: dict[str, int], year: int) -> str:
    """年度热力图标题，如 ``2025: 5 hours``。

    Args:
        daily: {"YYYY-MM-DD": 秒数}。
        year: 自然年。

    Returns:
        标题字符串。
    """
    prefix = f"{year}-"
    total = sum(seconds for day, seconds in daily.items() if day.startswith(prefix))
    return f"{year}: {_hours_text(total)}"


def _month_x_positions(year: int, start_monday: date) -> list[tuple[int, str]]:
    """每个月份标签应画的列号。

    Args:
        year: 自然年。
        start_monday: 第一列对应的周一。

    Returns:
        [(列号, 标签), ...]，按月份顺序。
    """
    positions: list[tuple[int, str]] = []
    for month_index, label in enumerate(MONTH_LABELS, start=1):
        first_of_month = date(year, month_index, 1)
        column = (first_of_month - start_monday).days // 7
        positions.append((column, label))
    return positions


def render_heatmap_png(
    daily: dict[str, int], year: int, today: date | None = None
) -> bytes:
    """渲染某年的 GitHub 风格日历热力图 PNG。

    包含标题（年份 + 总时长）、月份标签（Jan..Dec）、53×7 圆角方格和 Less/More 图例。

    Args:
        daily: {"YYYY-MM-DD": 秒数}。
        year: 自然年。
        today: 当前日期（未来日期不画），None 表示不限制。

    Returns:
        PNG 文件字节。
    """
    grid = year_grid(daily, year, today)
    weeks = len(grid)
    first_day = date(year, 1, 1)
    start_monday = first_day - timedelta(days=first_day.weekday())

    title_font = ImageFont.load_default(size=14)
    label_font = ImageFont.load_default(size=11)
    text_color = (31, 35, 40)
    muted_color = (87, 96, 106)

    left = HEATMAP_PADDING
    grid_top = HEATMAP_PADDING + 40
    grid_width = weeks * HEATMAP_CELL + (weeks - 1) * HEATMAP_GAP
    grid_height = 7 * HEATMAP_CELL + 6 * HEATMAP_GAP
    width = left * 2 + grid_width
    height = grid_top + grid_height + 14 + HEATMAP_PADDING + HEATMAP_CELL

    image = Image.new("RGB", (width, height), (255, 255, 255))
    draw = ImageDraw.Draw(image)

    draw.text(
        (left, HEATMAP_PADDING), heatmap_title(daily, year), fill=text_color, font=title_font
    )
    for column, label in _month_x_positions(year, start_monday):
        x = left + column * (HEATMAP_CELL + HEATMAP_GAP)
        if x + draw.textlength(label, font=label_font) > width - HEATMAP_PADDING:
            continue
        draw.text((x, HEATMAP_PADDING + 22), label, fill=muted_color, font=label_font)

    for week, column in enumerate(grid):
        for weekday, level in enumerate(column):
            if level is None:
                continue
            x = left + week * (HEATMAP_CELL + HEATMAP_GAP)
            y = grid_top + weekday * (HEATMAP_CELL + HEATMAP_GAP)
            draw.rounded_rectangle(
                [x, y, x + HEATMAP_CELL - 1, y + HEATMAP_CELL - 1],
                radius=HEATMAP_RADIUS,
                fill=HEATMAP_COLORS[level],
            )

    legend_y = height - HEATMAP_PADDING - HEATMAP_CELL + 1
    more_text = "More"
    less_text = "Less"
    more_x = width - HEATMAP_PADDING - draw.textlength(more_text, font=label_font)
    draw.text((more_x, legend_y), more_text, fill=muted_color, font=label_font)
    cells_width = len(HEATMAP_COLORS) * HEATMAP_CELL + (len(HEATMAP_COLORS) - 1) * HEATMAP_GAP
    cells_x = more_x - 6 - cells_width
    for index, color in enumerate(HEATMAP_COLORS):
        x = cells_x + index * (HEATMAP_CELL + HEATMAP_GAP)
        draw.rounded_rectangle(
            [x, legend_y, x + HEATMAP_CELL - 1, legend_y + HEATMAP_CELL - 1],
            radius=HEATMAP_RADIUS,
            fill=color,
        )
    less_x = cells_x - 6 - draw.textlength(less_text, font=label_font)
    draw.text((less_x, legend_y), less_text, fill=muted_color, font=label_font)

    buffer = io.BytesIO()
    image.save(buffer, format="PNG", optimize=True)
    return buffer.getvalue()
