#!/bin/sh
# Fly.io: start the news status bot in the background, then WAHA in the foreground.
# The bot only posts with a blocklist set (Fly secret WAHA_STATUS_BLOCKLIST), so it can
# never send a Status to every contact by mistake.

if [ "${NEWS_BOT_ENABLED:-true}" = "true" ] && [ -n "${WAHA_STATUS_BLOCKLIST:-}" ]; then
  (
    # Let WAHA start and reconnect WhatsApp first
    sleep "${NEWS_BOT_START_DELAY:-90}"
    while true; do
      WAHA_URL="http://127.0.0.1:${PORT:-3000}" \
        /opt/newsbot/venv/bin/python /opt/newsbot/news_status_bot.py --loop --interval "${NEWS_POLL_SECONDS:-60}" \
        2>&1 | sed -u 's/^/[newsbot] /'
      echo "[newsbot] exited; restarting in 30 seconds"
      sleep 30
    done
  ) &
else
  echo "[newsbot] not started (NEWS_BOT_ENABLED=${NEWS_BOT_ENABLED:-true}; blocklist set: $([ -n "${WAHA_STATUS_BLOCKLIST:-}" ] && echo yes || echo no))"
fi

# Automatic replies (auto_reply.py): answers only when the PC and TSArena copies did not
if [ "${AUTO_REPLY_ENABLED:-true}" = "true" ]; then
  (
    sleep 60
    while true; do
      AR_ROLE=fly AR_DATA=/tmp/auto-reply WAHA_URL="http://127.0.0.1:${PORT:-3000}"         AR_WEBHOOK_URL="http://127.0.0.1:8090/wa"         /opt/newsbot/venv/bin/python /opt/newsbot/auto_reply.py 2>&1 | sed -u 's/^/[auto-reply] /'
      sleep 30
    done
  ) &
fi

exec /entrypoint.sh "$@"
