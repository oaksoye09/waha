#!/bin/bash
# Runs the news status bot workflow every 15 minutes from the Oracle server,
# because GitHub often skips scheduled runs in forks.
# Install: sudo bash -c "$(curl -fsSL https://raw.githubusercontent.com/olcayaksoy01/waha/core/deploy/oracle-news-trigger.sh)"
# Needs a fine-grained GitHub token for this repository with "Actions: Read and write".
set -euo pipefail

read -rsp "GitHub token'ı yapıştırın ve Enter'a basın: " token </dev/tty
echo
if [ -z "${token}" ]; then
  echo "HATA: token boş"
  exit 1
fi

umask 077
printf 'Authorization: Bearer %s\n' "${token}" > /etc/news-bot-header
chmod 600 /etc/news-bot-header

cat > /usr/local/bin/news-bot-trigger <<'SCRIPT'
#!/bin/sh
exec curl -fsS -m 30 -o /dev/null -X POST \
  -H @/etc/news-bot-header \
  -H "Accept: application/vnd.github+json" \
  -d '{"ref":"core"}' \
  https://api.github.com/repos/olcayaksoy01/waha/actions/workflows/news-status-bot.yml/dispatches
SCRIPT
chmod 755 /usr/local/bin/news-bot-trigger

echo '*/15 * * * * root /usr/local/bin/news-bot-trigger 2>&1 | logger -t news-bot-trigger' > /etc/cron.d/news-bot-trigger
chmod 644 /etc/cron.d/news-bot-trigger

if /usr/local/bin/news-bot-trigger; then
  echo "TAMAM: bot tetiklendi, artık 15 dakikada bir çalışacak"
else
  echo "HATA: GitHub token'ı kabul etmedi; izinleri kontrol edip tekrar çalıştırın"
  exit 1
fi
