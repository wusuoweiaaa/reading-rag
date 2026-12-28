"""notion_setup 的单元测试（用假客户端，不联网）。"""

import types
from typing import Any

from notion_layout import load_layout
from notion_setup import create_database, create_stats_page


class FakeSetupClient:
    """记录调用的假 Notion 客户端。"""

    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.databases = types.SimpleNamespace(create=self._create_database)
        self.pages = types.SimpleNamespace(create=self._create_page)

    def _create_database(self, **kwargs: Any) -> dict[str, Any]:
        self.calls.append(("databases", kwargs))
        return {"id": "db_new"}

    def _create_page(self, **kwargs: Any) -> dict[str, Any]:
        self.calls.append(("pages", kwargs))
        return {"id": "page_new"}


def test_create_database_uses_layout_properties() -> None:
    """建库使用 layout 里的标题和属性名。"""
    client = FakeSetupClient()
    layout = load_layout(None)

    database_id = create_database(client, "parent_1", layout)

    assert database_id == "db_new"
    _, kwargs = client.calls[0]
    assert kwargs["parent"] == {"type": "page_id", "page_id": "parent_1"}
    assert kwargs["title"][0]["text"]["content"] == layout["databaseTitle"]
    assert layout["properties"]["title"] in kwargs["properties"]


def test_create_stats_page_uses_layout_title() -> None:
    """统计页使用 layout 里的页面标题。"""
    client = FakeSetupClient()
    layout = load_layout(None)

    page_id = create_stats_page(client, "parent_1", layout)

    assert page_id == "page_new"
    _, kwargs = client.calls[0]
    assert kwargs["parent"] == {"type": "page_id", "page_id": "parent_1"}
    assert (
        kwargs["properties"]["title"]["title"][0]["text"]["content"]
        == layout["statsPageTitle"]
    )
