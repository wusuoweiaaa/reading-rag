"""notion_api 的单元测试（用假客户端，不联网）。"""

import os
import types
from pathlib import Path
from typing import Any

from notion_api import (
    Pace,
    append_blocks,
    create_page_with_blocks,
    list_children,
    load_env,
    replace_children,
    update_blocks,
    upload_png,
)


class FakeChildrenApi:
    """假 blocks.children 子资源。"""

    def __init__(self) -> None:
        self.appended: list[tuple[str, list[dict[str, Any]]]] = []
        self.children: dict[str, list[dict[str, Any]]] = {}

    def append(self, block_id: str, children: list[dict[str, Any]]) -> dict[str, Any]:
        self.appended.append((block_id, children))
        return {"results": []}

    def list(self, block_id: str, start_cursor: str | None = None) -> dict[str, Any]:
        return {
            "results": self.children.get(block_id, []),
            "has_more": False,
            "next_cursor": None,
        }


class FakeClient:
    """记录调用的假 Notion 客户端。"""

    def __init__(self) -> None:
        self.children_api = FakeChildrenApi()
        self.deleted: list[str] = []
        self.updated: list[tuple[str, dict[str, Any]]] = []
        self.pages_created: list[dict[str, Any]] = []
        self.uploads: list[dict[str, Any]] = []
        self.blocks = types.SimpleNamespace(
            children=self.children_api, delete=self._delete_block, update=self._update_block
        )
        self.pages = types.SimpleNamespace(create=self._create_page)
        self.file_uploads = types.SimpleNamespace(
            create=self._upload_create,
            send=self._upload_send,
            complete=self._upload_complete,
        )

    def _delete_block(self, block_id: str) -> dict[str, Any]:
        self.deleted.append(block_id)
        return {"id": block_id}

    def _update_block(self, block_id: str, **kwargs: Any) -> dict[str, Any]:
        self.updated.append((block_id, kwargs))
        return {"id": block_id}

    def _create_page(self, **kwargs: Any) -> dict[str, Any]:
        self.pages_created.append(kwargs)
        return {"id": "page_1"}

    def _upload_create(self, **kwargs: Any) -> dict[str, Any]:
        self.uploads.append({"stage": "create", "kwargs": kwargs})
        return {"id": "upload_1"}

    def _upload_send(self, upload_id: str, **kwargs: Any) -> dict[str, Any]:
        self.uploads.append({"stage": "send", "id": upload_id, "kwargs": kwargs})
        return {"id": upload_id}

    def _upload_complete(self, upload_id: str) -> dict[str, Any]:
        self.uploads.append({"stage": "complete", "id": upload_id})
        return {"id": upload_id}


def _peaceful_pace() -> tuple[Pace, list[float]]:
    """不真正 sleep 的 Pace，返回 sleep 记录。"""
    sleeps: list[float] = []
    return Pace(interval=0, sleep=sleeps.append), sleeps


def test_append_blocks_splits_into_batches_of_100() -> None:
    """超过 100 个 block 时分批 append。"""
    client = FakeClient()
    pace, _ = _peaceful_pace()
    blocks = [{"i": index} for index in range(250)]

    append_blocks(client, "page_1", blocks, pace)

    batch_sizes = [len(batch) for _, batch in client.children_api.appended]
    assert batch_sizes == [100, 100, 50]


def test_list_children_collects_results() -> None:
    """list_children 返回页面下的子 block。"""
    client = FakeClient()
    client.children_api.children["page_1"] = [{"id": "a"}, {"id": "b"}]

    children = list_children(client, "page_1")

    assert [child["id"] for child in children] == ["a", "b"]


def test_replace_children_deletes_then_appends() -> None:
    """replace_children 先删旧 block，再写新 block。"""
    client = FakeClient()
    pace, _ = _peaceful_pace()
    client.children_api.children["page_1"] = [{"id": "old_1"}, {"id": "old_2"}]

    replace_children(client, "page_1", [{"object": "block"}], pace)

    assert client.deleted == ["old_1", "old_2"]
    assert client.children_api.appended == [("page_1", [{"object": "block"}])]


def test_create_page_with_blocks_batches_remaining_children() -> None:
    """创建页面时带前 100 个 block，其余追加。"""
    client = FakeClient()
    pace, _ = _peaceful_pace()
    blocks = [{"i": index} for index in range(250)]

    page_id = create_page_with_blocks(
        client, "db_1", {"properties": {"书名": {}}}, blocks, pace
    )

    assert page_id == "page_1"
    created = client.pages_created[0]
    assert created["parent"] == {"database_id": "db_1"}
    assert len(created["children"]) == 100
    assert [len(batch) for _, batch in client.children_api.appended] == [100, 50]


def test_create_page_with_blocks_passes_cover_when_present() -> None:
    """有封面时传给 Notion，没有时不传。"""
    client = FakeClient()
    pace, _ = _peaceful_pace()
    cover = {"type": "external", "external": {"url": "https://example.com/c.jpg"}}

    create_page_with_blocks(client, "db_1", {"properties": {}, "cover": cover}, [], pace)
    create_page_with_blocks(client, "db_1", {"properties": {}, "cover": None}, [], pace)

    assert client.pages_created[0]["cover"] == cover
    assert "cover" not in client.pages_created[1]


def test_load_env_reads_dotenv_file(tmp_path: Path, monkeypatch: Any) -> None:
    """load_env 能把 .env 里的 NOTION_TOKEN 读进环境变量。"""
    monkeypatch.delenv("NOTION_TOKEN", raising=False)
    env_file = tmp_path / ".env"
    env_file.write_text("NOTION_TOKEN=dummy-token\n", encoding="utf-8")

    load_env(env_file)

    assert os.environ.get("NOTION_TOKEN") == "dummy-token"


def test_update_blocks_strips_type_discriminator() -> None:
    """更新 image 块时不能带 "type": "file_upload"（Notion 会报校验错误）。"""
    client = FakeClient()
    pace, _ = _peaceful_pace()
    blocks = [
        {
            "object": "block",
            "type": "image",
            "image": {"type": "file_upload", "file_upload": {"id": "upload_1"}},
        },
        {
            "object": "block",
            "type": "paragraph",
            "paragraph": {"rich_text": [{"type": "text", "text": {"content": "x"}}]},
        },
    ]

    update_blocks(client, ["blk_1", "blk_2"], blocks, pace)

    image_call = client.updated[0]
    assert image_call[0] == "blk_1"
    assert image_call[1] == {"image": {"file_upload": {"id": "upload_1"}}}
    paragraph_call = client.updated[1]
    assert paragraph_call[1]["paragraph"]["rich_text"][0]["text"]["content"] == "x"


def test_upload_png_runs_create_and_send_only() -> None:
    """单分片上传只需 create → send；send 后状态已是 uploaded，不能再调 complete。"""
    client = FakeClient()
    pace, _ = _peaceful_pace()

    upload_id = upload_png(client, b"\x89PNG....", "heatmap.png", pace)

    assert upload_id == "upload_1"
    assert [item["stage"] for item in client.uploads] == ["create", "send"]
    assert client.uploads[1]["kwargs"]["file"] == ("heatmap.png", b"\x89PNG....", "image/png")
