#!/usr/bin/env bash
# Repeatable VPS deploy script: backs up SQLite, fast-forwards to origin/main,
# rebuilds changed images, prunes stale build cache, and runs live verify.
# Usage: ./deploy.sh [user@host] [remote_dir]
set -euo pipefail

HOST="${1:-root@134.122.6.84}"
REMOTE_DIR="${2:-/root/fantasy}"

if [ -n "$(git status --porcelain)" ]; then
  echo "Refusing to deploy: local working tree has uncommitted changes." >&2
  exit 1
fi

echo "==> Pushing main to origin..."
git push origin main

echo "==> Deploying to ${HOST}:${REMOTE_DIR}..."
ssh -o BatchMode=yes -o ConnectTimeout=15 "$HOST" bash -s -- "$REMOTE_DIR" <<'EOF'
set -euo pipefail
REMOTE_DIR="$1"
cd "$REMOTE_DIR"

echo "--- Backing up /data/fantasynfl.db ---"
mkdir -p /root/fantasy-backups
STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
if docker ps --format '{{.Names}}' | grep -qx fantasy-pipeline-1; then
  docker exec fantasy-pipeline-1 python3 -c "
import sqlite3
src = sqlite3.connect('/data/fantasynfl.db')
dst = sqlite3.connect('/tmp/backup.db')
src.backup(dst)
dst.close()
src.close()
"
  docker cp fantasy-pipeline-1:/tmp/backup.db "/root/fantasy-backups/fantasynfl-${STAMP}.db"
  docker exec fantasy-pipeline-1 rm -f /tmp/backup.db
  ls -1t /root/fantasy-backups/fantasynfl-*.db | tail -n +6 | xargs -r rm -f
fi

echo "--- Updating repo from origin/main ---"
git fetch origin main
git checkout main
git pull --ff-only origin main

echo "--- Rebuilding and restarting stack ---"
docker compose up -d --build

echo "--- Pruning stale build cache (>7d) ---"
docker builder prune -f --filter "until=168h" || true

echo "--- Verifying container health and disk ---"
docker compose ps
df -h /
EOF
