"""把 data/ 下的分层数据发布到 Notion（幂等：按内容 hash 只更新变化的页面）。

用法:
    NOTION_TOKEN=... uv run python notion_publish.py [--dry-run] [--book 名称] [--limit N] [--force] [--skip-stats]

配置来源:
    - NOTION_TOKEN（必填，--dry-run 不需要）
    - data/notion_ids.json（notion_setup.py 生成）
      或环境变量 NOTION_DATABASE_ID / NOTION_STATS_PAGE_ID 覆盖
"""

import argparse
import os
import time
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Any

from notion_client import APIResponseError, RequestTimeoutError, UnknownHTTPResponseError

from jsonio import read_json, write_json_atomic
from notion_api import (
    Pace,
    append_blocks_returning_ids,
    create_page_with_blocks,
    list_children,
    load_env,
    make_client,
    replace_children,
    update_blocks,
    upload_png,
)
from notion_layout import (
    CST,
    build_book_blocks,
    build_bookshelf_blocks,
    build_stats_blocks,
    bytes_hash,
    content_hash,
    load_layout,
    page_cover,
    page_properties,
    render_heatmap_png,
    year_name_map,
    year_select_options,
)
from notion_setup import add_missing_properties, fix_property_types

DATA_DIR = Path(os.getenv("WEREAD_DATA_DIR", "./data"))
LAYOUT_FILE = Path("notion_layout.json")
IDS_FILE = DATA_DIR / "notion_ids.json"
MAP_FILE = DATA_DIR / "notion_map.json"

NOTION_ERRORS = (APIResponseError, RequestTimeoutError, UnknownHTTPResponseError)


@dataclass
class PublishOptions:
    """发布参数。"""

    layout: dict[str, Any]
    database_id: str = ""
    stats_page_id: str = ""
    bookshelf_page_id: str = ""
    map_path: Path = MAP_FILE
    dry_run: bool = False
    force: bool = False
    only_books: list[str] | None = None
    limit: int | None = None
    today: date | None = None
    pace: Pace = field(default_factory=Pace)


def load_dataset(data_dir: Path) -> dict[str, Any] | None:
    """读取 data/ 的分层数据，按 bookId 归组。

    Args:
        data_dir: data 目录。

    Returns:
        {"books", "highlightsByBook", "thoughtsByBook"}；文件缺失或格式不对时返回 None。
    """
    books = read_json(data_dir / "books.json")
    highlights = read_json(data_dir / "highlights.json")
    thoughts = read_json(data_dir / "thoughts.json")
    if (
        not isinstance(books, list)
        or not isinstance(highlights, list)
        or not isinstance(thoughts, list)
    ):
        print(
            "❌ 找不到 data/books.json / highlights.json / thoughts.json，"
            "先运行 uv run python normalize.py"
        )
        return None

    highlights_by_book: dict[str, list[dict[str, Any]]] = {}
    for highlight in highlights:
        highlights_by_book.setdefault(str(highlight.get("bookId") or ""), []).append(highlight)
    thoughts_by_book: dict[str, list[dict[str, Any]]] = {}
    for thought in thoughts:
        thoughts_by_book.setdefault(str(thought.get("bookId") or ""), []).append(thought)
    return {
        "books": books,
        "highlightsByBook": highlights_by_book,
        "thoughtsByBook": thoughts_by_book,
    }


def _stamp() -> str:
    """当前北京时间 HH:MM:SS，给日志打时间点用。

    Returns:
        时间字符串。
    """
    return datetime.now(CST).strftime("%H:%M:%S")


def _elapsed_text(started: float) -> str:
    """从开始到现在经过的时间（形如 42秒 / 1分23秒）。

    Args:
        started: ``time.monotonic()`` 记下的起点。

    Returns:
        可读时长字符串。
    """
    seconds = int(time.monotonic() - started)
    if seconds < 60:
        return f"{seconds}秒"
    minutes, remainder = divmod(seconds, 60)
    return f"{minutes}分{remainder:02d}秒"


def _now_text() -> str:
    """当前北京时间字符串（写进状态文件用）。"""
    return datetime.now(CST).strftime("%Y-%m-%d %H:%M:%S")


def _filter_books(
    books: list[dict[str, Any]], only_books: list[str] | None, limit: int | None
) -> list[dict[str, Any]]:
    """按 --book 关键字和 --limit 过滤要发布的书籍。"""
    result = books
    if only_books:
        result = [
            book
            for book in result
            if any(
                key in str(book.get("bookId", "")) or key in str(book.get("title", ""))
                for key in only_books
            )
        ]
    if limit is not None:
        result = result[:limit]
    return result


