#!/usr/bin/env bash
PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
echo "FoodCity: Barcha qismlar ishga tushirilmoqda..."
exec "$PROJECT_DIR/run_daemon.sh"
