"""jsonio 的单元测试。"""

import json
from pathlib import Path

from jsonio import read_json, write_json_atomic


def test_write_json_atomic_writes_valid_json_without_tmp_leftover(tmp_path: Path) -> None:
    """原子写会创建父目录、写合法 json，且不留下 .tmp 文件。"""
    target = tmp_path / "sub" / "a.json"

    write_json_atomic(target, {"书名": "测试"}, indent=2)

    assert json.loads(target.read_text(encoding="utf-8")) == {"书名": "测试"}
    assert not list(target.parent.glob("*.tmp"))


def test_read_json_returns_none_for_missing_file(tmp_path: Path) -> None:
    """文件不存在时返回 None。"""
    assert read_json(tmp_path / "missing.json") is None


def test_read_json_returns_none_for_invalid_json(tmp_path: Path) -> None:
    """不是合法 json 时返回 None。"""
    bad = tmp_path / "bad.json"
    bad.write_text("{not json", encoding="utf-8")
    assert read_json(bad) is None
