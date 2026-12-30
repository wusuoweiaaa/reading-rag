"""首次初始化 Notion：创建书籍 Database 和「阅读统计」页面。

用法:
    NOTION_TOKEN=... NOTION_PARENT_PAGE_ID=... uv run python notion_setup.py

创建后的 id 会写到 data/notion_ids.json（不含密钥），publish 时自动读取。
"""

import os
from pathlib import Path
from typing import Any

from jsonio import read_json, write_json_atomic
from notion_api import load_env, make_client
from notion_layout import database_properties, load_layout

IDS_FILE = Path(os.getenv("WEREAD_DATA_DIR", "./data")) / "notion_ids.json"
LAYOUT_FILE = Path("notion_layout.json")


def create_database(client: Any, parent_page_id: str, layout: dict[str, Any]) -> str:
    """在 parent page 下创建书籍 database。

    注意：notion-client 3.1.0 的 databases.create 只转发 2025-09 数据源字段
    （initial_data_source），不转发 2022-06-28 需要的 properties；所以这里用
    client.request 直接 POST /databases。

    Args:
        client: Notion 客户端。
        parent_page_id: 父页面 id。
        layout: 布局配置（提供 databaseTitle 和属性名）。

    Returns:
        新建 database 的 id。
    """
    body = {
        "parent": {"type": "page_id", "page_id": parent_page_id},
        "title": [{"type": "text", "text": {"content": layout["databaseTitle"]}}],
        "properties": database_properties(layout),
    }
    response = client.request("databases", "POST", body=body)
    return response["id"]


def create_child_page(client: Any, parent_page_id: str, title: str) -> str:
    """在 parent page 下创建一个只有标题的空页面。

    Args:
        client: Notion 客户端。
        parent_page_id: 父页面 id。
        title: 页面标题。

    Returns:
        新建页面的 id。
    """
    response = client.pages.create(
        parent={"type": "page_id", "page_id": parent_page_id},
        properties={
            "title": {"title": [{"type": "text", "text": {"content": title}}]}
        },
    )
    return response["id"]


def create_stats_page(client: Any, parent_page_id: str, layout: dict[str, Any]) -> str:
    """在 parent page 下创建空白「阅读统计」页面。

    Args:
        client: Notion 客户端。
        parent_page_id: 父页面 id。
        layout: 布局配置（提供 statsPageTitle）。

    Returns:
        新建页面的 id。
    """
    return create_child_page(client, parent_page_id, layout["statsPageTitle"])


def create_bookshelf_page(client: Any, parent_page_id: str, layout: dict[str, Any]) -> str:
    """在 parent page 下创建空白「书架」页面（正文由 notion_publish 填）。

    Args:
        client: Notion 客户端。
        parent_page_id: 父页面 id。
        layout: 布局配置（提供 bookshelfPageTitle）。

    Returns:
        新建页面的 id。
    """
    return create_child_page(client, parent_page_id, layout["bookshelfPageTitle"])


def ensure_bookshelf_page(client: Any, ids: dict[str, Any], layout: dict[str, Any]) -> str:
    """确保 notion_ids.json 里有 bookshelfPageId；没有就建一个「书架」页。

    父页面从已有 database 的 parent 取，老用户不用重新设 NOTION_PARENT_PAGE_ID。

    Args:
        client: Notion 客户端。
        ids: notion_ids.json 内容（需含 databaseId）。
        layout: 布局配置。

    Returns:
        书架页 id；无法创建时返回空字符串。
    """
    existing = str(ids.get("bookshelfPageId") or "")
    if existing:
        return existing
    database = client.databases.retrieve(database_id=str(ids.get("databaseId") or ""))
    parent_page_id = str((database.get("parent") or {}).get("page_id") or "")
    if not parent_page_id:
        print("⚠️  数据库的 parent 不是页面，无法自动建书架页，请在 Notion 手动新建")
        return ""
    return create_bookshelf_page(client, parent_page_id, layout)


