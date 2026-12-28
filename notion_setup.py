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


def create_stats_page(client: Any, parent_page_id: str, layout: dict[str, Any]) -> str:
    """在 parent page 下创建空白「阅读统计」页面。

    Args:
        client: Notion 客户端。
        parent_page_id: 父页面 id。
        layout: 布局配置（提供 statsPageTitle）。

    Returns:
        新建页面的 id。
    """
    response = client.pages.create(
        parent={"type": "page_id", "page_id": parent_page_id},
        properties={
            "title": {
                "title": [
                    {"type": "text", "text": {"content": layout["statsPageTitle"]}}
                ]
            }
        },
    )
    return response["id"]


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
        return

    parent_page_id = os.getenv("NOTION_PARENT_PAGE_ID")
    if not parent_page_id:
        print("❌ 首次运行需要设置 NOTION_PARENT_PAGE_ID")
        print("   parent page id 在目标页面 URL 末尾（32 位，可含连字符）")
        return

    database_id = create_database(client, parent_page_id, layout)
    stats_page_id = create_stats_page(client, parent_page_id, layout)
    write_json_atomic(
        IDS_FILE, {"databaseId": database_id, "statsPageId": stats_page_id}, indent=2
    )
    print(f"✅ 书籍数据库: {database_id}")
    print(f"✅ 阅读统计页: {stats_page_id}")
    print(f"   ids 已保存到 {IDS_FILE}；运行 uv run python notion_publish.py 发布")


if __name__ == "__main__":
    main()
