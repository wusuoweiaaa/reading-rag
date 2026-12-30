#!/usr/bin/env bash
# 微信读书 → 本地数据 → Notion 全流程。
# 手动运行：./scripts/run_pipeline.sh
# 定时运行：见 README.md 的 launchd / 服务器 systemd 说明。

set -euo pipefail

# 输出到 journal/日志文件时实时刷新（Python 默认会块缓冲，看不到实时进度）
export PYTHONUNBUFFERED=1

cd "$(dirname "$0")/.."

# systemd/launchd 的环境变量很精简（系统级 unit 可能没有 HOME），所以都做兜底
export PATH="${HOME:-/root}/.local/bin:/opt/homebrew/bin:/usr/local/bin:${PATH:-/usr/bin:/bin}"

echo "===== $(date '+%Y-%m-%d %H:%M:%S') 开始 ====="
# --no-sync：依赖由 deploy/install_server.sh 的 uv sync 装好，定时任务里不再同步/联网
uv run --no-sync python weread_official_sync.py
uv run --no-sync python normalize.py
uv run --no-sync python notion_publish.py
# Obsidian：导到 vault 仓库并 push（没配 vault 仓库时脚本自己跳过）
./scripts/obsidian_sync.sh
echo "===== $(date '+%Y-%m-%d %H:%M:%S') 完成 ====="
