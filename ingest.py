import json
from sentence_transformers import SentenceTransformer
import chromadb

# 加载中文嵌入模型。第一次运行会自动下载。
# bge-small 约 100MB,下载快、够用,适合第一周。想要更好效果换 BAAI/bge-large-zh-v1.5 或 BAAI/bge-m3。

embedder = SentenceTransformer('BAAI/bge-small-zh-v1.5')

with open("data/notes.json", encoding="utf-8") as f:
    notes = json.load(f)

texts = [n["text"] for n in notes]
print("读到的第一条正文：", repr(texts[0]))

# 把每条笔记变成一个向量。normalize=True 让向量长度归一,
# 这样之后比较"方向"就等价于余弦相似度。

embeddings = embedder.encode(texts, normalize_embeddings=True)

print(f"每条笔记被编码成{len(embeddings[0])}维向量")
# 1. 初始化持久化客户端，指定数据存储的本地目录路径
client = chromadb.PersistentClient(path="./chroma_db")

# 2. 使用 get_or_create_collection 获取/创建集合
try:
    client.delete_collection("notes")
except:
    pass
collection = client.get_or_create_collection(name="notes")

collection.add(
    ids=[f"note_{i}" for i in range(len(notes))],
    embeddings=embeddings,
    documents=texts,
    metadatas=[{"book": n["book"], "chapter": n.get("chapter", "")} for n in notes],
)

check = collection.get(include=["documents", "metadatas"])

print(f"已入库 {collection.count()}条笔记")

print("第一条存进去的正文：",check["documents"][0])