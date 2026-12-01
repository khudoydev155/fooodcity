#!/usr/bin/env bash
PROJECT_DIR="/home/khudoydev/Projects/fooodcity"
LOG_DIR="/tmp/foodcity_logs"
echo "FoodCity jarayonlari to'xtatilmoqda..."

pkill -f "nokey@localhost.run" 2>/dev/null || true
pkill -f "cloudflared tunnel" 2>/dev/null || true
pkill -f "vite --host 0.0.0.0 --port 5173" 2>/dev/null || true
pkill -f "python -m bot.bot" 2>/dev/null || true

echo "Barcha FoodCity xizmatlari to'xtatildi."
