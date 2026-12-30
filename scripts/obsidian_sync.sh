#!/usr/bin/env bash
# 把 data/ 导出成 Obsidian 笔记，并推送到 vault 的 git 仓库（实现多设备同步）。
#
# 前置：vault 仓库已 clone 到 $OBSIDIAN_VAULT_DIR（默认 ~/obsidian-vault），
#      且该仓库已配好可推送的远程（服务器上用 deploy key）。
# 未配置 vault 仓库时直接跳过（退出码 0），不影响主流水线。

set -euo pipefail

export PYTHONUNBUFFERED=1

cd "$(dirname "$0")/.."

export PATH="${HOME:-/root}/.local/bin:/opt/homebrew/bin:/usr/local/bin:${PATH:-/usr/bin:/bin}"

VAULT_DIR="${OBSIDIAN_VAULT_DIR:-$HOME/obsidian-vault}"
FOLDER="${OBSIDIAN_VAULT_FOLDER:-微信读书}"

if [ ! -d "$VAULT_DIR/.git" ]; then
  echo "⏭️  $VAULT_DIR 不是 git 仓库，跳过 Obsidian 同步"
  exit 0
fi

echo "===== $(date '+%Y-%m-%d %H:%M:%S') Obsidian 导出 ====="
uv run --no-sync python export_obsidian.py --vault "$VAULT_DIR" --folder "$FOLDER"

cd "$VAULT_DIR"
git add -A
if git diff --cached --quiet; then
  echo "ℹ️  Obsidian vault 无变化，不提交"
  exit 0
fi
git commit -q -m "sync: $(date '+%Y-%m-%d %H:%M')"
git push -q
echo "===== $(date '+%Y-%m-%d %H:%M:%S') Obsidian push 完成 ====="