def _book_action(
    entry: dict[str, Any], properties_hash: str, blocks_hash: str, force: bool
) -> str:
    """决定一本书页面的动作：created / updated / skipped。"""
    if not entry.get("pageId"):
        return "created"
    if force:
        return "updated"
    if (
        entry.get("propertiesHash") != properties_hash
        or entry.get("blocksHash") != blocks_hash
    ):
        return "updated"
    return "skipped"


def _apply_book(
    client: Any, options: PublishOptions, entry: dict[str, Any], page: dict[str, Any]
) -> str:
    """执行创建或更新页面，返回 page id。

    Args:
        client: Notion 客户端。
        options: 发布参数。
        entry: notion_map 里这本书的上次记录。
        page: {"properties", "cover", "blocks", "blocksHash"}。

    Returns:
        page id。
    """
    page_id = entry.get("pageId")
    if not page_id:
        payload = {"properties": page["properties"], "cover": page["cover"]}
        return create_page_with_blocks(
            client, options.database_id, payload, page["blocks"], options.pace
        )

    update_kwargs: dict[str, Any] = {"properties": page["properties"]}
    if page["cover"]:
        update_kwargs["cover"] = page["cover"]
    client.pages.update(page_id, **update_kwargs)
    options.pace.wait()
    if options.force or entry.get("blocksHash") != page["blocksHash"]:
        replace_children(client, page_id, page["blocks"], options.pace)
    return page_id


def publish_books(
    client: Any,
    dataset: dict[str, Any],
    options: PublishOptions,
    state: dict[str, Any],
) -> dict[str, int]:
    """逐本发布书籍页面（按内容 hash 幂等）。

    Args:
        client: Notion 客户端（dry-run 时可以为 None）。
        dataset: load_dataset 的返回值。
        options: 发布参数。
        state: data/notion_map.json 内容（原地更新）。

    Returns:
        {"created": n, "updated": n, "skipped": n, "failed": n}
    """
    counters = {"created": 0, "updated": 0, "skipped": 0, "failed": 0}
    books = _filter_books(dataset["books"], options.only_books, options.limit)
    # 年份 的 select 值必须与选项名一致（选项名里带数量），所以整份数据集算一次映射
    year_names = year_name_map(dataset["books"])
    total = len(books)
    started = time.monotonic()
    for index, book in enumerate(books, start=1):
        book_id = str(book.get("bookId") or "")
        title = book.get("title") or "未知书名"
        blocks = build_book_blocks(
            book,
            dataset["highlightsByBook"].get(book_id, []),
            dataset["thoughtsByBook"].get(book_id, []),
            options.layout,
        )
        page = {
            "properties": page_properties(book, options.layout, year_names),
            "cover": page_cover(book, options.layout),
            "blocks": blocks,
            "blocksHash": content_hash(blocks),
        }
        properties_hash = content_hash(
            {"properties": page["properties"], "cover": page["cover"]}
        )
        entry = state.get(book_id) or {}
        action = _book_action(entry, properties_hash, page["blocksHash"], options.force)
        if action == "skipped":
            counters["skipped"] += 1
            continue
        if options.dry_run:
            counters[action] += 1
            elapsed = _elapsed_text(started)
            print(f"  [dry-run] {action} 《{title}》({index}/{total}) 已用 {elapsed}")
            continue
        try:
            page_id = _apply_book(client, options, entry, page)
        except NOTION_ERRORS as error:
            counters["failed"] += 1
            elapsed = _elapsed_text(started)
            print(f"  ❌ 《{title}》 失败 ({index}/{total}) 已用 {elapsed}: {error}")
            continue
        state[book_id] = {
            "pageId": page_id,
            "propertiesHash": properties_hash,
            "blocksHash": page["blocksHash"],
            "updatedAt": _now_text(),
        }
        write_json_atomic(options.map_path, state, indent=2)
        counters[action] += 1
        elapsed = _elapsed_text(started)
        print(
            f"  {'🆕' if action == 'created' else '✏️'} 《{title}》 {action}"
            f" ({index}/{total}) 已用 {elapsed}"
        )
    return counters


