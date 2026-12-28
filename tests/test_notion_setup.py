"""notion_setup 的单元测试（用假客户端，不联网）。"""

import types
from typing import Any

from notion_layout import load_layout
from notion_setup import add_missing_properties, create_database, create_stats_page


class FakeSetupClient:
    """记录调用的假 Notion 客户端。"""

    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.requests: list[tuple[str, str, dict[str, Any]]] = []
        self.pages = types.SimpleNamespace(create=self._create_page)

    def request(
        self, path: str, method: str, body: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        self.requests.append((path, method, body or {}))
        return {"id": "db_new"}

    def _create_page(self, **kwargs: Any) -> dict[str, Any]:
        self.calls.append(("pages", kwargs))
        return {"id": "page_new"}


def test_create_database_uses_layout_properties() -> None:
    """建库走 raw POST /databases，带上 layout 的标题和属性名。"""
    client = FakeSetupClient()
    layout = load_layout(None)

    database_id = create_database(client, "parent_1", layout)

    assert database_id == "db_new"
    path, method, body = client.requests[0]
    assert (path, method) == ("databases", "POST")
    assert body["parent"] == {"type": "page_id", "page_id": "parent_1"}
    assert body["title"][0]["text"]["content"] == layout["databaseTitle"]
    assert layout["properties"]["title"] in body["properties"]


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


class FakeDatabaseClient:
    """假客户端：已有 database 的 retrieve + 原始 PATCH request 记录。"""

    def __init__(self, existing_properties: set[str]) -> None:
        self.existing_properties = existing_properties
        self.patched: list[tuple[str, str, dict[str, Any]]] = []
        self.databases = types.SimpleNamespace(retrieve=self._retrieve)

    def _retrieve(self, database_id: str) -> dict[str, Any]:
        return {
            "id": database_id,
            "properties": {name: {} for name in self.existing_properties},
        }

    def request(
        self, path: str, method: str, body: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        self.patched.append((path, method, body or {}))
        return {}


def test_add_missing_properties_patches_only_missing_columns() -> None:
    """已有库里没有的新属性（读完/最近阅读时间）用 PATCH 补上。"""
    layout = load_layout(None)
    names = layout["properties"]
    existing = {
        names["title"],
        names["author"],
        names["categories"],
        names["progress"],
        names["highlightCount"],
        names["thoughtCount"],
        names["lastNoteTime"],
    }
    client = FakeDatabaseClient(existing)

    added = add_missing_properties(client, "db_1", layout)

    assert sorted(added) == sorted([names["finishReading"], names["lastReadTime"]])
    path, method, body = client.patched[0]
    assert path == "databases/db_1"
    assert method == "PATCH"
    assert set(body["properties"]) == set(added)


def test_add_missing_properties_noop_when_columns_exist() -> None:
    """属性都齐时不发 PATCH 请求。"""
    layout = load_layout(None)
    client = FakeDatabaseClient(set(layout["properties"].values()))

    added = add_missing_properties(client, "db_1", layout)

    assert added == []
    assert client.patched == []
