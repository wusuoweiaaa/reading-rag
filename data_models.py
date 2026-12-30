"""规范化数据模型（Pydantic v2）：books / highlights / thoughts / stats / meta。

normalize.py 在写盘前用这些模型校验，保证给 Notion 等下游消费者的数据契约稳定。
字段名沿用微信读书接口的 camelCase，方便和原始数据对照。
"""

from typing import Any

from pydantic import BaseModel, Field

SCHEMA_VERSION = 1


class Book(BaseModel):
    """一本书的规范化信息。

    有笔记的书来自 /user/notebooks（hasNotes=True）；没有笔记的书来自书架（hasNotes=False），
    两条来源按 bookId 合并，有笔记的数据优先。
    """

    bookId: str = Field(..., description="微信读书书籍 ID")
    title: str = Field(..., description="书名")
    author: str = Field("", description="作者")
    translator: str = Field("", description="译者")
    cover: str = Field("", description="封面图片 URL")
    categories: list[str] = Field(default_factory=list, description="分类名称列表")
    publishTime: str | None = Field(None, description="出版时间")
    readingProgress: int | None = Field(
        None, description="阅读进度百分比 0-100；无笔记且未补进度时为 None（未知）"
    )
    markedStatus: int = Field(
        0, description="笔记本概览里的原始 markedStatus（取值 1-4，含义不可靠）"
    )
    noteCount: int = Field(0, description="划线条数（笔记本概览口径）")
    reviewCount: int = Field(0, description="想法/点评条数（笔记本概览口径）")
    bookmarkCount: int = Field(0, description="书签数（导出口径不含书签内容）")
    sort: int = Field(0, description="最近笔记时间（Unix 时间戳）")
    lastNoteTime: str | None = Field(None, description="最近笔记时间（北京时间 YYYY-MM-DD HH:MM）")
    hasNotes: bool = Field(True, description="是否有阅读笔记（划线或想法）")
    inShelf: bool = Field(False, description="是否在书架里")
    finishReading: int | None = Field(
        None, description="书架口径是否读完：1=读完，0=未读完，None=不在书架/未知"
    )
    readUpdateTime: int | None = Field(
        None, description="最近阅读时间（Unix 时间戳，书架口径）"
    )
    lastReadTime: str | None = Field(
        None, description="最近阅读时间（北京时间 YYYY-MM-DD HH:MM）"
    )
    readSeconds: int | None = Field(
        None, description="单本累计阅读秒数（/book/readinfo 的 readingTime）；未拓取时为 None"
    )
    readDays: int | None = Field(
        None, description="单本阅读天数（/book/readinfo 的 totalReadDay）；未拓取时为 None"
    )
    readStartTime: str | None = Field(
        None, description="开始阅读时间（北京时间 YYYY-MM-DD HH:MM，来自 readinfo 的 beginReadingDate）"
    )
    intro: str | None = Field(None, description="书籍简介（/book/info 的 intro）；未拓取时为 None")
    rating: float | None = Field(
        None, description="综合评分 0-10（/book/info 的 newRating ÷ 100，例如 951 → 9.51）"
    )
    myRating: float | None = Field(
        None,
        description="我的评分 0-10（/review/list/mine 里书评的 star × 2）；未评分时为 None",
    )
    highlightCount: int = Field(0, description="本地实际导出的划线条数")
    thoughtCount: int = Field(0, description="本地实际导出的想法条数")
    chapterCount: int = Field(0, description="本地实际导出的章节数")
    hasChapters: bool = Field(False, description="原始数据是否带章节列表（book_chapters）")


class Highlight(BaseModel):
    """一条划线。"""

    bookmarkId: str = Field(..., description="划线唯一 ID")
    bookId: str = Field(..., description="所属书籍 ID")
    book: str = Field(..., description="书名（便于直接展示）")
    chapterUid: int | None = Field(None, description="章节 UID")
    chapterIdx: int | None = Field(None, description="章节序号（用于排序）")
    chapterTitle: str | None = Field(None, description="章节标题")
    markText: str = Field(..., description="划线原文")
    range: str = Field("", description="划线位置范围")
    colorStyle: int | None = Field(None, description="划线颜色样式")
    createTime: int | None = Field(None, description="创建时间（Unix 时间戳）")
    createdAt: str | None = Field(None, description="创建时间（北京时间 YYYY-MM-DD HH:MM）")


class Thought(BaseModel):
    """一条想法/点评（/review/list/mine 返回的 review）。"""

    reviewId: str = Field(..., description="想法唯一 ID")
    bookId: str = Field(..., description="所属书籍 ID")
    book: str = Field(..., description="书名")
    chapterUid: int | None = Field(None, description="章节 UID")
    chapterIdx: int | None = Field(None, description="章节序号（用于排序）")
    chapterTitle: str | None = Field(None, description="章节标题")
    content: str = Field("", description="我的想法正文")
    abstract: str = Field("", description="被划的原文")
    range: str = Field("", description="位置范围")
    type: int | None = Field(None, description="内容类型（1=划线想法等）")
    star: int | None = Field(None, description="评分 0-5，-1=无评分")
    isFinish: bool | int | None = Field(None, description="是否读完（书评时有值）")
    createTime: int | None = Field(None, description="创建时间（Unix 时间戳）")
    createdAt: str | None = Field(None, description="创建时间（北京时间 YYYY-MM-DD HH:MM）")


class ReadingStats(BaseModel):
    """归一化后的阅读统计。

    注意：所有时长字段的单位都是秒（保持接口原始口径），原始回包放在 overall/byYear/monthly 中。
    """

    generatedAt: str = Field(..., description="生成时间（北京时间 YYYY-MM-DD HH:MM:SS）")
    fetchedAt: int = Field(0, description="抓取时间（Unix 时间戳）")
    overall: dict[str, Any] = Field(
        default_factory=dict,
        description="overall 周期原始回包（totalReadTime/readDays/preferCategory 等，时长单位秒）",
    )
    monthly: dict[str, Any] | None = Field(None, description="当前月 monthly 原始回包")
    byYear: dict[str, dict[str, Any]] = Field(
        default_factory=dict, description="按年 annually 原始回包，key 为年份"
    )
    dailyReadSeconds: dict[str, int] = Field(
        default_factory=dict,
        description="每日阅读秒数（北京日期 YYYY-MM-DD → 秒），热力图数据源",
    )


class DataMeta(BaseModel):
    """data/ 目录的元信息。"""

    schemaVersion: int = Field(..., description="数据契约版本号")
    generatedAt: str = Field(..., description="生成时间（北京时间 YYYY-MM-DD HH:MM:SS）")
    counts: dict[str, int] = Field(..., description="各数据条数：books/highlights/thoughts/statsYears")
    sources: dict[str, str] = Field(..., description="数据来源（原始目录/统计文件）")