def _heatmap_upload(
    client: Any,
    png: bytes,
    heatmap_hash: str,
    options: PublishOptions,
    state: dict[str, Any],
) -> str:
    """上传热力图；图片内容未变时复用上次的 file upload id。

    统计页和书架页共用同一张图，所以把上传状态存在 state["_heatmap"] 里，
    避免两个页面各上传一次。

    Args:
        client: Notion 客户端。
        png: 热力图 PNG 字节。
        heatmap_hash: PNG 的 sha256。
        options: 发布参数。
        state: data/notion_map.json 内容（原地更新）。

    Returns:
        file upload id。
    """
    cached = state.get("_heatmap") or {}
    if cached.get("heatmapHash") == heatmap_hash and cached.get("heatmapUploadId"):
        return str(cached["heatmapUploadId"])
    upload_id = upload_png(client, png, "reading-heatmap.png", options.pace)
    state["_heatmap"] = {"heatmapHash": heatmap_hash, "heatmapUploadId": upload_id}
    return upload_id


def publish_stats(
    client: Any,
    dataset: dict[str, Any],
    stats: dict[str, Any] | None,
    options: PublishOptions,
    state: dict[str, Any],
) -> str:
    """发布阅读统计页（概览 blocks + 热力图 PNG）。

    Args:
        client: Notion 客户端（dry-run 时可以为 None）。
        dataset: load_dataset 的返回值。
        stats: data/stats.json 内容。
        options: 发布参数。
        state: data/notion_map.json 内容（原地更新）。

    Returns:
        动作："updated" / "skipped" / "dry-run" / "disabled"。
    """
    entry = state.get("_stats") or {}
    page_id = options.stats_page_id or entry.get("pageId") or ""
    if not page_id:
        print("⏭️  未配置 statsPageId，跳过阅读统计页")
        return "disabled"

    today = options.today or datetime.now(CST).date()
    daily = (stats or {}).get("dailyReadSeconds") or {}
    png = render_heatmap_png(daily, today.year, today)
    heatmap_hash = bytes_hash(png)

    if options.dry_run:
        blocks = build_stats_blocks(
            stats, dataset["books"], options.layout, "dry-run"
        )
        print(f"  [dry-run] 阅读统计页: {len(blocks)} 个 block")
        return "dry-run"

    upload_id = _heatmap_upload(client, png, heatmap_hash, options, state)
    blocks = build_stats_blocks(stats, dataset["books"], options.layout, upload_id)
    blocks_hash = content_hash(blocks)
    if (
        not options.force
        and entry.get("pageId") == page_id
        and entry.get("blocksHash") == blocks_hash
    ):
        print(f"⏭️  阅读统计页未变化  [{_stamp()}]")
        return "skipped"

    replace_children(client, page_id, blocks, options.pace)
    state["_stats"] = {
        "pageId": page_id,
        "blocksHash": blocks_hash,
        "updatedAt": _now_text(),
    }
    write_json_atomic(options.map_path, state, indent=2)
    print(f"✏️  阅读统计页已更新  [{_stamp()}]")
    return "updated"


def publish_bookshelf(
    client: Any,
    dataset: dict[str, Any],
    stats: dict[str, Any] | None,
    options: PublishOptions,
    state: dict[str, Any],
) -> str:
    """发布「书架」页：热力图 + 概览 + 标题 + linked view 提示。

    不能用 replace_children！用户会在页面里手动插 linked view，清空重建会把它们删掉。
    因此这里记录自己创建的 block id，内容变了就原地 update（保住顺序和用户内容）。

    Args:
        client: Notion 客户端（dry-run 时可以为 None）。
        dataset: load_dataset 的返回值。
        stats: data/stats.json 内容。
        options: 发布参数。
        state: data/notion_map.json 内容（原地更新）。

    Returns:
        动作："updated" / "skipped" / "dry-run" / "disabled"。
    """
    entry = state.get("_bookshelf") or {}
    page_id = options.bookshelf_page_id or entry.get("pageId") or ""
    if not page_id:
        print("⏭️  未配置 bookshelfPageId，跳过书架页")
        return "disabled"

    today = options.today or datetime.now(CST).date()
    daily = (stats or {}).get("dailyReadSeconds") or {}
    png = render_heatmap_png(daily, today.year, today)
    heatmap_hash = bytes_hash(png)
    summary_blocks = build_bookshelf_blocks(stats, dataset["books"], "placeholder")
    content_key = content_hash(
        {
            "heatmap": heatmap_hash,
            "summary": content_hash(summary_blocks[1]),
        }
    )
    if options.dry_run:
        print(f"  [dry-run] 书架页: {len(summary_blocks)} 个 block")
        return "dry-run"

    block_ids = [str(block_id) for block_id in entry.get("blockIds") or []]
    if (
        not options.force
        and entry.get("pageId") == page_id
        and entry.get("contentKey") == content_key
        and len(block_ids) == len(summary_blocks)
    ):
        print(f"⏭️  书架页未变化  [{_stamp()}]")
        return "skipped"

    upload_id = _heatmap_upload(client, png, heatmap_hash, options, state)
    blocks = build_bookshelf_blocks(stats, dataset["books"], upload_id)
    existing_ids = {child["id"] for child in list_children(client, page_id)}
    reusable = (
        len(block_ids) == len(blocks)
        and bool(block_ids)
        and all(block_id in existing_ids for block_id in block_ids)
    )
    if reusable:
        update_blocks(client, block_ids, blocks, options.pace)
    else:
        # 首次发布，或用户删过我们的 block：清掉旧块后重新追加，记下新 id
        for block_id in block_ids:
            if block_id in existing_ids:
                client.blocks.delete(block_id=block_id)
                options.pace.wait()
        block_ids = append_blocks_returning_ids(client, page_id, blocks, options.pace)

    state["_bookshelf"] = {
        "pageId": page_id,
        "blockIds": block_ids,
        "contentKey": content_key,
        "updatedAt": _now_text(),
    }
    write_json_atomic(options.map_path, state, indent=2)
    print(f"✏️  书架页已更新  [{_stamp()}]")
    return "updated"


