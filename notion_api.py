"""Notion API 封装：固定 API 版本 + 分页/批量/文件上传 helper。

notion-client 3.x 默认使用 2025-09-03 版本（数据库拆成 data sources）；这里固定用
稳定的 2022-06-28 经典数据库 API，避免数据源迁移带来的复杂度。
"""

import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from notion_client import Client, helpers

NOTION_VERSION = "2022-06-28"
BLOCK_BATCH_SIZE = 100


def load_env(env_file: Path | None = None) -> None:
    """读取 .env（不覆盖已有的环境变量）。

    Args:
        env_file: 指定 .env 路径；None 表示本文件所在目录（仓库根目录）的 .env。
    """
    load_dotenv(env_file or Path(__file__).resolve().parent / ".env")


@dataclass
class Pace:
    """请求节奏：每次 API 调用后 sleep interval 秒，避免触发 Notion 限速。

    Args:
        interval: 两次调用之间的间隔（秒）。
        sleep: sleep 函数（测试时可替换成记录器）。
    """

    interval: float = 0.34
    sleep: Callable[[float], None] = time.sleep

    def wait(self) -> None:
        """等待到下一次调用。"""
        self.sleep(self.interval)


def make_client(token: str) -> Client:
    """创建 Notion 客户端（固定 2022-06-28 API 版本）。

    Args:
        token: Notion integration token。

    Returns:
        notion_client.Client 实例。
    """
    return Client(auth=token, notion_version=NOTION_VERSION)


def list_children(client: Client, block_id: str) -> list[dict[str, Any]]:
    """分页列出 page/block 下所有直接子 block。

    Args:
        client: Notion 客户端。
        block_id: page 或 block id。

    Returns:
        子 block 列表。
    """
    return helpers.collect_paginated_api(client.blocks.children.list, block_id=block_id)


def append_blocks(
    client: Client, block_id: str, blocks: list[dict[str, Any]], pace: Pace
) -> None:
    """分批（每批不超过 100 个）把 blocks 追加到 block_id 下。

    Args:
        client: Notion 客户端。
        block_id: page 或 block id。
        blocks: 要追加的 block 列表。
        pace: 请求节奏。
    """
    for start in range(0, len(blocks), BLOCK_BATCH_SIZE):
        batch = blocks[start : start + BLOCK_BATCH_SIZE]
        client.blocks.children.append(block_id=block_id, children=batch)
        pace.wait()


def replace_children(
    client: Client, page_id: str, blocks: list[dict[str, Any]], pace: Pace
) -> None:
    """清空页面的旧子 block，再写入新的 blocks。

    Args:
        client: Notion 客户端。
        page_id: 目标页面 id。
        blocks: 新的正文 blocks。
        pace: 请求节奏。
    """
    for child in list_children(client, page_id):
        client.blocks.delete(block_id=child["id"])
        pace.wait()
    append_blocks(client, page_id, blocks, pace)


def create_page_with_blocks(
    client: Client,
    database_id: str,
    page_payload: dict[str, Any],
    blocks: list[dict[str, Any]],
    pace: Pace,
) -> str:
    """在 database 里建页：创建时带前 100 个 block，其余分批 append。

    Args:
        client: Notion 客户端。
        database_id: 目标 database id。
        page_payload: 含 ``properties`` 以及可选 ``cover`` 的 dict。
        blocks: 页面正文 blocks。
        pace: 请求节奏。

    Returns:
        新建页面的 page id。
    """
    create_kwargs: dict[str, Any] = {
        "parent": {"database_id": database_id},
        "properties": page_payload["properties"],
    }
    if page_payload.get("cover"):
        create_kwargs["cover"] = page_payload["cover"]
    first_batch = blocks[:BLOCK_BATCH_SIZE]
    if first_batch:
        create_kwargs["children"] = first_batch
    page = client.pages.create(**create_kwargs)
    pace.wait()
    remaining = blocks[BLOCK_BATCH_SIZE:]
    if remaining:
        append_blocks(client, page["id"], remaining, pace)
    return page["id"]


def upload_png(client: Client, png: bytes, filename: str, pace: Pace) -> str:
    """上传 PNG 到 Notion file upload，返回可用于 image block 的 file upload id。

    单分片上传：send 之后状态就是 uploaded，不需要也不能再调 complete
    （complete 只用于分片上传，对已 uploaded 的 id 调用会 400）。

    Args:
        client: Notion 客户端。
        png: PNG 文件字节。
        filename: 上传时的文件名。
        pace: 请求节奏。

    Returns:
        file upload id。
    """
    upload = client.file_uploads.create(filename=filename, content_type="image/png")
    upload_id = upload["id"]
    pace.wait()
    client.file_uploads.send(upload_id, file=(filename, png, "image/png"))
    pace.wait()
    return upload_id
