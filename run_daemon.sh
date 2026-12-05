#!/usr/bin/env bash
set -e

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CLOUDFLARED="${CLOUDFLARED:-$(command -v cloudflared || echo "$HOME/.local/bin/cloudflared")}"
LOG_DIR="/tmp/foodcity_logs"
mkdir -p "$LOG_DIR"

# 1. Eski jarayonlarni tozalash
pkill -f "cloudflared tunnel" 2>/dev/null || true
pkill -f "nokey@localhost.run" 2>/dev/null || true
pkill -f "vite --host 0.0.0.0 --port 5173" 2>/dev/null || true
pkill -f "python -m bot.bot" 2>/dev/null || true
sleep 1

cleanup() {
  echo "Terminating foodcity background processes..."
  kill $(jobs -p) 2>/dev/null || true
}
trap cleanup SIGINT SIGTERM EXIT

# 2. Port 8000 (Backend API + Kompilyatsiya qilingan Mini App & Admin Panel) uchun Cloudflare HTTPS tunnel yaratish
echo "1. Cloudflare HTTPS tunnel yaratilmoqda (Port 8000)..."
"$CLOUDFLARED" tunnel --url http://127.0.0.1:8000 > "$LOG_DIR/cloudflared.log" 2>&1 &
CF_PID=$!

TUNNEL_URL=""
for i in $(seq 1 30); do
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

TUNNEL_HOST=$(echo "$TUNNEL_URL" | sed 's~https://~~')
echo "TUNNEL_URL=$TUNNEL_URL"
echo "$TUNNEL_URL" > "$LOG_DIR/tunnel_url.txt"

# 3. .env konfiguratsiyasini yangilash
sed -i "s~^MINI_APP_URL=.*~MINI_APP_URL=${TUNNEL_URL}/index.html~" "$PROJECT_DIR/.env"
sed -i "s~^ADMIN_PANEL_URL=.*~ADMIN_PANEL_URL=${TUNNEL_URL}/admin.html~" "$PROJECT_DIR/.env"
echo "2. .env yangilandi:"
echo "   MINI_APP_URL: ${TUNNEL_URL}/index.html"
echo "   ADMIN_PANEL_URL: ${TUNNEL_URL}/admin.html"

# 4. Telegram Bot & Backend API serverini ishga tushirish (port 8000)
echo "3. Telegram Bot & API serveri ishga tushirilmoqda (port 8000)..."
cd "$PROJECT_DIR"
"$PROJECT_DIR/.venv/bin/python" -m bot.bot > "$LOG_DIR/bot.log" 2>&1 &
BOT_PID=$!

WIFI_IP=$(ip -4 addr show wlo1 2>/dev/null | grep -oP '(?<=inet\s)\d+(\.\d+){3}' || true)

echo ""
echo "=========================================================="
echo "FOODCITY: BARCHA XIZMATLAR ISHGA TUSHIRILDI!"
echo "=========================================================="
echo "Telegram Bot: Faol (Polling)"
echo ""
echo "Tashqi Tarmoq (Internet / Mobil qurilmalar):"
echo "   Mini App URL    : ${TUNNEL_URL}/index.html"
echo "   Admin Panel URL : ${TUNNEL_URL}/admin.html"
echo "   Public API      : ${TUNNEL_URL}/api"
echo ""
if [ -n "$WIFI_IP" ]; then
echo "Lokal Tarmoq (WiFi / LAN):"
echo "   Mini App URL    : http://${WIFI_IP}:8000/index.html"
echo "   Admin Panel URL : http://${WIFI_IP}:8000/admin.html"
echo ""
fi
echo "Log fayllar: $LOG_DIR/{cloudflared,bot}.log"
echo "=========================================================="

wait $CF_PID $BOT_PID
