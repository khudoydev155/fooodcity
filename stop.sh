#!/usr/bin/env bash
set -euo pipefail

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
LOG_DIR="${PROJECT_DIR}/.logs"

echo "GUSTO jarayonlari to'xtatilmoqda..."
for pf in "$LOG_DIR/cloudflared.pid" "$LOG_DIR/bot.pid"; do
  if [ -f "$pf" ]; then
    pid="$(cat "$pf" 2>/dev/null || true)"
    if [ -n "$pid" ] && kill -0 "$pid" 2>/dev/null; then
      kill "$pid" 2>/dev/null || true
    fi
    rm -f "$pf"
  fi
done

echo "GUSTO xizmatlari to'xtatildi."
