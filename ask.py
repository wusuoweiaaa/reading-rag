import os
os.environ["HF_ENDPOINT"] = "https://hf-mirror.com"
os.environ["HF_HUB_OFFLINE"] = "1"        # 强制离线,只用本地缓存
os.environ["TRANSFORMERS_OFFLINE"] = "1"
import sys
from dotenv import load_dotenv
from sentence_transformers import SentenceTransformer
import chromadb
from openai import OpenAI
import time



load_dotenv()

CHROMA_PATH = "./chroma_db"
COLLECTION_NAME = "reading_notes"
MODEL_NAME = "BAAI/bge-small-zh-v1.5"
TOP_K = 5   # 检索回多少条

DEEPSEEK_API_KEY = os.getenv("DEEPSEEK_API_KEY")


def main():
    # 拿到用户问题(命令行参数,或交互输入)
    if len(sys.argv) > 1:
        question = " ".join(sys.argv[1:])
    else:
        question = input("请输入你的问题:").strip()
    if not question:
        print("没有输入问题")
        return
    # 加载模型前
    t0 = time.time()
    # 1. 加载模型,把问题也 embedding(同样 normalize)
    model = SentenceTransformer(MODEL_NAME)
    print(f"⏱️ 加载模型耗时 {time.time()-t0:.1f}s")
    q_emb = model.encode(
        [question], normalize_embeddings=True
    ).tolist()

    # ... 检索前
    t1 = time.time()
    # 2. 检索
    client = chromadb.PersistentClient(path=CHROMA_PATH)
    collection = client.get_collection(COLLECTION_NAME)
    results = collection.query(
        query_embeddings=q_emb,
        n_results=TOP_K
    )
    print(f"⏱️ 检索耗时 {time.time()-t1:.1f}s")

    docs = results["documents"][0]
    metas = results["metadatas"][0]

    if not docs:
        print("没检索到任何相关笔记")
        return

    # 3. 拼接上下文(把检索到的笔记 + 出处一起给大模型)
    context_parts = []
    print("\n🔍 检索到的相关笔记:")
    for i, (doc, meta) in enumerate(zip(docs, metas), 1):
        src = f"《{meta.get('book','')}》"
        if meta.get("chapter"):
            src += f" {meta['chapter']}"
        print(f"  [{i}] {src}: {doc[:50]}...")
        context_parts.append(f"[{src}] {doc}")
    context = "\n\n".join(context_parts)

    # 4. 调 DeepSeek
    client_ai = OpenAI(api_key=DEEPSEEK_API_KEY, base_url="https://api.deepseek.com")
    prompt = f"""你是我的私人读书助手。下面是从我的读书笔记里检索到的内容,请基于这些内容回答我的问题。如果笔记里没有相关信息,就如实说明。

我的问题:{question}

检索到的笔记:
{context}
"""
    print("\n💭 正在思考...\n")
    t2 = time.time()
    resp = client_ai.chat.completions.create(
        model="deepseek-chat",
        messages=[{"role": "user", "content": prompt}],
        stream=False
    )
    print("=" * 50)
    print(resp.choices[0].message.content)
    print("=" * 50)
    print(f"⏱️ DeepSeek 回答耗时 {time.time()-t2:.1f}s")


if __name__ == "__main__":
    main()
