"""notion_publish 的单元测试（用假客户端，不联网）。"""

import json
import types
from datetime import date
from pathlib import Path
from typing import Any

from notion_client import RequestTimeoutError

from notion_api import Pace
from notion_layout import database_properties, image_block, load_layout
from notion_publish import (
    PublishOptions,
    ensure_database_schema,
    load_dataset,
    publish_books,
    publish_bookshelf,
    publish_stats,
    sync_year_options,
)
from tests.factories import make_book, make_highlight, make_stats, make_thought


class FakeClient:
    """记录调用的假 Notion 客户端（只实现 publish 用到的接口）。"""

    def __init__(self) -> None:
        self.pages_created: list[dict[str, Any]] = []
        self.pages_updated: list[tuple[str, dict[str, Any]]] = []
        self.blocks_appended: list[tuple[str, list[dict[str, Any]]]] = []
        self.blocks_deleted: list[str] = []
        self.blocks_updated: list[tuple[str, dict[str, Any]]] = []
        self.page_children: dict[str, list[dict[str, Any]]] = {}
        self.uploads: list[dict[str, Any]] = []
        self.requests: list[tuple[str, str, dict[str, Any]]] = []
        self.database_properties: dict[str, Any] = {}
        self.databases = types.SimpleNamespace(retrieve=self._retrieve_database)
        self.fail_next_create = False
        self._page_seq = 0
        self._upload_seq = 0
        self._block_seq = 0
        self.pages = types.SimpleNamespace(create=self._create_page, update=self._update_page)
        self.blocks = types.SimpleNamespace(
            children=types.SimpleNamespace(append=self._append_blocks, list=self._list_blocks),
            delete=self._delete_block,
            update=self._update_block,
        )
        self.file_uploads = types.SimpleNamespace(
            create=self._create_upload,
            send=self._send_upload,
            complete=self._complete_upload,
        )

    def request(
        self, path: str, method: str, body: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        self.requests.append((path, method, body or {}))
        return {"id": "db_1"}

    def _retrieve_database(self, database_id: str) -> dict[str, Any]:
        return {"id": database_id, "properties": self.database_properties}

    def _create_page(self, **kwargs: Any) -> dict[str, Any]:
        if self.fail_next_create:
            self.fail_next_create = False
            raise RequestTimeoutError()
        self._page_seq += 1
        page_id = f"page_{self._page_seq}"
        self.pages_created.append({"page_id": page_id, **kwargs})
        return {"id": page_id}

    def _update_page(self, page_id: str, **kwargs: Any) -> dict[str, Any]:
        self.pages_updated.append((page_id, kwargs))
        return {"id": page_id}

    def _append_blocks(self, block_id: str, children: list[dict[str, Any]]) -> dict[str, Any]:
        self.blocks_appended.append((block_id, children))
        results = []
        for _child in children:
            self._block_seq += 1
            results.append({"id": f"block_{self._block_seq}"})
        return {"results": results}

    def _list_blocks(self, block_id: str, start_cursor: str | None = None) -> dict[str, Any]:
        return {
            "results": self.page_children.get(block_id, []),
            "has_more": False,
            "next_cursor": None,
        }

    def _delete_block(self, block_id: str) -> dict[str, Any]:
        self.blocks_deleted.append(block_id)
        return {"id": block_id}

    def _update_block(self, block_id: str, **kwargs: Any) -> dict[str, Any]:
        self.blocks_updated.append((block_id, kwargs))
        return {"id": block_id}

    def _create_upload(self, **kwargs: Any) -> dict[str, Any]:
        self._upload_seq += 1
        upload_id = f"upload_{self._upload_seq}"
        self.uploads.append({"id": upload_id, "stage": "create", "kwargs": kwargs})
        return {"id": upload_id}

    def _send_upload(self, upload_id: str, **kwargs: Any) -> dict[str, Any]:
        self.uploads.append({"id": upload_id, "stage": "send", "kwargs": kwargs})
        return {"id": upload_id}

    def _complete_upload(self, upload_id: str) -> dict[str, Any]:
        self.uploads.append({"id": upload_id, "stage": "complete"})
        return {"id": upload_id}


def _options(tmp_path: Path, **overrides: Any) -> PublishOptions:
    """构造发布参数（测试辅助）。"""
    values: dict[str, Any] = {
        "layout": load_layout(None),
        "database_id": "db_1",
        "stats_page_id": "stats_page",
        "map_path": tmp_path / "notion_map.json",
        "pace": Pace(interval=0, sleep=lambda _: None),
        "today": date(2025, 1, 5),
    }
    values.update(overrides)
    return PublishOptions(**values)


def _dataset(
    books: list[dict[str, Any]] | None = None,
    highlights: dict[str, list[dict[str, Any]]] | None = None,
    thoughts: dict[str, list[dict[str, Any]]] | None = None,
) -> dict[str, Any]:
    """构造 publish 需要的 dataset（测试辅助）。"""
    return {
        "books": books if books is not None else [make_book()],
        "highlightsByBook": highlights if highlights is not None else {"1001": [make_highlight()]},
        "thoughtsByBook": thoughts if thoughts is not None else {"1001": [make_thought()]},
    }


def test_publish_books_creates_page_and_saves_map(tmp_path: Path) -> None:
    """首次发布会创建页面（属性/封面/正文）并把 pageId 写进 map。"""
    client = FakeClient()
    options = _options(tmp_path)
    state: dict[str, Any] = {}

    counters = publish_books(client, _dataset(), options, state)

    assert counters == {"created": 1, "updated": 0, "skipped": 0, "failed": 0}
    created = client.pages_created[0]
    assert created["parent"] == {"database_id": "db_1"}
    assert created["cover"] == {
        "type": "external",
        "external": {"url": "https://example.com/cover.jpg"},
    }
    assert [child["type"] for child in created["children"]] == [
        "paragraph",
        "table_of_contents",
        "heading_2",
        "callout",
    ]
    assert state["1001"]["pageId"] == "page_1"
    saved = json.loads(options.map_path.read_text(encoding="utf-8"))
    assert saved["1001"]["pageId"] == "page_1"


def test_publish_books_creates_page_for_book_without_notes(tmp_path: Path) -> None:
    """无笔记的书也能发布：页面正文只有摘要，没有章节 toggle。"""
    client = FakeClient()
    options = _options(tmp_path)
    dataset = _dataset(
        books=[make_book(book_id="2002", title="无笔记的书", has_notes=False, reading_progress=None)],
        highlights={},
        thoughts={},
    )

    counters = publish_books(client, dataset, options, {})

    assert counters["created"] == 1
    created = client.pages_created[0]
    assert [child["type"] for child in created["children"]] == ["paragraph"]


def test_publish_books_skips_unchanged(tmp_path: Path) -> None:
    """内容没变时跳过，不产生任何 Notion 调用。"""
    client = FakeClient()
    options = _options(tmp_path)
    state: dict[str, Any] = {}
    publish_books(client, _dataset(), options, state)

    counters = publish_books(client, _dataset(), options, state)

    assert counters == {"created": 0, "updated": 0, "skipped": 1, "failed": 0}
    assert len(client.pages_created) == 1
    assert client.pages_updated == []


def test_publish_books_updates_properties_only_when_blocks_unchanged(tmp_path: Path) -> None:
    """只有 lastNoteTime 变了（blocks 没变）时只更新属性，不重建正文。"""
    client = FakeClient()
    options = _options(tmp_path)
    state: dict[str, Any] = {}
    publish_books(client, _dataset(), options, state)
    client.page_children["page_1"] = [{"id": "old_block"}]

    changed = _dataset(books=[make_book(last_note_time="2024-01-01 00:00")])
    counters = publish_books(client, changed, options, state)

    assert counters["updated"] == 1
    update_kwargs = client.pages_updated[0][1]
    date_property = update_kwargs["properties"][options.layout["properties"]["lastNoteTime"]]
    assert date_property == {"date": {"start": "2024-01-01T00:00:00+08:00"}}
    assert client.blocks_deleted == []
    assert client.blocks_appended == []


def test_publish_books_rebuilds_children_when_blocks_change(tmp_path: Path) -> None:
    """划线变化时清空旧 block 并写入新内容。"""
    client = FakeClient()
    options = _options(tmp_path)
    state: dict[str, Any] = {}
    publish_books(client, _dataset(), options, state)
    client.page_children["page_1"] = [{"id": "old_block"}]
    changed = _dataset(
        highlights={
            "1001": [
                make_highlight(),
                make_highlight(bookmark_id="h_2", mark_text="第二条划线", text_range="11-20"),
            ]
        }
    )

    counters = publish_books(client, changed, options, state)

    assert counters["updated"] == 1
    assert client.blocks_deleted == ["old_block"]
    assert client.blocks_appended[0][0] == "page_1"


def test_publish_books_filters_by_only_books(tmp_path: Path) -> None:
    """--book 只发布匹配的书。"""
    client = FakeClient()
    options = _options(tmp_path, only_books=["2002"])
    dataset = _dataset(
        books=[make_book(book_id="1001"), make_book(book_id="2002", title="另一本书")],
        highlights={"2002": [make_highlight(book_id="2002")]},
        thoughts={},
    )

    counters = publish_books(client, dataset, options, {})

    assert counters["created"] == 1
    title = client.pages_created[0]["properties"][options.layout["properties"]["title"]]
    assert title["title"][0]["text"]["content"] == "另一本书"


def test_publish_books_respects_limit(tmp_path: Path) -> None:
    """--limit 限制本次发布的书籍数。"""
    client = FakeClient()
    options = _options(tmp_path, limit=1)
    dataset = _dataset(
        books=[make_book(book_id="1001"), make_book(book_id="2002", title="另一本书")],
        thoughts={},
    )

    counters = publish_books(client, dataset, options, {})

    assert counters["created"] == 1
    assert len(client.pages_created) == 1


def test_publish_books_prints_progress_index(tmp_path: Path, capsys: Any) -> None:
    """发布日志带 (当前/总数)，方便看跑到哪了。"""
    client = FakeClient()
    options = _options(tmp_path)
    dataset = _dataset(
        books=[make_book(book_id="1001"), make_book(book_id="2002", title="另一本书")],
        thoughts={},
    )

    publish_books(client, dataset, options, {})

    output = capsys.readouterr().out
    assert "(1/2)" in output
    assert "(2/2)" in output
    assert "已用" in output


def test_publish_books_dry_run_does_not_call_notion(tmp_path: Path) -> None:
    """--dry-run 不发请求、不写状态文件。"""
    options = _options(tmp_path, dry_run=True)
    state: dict[str, Any] = {}

    counters = publish_books(None, _dataset(), options, state)

    assert counters["created"] == 1
    assert state == {}
    assert not options.map_path.exists()


def test_publish_books_continues_after_notion_error(tmp_path: Path) -> None:
    """单本失败不会中断其它书的发布。"""
    client = FakeClient()
    client.fail_next_create = True
    options = _options(tmp_path)
    dataset = _dataset(
        books=[make_book(book_id="1001"), make_book(book_id="2002", title="另一本书")],
        thoughts={},
    )

    counters = publish_books(client, dataset, options, {})

    assert counters["failed"] == 1
    assert counters["created"] == 1


def test_publish_stats_uploads_heatmap_and_updates_page(tmp_path: Path) -> None:
    """统计页：上传 PNG 热力图 → 渲染 blocks → 写入页面状态。"""
    client = FakeClient()
    options = _options(tmp_path)
    state: dict[str, Any] = {}

    result = publish_stats(client, _dataset(), make_stats(), options, state)

    assert result == "updated"
    assert [item["stage"] for item in client.uploads] == ["create", "send"]
    sent_file = client.uploads[1]["kwargs"]["file"]
    assert sent_file[0] == "reading-heatmap.png"
    assert sent_file[1].startswith(b"\x89PNG")
    assert state["_stats"]["pageId"] == "stats_page"
    assert state["_heatmap"]["heatmapUploadId"] == "upload_1"
    appended_blocks = client.blocks_appended[0][1]
    images = [block for block in appended_blocks if block["type"] == "image"]
    assert images == [image_block("upload_1")]


def test_publish_stats_skips_when_unchanged(tmp_path: Path) -> None:
    """统计没变时跳过，不重复上传图片或重写页面。"""
    client = FakeClient()
    options = _options(tmp_path)
    state: dict[str, Any] = {}
    publish_stats(client, _dataset(), make_stats(), options, state)
    uploads_before = len(client.uploads)
    appends_before = len(client.blocks_appended)

    result = publish_stats(client, _dataset(), make_stats(), options, state)

    assert result == "skipped"
    assert len(client.uploads) == uploads_before
    assert len(client.blocks_appended) == appends_before


def test_publish_stats_disabled_without_page_id(tmp_path: Path) -> None:
    """没有 statsPageId 时跳过统计页。"""
    options = _options(tmp_path, stats_page_id="")

    assert publish_stats(None, _dataset(), make_stats(), options, {}) == "disabled"


def test_publish_bookshelf_creates_blocks_and_records_ids(tmp_path: Path) -> None:
    """首次发布书架页：上传热力图 → 追加 4 个 block → 记下 block id 供以后原地更新。"""
    client = FakeClient()
    options = _options(tmp_path, bookshelf_page_id="shelf_page")
    state: dict[str, Any] = {}

    result = publish_bookshelf(client, _dataset(), make_stats(), options, state)

    assert result == "updated"
    appended = client.blocks_appended[0][1]
    assert [block["type"] for block in appended] == [
        "image",
        "paragraph",
        "heading_2",
        "paragraph",
    ]
    assert [item["stage"] for item in client.uploads] == ["create", "send"]
    assert state["_bookshelf"]["pageId"] == "shelf_page"
    assert state["_bookshelf"]["blockIds"] == [
        "block_1",
        "block_2",
        "block_3",
        "block_4",
    ]


def test_publish_bookshelf_updates_in_place_and_keeps_user_blocks(tmp_path: Path) -> None:
    """内容变化时原地更新自己的 block，不删用户手动插的 linked view。"""
    client = FakeClient()
    options = _options(tmp_path, bookshelf_page_id="shelf_page")
    state: dict[str, Any] = {}
    publish_bookshelf(client, _dataset(), make_stats(), options, state)
    block_ids = state["_bookshelf"]["blockIds"]
    client.page_children["shelf_page"] = [
        *({"id": block_id} for block_id in block_ids),
        {"id": "user_linked_view"},
    ]
    client.blocks_appended.clear()
    client.blocks_updated.clear()

    changed = _dataset(books=[make_book(), make_book(book_id="2002", title="新书")])
    result = publish_bookshelf(client, changed, make_stats(), options, state)

    assert result == "updated"
    assert client.blocks_deleted == []
    assert client.blocks_appended == []
    assert [block_id for block_id, _ in client.blocks_updated] == block_ids


def test_publish_bookshelf_skips_when_unchanged(tmp_path: Path) -> None:
    """热力图和概览都没变时跳过，不重复上传也不重写 block。"""
    client = FakeClient()
    options = _options(tmp_path, bookshelf_page_id="shelf_page")
    state: dict[str, Any] = {}
    publish_bookshelf(client, _dataset(), make_stats(), options, state)
    uploads_before = len(client.uploads)
    updates_before = len(client.blocks_updated)

    result = publish_bookshelf(client, _dataset(), make_stats(), options, state)

    assert result == "skipped"
    assert len(client.uploads) == uploads_before
    assert len(client.blocks_updated) == updates_before


def test_publish_bookshelf_disabled_without_page_id(tmp_path: Path) -> None:
    """没有 bookshelfPageId 时跳过书架页。"""
    options = _options(tmp_path, bookshelf_page_id="")

    assert publish_bookshelf(None, _dataset(), make_stats(), options, {}) == "disabled"


def test_publish_stats_and_bookshelf_share_one_heatmap_upload(tmp_path: Path) -> None:
    """统计页和书架页共用同一张热力图：第二次不再重复上传。"""
    client = FakeClient()
    options = _options(tmp_path, bookshelf_page_id="shelf_page")
    state: dict[str, Any] = {}

    publish_stats(client, _dataset(), make_stats(), options, state)
    publish_bookshelf(client, _dataset(), make_stats(), options, state)

    assert [item["stage"] for item in client.uploads] == ["create", "send"]


def test_ensure_database_schema_adds_missing_and_fixes_types(tmp_path: Path) -> None:
    """发布前会补缺列 + 修正列类型（否则写属性会报 property does not exist）。"""
    layout = load_layout(None)
    names = layout["properties"]

    class FakeSchemaClient:
        def __init__(self) -> None:
            wanted = {
                name: {"type": tool, tool: config}
                for name, schema in database_properties(layout).items()
                for tool, config in schema.items()
            }
            wanted.pop(names["readTime"])  # 模拟新列还没建
            wanted[names["year"]] = {"type": "number", "number": {}}  # 模拟旧的 number 年份列
            self.properties = wanted
            self.patches: list[dict[str, Any]] = []
            self.databases = types.SimpleNamespace(retrieve=self._retrieve)

        def _retrieve(self, database_id: str) -> dict[str, Any]:
            return {"id": database_id, "properties": self.properties}

        def request(
            self, path: str, method: str, body: dict[str, Any] | None = None
        ) -> dict[str, Any]:
            payload = body or {}
            self.patches.append(payload)
            # 真实 Notion 会把新列写进 schema 并带上 type 字段
            for name, schema in (payload.get("properties") or {}).items():
                self.properties[name] = {"type": next(iter(schema.keys()))}
            return {}

    client = FakeSchemaClient()

    added, fixed = ensure_database_schema(client, "db_1", layout)

    assert added == [names["readTime"]]
    assert fixed == [names["year"]]


def test_sync_year_options_writes_years_descending(tmp_path: Path) -> None:
    """年份 select 选项按倒序写回数据库（决定 Notion 分组顺序）。"""
    client = FakeClient()
    options = _options(tmp_path)
    state: dict[str, Any] = {}
    dataset = _dataset(
        books=[
            make_book(book_id="1", last_read_time="2024-05-01 10:00"),
            make_book(book_id="2", last_read_time="2026-01-02 10:00"),
            make_book(book_id="3", last_read_time="2025-03-03 10:00"),
        ]
    )

    names = sync_year_options(client, dataset, options, state)

    assert names == ["① 2026 · 1 本", "② 2025 · 1 本", "③ 2024 · 1 本"]
    path, method, body = client.requests[0]
    assert (path, method) == ("databases/db_1", "PATCH")
    year_property = options.layout["properties"]["year"]
    assert body["properties"][year_property] == {
        "select": {
            "options": [
                {"name": "① 2026 · 1 本"},
                {"name": "② 2025 · 1 本"},
                {"name": "③ 2024 · 1 本"},
            ]
        }
    }


def test_sync_year_options_keeps_existing_option_ids(tmp_path: Path) -> None:
    """重排时回传已有选项的 id/颜色（不带 id Notion 不会真的重排）。"""
    client = FakeClient()
    options = _options(tmp_path)
    year_property = options.layout["properties"]["year"]
    client.database_properties = {
        year_property: {
            "type": "select",
            "select": {
                "options": [
                    {"id": "opt_2025", "name": "② 2025 · 1 本", "color": "blue"},
                    {"id": "opt_2026", "name": "① 2026 · 1 本", "color": "green"},
                ]
            },
        }
    }
    dataset = _dataset(
        books=[
            make_book(book_id="1", last_read_time="2025-03-03 10:00"),
            make_book(book_id="2", last_read_time="2026-01-02 10:00"),
        ]
    )

    sync_year_options(client, dataset, options, {})

    _, _, body = client.requests[0]
    sent = body["properties"][year_property]["select"]["options"]
    assert sent == [
        {"id": "opt_2026", "name": "① 2026 · 1 本", "color": "green"},
        {"id": "opt_2025", "name": "② 2025 · 1 本", "color": "blue"},
    ]


def test_sync_year_options_warns_when_order_not_saved(tmp_path: Path) -> None:
    """Notion 没按新顺序保存时，不记状态（下次会重试）并提示手动拖一次。"""
    client = FakeClient()
    options = _options(tmp_path)
    year_property = options.layout["properties"]["year"]
    client.database_properties = {
        year_property: {
            "type": "select",
            "select": {
                "options": [
                    {"id": "opt_2025", "name": "② 2025 · 1 本"},
                    {"id": "opt_2026", "name": "① 2026 · 1 本"},
                ]
            },
        }
    }
    dataset = _dataset(
        books=[
            make_book(book_id="1", last_read_time="2025-03-03 10:00"),
            make_book(book_id="2", last_read_time="2026-01-02 10:00"),
        ]
    )
    state: dict[str, Any] = {}

    assert sync_year_options(client, dataset, options, state) == []
    assert "_yearOptions" not in state


def test_sync_year_options_skips_when_unchanged(tmp_path: Path) -> None:
    """选项顺序没变时不再发 PATCH。"""
    client = FakeClient()
    options = _options(tmp_path)
    state: dict[str, Any] = {}
    dataset = _dataset(books=[make_book(book_id="1", last_read_time="2025-03-03 10:00")])
    sync_year_options(client, dataset, options, state)
    client.requests.clear()

    assert sync_year_options(client, dataset, options, state) == []
    assert client.requests == []


def test_sync_year_options_adds_other_year_option(tmp_path: Path) -> None:
    """没有年份的书归到「其他年份 · N 本」选项（Notion 就不会显示空分组）。"""
    client = FakeClient()
    options = _options(tmp_path)
    year_property = options.layout["properties"]["year"]
    dataset = _dataset(
        books=[make_book(book_id="1", last_read_time=None, last_note_time=None)]
    )

    names = sync_year_options(client, dataset, options, {})

    assert names == ["① 其他年份 · 1 本"]
    _, _, body = client.requests[0]
    assert body["properties"][year_property] == {
        "select": {"options": [{"name": "① 其他年份 · 1 本"}]}
    }


def test_sync_year_options_skips_when_dataset_empty(tmp_path: Path) -> None:
    """数据集里没有任何书时不发请求。"""
    client = FakeClient()
    options = _options(tmp_path)

    assert sync_year_options(client, _dataset(books=[]), options, {}) == []
    assert client.requests == []


def test_load_dataset_groups_by_book_id(tmp_path: Path) -> None:
    """books/highlights/thoughts 读取后按 bookId 归组。"""
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    payloads = {
        "books.json": [make_book()],
        "highlights.json": [make_highlight(), make_highlight(bookmark_id="h_2")],
        "thoughts.json": [make_thought()],
    }
    for name, payload in payloads.items():
        (data_dir / name).write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")

    dataset = load_dataset(data_dir)

    assert dataset is not None
    assert len(dataset["books"]) == 1
    assert len(dataset["highlightsByBook"]["1001"]) == 2
    assert len(dataset["thoughtsByBook"]["1001"]) == 1


def test_load_dataset_returns_none_when_files_missing(tmp_path: Path) -> None:
    """data 文件缺失时返回 None。"""
    assert load_dataset(tmp_path / "empty") is None
