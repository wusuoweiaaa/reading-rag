# reading-rag

微信读书数据 → 本地分层数据 → RAG / Notion。

## 流程

1. `uv run python weread_official_sync.py`：抓划线/想法/阅读统计/书架 → 原始 json
2. `uv run python normalize.py`：规整成 `notes.json`（RAG 用）和 `data/*.json`（分层数据）
3. `uv run python notion_publish.py`：发布到 Notion（按内容 hash 幂等）
4. `uv run python export_obsidian.py --vault <vault目录>`：导出 Obsidian 笔记（有笔记的书写成 md + 卡片墙书架页）
5. `uv run python ingest.py` / `ask.py`：RAG（需先 ingest 到 chroma）

## Notion 首次配置

1. 在 Notion 建 Integration 拿 token，并在目标页面 `Connect` 该 integration
2. 把密钥写到仓库根目录的 `.env`（已 gitignore，不要提交）：

   ```dotenv
   WEREAD_API_KEY=wrk-xxxx
   NOTION_TOKEN=ntn_xxxx
   ```

3. 初始化（建书籍 Database + 阅读统计页，id 存 `data/notion_ids.json`）：

   ```bash
   NOTION_PARENT_PAGE_ID=<目标页面id> uv run python notion_setup.py
   ```

   以后改了 `notion_layout.json` 的属性名，再跑一次 `notion_setup.py` 会自动给已有库补列。

4. 发布：

   ```bash
   uv run python notion_publish.py --dry-run   # 先看计划，不发请求
   uv run python notion_publish.py
   ```

## Obsidian 多设备同步（免费，替代 Obsidian Sync）

思路：服务器每天把 md 导出到一个 git 仓库并 push，设备端用 obsidian-git 自动 pull。

1. 建一个**私有**仓库当 vault（如 `reading-vault`），并给服务器配 deploy key（带写权限）
2. 服务器：

   ```bash
   git clone git@github-reading-vault:<你>/reading-vault.git ~/obsidian-vault
   cd ~/obsidian-vault && git config user.name "reading-rag" && git config user.email "reading-rag@users.noreply.github.com"
   ```

3. 手动跑一次 `./scripts/obsidian_sync.sh`（导出 → commit → push）；之后它会自动跟着 `scripts/run_pipeline.sh` 每天跑
4. 设备端 clone 该仓库作为 vault（或子目录）+ 装 `obsidian-git` 插件（打开时 pull）

要求：Obsidian 里装 `Dataview` 插件并开启 *Enable JavaScript Queries*（书架页是 dataviewjs 卡片墙）；
`设置 → 外观 → CSS 代码片段` 里启用 `wechat-books`（导出时自动写入 `.obsidian/snippets/`）。

## 定时自动跑（macOS launchd）

- `scripts/run_pipeline.sh`：同步 → 规整 → 发布
- `scripts/com.wwm4mini.reading-rag.plist`：每 3 天跑一次（`StartInterval = 259200` 秒）

安装：

```bash
mkdir -p ~/Library/LaunchAgents ~/Library/Logs/reading-rag
cp scripts/com.wwm4mini.reading-rag.plist ~/Library/LaunchAgents/
launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/com.wwm4mini.reading-rag.plist
```

立即手动触发一次验证：

```bash
launchctl kickstart -k gui/$(id -u)/com.wwm4mini.reading-rag
```

看日志：

```bash
tail -f ~/Library/Logs/reading-rag/pipeline.log
tail -f ~/Library/Logs/reading-rag/pipeline.err.log
```

改频率：改 plist 里的 `StartInterval`（秒）——每天 `86400`，每 3 天 `259200`，每周 `604800`，然后重新加载：

```bash
launchctl bootout gui/$(id -u) ~/Library/LaunchAgents/com.wwm4mini.reading-rag.plist
launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/com.wwm4mini.reading-rag.plist
```

卸载：

```bash
launchctl bootout gui/$(id -u) ~/Library/LaunchAgents/com.wwm4mini.reading-rag.plist
rm ~/Library/LaunchAgents/com.wwm4mini.reading-rag.plist
```

注意：

- Mac 睡眠期间错过的计划，唤醒后会补跑
- 密钥只放 `.env`，不要写进 plist
- 重复跑很安全：没变化的书直接跳过（增量 + 内容 hash 幂等）
- launchd 不继承终端环境变量，脚本里的 `uv` 路径已显式加到 `PATH`

## 定时自动跑（Linux 服务器：systemd timer / cron）

腾讯云等 Linux 服务器上推荐 systemd user timer。

> ⚠️ 本地 launchd 和服务器**只能二选一**：`data/notion_map.json` 在本地维护，两边同时跑会在同一个 Notion 库重复建页。切服务器前先在本地执行：
>
> ```bash
> launchctl bootout gui/$(id -u) ~/Library/LaunchAgents/com.wwm4mini.reading-rag.plist
> ```

服务器上部署：

```bash
# 1. 代码（git clone 或 rsync 上传）后进入目录；没有 uv 先装
cd ~/reading-rag
curl -LsSf https://astral.sh/uv/install.sh | sh

# 2. 放配置与状态文件：
#    .env（WEREAD_API_KEY / NOTION_TOKEN）
#    data/notion_ids.json（已有库/统计页 id；没有就先跑 NOTION_PARENT_PAGE_ID=... uv run python notion_setup.py）
#    data/notion_map.json（已发布 pageId 映射；还没发布过可不放）
#    可选：weread_synckeys.json / weread_shelf.json / weread_stats.json / weread_readinfo.json / weread_bookinfo.json / weread_raw_json/
#    ⚠️ 游标和 raw 要么一起拷，要么都别拷（只拷游标会误判「未变化」而跳过）

# 3. 安装定时任务（root 用系统级 systemd；普通用户用 --user；没有 systemd 则写 cron）
./deploy/install_server.sh

# 4. 立即跑一次验证（root → systemctl；普通用户 → systemctl --user）
systemctl start reading-rag.service
journalctl -u reading-rag.service -n 50 --no-pager
```

- 频率：默认每天 00:00（`OnCalendar=*-*-* 00:00:00`）；想改时间就编辑 `deploy/reading-rag.timer` 后 `cp deploy/reading-rag.timer /etc/systemd/system/ && systemctl daemon-reload && systemctl restart reading-rag.timer`（普通用户把路径换成 `~/.config/systemd/user` 并加 `--user`）
- 依赖：安装脚本用 `uv sync --no-dev`；如果服务器只跑同步 + Notion，可以后续把 RAG 依赖（torch/chromadb 等）拆成独立依赖组减小安装体积
