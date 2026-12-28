"""data_models 的校验测试。"""

import pytest
from pydantic import ValidationError

from data_models import Highlight


def test_highlight_requires_mark_text() -> None:
    """缺少必填字段 markText 时校验失败。"""
    with pytest.raises(ValidationError):
        Highlight(bookmarkId="b_1", bookId="1001", book="测试书")
