import os
import requests, json, time
from dotenv import load_dotenv
load_dotenv()

WEREAD_API_KEY = os.getenv("WEREAD_API_KEY")  # 填你的 key
GATEWAY_URL = "https://i.weread.qq.com/api/agent/gateway"
HEADERS = {"Authorization": f"Bearer {WEREAD_API_KEY}", "Content-Type": "application/json"}

def call(api_name, params=None):
    payload = {"api_name": api_name}
    if params: payload.update(params)
    r = requests.post(GATEWAY_URL, json=payload, headers=HEADERS, timeout=30)
    return r.json()

# 1. 找《人都是要死的》的 bookId
nb = call("/user/notebooks", {"count": 200})
target_id = None
for item in nb.get("books", []):
    if item.get("book", {}).get("title") == "人都是要死的":
        target_id = item["book"]["bookId"]
        break
print("bookId =", target_id)

# 2. 第一页:看返回里到底有哪些 key,hasMore/synckey 长什么样
page1 = call("/review/list/mine", {"bookid": target_id, "count": 100, "synckey": 0})
print("第一页顶层字段:", list(page1.keys()))
print("reviews 条数:", len(page1.get("reviews", [])))
print("hasMore =", page1.get("hasMore"))
print("synckey =", page1.get("synckey"))
print("totalCount =", page1.get("totalCount"))

# 3. 用第一页的 synckey 拉第二页,看是不是新的内容
sk = page1.get("synckey")
time.sleep(1)
page2 = call("/review/list/mine", {"bookid": target_id, "count": 100, "synckey": sk})
print("\n第二页 reviews 条数:", len(page2.get("reviews", [])))
print("第二页 hasMore =", page2.get("hasMore"))
print("第二页 synckey =", page2.get("synckey"))

# 4. 关键:第二页的第一条,和第一页的第一条,是不是同一条?
if page1.get("reviews") and page2.get("reviews"):
    id1 = page1["reviews"][0].get("reviewId")
    id2 = page2["reviews"][0].get("reviewId")
    print("\n第一页首条 reviewId:", id1)
    print("第二页首条 reviewId:", id2)
    print("→ 两页内容不同?", id1 != id2)