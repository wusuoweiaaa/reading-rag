"""JSON 读写工具：原子写入 + 容错读取。"""

import json
from pathlib import Path
from typing import Any


def write_json_atomic(path: Path, data: Any, *, indent: int = 2) -> None:
    """原子写入 JSON 文件。

    先写同目录临时文件再替换目标文件，避免其他读者读到半截文件。

    Args:
        path: 目标文件路径。
        data: 要序列化的数据。
        indent: 缩进空格数。
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    temp_path = path.with_name(f"{path.name}.tmp")
    with temp_path.open("w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=indent)
    temp_path.replace(path)


def read_json(path: Path) -> Any | None:
    """读取 JSON 文件，不存在或解析失败时返回 None。

    Args:
        path: 要读取的文件路径。

    Returns:
        解析后的数据；文件不存在或不是合法 JSON 时返回 None。
    """
    try:
        with path.open(encoding="utf-8") as f:
            return json.load(f)
    except (OSError, json.JSONDecodeError):
        return None
