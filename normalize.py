# import json, glob, os

# # 找到《夜航西飞》的文件(文件名带 bookId,用通配)
# files = glob.glob("./weread_raw_json/夜航西飞*.json")
# if not files:
#     print("没找到,列出所有文件名看看:")
#     for f in glob.glob("./weread_raw_json/*.json")[:5]:
#         print(" ", os.path.basename(f))
# else:
#     with open(files[0], encoding="utf-8") as f:
#         data = json.load(f)

#     print("顶层字段:", list(data.keys()))

#     # 看一条划线长什么样
#     bookmarks = data.get("book_bookmarks", [])
#     print(f"\n划线共 {len(bookmarks)} 条。第一条的结构:")
#     if bookmarks:
#         print(json.dumps(bookmarks[0], ensure_ascii=False, indent=2))

#     # 看一条长笔记长什么样
#     notes = data.get("my_independent_notes", [])
#     print(f"\n长笔记共 {len(notes)} 条。第一条的结构:")
#     if notes:
#         print(json.dumps(notes[0], ensure_ascii=False, indent=2))

import os
import re
import json
import glob
from datetime import datetime, timezone, timedelta

RAW_DIR = "./weread_raw_json"
OUTPUT_FILE = "./notes.json"

# 北京时间
CST = timezone(timedelta(hours=8))


def ts_to_str(ts):
    """时间戳 → 可读字符串"""
    if not ts:
        return None
    try:
        return datetime.fromtimestamp(ts, CST).strftime("%Y-%m-%d %H:%M")
    except Exception:
        return None


def clean_text(s):
    """清理文本:去多余空白"""
    if not s:
        return ""
    s = re.sub(r"\s+", " ", s).strip()
    return s


def normalize():
    all_notes = []
    files = glob.glob(os.path.join(RAW_DIR, "*.json"))
    print(f"📂 找到 {len(files)} 个原始文件,开始规整...\n")

    # 按 bookId 去重:同一本书可能因历史命名规则残留多个文件,
    # 只保留规范命名(带 _bookId 后缀)且最新的一个,避免重复入库
    by_book = {}
    for fp in files:
        with open(fp, encoding="utf-8") as f:
            data = json.load(f)
        bid = str((data.get("book_meta") or {}).get("book", {}).get("bookId") or "")
        by_book.setdefault(bid or fp, []).append((fp, data))

    stat_bookmarks = 0
    stat_reviews = 0
    skipped = 0
    dup_files = 0

    for key, items in by_book.items():
        if len(items) > 1:
            items.sort(
                key=lambda x: (
                    os.path.splitext(os.path.basename(x[0]))[0].endswith(f"_{key}"),
                    os.path.getmtime(x[0]),
                ),
                reverse=True,
            )
            dup_files += len(items) - 1
        fp, data = items[0]

        # 从 book_meta 取书名作者(更可靠)
        meta = data.get("book_meta", {}).get("book", {})
        book_title = meta.get("title", "未知书名")
        book_author = meta.get("author", "")

        # ---- 1. 划线 ----
        for bm in data.get("book_bookmarks", []):
            text = clean_text(bm.get("markText", ""))
            if not text:
                skipped += 1
                continue
            all_notes.append({
                "id": bm.get("bookmarkId", ""),
                "text": text,                       # ← 只有这个字段会被向量化
                "type": "划线",
                "book": book_title,
                "author": book_author,
                "chapter": str(bm.get("chapterUid", "")),  # 划线只有章节号
                "created_at": ts_to_str(bm.get("createTime"))
            })
            stat_bookmarks += 1

        # ---- 2. 长笔记(想法)----
        for item in data.get("my_independent_notes", []):
            review = item.get("review", {})
            my_thought = clean_text(review.get("content", ""))   # 我写的
            original = clean_text(review.get("abstract", ""))    # 被划的原文

            # 拼接策略:有原文就 "想法 + 原文",让短想法也有上下文
            if my_thought and original:
                text = f"【我的想法】{my_thought}\n【原文】{original}"
            elif my_thought:
                text = my_thought
            elif original:
                text = original
            else:
                skipped += 1
                continue

            all_notes.append({
                "id": review.get("reviewId", ""),
                "text": text,
                "type": "笔记",
                "book": book_title,
                "author": book_author,
                "chapter": review.get("chapterName", ""),   # 长笔记有章节名!
                "created_at": ts_to_str(review.get("createTime"))
            })
            stat_reviews += 1

    # ---- 去重(同一条可能因重复书出现两次)----
    seen = set()
    unique_notes = []
    for note in all_notes:
        key = note["id"]
        if key and key in seen:
            continue
        seen.add(key)
        unique_notes.append(note)
    deduped = len(all_notes) - len(unique_notes)

    # ---- 保存 ----
    with open(OUTPUT_FILE, "w", encoding="utf-8") as f:
        json.dump(unique_notes, f, ensure_ascii=False, indent=2)

    print(f"✅ 规整完成!")
    print(f"   划线: {stat_bookmarks} 条")
    print(f"   笔记: {stat_reviews} 条")
    print(f"   跳过(空文本): {skipped} 条")
    print(f"   重复文件(已忽略): {dup_files} 个")
    print(f"   去重: {deduped} 条")
    print(f"   最终: {len(unique_notes)} 条 → {OUTPUT_FILE}")


if __name__ == "__main__":
    normalize()