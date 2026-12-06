#!/bin/bash
# deploy.sh — pull latest, copy HTML with auto cache-bust, restart service
set -e

BRANCH="feature/vps-backend"
REPO_DIR="/opt/landingpagebot"
HTML_SRC="$REPO_DIR/serverless/preview/miniapp-review.html"
HTML_DST="/var/www/landingstudio/index.html"

echo "▶ Pulling latest from $BRANCH..."
cd "$REPO_DIR"
git pull origin "$BRANCH"

echo "▶ Injecting cache-bust timestamp..."
TS=$(date +%s)
# Stamp into <title> meta so Telegram sees a fresh document
sed "s|<title>|<meta name=\"cache-bust\" content=\"$TS\"><title>|" \
  "$HTML_SRC" > "$HTML_DST"

echo "▶ Restarting landingmini service..."
systemctl restart landingmini

echo "✅ Deploy done! Cache-bust: $TS"
echo "   Update BotFather Mini App URL to: https://studio.nemesispanel.shop/?v=$TS"