def fix_property_types(client: Any, database_id: str, layout: dict[str, Any]) -> list[str]:
    """把类型不对的列改回 layout 期望的类型（例如 年份 从 number 改成 select）。

    为什么要改：Notion 的分组只支持 select / 多选 / 状态 / 文本 / 日期 等类型，
    number 列在「分组」菜单里根本不会出现。

    Args:
        client: Notion 客户端。
        database_id: 已有数据库 id。
        layout: 布局配置（属性的目标 schema）。

    Returns:
        本次修正了类型的属性名列表。
    """
    database = client.databases.retrieve(database_id=database_id)
    existing = database.get("properties") or {}
    wanted = database_properties(layout)
    patch: dict[str, Any] = {}
    fixed: list[str] = []
    for name, schema in wanted.items():
        if _schema_signature(existing.get(name) or {}) == _schema_signature(schema):
            continue
        patch[name] = schema
        fixed.append(name)
    if not patch:
        return []
    client.request(f"databases/{database_id}", "PATCH", body={"properties": patch})
    return fixed


def _schema_signature(property_schema: dict[str, Any]) -> tuple[str, str]:
    """取列定义的「类型 + 格式」签名，用来判断已存在的列是否和 layout 一致。

    Notion 返回的列会带 type 字段，如 ``{"type": "number", "number": {"format": "percent"}}``；
    layout 里的 schema 没有 type，两者都要能算出同一个签名。

    Args:
        property_schema: Notion 属性 schema（或 layout 里的 schema）。

    Returns:
        (类型, format) 两项签名。
    """
    tool = property_schema.get("type") or next(iter(property_schema), "")
    config = property_schema.get(tool)
    if not isinstance(config, dict):
        return tool, ""
    return tool, str(config.get("format") or "")


def add_missing_properties(client: Any, database_id: str, layout: dict[str, Any]) -> list[str]:
    """给已有 database 补齐缺失的属性列（例如新加的「读完」「最近阅读时间」）。

    notion-client 3.1.0 的 databases.update 不转发 properties（那是给 2025-09 数据源
    版本准备的），所以这里固定 2022-06-28 版本，用 client.request 直接 PATCH。

    Args:
        client: Notion 客户端。
        database_id: 已有数据库 id。
        layout: 布局配置（属性的目标 schema）。

    Returns:
        本次新增的属性名列表。
    """
    database = client.databases.retrieve(database_id=database_id)
    existing = set((database.get("properties") or {}).keys())
    wanted = database_properties(layout)
    missing = {name: schema for name, schema in wanted.items() if name not in existing}
    if not missing:
        return []
    client.request(f"databases/{database_id}", "PATCH", body={"properties": missing})
    return list(missing)


def main() -> None:
    """命令行入口。"""
    load_env()
    token = os.getenv("NOTION_TOKEN")
    if not token:
        print("❌ 需要设置环境变量 NOTION_TOKEN")
        return

    client = make_client(token)
    layout = load_layout(LAYOUT_FILE)

    existing = read_json(IDS_FILE)
    if isinstance(existing, dict) and existing.get("databaseId"):
        added = add_missing_properties(client, existing["databaseId"], layout)
        if added:
            print(f"✅ 已给已有数据库补属性: {', '.join(added)}")
        else:
            print("✅ 数据库属性已是最新，无需处理")
        fixed = fix_property_types(client, existing["databaseId"], layout)
        if fixed:
            print(f"✅ 已修正列类型: {', '.join(fixed)}")
        bookshelf_page_id = ensure_bookshelf_page(client, existing, layout)
        if bookshelf_page_id and not existing.get("bookshelfPageId"):
            existing["bookshelfPageId"] = bookshelf_page_id
            write_json_atomic(IDS_FILE, existing, indent=2)
            print(f"✅ 书架页: {bookshelf_page_id}（已写入 {IDS_FILE}）")
        return

    parent_page_id = os.getenv("NOTION_PARENT_PAGE_ID")
    if not parent_page_id:
        print("❌ 首次运行需要设置 NOTION_PARENT_PAGE_ID")
        print("   parent page id 在目标页面 URL 末尾（32 位，可含连字符）")
        return

    database_id = create_database(client, parent_page_id, layout)
    stats_page_id = create_stats_page(client, parent_page_id, layout)
    bookshelf_page_id = create_bookshelf_page(client, parent_page_id, layout)
    write_json_atomic(
        IDS_FILE,
        {
            "databaseId": database_id,
            "statsPageId": stats_page_id,
            "bookshelfPageId": bookshelf_page_id,
        },
        indent=2,
    )
    print(f"✅ 书籍数据库: {database_id}")
    print(f"✅ 阅读统计页: {stats_page_id}")
    print(f"✅ 书架页: {bookshelf_page_id}")
    print(f"   ids 已保存到 {IDS_FILE}；运行 uv run python notion_publish.py 发布")


if __name__ == "__main__":
    main()