def ensure_database_schema(
    client: Any, database_id: str, layout: dict[str, Any]
) -> tuple[list[str], list[str]]:
    """发布前确保数据库列齐、类型对。

    否则 layout 里新增的列（如 进度条）没先建出来，所有页面写入都会报
    ``<列名> is not a property that exists``。

    Args:
        client: Notion 客户端。
        database_id: 目标数据库 id。
        layout: 布局配置。

    Returns:
        (新增的列名列表, 修正了类型的列名列表)。
    """
    added = add_missing_properties(client, database_id, layout)
    fixed = fix_property_types(client, database_id, layout)
    return added, fixed


def _select_option_names(database: dict[str, Any], property_name: str) -> list[str]:
    """取某个 select 属性当前的选项名（按选项顺序）。

    Args:
        database: databases.retrieve 的回包。
        property_name: 属性名。

    Returns:
        选项名列表。
    """
    prop = (database.get("properties") or {}).get(property_name) or {}
    options = (prop.get("select") or {}).get("options") or []
    return [str(option.get("name") or "") for option in options]


def build_year_options_payload(
    database: dict[str, Any], property_name: str, year_names: list[str]
) -> list[dict[str, Any]]:
    """构造年份 select 选项列表：按 year_names 顺序，并带上已有选项的 id/颜色。

    不带 id 时 Notion 会认为选项已存在而不重排，所以必须把现有选项的 id 回传。

    Args:
        database: databases.retrieve 的回包。
        property_name: 年份属性名。
        year_names: 期望的选项顺序。

    Returns:
        select options 数组。
    """
    prop = (database.get("properties") or {}).get(property_name) or {}
    existing_options = (prop.get("select") or {}).get("options") or []
    existing_by_name = {str(option.get("name")): option for option in existing_options}
    payload: list[dict[str, Any]] = []
    for name in year_names:
        option = existing_by_name.get(name)
        if option is None:
            payload.append({"name": name})
            continue
        payload.append(
            {
                "id": option.get("id"),
                "name": name,
                "color": option.get("color") or "default",
            }
        )
    return payload


def sync_year_options(
    client: Any, dataset: dict[str, Any], options: PublishOptions, state: dict[str, Any]
) -> list[str]:
    """把 年份 的 select 选项按倒序写回数据库，让分组自动是 2026 → 2025 → …

    Notion 的「排序」只管组内卡片，分组的先后由 select 的选项顺序决定，
    所以必须改 schema 才能确定降序。内容没变时不发请求。

    Args:
        client: Notion 客户端。
        dataset: load_dataset 的返回值。
        options: 发布参数。
        state: data/notion_map.json 内容（原地更新）。

    Returns:
        按倒序排好的年份选项名列表；无需修改时返回空列表。
    """
    if not options.database_id:
        return []
    year_names = [option["name"] for option in year_select_options(dataset["books"])]
    if not year_names:
        return []
    # version 参与 hash：算法改了（例如要先回传 id）时能让旧状态失效、重跑一次
    options_hash = content_hash({"version": 3, "years": year_names})
    if state.get("_yearOptions") == options_hash:
        return []
    year_property = options.layout["properties"]["year"]
    database = client.databases.retrieve(database_id=options.database_id)
    payload = build_year_options_payload(database, year_property, year_names)
    body = {"properties": {year_property: {"select": {"options": payload}}}}
    client.request(f"databases/{options.database_id}", "PATCH", body=body)

    # 回读确认：Notion 有时候不真的按新顺序保存，这时只能手动拖一下分组
    saved_names = _select_option_names(
        client.databases.retrieve(database_id=options.database_id), year_property
    )
    if saved_names and saved_names != year_names:
        print(
            "⚠️  Notion 没按倒序保存年份选项（当前顺序 "
            f"{' → '.join(saved_names)}）；请在分组标题上手动拖动一次，"
            "拖完脚本不会再改它"
        )
        return []

    state["_yearOptions"] = options_hash
    write_json_atomic(options.map_path, state, indent=2)
    return year_names


