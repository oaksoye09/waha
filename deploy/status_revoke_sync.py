#!/usr/bin/env python3
"""Delete a Status for everyone when it is deleted on the phone.

WAHA sends a message.revoked webhook when one of our own Status posts is
deleted on another linked device (the phone). This service then sends the
same deletion through WAHA, so every viewer gets it, including those the
phone itself would not reach. Every WAHA (TSArena, Fly, Render, laptop) may
point its webhook here; each Status is deleted only once.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import threading
import time
import urllib.request
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

WAHA_URL = os.getenv("WAHA_URL", "http://waha:3000").rstrip("/")
API_KEY = os.getenv("WAHA_API_KEY", "")
STATE_FILE = os.getenv("REVOKE_STATE_FILE", "/data/revoked.json")
PORT = int(os.getenv("PORT", "8080"))
STATUS_CHAT = "status@broadcast"

lock = threading.Lock()
# Recent deletions, readable at GET /recent with the API key
recent: deque[dict] = deque(maxlen=50)


def note(message_id: str, result: str) -> None:
    recent.appendleft({"id": message_id, "result": result, "time": time.strftime("%Y-%m-%d %H:%M:%S UTC", time.gmtime())})


def log(message: str) -> None:
    print(f"[status-revoke] {message}", flush=True)


def load_done() -> dict[str, float]:
    try:
        with open(STATE_FILE, encoding="utf-8") as file:
            data = json.load(file)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save_done(done: dict[str, float]) -> None:
    # Statuses live for 24 hours, so two days of history is enough
    cutoff = time.time() - 2 * 86400
    kept = {key: stamp for key, stamp in done.items() if stamp >= cutoff}
    os.makedirs(os.path.dirname(STATE_FILE), exist_ok=True)
    temporary = STATE_FILE + ".tmp"
    with open(temporary, "w", encoding="utf-8") as file:
        json.dump(kept, file)
    os.replace(temporary, STATE_FILE)


def claim(message_id: str) -> bool:
    """Return True only the first time a Status id is seen."""
    with lock:
        done = load_done()
        if message_id in done:
            return False
        done[message_id] = time.time()
        save_done(done)
        return True


def revoke(session: str, message_id: str) -> None:
    body = json.dumps({"id": f"true_{STATUS_CHAT}_{message_id}"}).encode()
    request = urllib.request.Request(
        f"{WAHA_URL}/api/{session}/status/delete",
        data=body,
        method="POST",
        headers={"X-Api-Key": API_KEY, "Content-Type": "application/json"},
    )
    for attempt in range(1, 6):
        try:
            with urllib.request.urlopen(request, timeout=60) as response:
                log(f"deleted Status {message_id} for everyone (HTTP {response.status})")
                note(message_id, f"deleted for everyone (HTTP {response.status})")
                return
        except Exception as exc:
            log(f"delete attempt {attempt} for {message_id} failed: {type(exc).__name__}")
            time.sleep(10 * attempt)
    note(message_id, "delete failed after 5 attempts")


def own_status_revoke(event: dict) -> str | None:
    if event.get("event") != "message.revoked":
        return None
    payload = event.get("payload") or {}
    info = ((payload.get("_data") or {}).get("Info")) or {}
    after = payload.get("after") or {}
    chat = info.get("Chat") or after.get("from") or ""
    from_me = info.get("IsFromMe", after.get("fromMe"))
    if chat != STATUS_CHAT or not from_me:
        return None
    return payload.get("revokedMessageId") or None


# --- News bot coordination ----------------------------------------------------------------
# Several news bots post to the same WhatsApp account (PC Docker, GitHub via this TSArena
# server, Fly). They report here every poll (/bot/beat), so a bot only posts while every
# bot before it in the order is silent, and they claim a story here (/bot/claim) before
# posting it, so the same news (same link, or the same event from another outlet) is posted
# once, even when a Status has since been deleted on the phone.
BEATS_FILE = os.getenv("BOT_BEATS_FILE", "/data/bot-beats.json")
CLAIMS_FILE = os.getenv("BOT_CLAIMS_FILE", "/data/bot-claims.json")
CLAIM_HOURS = 24
EVENT_STOP_WORDS = {"son", "dakika", "yeni", "güncel", "gelişme", "açıklama", "olay", "haber", "haberi", "video", "görüntü", "paylaşım", "sonrası", "bugün", "ile", "için", "bir", "olan", "oldu", "sonra", "önce", "gibi"}
bot_lock = threading.Lock()


def _read_json(path: str) -> dict:
    try:
        with open(path, encoding="utf-8") as file:
            data = json.load(file)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _write_json(path: str, data: dict) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    temporary = path + ".tmp"
    with open(temporary, "w", encoding="utf-8") as file:
        json.dump(data, file, ensure_ascii=False)
    os.replace(temporary, path)


def _event_stems(text: str) -> set[str]:
    import re
    import unicodedata
    tokens = re.findall(r"[^\W_]+", unicodedata.normalize("NFKC", text).casefold(), re.UNICODE)
    return {token[:5] for token in tokens if len(token) >= 3 and not token.isdigit() and token not in EVENT_STOP_WORDS}


def same_event(left: str, right: str) -> bool:
    a, b = _event_stems(left), _event_stems(right)
    if not a or not b:
        return False
    shared = len(a & b)
    return shared >= 3 and shared / min(len(a), len(b)) >= 0.4


def bot_beat(bot: str) -> dict:
    with bot_lock:
        beats = _read_json(BEATS_FILE)
        beats[bot] = time.time()
        try:
            _write_json(BEATS_FILE, beats)
        except OSError as exc:
            log(f"could not save bot beats: {type(exc).__name__}")
        return beats


def bot_claim(bot: str, url: str, title: str) -> tuple[bool, dict]:
    with bot_lock:
        cutoff = time.time() - CLAIM_HOURS * 3600
        claims = {key: value for key, value in _read_json(CLAIMS_FILE).items() if isinstance(value, dict) and value.get("time", 0) >= cutoff}
        for key, value in claims.items():
            if key == url or (title and same_event(title, value.get("title", ""))):
                return False, {"by": value.get("bot"), "title": value.get("title"), "url": key}
        claims[url] = {"bot": bot, "title": title, "time": time.time()}
        try:
            _write_json(CLAIMS_FILE, claims)
        except OSError as exc:
            # Still grant it: the bots' own Status-history checks remain as a fallback
            log(f"could not save story claim: {type(exc).__name__}")
        return True, {"by": bot}


class Handler(BaseHTTPRequestHandler):
    def _api_key_ok(self) -> bool:
        return bool(API_KEY) and hmac.compare_digest(API_KEY, self.headers.get("X-Api-Key", ""))

    def _json(self, status: int, data: dict) -> None:
        body = json.dumps(data, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(body)

    def _bot_post(self) -> None:
        if not self._api_key_ok():
            self._json(403, {"error": "forbidden"})
            return
        try:
            data = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
        except ValueError:
            self._json(400, {"error": "bad json"})
            return
        bot = str(data.get("bot") or "")[:20]
        if self.path.startswith("/bot/beat") and bot:
            self._json(200, {"beats": bot_beat(bot), "now": time.time()})
        elif self.path.startswith("/bot/claim") and bot and data.get("url"):
            granted, info = bot_claim(bot, str(data["url"])[:500], str(data.get("title") or "")[:300])
            if not granted:
                log(f"{bot}: story already claimed by {info.get('by')}")
            self._json(200 if granted else 409, info)
        else:
            self._json(400, {"error": "unknown request"})

    def do_GET(self) -> None:
        if self.path.startswith("/bot/beats"):
            if not self._api_key_ok():
                self._json(403, {"error": "forbidden"})
                return
            self._json(200, {"beats": _read_json(BEATS_FILE), "now": time.time()})
            return
        if self.path.startswith("/recent"):
            if not API_KEY or not hmac.compare_digest(API_KEY, self.headers.get("X-Api-Key", "")):
                self.send_response(403)
                self.end_headers()
                return
            body = json.dumps(list(recent), ensure_ascii=False).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(body)
            return
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"ok")

    def do_POST(self) -> None:
        if self.path.startswith("/bot/"):
            self._bot_post()
            return
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length)
        expected = hmac.new(API_KEY.encode(), body, hashlib.sha512).hexdigest()
        if not API_KEY or not hmac.compare_digest(expected, self.headers.get("X-Webhook-Hmac", "")):
            self.send_response(403)
            self.end_headers()
            return
        self.send_response(200)
        self.end_headers()
        try:
            event = json.loads(body)
        except ValueError:
            return
        message_id = own_status_revoke(event)
        if message_id and claim(message_id):
            session = event.get("session") or "default"
            note(message_id, "deleted on the phone; deleting for everyone")
            log(f"Status {message_id} was deleted on {event.get('me', {}).get('pushName', 'a device')}; deleting it for everyone")
            threading.Thread(target=revoke, args=(session, message_id), daemon=True).start()

    def log_message(self, format: str, *args) -> None:
        pass


if __name__ == "__main__":
    log(f"listening on {PORT}")
    ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()
