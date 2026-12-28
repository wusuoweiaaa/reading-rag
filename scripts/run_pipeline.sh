#!/usr/bin/env bash
# 微信读书 → 本地数据 → Notion 全流程。
# 手动运行：./scripts/run_pipeline.sh
# 定时运行：见 README.md 的 launchd / 服务器 systemd 说明。

set -euo pipefail

cd "$(dirname "$0")/.."

# launchd 给的 PATH 很精简，把 uv 所在目录加进来
export PATH="$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:$PATH"

echo "===== $(date '+%Y-%m-%d %H:%M:%S') 开始 ====="
uv run python weread_official_sync.py
uv run python normalize.py
uv run python notion_publish.py
echo "===== $(date '+%Y-%m-%d %H:%M:%S') 完成 ====="
