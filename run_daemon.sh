#!/usr/bin/env bash
set -euo pipefail

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CLOUDFLARED="${CLOUDFLARED:-$(command -v cloudflared || echo "$HOME/.local/bin/cloudflared")}"
LOG_DIR="${PROJECT_DIR}/.logs"
mkdir -p "$LOG_DIR"
chmod 700 "$LOG_DIR"

if [ -x "$PROJECT_DIR/stop.sh" ]; then
  "$PROJECT_DIR/stop.sh" >/dev/null 2>&1 || true
fi

cleanup() {
  echo "Terminating GUSTO background processes..."
  for pf in "$LOG_DIR/cloudflared.pid" "$LOG_DIR/bot.pid"; do
    if [ -f "$pf" ]; then
      pid="$(cat "$pf" 2>/dev/null || true)"
      if [ -n "$pid" ] && kill -0 "$pid" 2>/dev/null; then
        kill "$pid" 2>/dev/null || true
      fi
      rm -f "$pf"
    fi
  done
}
trap cleanup SIGINT SIGTERM EXIT

echo "1. Cloudflare HTTPS tunnel yaratilmoqda (Port 8000)..."
"$CLOUDFLARED" tunnel --url http://127.0.0.1:8000 > "$LOG_DIR/cloudflared.log" 2>&1 &
CF_PID=$!
echo "$CF_PID" > "$LOG_DIR/cloudflared.pid"

TUNNEL_URL=""
for _ in $(seq 1 30); do
  TUNNEL_URL=$(grep -o 'https://[a-zA-Z0-9-]\+\.trycloudflare\.com' "$LOG_DIR/cloudflared.log" | head -n 1 || true)
  if [ -n "$TUNNEL_URL" ]; then
    break
  fi
  sleep 1
done

if [ -z "$TUNNEL_URL" ]; then
  echo "Xatolik: Cloudflare tunnel URL olinmadi."
  cat "$LOG_DIR/cloudflared.log"
  exit 1
fi

echo "$TUNNEL_URL" > "$LOG_DIR/tunnel_url.txt"

echo "2. Telegram Bot & API serveri ishga tushirilmoqda (port 8000, .env o'zgartirilmaydi)..."
cd "$PROJECT_DIR"
MINI_APP_URL="${TUNNEL_URL}/index.html" \
ADMIN_PANEL_URL="${TUNNEL_URL}/admin.html" \
LOCAL_POLLING="true" \
LOCAL_API_ONLY="false" \
"$PROJECT_DIR/.venv/bin/python" -m bot.bot > "$LOG_DIR/bot.log" 2>&1 &
BOT_PID=$!
echo "$BOT_PID" > "$LOG_DIR/bot.pid"

sleep 2
if ! kill -0 "$BOT_PID" 2>/dev/null; then
  echo "Xatolik: Bot jarayoni to'xtab qoldi. Oxirgi loglar:"
  tail -n 30 "$LOG_DIR/bot.log"
  exit 1
fi

echo ""
echo "=========================================================="
echo "GUSTO: XIZMATLAR ISHGA TUSHIRILDI!"
echo "=========================================================="
echo "Mini App URL    : ${TUNNEL_URL}/index.html"
echo "Admin Panel URL : ${TUNNEL_URL}/admin.html"
echo "Public API      : ${TUNNEL_URL}/api"
echo "Log fayllar     : $LOG_DIR/{cloudflared,bot}.log"
echo "=========================================================="

wait "$CF_PID" "$BOT_PID"