def _id_from_file(ids: Any, key: str) -> str:
    """从 notion_ids.json 内容里取 id。"""
    if isinstance(ids, dict):
        return str(ids.get(key) or "")
    return ""


def main() -> None:
    """命令行入口。"""
    load_env()
    parser = argparse.ArgumentParser(description="把 data/ 分层数据发布到 Notion")
    parser.add_argument("--dry-run", action="store_true", help="只打印计划,不发请求")
    parser.add_argument(
        "--book", action="append", default=None, help="只发布指定书(书名片段或 bookId,可多次传)"
    )
    parser.add_argument("--limit", type=int, default=None, help="最多发布多少本书(调试用)")
    parser.add_argument("--force", action="store_true", help="忽略内容 hash,强制重写页面")
    parser.add_argument("--skip-stats", action="store_true", help="跳过阅读统计页")
    parser.add_argument("--skip-bookshelf", action="store_true", help="跳过书架页")
    args = parser.parse_args()

    ids = read_json(IDS_FILE)
    database_id = os.getenv("NOTION_DATABASE_ID") or _id_from_file(ids, "databaseId")
    stats_page_id = os.getenv("NOTION_STATS_PAGE_ID") or _id_from_file(ids, "statsPageId")
    bookshelf_page_id = os.getenv("NOTION_BOOKSHELF_PAGE_ID") or _id_from_file(
        ids, "bookshelfPageId"
    )
    token = os.getenv("NOTION_TOKEN")

    if not args.dry_run:
        if not token:
            print("❌ 需要设置环境变量 NOTION_TOKEN（--dry-run 不需要）")
            return
        if not database_id:
            print("❌ 缺少 databaseId：先运行 notion_setup.py，或设置 NOTION_DATABASE_ID")
            return

    dataset = load_dataset(DATA_DIR)
    if dataset is None:
        return
    stats = read_json(DATA_DIR / "stats.json")
    state = read_json(MAP_FILE)
    if not isinstance(state, dict):
        state = {}

    options = PublishOptions(
        layout=load_layout(LAYOUT_FILE),
        database_id=database_id,
        stats_page_id=stats_page_id,
        bookshelf_page_id=bookshelf_page_id,
        map_path=MAP_FILE,
        dry_run=args.dry_run,
        force=args.force,
        only_books=args.book,
        limit=args.limit,
    )
    client = None if args.dry_run else make_client(token)

    if client is not None:
        added, fixed = ensure_database_schema(client, database_id, options.layout)
        if added:
            print(f"✅ 已补数据库列: {', '.join(added)}")
        if fixed:
            print(f"✅ 已修正列类型: {', '.join(fixed)}")

    print(f"📤 发布书籍页面... [{_stamp()}]")
    counters = publish_books(client, dataset, options, state)
    print(
        f"   新建 {counters['created']}，更新 {counters['updated']}，"
        f"跳过 {counters['skipped']}，失败 {counters['failed']}  [{_stamp()}]"
    )
    if not args.skip_stats:
        print(f"📊 发布阅读统计页... [{_stamp()}]")
        publish_stats(client, dataset, stats if isinstance(stats, dict) else None, options, state)
    if not args.skip_bookshelf:
        print(f"📚 发布书架页... [{_stamp()}]")
        publish_bookshelf(
            client, dataset, stats if isinstance(stats, dict) else None, options, state
        )
    if not args.dry_run:
        year_names = sync_year_options(client, dataset, options, state)
        if year_names:
            print(f"🗓️  年份选项已按倒序同步: {' → '.join(year_names)}  [{_stamp()}]")


if __name__ == "__main__":
    main()
