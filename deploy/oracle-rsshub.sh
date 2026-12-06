#!/bin/bash
# Adds a private RSSHub to the Oracle WAHA server so the news bot can read X (Twitter) pages.
# Install: sudo bash -c "$(curl -fsSL https://raw.githubusercontent.com/oaksoye09/waha/core/deploy/oracle-rsshub.sh)"
# Needs the auth_token cookie of an X account (a spare account is safer).
# RSSHub's access key is the WAHA API key, so the bot needs no new secret.
set -euo pipefail
cd /opt/waha

read -rsp "X auth_token değerini yapıştırın ve Enter'a basın: " token </dev/tty
echo
token=$(printf '%s' "${token}" | tr -d '[:space:]')
if [ -z "${token}" ]; then
  echo "HATA: token boş"
  exit 1
fi

api_key=$(grep -E '^WAHA_API_KEY=' .env | head -1 | cut -d= -f2- | tr -d '"\r')
host=$(head -1 Caddyfile | awk '{print $1}')
rss_host="rss.${host}"

umask 077
cat > rsshub.env <<ENV
TWITTER_AUTH_TOKEN=${token}
ACCESS_KEY=${api_key}
CACHE_EXPIRE=600
NODE_ENV=production
ENV
chmod 600 rsshub.env

# docker compose reads this file next to docker-compose.yml automatically
cat > docker-compose.override.yml <<'YML'
services:
  rsshub:
    image: diygod/rsshub:latest
    restart: always
    env_file: rsshub.env
YML

if ! grep -q "^${rss_host} " Caddyfile; then
  printf '\n%s {\n  reverse_proxy rsshub:1200\n}\n' "${rss_host}" >> Caddyfile
fi

echo "RSSHub indiriliyor, 1-2 dakika sürebilir..."
docker compose pull -q rsshub
docker compose up -d
docker compose restart caddy

for i in $(seq 1 24); do
  sleep 10
  items=$(curl -fsS -m 60 "https://${rss_host}/twitter/user/ensonhaber?key=${api_key}" 2>/dev/null | grep -c '<item>' || true)
  if [ "${items:-0}" -gt 0 ]; then
    echo "TAMAM: X sayfaları okunuyor (${items} gönderi bulundu)"
    exit 0
  fi
done
echo "HATA: X sayfası okunamadı. Son kayıtlar:"
docker compose logs --tail 20 rsshub | grep -iE 'error|twitter|auth' | tail -5 || true
exit 1
