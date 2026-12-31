#!/bin/bash
# When a Status is deleted on the phone, delete it for everyone through WAHA too.
# Install: sudo bash -c "$(curl -fsSL https://raw.githubusercontent.com/olcayaksoy01/waha/core/deploy/oracle-status-revoke.sh)"
# Fly, Render and the laptop send their webhooks to https://hook.<oracle host>/hook as well.
set -euo pipefail
cd /opt/waha

api_key=$(grep -E '^WAHA_API_KEY=' .env | head -1 | cut -d= -f2- | tr -d '"\r')
host=$(head -1 Caddyfile | awk '{print $1}')
hook_host="hook.${host}"

mkdir -p revoker revoker-data
curl -fsSL https://raw.githubusercontent.com/olcayaksoy01/waha/core/deploy/status_revoke_sync.py -o revoker/status_revoke_sync.py

cat > docker-compose.override.yml <<'YML'
services:
  revoker:
    image: python:3.12-alpine
    restart: always
    env_file: .env
    environment:
      WAHA_URL: http://waha:3000
      PORT: "8080"
    volumes:
      - ./revoker:/app:ro
      - ./revoker-data:/data
    command: python /app/status_revoke_sync.py
YML

# This WAHA reports deleted messages to the service
sed -i '/^WHATSAPP_HOOK_\(URL\|EVENTS\|HMAC_KEY\)=/d' .env
cat >> .env <<ENV
WHATSAPP_HOOK_URL=http://revoker:8080/hook
WHATSAPP_HOOK_EVENTS=message.revoked
WHATSAPP_HOOK_HMAC_KEY=${api_key}
ENV

if ! grep -q "^${hook_host} " Caddyfile; then
  printf '\n%s {\n  reverse_proxy revoker:8080\n}\n' "${hook_host}" >> Caddyfile
fi

docker compose up -d
# Pick up a newer status_revoke_sync.py
docker compose restart revoker caddy

for i in $(seq 1 18); do
  sleep 10
  if curl -fsS -m 30 "https://${hook_host}/" 2>/dev/null | grep -q ok; then
    echo "TAMAM: telefondan silinen durumlar artık herkesten silinecek"
    exit 0
  fi
done
echo "HATA: silme servisi açılmadı"
docker compose logs --tail 10 revoker | tail -5 || true
exit 1
