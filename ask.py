from sentence_transformers import SentenceTransformer
import chromadb
from openai import OpenAI
from dotenv import load_dotenv
import os
print("找到 .env 了吗:", load_dotenv())                 # True = 找到了
print("key 读进来了吗:", "DEEPSEEK_API_KEY" in os.environ)

embedder = SentenceTransformer('BAAI/bge-small-zh-v1.5')
client = chromadb.PersistentClient(path="./chroma_db")
collection = client.get_collection("notes")

def retrieve(question: str, k: int = 3):
    # 把问题也变成向量（必须用同一个模型）
    q_embedder = embedder.encode([question], normalize_embeddings=True).tolist()
    res = collection.query(query_embeddings=q_embedder, n_results=k)
    return res["documents"][0], res["metadatas"][0]


llm = OpenAI(
    api_key=os.environ["DEEPSEEK_API_KEY"],
    base_url="https://api.deepseek.com",
)


def ask(question: str, k: int = 3):
    chunk, sources = retrieve(question, k)

    # 增强(Augmented):把检索到的笔记拼成上下文,塞进 prompt
    context = "\n\n".join(
        f"[{s['book']} · {s['chapter']}] {c}" for c, s in zip(chunk, sources)
    )

    print("=== 实际检索到、喂给 LLM 的内容 ===")
    print(context)
    print("===================================\n")

    prompt  = f"""
    请只根据下面的笔记片段回答问题。
如果笔记里没有相关内容,就直接说"笔记里没有提到",不要编造。

笔记片段:
{context}

问题:{question}
"""

    # 生成(Generation):交给 LLM
    response = llm.chat.completions.create(
        model="deepseek-chat",
        messages=[{"role": "user", "content": prompt}],
        temperature=0.3
    )

    print(response)

    return response.choices[0].message.content, sources

if __name__ == "__main__":
    answer, sources = ask("农业革命")
    print(answer)
    print("\n参考来源:", sources)
