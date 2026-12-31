#!/bin/bash
# Lets the GitHub news bot read X (Twitter) pages through the Oracle server, because X refuses GitHub's servers.
# Install: sudo bash -c "$(curl -fsSL https://raw.githubusercontent.com/olcayaksoy01/waha/core/deploy/oracle-x-proxy.sh)"
# Only requests carrying the WAHA API key are forwarded.
set -euo pipefail
cd /opt/waha

api_key=$(grep -E '^WAHA_API_KEY=' .env | head -1 | cut -d= -f2- | tr -d '"\r')
host=$(head -1 Caddyfile | awk '{print $1}')
x_host="x.${host}"

echo "X sunucudan okunabiliyor mu kontrol ediliyor..."
code=$(curl -s -o /tmp/x-test.html -w '%{http_code}' -m 30 -A 'WahaNewsStatusBot/1.0' https://x.com/ensonhaber || true)
if [ "${code}" != "200" ] || ! grep -q 'full_text' /tmp/x-test.html; then
  echo "HATA: X bu sunucuya da sayfa vermiyor (kod ${code})"
  rm -f /tmp/x-test.html
  exit 1
fi
rm -f /tmp/x-test.html

if ! grep -q "^${x_host} " Caddyfile; then
  cat >> Caddyfile <<CADDY

${x_host} {
  @nokey not header X-Api-Key "${api_key}"
  respond @nokey 403
  reverse_proxy https://x.com {
    header_up Host x.com
    header_up -X-Api-Key
    header_up -X-Forwarded-For
    header_up -X-Forwarded-Host
    header_up -X-Forwarded-Proto
  }
}
CADDY
fi
# The Caddyfile now holds the API key
chmod 600 Caddyfile
docker compose restart caddy

for i in $(seq 1 18); do
  sleep 10
  if curl -fsS -m 40 -H "X-Api-Key: ${api_key}" -A 'WahaNewsStatusBot/1.0' "https://${x_host}/ensonhaber" 2>/dev/null | grep -q 'full_text'; then
    echo "TAMAM: X sayfaları Oracle üzerinden okunuyor"
    exit 0
  fi
done
echo "HATA: X köprüsü çalışmadı"
docker compose logs --tail 10 caddy | tail -5 || true
exit 1
