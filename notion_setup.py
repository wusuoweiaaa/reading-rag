"""首次初始化 Notion：创建书籍 Database 和「阅读统计」页面。

用法:
    NOTION_TOKEN=... NOTION_PARENT_PAGE_ID=... uv run python notion_setup.py

创建后的 id 会写到 data/notion_ids.json（不含密钥），publish 时自动读取。
"""

import os
from pathlib import Path
from typing import Any

from jsonio import read_json, write_json_atomic
from notion_api import make_client
from notion_layout import database_properties, load_layout

IDS_FILE = Path(os.getenv("WEREAD_DATA_DIR", "./data")) / "notion_ids.json"
LAYOUT_FILE = Path("notion_layout.json")


def create_database(client: Any, parent_page_id: str, layout: dict[str, Any]) -> str:
    """在 parent page 下创建书籍 database。

    Args:
        client: Notion 客户端。
        parent_page_id: 父页面 id。
        layout: 布局配置（提供 databaseTitle 和属性名）。

    Returns:
        新建 database 的 id。
    """
    response = client.databases.create(
        parent={"type": "page_id", "page_id": parent_page_id},
        title=[{"type": "text", "text": {"content": layout["databaseTitle"]}}],
        properties=database_properties(layout),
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


def main() -> None:
    """命令行入口。"""
    token = os.getenv("NOTION_TOKEN")
    parent_page_id = os.getenv("NOTION_PARENT_PAGE_ID")
    if not token or not parent_page_id:
        print("❌ 需要设置环境变量 NOTION_TOKEN 和 NOTION_PARENT_PAGE_ID")
        print("   parent page id 在目标页面 URL 末尾（32 位，可含连字符）")
        return

    existing = read_json(IDS_FILE)
    if isinstance(existing, dict) and existing.get("databaseId"):
        print(f"⚠️ {IDS_FILE} 里已有 databaseId，为避免重复建库已停止；确需重建请先删掉该文件")
        return

    layout = load_layout(LAYOUT_FILE)
    client = make_client(token)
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
