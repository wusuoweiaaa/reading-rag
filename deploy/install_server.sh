#!/usr/bin/env bash
# 在 Linux 服务器上安装 reading-rag 定时任务。
# root → 系统级 systemd（/etc/systemd/system）；普通用户 → systemd --user；
# 都没有 systemd → 退回 cron。定时：每 3 天 09:00（错过会补跑）。
# 用法：在仓库目录执行 ./deploy/install_server.sh

set -euo pipefail

REPO_DIR="$(cd "$(dirname "$0")/.." && pwd)"
cd "$REPO_DIR"

# 刚装完 uv 时当前 shell 的 PATH 可能还没刷新
if ! command -v uv >/dev/null 2>&1 && [ -x "$HOME/.local/bin/uv" ]; then
  export PATH="$HOME/.local/bin:$PATH"
fi

if [ ! -f .env ]; then
  echo "⚠️  $REPO_DIR/.env 不存在：请先放好 WEREAD_API_KEY / NOTION_TOKEN（不要提交到 git）"
fi

UV_BIN="$(command -v uv || true)"
if [ -z "$UV_BIN" ]; then
  echo "❌ 找不到 uv。先安装：curl -LsSf https://astral.sh/uv/install.sh | sh"
  echo "   然后重新登录（或 export PATH=\"\$HOME/.local/bin:\$PATH\"）再运行本脚本"
  exit 1
fi
UV_DIR="$(dirname "$UV_BIN")"

echo "📦 同步依赖（跳过 dev 依赖）..."
uv sync --no-dev

if command -v systemctl >/dev/null 2>&1; then
  if [ "$(id -u)" -eq 0 ]; then
    UNIT_DIR="/etc/systemd/system"
    SYSTEMCTL=(systemctl)
    JOURNALCTL=(journalctl)
  else
    UNIT_DIR="$HOME/.config/systemd/user"
    SYSTEMCTL=(systemctl --user)
    JOURNALCTL=(journalctl --user)
  fi
  mkdir -p "$UNIT_DIR"
  sed -e "s|__REPO_DIR__|$REPO_DIR|g" -e "s|__UV_DIR__|$UV_DIR|g" \
    deploy/reading-rag.service > "$UNIT_DIR/reading-rag.service"
  sed -e "s|__REPO_DIR__|$REPO_DIR|g" \
    deploy/reading-rag.timer > "$UNIT_DIR/reading-rag.timer"
  "${SYSTEMCTL[@]}" daemon-reload
  "${SYSTEMCTL[@]}" enable --now reading-rag.timer
  if [ "$(id -u)" -ne 0 ]; then
    loginctl enable-linger "$USER" 2>/dev/null \
      || echo "⚠️  loginctl enable-linger 失败：退出登录后定时任务可能不跑"
  fi
  echo "✅ systemd timer 已启用（每 3 天 09:00）: $UNIT_DIR"
  echo "   查看定时器: ${SYSTEMCTL[*]} list-timers | grep reading-rag"
  echo "   立即执行:   ${SYSTEMCTL[*]} start reading-rag.service"
  echo "   查看日志:   ${JOURNALCTL[*]} -u reading-rag.service -n 50 --no-pager"
else
  mkdir -p logs
  CRON_LINE="0 9 */3 * * $REPO_DIR/scripts/run_pipeline.sh >> $REPO_DIR/logs/pipeline.log 2>&1"
  ( crontab -l 2>/dev/null | grep -v 'scripts/run_pipeline.sh' || true; echo "$CRON_LINE" ) | crontab -
  echo "✅ 没有 systemd，已写入 crontab（每 3 天 09:00）"
  echo "   查看: crontab -l"
  echo "   日志: tail -f $REPO_DIR/logs/pipeline.log"
fi

echo "下一步：确认 .env 与 data/notion_ids.json 已就位（或首次跑 notion_setup.py），然后手动跑一次验证"
