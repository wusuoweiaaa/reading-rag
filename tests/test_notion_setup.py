"""notion_setup 的单元测试（用假客户端，不联网）。"""

import types
from typing import Any

from notion_layout import database_properties, load_layout
from notion_setup import (
    add_missing_properties,
    create_bookshelf_page,
    create_database,
    create_stats_page,
    ensure_bookshelf_page,
    fix_property_types,
)


class FakeSetupClient:
    """记录调用的假 Notion 客户端。"""

    def __init__(self, database_parent: dict[str, Any] | None = None) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.requests: list[tuple[str, str, dict[str, Any]]] = []
        self.database_parent = database_parent or {
            "type": "page_id",
            "page_id": "parent_from_db",
        }
        self.pages = types.SimpleNamespace(create=self._create_page)
        self.databases = types.SimpleNamespace(retrieve=self._retrieve_database)

    def _retrieve_database(self, database_id: str) -> dict[str, Any]:
        return {"id": database_id, "parent": self.database_parent}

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


def test_create_bookshelf_page_uses_layout_title() -> None:
    """书架页使用 layout 里的 bookshelfPageTitle。"""
    client = FakeSetupClient()
    layout = load_layout(None)

    page_id = create_bookshelf_page(client, "parent_1", layout)

    assert page_id == "page_new"
    _, kwargs = client.calls[0]
    assert (
        kwargs["properties"]["title"]["title"][0]["text"]["content"]
        == layout["bookshelfPageTitle"]
    )


def test_ensure_bookshelf_page_returns_existing_id() -> None:
    """notion_ids.json 已有 bookshelfPageId 时不再新建页面。"""
    client = FakeSetupClient()

    page_id = ensure_bookshelf_page(
        client, {"databaseId": "db_1", "bookshelfPageId": "shelf_1"}, load_layout(None)
    )

    assert page_id == "shelf_1"
    assert client.calls == []


def test_ensure_bookshelf_page_creates_page_under_database_parent() -> None:
    """没有 bookshelfPageId 时，在现有数据库的父页下建一个书架页（无需重设 parent id）。"""
    client = FakeSetupClient()

    page_id = ensure_bookshelf_page(
        client, {"databaseId": "db_1", "statsPageId": "stats_1"}, load_layout(None)
    )

    assert page_id == "page_new"
    _, kwargs = client.calls[0]
    assert kwargs["parent"] == {"type": "page_id", "page_id": "parent_from_db"}


def test_ensure_bookshelf_page_skips_when_parent_is_not_page() -> None:
    """数据库的 parent 不是页面（例如另一个数据库）时不强建，返回空字符串。"""
    client = FakeSetupClient(database_parent={"type": "database_id", "database_id": "db_0"})

    page_id = ensure_bookshelf_page(client, {"databaseId": "db_1"}, load_layout(None))

    assert page_id == ""
    assert client.calls == []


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

    assert sorted(added) == sorted(
        [
            names["finishReading"],
            names["lastReadTime"],
            names["cover"],
            names["status"],
            names["year"],
            names["readTime"],
            names["intro"],
            names["rating"],
            names["myRating"],
            names["readStartTime"],
        ]
    )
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


class FakeTypeClient:
    """假客户端：提供带 type 的库属性，用于验证列类型修正。"""

    def __init__(self, properties: dict[str, dict[str, Any]]) -> None:
        self.properties = properties
        self.patched: list[tuple[str, str, dict[str, Any]]] = []
        self.databases = types.SimpleNamespace(retrieve=self._retrieve)

    def _retrieve(self, database_id: str) -> dict[str, Any]:
        return {"id": database_id, "properties": self.properties}

    def request(
        self, path: str, method: str, body: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        self.patched.append((path, method, body or {}))
        return {}


def test_fix_property_types_patches_number_year_to_select() -> None:
    """年份原来是 number（不能分组）时改成 select，其余列不动。"""
    layout = load_layout(None)
    names = layout["properties"]
    properties = {
        name: {"type": tool, tool: config}
        for name, schema in database_properties(layout).items()
        for tool, config in schema.items()
    }
    properties[names["year"]] = {"type": "number", "number": {}}
    client = FakeTypeClient(properties)

    fixed = fix_property_types(client, "db_1", layout)

    assert fixed == [names["year"]]
    path, method, body = client.patched[0]
    assert (path, method) == ("databases/db_1", "PATCH")
    assert body["properties"][names["year"]] == {"select": {"options": []}}



def test_fix_property_types_noop_when_types_match() -> None:
    """类型都对时不发请求。"""
    layout = load_layout(None)
    properties = {
        name: {"type": tool, tool: config}
        for name, schema in database_properties(layout).items()
        for tool, config in schema.items()
    }
    client = FakeTypeClient(properties)

    assert fix_property_types(client, "db_1", layout) == []
    assert client.patched == []
