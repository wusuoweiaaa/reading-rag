import json
import sys

with open("notes.json", encoding="utf-8") as f:
    notes = json.load(f)

# 命令行传关键词
if len(sys.argv) < 2:
    print("用法: python search_notes.py 关键词")
    sys.exit()

keyword = " ".join(sys.argv[1:])
matches = [n for n in notes if keyword in n["text"]]

print(f"🔍 找到 {len(matches)} 条包含「{keyword}」的笔记:\n")
for n in matches:
    # 打印 id、书名、文本前60字,方便你判断
    text_preview = n["text"].replace("\n", " ")[:60]
    print(f"id: {n['id']}")
    print(f"   《{n['book']}》: {text_preview}...")
    print()
